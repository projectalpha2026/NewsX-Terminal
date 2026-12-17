"""Trusted single-source policy. Source authenticity is not independent truth verification.
Only an allowlisted origin and explicitly authorized publication can enter this lane.
No arbitrary article URLs are fetched. Optional provider redirect resolution is bounded.
"""
import re
from datetime import timedelta
from urllib.parse import urlsplit, parse_qs
from . import autonomy as au, editorial

PUBLISHERS={'Reuters':'reuters.com','Bloomberg':'bloomberg.com','Associated Press':'apnews.com','CNBC':'cnbc.com'}
# Broader than the ordinary news risk gate: ambiguous claims remain human-reviewed.
RISK=re.compile(r'\b(?:kill\w*|dead|death\w*|attack\w*|shoot\w*|fraud|alleg\w*|rape|assault|war|invasion|terror\w*|arrest\w*|lawsuit|sue[ds]?|charg(?:e[ds]?|ing)|accus\w*|rumou?r\w*|reportedly|unconfirmed|may|might|could|expected|forecast|predict\w*|claim\w*|den(?:y|ies|ied)|correction|corrected|revised|revision|retract\w*|sources say|officials say|according to|anonymous|investigat\w*|ceasefire|hostage\w*|election\w*)\b',re.I)
VERB=re.compile(r'\b(?:announces?|announced|raises?|raised|lowers?|lowered|holds?|held|launch(?:es|ed)|opens?|opened|closes?|closed|signs?|signed|publishes|published|releases?|released|approves?|approved|issues?|issued|increases?|increased|decreases?|decreased|cuts?|expands?|expanded|agrees?|agreed|reports?|reported|completes?|completed|says|said|urges?|urged|rises?|rose|falls?|fell|reaches?|reached|acquires?|acquired|posts?|posted|unveils?|unveiled|introduces?|introduced|maintains?|maintained|votes?|voted|keeps?|kept|extends?|extended|retains?|retained|surges?|surged|slips?|slipped|gains?|gained|drops?|dropped|climbs?|climbed|declines?|declined|advances?|advanced|rebounds?|rebounded|edges?|edged|pares?|pared|settles?|settled|ends?|ended|pauses?|paused|resumes?|resumed|wins?|won|loses?|lost|rejects?|rejected|appoints?|appointed|files?|filed|lists?|listed|prices?|priced|buys?|bought|sells?|sold|invests?|invested|repurchases?|repurchased|hikes?|hiked|remains?|remained)\b',re.I)

def identity(row,reported,origin_url=None):
    if au.trusted_origin(row['source'],row['url']):return 'official'
    if row['source']!='finnhub_news':return None
    name=next((n for n in PUBLISHERS if n.casefold()==str(reported or '').strip().casefold()),None)
    if not name:return None
    try:
        u=urlsplit(origin_url or row['url']); host=u.hostname or ''; domain=PUBLISHERS[name]
        if u.scheme!='https' or u.username or u.password or u.port not in (None,443) or not (host==domain or host.endswith('.'+domain)) or not u.path.strip('/'):return None
    except ValueError:return None
    suffix=editorial.publisher_suffix(row['title'])
    reported_suffix=editorial.REPORT_SUFFIX.search(row['title'])
    if (suffix and suffix.casefold()!=name.casefold()) or (reported_suffix and reported_suffix.group(1).casefold()!=name.casefold()):return None
    return name

def identity_for(c,row):
    v=c.execute('SELECT publisher,origin_url FROM publisher_metadata WHERE story=?',(row['id'],)).fetchone()
    return identity(row,v['publisher'] if v else '',v['origin_url'] if v else None)


def provider_redirect(url,request):
    # Resolve a known Finnhub redirect only. Never follow to the destination or accept arbitrary URLs.
    try:
        u=urlsplit(url); args=parse_qs(u.query,strict_parsing=True)
        if u.scheme!='https' or u.hostname!='finnhub.io' or u.username or u.password or u.port not in (None,443) or u.path!='/api/news' or u.fragment or set(args)!={'id'} or len(args['id'])!=1 or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',args['id'][0]):return None
        with request(url,timeout=(3,5),allow_redirects=False,stream=True) as res:
            if res.status_code in (301,302,303,307,308):return res.headers.get('Location','')[:2000] or None
    except Exception:pass
    return None

def base_text(row,name):
    t=editorial.display_title(row['title']).strip().rstrip(' .')
    if name=='official':
        suffix=editorial.publisher_suffix(row['title'])
        if suffix and suffix.casefold()!=editorial.AGENCIES.get(row['source'],'').casefold():return None
    return editorial.format_money(t)

# The Bank of England's official decision title itself can be evidence for the rate.
# Require the exact decision template, explicit value, and official origin. Never infer a change size.
BOE_RATE=re.compile(r'^(?:BoE:\s*)?Bank Rate (maintained at|increased to|reduced to|raised to|lowered to|held at) (\d{1,2}(?:\.\d{1,4})?)\s*%\s*[-–—]\s*(January|February|March|April|May|June|July|August|September|October|November|December) (20\d{2}) Monetary Policy Summary and Minutes\.?$',re.I)

def boe_decision(row,dt):
    if row['source']!='boe' or not au.trusted_origin('boe',row['url']):return None
    m=BOE_RATE.fullmatch(row['title'].strip())
    if not m or m[3].lower()!=dt.strftime('%B').lower() or int(m[4])!=dt.year:return None
    # A source correction, retraction or explicit uncertainty still requires review.
    if re.search(r'\b(?:correction|corrected|revised|revision|retract\w*|unconfirmed|erratum)\b',row['summary'] or '',re.I):return None
    return 'Bank of England: Bank Rate '+m[1].lower()+' '+m[2]+'% ('+m[3].capitalize()+' '+m[4]+' decision)'

def assessment(c,row,cfg,reference,parse,freshness,publishable,format_headline,extract,draft=None):
    """Return (candidate, reason). Recomputed on every send; no cached approval bypass."""
    if not cfg.get('trusted_single_source') or not cfg.get('auto_editorial_approval'):return None,'Trusted auto-approval disabled'
    if row['status'] not in ('review','ready','published'):return None,'Not eligible for trusted approval'
    if row['approved']:return None,'Operator-approved story uses existing path'
    if row['evidence'] and not row['evidence'].startswith('trusted:'):return None,'Existing verification path'
    sid=row['source']; dt=parse(row['published']); age=(reference-dt).total_seconds() if dt else None
    if age is None or age< -120 or age>freshness(cfg,sid,row['category'])*60:return None,'Publication timestamp outside freshness window'
    enabled=c.execute('SELECT enabled FROM sources WHERE id=?',(sid,)).fetchone()
    if not enabled or not enabled['enabled']:return None,'Source disabled'
    if not cfg.get('source_publication',{}).get(sid,sid in ('fed','bls','bea')):return None,'Source publication rights not authorized'
    from .intelligence import CATEGORY_MAP
    if CATEGORY_MAP.get(row['category'],'Global News') not in cfg['categories'] or row['score']<cfg['importance']:return None,'Category disabled or importance below threshold'
    name=identity_for(c,row)
    if not name:return None,'Publisher identity not confirmed from provider metadata and original HTTPS domain'
    if name!='official' and not cfg.get('trusted_publisher_rights',{}).get(name):return None,'Publisher-specific automated publication rights not attested: '+name
    if c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(row['id'],row['id'])).fetchone():return None,'Conflicting, corrected or revised report; review required'
    if c.execute("SELECT 1 FROM stories WHERE source=? AND url=? AND id<>? AND published>? AND status NOT IN ('duplicate','rejected') LIMIT 1",(sid,row['url'],row['id'],row['published'])).fetchone():return None,'Newer source version exists'
    # Use the headline only as a reported assertion. Summary flags are deliberately conservative.
    decision=boe_decision(row,dt) if name=='official' else None
    # An exact official decision title can coexist with forward-looking commentary.
    # Only ignore forecast/modality words in that narrow path; other risk terms still hold.
    summary=(row['summary'] or '')[:3000]
    if decision:summary=re.sub(r'\b(?:may|might|could|expected|forecast|predict\w*)\b','',summary,flags=re.I)
    if RISK.search(row['title']) or RISK.search(summary):return None,'Sensitive, uncertain or developing claim; review required'
    body=decision or base_text(row,name)
    if not body or len(au.token_set(body))<5 or not VERB.search(body) or re.search(r'[?"“”]|\b(?:opinion|analysis|live updates|morning bid|what to know)\b',body,re.I):return None,'Not a specific declarative news assertion'
    if row['category'] in ('Markets','Commodities','Crypto') and age>900 and re.search(r'\b(?:now|currently|latest|live|trades? at|trading at|stands? at|spot price|price is)\b',body,re.I):return None,'Delayed current-price assertion requires a fresh observation'
    # Accept only constrained, order-preserving editorial changes to the original assertion.
    # Re-render attribution and timestamp ourselves, never take those from AI.
    source_body=body
    if draft is None and (row['evidence'] or '').startswith('trusted:'):draft=row['headline']
    if draft and not decision:
        changed=approved_rewrite(source_body,draft,name,row['title']+' '+(row['summary'] or ''))
        if changed:body=changed
    body=editorial.add_ticker(body,row['title']+' '+(row['summary'] or ''))
    # Do not use JUST IN to suggest the underlying event occurred now: preserve report time.
    timing=dt.strftime('%b %d, %H:%M UTC')
    if age>900:
        text=f'JUST IN: {name if name!="official" else "Official source"} reported on {timing}: {body}.'
    else:
        text=format_headline(body+(' — '+name+' reports.' if name!='official' else '.'),row['score']>=90 and age<=300)
    if not publishable(text):return None,'Headline exceeds format constraints'
    return text,'Trusted '+name+' assertion; source and publication rights checked'


def approved_rewrite(original,draft,name,source):
    if not isinstance(draft,str):return None
    body=re.sub(r'^(?:BREAKING|JUST IN): ', '',draft).strip()
    body=re.sub(r'^(?:'+re.escape(name if name!='official' else 'Official source')+r') reported on [A-Z][a-z]{2} \d{2}, \d{2}:\d{2} UTC: ', '',body)
    if name!='official':body=re.sub(r'\s*[,—–-]\s*'+re.escape(name)+r'\s+reports?\.?$', '',body,flags=re.I)
    body=editorial.display_title(body).rstrip(' .')
    # Tickers require explicit source evidence; remove only for the comparison.
    def normalized(t):
        t=re.sub(r'\s*\(\$[A-Z][A-Z0-9]*\)', '',t)
        t=t.replace('’',"'")
        words=re.findall(r"[\w]+(?:'[\w]+)?",t.casefold())
        return [w for w in words if w not in ('a','an','the')]
    if normalized(body)!=normalized(original):return None
    if au.signature(body)!=au.signature(original) or not editorial.contextual_guard(body,original):return None
    for symbol in re.findall(r'\$([A-Za-z][A-Za-z0-9]*)',body):
        if not re.search(r'(?<!\w)(?:\$'+re.escape(symbol)+r'\b|\('+re.escape(symbol)+r'\))',source):return None
    # Do not permit punctuation to alter a clause, apart from the final period.
    strip_articles=lambda t:re.sub(r'\b(?:a|an|the)\b\s*','',re.sub(r'\s*\(\$[A-Z][A-Z0-9]*\)','',t),flags=re.I).strip()
    if au.canonical(strip_articles(body))!=au.canonical(strip_articles(original)):return None
    return editorial.format_money(body)


def equivalent_ai(candidate,expected):
    # Only formatting/case differences are accepted automatically. More ambitious
    # rewrites cannot be certified by lexical/numeric checks alone.
    return bool(candidate and au.canonical(candidate)==au.canonical(expected))


def timed_official(text,dt,reference):
    if reference-dt<=timedelta(minutes=15):return text
    body=re.sub(r'^(BREAKING|JUST IN): ', '',text).strip()
    return 'JUST IN: In the '+dt.strftime('%b %d, %H:%M UTC')+' release: '+body


def official_candidate(c,row,cfg,reference,parse,freshness,publishable,extract):
    """Existing deterministic release evidence, with a timestamp on delayed releases."""
    dt=parse(row['published'])
    if not dt or not reference-timedelta(minutes=freshness(cfg,row['source'],row['category']))<=dt<=reference+timedelta(minutes=2):return None
    if not au.trusted_origin(row['source'],row['url']):return None
    ext=extract(row['source'],row['title'],row['summary'])
    if not ext or ext[1]!=row['evidence']:return None
    if c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(row['id'],row['id'])).fetchone():return None
    if c.execute("SELECT 1 FROM stories WHERE source=? AND url=? AND id<>? AND published>? AND status NOT IN ('duplicate','rejected') LIMIT 1",(row['source'],row['url'],row['id'],row['published'])).fetchone():return None
    # An older FOMC policy announcement must not supersede a later one.
    if row['source']=='fed' and 'fomc statement' in row['title'].lower() and c.execute("SELECT 1 FROM stories WHERE source='fed' AND LOWER(title) LIKE ? AND published>? AND id<>? AND status NOT IN ('rejected','duplicate')",('%fomc statement%',row['published'],row['id'])).fetchone():return None
    candidate=timed_official(ext[0],dt,reference)
    return candidate if publishable(candidate) else None


def extracted_assessment(c,row,cfg,reference,parse,freshness,publishable,extract):
    """Reevaluate existing deterministic evidence even after rights/threshold changes."""
    if not cfg.get('trusted_single_source') or not cfg.get('auto_editorial_approval') or cfg.get('paused'):
        return None,'Trusted auto-approval disabled or paused'
    sid=row['source']; dt=parse(row['published'])
    if not dt or not reference-timedelta(minutes=freshness(cfg,sid,row['category']))<=dt<=reference+timedelta(minutes=2):return None,'Publication timestamp outside freshness window'
    enabled=c.execute('SELECT enabled FROM sources WHERE id=?',(sid,)).fetchone()
    if not enabled or not enabled['enabled']:return None,'Source disabled'
    if not cfg.get('source_publication',{}).get(sid,sid in ('fed','bls','bea')):return None,'Source publication rights not authorized'
    from .intelligence import CATEGORY_MAP
    if row['score']<cfg['importance'] or CATEGORY_MAP.get(row['category'],'Global News') not in cfg['categories']:return None,'Category disabled or importance below threshold'
    if au.SENSITIVE.search(row['title']):return None,'Sensitive official release title; review required'
    if c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(row['id'],row['id'])).fetchone():return None,'Active editorial conflict; review required'
    candidate=official_candidate(c,row,cfg,reference,parse,freshness,publishable,extract)
    return (candidate,'Deterministic official evidence revalidated') if candidate else (None,'Original official extraction no longer eligible; inspect evidence')
