"""Rapid lanes: narrow, attributable evidence; shared X delivery safety.
Market observations never masquerade as independent news or editorial evidence.
"""
import json, math, re
from datetime import timedelta
from . import multiasset

PRIMARY=frozenset(('finnhub_news','fed','speeches','bls','bea','ecb','boe','boj'))
SECONDARY=frozenset(('sec',))
FOCUSED=PRIMARY|SECONDARY
MARKET_PROVIDERS=('coinbase','finnhub','twelve')
MARKET_SOURCE='market_signal'


def source_active(cfg,sid):
    return cfg.get('news_source_profile','focused')=='all' or sid in FOCUSED


def specific_title(body):
    """Reject non-news formats, not unfamiliar verbs. Preserve the entire assertion.
    This is not semantic fact checking; source identity/risk checks remain mandatory.
    """
    from . import autonomy as au
    if not body or len(au.token_set(body))<4 or not re.search(r'[A-Za-z]',body):return False
    if re.search(r'^(?:how|why|what|when|where|who|which|explained|watch|listen)\b|[?"“”]|\b(?:opinion|analysis|live updates|morning bid|what to know|what to watch|explainer|podcast|newsletter|preview|outlook|ways to|things to|guide to|calendar|meeting dates|committee dates|meeting schedule|agenda|transcript|weekly roundup)\b',body,re.I):return False
    # Bare report names or section labels aren't assertions. Require useful specificity.
    if re.fullmatch(r'(?:[\w ]+:\s*)?(?:monetary policy|economic outlook|press release|financial stability|consumer price index|employment situation|minutes|statement|report)(?:\s*[-–—:]?\s*[A-Za-z]+\s+20\d{2})?',body.strip(),re.I):return False
    return True


def urgent(row):
    return row['source'] in ('fed','bls','bea','ecb','boe','boj') and bool(re.search(r'\b(?:CPI|PPI|FOMC|Bank Rate|interest rate|consumer price|producer price|employment situation|GDP|PCE|monetary policy decision)\b',row['title'],re.I))


def fresh(row,cfg,reference,date,freshness):
    dt=date(row['published'])
    return bool(dt and reference-timedelta(minutes=freshness(cfg,row['source'],row['category']))<=dt<=reference+timedelta(minutes=2))


def record_approval(c,story,at,lane):
    c.execute('INSERT INTO rapid_approvals(story,at,lane) VALUES (?,?,?) ON CONFLICT(story) DO NOTHING',(story,at,lane))


def record_batch(c,batch):
    c.execute('INSERT INTO rapid_batches(id,payload) VALUES (1,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload',(json.dumps(batch),))


def last_batch(c):
    r=c.execute('SELECT payload FROM rapid_batches WHERE id=1').fetchone()
    return json.loads(r[0]) if r else None


def stats(c,cfg,reference,day,date,stamp,freshness):
    rolling=stamp(reference-timedelta(hours=24)); today=stamp(day)
    rows=c.execute("SELECT id,source,category,published,detected,status,reason FROM stories WHERE status IN ('review','ready') OR detected>=?",(rolling,)).fetchall()
    active=[r for r in rows if fresh(r,cfg,reference,date,freshness) and r['status'] not in ('stale','duplicate','superseded','rejected')]
    def count(sql,args=()):return c.execute(sql,args).fetchone()[0]
    approvals=c.execute('SELECT a.at,s.detected FROM rapid_approvals a JOIN stories s ON s.id=a.story WHERE a.at>=?',(today,)).fetchall()
    latency=[(date(r['at'])-date(r['detected'])).total_seconds() for r in approvals if date(r['at']) and date(r['detected']) and date(r['at'])>=date(r['detected'])]
    from collections import Counter
    return {'review_by_source':dict(Counter(r['source'] for r in active if r['status']=='review')), 'review_reasons':dict(Counter(r['reason'] or 'Unspecified' for r in active if r['status']=='review')), 'fresh_total':len(active),'detected_24h':count('SELECT COUNT(*) FROM stories WHERE detected>=?',(rolling,)),
        'detected_today':count('SELECT COUNT(*) FROM stories WHERE detected>=?',(today,)),
        'published_24h':count("SELECT COUNT(*) FROM stories WHERE status='published' AND sent>=?",(rolling,))+count("SELECT COUNT(*) FROM weekly_attempts WHERE result='published' AND at>=?",(rolling,)),
        'published_total':count("SELECT COUNT(*) FROM stories WHERE status='published'")+count("SELECT COUNT(*) FROM weekly_attempts WHERE result='published'"),
        'active_review':sum(r['status']=='review' for r in active),'expired_review':sum(r['status']=='review' and not fresh(r,cfg,reference,date,freshness) and bool(date(r['published'])) for r in rows),
        'news_ready':sum(r['status']=='ready' and r['source']!=MARKET_SOURCE for r in active),'market_ready':sum(r['status']=='ready' and r['source']==MARKET_SOURCE for r in active),
        'auto_approved_today':len(approvals),'approval_latency_samples':len(latency),'avg_approval_seconds':round(sum(latency)/len(latency),2) if latency else None}


def market_text(q,cfg,reference,watch,session=None):
    """Return immutable source-grounded observation, not a real-time claim.
    Only known instruments and explicitly authorized providers are eligible.
    Coinbase statistics have fetch time only, which is stated in the post.
    """
    provider,symbol=q['provider'],q['symbol']
    if not cfg.get('market_auto_publish') or not cfg.get('market_publish_rights',{}).get(provider) or not cfg['provider_enabled'].get(provider,True):return None
    if provider not in MARKET_PROVIDERS or symbol not in watch.get(provider,[]) or symbol not in cfg['market_watch'].get(provider,watch[provider]):return None
    t=multiasset.observation_time(q['observed']); fetched=multiasset.observation_time(q['fetched'])
    if not t or not fetched or not timedelta(seconds=-120)<=reference-t<=timedelta(minutes=3) or not timedelta(seconds=-120)<=reference-fetched<=timedelta(minutes=3):return None
    delta=q['change']; price=q['price']
    if delta is None or not math.isfinite(delta) or not math.isfinite(price) or price<=0:return None
    limit=multiasset.threshold(q,cfg); score=multiasset.score(delta,limit)
    if abs(delta)<limit or score<cfg['importance']:return None
    group,name=multiasset.asset(provider,symbol,q['unit'])
    from .intelligence import CATEGORY_MAP
    category={'Crypto':'Crypto','Stocks':'Markets','ETFs':'Markets','Indices':'Markets','Commodities':'Commodities','Forex':'Markets'}.get(group)
    if not category or CATEGORY_MAP.get(category,'Global News') not in cfg['categories']:return None
    label=t.strftime('%b %d, %H:%M UTC'); direction='up' if delta>0 else 'down'; change=f'{abs(delta):.2f}%'
    if provider=='coinbase' and group=='Crypto' and q['unit']=='USD' and q['basis']=='24h rolling; fetch time only':
        body=f'Coinbase 24h stats fetched {label}: {name} (${symbol.split("-")[0]}) {direction} {change}.'
    elif provider=='finnhub' and group in ('Stocks','ETFs') and q['unit']=='USD' and q['basis']=='previous close':
        # Require an actual provider session response, not a schedule guess.
        if not session or not multiasset.observation_time(session['fetched']) or not timedelta(seconds=-120)<=reference-multiasset.observation_time(session['fetched'])<=timedelta(minutes=15) or session['state']!='Open (provider)':return None
        body=f'{name} (${symbol}) {direction} {change} vs previous close as of {label} (Finnhub).'
    elif provider=='twelve' and group in ('Forex','Commodities') and q['basis']=='previous close':
        body=f'{name} ({symbol}) {direction} {change} vs previous close as of {label} (Twelve Data).'
    else:return None
    return 'JUST IN: '+body,category,score,(1 if delta>0 else -1)*int(abs(delta)/limit)


def enqueue_market(c,q,cfg,reference,stamp,watch,publishable):
    session=c.execute("SELECT state,fetched FROM market_sessions WHERE provider='finnhub'").fetchone()
    result=market_text(q,cfg,reference,watch,session)
    if not result:return None
    headline,category,score,band=result
    if not publishable(headline):return None
    provider,symbol=q['provider'],q['symbol']; at=stamp(reference)
    # All attempts, including unknown delivery, suppress repeated same-instrument alerts.
    if c.execute("SELECT 1 FROM rapid_market_jobs j JOIN stories s ON s.id=j.story WHERE j.provider=? AND j.symbol=? AND (s.status IN ('sending','unknown') OR (s.attempted>=? AND s.status IN ('published','rejected','failed'))) LIMIT 1",(provider,symbol,stamp(reference-timedelta(minutes=30)))).fetchone():return None
    if c.execute("SELECT 1 FROM rapid_market_jobs j JOIN stories s ON s.id=j.story WHERE j.provider=? AND j.symbol=? AND j.band=? AND s.status='published' AND s.sent>=? LIMIT 1",(provider,symbol,band,stamp(reference-timedelta(hours=6)))).fetchone():return None
    if c.execute('SELECT 1 FROM rapid_market_jobs WHERE provider=? AND symbol=? AND observed=?',(provider,symbol,q['observed'])).fetchone():return None
    # Latest observation replaces unsent market signals; not an editorial conflict.
    c.execute("UPDATE stories SET status='superseded',reason='Newer market observation' WHERE status='ready' AND id IN (SELECT story FROM rapid_market_jobs WHERE provider=? AND symbol=?)",(provider,symbol))
    url={'coinbase':'https://api.exchange.coinbase.com/products/'+symbol+'/stats','finnhub':'https://finnhub.io/api/v1/quote','twelve':'https://api.twelvedata.com/quote'}[provider]
    # Include symbol in identity URL without leaking any credentials.
    if provider!='coinbase':url+='?symbol='+symbol
    story=c.execute('INSERT INTO stories(source,title,url,summary,published,detected,category,score,headline,evidence,status,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id',(MARKET_SOURCE,headline,url,'Provider observation; '+q['basis'],q['observed'],at,category,score,headline,'market:observation','ready','Authorized market observation')).fetchone()[0]
    c.execute('INSERT INTO rapid_market_jobs(story,provider,symbol,observed,band,headline) VALUES (?,?,?,?,?,?)',(story,provider,symbol,q['observed'],band,headline))
    record_approval(c,story,at,'market');return story


def market_send_candidate(c,row,cfg,reference,watch,publishable):
    j=c.execute('SELECT * FROM rapid_market_jobs WHERE story=?',(row['id'],)).fetchone()
    if not j:return None
    q=c.execute('SELECT * FROM market_quotes WHERE provider=? AND symbol=?',(j['provider'],j['symbol'])).fetchone()
    if not q or q['observed']!=j['observed']:return None
    session=c.execute("SELECT state,fetched FROM market_sessions WHERE provider='finnhub'").fetchone()
    result=market_text(q,cfg,reference,watch,session)
    if not result or result[0]!=j['headline'] or result[0]!=row['headline'] or not publishable(result[0]):return None
    return result[0]
