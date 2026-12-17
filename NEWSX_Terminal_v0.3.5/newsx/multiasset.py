"""Internal market intelligence. Quote observations are NOT news or publication evidence."""
import math, re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

CRYPTO={'BTC':'Bitcoin','ETH':'Ethereum','SOL':'Solana','XRP':'XRP','DOGE':'Dogecoin','ADA':'Cardano','BNB':'BNB'}
STOCKS={'NVDA':'Nvidia','TSLA':'Tesla','AAPL':'Apple','MSFT':'Microsoft','AMZN':'Amazon','META':'Meta','GOOGL':'Alphabet','AMD':'AMD','AVGO':'Broadcom','PLTR':'Palantir','COIN':'Coinbase','JPM':'JPMorgan','XOM':'Exxon Mobil'}
NAMES={**STOCKS,'SP500':'S&P 500','NASDAQCOM':'Nasdaq Composite','DJIA':'Dow Jones','VIXCLS':'VIX','DGS2':'US 2Y Treasury yield','DGS10':'US 10Y Treasury yield','DGS30':'US 30Y Treasury yield','DTWEXBGS':'Broad US dollar index (not DXY)','DCOILWTICO':'WTI crude oil','DCOILBRENTEU':'Brent crude oil','DHHNGSP':'Henry Hub natural gas','XAU/USD':'Gold','XAG/USD':'Silver','BC_2YEAR':'US 2Y Treasury yield','BC_10YEAR':'US 10Y Treasury yield','BC_30YEAR':'US 30Y Treasury yield','DEXJPUS':'USD/JPY official observation','SPY':'S&P 500 ETF','QQQ':'Nasdaq 100 ETF','DIA':'Dow ETF','IBIT':'Bitcoin ETF','FBTC':'Bitcoin ETF','ETHA':'Ether ETF','GLD':'Gold ETF','USO':'Oil ETF','TLT':'Treasury ETF','IWM':'Russell 2000 ETF'}
ETFS={'SPY','QQQ','DIA','IBIT','FBTC','ETHA','GLD','USO','TLT','IWM'}
INDEX={'SP500','NASDAQCOM','DJIA','N225','NDX','SPX','DJI','DAX','HSI','NIKKEI225','DXY','DTWEXBGS'}
DEFAULT_THRESHOLDS={'Crypto':3,'Stocks':3,'ETFs':2,'Indices':1,'Commodities':2,'Forex':.5,'Bonds':10,'Volatility':10,'Other':2}
LEGACY=re.compile(r'^(?:JUST IN: |BREAKING: )?([A-Z0-9]+-USD) (rises|falls) (\d+(?:\.\d+)?)% over 24 hours on Coinbase$',re.I)

def asset(provider,symbol,unit=''):
    s=symbol.upper(); base=s.split('-')[0].split('/')[0]
    if provider=='coinbase' or base in CRYPTO and ('/' in s or '-' in s):group='Crypto'
    elif s in ETFS:group='ETFs'
    elif s=='VIXCLS' or s=='VIX':group='Volatility'
    elif unit=='rate %' or s.startswith(('DGS','BC_')) or s in ('SOFR','EFFR'):group='Bonds'
    elif s in INDEX:group='Indices'
    elif s.startswith(('XAU','XAG','DCOIL','DHHNG','PET.','WTI','BRENT','XCU')):group='Commodities'
    elif s=='DEXJPUS' or re.fullmatch(r'[A-Z]{3}/[A-Z]{3}',s):group='Forex'
    elif provider=='finnhub' or s in STOCKS:group='Stocks'
    else:group='Other'
    return group,NAMES.get(s,CRYPTO.get(base,s) if group=='Crypto' else s)

def threshold(q,cfg):
    group,_=asset(q['provider'],q['symbol'],q['unit']); default=DEFAULT_THRESHOLDS[group]
    if group=='Crypto':default=cfg.get('market_threshold',3)
    if q['symbol']=='XAU/USD':default=1
    if q['symbol'] in ('DXY','DTWEXBGS'):default=.5
    return cfg.get('market_thresholds',{}).get(q['provider']+':'+q['symbol'],cfg.get('market_group_thresholds',{}).get(group,default))

def score(delta,limit):
    if delta is None or abs(delta)<limit:return 60
    return min(95,70+int((abs(delta)/limit-1)*10))

def observation_time(text):
    try:
        t=datetime.fromisoformat(text.replace('Z','+00:00'))
        return t if t.tzinfo else None
    except (ValueError,TypeError,AttributeError):return None

def session(q,reference,us_session=None):
    if q['provider']=='coinbase':return '24/7'
    if q['provider']=='finnhub':
        if us_session and observation_time(us_session['fetched']) and reference-observation_time(us_session['fetched'])<=timedelta(minutes=15):return us_session['state']
        d=reference.astimezone(ZoneInfo('America/New_York'))
        if d.weekday()>=5:return 'Closed (weekend)'
        if d.hour<9 or (d.hour==9 and d.minute<30) or d.hour>=16:return 'Outside regular hours (scheduled)'
        return 'Regular hours (scheduled; holiday unverified)'
    return 'Not confirmed' if q['provider']=='twelve' else 'Dated observation'

def quality(q,reference,us_session=None):
    if not q or q.get('price') is None:return 'Unavailable'
    t=observation_time(q.get('observed')); provider=q['provider']
    if t is None:
        try:day=datetime.fromisoformat(q['observed']).date()
        except (ValueError,TypeError,KeyError):return 'Timestamp unavailable'
        return 'Stale' if (reference.date()-day).days>4 else 'Dated / delayed'
    age=reference-t
    if age<timedelta(seconds=-120):return 'Timestamp invalid'
    if provider=='coinbase':return 'Stale' if age>timedelta(minutes=5) else 'Recently fetched · quote time unknown'
    if age>timedelta(days=4):return 'Stale'
    if provider=='finnhub' and session(q,reference,us_session)=='Closed':return 'Closed market · last quote'
    if age>timedelta(hours=2):return 'Stale'
    if age>timedelta(minutes=5):return 'Delayed'
    return 'Recent timestamp · latency unverified'

def cap_change(previous,current):
    """Only caller-supplied, same-currency actual market cap observations; no price proxy."""
    if any(type(x) not in (int,float) or not math.isfinite(x) or x<=0 for x in (previous,current)):return None
    return current-previous

def view(c,cfg,reference,providers,watch):
    quotes={(r['provider'],r['symbol']):dict(r) for r in c.execute('SELECT * FROM market_quotes')}
    for r in c.execute('SELECT * FROM market'):
        quotes.setdefault(('coinbase',r['symbol']),{'provider':'coinbase','symbol':r['symbol'],'price':r['price'],'change':r['change'],'observed':r['at'],'unit':'USD','basis':'24h rolling; fetch time only','fetched':r['at'],'band':r['band']})
    state=c.execute("SELECT state,fetched FROM market_sessions WHERE provider='finnhub'").fetchone(); state=dict(state) if state else None
    caps={}
    if cfg.get('market_cap_monitoring'):
        for r in c.execute('SELECT * FROM market_cap_observations ORDER BY day DESC'):
            caps.setdefault(r['symbol'],[]).append(dict(r))
    out=[]
    for provider,(_,key,_) in providers.items():
        for symbol in dict.fromkeys(cfg['market_watch'].get(provider,watch[provider])):
            q=quotes.get((provider,symbol),{'provider':provider,'symbol':symbol,'price':None,'change':None,'unit':'','basis':'','observed':None,'fetched':None})
            group,name=asset(provider,symbol,q['unit']); lim=threshold(q,cfg)
            status=quality(q,reference,state) if cfg['provider_enabled'].get(provider,True) else 'Disabled'
            cap=None
            if provider=='finnhub' and group=='Stocks' and cfg['provider_enabled'].get(provider,True):
                entries=caps.get(symbol,[])
                if len(entries)>=2:
                    a=entries[0]; b=next((x for x in entries[1:] if x['day']<a['day'] and x['currency']==a['currency']),None)
                    if b and (reference.date()-datetime.fromisoformat(a['day']).date()).days<=7:
                        change=cap_change(b['value'],a['value'])
                        if change is not None:cap={'change_percent':change/b['value']*100,'raw_change':change,'currency':a['currency'],'start':b['day'],'end':a['day'],'scale':'provider units (scale unverified)'}
            out.append({**q,'group':group,'name':name,'quality':status,'session':session(q,reference,state),'threshold':lim,'priority':score(q['change'],lim),'market_cap_change':cap})
    return out

def legacy_cleanup(c):
    """Only exact old generated Coinbase stories. Preserve publication receipts and flags.
    Retire unsent generated stories, no approval/flag bypass for real news.
    """
    for r in c.execute("SELECT id,title,status FROM stories WHERE source='coinbase'").fetchall():
        if not LEGACY.fullmatch(r['title']):continue
        c.execute("UPDATE stories SET category='Crypto' WHERE id=? AND status NOT IN ('published','sending','unknown')",(r['id'],))
        if r['status'] in ('review','ready','duplicate'):
            c.execute("UPDATE stories SET status='duplicate',approved=0,reason='Superseded legacy quote observation; see Market monitor' WHERE id=?",(r['id'],))


def parse_caps(symbol,payload,reference):
    """Documented Finnhub historical market-cap response. Do not assume monetary scale."""
    if payload.get('symbol')!=symbol or not re.fullmatch(r'[A-Z]{3}',str(payload.get('currency',''))):raise ValueError('market cap identity missing')
    out={}
    for r in payload.get('data',[]):
        try:
            day=datetime.strptime(r['atDate'],'%Y-%m-%d').date();value=float(r['marketCapitalization'])
            if not math.isfinite(value) or value<=0 or day>reference.date():continue
            if day.isoformat() in out and out[day.isoformat()]!=value:raise RuntimeError('conflicting cap observations')
            out[day.isoformat()]=value
        except (ValueError,KeyError,TypeError):continue
    return [(symbol,day,payload['currency'],v) for day,v in sorted(out.items())]
