"""Conservative, deterministic editorial reconciliation. No AI, source-right changes or approvals.
Rules establish that two headline claims are not the same observation, never that either is true.
Unknown context, corrections, feed changes, and revisions remain blocked.
"""
import re
from functools import lru_cache
from datetime import datetime,timedelta,timezone
from . import multiasset

RULE='context-v1'
MONTHS='January February March April May June July August September October November December'.split()
PERIOD=re.compile(r'\b(?:('+'|'.join(MONTHS)+r')\s+(20\d{2})|(Q[1-4])\s+(20\d{2})|(first|second|third|fourth) quarter (?:of )?(20\d{2}))\b',re.I)
CORRECTION=re.compile(r'\b(?:correct\w*|revis\w*|retract\w*|den\w*|not|never|no|rumou?r\w*|alleg\w*|versus|compared|previous|prior|from|instead|excluding|core|preliminary)\b',re.I)
METRICS={'cpi':r'\b(?:CPI|consumer price index)\b','ppi':r'\b(?:PPI|producer price index)\b','gdp':r'\b(?:GDP|gross domestic product)\b','pce':r'\b(?:PCE|personal consumption expenditures)\b','nfp':r'\b(?:NFP|nonfarm payrolls?)\b','unemployment':r'\bunemployment rate\b'}
COUNTRIES={'US':r'\b(?:U\.?S\.?|United States|US)\b','UK':r'\b(?:U\.?K\.?|United Kingdom|Britain)\b','JP':r'\bJapan(?:ese)?\b','EU':r'\b(?:euro zone|eurozone|euro area)\b','CA':r'\bCanada|\bCanadian\b','AU':r'\bAustralia(?:n)?\b','CN':r'\bChina|\bChinese\b'}
FORECAST=re.compile(r'\b(?:forecast|estimate|expected|consensus|projected|expects)\b',re.I)
ACTUAL=re.compile(r'\b(?:actual|reports?|comes in|released|is|stands at|rises?|falls?|grew|grows?|contract\w*)\b',re.I)
VALUE=re.compile(r'(?<!\w)[+−-]?\d[\d,]*(?:\.\d+)?\s*(?:%|percent|basis points?|bps|jobs)\b|(?<!\w)[+−-]?\d[\d,]*(?:\.\d+)?\s*%(?!\w)',re.I)
# Explicit comparable periods and units only. No use of ingestion timestamps as release periods.
@lru_cache(maxsize=4096)
def macro_context(title):
    if CORRECTION.search(title) or re.search(r'[;!?“”]|\b(?:and|but|after|before|while|amid|because|since|although|however|whereas|despite|as|if|could|may|might|reportedly)\b',title,re.I):return None
    found=list(PERIOD.finditer(title)); metrics=[k for k,v in METRICS.items() if re.search(v,title,re.I)]
    countries=[k for k,v in COUNTRIES.items() if re.search(v,title,re.I)]
    if len(found)!=1 or len(metrics)!=1 or len(countries)!=1:return None
    m=found[0]
    period=(m[2]+'-'+str(MONTHS.index(m[1].capitalize())+1).zfill(2)) if m[1] else (m[4]+'-'+m[3].upper() if m[3] else m[6]+'-Q'+str(['first','second','third','fourth'].index(m[5].lower())+1))
    rest=PERIOD.sub(' PERIOD ',title)
    values=list(VALUE.finditer(rest))
    if len(values)!=1:return None
    # Multiple figures, including bare numbers, may describe a comparison; leave for review.
    template=VALUE.sub(' VALUE ',rest)
    if re.search(r'\d',template):return None
    unit='jobs' if re.search('jobs',values[0][0],re.I) else ('bps' if re.search('basis points|bps',values[0][0],re.I) else 'percent')
    if unit=='percent':
        yoy=bool(re.search(r'\b(?:YoY|year.over.year|annual inflation)\b',rest,re.I)); mom=bool(re.search(r'\b(?:MoM|month.over.month)\b',rest,re.I)); annualized=bool(re.search(r'\bannualized\b',rest,re.I))
        if sum((yoy,mom,annualized))!=1 and metrics[0]!='unemployment':return None
        unit+=' yoy' if yoy else ' mom' if mom else ' annualized' if annualized else ''
    if FORECAST.search(rest) and re.search(r'\b(?:actual|reports?|released|comes in|beat|missed)\b',rest,re.I):return None
    role='forecast' if FORECAST.search(rest) else 'actual' if ACTUAL.search(rest) else None
    if not role:return None
    return countries[0],metrics[0],period,unit,role

def legacy(row):
    # Source is application-owned. Match only exact retired generated quote syntax.
    return row['source']=='coinbase' and bool(multiasset.LEGACY.fullmatch(row['title'] or ''))

QUOTE=re.compile(r'^(?:(?:JUST IN|BREAKING): )?([A-Z0-9]{1,12}(?:[-/][A-Z0-9]{1,8})?) (?:rises|falls|gains|drops) [0-9]+(?:\.[0-9]+)?% (over 24 hours|on the day) as of (20\d{2}-\d{2}-\d{2} \d{2}:\d{2} UTC)\.?$',re.I)
@lru_cache(maxsize=4096)
def timed_quote(title):
    m=QUOTE.fullmatch(title)
    if not m:return None
    try:dt=datetime.strptime(m[3],'%Y-%m-%d %H:%M UTC').replace(tzinfo=timezone.utc)
    except ValueError:return None
    return m[1].upper(),m[2].lower(),dt

# Narrow, explicit single-company fiscal-period assertions with cashtags.
# No issuer identity is inferred from a name or an unverified symbol mapping.
EARNINGS=re.compile(r'^(?:(?:JUST IN|BREAKING): )?([A-Za-z][A-Za-z0-9 .&-]{0,60}) \(\$([A-Z][A-Z0-9.]{0,9})\) (reports|forecasts|estimates|expects) (Q[1-4]) (20\d{2}) (EPS|revenue) (?:of )?([+-]?\$\d[\d,]*(?:\.\d+)?)(?: (million|billion|trillion))?\.?$',re.I)
@lru_cache(maxsize=4096)
def earnings_context(title):
    m=EARNINGS.fullmatch(title)
    if not m or CORRECTION.search(title):return None
    metric=m[6].lower(); scale=(m[8] or '').lower()
    if (metric=='eps' and scale) or (metric=='revenue' and not scale):return None
    return m[2].upper(),m[5]+'-'+m[4].upper(),metric,scale,'actual' if m[3].lower()=='reports' else 'forecast',m[1].casefold().strip()

def compare(a,b):
    """Return a reason only for demonstrably distinct context, not a guessed match."""
    if legacy(a) and legacy(b):
        return ('archived','Retired generated Coinbase quote observations; market monitor is the authoritative internal view')
    if legacy(a) or legacy(b):return None
    xq,yq=timed_quote(a['title']),timed_quote(b['title'])
    if xq and yq and xq[:2]==yq[:2] and xq[2]!=yq[2]:return ('resolved','Explicitly different timestamped market observations')
    xe,ye=earnings_context(a['title']),earnings_context(b['title'])
    if xe and ye and xe[0]!=ye[0] and xe[5]!=ye[5] and xe[2:4]==ye[2:4]:return ('resolved','Different explicitly named companies and cashtags')
    if xe and ye and xe[0]==ye[0] and xe[5]==ye[5] and xe[2:4]==ye[2:4]:
        if xe[1]!=ye[1]:return ('resolved','Different explicit company fiscal periods: '+xe[1]+' / '+ye[1])
        if xe[4]!=ye[4]:return ('resolved','Company earnings forecast and actual are distinct claims')
    x,y=macro_context(a['title']),macro_context(b['title'])
    if not x or not y or x[1]!=y[1] or x[3]!=y[3]:return None
    if x[0]!=y[0]:return ('resolved','Different explicitly identified economic regions')
    if x[2]!=y[2]:return ('resolved','Explicitly different economic reporting periods: '+x[2]+' / '+y[2])
    if x[4]!=y[4]:return ('resolved','Forecast and actual for the same explicit reporting period are distinct claims')
    return None

def reconcile(c,at,limit=200,dry_run=False):
    """Bounded, persistent reconciliation. Unresolved pairs are revisited after one hour.
    Caller serializes against story ingest and publishing; no external calls.
    """
    limit=max(1,min(500,int(limit)))
    cutoff=(datetime.fromisoformat(at.replace('Z','+00:00'))-timedelta(hours=1)).isoformat(timespec='seconds')
    rows=c.execute('''SELECT f.story,f.related,f.kind,a.title AS a_title,a.source AS a_source,b.title AS b_title,b.source AS b_source
      FROM active_editorial_flags f JOIN stories a ON a.id=f.story JOIN stories b ON b.id=f.related
      LEFT JOIN editorial_checks k ON k.story=f.story AND k.related=f.related AND k.kind=f.kind
      WHERE f.kind='conflict' AND f.story<>f.related AND (k.checked IS NULL OR k.checked<?)
      ORDER BY CASE WHEN k.checked IS NULL THEN 0 ELSE 1 END,k.checked,f.story,f.related LIMIT ?''',(cutoff,limit)).fetchall()
    counts={'checked':len(rows),'resolved':0,'archived':0,'held':0}; affected=set()
    for r in rows:
        key=(r['story'],r['related'],r['kind'])
        result=compare({'title':r['a_title'],'source':r['a_source']},{'title':r['b_title'],'source':r['b_source']})
        if result:
            state,why=result;counts[state]+=1
            if not dry_run:
                c.execute('INSERT INTO editorial_resolutions VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',(*key,state,why,at,RULE))
                affected.update(key[:2])
        else:counts['held']+=1
        if not dry_run:c.execute('INSERT INTO editorial_checks VALUES (?,?,?,?) ON CONFLICT(story,related,kind) DO UPDATE SET checked=excluded.checked',(*key,at))
    for id in affected:
        r=c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone()
        if legacy(r):
            c.execute("UPDATE stories SET status='duplicate',category='Crypto',approved=0,reason='Superseded legacy quote observation; see Market monitor' WHERE id=? AND status IN ('review','ready','duplicate')",(id,))
        elif not c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(id,id)).fetchone():
            # Never approve or restore a previously revoked manual approval here.
            c.execute("UPDATE stories SET reason='Context conflict resolved; pending normal eligibility checks',approved=0 WHERE id=? AND status='review'",(id,))
            c.execute('DELETE FROM trusted_checks WHERE story=?',(id,))
    return counts


def alerts(c,state='active',query='',offset=0,limit=25):
    if state not in ('active','resolved','archived','all'):raise ValueError('Invalid editorial filter')
    term='%'+query[:200].lower()+'%'; offset=max(0,min(100000,int(offset)));limit=max(1,min(100,int(limit)))
    # One row per story and resolution state. Detail endpoint retains every relationship.
    rows=c.execute('''SELECT f.story,a.title,a.source,COALESCE(r.state,'active') AS state,COUNT(*) AS total,MAX(f.created) AS detected,MAX(r.resolved) AS resolved
      FROM editorial_flags f LEFT JOIN editorial_resolutions r ON r.story=f.story AND r.related=f.related AND r.kind=f.kind
      LEFT JOIN stories a ON a.id=f.story LEFT JOIN stories b ON b.id=f.related
      WHERE (?='all' OR COALESCE(r.state,'active')=?) AND (LOWER(COALESCE(a.title,'')) LIKE ? OR LOWER(COALESCE(b.title,'')) LIKE ? OR LOWER(f.reason) LIKE ?)
      GROUP BY f.story,a.title,a.source,COALESCE(r.state,'active') ORDER BY MAX(f.created) DESC,f.story DESC,COALESCE(r.state,'active') LIMIT ? OFFSET ?''',(state,state,term,term,term,limit+1,offset)).fetchall()
    return {'groups':[dict(r) for r in rows[:limit]],'more':len(rows)>limit,'offset':offset}


def details(c,id,offset=0):
    return [dict(r) for r in c.execute('''SELECT f.*,COALESCE(r.state,'active') AS state,r.reason AS resolution_reason,r.resolved,r.rule,
      a.title AS story_title,a.source AS story_source,a.url AS story_url,a.published AS story_published,substr(a.summary,1,1600) AS story_excerpt,substr(a.evidence,1,1000) AS story_evidence,
      b.title AS related_title,b.source AS related_source,b.url AS related_url,b.published AS related_published,substr(b.summary,1,1600) AS related_excerpt,substr(b.evidence,1,1000) AS related_evidence
      FROM editorial_flags f LEFT JOIN editorial_resolutions r ON r.story=f.story AND r.related=f.related AND r.kind=f.kind
      LEFT JOIN stories a ON a.id=f.story LEFT JOIN stories b ON b.id=f.related
      WHERE f.story=? OR f.related=? ORDER BY f.created DESC,f.story,f.related,f.kind LIMIT 101 OFFSET ?''',(id,id,max(0,min(100000,int(offset)))))]


def health(c,day):
    counts={r['state']:r['n'] for r in c.execute("SELECT COALESCE(r.state,'active') AS state,COUNT(*) AS n FROM editorial_flags f LEFT JOIN editorial_resolutions r ON r.story=f.story AND r.related=f.related AND r.kind=f.kind GROUP BY COALESCE(r.state,'active')")}
    statuses={r['status']:r['n'] for r in c.execute('SELECT status,COUNT(*) AS n FROM stories WHERE detected>=? GROUP BY status',(day,))}
    durations=[]
    for r in c.execute("SELECT detected,sent FROM stories WHERE status='published' AND sent>=? ORDER BY sent DESC LIMIT 1000",(day,)):
        try:
            n=(datetime.fromisoformat(r['sent'].replace('Z','+00:00'))-datetime.fromisoformat(r['detected'].replace('Z','+00:00'))).total_seconds()
            if n>=0:durations.append(n)
        except (ValueError,TypeError,AttributeError):pass
    return {'active':counts.get('active',0),'resolved':counts.get('resolved',0),'archived':counts.get('archived',0),'review_today':statuses.get('review',0),'duplicates_today':statuses.get('duplicate',0),'latency_samples':len(durations),'avg_publish_seconds':round(sum(durations)/len(durations),1) if durations else None}
