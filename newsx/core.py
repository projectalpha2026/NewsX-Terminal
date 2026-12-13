import base64, hashlib, hmac, html, json, re, secrets, sqlite3, time, unicodedata
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, urlencode, quote, parse_qsl
from zoneinfo import ZoneInfo
from difflib import SequenceMatcher
from contextlib import contextmanager
from defusedxml import ElementTree as ET
from bs4 import BeautifulSoup
from .intelligence import CATEGORIES,CATEGORY_MAP,related,conflict,publisher

UTC=timezone.utc
DEFAULTS={'mode':'automatic','interval':15,'max_age':30,'budget':50.0,'price':0.015,'importance':70,'paused':False,'model':'qwen3:4b','market_threshold':3.0,'categories':CATEGORIES,'ai_enabled':True,'editorial_style':'Short, factual, hook-driven. Use JUST IN or BREAKING only for fresh material.'}
SOURCES=[
 ('fed','Federal Reserve','https://www.federalreserve.gov/feeds/press_monetary.xml','Fed',True,60),
 ('speeches','Fed speeches','https://www.federalreserve.gov/feeds/speeches.xml','Fed',True,120),
 ('bls','Bureau of Labor Statistics','https://www.bls.gov/feed/bls_latest.rss','Macro',True,60),
 ('bea','Bureau of Economic Analysis','https://apps.bea.gov/rss/rss.xml','Macro',True,60),
 ('ecb','European Central Bank','https://www.ecb.europa.eu/rss/press.html','Central banks',False,120),
 ('boe','Bank of England','https://www.bankofengland.co.uk/rss/news','Central banks',False,120),
 ('un','UN News','https://news.un.org/feed/subscribe/en/news/all/rss.xml','Global',False,180),
 ('boj','Bank of Japan','https://www.boj.or.jp/en/rss/whatsnew.xml','Central banks',False,120),
 ('sec','SEC press releases','https://www.sec.gov/news/pressreleases.rss','Corporate',False,120),
 ('gdelt','GDELT global discovery','https://api.gdeltproject.org/api/v2/doc/doc','Global',False,900),
]
CALENDARS={'BLS':'https://www.bls.gov/schedule/news_release/bls.ics','BEA':'https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics'}

def now(): return datetime.now(UTC)
def stamp(d=None): return (d or now()).astimezone(UTC).isoformat(timespec='seconds')
def date(s):
    if not s: return None
    for f in (lambda: datetime.fromisoformat(s.replace('Z','+00:00')),lambda: parsedate_to_datetime(s),lambda:datetime.strptime(s,'%Y%m%dT%H%M%SZ').replace(tzinfo=UTC)):
        try:
            d=f(); return d.astimezone(UTC) if d.tzinfo else None
        except (ValueError,TypeError,AttributeError,OverflowError): pass
    return None

def clean(s): return ' '.join(BeautifulSoup(s or '', 'html.parser').get_text(' ',strip=True).split())
def normalize(s): return ' '.join(re.findall(r'\w+',unicodedata.normalize('NFKC',s).casefold()))
def hashtext(s): return hashlib.sha256(normalize(s).encode()).hexdigest()
def same(a,b):
    a,b=normalize(a),normalize(b)
    if not a or not b: return False
    if a==b: return True
    if re.findall(r'\d+',a)!=re.findall(r'\d+',b): return False
    return len(a)>35 and len(b)>35 and SequenceMatcher(None,a,b).ratio()>=.90

def valid_headline(s):
    # Conservative X length: non-Latin characters count as two.
    return bool(isinstance(s,str) and s and s==s.strip() and sum(1 if ord(c)<0x1100 else 2 for c in s)<=280 and not re.search(r'https?\s*:|www\.|\b[a-z0-9-]+\.(?:[a-z]{2,24})\b|[#\n\r\x00-\x1f]',s,re.I) and len(re.findall(r'\$[A-Za-z][A-Za-z0-9]*',s))<=1)

def parse_feed(raw):
    root=ET.fromstring(raw)
    def tag(e): return e.tag.rsplit('}',1)[-1]
    def field(e,*names):
        for n in names:
            for c in e:
                if tag(c)==n: return ''.join(c.itertext()) or c.attrib.get('href','')
        return ''
    for e in root.iter():
        if tag(e) not in ('item','entry'): continue
        title=clean(field(e,'title')); link=field(e,'link'); summary=clean(field(e,'description','summary','content')); dt=date(field(e,'pubDate','published','date'))
        if title and urlsplit(link).scheme in ('http','https'):
            yield dict(title=title[:500],url=link[:2000],summary=summary[:10000],published=stamp(dt) if dt else None)

def parse_calendar(raw,source):
    raw=re.sub(r'\r?\n[ \t]','',raw)
    for block in re.findall(r'BEGIN:VEVENT\r?\n(.*?)END:VEVENT',raw,re.S):
        fields={}
        for line in block.splitlines():
            if ':' in line:
                k,v=line.split(':',1); fields[k.split(';')[0]]=(k,v)
        if 'DTSTART' not in fields or 'SUMMARY' not in fields: continue
        k,v=fields['DTSTART']; d=None
        try:
            if v.endswith('Z'): d=datetime.strptime(v,'%Y%m%dT%H%M%SZ').replace(tzinfo=UTC)
            elif 'T' in v:
                tz=re.search(r'TZID=([^;]+)',k)
                if not tz: continue
                d=datetime.strptime(v,'%Y%m%dT%H%M%S').replace(tzinfo=ZoneInfo(tz[1]))
        except (ValueError,KeyError): continue
        if d and d>now()-timedelta(hours=2):
            yield {'source':source,'time':stamp(d),'title':fields['SUMMARY'][1].replace('\\,',',').replace('\\n',' ')}

def classify(title,summary):
    text=(title+' '+summary).lower()
    patterns=[('Fed',r'\bfomc\b|federal reserve|monetary policy|interest rate'),('Macro',r'consumer price index|producer price index|\bcpi\b|\bppi\b|nonfarm|employment situation|gross domestic product|personal income and outlays|\bpce\b|inflation|unemployment'),('Crypto',r'bitcoin|ethereum|crypto|stablecoin'),('Markets',r'stock market|nasdaq|s&p 500|dow jones|market crash|trading halt'),('Geopolitics',r'ceasefire|sanction|tariff|earthquake|invasion|war\b'),('Technology',r'artificial intelligence|\bai\b|nvidia|semiconductor'),('Corporate',r'earnings|bankruptcy|acquisition|layoffs'),('Commodities',r'crude oil|\bgold\b|natural gas'),('Politics',r'election|president|parliament|congress|government')]
    for cat,p in patterns:
        if re.search(p,text): return cat,90 if cat in ('Fed','Macro') else 75
    return 'Global',60

# Deterministic extraction from an official source. Narrow rules deliberately fail closed.
def extract(source,title,text):
    t=clean(text)
    if source=='fed' and 'fomc statement' in title.lower():
        m=re.search(r'decided to (maintain|lower|raise) the target range for the federal funds rate (?:by [^.;]{1,90}? )?(?:at|to) ([\d.]+(?:\s*[-¼½¾]|\s+\d/\d)?(?:\d/\d)?)\s*(?:to|–|—)\s*([\d.]+(?:\s*[-¼½¾]|\s+\d/\d)?(?:\d/\d)?)\s*percent',t,re.I)
        if m:
            action={'maintain':'holds','lower':'lowers','raise':'raises'}[m[1].lower()]
            return f'BREAKING: The Federal Reserve {action} its target interest rate range {"at" if action=="holds" else "to"} {m[2]}–{m[3]}%.',m[0]
    if source=='bls' and re.search(r'consumer price index|\bcpi\b',title,re.I):
        # Require explicit 12-month all-items language and direction.
        m=re.search(r'(?:[Oo]ver the last 12 months,?\s+the all items index|[Tt]he all items index)\s+(increased|rose|decreased|fell)\s+([\d.]+)\s+percent(?:\s+(?:over|for) the (?:last|past) 12 months)?',t)
        if m and ('12 months' in m[0]):
            return f'JUST IN: U.S. CPI inflation is {"-" if m[1] in ("decreased","fell") else ""}{m[2]}% year over year, according to the BLS.',m[0]
    if source=='bls' and re.search(r'employment situation|nonfarm payroll',title,re.I):
        m=re.search(r'[Tt]otal nonfarm payroll employment (increased|rose|decreased|fell|declined) by ([\d,]+) in ([A-Z][a-z]+)',t)
        if m:
            return f'JUST IN: U.S. nonfarm payrolls {"rise" if m[1] in ("increased","rose") else "fall"} by {m[2]} in {m[3]}, according to the BLS.',m[0]
    if source=='bls' and re.search(r'producer price index|\bppi\b',title,re.I):
        m=re.search(r'[Tt]he Producer Price Index for final demand (increased|rose|decreased|fell|declined) ([\d.]+) percent in ([A-Z][a-z]+), seasonally adjusted',t)
        if m:
            return f'JUST IN: U.S. producer prices {"rise" if m[1] in ("increased","rose") else "fall"} {m[2]}% month over month in {m[3]}.',m[0]
    if source=='bea' and re.search(r'gross domestic product|\bgdp\b',title,re.I):
        m=re.search(r'[Rr]eal gross domestic product \(GDP\) (increased|decreased) at an annual rate of ([\d.]+) percent in the (first|second|third|fourth) quarter (?:of )?(20\d\d)',t)
        if m:
            return f'JUST IN: U.S. real GDP {"grows" if m[1]=="increased" else "contracts"} at a {m[2]}% annualized rate in the {m[3]} quarter of {m[4]}.',m[0]
    if source=='bea' and re.search(r'personal income and outlays|\bpce\b',title,re.I):
        m=re.search(r'[Ff]rom the same month one year ago, the PCE price index (increased|decreased) ([\d.]+) percent',t)
        if m:
            return f'JUST IN: U.S. PCE inflation is {"-" if m[1]=="decreased" else ""}{m[2]}% year over year, according to the BEA.',m[0]
    return None

def oauth_header(method,url,keys,nonce=None,ts=None):
    esc=lambda s:quote(str(s),safe='~-._')
    params={'oauth_consumer_key':keys[0],'oauth_token':keys[2],'oauth_nonce':nonce or secrets.token_hex(16),'oauth_timestamp':str(ts or int(time.time())),'oauth_signature_method':'HMAC-SHA1','oauth_version':'1.0'}
    u=urlsplit(url); pairs=list(params.items())+parse_qsl(u.query,keep_blank_values=True)
    encoded='&'.join(k+'='+v for k,v in sorted((esc(k),esc(v)) for k,v in pairs))
    base='&'.join(map(esc,[method.upper(),u.scheme+'://'+u.netloc+u.path,encoded]))
    params['oauth_signature']=base64.b64encode(hmac.new((esc(keys[1])+'&'+esc(keys[3])).encode(),base.encode(),hashlib.sha1).digest()).decode()
    return 'OAuth '+', '.join(esc(k)+'="'+esc(v)+'"' for k,v in sorted(params.items()))

class Store:
    def __init__(self,path,postgres=None):
        self.path=path
        self.postgres=postgres
        if postgres is not None:
            from .postgres import migrate
            migrate(postgres)
        with self.db() as c:
            if self.postgres is None: c.executescript('''CREATE TABLE IF NOT EXISTS config(k TEXT PRIMARY KEY,v TEXT);
CREATE TABLE IF NOT EXISTS stories(id INTEGER PRIMARY KEY,source TEXT,title TEXT,url TEXT,summary TEXT,published TEXT,detected TEXT,category TEXT,score INTEGER,headline TEXT,evidence TEXT,status TEXT,reason TEXT,approved INTEGER DEFAULT 0,xid TEXT, cost REAL DEFAULT 0, attempted TEXT, sent TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS story_identity ON stories(source,url,COALESCE(published,''));
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,enabled INTEGER DEFAULT 1,last TEXT,error TEXT,etag TEXT,modified TEXT);
CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY,at TEXT,level TEXT,message TEXT);
CREATE TABLE IF NOT EXISTS calendar(source TEXT,time TEXT,title TEXT,PRIMARY KEY(source,time,title));
CREATE TABLE IF NOT EXISTS fomc_dates(day TEXT PRIMARY KEY,title TEXT);
CREATE TABLE IF NOT EXISTS story_links(story INTEGER,related INTEGER,kind TEXT,PRIMARY KEY(story,related));
CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY,story INTEGER,at TEXT,cost REAL,result TEXT);
CREATE TABLE IF NOT EXISTS market(symbol TEXT PRIMARY KEY,price REAL,change REAL,at TEXT,band INTEGER DEFAULT 0);
''')
            if self.postgres is None: c.execute('PRAGMA user_version=2')
            for k,v in DEFAULTS.items(): c.execute('INSERT INTO config VALUES (?,?) ON CONFLICT DO NOTHING',(k,json.dumps(v)))
            for s in SOURCES: c.execute('INSERT INTO sources(id,enabled) VALUES (?,1) ON CONFLICT DO NOTHING',(s[0],))
            c.execute("UPDATE stories SET status='unknown',reason='Interrupted send; reconcile manually' WHERE status='sending'")
            c.execute("UPDATE attempts SET result='unknown' WHERE result='sending'")
    @contextmanager
    def db(self):
        if self.postgres is not None:
            with self.postgres.db() as c: yield c
            return
        c=sqlite3.connect(self.path,timeout=15); c.row_factory=sqlite3.Row
        try:
            c.execute('PRAGMA journal_mode=WAL')
            with c: yield c
        finally: c.close()
    def config(self):
        with self.db() as c:return {r['k']:json.loads(r['v']) for r in c.execute('SELECT * FROM config')}
    def set(self,k,v):
        with self.db() as c:c.execute('INSERT INTO config VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v',(k,json.dumps(v)))
    def log(self,level,msg):
        with self.db() as c:c.execute('INSERT INTO logs(at,level,message) VALUES (?,?,?)',(stamp(),level,msg[:500]))
    def add(self,source,item,body='',market=None):
        cfg=self.config(); title=item['title']; dt=date(item.get('published')); cat,score=classify(title,item.get('summary','')); evidence=''; headline=''; status='review'; reason='Source or claim requires editorial review'
        if market: cat,score='Crypto',85
        if CATEGORY_MAP.get(cat,'Global News') not in cfg['categories'] or (source=='gdelt' and 'Trending News' not in cfg['categories']): return
        ext=market or extract(source,title,item.get('summary','')+' '+body)
        if ext and valid_headline(ext[0]): headline,evidence=ext; status='ready'; reason='Deterministic primary-source extraction'
        if not headline:
            prefix={'fed':'Fed','speeches':'Fed','bls':'BLS','bea':'BEA','ecb':'ECB','boe':'BoE','un':'UN'}.get(source,'')
            candidate=('NEW: '+(prefix+': ' if prefix else '')+title).strip()
            headline=candidate if valid_headline(candidate) else ''
        if not dt or (now()-dt).total_seconds()>cfg['max_age']*60 or dt>now()+timedelta(minutes=2): status='stale'; reason='Missing, old or future publication timestamp'
        elif score<cfg['importance']: status='review'; reason='Below importance threshold'
        if re.search(r'\b(killed|dead|death|assassinat\w*|allegation\w*|fraud|attack|shooting|rape)\b',title,re.I): status='review' if status!='stale' else status; reason='Sensitive claim; manual review required'
        with self.db() as c:
            if self.postgres is None: c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM stories WHERE source=? AND url=? AND published IS NOT DISTINCT FROM ?',(source,item['url'],item.get('published'))).fetchone(): return
            links=[]
            for r in c.execute("SELECT id,title,headline,evidence,url,status FROM stories WHERE detected>? AND status NOT IN ('stale','duplicate')",(stamp(now()-timedelta(hours=24)),)):
                if related(title,r['title']):
                    kind='possible conflict' if conflict(title,r['title']) else 'related report'
                    links.append((r['id'],kind))
                    if kind=='possible conflict' and status=='ready': status='review'; reason='Possible conflicting report; compare source evidence'
                if status=='stale': continue
                if evidence and r['evidence'] and same(title,r['title']) and not same(headline,r['headline'] or ''):
                    status='review'; reason='Possible revision or updated official release; verify manually'; break
                if same(title,r['title']) or (headline and same(headline,r['headline'] or '')): status='duplicate'; reason='Similar recent story'; break
            new_id=c.execute('INSERT INTO stories(source,title,url,summary,published,detected,category,score,headline,evidence,status,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id',(source,title,item['url'],(item.get('summary','')+'\n'+body)[:18000],item.get('published'),stamp(),cat,score,headline,evidence,status,reason)).fetchone()[0]
            c.executemany('INSERT INTO story_links VALUES (?,?,?) ON CONFLICT DO NOTHING',[(new_id,i,k) for i,k in links])
