"""Fail-closed editorial intelligence. Similarity is a signal, not a fact check."""
import re, hashlib, json, math, unicodedata
from datetime import timedelta
from difflib import SequenceMatcher, unified_diff
from urllib.parse import urlsplit
from . import editorial

# Same agency feeds share one provenance group. Discovery/aggregators never count.
ORIGINS={
 'fed':('federal-reserve','federalreserve.gov'),'speeches':('federal-reserve','federalreserve.gov'),
 'bls':('bls','bls.gov'),'bea':('bea','bea.gov'),'ecb':('ecb','ecb.europa.eu'),
 'boe':('boe','bankofengland.co.uk'),'boj':('boj','boj.or.jp'),'boc':('boc','bankofcanada.ca'),
 'rba':('rba','rba.gov.au'),'rba_speeches':('rba','rba.gov.au'),
 'fed_testimony':('federal-reserve','federalreserve.gov'),'fed_regulation':('federal-reserve','federalreserve.gov'),
 'sec_suspensions':('sec','sec.gov'),'sec_statements':('sec','sec.gov'),
 'sec':('sec','sec.gov'),'sec_litigation':('sec','sec.gov'),'un':('un','un.org'),
}
SENSITIVE=re.compile(r'\b(?:kill\w*|dead|death\w*|attack\w*|shoot\w*|fraud|alleg\w*|rape|assault|war|invasion|terror\w*|arrest\w*|lawsuit|sue[ds]?|charg(?:e[ds]?|ing)|accus\w*|sanction\w*|rumou?r\w*|reportedly|unconfirmed|may|might|could|expected|forecast|predict\w*|claim\w*|den(?:y|ies|ied)|not|never|no|correction|corrected|revised|revision|retract\w*)\b',re.I)
STOP=set('the a an of in on at to for with and as from by is are was were has have had just breaking'.split())
def canonical(s):
    return ' '.join(unicodedata.normalize('NFC',s).casefold().split()).rstrip('.')
def fingerprint(s):return hashlib.sha256(canonical(s).encode()).hexdigest()
def signature(s):
    # Preserve sign, magnitude, unit, order and decimal precision. Conservative false negatives.
    return [' '.join(n.replace('−','-').split()) for n in re.findall(r'(?<!\w)[+−-]?\$?\d[\d,]*(?:\.\d+)?(?:\s*(?:%|basis points?|bps|million|billion|trillion|percent))?',s.casefold())]
def token_set(s):return set(re.findall(r'[\w]+',canonical(s)))-STOP
def similarity(a,b):
    x,y=token_set(a),token_set(b)
    return len(x&y)/max(1,len(x|y)) if min(len(x),len(y))>=4 else 0.0
def possible_conflict(a,b):
    if similarity(a,b)<.65:return False
    return signature(a)!=signature(b) or bool(re.search(r'\b(?:not|no|never|denies)\b',a,re.I))!=bool(re.search(r'\b(?:not|no|never|denies)\b',b,re.I)) or any(re.search(r'\b'+x+r'\b',a,re.I) and re.search(r'\b'+y+r'\b',b,re.I) or re.search(r'\b'+y+r'\b',a,re.I) and re.search(r'\b'+x+r'\b',b,re.I) for x,y in [('rises','falls'),('raises','lowers'),('approves','rejects'),('increases','decreases'),('wins','loses')])
def near_duplicate(a,b):
    if possible_conflict(a,b) or signature(a)!=signature(b):return False
    if similarity(a,b)>=.86 and SequenceMatcher(None,canonical(a),canonical(b)).ratio()>=.77:return True
    # Narrow domain synonym normalization, not general-purpose semantic inference.
    def aliases(t):
        t=canonical(t)
        for pattern,replacement in [(r'\b(?:hikes|raises)\b','raises'),(r'\b(?:cuts|lowers)\b','lowers'),(r'\b(?:acquires|purchases)\b','acquires'),(r'\b(?:jobless rate|unemployment rate)\b','unemployment rate'),(r'\b(?:basis points|bps)\b','basis points')]:t=re.sub(pattern,replacement,t)
        return t
    x,y=aliases(a),aliases(b)
    return x==y and len(token_set(x))>=5

def trusted_origin(source,url):
    pair=ORIGINS.get(source)
    if not pair:return None
    try:
        u=urlsplit(url); h=u.hostname or ''
        if u.scheme=='https' and not u.username and not u.password and u.port in (None,443) and (h==pair[1] or h.endswith('.'+pair[1])):return pair[0]
    except ValueError:pass
    return None

def evidence_title(row):
    # Only factual, declarative, unquoted, sufficiently specific headline text.
    t=row['title'].strip()
    suffix=editorial.publisher_suffix(t)
    if suffix and suffix.casefold()!=editorial.AGENCIES.get(row['source'],'').casefold():return None
    if SENSITIVE.search(t) or re.search(r'[?"“”]',t) or len(token_set(t))<5:return None
    if not re.search(r'\b(?:announces|raises|lowers|holds|launches|opens|closes|signs|publishes|releases|approves|issues|increases|decreases|cuts|expands|agrees|reaches|reports|completes)\b',t,re.I):return None
    # Do not turn titles into statements with new wording or inferred causation.
    return canonical(t)

def eligible_pair(a,b,cfg,enabled,reference,parse_date,freshness):
    if not cfg.get('multi_source_auto'):return False
    groups=[]
    for r in (a,b):
        sid=r['source']; group=trusted_origin(sid,r['url']); dt=parse_date(r['published'])
        if not group or not enabled.get(sid) or not cfg.get('source_publication',{}).get(sid) or not cfg.get('source_first_party',{}).get(sid):return False
        if not dt or not reference-timedelta(minutes=freshness(cfg,sid,r['category']))<=dt<=reference+timedelta(minutes=2):return False
        if r['status'] in ('stale','rejected','failed','unknown','sending','published'):return False
        if re.search(r'\b(?:joint statement|joint release|joint announcement|in a joint|according to|reuters|associated press|syndicated|via newswire)\b',r['summary'][:3000],re.I):return False
        groups.append(group)
    return groups[0]!=groups[1] and canonical(a['url'])!=canonical(b['url']) and bool(evidence_title(a)) and evidence_title(a)==evidence_title(b)

# Versioned observations; no inferred reporting periods or consensus.
MONTHS='January February March April May June July August September October November December'.split()
def macro_observation(source,title,headline,evidence):
    if source not in ('bls','bea'):return None
    t=title+' '+evidence
    period=None
    m=re.search(r'\b('+'|'.join(MONTHS)+r')\s+(20\d\d)\b',t,re.I)
    if m:period=f'{m[2]}-{MONTHS.index(m[1].capitalize())+1:02}'
    q=re.search(r'\b(first|second|third|fourth) quarter (?:of )?(20\d\d)',t,re.I)
    if q:period=q[2]+'-Q'+str(['first','second','third','fourth'].index(q[1].lower())+1)
    if not period:return None
    specs=[('CPI_YOY',r'CPI inflation is (-?\d+(?:\.\d+)?)%','% YoY',1),('PCE_YOY',r'PCE inflation is (-?\d+(?:\.\d+)?)%','% YoY',1),('NFP',r'payrolls (rise|fall) by ([\d,]+)','jobs',2),('PPI_MOM',r'producer prices (rise|fall) (\d+(?:\.\d+)?)%','% MoM',2),('GDP_ANNUAL',r'GDP (grows|contracts) at a (\d+(?:\.\d+)?)%','% annualized',2),('UNEMPLOYMENT',r'unemployment rate (?:is|stands at) (\d+(?:\.\d+)?)%','%',1)]
    for key,pattern,unit,idx in specs:
        m=re.search(pattern,headline,re.I)
        if m:
            value=float(m[idx].replace(',',''))*(-1 if idx==2 and m[1].lower() in ('fall','contracts') else 1)
            if math.isfinite(value):return key,period,unit,value
    return None

def statement_diff(previous,current):
    # Sentence-level literal differences, not a sentiment prediction.
    split=lambda x:[s.strip() for s in re.split(r'(?<=[.!?])\s+(?=[A-Z])',x) if s.strip()]
    return '\n'.join(unified_diff(split(previous),split(current),fromfile='previous',tofile='current',lineterm='',n=0))[:18000]

def record_intelligence(c,row,body,stamp,now):
    obs=macro_observation(row['source'],row['title'],row['headline'] or '',row['evidence'] or '') if row['evidence'] and trusted_origin(row['source'],row['url']) else None
    if obs:
        key,period,unit,value=obs
        old=c.execute('SELECT story,actual FROM macro_observations WHERE series=? AND period=? AND unit=? ORDER BY story DESC LIMIT 1',(key,period,unit)).fetchone()
        if old and old['actual']!=value:
            flag(c,row['id'],old['story'],'revision','Official same-period observation changed',stamp())
            previous=c.execute('SELECT source,url,published,evidence,status FROM stories WHERE id=?',(old['story'],)).fetchone()
            if previous and previous['source']==row['source'] and trusted_origin(previous['source'],previous['url']) and previous['evidence'] and row['published'] and previous['published'] and row['published']>previous['published']:
                c.execute("UPDATE stories SET status='superseded',approved=0,reason='Newer official same-period vintage requires review' WHERE id=? AND status IN ('ready','review','duplicate')",(old['story'],))
        forecast=c.execute('SELECT value,source,recorded FROM forecasts WHERE series=? AND period=? AND unit=? AND recorded<?',(key,period,unit,row['published'])).fetchone()
        c.execute('INSERT INTO macro_observations(story,series,period,unit,actual,previous_vintage,forecast,surprise,forecast_source) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',(row['id'],key,period,unit,value,old['actual'] if old else None,forecast['value'] if forecast else None,round(value-forecast['value'],10) if forecast else None,forecast['source'] if forecast else None))
    if row['source']=='fed' and row['evidence'] and 'fomc statement' in row['title'].lower() and body and trusted_origin('fed',row['url']):
        old=c.execute('SELECT story,body FROM fomc_statements WHERE published<? ORDER BY published DESC,story DESC LIMIT 1',(row['published'],)).fetchone()
        c.execute('INSERT INTO fomc_statements(story,published,body,diff) VALUES (?,?,?,?) ON CONFLICT DO NOTHING',(row['id'],row['published'],body,statement_diff(old['body'],body) if old else None))

def flag(c,new,old,kind,reason,at):
    # Symmetric conflict pairs have one ledger relationship, including historical reverse orientation.
    if kind=='conflict' and new!=old and c.execute('SELECT 1 FROM editorial_flags WHERE story=? AND related=? AND kind=?',(old,new,kind)).fetchone():new,old=old,new
    c.execute('INSERT INTO editorial_flags(story,related,kind,reason,created) VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING',(new,old,kind,reason,at))
    if not c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? AND related=? AND kind=?',(new,old,kind)).fetchone():return
    # Never mutate published receipts. Unsent work must be reevaluated.
    for sid in (new,old):
        c.execute("UPDATE stories SET status='review',approved=0,reason=? WHERE id=? AND status IN ('ready','review')",(reason,sid))

def promote(c,new_id,cfg,stamp,now,parse_date,freshness,format_headline,publishable):
    a=c.execute('SELECT * FROM stories WHERE id=?',(new_id,)).fetchone()
    if not a or a['status'] not in ('review','duplicate') or a['evidence'] or a['approved']:return
    if c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(new_id,new_id)).fetchone():return
    enabled={r['id']:bool(r['enabled']) for r in c.execute('SELECT id,enabled FROM sources')}
    for b in c.execute("SELECT * FROM stories WHERE id<>? AND published>=? AND status IN ('review','duplicate','ready') ORDER BY id LIMIT 500",(new_id,stamp(now()-timedelta(minutes=cfg['max_age'])))).fetchall():
        if b['evidence'] or b['approved'] or not eligible_pair(a,b,cfg,enabled,now(),parse_date,freshness):continue
        if c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(b['id'],b['id'])).fetchone():continue
        # Reuse one canonical row; hold duplicate copies. Do not call AI for autonomous text.
        winner,other=sorted([a,b],key=lambda r:r['id']); score=min(100,max(a['score'],b['score'])+10)
        if score<cfg['importance']:continue
        headline=format_headline(winner['title'],score>=90)
        if not publishable(headline):continue
        c.execute("UPDATE stories SET headline=?,score=?,status='ready',reason='Matching first-party assertions; operator-attested independent origins',evidence=? WHERE id=?",(headline,score,'corroborated:'+str(other['id']),winner['id']))
        c.execute("UPDATE stories SET status='duplicate',reason='Corroboration evidence for story '+CAST(? AS TEXT) WHERE id=?",(winner['id'],other['id']))
        c.execute('INSERT INTO story_links VALUES (?,?,?) ON CONFLICT DO NOTHING',(winner['id'],other['id'],'matching first-party assertion'))
        return


def semantic_candidate(a,b):
    # Local domain phrase normalization for review suggestions only, not independent verification.
    def concepts(t):
        t=canonical(t)
        for pat,val in [(r'\bfederal reserve\b|\bfed\b','federalreserve'),(r'\binterest rates?\b|\bpolicy rates?\b','policyrate'),(r'\b(?:hikes?|raises?|increases?)\b','raise'),(r'\b(?:cuts?|lowers?|reduces?)\b','lower'),(r'\b(?:acquires?|purchases?|buys?)\b','acquire'),(r'\b(?:jobless rate|unemployment rate)\b','unemploymentrate'),(r'\b(?:shares|stocks)\b','shares'),(r'\b(?:slumps?|plunges?|drops?|falls?)\b','fall'),(r'\b(?:surges?|jumps?|climbs?|rises?)\b','rise'),(r'\b(?:consumer price index|cpi)\b','consumerpriceindex'),(r'\b(?:gross domestic product|gdp)\b','grossdomesticproduct'),(r'\b(?:nonfarm payrolls|non-farm payrolls|nfp)\b','nonfarmpayrolls'),(r'\b(?:profits|earnings)\b','earnings'),(r'\b(?:basis points|bps)\b','basispoints')]:t=re.sub(pat,val,t)
        return token_set(t)
    x,y=concepts(a),concepts(b)
    return min(len(x),len(y))>=4 and len(x&y)/max(1,len(x|y))>=.80
