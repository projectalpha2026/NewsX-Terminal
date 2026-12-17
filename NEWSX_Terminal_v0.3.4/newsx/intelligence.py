"""Conservative lexical story matching and macro utilities. Never certifies a claim."""
import re, math
from difflib import SequenceMatcher
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
STOP=set('a an the in on of at to for by and as is are was were says said just breaking new report reports reportedly'.split())
CATEGORIES=['Global News','Economics','Federal Reserve','Crypto','Stock Markets','Politics','Geopolitics','AI & Technology','Corporate News','Commodities','Trending News']
CATEGORY_MAP={'Global':'Global News','Macro':'Economics','Fed':'Federal Reserve','Crypto':'Crypto','Markets':'Stock Markets','Politics':'Politics','Geopolitics':'Geopolitics','Technology':'AI & Technology','Corporate':'Corporate News','Commodities':'Commodities','Central banks':'Economics','Trending':'Trending News'}
def tokens(s):
    return set(re.findall(r'\b[a-z0-9]+\b',s.lower()))-STOP
def numbers(s):return re.findall(r'(?<!\w)[+-]?\d[\d,]*(?:\.\d+)?',s)
def related(a,b):
    x,y=tokens(a),tokens(b)
    return len(x&y)>=4 and len(x&y)/max(1,len(x|y))>=.65
def conflict(a,b):return related(a,b) and bool(numbers(a) and numbers(b) and numbers(a)!=numbers(b))
def publisher(url):
    return (urlsplit(url).hostname or '').lower().removeprefix('www.')
def parse_fomc(raw,reference):
    """Meeting dates only. Never infer decision time or whether a vote occurs."""
    soup=BeautifulSoup(raw,'html.parser'); out=[]
    for panel in soup.select('.panel'):
        heading=panel.select_one('.panel-heading')
        m=re.search(r'(20\d{2})\s+FOMC Meetings',heading.get_text(' ',strip=True) if heading else '',re.I)
        if not m:continue
        year=int(m[1])
        for row in panel.select('.fomc-meeting'):
            month=row.select_one('.fomc-meeting__month'); day=row.select_one('.fomc-meeting__date')
            if not month or not day:continue
            mo=month.get_text(' ',strip=True); ds=day.get_text(' ',strip=True)
            if '/' in mo:continue # cross-month ranges require separate explicit parsing
            match=re.fullmatch(r'(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?\s*\*?',ds)
            if not match:continue
            try:d=datetime.strptime(f'{year} {mo} {match[2] or match[1]}','%Y %B %d').replace(tzinfo=ZoneInfo('America/New_York'))
            except ValueError:continue
            if d.date()>=reference.astimezone(ZoneInfo('America/New_York')).date():out.append((d.date().isoformat(),f'FOMC meeting ends · {mo} {ds} · time not confirmed'))
    return sorted(set(out))
def surprise(actual,forecast):
    if actual is None or forecast is None:return None
    if not all(math.isfinite(v) for v in (actual,forecast)):raise ValueError('non-finite value')
    return actual-forecast
