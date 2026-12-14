"""Conservative headline presentation and measured source latency.
Presentation never grants publication rights or verification. Raw evidence is immutable.
"""
import re, html, hashlib, json, statistics
from datetime import timedelta

PUBLISHERS = ('Reuters','Associated Press','AP News','Bloomberg','CNBC','BBC News','BBC','Financial Times','The Wall Street Journal','The New York Times','The Guardian','MarketWatch','CoinDesk','Cointelegraph','Yahoo Finance','Bureau of Labor Statistics','Bureau of Economic Analysis','Federal Reserve')
SUFFIX = re.compile(r'\s+(?:[-–—|])\s+('+'|'.join(map(re.escape,PUBLISHERS))+r')\.?$',re.I)
AGENCIES={'fed':'Federal Reserve','speeches':'Federal Reserve','bls':'Bureau of Labor Statistics','bea':'Bureau of Economic Analysis'}
TICKERS={'NVDA':'Nvidia','AAPL':'Apple','MSFT':'Microsoft','TSLA':'Tesla','AMZN':'Amazon','META':'Meta Platforms','GOOGL':'Alphabet','AMD':'AMD','AVGO':'Broadcom','BTC':'Bitcoin','ETH':'Ethereum','SOL':'Solana','XRP':'XRP'}

def publisher_suffix(title):
    m=SUFFIX.search(html.unescape(title or ''))
    return m.group(1) if m else ''

def clean_title(title,source='',primary=False):
    text=' '.join(html.unescape(title or '').split())
    m=SUFFIX.search(text)
    if m:
        name=m.group(1); body=text[:m.start()].rstrip(' .')
        if primary and AGENCIES.get(source,'').casefold()==name.casefold():text=body
        # Secondary publisher attribution must not vanish just because it was a suffix.
        elif re.search(r'(?:according to\s+'+re.escape(name)+r'\b|\b'+re.escape(name)+r'\s+(?:reports?|reported|says?|said))',body,re.I):text=body
        else:text=body+', '+name+' reports.'
    return text

def format_money(text):
    return re.sub(r'(\$\s?\d[\d,.]*\s+)(million|billion|trillion)\b',lambda m:m[1]+m[2].upper(),text,flags=re.I)

def add_ticker(text,source):
    # Only enrich when source explicitly contains both an issuer name and its ticker.
    if re.search(r'\$[A-Za-z]',text):return text
    for ticker,name in TICKERS.items():
        if re.search(r'\b'+re.escape(name)+r'\b',source,re.I) and re.search(r'(?<!\w)(?:\$'+ticker+r'\b|\('+ticker+r'\)|\(\$'+ticker+r'\))',source):
            candidate=re.sub(r'\b'+re.escape(name)+r'\b',lambda m:m[0]+' ($'+ticker+')',text,count=1,flags=re.I)
            if candidate!=text:return candidate
    return text

def attribution_ok(text,title):
    name=publisher_suffix(title)
    return not name or bool(re.search(r'\b'+re.escape(name)+r'\b',text,re.I))

def contextual_guard(text,source):
    # These checks reject obvious polarity/uncertainty changes, not prove truth.
    groups=[r'\b(?:not|never|no longer|denies|denied|without)\b',r'\b(?:allegedly|alleged|reportedly|may|might|could|expected|forecast|unconfirmed|proposed|planned|up to|at least|approximately|nearly|about|around)\b']
    for pattern in groups:
        original=re.findall(pattern,source,re.I)
        if original and not re.search(pattern,text,re.I):return False
    for symbol in re.findall(r'\$([A-Za-z][A-Za-z0-9]*)',text):
        if not re.search(r'(?<!\w)\$?'+re.escape(symbol)+r'\b',source):return False
    return True

def cache_key(row,cfg,model):
    payload=['editorial-v0281',row['source'],row['title'],row['summary'],cfg.get('ai_provider'),model,cfg.get('editorial_style','')]
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False).encode()).hexdigest()

def latency_stats(rows,parse):
    values=[]
    for row in rows:
        p,d=parse(row['published']),parse(row['detected'])
        if p and d and d>=p:values.append((d-p).total_seconds())
    return (len(values),round(statistics.median(values),2) if values else None)

# Display only: never pass this representation to the publishing API.
REPORT_SUFFIX = re.compile(r"\s*,\s*("+'|'.join(map(re.escape,PUBLISHERS))+r")\s+(?:reports?|reported)\.?$",re.I)
def display_title(text):
    text=' '.join(html.unescape(text or '').split())
    m=REPORT_SUFFIX.search(text) or SUFFIX.search(text)
    if m:
        text=text[:m.start()].rstrip(' ,.;')
        if text and text[-1] not in '.!?':text+='.'
    return format_money(text)

def public_attribution_ok(text,title,stored=''):
    m=REPORT_SUFFIX.search(stored or '') or REPORT_SUFFIX.search(title or '')
    name=publisher_suffix(title) or (m.group(1) if m else '')
    return not name or bool(re.search(r'\b'+re.escape(name)+r'\b',text,re.I))

def scan_interval(base,configured,failures=0):
    interval=max(base,configured)
    return max(interval,min(3600,interval*2**min(max(0,failures),5)))
