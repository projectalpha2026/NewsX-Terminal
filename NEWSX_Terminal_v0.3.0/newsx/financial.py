"""Provider calendar adapters; calendar rows are not publishable news evidence."""
import os, json, re, hashlib, math
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from .core import now, stamp, date
from . import upgrade

BASE='https://finnhub.io/api/v1'
KINDS={'earnings':'Earnings','ipo':'IPO','dividends':'Dividends','splits':'Splits','holidays':'Holidays','economic':'Economic'}
DEFAULT_ENABLED={'earnings':True,'ipo':True,'holidays':True,'dividends':False,'splits':False,'economic':False}
INVESTING='investing_economic'

def day(v):
    if not isinstance(v,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',v):raise ValueError('Invalid calendar date')
    return datetime.strptime(v,'%Y-%m-%d').date().isoformat()

def value(v):
    if type(v) in (int,float):return v if math.isfinite(v) else None
    if isinstance(v,str) and v.strip() not in ('','-','—','N/A','null'):return v.strip()[:100]
    return None

def number(v):
    return float(v) if type(v) in (int,float) and math.isfinite(v) else None

def surprise(actual,forecast):
    a,f=number(actual),number(forecast)
    if a is None or f is None:return None
    delta=a-f
    return {'difference':round(delta,8),'percent':round(delta/abs(f)*100,6) if f else None}

def text(v):return str(v or '').strip()[:180]

def row(kind,source,when,title,identity,**extra):
    if not title:raise ValueError('Missing event title')
    ident=hashlib.sha256(json.dumps([source,kind,identity],sort_keys=True).encode()).hexdigest()
    return dict(id=ident,kind=kind,source=source,time=when,title=title,impact='Medium',country='US',actual=None,forecast=None,previous=None,**{})|extra

def rows_for(kind,payload,symbol=None):
    if kind in ('earnings','ipo','holidays'):
        field={'earnings':'earningsCalendar','ipo':'ipoCalendar','holidays':'data'}[kind]
        records=payload.get(field) if isinstance(payload,dict) else None
    else:records=payload
    if not isinstance(records,list):raise ValueError('Unexpected provider response')
    out=[]
    for x in records[:5000]:
        if not isinstance(x,dict):continue
        try:
            when=day(x.get('atDate') if kind=='holidays' else x.get('date'))
            sym=text(x.get('symbol') or symbol); name=text(x.get('name'))
            if kind=='earnings':
                if not sym:continue
                actual=value(x.get('epsActual'));forecast=value(x.get('epsEstimate'))
                rev=value(x.get('revenueActual'));est=value(x.get('revenueEstimate'))
                period=[x.get('year'),x.get('quarter')]; ident=[sym,*period] if all(type(y)==int and y>0 for y in period) else [sym,when]
                out.append(row(kind,'Finnhub earnings',when,sym+' earnings',ident,symbol=sym,session=text(x.get('hour')),actual=actual,forecast=forecast,revenue_actual=rev,revenue_forecast=est,eps_surprise=surprise(actual,forecast),revenue_surprise=surprise(rev,est),reference='Q'+str(period[1])+' '+str(period[0]) if all(type(y)==int for y in period) else None))
            elif kind=='ipo':
                if not (sym or name):continue
                out.append(row(kind,'Finnhub IPO',when,(name or sym)+' IPO',[sym,name,when],symbol=sym,status=text(x.get('status')),exchange=text(x.get('exchange')),price=value(x.get('price')),shares=value(x.get('numberOfShares')),offering_value=value(x.get('totalSharesValue')),country='Unknown'))
            elif kind=='dividends':
                out.append(row(kind,'Finnhub dividends',when,sym+' ex-dividend',[sym,when],symbol=sym,actual=value(x.get('amount')),currency=text(x.get('currency')),pay_date=value(x.get('payDate'))))
            elif kind=='splits':
                out.append(row(kind,'Finnhub splits',when,sym+' stock split',[sym,when],symbol=sym,from_factor=value(x.get('fromFactor')),to_factor=value(x.get('toFactor'))))
            elif kind=='holidays':
                event=text(x.get('eventName') or x.get('name')); trading=text(x.get('tradingHour'))
                if not event:continue
                out.append(row(kind,'Finnhub holidays',when,event,['US',when,event],session=trading,impact='Low'))
        except (ValueError,TypeError,OverflowError):continue
    if records and not out:raise ValueError('No recognized calendar records')
    return out

def te_rows(records,reference):
    if not isinstance(records,list):raise ValueError('Unexpected calendar response')
    out=[]
    for x in records[:5000]:
        try:
            ident=text(x.get('CalendarId') or x.get('CalendarID')); title=text(x['Event']);country=text(x['Country'])
            if not ident or not title or not country:continue
            dt=datetime.fromisoformat(x['Date'].replace('Z','+00:00'))
            if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc) # documented UTC
            precise=str(x.get('DateSpan'))=='0' and len(x['Date'])>10
            when=stamp(dt) if precise else dt.date().isoformat()
            actual=value(x.get('Actual')) if precise and dt<=reference else None
            # Keep provider consensus separate from provider's own projection.
            out.append(row('economic','Trading Economics',when,title,ident,country=country,impact={'1':'Low','2':'Medium','3':'High'}.get(str(x.get('Importance')),'Unknown'),actual=actual,forecast=value(x.get('Forecast')),previous=value(x.get('Previous')),reference=text(x.get('Reference')),agency=text(x.get('Source')),revision=value(x.get('Revised')),last_update=value(x.get('LastUpdate')),precision='timed' if precise else 'estimated'))
        except (ValueError,KeyError,TypeError,AttributeError):continue
    if records and not out:raise ValueError('No recognized economic events')
    return out

def widget_url(v):
    if not isinstance(v,str) or len(v)>1800:return False
    if v=='':return True
    try:
        u=urlsplit(v)
        return u.scheme=='https' and u.netloc=='sslecal2.investing.com' and u.path in ('','/') and bool(u.query) and not u.fragment and not any(ord(c)<32 for c in v)
    except ValueError:return False

def enabled(cfg,kind):return bool(cfg.get('financial_enabled',DEFAULT_ENABLED).get(kind,DEFAULT_ENABLED[kind]))

def save(c,kind,rows,reference):
    # Replace a successful snapshot only. Keep prior snapshot on provider failure.
    c.execute('DELETE FROM financial_events WHERE kind=?',(kind,))
    for r in {r['id']:r for r in rows}.values():
        c.execute('INSERT INTO financial_events VALUES (?,?,?,?,?,?)',(r['id'],kind,r['time'],r['source'],json.dumps(r,allow_nan=False),stamp(reference)))
    upgrade.checked(c,'Financial: '+kind,None,len(rows))

def scan(engine,kind):
    cfg=engine.s.config(); reference=now()
    if not enabled(cfg,kind) or not cfg.get('financial_collection_authorized'):return
    if kind=='economic':key=os.getenv('TRADING_ECONOMICS_API_KEY','').strip()
    else:key=os.getenv('FINNHUB_API_KEY','').strip()
    try:
        if not key:raise ValueError('API key missing')
        start=(reference-timedelta(days=7)).date().isoformat();end=(reference+timedelta(days=35)).date().isoformat()
        if kind=='economic':
            payload=engine.market_client.get('trading_economics','https://api.tradingeconomics.com/calendar/country/All/'+start+'/'+end,{'c':key},ttl=300)
            rows=te_rows(payload,reference)
        else:
            headers={'X-Finnhub-Token':key}; params={'from':start,'to':end}
            if kind in ('earnings','ipo','holidays'):
                endpoint={'earnings':'/calendar/earnings','ipo':'/calendar/ipo','holidays':'/stock/market-holiday'}[kind]
                payload=engine.market_client.get('finnhub',BASE+endpoint,{'exchange':'US'} if kind=='holidays' else params,headers=headers,ttl=300)
                rows=rows_for(kind,payload)
            else:
                endpoint='/stock/dividend' if kind=='dividends' else '/stock/split';rows=[]
                for symbol in cfg.get('financial_symbols',['NVDA','AAPL','MSFT','TSLA']):
                    payload=engine.market_client.get('finnhub',BASE+endpoint,dict(params,symbol=symbol),headers=headers,ttl=3600)
                    rows.extend(rows_for(kind,payload,symbol))
        with engine.lock:
            latest=engine.s.config()
            if not latest.get('financial_collection_authorized') or not enabled(latest,kind):return
            with engine.s.db() as c:save(c,kind,rows,reference)
    except Exception:
        with engine.s.db() as c:upgrade.checked(c,'Financial: '+kind,'API key missing' if not key else 'Provider unavailable, restricted or invalid response')

def view(c,cfg):
    health={r['source']:dict(r) for r in c.execute("SELECT * FROM calendar_checks WHERE source LIKE 'Financial: %'")}
    rows=[]
    if cfg.get('financial_collection_authorized'):
        for r in c.execute('SELECT * FROM financial_events ORDER BY time LIMIT 5000'):
            if not enabled(cfg,r['kind']):continue
            data=json.loads(r['payload']);h=health.get('Financial: '+r['kind'],{});data['fetched']=r['fetched'];data['data_status']='Last successful snapshot (refresh failed)' if h.get('error') else 'Delayed snapshot' if (now()-date(r['fetched'])).total_seconds()>7200 else 'Provider snapshot; not live';rows.append(data)
    return rows
