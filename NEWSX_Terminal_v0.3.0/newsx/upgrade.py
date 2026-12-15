"""Calendar and source diagnostics. No inferred timestamps or consensus figures."""
import os, re, json, socket, ssl, http.client, ipaddress, hashlib
from datetime import datetime,timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from .core import now,stamp,date,clean,parse_feed,format_headline,publishable_headline,freshness_minutes
NY=ZoneInfo('America/New_York'); MANILA=ZoneInfo('Asia/Manila')
CENSUS='https://www.census.gov/economic-indicators/calendar-listview.html'
HIGH=r'consumer price|producer price|\bcpi\b|\bppi\b|employment situation|nonfarm|gross domestic product|\bgdp\b|personal income and outlays|\bpce\b|fomc|interest rate decision|retail.*sales|retail and food services'
MED=r'jobless|job openings|housing|residential|durable goods|manufacturing|international trade|consumer sentiment|inventories|speech|oil|industrial production|\bpmi\b'
def impact(title):
    return 'High' if re.search(HIGH,title,re.I) else 'Medium' if re.search(MED,title,re.I) else 'Low'
def census_rows(raw,reference):
    rows=set()
    for tr in BeautifulSoup(raw,'html.parser').select('tr'):
        cells=[x.get_text(' ',strip=True) for x in tr.find_all('td')]
        if len(cells)<4:continue
        try:d=datetime.strptime(cells[1]+' '+cells[2],'%B %d, %Y %I:%M %p').replace(tzinfo=NY)
        except ValueError:continue
        if d>=reference-timedelta(hours=24) and d<=reference+timedelta(days=400):rows.add(('Census',stamp(d),cells[0]+' — '+cells[3]))
    return sorted(rows,key=lambda x:x[1])
def replace_calendar(c,source,rows):
    rows=list(set(tuple(r) for r in rows))
    if not rows or any(r[0]!=source for r in rows):raise ValueError('No recognized calendar entries')
    old={}; new={}
    for r in c.execute('SELECT time,title FROM calendar WHERE source=?',(source,)):old.setdefault(r['title'],set()).add(r['time'])
    for _,t,title in rows:new.setdefault(title,set()).add(t)
    for title in old.keys()&new.keys():
        a=old[title]-new[title];b=new[title]-old[title]
        if len(a)==len(b)==1:
            c.execute('INSERT INTO calendar_changes VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING',(source,title,next(iter(a)),next(iter(b)),stamp()))
    c.execute('DELETE FROM calendar WHERE source=?',(source,));c.executemany('INSERT INTO calendar VALUES (?,?,?) ON CONFLICT DO NOTHING',rows)
    c.execute('INSERT INTO weekly_calendar_health VALUES (?,?) ON CONFLICT(source) DO UPDATE SET at=excluded.at',(source,stamp()))
    checked(c,source,None,len(rows))
def checked(c,source,error,count=0):
    c.execute('INSERT INTO calendar_checks VALUES (?,?,?,?) ON CONFLICT(source) DO UPDATE SET checked=excluded.checked,error=excluded.error,count=excluded.count',(source,stamp(),error,count))
def calendar_view(c):
    rows=[dict(r) for r in c.execute('SELECT * FROM calendar WHERE time>=? ORDER BY time LIMIT 1500',((now()-timedelta(days=1)).date().isoformat(),))]
    rows.extend(dict(source='FOMC',time=r['day'],title=r['title']) for r in c.execute('SELECT * FROM fomc_dates WHERE day>=? ORDER BY day',(now().date().isoformat(),)))
    for r in rows:r['impact']=impact(r['title']);r['country']='CA' if r['source']=='Bank of Canada' else 'US'
    return consolidate_events(rows)

def consolidate_events(rows):
    # Only drop a date-only duplicate when an explicitly timed matching release exists.
    # Keep different timed releases and all original stored source records.
    def key(r):
        t=date(r['time']); day=t.astimezone(NY).date().isoformat() if t else r['time']
        title=re.sub(r'\s+[—–-]\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+20\d{2}$','',r['title'],flags=re.I)
        return (r.get('country','US'),day,re.sub(r'[^a-z0-9]','',title.casefold()))
    timed={key(r) for r in rows if date(r['time'])}
    return sorted([r for r in rows if not (r['source']=='FRED date only' and not date(r['time']) and key(r) in timed)],key=lambda r:r['time'])

def allowed_url(url):
    u=urlsplit(url); hosts={x.strip().lower() for x in os.getenv('NEWSX_FEED_HOSTS','').split(',') if x.strip()}
    if u.scheme!='https' or not u.hostname or u.hostname not in hosts or u.username or u.password or u.port not in (None,443) or u.query or u.fragment or len(url)>1000:raise ValueError('HTTPS feed host must be approved in NEWSX_FEED_HOSTS; no query, credentials or fragments')
    return u
class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self,host,ip):super().__init__(host,timeout=10,context=ssl.create_default_context());self.ip=ip
    def connect(self):
        raw=socket.create_connection((self.ip,443),self.timeout)
        try:self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except Exception:raw.close();raise

def custom_fetch(url):
    u=allowed_url(url); ips={x[4][0] for x in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)}
    if not ips or any(not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast for ip in ips):raise ValueError('Non-public feed address blocked')
    conn=PinnedHTTPS(u.hostname,sorted(ips)[0]);
    try:
        conn.request('GET',u.path or '/',headers={'User-Agent':'NEWSX/0.2.7','Accept-Encoding':'identity'});r=conn.getresponse()
        if r.status!=200:raise ValueError('Feed HTTP '+str(r.status))
        raw=r.read(4_000_001)
        if len(raw)>4_000_000:raise ValueError('Feed too large')
        return raw
    finally:conn.close()
def feed_items(raw,kind):
    if kind=='xml':return list(parse_feed(raw))[:100]
    data=json.loads(raw); data=data.get('items') if isinstance(data,dict) else data
    if not isinstance(data,list):raise ValueError('Expected JSON Feed items array')
    items=[]
    for r in data[:100]:
        if not isinstance(r,dict):continue
        title=r.get('title'); url=r.get('url'); summary=r.get('summary',r.get('content_text','')); dt=date(r.get('date_published',r.get('published')))
        if not isinstance(title,str) or not isinstance(url,str) or urlsplit(url).scheme not in ('https','http') or not isinstance(summary,str):continue
        items.append(dict(title=clean(title)[:500],url=url[:2000],summary=clean(summary)[:10000],published=stamp(dt) if dt else None))
    return items

def custom_sources(store):
    with store.db() as c:return [dict(r) for r in c.execute('SELECT * FROM custom_feeds ORDER BY name')]
def scan_custom(engine,r):
    sid=r['id']; s=engine.s
    with s.db() as c:enabled=c.execute('SELECT enabled FROM sources WHERE id=?',(sid,)).fetchone()
    if not enabled or not enabled['enabled']:return
    try:
        for item in feed_items(custom_fetch(r['url']),r['format']):
            dt=date(item['published'])
            if item['title'] and (not dt or dt>=now()-timedelta(days=2)):
                with engine.lock:s.add(sid,item)
        with s.db() as c:c.execute('UPDATE sources SET last=?,error=NULL WHERE id=?',(stamp(),sid))
    except Exception as e:
        with s.db() as c:c.execute('UPDATE sources SET error=? WHERE id=?',(type(e).__name__,sid))
        engine.next[sid]=max(engine.next.get(sid,0),__import__('time').monotonic()+300)

def diagnose(engine,service):
    from .marketdata import PROVIDERS,DEFAULT_WATCH
    from . import ai,xauth
    import requests
    status='passed';detail='Read succeeded; no post sent'
    with engine.s.db() as c:c.execute('UPDATE diagnostics SET status=?,detail=?,checked=? WHERE service=?',('running','Checking provider',stamp(),service))
    try:
        if service in PROVIDERS:
            watch=engine.s.config()['market_watch'].get(service,DEFAULT_WATCH[service]); q=next(engine.market_client.read(service,watch[:1]));detail='Observation: '+q['symbol']+' · '+q['observed']+' (may be delayed or cached)'
        elif service=='openai':
            key=os.getenv('OPENAI_API_KEY');model=os.getenv('OPENAI_MODEL')
            if not key or not model:raise ValueError('missing configuration')
            from urllib.parse import quote
            r=requests.get('https://api.openai.com/v1/models/'+quote(model,safe=''),headers={'Authorization':'Bearer '+key},timeout=(5,12),allow_redirects=False);r.raise_for_status();detail='Model metadata accessible; generation and credits not verified'
        elif service=='x':
            with engine.lock:headers,uid=engine.x_headers('GET',xauth.ME)
            r=requests.get(xauth.ME,headers=headers,timeout=(5,12),allow_redirects=False);r.raise_for_status();actual=str(r.json()['data']['id'])
            if uid and actual!=uid:engine.armed=False;raise ValueError('account mismatch')
            detail='Account authenticated; write and credit balance not verified'
        elif service=='database':
            with engine.s.db() as c:c.execute('SELECT 1').fetchone()
            detail='Database query succeeded'
        elif service=='calendar':
            engine.calendar();engine.fred_calendar();engine.census_calendar();engine.boc_calendar()
            with engine.s.db() as c:rows=list(c.execute('SELECT * FROM calendar_checks'))
            detail='; '.join(r['source']+': '+(r['error'] or str(r['count'])+' entries') for r in rows);status='warning' if not rows or any(r['error'] for r in rows) else 'passed'
        else:raise ValueError('unknown service')
    except Exception as e:
        status='failed';response=getattr(e,'response',None);detail='HTTP '+str(response.status_code) if response is not None else type(e).__name__+'; check configuration, source limits and logs'
    with engine.s.db() as c:c.execute('INSERT INTO diagnostics VALUES (?,?,?,?) ON CONFLICT(service) DO UPDATE SET status=excluded.status,detail=excluded.detail,checked=excluded.checked',(service,status,detail[:500],stamp()))


def prior_period(series,period):
    try:
        if 'Q' in period:
            y,q=period.split('-Q');return f'{int(y)-(q=="1")}-Q{4 if q=="1" else int(q)-1}'
        d=datetime.strptime(period,'%Y-%m').date();return (d-timedelta(days=1)).strftime('%Y-%m')
    except (ValueError,TypeError):return None

def macro_rows(c):
    rows=[]
    for r in c.execute('SELECT * FROM macro_observations ORDER BY story DESC LIMIT 30'):
        row=dict(r); prev=prior_period(row['series'],row['period'])
        old=c.execute('SELECT actual FROM macro_observations WHERE series=? AND period=? AND unit=? ORDER BY story DESC LIMIT 1',(row['series'],prev,row['unit'])).fetchone() if prev else None
        row['previous_period']=old['actual'] if old else None;rows.append(row)
    return rows

def watchdog_rows(sources,meta,reference):
    limits={x[0]:x[5] for x in meta};rows=[]
    for r in sources:
        r=dict(r);d=date(r['last']);age=(reference-d).total_seconds() if d else None
        if not r['enabled']:status='disabled'
        elif r['error']:status='failed'
        elif age is None:status='pending'
        elif age>max(900,3*limits.get(r['id'],300)):status='overdue'
        else:status='healthy'
        rows.append(dict(id=r['id'],status=status,age_seconds=age))
    return rows

BOC='https://www.bankofcanada.ca/core-functions/monetary-policy/key-interest-rate/'
def boc_rows(raw,reference):
    soup=BeautifulSoup(raw,'html.parser');rows=[]
    for heading in soup.find_all(re.compile(r'^h[1-6]$')):
        m=re.fullmatch(r'Schedule for (20\d\d)',heading.get_text(' ',strip=True))
        if not m:continue
        table=heading.find_next('table')
        if not table:continue
        for tr in table.find_all('tr'):
            cells=[x.get_text(' ',strip=True).replace('\xa0',' ') for x in tr.find_all('td')]
            if len(cells)<2 or 'Interest rate announcement' not in cells[1]:continue
            try:d=datetime.strptime(cells[0]+' '+m[1],'%B %d %Y').date()
            except ValueError:continue
            if d>=reference.astimezone(NY).date():rows.append(('Bank of Canada',d.isoformat(),'Bank of Canada interest rate decision'+(' and Monetary Policy Report' if 'Monetary Policy Report' in cells[1] else '')))
    return sorted(set(rows))
