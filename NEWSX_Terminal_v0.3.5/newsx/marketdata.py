"""Read-only provider adapters. No market quote grants publication rights."""
import math, os, time, threading, json
from datetime import datetime, timezone, timedelta
from .core import stamp, now, date
from defusedxml import ElementTree as ET

PROVIDERS = {'coinbase':('Coinbase',None,60),'finnhub':('Finnhub','FINNHUB_API_KEY',300),'twelve':('Twelve Data','TWELVE_DATA_API_KEY',1800),'fred':('FRED','FRED_API_KEY',3600),'eia':('EIA','EIA_API_KEY',3600),'treasury':('US Treasury',None,3600),'nyfed':('New York Fed',None,3600)}
DEFAULT_WATCH={'coinbase':['BTC-USD','ETH-USD','SOL-USD','XRP-USD','DOGE-USD','ADA-USD'],'finnhub':['SPY','QQQ','DIA','IWM','NVDA','AAPL','MSFT','TSLA','COIN','GLD','USO','TLT','AMD','AVGO','AMZN','META','GOOGL','JPM','XOM','IBIT','PLTR','FBTC','ETHA'],'twelve':['EUR/USD','USD/JPY','GBP/USD','XAU/USD','XAG/USD','USD/CAD','AUD/USD','USD/CHF','USD/CNY','NDX','N225','DAX','HSI','DXY'],'fred':['VIXCLS','DGS2','DGS10','DGS30','DTWEXBGS','DCOILWTICO','DCOILBRENTEU','SP500','NASDAQCOM','DJIA','DEXJPUS','DHHNGSP'],'eia':['PET.WCESTUS1.W','PET.RWTC.W'],'treasury':['BC_2YEAR','BC_10YEAR','BC_30YEAR'],'nyfed':['SOFR','EFFR']}
# FRED series are observation-date data, not live quotes. Explicit units for each.
FRED_UNITS={'DGS2':'rate %','DGS10':'rate %','DGS30':'rate %','VIXCLS':'index','DTWEXBGS':'index','DCOILWTICO':'USD/barrel','DCOILBRENTEU':'USD/barrel','SP500':'index','NASDAQCOM':'index','DJIA':'index','DEXJPUS':'JPY/USD','DHHNGSP':'USD/MMBtu'}

def num(v):
    n=float(v)
    if not math.isfinite(n):raise ValueError('nonfinite value')
    return n

def quote(symbol, value, previous, observed, unit, basis, provider):
    v,p=num(value),num(previous)
    delta=(v-p)*100 if unit=='rate %' else ((v-p)/abs(p)*100 if p else None)
    return dict(symbol=symbol,price=v,change=delta,observed=observed,unit=unit,basis=basis,provider=provider)

def unix(v):
    t=datetime.fromtimestamp(int(v),timezone.utc)
    if t.year<2000 or t>now()+timedelta(minutes=2):raise ValueError('invalid timestamp')
    return stamp(t)

def parse_finnhub(symbol,d):
    if num(d['c'])<=0 or num(d['pc'])<=0:raise ValueError('empty quote')
    return quote(symbol,d['c'],d['pc'],unix(d['t']),'USD','previous close','finnhub')

def parse_twelve(symbol,d):
    if d.get('status')=='error' or d.get('code'):raise ValueError('provider refused quote')
    if symbol in ('NDX','N225','DAX','HSI','DXY') and (str(d.get('symbol','')).upper()!=symbol or str(d.get('type','')).lower() not in ('index','stock index')):raise ValueError('index identity not confirmed')
    if d.get('symbol') and str(d['symbol']).upper()!=symbol.upper():raise ValueError('symbol identity mismatch')
    if num(d['close'])<=0 or num(d['previous_close'])<=0:raise ValueError('empty quote')
    observed=unix(d['last_quote_at']) if d.get('last_quote_at') else str(d['datetime'])[:10]
    if len(observed)==10:datetime.strptime(observed,'%Y-%m-%d')
    return quote(symbol,d['close'],d['previous_close'],observed,d.get('currency') or 'quote currency','previous close','twelve')

def observations(symbol,rows,provider,unit,period='date',value='value'):
    good=[]
    for r in rows:
        try:
            n=num(r[value]); day=str(r[period])[:10]; datetime.strptime(day,'%Y-%m-%d');good.append((day,n))
        except (ValueError,TypeError,KeyError):continue
    good=sorted(dict(good).items(),reverse=True)
    if len(good)<2:raise ValueError('insufficient observations')
    return quote(symbol,good[0][1],good[1][1],good[0][0],unit,'previous observation',provider)

def treasury(raw,symbols):
    root=ET.fromstring(raw); rows=[]
    for item in root.iter():
        if item.tag.rsplit('}',1)[-1]=='properties':rows.append({x.tag.rsplit('}',1)[-1]:x.text for x in item})
    for s in symbols:
        yield observations(s,rows,'treasury','rate %','NEW_DATE',s)

class Client:
    """Provider-wide pacing, successful-response TTL, cooldown on failures; no secret-bearing errors."""
    def __init__(self,fetch):self.fetch=fetch;self.cache={};self.next={};self.block={};self.endpoint_block={};self.daily={};self.lock=threading.Lock()
    def get(self,provider,url,params=None,headers=None,ttl=60,with_time=False):
        # Cache key contains parameter values only in process memory, never logged.
        key=(provider,url,tuple(sorted((params or {}).items())))
        restriction_key=(provider,url,(params or {}).get('symbol')) if url in ('https://api.twelvedata.com/quote','https://finnhub.io/api/v1/quote') else (provider,url)
        with self.lock:
            t=time.monotonic(); entry=self.cache.get(key)
            if entry and t-entry[0]<ttl:return (entry[1],entry[2]) if with_time else entry[1]
            if t<self.block.get(provider,0):raise RuntimeError('provider cooling down')
            if t<self.endpoint_block.get(restriction_key,0):
                if len(restriction_key)==3:raise ValueError('provider symbol cooling down')
                raise RuntimeError('provider cooling down')
            day=now().date().isoformat(); count=self.daily.get((provider,day),0)
            if provider=='twelve' and count>=700:raise RuntimeError('configured daily request cap reached')
            self.daily={k:v for k,v in self.daily.items() if k[1]==day};self.daily[(provider,day)]=count+1
            delay=max(0,self.next.get(provider,0)-t); self.next[provider]=t+delay+(8 if provider=='twelve' else 2)
        if delay:time.sleep(delay)
        try:
            raw,_=self.fetch(url,headers,params)
            if raw is None:raise ValueError('empty response')
            if provider!='treasury':
                data=json.loads(raw)
                if isinstance(data,dict) and (data.get('status')=='error' or data.get('error') or data.get('error_code') or data.get('code')):
                    if str(data.get('code')) in ('400','404'):raise ValueError('provider symbol refused')
                    raise RuntimeError('provider refused request')
            else:data=raw
        except Exception as exc:
            if str(exc)=='HTTP 403':
                with self.lock:self.endpoint_block[restriction_key]=time.monotonic()+900
                if len(restriction_key)==3:raise ValueError('provider symbol restricted') from None
                raise RuntimeError('provider endpoint restricted') from None
            if str(exc) in ('HTTP 400','HTTP 404','provider symbol refused'):
                raise ValueError('provider symbol refused') from None
            with self.lock:self.block[provider]=time.monotonic()+300
            raise RuntimeError('provider request failed or throttled') from None
        with self.lock:
            if len(self.cache)>512:self.cache.clear()
            observed_at=stamp()
            self.cache[key]=(time.monotonic(),data,observed_at)
        return (data,observed_at) if with_time else data
    def paced_redirect(self,url,**kwargs):
        # Additional Finnhub redirects share existing provider-wide pacing.
        import requests
        with self.lock:
            t=time.monotonic()
            if t<self.block.get('finnhub',0):raise RuntimeError('provider cooling down')
            delay=max(0,self.next.get('finnhub',0)-t);self.next['finnhub']=t+delay+2
        if delay:time.sleep(delay)
        return requests.get(url,**kwargs)
    def read(self,provider,symbols):
        name,key,ttl=PROVIDERS[provider]; token=os.getenv(key,'').strip() if key else ''
        if key and not token:raise RuntimeError('API key not configured')
        if provider=='treasury':
            url='https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml'
            for r in treasury(self.get(provider,url,{'data':'daily_treasury_yield_curve','field_tdr_date_value':str(now().year)},ttl=ttl),symbols):yield r
            return
        for s in symbols:
            if provider=='coinbase':
                if not __import__('re').fullmatch(r'[A-Z0-9]{1,12}-USD',s):raise ValueError('invalid Coinbase product')
                d,fetched=self.get(provider,'https://api.exchange.coinbase.com/products/'+s+'/stats',ttl=ttl,with_time=True)
                if num(d['last'])<=0 or num(d['open'])<=0:raise ValueError('empty quote')
                yield quote(s,d['last'],d['open'],fetched,'USD','24h rolling; fetch time only','coinbase')
            elif provider=='finnhub':yield parse_finnhub(s,self.get(provider,'https://finnhub.io/api/v1/quote',{'symbol':s},headers={'X-Finnhub-Token':token},ttl=ttl))
            elif provider=='twelve':yield parse_twelve(s,self.get(provider,'https://api.twelvedata.com/quote',{'symbol':s,'apikey':token},ttl=ttl))
            elif provider=='fred':
                d=self.get(provider,'https://api.stlouisfed.org/fred/series/observations',{'series_id':s,'api_key':token,'file_type':'json','sort_order':'desc','limit':10},ttl=ttl)
                yield observations(s,d['observations'],provider,FRED_UNITS.get(s,'provider units'))
            elif provider=='eia':
                d=self.get(provider,'https://api.eia.gov/v2/seriesid/'+s,{'api_key':token,'length':5,'sort[0][column]':'period','sort[0][direction]':'desc'},ttl=ttl)
                rows=d['response']['data'];yield observations(s,rows,provider,rows[0]['units'] if 'units' in rows[0] else rows[0].get('unit','provider units'),'period')
            elif provider=='nyfed':
                if s not in ('SOFR','EFFR'):raise ValueError('unsupported NY Fed rate')
                d=self.get(provider,'https://markets.newyorkfed.org/api/rates/'+('secured/sofr' if s=='SOFR' else 'unsecured/effr')+'/last/5.json',ttl=ttl)
                yield observations(s,d['refRates'],provider,'rate %','effectiveDate','percentRate')
