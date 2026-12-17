import base64, hashlib, hmac, html, json, re, secrets, sqlite3, time, unicodedata
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, urlencode, quote, parse_qsl
from zoneinfo import ZoneInfo
from difflib import SequenceMatcher
from contextlib import contextmanager
from defusedxml import ElementTree as ET
from bs4 import BeautifulSoup
from . import multiasset, resolution, rapid
from .intelligence import CATEGORIES,CATEGORY_MAP,related,conflict,publisher
from . import autonomy as au, editorial

UTC=timezone.utc
DEFAULTS={'mode':'automatic','interval':15,'max_age':1440,'budget':50.0,'price':0.015,'importance':70,'paused':False,'model':'qwen3:4b','market_threshold':3.0,'categories':CATEGORIES,'ai_enabled':True,'market_watch':{},'market_thresholds':{},'provider_enabled':{},'source_publication':{},'source_max_age':{},'multi_source_auto':False,'source_first_party':{},'source_cloud_ai':{},'ai_provider':'openai','ai_budget':5.0,'ai_input_price':0.10,'ai_output_price':0.50,'editorial_style':'Short, factual, hook-driven. Use JUST IN or BREAKING only for fresh material.'}
CATEGORY_AGES={'Federal Reserve':720,'Economics':720,'Stock Markets':360,'Commodities':360,'Crypto':720,'Corporate News':1440,'Global News':1440,'Politics':1440,'Geopolitics':1440,'AI & Technology':1440,'Trending News':1440}
DEFAULTS.update({'auto_ai_drafts':True,'category_max_age':CATEGORY_AGES,'trusted_single_source':True,'auto_editorial_approval':True,'trusted_publisher_rights':{}})
DEFAULTS.update({'weekly_recap':True,'weekly_events':True,'weekly_auto':False,'weekly_format':'thread','weekly_ai':False,'weekly_market_rights':[], 'weekly_calendar_rights':['BLS','BEA','FOMC']})
DEFAULTS.update({"market_group_thresholds":{},"market_cap_monitoring":False,"weekly_financial_rights":[],"financial_collection_authorized":False,"financial_enabled":{"earnings":True,"ipo":True,"holidays":True,"dividends":False,"splits":False,"economic":False},"financial_symbols":["NVDA","AAPL","MSFT","TSLA"],"investing_rss_authorized":False,"investing_widget_url":""})
DEFAULTS.update({"news_source_profile":"focused","market_auto_publish":False,"market_publish_rights":{}})
SOURCES=[
 ("investing_economic","Investing.com Economic Indicators RSS","https://www.investing.com/rss/news_95.rss","Economics",False,300),
 ('fed','Federal Reserve','https://www.federalreserve.gov/feeds/press_monetary.xml','Fed',True,60),
 ('speeches','Fed speeches','https://www.federalreserve.gov/feeds/speeches.xml','Fed',True,120),
 ('bls','Bureau of Labor Statistics','https://www.bls.gov/feed/bls_latest.rss','Macro',True,60),
 ('bea','Bureau of Economic Analysis','https://apps.bea.gov/rss/rss.xml','Macro',True,60),
 ('ecb','European Central Bank','https://www.ecb.europa.eu/rss/press.html','Central banks',False,120),
 ('boe','Bank of England','https://www.bankofengland.co.uk/rss/news','Central banks',False,120),
 ('un','UN News','https://news.un.org/feed/subscribe/en/news/all/rss.xml','Global',False,180),
 ('boj','Bank of Japan','https://www.boj.or.jp/en/rss/whatsnew.xml','Central banks',False,120),
 ('sec','SEC press releases','https://www.sec.gov/news/pressreleases.rss','Corporate',False,120),
 ('boc','Bank of Canada press','https://www.bankofcanada.ca/content_type/press-releases/feed/','Central banks',False,180),
 ('rba','Reserve Bank of Australia','https://www.rba.gov.au/rss/rss-cb-media-releases.xml','Central banks',False,180),
 ('sec_litigation','SEC litigation releases','https://www.sec.gov/rss/litigation/litreleases.htm','Corporate',False,300),
 ('finnhub_news','Finnhub market news','https://finnhub.io/api/v1/news','Markets',False,60),
 ('fed_testimony','Federal Reserve testimony','https://www.federalreserve.gov/feeds/testimony.xml','Fed',False,180),
 ('fed_regulation','Federal Reserve banking policy','https://www.federalreserve.gov/feeds/press_bcreg.xml','Fed',False,180),
 ('sec_suspensions','SEC trading suspensions','https://www.sec.gov/enforcement-litigation/trading-suspensions/rss','Markets',False,300),
 ('sec_statements','SEC statements','https://www.sec.gov/news/statements.rss','Corporate',False,300),
 ('gdelt','GDELT global discovery','https://api.gdeltproject.org/api/v2/doc/doc','Global',False,900),
]
CALENDARS={'BLS':'https://www.bls.gov/schedule/news_release/bls.ics','BEA':'https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics'}

def freshness_minutes(cfg,source,category=None):
    cap=min(3 if source==rapid.MARKET_SOURCE else 1440,cfg['max_age']); category=CATEGORY_MAP.get(category,category)
    return min(cap,cfg.get('source_max_age',{}).get(source,cap),cfg.get('category_max_age',{}).get(category,CATEGORY_AGES.get(category,cap)))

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
    if au.signature(a)!=au.signature(b):return False
    a,b=normalize(re.sub(r'^(?:BREAKING|JUST IN|NEW|UPDATE|MARKET UPDATE):\s*','',a,flags=re.I)),normalize(re.sub(r'^(?:BREAKING|JUST IN|NEW|UPDATE|MARKET UPDATE):\s*','',b,flags=re.I))
    if not a or not b: return False
    if a==b: return True
    if re.findall(r'\d+',a)!=re.findall(r'\d+',b): return False
    return len(a)>35 and len(b)>35 and SequenceMatcher(None,a,b).ratio()>=.90

def format_headline(s, breaking=False):
    s=re.sub(r"^(?:(?:BREAKING|JUST IN|NEW|UPDATE|MARKET UPDATE):\s*)+", "", s.strip(), flags=re.I)
    return ("BREAKING: " if breaking else "JUST IN: ")+s

def valid_headline(s):
    # Conservative X length: non-Latin characters count as two.
    return bool(isinstance(s,str) and s and s==s.strip() and sum(1 if ord(c)<0x1100 else 2 for c in s)<=280 and not re.search(r'https?\s*:|www\.|\b[a-z0-9-]+\.(?:[a-z]{2,24})\b|[#\n\r\x00-\x1f]',s,re.I) and len(re.findall(r'\$[A-Za-z][A-Za-z0-9]*',s))<=1)

def publishable_headline(s):
    return valid_headline(s) and not any(unicodedata.category(c) in ('So','Cf','Cs','Mn','Me') for c in s) and bool(re.fullmatch(r"(?:BREAKING|JUST IN): \S.*",s)) and not re.match(r'^(?:BREAKING|JUST IN): (?:BREAKING|JUST IN|NEW|UPDATE|MARKET UPDATE):',s,re.I)

def parse_feed(raw):
    root=ET.fromstring(raw)
    if root.tag.rsplit('}',1)[-1].lower() not in ('rss','feed','rdf'):raise ValueError('Not an RSS or Atom feed')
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
            elif len(v)==8 and v.isdigit():
                day=datetime.strptime(v,'%Y%m%d').date()
                if day>=now().astimezone(ZoneInfo('America/New_York')).date():yield {'source':source,'time':day.isoformat(),'title':fields['SUMMARY'][1].replace('\\,',',').replace('\\n',' ')}
                continue
            elif 'T' in v:
                tz=re.search(r'TZID=([^;]+)',k)
                if not tz: continue
                d=datetime.strptime(v,'%Y%m%dT%H%M%S').replace(tzinfo=ZoneInfo({'Eastern Standard Time':'America/New_York','Eastern Time':'America/New_York','US-Eastern':'America/New_York','(UTC-05:00) Eastern Time (US & Canada)':'America/New_York'}.get(tz[1].strip('"'),tz[1].strip('"'))))
        except (ValueError,KeyError): continue
        if d and d>now()-timedelta(hours=2):
            yield {'source':source,'time':stamp(d),'title':fields['SUMMARY'][1].replace('\\,',',').replace('\\n',' ')}

def classify(title,summary):
    text=title.lower()
    if re.search(r'\b(?:BTC|ETH|SOL|XRP|DOGE|ADA|BNB)\b',title) and re.search(r'\b(?:price|falls?|rises?|surges?|drops?|gains?|loses?|trades?|rallies|slides|token|coin|market)\b',text):return 'Crypto',75
    patterns=[('Fed',r'\bfomc\b|federal reserve|monetary policy|interest rate'),('Macro',r'consumer price index|producer price index|\bcpi\b|\bppi\b|nonfarm|\bnfp\b|employment situation|gross domestic product|personal income and outlays|\bpce\b|inflation|unemployment'),('Crypto',r'bitcoin|ethereum|crypto|stablecoin|\b(?:btc|eth|sol|xrp|doge|ada|bnb)(?:-usd|/usd)\b|\b(?:solana|dogecoin|cardano)\b|\$(?:btc|eth|sol|xrp|doge|ada|bnb)\b'),('Markets',r'stock market|nasdaq|s&p 500|dow jones|market crash|trading halt|\bvix\b|\bforex\b|treasury yields?'),('Geopolitics',r'ceasefire|sanction|tariff|earthquake|invasion|war\b'),('Technology',r'artificial intelligence|\bai\b|nvidia|semiconductor'),('Corporate',r'earnings|bankruptcy|acquisition|layoffs|merger|quarterly revenue|announces.*investment'),('Commodities',r'crude oil|\bgold\b|natural gas'),('Politics',r'election|president|parliament|congress|government')]
    for cat,p in patterns:
        if re.search(p,text): return cat,90 if cat in ('Fed','Macro') else 75
    if re.search(r'\b(?:viral|trending)\b',title,re.I):return 'Trending',70
    if re.search(r'\b(?:announces?|approves?|launches?|signs?|warns?|urges?|resigns?|suspends?)\b',title,re.I):return 'Global',70
    return 'Global',60

# Deterministic extraction from an official source. Narrow rules deliberately fail closed.
def extract(source,title,text):
    t=clean(text)
    if source=='fed' and 'fomc statement' in title.lower():
        m=re.search(r'decided to (maintain|lower|raise) the target range for the federal funds rate (?:by [^.;]{1,90}? )?(?:at|to) (\d+(?:\.\d+)?(?:\s*[-¼½¾]|\s+\d/\d)?(?:\d/\d)?)\s*(?:to|–|—)\s*(\d+(?:\.\d+)?(?:\s*[-¼½¾]|\s+\d/\d)?(?:\d/\d)?)\s*percent',t,re.I)
        if m:
            action={'maintain':'holds','lower':'lowers','raise':'raises'}[m[1].lower()]
            return f'BREAKING: The Federal Reserve {action} its target interest rate range {"at" if action=="holds" else "to"} {m[2]}–{m[3]}%.',m[0]
    if source=='bls' and re.search(r'consumer price index|\bcpi\b',title,re.I):
        # Require explicit 12-month all-items language and direction.
        m=re.search(r'(?:[Oo]ver the last 12 months,?\s+the all items index|[Tt]he all items index)\s+(increased|rose|decreased|fell)\s+(\d+(?:\.\d+)?)\s+percent(?:\s+(?:over|for) the (?:last|past) 12 months)?',t)
        if m and ('12 months' in m[0]):
            return f'JUST IN: U.S. CPI inflation is {"-" if m[1] in ("decreased","fell") else ""}{m[2]}% year over year, according to the BLS.',m[0]
    if source=='bls' and re.search(r'employment situation|nonfarm payroll',title,re.I):
        m=re.search(r'[Tt]otal nonfarm payroll employment (increased|rose|decreased|fell|declined) by ([\d,]+) in ([A-Z][a-z]+)',t)
        if m:
            return f'JUST IN: U.S. nonfarm payrolls {"rise" if m[1] in ("increased","rose") else "fall"} by {m[2]} in {m[3]}, according to the BLS.',m[0]
    if source=='bls' and re.search(r'employment situation|unemployment',title,re.I):
        m=re.search(r'[Tt]he unemployment rate (?:was|remained at|was unchanged at|rose to|fell to) (\d+(?:\.\d+)?) percent',t)
        if m:return f'JUST IN: U.S. unemployment rate is {m[1]}%.',m[0]
    if source=='bls' and re.search(r'producer price index|\bppi\b',title,re.I):
        m=re.search(r'[Tt]he Producer Price Index for final demand (increased|rose|decreased|fell|declined|moved up|moved down) (\d+(?:\.\d+)?) percent in ([A-Z][a-z]+), seasonally adjusted',t)
        if m:
            return f'JUST IN: U.S. producer prices {"rise" if m[1] in ("increased","rose","moved up") else "fall"} {m[2]}% month over month in {m[3]}.',m[0]
    if source=='bea' and re.search(r'gross domestic product|\bgdp\b',title,re.I):
        m=re.search(r'[Rr]eal gross domestic product \(GDP\) (increased|decreased) at an annual rate of (\d+(?:\.\d+)?) percent in the (first|second|third|fourth) quarter (?:of )?(20\d\d)',t)
        if m:
            return f'JUST IN: U.S. real GDP {"grows" if m[1]=="increased" else "contracts"} at a {m[2]}% annualized rate in the {m[3]} quarter of {m[4]}.',m[0]
    if source=='bea' and re.search(r'personal income and outlays|\bpce\b',title,re.I):
        m=re.search(r'[Ff]rom the same month one year ago, the PCE price index (increased|decreased) (\d+(?:\.\d+)?) percent',t)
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
            if self.postgres is None and c.execute('PRAGMA user_version').fetchone()[0]>14:raise RuntimeError('SQLite schema is newer than this NEWSX build')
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
            if self.postgres is None:
                c.executescript('''CREATE TABLE IF NOT EXISTS market_quotes(provider TEXT,symbol TEXT,price REAL,change REAL,observed TEXT,unit TEXT,basis TEXT,fetched TEXT,band INTEGER DEFAULT 0,PRIMARY KEY(provider,symbol));
CREATE TABLE IF NOT EXISTS provider_health(provider TEXT PRIMARY KEY,last TEXT,error TEXT);
CREATE TABLE IF NOT EXISTS market_alerts(id INTEGER PRIMARY KEY,provider TEXT,symbol TEXT,observed TEXT,band INTEGER,message TEXT,created TEXT,UNIQUE(provider,symbol,observed,band));
CREATE INDEX IF NOT EXISTS stories_publication_idx ON stories(published DESC);''')
                migration=(__import__('pathlib').Path(__file__).parent/'migrations'/'003_autonomy.sql').read_text()
                c.executescript(migration.split('INSERT INTO newsx_schema')[0])
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'004_oauth_publishing.sql').read_text().split('INSERT INTO newsx_schema')[0])
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'005_weekly.sql').read_text().split('INSERT INTO newsx_schema')[0])
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'006_intelligence.sql').read_text().split('INSERT INTO newsx_schema')[0])
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'007_editorial.sql').read_text().split('INSERT INTO newsx_schema')[0])
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'008_freshness.sql').read_text().split('INSERT INTO newsx_schema')[0])
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'009_trusted.sql').read_text().split('INSERT INTO newsx_schema')[0])
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'010_financial.sql').read_text().split('INSERT INTO newsx_schema')[0])
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'011_multiasset.sql').read_text().split('INSERT INTO newsx_schema')[0])
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'012_editorial_resolution.sql').read_text().split('INSERT INTO newsx_schema')[0].replace('CREATE OR REPLACE VIEW','CREATE VIEW IF NOT EXISTS'))
                c.executescript((__import__('pathlib').Path(__file__).parent/'migrations'/'013_rapid.sql').read_text().split('INSERT INTO newsx_schema')[0])
                c.execute('PRAGMA user_version=14')
            for k,v in DEFAULTS.items(): c.execute('INSERT INTO config VALUES (?,?) ON CONFLICT DO NOTHING',(k,json.dumps(v)))
            # Apply requested defaults once, retaining source-specific caps.
            if not c.execute("SELECT 1 FROM config WHERE k='freshness_v0281'").fetchone():
                c.execute("UPDATE config SET v=? WHERE k='max_age'",(json.dumps(180),))
                c.execute("UPDATE config SET v=? WHERE k='category_max_age'",(json.dumps(CATEGORY_AGES),))
                c.execute("INSERT INTO config VALUES ('freshness_v0281','true')")
            if not c.execute("SELECT 1 FROM config WHERE k='freshness_v029'").fetchone():
                for k,v in {'max_age':1440,'category_max_age':CATEGORY_AGES,'importance':70,'trusted_single_source':True,'auto_editorial_approval':True,'auto_ai_drafts':True}.items():
                    c.execute('UPDATE config SET v=? WHERE k=?',(json.dumps(v),k))
                c.execute("INSERT INTO config VALUES ('freshness_v029','true')")
            if not c.execute("SELECT 1 FROM config WHERE k='multiasset_v031'").fetchone():
                multiasset.legacy_cleanup(c)
                c.execute("INSERT INTO config VALUES ('multiasset_v031','true')")
            for s in SOURCES: c.execute('INSERT INTO sources(id,enabled) VALUES (?,?) ON CONFLICT DO NOTHING',(s[0],0 if s[0] in ('investing_economic','boc','rba','sec_litigation','fed_testimony','fed_regulation','sec_suspensions','sec_statements') else 1))
            for r in c.execute("SELECT id,headline FROM stories WHERE status IN ('ready','review','stale') AND headline IS NOT NULL AND headline<>''").fetchall():
                if not publishable_headline(r['headline']):
                    new=format_headline(r['headline'],r['headline'].startswith('BREAKING:'))
                    c.execute("UPDATE stories SET headline=?,approved=0,status=CASE WHEN status='ready' THEN 'review' ELSE status END WHERE id=?",(new if publishable_headline(new) else '',r['id']))
            c.execute("UPDATE stories SET status='unknown',reason='Interrupted send; reconcile manually' WHERE status='sending'")
            c.execute("UPDATE attempts SET result='unknown' WHERE result='sending'")
            c.execute("UPDATE weekly_jobs SET status='unknown',reason='Interrupted weekly send; inspect X before resolving' WHERE status='sending'")
            c.execute("UPDATE weekly_attempts SET result='unknown' WHERE result='sending'")
            c.execute("UPDATE diagnostics SET status='interrupted',detail='Server restarted; request check again' WHERE status IN ('queued','running')")
            c.execute("UPDATE auto_drafts SET status='interrupted' WHERE status='pending'")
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
        if source=='coinbase' and multiasset.LEGACY.fullmatch(item['title']):return None
        cfg=self.config(); title=item['title']; dt=date(item.get('published')); cat,score=classify(title,item.get('summary','')); evidence=''; headline=''; status='review'; reason='Source or claim requires editorial review'
        if market: cat,score='Crypto',85
        if CATEGORY_MAP.get(cat,'Global News') not in cfg['categories'] or (source=='gdelt' and 'Trending News' not in cfg['categories']): return
        ext=market or (extract(source,title,item.get('summary','')+' '+body) if au.trusted_origin(source,item['url']) else None)
        if ext and publishable_headline(ext[0]): headline,evidence=ext; status='ready'; reason='Deterministic primary-source extraction'
        if not headline:
            prefix={'fed':'Fed','speeches':'Fed','bls':'BLS','bea':'BEA','ecb':'ECB','boe':'BoE','un':'UN'}.get(source,'')
            candidate=format_headline(editorial.format_money(editorial.clean_title((prefix+': ' if prefix else '')+title,source, bool(au.trusted_origin(source,item['url'])))))
            headline=candidate if publishable_headline(candidate) else ''
        if not dt or (now()-dt).total_seconds()>freshness_minutes(cfg,source,cat)*60 or dt>now()+timedelta(minutes=2): status='stale'; reason='Missing, old or future publication timestamp'
        elif score<cfg['importance']: status='review'; reason='Below importance threshold'
        if re.search(r'\b(killed|dead|death|assassinat\w*|allegation\w*|fraud|attack|shooting|rape)\b',title,re.I): status='review' if status!='stale' else status; reason='Sensitive claim; manual review required'
        with self.db() as c:
            if self.postgres is None: c.execute('BEGIN IMMEDIATE')
            else: c.execute('SELECT pg_advisory_xact_lock(336630)')
            if source=='gdelt' and c.execute('SELECT 1 FROM stories WHERE source=? AND url=?',(source,item['url'])).fetchone():return
            existing=c.execute('SELECT id,title,summary,status FROM stories WHERE source=? AND url=? AND published IS NOT DISTINCT FROM ?',(source,item['url'],item.get('published'))).fetchone()
            if existing:
                if source=='finnhub_news':
                    if existing['title']!=title or existing['summary']!=(item.get('summary','')+'\n'+body)[:18000]:
                        au.flag(c,existing['id'],existing['id'],'feed changed','Publisher changed original report; inspect correction',stamp())
                    elif item.get('publisher'):
                        prior=c.execute('SELECT publisher,origin_url FROM publisher_metadata WHERE story=?',(existing['id'],)).fetchone()
                        if prior and prior['publisher']!=str(item['publisher'])[:100]:
                            au.flag(c,existing['id'],existing['id'],'publisher changed','Publisher metadata changed',stamp())
                        elif prior and prior['origin_url'] and item.get('origin_url') and prior['origin_url']!=item['origin_url']:
                            au.flag(c,existing['id'],existing['id'],'publisher origin changed','Publisher origin changed',stamp())
                        else:c.execute('INSERT INTO publisher_metadata VALUES (?,?,?) ON CONFLICT(story) DO UPDATE SET origin_url=COALESCE(publisher_metadata.origin_url,excluded.origin_url)',(existing['id'],str(item['publisher'])[:100],item.get('origin_url')))
                return
            if any((not au.trusted_origin(source,item['url'])) or (old['summary'] or '').split('\n',1)[0]==item.get('summary','') for old in c.execute("SELECT summary FROM stories WHERE source=? AND url=? AND status='stale' AND title=?",(source,item['url'],title))): return
            links=[]; flags=[]; domains={publisher(item['url'])}; discovery=source=='gdelt'
            for r in c.execute("SELECT id,title,headline,evidence,url,status,source,published,detected FROM stories WHERE detected>? AND (status NOT IN ('stale','duplicate','superseded') OR (source='gdelt' AND published IS NULL))",(stamp(now()-timedelta(hours=24)),)):
                if r['source']==rapid.MARKET_SOURCE or (r['source']=='coinbase' and multiasset.LEGACY.fullmatch(r['title'])):continue
                if r['status']=='stale' and not discovery:continue
                if related(title,r['title']) or au.similarity(title,r['title'])>=.65 or au.semantic_candidate(title,r['title']):
                    if discovery:domains.add(publisher(r['url']))
                    comparison=resolution.compare({'title':title,'source':source,'url':item['url'],'published':item.get('published')},r)
                    kind='distinct context' if comparison else ('possible conflict' if conflict(title,r['title']) or au.possible_conflict(title,r['title']) else 'related report')
                    links.append((r['id'],kind))
                    if kind=='possible conflict' and status!='stale':
                        flags.append((r['id'],'conflict','Possible conflicting report; compare source evidence'))
                        if status=='ready': status='review'; reason='Possible conflicting report; compare source evidence'
                if status=='stale': continue
                if resolution.compare({'title':title,'source':source,'url':item['url'],'published':item.get('published')},r):continue
                if evidence and r['evidence'] and same(title,r['title']) and not same(headline,r['headline'] or ''):
                    status='review'; reason='Possible revision or updated official release; verify manually'; flags.append((r['id'],'possible revision',reason)); continue
                if same(title,r['title']) or au.near_duplicate(title,r['title']) or same(editorial.display_title(title),editorial.display_title(r['title'])) or (headline and same(headline,r['headline'] or '')): status='duplicate'; reason='Similar recent story'
            if discovery and not dt:
                score=min(95,score+5*max(0,len(domains-{''})-1)); reason=f'Discovery only: {len(domains-{""})} related publisher domains; publication time and claims unverified'
            new_id=c.execute('INSERT INTO stories(source,title,url,summary,published,detected,category,score,headline,evidence,status,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id',(source,title,item['url'],(item.get('summary','')+'\n'+body)[:18000],item.get('published'),stamp(),cat,score,headline,evidence,status,reason)).fetchone()[0]
            if source=='finnhub_news' and item.get('publisher'):
                c.execute('INSERT INTO publisher_metadata VALUES (?,?,?) ON CONFLICT DO NOTHING',(new_id,str(item['publisher'])[:100],item.get('origin_url')))
            c.executemany('INSERT INTO story_links VALUES (?,?,?) ON CONFLICT DO NOTHING',[(new_id,i,k) for i,k in links])
            for other,kind,why in flags:au.flag(c,new_id,other,kind,why,stamp())
            row=c.execute('SELECT * FROM stories WHERE id=?',(new_id,)).fetchone()
            if status!='stale':
                au.record_intelligence(c,row,body,stamp,now)
                au.promote(c,new_id,cfg,stamp,now,date,freshness_minutes,format_headline,publishable_headline)
            return new_id
