import os, threading, time, secrets, re, json, getpass, hashlib, hmac, sys, math, logging, traceback
from pathlib import Path
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
import requests
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
from .core import *
from .intelligence import parse_fomc
from . import autonomy as au, ai as cloud_ai
from . import __version__, xauth, weekly, upgrade, trusted, financial, multiasset, rapid
from .marketdata import Client, PROVIDERS, DEFAULT_WATCH, FRED_UNITS, unix

ROOT=Path(__file__).resolve().parent.parent
DATA=Path(os.environ.get('NEWSX_DATA',ROOT/'data')); DATA.mkdir(exist_ok=True,parents=True)
HOSTED_ORIGIN=None
OLLAMA_URL='http://127.0.0.1:11434'
KEYS=('X_API_KEY','X_API_SECRET','X_ACCESS_TOKEN','X_ACCESS_SECRET')

_credential_cache=(None,{})
def credentials():
    global _credential_cache
    p=DATA/'credentials.dpapi'; values={}
    try:
        if os.name=='nt' and p.exists():
            m=p.stat().st_mtime_ns
            if _credential_cache[0]!=m:
                import subprocess
                script="$s=[Console]::In.ReadToEnd(); Add-Type -AssemblyName System.Security; [Text.Encoding]::UTF8.GetString([Security.Cryptography.ProtectedData]::Unprotect([Convert]::FromBase64String($s),$null,[Security.Cryptography.DataProtectionScope]::CurrentUser))"
                r=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],input=p.read_text(),capture_output=True,text=True,timeout=10,check=True)
                _credential_cache=(m,json.loads(r.stdout))
            values=_credential_cache[1]
    except (OSError,ValueError,RuntimeError): values={}
    except Exception: values={}
    return tuple((os.environ.get(k) or values.get(k,'')).strip() for k in KEYS)

def fetch(url,headers=None,params=None):
    with requests.get(url,headers={'User-Agent':'NEWSX/'+__version__+' news reader',**(headers or {})},params=params,timeout=(5,12),allow_redirects=False,stream=True) as r:
        if r.status_code==304: return None,r.headers
        if r.status_code!=200: raise RuntimeError('HTTP '+str(r.status_code))
        chunks=[]; size=0
        for chunk in r.iter_content(65536):
            size+=len(chunk)
            if size>4_000_000: raise RuntimeError('Response exceeds size limit')
            chunks.append(chunk)
        return b''.join(chunks),r.headers

HOSTS={'fed':{'www.federalreserve.gov'},'bls':{'www.bls.gov'},'bea':{'www.bea.gov','apps.bea.gov'}}
class Engine:
    def __init__(self,store):
        self.s=store; self.stop=threading.Event(); self.wake=threading.Event(); self.lock=threading.RLock(); self.armed=False; self.next={}; self.running=False; self.market_client=Client(fetch); self.ai_lock=threading.Lock(); self.ai_next=0; self.legacy_lock=None; self.xaccount=xauth.Account(store); self.diagnostic_requests=set(); self.calendar_lock=threading.Lock(); self.source_failures={}; self.worker_status={}; self.approval_batch=None
        with store.db() as c:self.approval_batch=rapid.last_batch(c)
    def oauth_mode(self):
        return xauth.selected() or self.xaccount.row() is not None
    def x_ready(self):
        return self.xaccount.status()['ready'] if self.oauth_mode() else all(credentials())
    def x_headers(self,method,url,keys=None):
        if self.oauth_mode():
            try:
                token,uid=self.xaccount.access();return {'Authorization':'Bearer '+token},uid
            except xauth.AuthError as e:
                self.armed=False;raise HTTPException(409,str(e)) from None
        keys=keys or credentials()
        if not all(keys):raise HTTPException(409,'X credentials not configured')
        if self.legacy_lock:
            uid,expected=self.legacy_lock
            if not hmac.compare_digest(expected,hashlib.sha256(json.dumps(keys).encode()).hexdigest()):
                self.armed=False;raise HTTPException(409,'Legacy credentials changed; rearm after verifying account')
            return {'Authorization':oauth_header(method,url,keys)},uid
        return {'Authorization':oauth_header(method,url,keys)},None
    def renew_x(self):
        with self.lock:
            if not self.oauth_mode():return
            status=self.xaccount.status()
            if status.get('ready') and status.get('refresh_due'):
                try:self.xaccount.access()
                except xauth.AuthError:self.armed=False;self.s.log('WARN','X renewal requires reconnection')
    def measured_source(self,sid,fn,*args):
        with self.s.db() as c:
            row=c.execute('SELECT enabled FROM sources WHERE id=?',(sid,)).fetchone()
            if not row or not row['enabled']:return
            previous=c.execute('SELECT COALESCE(MAX(id),0) AS last_id FROM stories WHERE source=?',(sid,)).fetchone()[0]
        started=stamp(); tick=time.monotonic()
        try:return fn(*args)
        finally:
            try:
                with self.s.db() as c:
                    health=c.execute('SELECT error FROM sources WHERE id=?',(sid,)).fetchone()
                self.source_failures[sid]=min(5,self.source_failures.get(sid,0)+1) if health and health['error'] else 0
            except Exception:pass
            if self.source_failures.get(sid,0):
                base=next((src[5] for src in SOURCES if src[0]==sid),120)
                self.next[sid]=max(self.next.get(sid,0),time.monotonic()+editorial.scan_interval(base,self.s.config()['interval'],self.source_failures[sid]))
            try:
                with self.s.db() as c:
                    rows=c.execute('SELECT published,detected FROM stories WHERE source=? AND id>?',(sid,previous)).fetchall()
                    samples,median=editorial.latency_stats(rows,date)
                    c.execute('INSERT INTO source_scan_metrics VALUES (?,?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET started=excluded.started,finished=excluded.finished,duration_ms=excluded.duration_ms,records=excluded.records,latency_samples=excluded.latency_samples,median_latency_seconds=excluded.median_latency_seconds',(sid,started,stamp(),int((time.monotonic()-tick)*1000),len(rows),samples,median))
            except Exception:self.s.log('WARN','Source metrics unavailable: '+sid)
    def source(self,src):
        return self.measured_source(src[0],self._source,src)
    def _source(self,src):
        sid,name,url,category,official,interval=src
        with self.s.db() as c: state=dict(c.execute('SELECT * FROM sources WHERE id=?',(sid,)).fetchone())
        if not state['enabled']: return
        if sid==financial.INVESTING and not self.s.config().get('investing_rss_authorized'):return
        if sid=='finnhub_news':
            try:
                token=os.getenv('FINNHUB_API_KEY','').strip()
                if not token:raise ValueError('API key not configured')
                records=self.market_client.get('finnhub',url,{'category':'general'},headers={'X-Finnhub-Token':token},ttl=60)
                config=self.s.config(); redirects=0
                for r in sorted((x for x in records[:100] if isinstance(x,dict)),key=lambda x:(classify(str(x.get('headline','')),'')[1],str(x.get('datetime',''))),reverse=True):
                    try:
                        dt=date(unix(r['datetime'])); u=urlsplit(r['url'])
                        if not dt or dt<now()-timedelta(days=2) or u.scheme not in ('http','https') or not u.hostname or not r['headline']:continue
                        item=dict(title=clean(r['headline'])[:500],url=r['url'][:2000],summary=clean(r.get('summary',''))[:10000],published=stamp(dt),publisher=str(r.get('source',''))[:100])
                        identity_row={**item,'source':sid}; cat,score=classify(item['title'],item['summary'])
                        # Resolve only explicit Finnhub redirect URLs for authorized, eligible news.
                        if redirects<3 and config.get('trusted_single_source') and config.get('source_publication',{}).get(sid) and config.get('trusted_publisher_rights',{}).get(item['publisher']) and score>=config['importance'] and now()-timedelta(minutes=freshness_minutes(config,sid,cat))<=dt<=now()+timedelta(minutes=2) and u.hostname=='finnhub.io' and u.path=='/api/news':
                            with self.s.db() as c: prior=c.execute('SELECT p.origin_url FROM publisher_metadata p JOIN stories s ON s.id=p.story WHERE s.source=? AND s.url=? AND s.published=?',(sid,item['url'],item['published'])).fetchone()
                            origin=prior['origin_url'] if prior else None
                            if not origin:
                                redirects+=1;origin=trusted.provider_redirect(item['url'],self.market_client.paced_redirect)
                            if origin and trusted.identity(identity_row,item['publisher'],origin):item['origin_url']=origin
                        with self.lock:self.s.add(sid,item)
                        self.wake.set()
                    except (ValueError,TypeError,KeyError):continue
                with self.s.db() as c:c.execute('UPDATE sources SET last=?,error=NULL WHERE id=?',(stamp(),sid))
            except Exception:
                with self.s.db() as c:c.execute('UPDATE sources SET error=? WHERE id=?',('API key not configured' if not os.getenv('FINNHUB_API_KEY','').strip() else 'Provider unavailable or rate limited',sid))
            return
        headers={}
        if state['etag']: headers['If-None-Match']=state['etag']
        if state['modified']: headers['If-Modified-Since']=state['modified']
        try:
            params={'query':'("federal reserve" OR inflation OR bitcoin OR tariffs OR "artificial intelligence" OR earthquake OR elections OR ceasefire OR bankruptcy OR sanctions OR "stock market" OR "oil prices" OR "interest rates" OR "merger" OR "AI boom" OR "layoffs") sourcelang:english','mode':'ArtList','format':'json','maxrecords':75,'timespan':'2h','sort':'DateDesc'} if sid=='gdelt' else None
            raw,h=fetch(url,headers,params)
            if raw is not None:
                if sid=='gdelt':
                    items=[dict(title=x['title'][:500],url=x['url'][:2000],summary='Discovery only; GDELT seen time: '+str(x.get('seendate','unknown'))+' (not publication time). Article time and claims require independent verification.',published=None) for x in json.loads(raw).get('articles',[]) if x.get('title') and x.get('url')]
                else: items=list(parse_feed(raw))
                for item in sorted(items[:100],key=lambda x:(classify(x['title'],x.get('summary',''))[1],x.get('published') or ''),reverse=True):
                    dt=date(item.get('published'))
                    if dt and dt<now()-timedelta(days=2):continue  # ignore historical feed archive
                    with self.s.db() as c:
                        if sid=='gdelt' and c.execute('SELECT 1 FROM stories WHERE source=? AND url=?',(sid,item['url'])).fetchone():continue
                        existing=c.execute('SELECT id,status FROM stories WHERE source=? AND url=? AND published IS NOT DISTINCT FROM ?',(sid,item['url'],item.get('published'))).fetchone()
                        if existing:
                            digest=hashlib.sha256((item['title']+'\n'+item['summary']).encode()).hexdigest()
                            old=c.execute('SELECT digest FROM feed_fingerprints WHERE source=? AND url=? AND published=?',(sid,item['url'],item.get('published') or '')).fetchone()
                            if old and old['digest']!=digest:
                                au.flag(c,existing['id'],existing['id'],'feed changed','Feed text changed at the same publication timestamp; inspect current source',stamp())
                            c.execute('INSERT INTO feed_fingerprints VALUES (?,?,?,?) ON CONFLICT(source,url,published) DO UPDATE SET digest=excluded.digest',(sid,item['url'],item.get('published') or '',digest))
                            continue
                    body=''; dt=date(item.get('published'))
                    if sid in HOSTS and dt and now()-timedelta(minutes=freshness_minutes(self.s.config(),sid,classify(item['title'],item['summary'])[0]))<=dt<=now()+timedelta(minutes=2) and (not extract(sid,item['title'],item['summary']) or (sid=='fed' and 'fomc statement' in item['title'].lower())):
                        u=urlsplit(item['url'])
                        if u.scheme=='https' and u.hostname in HOSTS[sid] and not u.username and not u.password and u.port in (None,443):
                            try:
                                b,_=fetch(item['url']); soup=BeautifulSoup(b,'html.parser'); main=soup.select_one('main, #article, #bodytext, #main-content') or soup
                                body=clean(str(main))[:14000]
                                local=dt.astimezone(ZoneInfo('America/New_York')); day_pattern=rf'\b{local.strftime("%B")}\s+0?{local.day},?\s+{local.year}\b'
                                if not re.search(day_pattern,body,re.I): body='' # avoid extracting stale content from rolling release URLs
                            except Exception: pass
                    with self.lock:added=self.s.add(sid,item,body)
                    if added:
                        self.wake.set()
                        digest=hashlib.sha256((item['title']+'\n'+item['summary']).encode()).hexdigest()
                        with self.s.db() as c:c.execute('INSERT INTO feed_fingerprints VALUES (?,?,?,?) ON CONFLICT DO NOTHING',(sid,item['url'],item.get('published') or '',digest))
            with self.s.db() as c: c.execute('UPDATE sources SET last=?,error=NULL,etag=?,modified=? WHERE id=?',(stamp(),h.get('ETag',state['etag']),h.get('Last-Modified',state['modified']),sid))
        except Exception as e:
            with self.s.db() as c:c.execute('UPDATE sources SET error=? WHERE id=?',(type(e).__name__,sid))
            self.s.log('WARN',name+' fetch failed: '+type(e).__name__)
            self.next[sid]=max(self.next.get(sid,0),time.monotonic()+max(300,interval))
    def calendar(self):
        for name,url in CALENDARS.items():
            try:
                raw,_=fetch(url); events=list(parse_calendar(raw.decode('utf-8-sig'),name))
                if not events:raise ValueError('No parseable future calendar events')
                with self.s.db() as c:
                    upgrade.replace_calendar(c,name,[(e['source'],e['time'],e['title']) for e in events])
                self.s.log('INFO',name+' calendar refreshed: '+str(len(events)))
            except Exception as e:
                with self.s.db() as c:
                    c.execute('DELETE FROM weekly_calendar_health WHERE source=?',(name,)); upgrade.checked(c,name,type(e).__name__)
                self.s.log('WARN',name+' calendar unavailable: '+type(e).__name__)
        try:
            raw,_=fetch('https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'); rows=parse_fomc(raw,now())
            if not rows: raise ValueError('No recognized future meeting dates')
            with self.s.db() as c:
                c.execute('DELETE FROM fomc_dates'); c.executemany('INSERT INTO fomc_dates VALUES (?,?)',rows); weekly.calendar_health(c,'FOMC'); upgrade.checked(c,'FOMC',None,len(rows))
        except Exception as e:
            with self.s.db() as c:
                c.execute("DELETE FROM weekly_calendar_health WHERE source='FOMC'"); upgrade.checked(c,'FOMC',type(e).__name__)
            self.s.log('WARN','FOMC calendar unavailable: '+type(e).__name__)
    def census_calendar(self):
        try:
            raw,_=fetch(upgrade.CENSUS); rows=upgrade.census_rows(raw,now())
            # At year end include current-year archive and next-year schedule when available.
            if now().month==12:
                for year in (now().year,now().year+1):
                    try:
                        raw,_=fetch(upgrade.CENSUS.replace('listview.html',f'listview-{year}.html'));rows+=upgrade.census_rows(raw,now())
                    except Exception:pass
            with self.s.db() as c:upgrade.replace_calendar(c,'Census',rows)
        except Exception as e:
            with self.s.db() as c:
                c.execute("DELETE FROM weekly_calendar_health WHERE source='Census'");upgrade.checked(c,'Census',type(e).__name__)
    def boc_calendar(self):
        try:
            raw,_=fetch(upgrade.BOC);rows=upgrade.boc_rows(raw,now())
            with self.s.db() as c:upgrade.replace_calendar(c,'Bank of Canada',rows)
        except Exception as e:
            with self.s.db() as c:
                c.execute("DELETE FROM weekly_calendar_health WHERE source='Bank of Canada'");upgrade.checked(c,'Bank of Canada',type(e).__name__)
    def reconcile_editorial(self):
        with self.lock,self.s.db() as c:
            if self.s.postgres is None:c.execute('BEGIN IMMEDIATE')
            else:c.execute('SELECT pg_advisory_xact_lock(336630)')
            result=resolution.reconcile(c,stamp())
        if result['resolved'] or result['archived']:
            self.s.log('INFO',f"Editorial reconciliation: {result['resolved']} resolved; {result['archived']} archived")
            self.wake.set()
        return result
    def trusted_approval(self):
        batch={'checked':0,'approved':0,'held':{},'at':stamp()}
        try:
            previous=self.approval_batch
            result=self._trusted_approval(batch)
            if result['checked'] or result.get('skipped') or (previous and (previous.get('error') or previous.get('skipped'))):
                with self.s.db() as c:rapid.record_batch(c,result)
            return result
        except Exception as exc:
            # Keep a failure visible even when the scheduler immediately retries.
            # Avoid logging SQL, parameters, credentials or provider response bodies.
            batch['error']=type(exc).__name__
            code=getattr(exc,'sqlstate',None)
            if isinstance(code,str) and re.fullmatch(r'[A-Z0-9]{5}',code):batch['sqlstate']=code
            self.approval_batch=batch
            try:
                with self.s.db() as c:rapid.record_batch(c,batch)
            except Exception:pass
            raise
    def _trusted_approval(self,batch):
        cfg=self.s.config()
        if not cfg.get('trusted_single_source') or not cfg.get('auto_editorial_approval') or cfg['paused']:
            batch['skipped']='Scanner paused' if cfg['paused'] else 'Trusted single-source or automatic editorial approval disabled'
            self.approval_batch=batch
            return batch
        with self.s.db() as c:
            rows=[dict(r) for r in c.execute("SELECT * FROM stories WHERE status='review' AND approved=0 AND (evidence IS NULL OR evidence='' OR substr(evidence,1,8)='trusted:' OR (substr(evidence,1,13)<>'corroborated:' AND source IN ('fed','bls','bea'))) AND published>=? AND published<=? AND score>=? AND NOT EXISTS (SELECT 1 FROM trusted_checks tc WHERE tc.story=stories.id AND tc.checked>?) AND (source IN ("+','.join('?' for _ in au.ORIGINS)+") OR source='finnhub_news') ORDER BY CASE WHEN EXISTS (SELECT 1 FROM trusted_checks tc WHERE tc.story=stories.id) THEN 1 ELSE 0 END, CASE WHEN source IN ('bls','bea','fed','ecb','boe','boj') AND score>=90 THEN 0 ELSE 1 END, score DESC,published DESC LIMIT 100",(stamp(now()-timedelta(minutes=cfg['max_age'])),stamp(now()+timedelta(minutes=2)),cfg['importance'],stamp(now()-timedelta(seconds=45)),*au.ORIGINS))]
        ai_used=False
        for r in rows:
            with self.lock,self.s.db() as c:
                current=c.execute('SELECT * FROM stories WHERE id=?',(r['id'],)).fetchone()
                if not current or current['status']!='review':continue
                cfg=self.s.config()
                if self.s.postgres is None:c.execute('BEGIN IMMEDIATE')
                else:c.execute('SELECT pg_advisory_xact_lock(336630)')
                # Re-read under the same lock as ingestion after waiting for the transaction.
                current=c.execute('SELECT * FROM stories WHERE id=?',(r['id'],)).fetchone()
                if not current or current['status']!='review' or current['approved']:continue
                if not cfg.get('trusted_single_source') or not cfg.get('auto_editorial_approval') or cfg['paused']:break
                batch['checked']+=1
                if not rapid.source_active(cfg,current['source']):
                    reason='Optional source paused by focused profile'
                    batch['held'][reason]=batch['held'].get(reason,0)+1
                    c.execute('INSERT INTO trusted_checks VALUES (?,?) ON CONFLICT(story) DO UPDATE SET checked=excluded.checked',(current['id'],stamp()))
                    c.execute("UPDATE stories SET reason=? WHERE id=? AND status='review'",(reason,current['id']))
                    continue
                if current['evidence'] and not current['evidence'].startswith('trusted:'):
                    official,reason=trusted.extracted_assessment(c,current,cfg,now(),date,freshness_minutes,publishable_headline,extract)
                    if official:
                        c.execute("UPDATE stories SET headline=?,status='ready',reason=? WHERE id=? AND status='review' AND approved=0",(official,reason,current['id']))
                        batch['approved']+=1
                        rapid.record_approval(c,current['id'],stamp(),'news')
                        self.wake.set()
                    else:
                        c.execute('INSERT INTO trusted_checks VALUES (?,?) ON CONFLICT(story) DO UPDATE SET checked=excluded.checked',(current['id'],stamp()))
                        c.execute("UPDATE stories SET reason=? WHERE id=? AND status='review'",(reason,current['id']))
                        batch['held'][reason]=batch['held'].get(reason,0)+1
                    continue
                candidate,reason=trusted.assessment(c,current,cfg,now(),date,freshness_minutes,publishable_headline,format_headline,extract)
                if not candidate:
                    batch['held'][reason]=batch['held'].get(reason,0)+1
                    c.execute('INSERT INTO trusted_checks VALUES (?,?) ON CONFLICT(story) DO UPDATE SET checked=excluded.checked',(r['id'],stamp()))
                    if current['reason']!=reason:c.execute("UPDATE stories SET reason=? WHERE id=? AND status='review'",(reason,r['id']))
                    continue
                attempted=c.execute('SELECT status FROM auto_drafts WHERE story=?',(r['id'],)).fetchone()
            # A single authorized AI attempt per cycle; deterministic source-grounded fallback.
            draft=None
            if not attempted and cfg.get('auto_ai_drafts') and cfg['ai_enabled'] and cfg['ai_provider']=='openai' and cfg.get('source_cloud_ai',{}).get(r['source']) and cloud_ai.readiness()['openai'] and not ai_used:
                if self.ai_lock.acquire(blocking=False):
                    try:
                        if time.monotonic()>=self.ai_next:
                            ai_used=True;self.ai_next=time.monotonic()+15
                            with self.s.db() as c:c.execute('INSERT INTO auto_drafts VALUES (?,?,?) ON CONFLICT DO NOTHING',(r['id'],stamp(),'pending'))
                            try:
                                draft=cloud_ai.metered_draft(self.s,r,{**cfg,'_rapid_draft':True},OLLAMA_URL,publishable_headline,stamp,ai_summary)
                                outcome='trusted draft checked at approval'
                            except Exception as e:outcome=type(e).__name__
                            with self.s.db() as c:c.execute('UPDATE auto_drafts SET status=? WHERE story=?',(outcome,r['id']))
                    finally:self.ai_lock.release()
            with self.lock,self.s.db() as c:
                if self.s.postgres is None:c.execute('BEGIN IMMEDIATE')
                else:c.execute('SELECT pg_advisory_xact_lock(336630)')
                current=c.execute('SELECT * FROM stories WHERE id=?',(r['id'],)).fetchone()
                if not current or current['status']!='review' or current['title']!=r['title'] or current['summary']!=r['summary']:continue
                current_cfg=self.s.config()
                candidate,reason=trusted.assessment(c,current,current_cfg,now(),date,freshness_minutes,publishable_headline,format_headline,extract,draft=draft) if rapid.source_active(current_cfg,current['source']) else (None,'Optional source paused by focused profile')
                if candidate:
                    text=candidate
                    c.execute("UPDATE stories SET headline=?,evidence=?,status='ready',reason=? WHERE id=? AND status='review' AND approved=0",(text,'trusted:'+trusted.identity_for(c,current),reason,r['id']))
                    if draft is not None:c.execute('UPDATE auto_drafts SET status=? WHERE story=?',('trusted draft checked; source-grounded headline selected',r['id']))
                    batch['approved']+=1
                    rapid.record_approval(c,current['id'],stamp(),'news')
                    self.wake.set()
                else:
                    batch['held'][reason]=batch['held'].get(reason,0)+1
                    c.execute('INSERT INTO trusted_checks VALUES (?,?) ON CONFLICT(story) DO UPDATE SET checked=excluded.checked',(r['id'],stamp()))
                    c.execute("UPDATE stories SET reason=? WHERE id=? AND status='review'",(reason,r['id']))
        if batch['checked'] or self.approval_batch is None or self.approval_batch.get('error') or self.approval_batch.get('skipped'):self.approval_batch=batch
        return batch
    def automatic_draft(self):
        cfg=self.s.config()
        if not cfg.get('auto_ai_drafts') or not cfg['ai_enabled'] or cfg['ai_provider']!='openai' or not cloud_ai.readiness()['openai']:return
        if not self.ai_lock.acquire(blocking=False):return
        try:
            if time.monotonic()<self.ai_next:return
            with self.s.db() as c:
                rows=c.execute("SELECT * FROM stories WHERE status='review' AND published>=? AND published<=? AND score>=? AND NOT EXISTS (SELECT 1 FROM auto_drafts a WHERE a.story=stories.id) AND NOT EXISTS (SELECT 1 FROM active_editorial_flags f WHERE f.story=stories.id OR f.related=stories.id) ORDER BY score DESC,published DESC LIMIT 20",(stamp(now()-timedelta(minutes=cfg['max_age'])),stamp(now()+timedelta(minutes=2)),cfg['importance'])).fetchall()
                r=next((dict(x) for x in rows if rapid.source_active(cfg,x['source']) and cfg.get('source_cloud_ai',{}).get(x['source']) and cfg.get('source_publication',{}).get(x['source'],x['source'] in ('fed','bls','bea')) and date(x['published'])>=now()-timedelta(minutes=freshness_minutes(cfg,x['source'],x['category']))),None)
                if not r:return
                c.execute('INSERT INTO auto_drafts VALUES (?,?,?) ON CONFLICT DO NOTHING',(r['id'],stamp(),'pending'))
            self.ai_next=time.monotonic()+60
            try:
                headline=cloud_ai.metered_draft(self.s,r,cfg,OLLAMA_URL,publishable_headline,stamp,ai_summary)
                with self.lock,self.s.db() as c:
                    c.execute("UPDATE stories SET headline=?,reason='AI draft: verify against original evidence before approval' WHERE id=? AND status='review' AND approved=0 AND headline=?",(headline,r['id'],r['headline']))
                    c.execute("UPDATE auto_drafts SET status='drafted' WHERE story=?",(r['id'],))
            except Exception as e:
                with self.s.db() as c:c.execute('UPDATE auto_drafts SET status=? WHERE story=?',(type(e).__name__,r['id']))
                self.s.log('WARN','Automatic draft unavailable: '+type(e).__name__)
        finally:self.ai_lock.release()
    def markets(self):
        # Backward-compatible entry point. Quotes are monitored, never injected into news.
        return self.tradfi('coinbase')
    def us_market_session(self):
        cfg=self.s.config();token=os.getenv('FINNHUB_API_KEY','').strip()
        if not token or not cfg['provider_enabled'].get('finnhub',True):return
        try:
            d=self.market_client.get('finnhub','https://finnhub.io/api/v1/stock/market-status',{'exchange':'US'},headers={'X-Finnhub-Token':token},ttl=300)
            if type(d.get('isOpen')) is not bool:raise ValueError('missing market status')
            state='Open (provider)' if d['isOpen'] else 'Closed'
            with self.s.db() as c:c.execute('INSERT INTO market_sessions VALUES (?,?,?) ON CONFLICT(provider) DO UPDATE SET state=excluded.state,fetched=excluded.fetched',('finnhub',state,stamp()))
        except Exception:pass # schedule estimate remains clearly labeled
    def historical_caps(self):
        cfg=self.s.config();token=os.getenv('FINNHUB_API_KEY','').strip()
        if not token or not cfg.get('market_cap_monitoring') or not cfg['provider_enabled'].get('finnhub',True):return
        symbols=[s for s in cfg['market_watch'].get('finnhub',DEFAULT_WATCH['finnhub']) if s in multiasset.STOCKS][:10]
        for symbol in symbols:
            try:
                ref=now();d=self.market_client.get('finnhub','https://finnhub.io/api/v1/stock/historical-market-cap',{'symbol':symbol,'from':(ref.date()-timedelta(days=14)).isoformat(),'to':ref.date().isoformat()},headers={'X-Finnhub-Token':token},ttl=21600)
                rows=multiasset.parse_caps(symbol,d,ref)
                with self.s.db() as c:c.executemany('INSERT INTO market_cap_observations VALUES (?,?,?,?,?) ON CONFLICT(symbol,day,currency) DO UPDATE SET value=excluded.value,fetched=excluded.fetched',[(*r,stamp()) for r in rows])
            except (ValueError,KeyError,TypeError):continue
            except Exception:self.s.log('WARN','Historical market cap unavailable; entitlement or provider response');break
    def tradfi(self,provider):
        cfg=self.s.config(); name,key,interval=PROVIDERS[provider]
        if cfg['provider_enabled'].get(provider,True) is False:return
        symbols=list(dict.fromkeys(cfg['market_watch'].get(provider,DEFAULT_WATCH[provider]))); count=0; failures=0
        try:
            groups=[symbols] if provider=='treasury' else [[s] for s in symbols]
            for group in groups:
                try:
                    for q in self.market_client.read(provider,group):self.save_quote(q,cfg);count+=1
                except (ValueError,KeyError,TypeError):failures+=1
            if not count:raise ValueError('No observations returned')
            error=f'{failures} unsupported or invalid symbol response(s); prior values retained' if failures else None
        except Exception:
            error='API key not configured' if key and not os.getenv(key,'').strip() else 'Provider unavailable, throttled or unsupported symbol; prior data retained'
        with self.s.db() as c:
            c.execute('INSERT INTO provider_health VALUES (?,?,?) ON CONFLICT(provider) DO UPDATE SET last=COALESCE(excluded.last,provider_health.last),error=excluded.error',(provider,stamp() if count else None,error))
    def save_quote(self,q,cfg):
        with self.lock:
            return self._save_quote(q,cfg)
    def _save_quote(self,q,cfg):
        threshold=multiasset.threshold(q,cfg); delta=q['change']
        if not math.isfinite(q['price']) or (delta is not None and not math.isfinite(delta)):raise ValueError('invalid quote')
        band=(1 if delta>=0 else -1)*int(abs(delta)/threshold) if delta is not None else 0
        observed=date(q['observed']); fresh=observed and now()-timedelta(minutes=cfg['max_age'])<=observed<=now()+timedelta(minutes=2)
        if observed and observed>now()+timedelta(minutes=2):raise ValueError('future quote')
        if not observed:
            from datetime import datetime
            day=datetime.strptime(q['observed'],'%Y-%m-%d').date()
            if day>now().date():raise ValueError('future observation')
        provider,symbol=q['provider'],q['symbol']; key=(provider,symbol); at=stamp(); live_cfg=self.s.config()
        with self.s.db() as c:
            old=c.execute('SELECT band,observed,price,change,unit,basis FROM market_quotes WHERE provider=? AND symbol=?',key).fetchone()
            if old and old['observed']>q['observed']:return
            # Previous timestamp is the provider observation, except explicitly labeled Coinbase fetch time.
            if old and old['observed']==q['observed'] and old['price']==q['price'] and old['change']==delta:return
            prior=c.execute('SELECT MAX(price) AS high,MIN(price) AS low,COUNT(*) AS n FROM market_snapshots WHERE provider=? AND symbol=? AND unit=? AND basis=? AND observed<?',(*key,q['unit'],q['basis'],q['observed'])).fetchone()
            c.execute('INSERT INTO market_quotes VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(provider,symbol) DO UPDATE SET price=excluded.price,change=excluded.change,observed=excluded.observed,unit=excluded.unit,basis=excluded.basis,fetched=excluded.fetched,band=excluded.band',(*key,q['price'],delta,q['observed'],q['unit'],q['basis'],at,band))
            c.execute('INSERT INTO market_snapshots VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(provider,symbol,observed) DO UPDATE SET price=excluded.price,change=excluded.change,unit=excluded.unit,basis=excluded.basis,fetched=excluded.fetched',(*key,q['observed'],q['price'],delta,q['unit'],q['basis'],at))
            if provider=='coinbase':
                c.execute('INSERT INTO market VALUES (?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET price=excluded.price,change=excluded.change,at=excluded.at,band=excluded.band',(symbol,q['price'],delta,at,band))
            compatible=old and old['unit']==q['unit'] and old['basis']==q['basis']
            if compatible and band and band!=old['band'] and old['observed']!=q['observed']:
                unit='bps' if q['unit']=='rate %' else '%'; msg=f"{symbol} {delta:+.2f} {unit} vs {q['basis']} ({provider}); "+('recent timestamp' if fresh and provider!='coinbase' else 'dated or fetch-time observation')+'; internal alert only'
                # Audit history is rate-limited, while the current signal below is always replaced.
                last=c.execute('SELECT created FROM market_alerts WHERE provider=? AND symbol=? ORDER BY id DESC LIMIT 1',key).fetchone()
                if not last or last['created']<=stamp(now()-timedelta(minutes=30)):
                    c.execute('INSERT INTO market_alerts(provider,symbol,observed,band,message,created) VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING',(*key,q['observed'],band,msg,at))
            if band:
                unit='bps' if q['unit']=='rate %' else '%'; msg=f"{symbol} {delta:+.2f} {unit} vs {q['basis']} · internal only"
                c.execute('INSERT INTO market_signals VALUES (?,?,?,?,?,?,?) ON CONFLICT(provider,symbol,kind) DO UPDATE SET observed=excluded.observed,band=excluded.band,priority=excluded.priority,message=excluded.message',(*key,q['observed'],band,multiasset.score(delta,threshold),msg,'movement'))
            else:c.execute("DELETE FROM market_signals WHERE provider=? AND symbol=? AND kind='movement'",key)
            c.execute("UPDATE stories SET status='superseded',reason='Newer market observation' WHERE status='ready' AND id IN (SELECT story FROM rapid_market_jobs WHERE provider=? AND symbol=? AND observed<?)",(*key,q['observed']))
            if live_cfg.get('market_auto_publish'):
                if rapid.enqueue_market(c,{**q,'fetched':at},live_cfg,now(),stamp,DEFAULT_WATCH,publishable_headline):self.wake.set()
            # A local sampled high/low is not a lifetime record. Same instrument/unit/basis only.
            if prior['n']>=2 and (q['price']>prior['high'] or q['price']<prior['low']):
                side='high' if q['price']>prior['high'] else 'low'; msg=f'{symbol} new retained-snapshot {side} ({prior["n"]} earlier samples); NOT an all-time {side}'
                c.execute('INSERT INTO market_signals VALUES (?,?,?,?,?,?,?) ON CONFLICT(provider,symbol,kind) DO UPDATE SET observed=excluded.observed,band=excluded.band,priority=excluded.priority,message=excluded.message',(*key,q['observed'],band,70,msg,'milestone'))
    def fred_calendar(self):
        # Official FRED release dates; no time supplied, so never manufacture a time.
        key=os.getenv('FRED_API_KEY','').strip()
        if not key:
            with self.s.db() as c:
                c.execute("DELETE FROM weekly_calendar_health WHERE source='FRED date only'");upgrade.checked(c,'FRED date only','API key not configured')
            return
        try:
            d=self.market_client.get('fred','https://api.stlouisfed.org/fred/releases/dates',{'api_key':key,'file_type':'json','include_release_dates_with_no_data':'true','realtime_start':now().date().isoformat(),'realtime_end':(now()+timedelta(days=60)).date().isoformat(),'limit':1000,'sort_order':'asc'},ttl=3600)
            rows=[]
            for r in d['release_dates']:
                name=r['release_name']; day=r['date']
                if not now().date().isoformat()<=day<=(now()+timedelta(days=60)).date().isoformat():continue
                if re.search(r'consumer price|producer price|employment situation|gross domestic product|personal income|retail|job openings|industrial production|unemployment|housing starts',name,re.I):
                    rows.append(('FRED date only',day,name))
            with self.s.db() as c:
                upgrade.replace_calendar(c,'FRED date only',rows)
        except Exception as e:
            with self.s.db() as c:
                c.execute("DELETE FROM weekly_calendar_health WHERE source='FRED date only'");upgrade.checked(c,'FRED date only',type(e).__name__)
            self.s.log('WARN','FRED release dates unavailable')
    def backup(self):
        if self.s.postgres is not None: return  # PostgreSQL backups are managed by the database service.
        folder=DATA/'backups'; folder.mkdir(exist_ok=True); dest=folder/(now().strftime('%Y-%m-%d')+'.db')
        if dest.exists():return
        temp=dest.with_suffix('.tmp'); target=sqlite3.connect(temp)
        try:
            with self.s.db() as c:c.backup(target)
        finally:target.close()
        temp.replace(dest); self.s.log('INFO','Daily database backup created')
        for old in sorted(folder.glob('*.db'))[:-7]:old.unlink()
    def supervise(self):
        delay=2
        while not self.stop.is_set():
            try:self.run();return
            except Exception as exc:
                self.armed=False
                try:self.s.log('ERROR','Scanner stopped; recovery pending: '+type(exc).__name__)
                except Exception:pass
                # The lease cannot be reacquired silently. Hosted instance must restart.
                if self.s.postgres is not None:
                    try:self.s.postgres.check_lease()
                    except Exception:
                        if HOSTED_ORIGIN:os._exit(1)
                        return
                if self.stop.wait(delay):return
                delay=min(delay*2,60)
    def run(self):
        self.running=True
        try:
            self.s.log('INFO','Scanner started; live publishing disarmed')
            with ThreadPoolExecutor(max_workers=4) as pool, ThreadPoolExecutor(max_workers=4) as news_pool, ThreadPoolExecutor(max_workers=3) as priority_pool, ThreadPoolExecutor(max_workers=1) as weekly_pool, ThreadPoolExecutor(max_workers=1) as publish_pool, ThreadPoolExecutor(max_workers=1) as editorial_pool, ThreadPoolExecutor(max_workers=1) as approval_pool:
                pending={}
                while not self.stop.is_set():
                    cfg=self.s.config(); t=time.monotonic()
                    for key,f in list(pending.items()):
                        if f.done():
                            try:
                                f.result(); self.worker_status[key]={'state':'completed','at':stamp(),'since':t}
                            except Exception as e:
                                self.worker_status[key]={'state':'failed','at':stamp(),'since':t,'error':type(e).__name__}
                                self.s.log('ERROR','Worker '+key+' failed: '+type(e).__name__)
                            del pending[key]
                    if not cfg['paused']:
                        with self.s.db() as c: near=c.execute('SELECT 1 FROM calendar WHERE time BETWEEN ? AND ? LIMIT 1',(stamp(now()-timedelta(minutes=10)),stamp(now()+timedelta(minutes=5)))).fetchone()
                        def submit(key,interval,fn,*args,executor=None):
                            if key not in pending and t>=self.next.get(key,0) and not (key in ('calendar','fred_calendar','census_calendar','boc_calendar') and 'diagnostic:calendar' in pending):
                                self.worker_status[key]={'state':'pending','at':stamp(),'since':t}; self.next[key]=t+interval; pending[key]=(executor or (weekly_pool if key=='weekly' else pool)).submit(fn,*args)
                        with self.s.db() as c:enabled={r['id'] for r in c.execute('SELECT id FROM sources WHERE enabled=1')}
                        for src in SOURCES:
                            sid=src[0]
                            if sid not in enabled or not rapid.source_active(cfg,sid):continue
                            interval=editorial.scan_interval(src[5],src[5] if near and sid in ('bls','bea','fed') else cfg['interval'],self.source_failures.get(sid,0))
                            submit(sid,interval,self.source,src,executor=priority_pool if sid in ('fed','bls','bea','boe','ecb','boj') else news_pool)
                        for custom in upgrade.custom_sources(self.s):
                            if custom['id'] in enabled and rapid.source_active(cfg,custom['id']):submit(custom['id'],editorial.scan_interval(custom['interval'],cfg['interval'],self.source_failures.get(custom['id'],0)),self.measured_source,custom['id'],upgrade.scan_custom,self,custom,executor=news_pool)
                        submit('calendar',3600,self.calendar)
                        submit('census_calendar',3600,self.census_calendar)
                        submit('boc_calendar',3600,self.boc_calendar)
                        submit('editorial_reconcile',15,self.reconcile_editorial,executor=editorial_pool)
                        submit('trusted_approval',1,self.trusted_approval,executor=approval_pool)
                        submit('auto_draft',60,self.automatic_draft)
                        with self.lock:
                            for service in list(self.diagnostic_requests):
                                key='diagnostic:'+service
                                if key not in pending and (service!='calendar' or not any(k in pending for k in ('calendar','fred_calendar','census_calendar','boc_calendar'))):
                                    self.diagnostic_requests.remove(service)
                                    submit(key,0,upgrade.diagnose,self,service)
                        submit('backup',3600,self.backup)
                        submit('cache_prune',3600,self.prune_editorial_cache)
                        submit('us_market_session',300,self.us_market_session)
                        if cfg.get('market_cap_monitoring'):submit('historical_caps',21600,self.historical_caps)
                        for provider,(_,_,seconds) in PROVIDERS.items():submit(provider,seconds,self.tradfi,provider)
                        submit('fred_calendar',3600,self.fred_calendar)
                        for kind in financial.KINDS:
                            if cfg.get('financial_collection_authorized') and financial.enabled(cfg,kind):
                                submit('financial:'+kind,300 if kind=='economic' and near else 900 if kind in ('economic','earnings') else 3600,financial.scan,self,kind)
                        submit('publisher',1,self.auto,executor=publish_pool)
                        submit('x_renew',60,self.renew_x)
                        submit('weekly',15,weekly.tick,self)
                    self.wake.wait(1); self.wake.clear()
        finally:self.armed=False; self.running=False
    def prune_editorial_cache(self):
        with self.s.db() as c:
            c.execute('DELETE FROM editorial_cache WHERE created<?',(stamp(now()-timedelta(days=7)),))
            c.execute('DELETE FROM trusted_checks WHERE checked<?',(stamp(now()-timedelta(days=2)),))
            c.execute('DELETE FROM market_snapshots WHERE observed<?',(stamp(now()-timedelta(days=30)),))
            c.execute('DELETE FROM market_cap_observations WHERE day<?',((now()-timedelta(days=30)).date().isoformat(),))
            c.execute('DELETE FROM market_signals WHERE observed<?',(stamp(now()-timedelta(days=4)),))
    def auto(self):
        cfg=self.s.config()
        if self.stop.is_set() or cfg['mode']!='automatic' or not self.armed or cfg['paused']:return
        with self.s.db() as c:
            c.execute("UPDATE stories SET status='stale',reason='Expired in queue' WHERE status='ready' AND (published IS NULL OR published<?)",(stamp(now()-timedelta(minutes=cfg['max_age'])),))
            for r in c.execute("SELECT id,source,category,published FROM stories WHERE status='ready'").fetchall():
                dt=date(r['published'])
                if not dt or not now()-timedelta(minutes=freshness_minutes(cfg,r['source'],r['category']))<=dt<=now()+timedelta(minutes=2):
                    c.execute("UPDATE stories SET status='stale',reason='Expired in category freshness window' WHERE id=?",(r['id'],))
            ids=[r[0] for r in c.execute("SELECT id FROM stories WHERE status='ready' AND source<>? ORDER BY CASE WHEN source IN ('fed','bls','bea','ecb','boe','boj') AND score>=90 THEN 0 WHEN substr(headline,1,9)='BREAKING:' THEN 1 ELSE 2 END,score DESC,published DESC,id ASC LIMIT 4",(rapid.MARKET_SOURCE,))]
            ids += [r[0] for r in c.execute("SELECT id FROM stories WHERE status='ready' AND source=? ORDER BY score DESC,published DESC,id ASC LIMIT 1",(rapid.MARKET_SOURCE,))]
        for id in ids:
            try:self.publish(id,auto=True)
            except HTTPException as exc:
                if not self.armed or 'budget' in str(exc.detail).lower():break
                continue
    def publish(self,id,auto=False):
        with self.lock:
            cfg=self.s.config(); keys=credentials()
            if self.stop.is_set() or not self.armed or cfg['paused'] or cfg['mode']=='simulation' or (auto and cfg['mode']!='automatic'):raise HTTPException(409,'Live publishing is disarmed, paused or simulation mode')
            if not self.x_ready():
                self.armed=False;raise HTTPException(409,'X credentials not configured or account not connected')
            url='https://api.x.com/2/tweets'
            headers,uid=self.x_headers('POST',url,keys)
            with self.s.db() as c:
                if self.s.postgres is None: c.execute('BEGIN IMMEDIATE')
                else: c.execute('SELECT pg_advisory_xact_lock(336630)')
                r=c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone()
                if not r or r['status']!='ready' or (not auto and not r['approved']) or (auto and not r['evidence'] and not r['approved']):raise HTTPException(409,'Story not eligible for publishing')
                if c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(id,id)).fetchone():
                    c.execute("UPDATE stories SET status='review',approved=0,reason='Active editorial conflict; inspect evidence' WHERE id=?",(id,));return {'status':'review','reason':'Active editorial conflict'}
                dt=date(r['published']); fresh=dt and now()-timedelta(minutes=freshness_minutes(cfg,r['source'],r['category']))<=dt<=now()+timedelta(minutes=2)
                if not fresh:
                    c.execute("UPDATE stories SET status='stale',reason='Expired before publication' WHERE id=?",(id,)); return {'status':'stale','reason':'Expired before publication'}
                market_lane=r['source']==rapid.MARKET_SOURCE
                if auto and not market_lane and not rapid.source_active(cfg,r['source']) and not r['approved']:
                    c.execute("UPDATE stories SET status='review',reason='Optional source paused by focused profile' WHERE id=?",(id,));return {'status':'review','reason':'Optional source paused by focused profile'}
                if market_lane and not rapid.market_send_candidate(c,r,cfg,now(),DEFAULT_WATCH,publishable_headline):
                    c.execute("UPDATE stories SET status='stale',approved=0,reason='Market observation expired, superseded or authorization changed' WHERE id=?",(id,));return {'status':'stale','reason':'Market observation no longer eligible'}
                source_row=c.execute('SELECT enabled FROM sources WHERE id=?',(r['source'],)).fetchone()
                if source_row and not source_row['enabled']:
                    c.execute("UPDATE stories SET status='review',reason='Source disabled' WHERE id=?",(id,));return {'status':'review'}
                if not market_lane and not cfg['source_publication'].get(r['source'],r['source'] in ('fed','bls','bea')) and not r['approved']:
                    c.execute("UPDATE stories SET status='review',reason='Publication rights not authorized' WHERE id=?",(id,));return {'status':'review'}
                if auto and CATEGORY_MAP.get(r['category'],'Global News') not in cfg['categories']:
                    c.execute("UPDATE stories SET status='review',reason='Category disabled' WHERE id=?",(id,));return {'status':'review'}
                if auto and r['score']<cfg['importance'] and not r['approved']:
                    c.execute("UPDATE stories SET status='review',reason='Below current importance threshold' WHERE id=?",(id,)); return {'status':'review'}
                ev=r['evidence'] or ''
                if ev.startswith('trusted:') and not r['approved']:
                    candidate,why=trusted.assessment(c,r,cfg,now(),date,freshness_minutes,publishable_headline,format_headline,extract)
                    if not candidate:
                        c.execute("UPDATE stories SET status='review',reason=? WHERE id=?",(why,id));return {'status':'review','reason':why}
                    if not trusted.equivalent_ai(r['headline'],candidate):
                        c.execute("UPDATE stories SET headline=? WHERE id=?",(candidate,id));r=dict(r);r['headline']=candidate
                elif ev.startswith('corroborated:') and not r['approved']:
                    base=format_headline(r['title'],r['score']>=90);dated=trusted.timed_official(base,dt,now())
                    if r['headline']==base and dated!=base and publishable_headline(dated):
                        c.execute("UPDATE stories SET headline=? WHERE id=?",(dated,id));r=dict(r);r['headline']=dated
                elif ev and not r['approved'] and not market_lane:
                    official=trusted.official_candidate(c,r,cfg,now(),date,freshness_minutes,publishable_headline,extract)
                    if official and r['headline']!=official:
                        ext=extract(r['source'],r['title'],r['summary'])
                        if r['headline']==ext[0] or r['headline']==trusted.timed_official(ext[0],dt,now()):
                            c.execute("UPDATE stories SET headline=? WHERE id=?",(official,id));r=dict(r);r['headline']=official
                if (not au.trusted_origin(r['source'],r['url']) and not editorial.public_attribution_ok(r['headline'],r['title'])) or ((r['headline'] or '').startswith('BREAKING:') and now()-dt>timedelta(minutes=15)):
                    c.execute("UPDATE stories SET status='review',approved=0,reason='Attribution or BREAKING urgency check failed' WHERE id=?",(id,));return {'status':'review'}
                if not publishable_headline(r['headline']):
                    c.execute("UPDATE stories SET status='review',reason='Invalid text-only headline' WHERE id=?",(id,));return {'status':'review'}
                if not r['approved']:
                    ev=r['evidence'] or ''
                    if market_lane:
                        verified=bool(rapid.market_send_candidate(c,r,cfg,now(),DEFAULT_WATCH,publishable_headline))
                    elif ev.startswith('trusted:'):
                        verified=bool(candidate and trusted.equivalent_ai(r['headline'],candidate))
                    elif ev.startswith('corroborated:'):
                        other=c.execute('SELECT * FROM stories WHERE id=?',(int(ev.split(':')[1]),)).fetchone() if ev.split(':')[1].isdigit() else None
                        enabled={x['id']:bool(x['enabled']) for x in c.execute('SELECT id,enabled FROM sources')}
                        verified=other and au.eligible_pair(r,other,cfg,enabled,now(),date,freshness_minutes) and r['headline']==trusted.timed_official(format_headline(r['title'],r['score']>=90),dt,now()) and not c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(other['id'],other['id'])).fetchone()
                    else:
                        ext=extract(r['source'],r['title'],r['summary']) if au.trusted_origin(r['source'],r['url']) else None
                        verified=bool(ext and trusted.official_candidate(c,r,cfg,now(),date,freshness_minutes,publishable_headline,extract)==r['headline'] and ext[1]==ev)
                    if not verified or c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(id,id)).fetchone():
                        c.execute("UPDATE stories SET status='review',reason='Evidence no longer eligible; inspect source and rights' WHERE id=?",(id,));return {'status':'review'}
                if weekly.cooldown(c) or c.execute('SELECT 1 FROM retry_state WHERE not_before>? LIMIT 1',(stamp(),)).fetchone():
                    self.armed=False;raise HTTPException(409,'X rate-limit cooldown still active')
                if weekly.blocked(c) or c.execute("SELECT 1 FROM stories WHERE status IN ('unknown','sending') LIMIT 1").fetchone():
                    self.armed=False;raise HTTPException(409,'Uncertain X delivery must be reconciled before more sends')

                for old in c.execute("SELECT headline,title,url FROM stories WHERE (status IN ('published','unknown','sending') OR (status='rejected' AND reason='Uncertain delivery abandoned; never retry')) AND attempted>?",(stamp(now()-timedelta(hours=24)),)):
                    if same(r['headline'],old['headline'] or '') or au.near_duplicate(r['headline'],old['headline'] or '') or same(editorial.display_title(r['title']),editorial.display_title(old['title'])) or au.near_duplicate(editorial.display_title(r['title']),editorial.display_title(old['title'])):
                        c.execute("UPDATE stories SET status='duplicate',reason='Similar headline already sent or unresolved' WHERE id=?",(id,));return {'status':'duplicate','reason':'Similar headline already sent or unresolved'}
                month=now().strftime('%Y-%m'); used=weekly.used(c)
                if used+cfg['price']>cfg['budget']+1e-9:
                    self.armed=False;raise HTTPException(409,'Estimated monthly publishing budget exhausted')
                c.execute("UPDATE stories SET status='sending',attempted=?,cost=? WHERE id=?",(stamp(),cfg['price'],id)); attempt=c.execute('INSERT INTO attempts(story,at,cost,result) VALUES (?,?,?,?) RETURNING id',(id,stamp(),cfg['price'],'sending')).fetchone()[0]
                if uid:c.execute('INSERT INTO x_attempt_identity VALUES (?,?,?)',(attempt,id,uid))
            url='https://api.x.com/2/tweets'; status='unknown'; reason='Uncertain delivery; inspect X before resolving'; xid=None; retry_at=None; code=None
            try:
                if self.s.postgres is not None:self.s.postgres.check_lease()
                response=requests.post(url,json={'text':r['headline']},headers=headers,timeout=(5,20),allow_redirects=False)
                if response.status_code in (200,201):
                    xid=str(response.json().get('data',{}).get('id',''))
                    if xid.isdigit():status='published'; reason='X confirmed post ID'
                elif response.status_code in (400,401,402,403,404,422,429):
                    code=response.status_code;status='failed'; reason='X rejected request (HTTP '+str(code)+'); no automatic retry'
                    if code==402:reason='X payment or credits unavailable (HTTP 402); check provider console'
                    if code==429:
                        # Only an explicit 429 can be requeued; never retry a timeout or 5xx.
                        headers=getattr(response,'headers',{})
                        try:delay=max(60,int(headers.get('Retry-After',60)),int(headers.get('x-rate-limit-reset',0))-int(time.time()))
                        except (ValueError,TypeError):delay=300
                        retry_at=stamp(now()+timedelta(seconds=min(delay,86400*7)))
            except (requests.RequestException,ValueError,AttributeError,RuntimeError):pass
            with self.s.db() as c:
                c.execute('UPDATE stories SET status=?,reason=?,xid=?,sent=? WHERE id=?',(status,reason,xid,stamp() if status=='published' else None,id)); c.execute('UPDATE attempts SET result=? WHERE id=?',(status,attempt))
                if retry_at:c.execute('INSERT INTO retry_state VALUES (?,?,?) ON CONFLICT(story) DO UPDATE SET not_before=excluded.not_before,code=excluded.code',(id,retry_at,code))
                else:c.execute('DELETE FROM retry_state WHERE story=?',(id,))
            if status!='published':
                self.armed=False
                if code==401 and self.oauth_mode():self.xaccount.mark('reconnect required')
            self.s.log('INFO' if status=='published' else 'WARN','Story '+str(id)+' '+status)
            return {'status':status,'xid':xid,'reason':reason,'http_status':code}

store=None; engine=None; sessions={}; password_hash=None; salt=None; login_attempts=[]; session_lock=threading.Lock()
def setup(password,postgres=None):
    global store,engine,password_hash,salt
    salt=secrets.token_bytes(16); password_hash=hashlib.scrypt(password.encode(),salt=salt,n=16384,r=8,p=1); store=Store(str(DATA/'newsx.db'),postgres=postgres); engine=Engine(store)
@asynccontextmanager
async def lifespan(app):
    if engine is None:
        raise RuntimeError('Start with python -m newsx.app (password required)')
    t=threading.Thread(target=engine.supervise,daemon=True); t.start()
    try: yield
    finally:
        engine.armed=False; engine.stop.set(); engine.wake.set(); t.join(timeout=5)
app=FastAPI(title='NEWSX',docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
app.mount('/static',StaticFiles(directory=Path(__file__).parent/'static'),name='static')
@app.middleware('http')
async def guard(req:Request,call_next):
    hosts=(urlsplit(HOSTED_ORIGIN).netloc,) if HOSTED_ORIGIN else ('127.0.0.1:8765','localhost:8765','127.0.0.1','localhost','testserver')
    origins=(HOSTED_ORIGIN,) if HOSTED_ORIGIN else ('http://127.0.0.1:8765','http://localhost:8765','http://testserver')
    # Railway probes use healthcheck.railway.app rather than the public hostname.
    if req.url.path=='/healthz' and req.method in ('GET','HEAD') and req.headers.get('host')=='healthcheck.railway.app' and HOSTED_ORIGIN:
        return await call_next(req)
    if req.headers.get('host','') not in hosts:return JSONResponse({'detail':'Invalid Host'},403)
    if req.method not in ('GET','HEAD') and req.headers.get('origin') not in origins:return JSONResponse({'detail':'Invalid Origin'},403)
    if (req.url.path.startswith('/api/') and req.url.path!='/api/login') or req.url.path=='/auth/x/callback':
        token=req.cookies.get('newsx_session','')
        with session_lock: sess=sessions.get(token)
        if not sess or sess[1]<time.time():return JSONResponse({'detail':'Authentication required'},401)
        if req.method not in ('GET','HEAD') and not hmac.compare_digest(req.headers.get('x-csrf-token',''),sess[0]):return JSONResponse({'detail':'Invalid CSRF token'},403)
    try:
        response=await call_next(req)
    except Exception as exc:
        if not req.url.path.startswith('/api/'):raise
        # Do not log request bodies, query strings, provider responses or exception values.
        frame=traceback.extract_tb(exc.__traceback__)[-1]
        logging.getLogger('uvicorn.error').error('NEWSX API failure: %s at %s:%d (%s)',type(exc).__name__,Path(frame.filename).name,frame.lineno,frame.name)
        response=JSONResponse({'detail':'Internal server error. Check Railway deployment logs.'},500)
    response.headers['Referrer-Policy']='no-referrer'; response.headers['Cache-Control']='no-store'; response.headers['X-Content-Type-Options']='nosniff'; response.headers['X-Frame-Options']='DENY'; response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-src https://sslecal2.investing.com; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if HOSTED_ORIGIN:response.headers['Strict-Transport-Security']='max-age=31536000'
    return response
@app.api_route('/healthz',methods=['GET','HEAD'])
def health():
    # No credentials, source names, or database contents in the probe.
    try:
        if not engine or not engine.running:return JSONResponse({'status':'unavailable'},503,headers={'Cache-Control':'no-store'})
        with store.db() as c:c.execute('SELECT 1').fetchone()
        return JSONResponse({'status':'ok'},headers={'Cache-Control':'no-store'})
    except Exception:return JSONResponse({'status':'unavailable'},503,headers={'Cache-Control':'no-store'})
@app.get('/')
def index():return FileResponse(Path(__file__).parent/'static'/'index.html')
@app.post('/api/login')
def login(data:dict):
    with session_lock:
        login_attempts[:]=[x for x in login_attempts if x>time.time()-60]
        if len(login_attempts)>=8:raise HTTPException(429,'Too many login attempts')
        login_attempts.append(time.time())
        for key in list(sessions):
            if sessions[key][1]<time.time():sessions.pop(key,None)
    pw=str(data.get('password',''))
    if len(pw)>256 or not hmac.compare_digest(hashlib.scrypt(pw.encode(),salt=salt,n=16384,r=8,p=1),password_hash):raise HTTPException(401,'Incorrect password')
    token=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(32)
    with session_lock:sessions[token]=(csrf,time.time()+12*3600)
    r=JSONResponse({'csrf':csrf}); r.set_cookie('newsx_session',token,httponly=True,secure=bool(HOSTED_ORIGIN),samesite='lax' if xauth.selected() else 'strict',max_age=12*3600); return r
@app.get('/api/session')
def session(req:Request):return {'csrf':sessions[req.cookies['newsx_session']][0]}
@app.post('/api/logout')
def logout(req:Request):
    with session_lock:sessions.pop(req.cookies.get('newsx_session'),None)
    r=JSONResponse({'ok':True});r.delete_cookie('newsx_session',secure=bool(HOSTED_ORIGIN),httponly=True,samesite='strict');return r
def ai_summary(c):
    month=now().strftime('%Y-%m');r=c.execute('SELECT COUNT(*) AS requests,COALESCE(SUM(input_tokens),0) AS input_tokens,COALESCE(SUM(output_tokens),0) AS output_tokens,COALESCE(SUM(estimated_cost),0) AS estimated_cost,COALESCE(SUM(reserved_cost),0) AS reserved_cost FROM ai_usage WHERE substr(at,1,7)=?',(month,)).fetchone()
    return {k:r[k] for k in ('requests','input_tokens','output_tokens','estimated_cost','reserved_cost')}

@app.get('/api/state')
def state():
    with store.db() as c:
        cfg=store.config()
        counts={r[0]:r[1] for r in c.execute('SELECT status,COUNT(*) FROM stories GROUP BY status')}; month=now().strftime('%Y-%m'); cost=weekly.used(c)
        day=now().astimezone(ZoneInfo('Asia/Manila')).replace(hour=0,minute=0,second=0,microsecond=0); today=c.execute("SELECT COUNT(*) FROM stories WHERE status='published' AND sent>=?",(stamp(day),)).fetchone()[0]
        today+=c.execute("SELECT COUNT(*) FROM weekly_attempts WHERE result='published' AND at>=?",(stamp(day),)).fetchone()[0]
        detected_today=sum(1 for r in c.execute("SELECT source,category,published FROM stories WHERE detected>=? AND published>=? AND status NOT IN ('stale','duplicate','superseded')",(stamp(day),stamp(now()-timedelta(minutes=cfg['max_age'])))) if date(r['published']) and now()-timedelta(minutes=freshness_minutes(cfg,r['source'],r['category']))<=date(r['published'])<=now()+timedelta(minutes=2))
        return {'rapid_stats':rapid.stats(c,cfg,now(),day,date,stamp,freshness_minutes),'multiasset_quotes':multiasset.view(c,cfg,now(),PROVIDERS,DEFAULT_WATCH),'market_signals':[dict(r) for r in c.execute('SELECT * FROM market_signals ORDER BY observed DESC LIMIT 100')],'version':__version__,'weekly_jobs':weekly.list_jobs(store,summary=True),'weekly_schedule':weekly.next_slots(now()),'weekly_market_options':list(weekly.MARKETS),'cloud_ai':cloud_ai.readiness(),'editorial_health':resolution.health(c,stamp(day)), 'approval_batch':engine.approval_batch or rapid.last_batch(c), 'editorial_workers':[{**{k:v for k,v in x.items() if k!='since'},'name':name,'elapsed_seconds':round(max(0,time.monotonic()-x['since']),1)} for name,x in engine.worker_status.copy().items() if name in ('editorial_reconcile','trusted_approval','auto_draft','publisher','weekly')],'macro_observations':upgrade.macro_rows(c),'watchdog':upgrade.watchdog_rows(c.execute('SELECT * FROM sources'),SOURCES,now()),'confirmed_cost_estimate':weekly.used(c,confirmed=True),'detected_today':detected_today,'fomc_dates':[dict(r) for r in c.execute('SELECT * FROM fomc_dates WHERE day>=? ORDER BY day',(now().astimezone(ZoneInfo('America/New_York')).date().isoformat(),))],'counts':counts,'source_scan_metrics':[dict(r) for r in c.execute('SELECT * FROM source_scan_metrics')],'source_activity':[dict(r) for r in c.execute("SELECT source,COUNT(*) AS records,MAX(detected) AS last_detected,MAX(published) AS last_published FROM stories WHERE detected>=? GROUP BY source",(stamp(now()-timedelta(hours=24)),))],'provider_meta':[{'id':k,'name':v[0],'key_configured':not v[1] or bool(os.getenv(v[1],'').strip()),'watch':cfg['market_watch'].get(k,DEFAULT_WATCH[k])} for k,v in PROVIDERS.items()],'provider_health':[dict(r) for r in c.execute('SELECT * FROM provider_health')],'quotes':[dict(r) for r in c.execute('SELECT * FROM market_quotes ORDER BY provider,symbol')],'alerts':[dict(r) for r in c.execute('SELECT * FROM market_alerts ORDER BY id DESC LIMIT 30')],'credential_fields':dict(zip(KEYS,[bool(x.strip()) for x in credentials()])),'today':today,'cost':cost,'config':cfg,'armed':engine.armed,'running':engine.running,'credentials':engine.x_ready(),'x_account':engine.xaccount.status() if engine.oauth_mode() else {'mode':'legacy','ready':all(credentials())},'ai_usage':ai_summary(c),'database':'PostgreSQL' if store.postgres is not None else 'SQLite','hosted':bool(HOSTED_ORIGIN),'ollama_configured':bool(OLLAMA_URL),'sources':[dict(r) for r in c.execute('SELECT id,enabled,last,error FROM sources')],'source_meta':[{'id':s[0],'name':s[1],'category':s[3],'provenance':au.ORIGINS.get(s[0],(None,None))[0]} for s in SOURCES]+[{'id':r['id'],'name':r['name'],'category':'Custom','provenance':None} for r in upgrade.custom_sources(store)],'custom_feeds':upgrade.custom_sources(store),'calendar_advanced':upgrade.calendar_view(c),'financial_events':financial.view(c,cfg),'ai_model_names':{k:os.getenv(v[1],'')[:100] for k,v in cloud_ai.PROVIDERS.items()},'calendar_checks':[dict(r) for r in c.execute('SELECT * FROM calendar_checks ORDER BY source')],'calendar_changes':[dict(r) for r in c.execute('SELECT * FROM calendar_changes ORDER BY detected DESC LIMIT 30')],'diagnostics':[dict(r) for r in c.execute('SELECT * FROM diagnostics ORDER BY service')],'date_calendar':[dict(r) for r in c.execute('SELECT * FROM calendar WHERE LENGTH(time)=10 AND time>=? ORDER BY time LIMIT 100',(now().date().isoformat(),))],'calendar':[dict(r) for r in c.execute('SELECT * FROM calendar WHERE LENGTH(time)>10 AND time>=? ORDER BY time LIMIT 100',(stamp(),))],'markets':[dict(r) for r in c.execute('SELECT * FROM market')],'logs':[dict(r) for r in c.execute('SELECT * FROM logs ORDER BY id DESC LIMIT 100')]}
def story_view(row,cfg=None):
    r=dict(row); original=r.get('title') or ''; name=editorial.publisher_suffix(original)
    verified_name=(r.get('evidence') or '').removeprefix('trusted:') if (r.get('evidence') or '').startswith('trusted:') else ''
    r['publisher']=name or (verified_name if verified_name!='official' else '') or publisher(r.get('url') or '') or r['source']
    samples,lag=editorial.latency_stats([r],date)
    r['detection_latency_seconds']=lag
    if r['status'] in ('review','stale','duplicate') and not r.get('approved') and not r.get('evidence') and name and editorial.publisher_suffix(r.get('headline') or ''):
        candidate=editorial.format_money(editorial.clean_title(r['headline'],r['source'],bool(au.trusted_origin(r['source'],r['url']))))
        if publishable_headline(candidate):r['headline']=candidate
    r['display_headline']=editorial.display_title(r.get('headline') or original) if r['status']!='published' else r.get('headline')
    if r['status']!='published' and (r.get('evidence') or '').startswith('trusted:'):
        r['display_headline']=format_headline(editorial.display_title(original),(r.get('headline') or '').startswith('BREAKING:'))
    if cfg is not None:
        dt=date(r.get('published')); limit=freshness_minutes(cfg,r['source'],r['category'])
        r['freshness_limit_minutes']=limit
        r['freshness_state']='unknown' if not dt else ('fresh' if now()-timedelta(minutes=limit)<=dt<=now()+timedelta(minutes=2) else 'stale')
        r['delivery_delayed']=bool(lag is not None and lag>=15*60)
    return r

@app.get('/api/stories')
def stories(status:str='all',q:str='',offset:int=0):
    cfg=store.config()
    with store.db() as c:
        if status in ('recent','breaking'):
            cutoff=stamp(now()-timedelta(hours=24)); future=stamp(now()+timedelta(minutes=2)); term='%'+q[:200].lower()+'%'
            return [story_view(r,cfg) for r in c.execute("SELECT * FROM stories WHERE ((published>=? AND published<=?) OR (source='gdelt' AND published IS NULL AND detected>=?)) AND status NOT IN ('duplicate','rejected','superseded') AND (LOWER(title) LIKE ? OR LOWER(category) LIKE ?)"+(" AND substr(headline,1,9)='BREAKING:'" if status=='breaking' else "")+" ORDER BY COALESCE(published,detected) DESC,id DESC LIMIT 100 OFFSET ?",(cutoff,future,cutoff,term,term,max(0,offset)))]
        cfg=store.config(); filters=cfg.get('source_max_age',{}); condition=''.join(' AND (source<>? OR published>=?)' for _ in filters) if status=='fresh' else ''; extra=[v for k in filters for v in (k,stamp(now()-timedelta(minutes=freshness_minutes(cfg,k))))] if status=='fresh' else []
        if status=='fresh':
            for internal,public in CATEGORY_MAP.items():
                if public in CATEGORY_AGES or public in cfg.get('category_max_age',{}):
                    condition+=' AND (category<>? OR published>=?)';extra.extend((internal,stamp(now()-timedelta(minutes=freshness_minutes(cfg,'',internal)))))
        return [story_view(r,cfg) for r in c.execute("SELECT * FROM stories WHERE (CAST(? AS TEXT)='all' OR (CAST(? AS TEXT)='fresh' AND published>=? AND status NOT IN ('stale','duplicate','superseded')) OR (CAST(? AS TEXT)='discovery' AND published IS NULL) OR status=?) AND (LOWER(title) LIKE ? OR LOWER(category) LIKE ?)"+condition+" ORDER BY CASE WHEN published IS NULL THEN 1 ELSE 0 END,CASE WHEN published IS NULL THEN score ELSE 0 END DESC,published DESC,id DESC LIMIT 100 OFFSET ?",(status,status,stamp(now()-timedelta(minutes=store.config()['max_age'])),status,status,'%'+q[:200].lower()+'%','%'+q[:200].lower()+'%',*extra,max(0,offset)))]
@app.post('/api/x/connect')
def x_connect(req:Request,d:dict):
    if d.get('confirm')!='CONNECT X ACCOUNT':raise HTTPException(400,'Explicit account authorization required')
    with engine.lock:
        engine.armed=False
        try:return {'url':engine.xaccount.start(req.cookies['newsx_session'],HOSTED_ORIGIN)}
        except xauth.AuthError as e:raise HTTPException(409,str(e)) from None

@app.get('/auth/x/callback')
def x_callback(req:Request,state:str='',code:str='',error:str=''):
    with engine.lock:
        try:
            if error:
                engine.xaccount.consume(state,req.cookies.get('newsx_session',''));return RedirectResponse('/?x=denied',303)
            engine.xaccount.finish(state,req.cookies.get('newsx_session',''),code)
            engine.armed=False
            store.log('INFO','X account authorized; publishing remains disarmed')
            return RedirectResponse('/?x=connected',303)
        except Exception:
            store.log('WARN','X authorization failed; verify account, callback and scopes')
            return RedirectResponse('/?x=failed',303)

@app.post('/api/x/disconnect')
def x_disconnect(d:dict):
    if d.get('confirm')!='DISCONNECT X ACCOUNT':raise HTTPException(400,'Explicit disconnect required')
    with engine.lock:
        engine.armed=False
        return {'revoked':engine.xaccount.disconnect(),'note':'Local tokens removed; account identity lock retained. Revoke app in X settings if remote revocation failed.'}

@app.post('/api/x/refresh')
def x_refresh(d:dict):
    if d.get('confirm')!='ALLOW BILLABLE READ':raise HTTPException(400,'Explicit renewal approval required')
    with engine.lock:
        engine.armed=False
        try:engine.xaccount.access(force=True);return engine.xaccount.status()
        except xauth.AuthError as e:raise HTTPException(409,str(e)) from None

@app.post('/api/x/diagnostics')
def x_diagnostics(d:dict):
    if engine.oauth_mode():
        with engine.lock:
            result=engine.xaccount.status();result['authentication']='not tested';result['write_permission']='scope granted, write not verified' if result.get('ready') else 'not verified'
            if d.get('confirm')=='ALLOW BILLABLE READ' and result.get('ready'):
                try:
                    token,uid=engine.xaccount.access();actual,user,name=engine.xaccount.identity(token)
                    if uid!=actual:engine.xaccount.mark('reconnect required');engine.armed=False;raise xauth.AuthError('Account mismatch')
                    result['authentication']='authenticated';result['username']=user
                except Exception:result['authentication']='failed';engine.armed=False
            return result
    keys=credentials(); present=dict(zip(KEYS,[bool(x.strip()) for x in keys])); result={'fields':present,'authentication':'not tested','write_permission':'not verified; inspect X console'}
    if not all(present.values()):return result
    if d.get('confirm')!='ALLOW BILLABLE READ':return result
    url='https://api.x.com/2/users/me'
    try:
        r=requests.get(url,headers={'Authorization':oauth_header('GET',url,keys)},timeout=(5,15),allow_redirects=False)
        result['authentication']='authenticated' if r.status_code==200 else 'HTTP '+str(r.status_code)
    except requests.RequestException:result['authentication']='network error'
    return result
@app.get('/api/market/history')
def market_history(provider:str,symbol:str):
    if provider not in PROVIDERS or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,40}',symbol):raise HTTPException(400,'Invalid market')
    with store.db() as c:return [dict(r) for r in c.execute('SELECT * FROM market_snapshots WHERE provider=? AND symbol=? ORDER BY observed DESC LIMIT 100',(provider,symbol))]

@app.get('/api/story/{id}/blockers')
def story_blockers(id:int):
    cfg=store.config()
    with store.db() as c:
        row=c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone()
        if not row:raise HTTPException(404,'Story not found')
        r=dict(row); problems=[]; dt=date(r['published']); sid=r['source']
        if not engine.armed:problems.append('Live publishing disarmed')
        if cfg['paused']:problems.append('Scanner paused')
        if cfg['mode']!='automatic':problems.append('Operating mode is not automatic')
        if not dt or not now()-timedelta(minutes=freshness_minutes(cfg,sid,r['category']))<=dt<=now()+timedelta(minutes=2):problems.append('Timestamp outside freshness window')
        if r['score']<cfg['importance']:problems.append('Below importance threshold')
        if CATEGORY_MAP.get(r['category'],'Global News') not in cfg['categories']:problems.append('News category disabled')
        if sid==rapid.MARKET_SOURCE:
            candidate=rapid.market_send_candidate(c,r,cfg,now(),DEFAULT_WATCH,publishable_headline)
            if not candidate:problems.append('Market rights, observation freshness, session, watchlist or latest quote check failed')
            if c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(id,id)).fetchone():problems.append('Editorial flags present; inspect evidence')
            if r['status']!='ready':problems.append('Story status: '+r['status'])
            return {'blockers':problems,'auto_eligible':bool(candidate and r['status']=='ready'),'auto_reason':'Authorized market observation' if candidate else 'Market observation no longer eligible','stored_reason':r['reason'],'note':'Market lane shares account, budget and delivery safeguards.'}
        enabled=c.execute('SELECT enabled FROM sources WHERE id=?',(sid,)).fetchone()
        if not enabled or not enabled['enabled']:problems.append('Source disabled or not an authorized news source')
        if not rapid.source_active(cfg,sid) and not r['approved']:problems.append('Optional source paused by focused profile')
        if not cfg.get('source_publication',{}).get(sid,sid in ('fed','bls','bea')):problems.append('Source publication rights not authorized')
        if sid=='finnhub_news':
            name=trusted.identity_for(c,r)
            if not name:problems.append('Publisher identity not confirmed')
            elif not cfg.get('trusted_publisher_rights',{}).get(name):problems.append('Publisher-specific rights not authorized: '+name)
        if c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(id,id)).fetchone():problems.append('Editorial flags present; inspect evidence')
        if not cfg.get('trusted_single_source') or not cfg.get('auto_editorial_approval'):problems.append('Trusted automatic approval disabled')
        if not r.get('evidence') and not r.get('approved'):problems.append('No current publishing approval')
        if r['status'] not in ('ready','review'):problems.append('Story status: '+r['status'])
        auto_reason=None; candidate=None
        if r['status'] in ('review','ready') and not r['approved']:
            if r['evidence'] and not r['evidence'].startswith(('trusted:','corroborated:')):
                candidate,auto_reason=trusted.extracted_assessment(c,r,cfg,now(),date,freshness_minutes,publishable_headline,extract)
            elif not (r['evidence'] or '').startswith('corroborated:'):
                candidate,auto_reason=trusted.assessment(c,r,cfg,now(),date,freshness_minutes,publishable_headline,format_headline,extract)
            if not rapid.source_active(cfg,sid):candidate=None;auto_reason='Optional source paused by focused profile'
            if auto_reason and not candidate and auto_reason not in problems:problems.append(auto_reason)
        return {'blockers':problems,'auto_eligible':bool(candidate),'auto_reason':auto_reason,'stored_reason':r['reason'],'note':'Diagnostic indicators; actual send also checks account, budget, evidence and provider responses.'}

@app.get('/api/editorial/alerts')
def editorial_alerts(status:str='active',q:str='',offset:int=0):
    if status not in ('active','resolved','archived','all'):raise HTTPException(400,'Invalid editorial filter')
    with store.db() as c:return resolution.alerts(c,status,q,offset)

@app.get('/api/editorial/dry-run')
def editorial_dry_run():
    with store.db() as c:return resolution.reconcile(c,stamp(),dry_run=True)

@app.get('/api/editorial/{id}/details')
def editorial_details(id:int,offset:int=0):
    with store.db() as c:
        rows=resolution.details(c,id,offset)
        return {'rows':rows[:100],'more':len(rows)>100}

@app.get('/api/editorial/story/{id}')
def editorial_story(id:int):
    with store.db() as c:
        row=c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone()
        if not row:raise HTTPException(404,'Story not found')
        return story_view(row,store.config())

@app.get('/api/story/{id}/related')
def story_related(id:int):
    with store.db() as c:return [dict(r) for r in c.execute('SELECT s.id,s.title,s.url,s.source,l.kind FROM story_links l JOIN stories s ON s.id=CASE WHEN l.story=? THEN l.related ELSE l.story END WHERE l.story=? OR l.related=? LIMIT 50',(id,id,id))]
@app.post('/api/settings')
def settings(d:dict):
    with engine.lock:
        validators={'ai_budget':lambda v:type(v) in (int,float) and math.isfinite(v) and 0<=v<=10000,'ai_input_price':lambda v:type(v) in (int,float) and math.isfinite(v) and 0<v<=10000,'ai_output_price':lambda v:type(v) in (int,float) and math.isfinite(v) and 0<v<=10000,'multi_source_auto':lambda v:type(v)==bool,'ai_provider':lambda v:v in ('ollama','groq','gemini','openai'),'source_first_party':lambda v:isinstance(v,dict) and all(k in au.ORIGINS and type(x)==bool for k,x in v.items()),'source_cloud_ai':lambda v:isinstance(v,dict) and all(k in ([x[0] for x in SOURCES]+[r['id'] for r in upgrade.custom_sources(store)]) and type(x)==bool for k,x in v.items()),'source_max_age':lambda v:isinstance(v,dict) and all(k in ([x[0] for x in SOURCES]+[r['id'] for r in upgrade.custom_sources(store)]) and type(x)==int and 5<=x<=1440 for k,x in v.items()),'market_watch':lambda v:isinstance(v,dict) and all(k in PROVIDERS and isinstance(a,list) and len(a)<=30 and all(isinstance(x,str) and re.fullmatch(r'[A-Z0-9]{1,12}-USD' if k=='coinbase' else r'[A-Za-z0-9._:/-]{1,40}',x) for x in a) for k,a in v.items()),'market_thresholds':lambda v:isinstance(v,dict) and len(v)<=200 and all(isinstance(k,str) and len(k)<=100 and type(n) in (float,int) and math.isfinite(n) and .01<=n<=1000 for k,n in v.items()),'provider_enabled':lambda v:isinstance(v,dict) and all(k in PROVIDERS and type(x)==bool for k,x in v.items()),'source_publication':lambda v:isinstance(v,dict) and all(k in ([x[0] for x in SOURCES]+[r['id'] for r in upgrade.custom_sources(store)]) and type(x)==bool for k,x in v.items()),'mode':lambda v:v in ('simulation','manual','automatic'),'interval':lambda v:type(v)==int and 15<=v<=3600,'max_age':lambda v:type(v)==int and 5<=v<=1440,'budget':lambda v:type(v) in (int,float) and 0<=v<=100000,'price':lambda v:type(v) in (int,float) and .001<=v<=10,'importance':lambda v:type(v)==int and 0<=v<=100,'paused':lambda v:type(v)==bool,'model':lambda v:isinstance(v,str) and bool(re.fullmatch(r'[\w.:/-]{1,80}',v)),'categories':lambda v:isinstance(v,list) and all(isinstance(x,str) and x in CATEGORIES for x in v) and len(v)==len(set(v)),'ai_enabled':lambda v:type(v)==bool,'editorial_style':lambda v:isinstance(v,str) and len(v)<=1000,'market_threshold':lambda v:type(v) in (int,float) and .5<=v<=25}
        validators['category_max_age']=lambda v:isinstance(v,dict) and all(k in CATEGORIES and type(x)==int and 5<=x<=1440 for k,x in v.items())
        validators.update({k:lambda v:type(v)==bool for k in ('weekly_recap','weekly_events','weekly_auto','weekly_ai','auto_ai_drafts','trusted_single_source','auto_editorial_approval')})
        validators.update({'weekly_format':lambda v:v in ('thread','long','manual'),'weekly_market_rights':lambda v:isinstance(v,list) and len(v)<=len(weekly.MARKETS) and all(isinstance(x,str) and x in weekly.MARKETS for x in v) and len(set(v))==len(v),'weekly_calendar_rights':lambda v:isinstance(v,list) and all(isinstance(x,str) and x in ('BLS','BEA','FOMC','FRED date only','Census','Bank of Canada') for x in v) and len(set(v))==len(v)})
        validators.update({'weekly_financial_rights':lambda v:isinstance(v,list) and all(isinstance(x,str) and x in ('earnings','economic','holidays') for x in v) and len(v)==len(set(v)),'financial_collection_authorized':lambda v:type(v)==bool,'investing_rss_authorized':lambda v:type(v)==bool,'financial_enabled':lambda v:isinstance(v,dict) and all(k in financial.KINDS and type(x)==bool for k,x in v.items()),'financial_symbols':lambda v:isinstance(v,list) and len(v)<=10 and all(isinstance(x,str) and re.fullmatch(r'[A-Z0-9.:-]{1,20}',x) for x in v),'investing_widget_url':financial.widget_url})
        validators['market_cap_monitoring']=lambda v:type(v)==bool
        validators['news_source_profile']=lambda v:v in ('focused','all')
        validators['market_auto_publish']=lambda v:type(v)==bool
        validators['market_publish_rights']=lambda v:isinstance(v,dict) and all(k in rapid.MARKET_PROVIDERS and type(x)==bool for k,x in v.items())
        validators['market_group_thresholds']=lambda v:isinstance(v,dict) and all(k in multiasset.DEFAULT_THRESHOLDS and type(x) in (int,float) and math.isfinite(x) and .01<=x<=1000 for k,x in v.items())
        validators['trusted_publisher_rights']=lambda v:isinstance(v,dict) and all(k in trusted.PUBLISHERS and type(x)==bool for k,x in v.items())
        for k,v in d.items():
            if k not in validators or not validators[k](v):raise HTTPException(400,'Invalid setting: '+k)
        for k,v in d.items():store.set(k,v)
        if d.get('investing_rss_authorized') is False:
            with store.db() as c:c.execute('UPDATE sources SET enabled=0 WHERE id=?',(financial.INVESTING,))
        if d:
            engine.armed=False
            with store.db() as c:c.execute('DELETE FROM trusted_checks')
        engine.wake.set()
    return {'ok':True}
@app.post('/api/arm')
def arm(d:dict):
    if d.get('enabled') is False:engine.armed=False;return {'armed':False}
    with engine.lock:
        if d.get('confirm')!='ENABLE LIVE' or store.config()['mode']=='simulation' or store.config()['paused'] or not engine.x_ready():raise HTTPException(409,'Select live mode, configure credentials, unpause, and type ENABLE LIVE')
        with store.db() as c:
            if weekly.blocked(c) or c.execute("SELECT 1 FROM stories WHERE status IN ('unknown','sending') LIMIT 1").fetchone():raise HTTPException(409,'Resolve uncertain X delivery before arming')
            if weekly.cooldown(c) or c.execute('SELECT 1 FROM retry_state WHERE not_before>? LIMIT 1',(stamp(),)).fetchone():raise HTTPException(409,'X rate-limit cooldown still active')
        if engine.oauth_mode():
            if any(v[2]>time.time() for v in engine.xaccount.pending.values()):raise HTTPException(409,'Complete account authorization before arming')
            engine.x_headers('GET',xauth.ME)
        else:
            try:
                keys=credentials();r=requests.get(xauth.ME,headers={'Authorization':oauth_header('GET',xauth.ME,keys)},timeout=(5,15),allow_redirects=False);r.raise_for_status();uid=str(r.json()['data']['id'])
                if not uid.isdigit() or os.getenv('X_EXPECTED_ACCOUNT_ID','').strip() not in ('',uid):raise ValueError('Invalid expected account')
                if engine.legacy_lock and engine.legacy_lock[0]!=uid:raise ValueError('Account changed')
                engine.legacy_lock=(uid,hashlib.sha256(json.dumps(keys).encode()).hexdigest())
            except Exception:raise HTTPException(409,'Legacy account identity could not be verified') from None
        engine.armed=True; engine.wake.set();store.log('WARN','Operator armed live publishing');return {'armed':True}
@app.post('/api/scan')
def scan():
    # Request wake only; never override source cooldowns/rate limits.
    engine.wake.set();return {'ok':True}
@app.post('/api/source/{sid}')
def source_toggle(sid:str,d:dict):
    if sid==financial.INVESTING and d.get('enabled') is True and not store.config().get('investing_rss_authorized'):raise HTTPException(409,'Confirm Investing.com collection authorization in Calendar first')
    if sid not in ([s[0] for s in SOURCES]+[r['id'] for r in upgrade.custom_sources(store)]) or type(d.get('enabled'))!=bool:raise HTTPException(400,'Invalid source')
    with engine.lock,store.db() as c:
        engine.armed=False
        c.execute('UPDATE sources SET enabled=? WHERE id=?',(int(d['enabled']),sid))
        c.execute('DELETE FROM trusted_checks WHERE story IN (SELECT id FROM stories WHERE source=?)',(sid,))
    engine.wake.set()
    return {'ok':True}
@app.post('/api/custom-feed')
def custom_feed(d:dict):
    name=d.get('name');url=d.get('url');kind=d.get('format');interval=d.get('interval',300)
    if not isinstance(name,str) or not 1<=len(name.strip())<=80 or not isinstance(url,str) or kind not in ('xml','json') or type(interval)!=int or not 120<=interval<=86400 or d.get('confirm')!='AUTHORIZED FEED':raise HTTPException(400,'Valid feed and permission attestation required')
    try:upgrade.allowed_url(url)
    except ValueError as e:raise HTTPException(400,str(e)) from None
    sid='custom_'+hashlib.sha256(url.encode()).hexdigest()[:20]
    with engine.lock,store.db() as c:
        if c.execute('SELECT COUNT(*) FROM custom_feeds').fetchone()[0]>=30 and not c.execute('SELECT 1 FROM custom_feeds WHERE id=?',(sid,)).fetchone():raise HTTPException(409,'Custom feed limit reached')
        c.execute('INSERT INTO custom_feeds VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,format=excluded.format,interval=excluded.interval',(sid,name.strip(),url,kind,interval))
        c.execute('INSERT INTO sources(id,enabled) VALUES (?,0) ON CONFLICT DO NOTHING',(sid,));engine.armed=False
    return {'ok':True,'id':sid}
@app.post('/api/diagnostics')
def diagnostics(d:dict):
    allowed=['database','x','openai','calendar',*PROVIDERS]
    service=d.get('service')
    if service not in ['all',*allowed] or d.get('confirm')!='ALLOW READ CHECKS':raise HTTPException(400,'Confirm read requests')
    if store.config()['paused']:raise HTTPException(409,'Resume scanner before requesting checks')
    with engine.lock,store.db() as c:
        for key in (allowed if service=='all' else [service]):
            engine.diagnostic_requests.add(key)
            c.execute('INSERT INTO diagnostics VALUES (?,?,?,?) ON CONFLICT(service) DO UPDATE SET status=excluded.status,detail=excluded.detail,checked=excluded.checked',(key,'queued','Waiting for diagnostic worker',stamp()))
        engine.wake.set()
    return {'ok':True,'status':'queued'}
@app.get('/api/story/{id}/eligibility')
def eligibility(id:int):
    with store.db() as c:
        r=c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone()
        if not r:raise HTTPException(404,'Story not found')
        cfg=store.config();dt=date(r['published']);fresh=bool(dt and now()-timedelta(minutes=freshness_minutes(cfg,r['source'],r['category']))<=dt<=now()+timedelta(minutes=2))
        candidate,trust_reason=trusted.assessment(c,r,cfg,now(),date,freshness_minutes,publishable_headline,format_headline,extract)
        return {'trusted_policy_eligible':bool(candidate),'trusted_policy_reason':trust_reason,'status':r['status'],'reason':r['reason'],'fresh':fresh,'valid_headline':publishable_headline(r['headline'] or ''),'rights_configured':bool(cfg['source_publication'].get(r['source'],r['source'] in ('fed','bls','bea'))),'armed':engine.armed,'approved':bool(r['approved']),'source_enabled':bool(c.execute('SELECT enabled FROM sources WHERE id=?',(r['source'],)).fetchone() or r['source']=='market') and not bool(c.execute('SELECT 1 FROM sources WHERE id=? AND enabled=0',(r['source'],)).fetchone()),'editorial_flags':bool(c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(id,id)).fetchone()),'account_ready':engine.x_ready(),'within_budget':weekly.used(c)+cfg['price']<=cfg['budget']+1e-9,'freshness_limit_minutes':freshness_minutes(cfg,r['source'],r['category']),'age_minutes':round((now()-dt).total_seconds()/60,1) if dt else None,'attribution_ok':bool(au.trusted_origin(r['source'],r['url']) or editorial.public_attribution_ok(r['headline'] or '',r['title'])),'breaking_urgent':bool(not (r['headline'] or '').startswith('BREAKING:') or (dt and now()-dt<=timedelta(minutes=15))),'detection_latency_seconds':story_view(r)['detection_latency_seconds'],'note':'Final send rechecks evidence, account, duplication and budget.'}
@app.post('/api/story/{id}/review')
def review(id:int,d:dict):
    if d.get('confirm')!='I VERIFIED THE FACTS AND PUBLICATION RIGHTS' or not publishable_headline(d.get('headline','')):raise HTTPException(400,'Valid headline and editorial attestation required')
    with engine.lock,store.db() as c:
        if store.postgres is None:c.execute('BEGIN IMMEDIATE')
        else:c.execute('SELECT pg_advisory_xact_lock(336630)')
        r=c.execute('SELECT status,published,source,category,title,headline,url FROM stories WHERE id=?',(id,)).fetchone()
        if not r or r['status'] not in ('ready','review','stale') or r['source']==rapid.MARKET_SOURCE:raise HTTPException(409,'Not reviewable; market observations are immutable')
        if c.execute('SELECT 1 FROM active_editorial_flags WHERE story=? OR related=?',(id,id)).fetchone():raise HTTPException(409,'Active editorial alert; resolve original evidence before approval')
        dt=date(d.get('published') or r['published']); cfg=store.config()
        if r['published'] and dt!=date(r['published']):raise HTTPException(400,'Original publication timestamp cannot be changed')
        if r['status']=='stale' and r['published']:raise HTTPException(400,'Historical stale news cannot be requeued')
        if not au.trusted_origin(r['source'],r['url']) and not editorial.public_attribution_ok(d['headline'],r['title'],r['headline']):raise HTTPException(400,'Required publisher attribution is missing')
        if dt and d['headline'].startswith('BREAKING:') and now()-dt>timedelta(minutes=15):raise HTTPException(400,'BREAKING requires a genuinely recent development')
        if not dt or not now()-timedelta(minutes=freshness_minutes(cfg,r['source'],r['category']))<=dt<=now()+timedelta(minutes=2):raise HTTPException(400,'A verified, fresh publication timestamp is required')
        c.execute("UPDATE stories SET headline=?,published=?,approved=1,status='ready',reason='Operator verified facts, freshness and rights' WHERE id=?",(d['headline'],stamp(dt),id))
    return {'ok':True}
@app.post('/api/story/{id}/publish')
def publish(id:int):return engine.publish(id)
@app.post('/api/story/{id}/reject')
def reject(id:int):
    with engine.lock,store.db() as c:c.execute("UPDATE stories SET status='rejected',reason='Operator rejected' WHERE id=? AND status IN ('ready','review','stale')",(id,))
    return {'ok':True}
@app.post('/api/story/{id}/reconcile')
def reconcile(id:int,d:dict):
    xid=str(d.get('xid',''))
    if not xid.isdigit():raise HTTPException(400,'Enter confirmed X post ID')
    with engine.lock,store.db() as c:
        if c.execute('SELECT 1 FROM stories WHERE xid=? AND id<>?',(xid,id)).fetchone():raise HTTPException(409,'X post ID already assigned')
        if not c.execute("UPDATE stories SET status='published',xid=?,sent=?,reason='Manually reconciled X post' WHERE id=? AND status='unknown'",(xid,stamp(),id)).rowcount:raise HTTPException(409,'Not an unresolved send')
        c.execute("UPDATE attempts SET result='published' WHERE story=? AND result='unknown'",(id,))
    return {'ok':True}
@app.post('/api/story/{id}/draft')
def draft(id:int):
    if not store.config()['ai_enabled']:raise HTTPException(409,'AI disabled in Settings')
    cfg=store.config(); provider=cfg.get('ai_provider','ollama')
    if provider=='ollama' and not OLLAMA_URL:raise HTTPException(409,'Ollama server not configured; use manual drafting')
    if provider!='ollama':raise HTTPException(409,'Use the explicitly confirmed cloud draft endpoint')
    with store.db() as c:r=c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone()
    if not r:raise HTTPException(404,'Not found')
    try:return {'headline':cloud_ai.draft(r,cfg,OLLAMA_URL,publishable_headline)}
    except Exception:raise HTTPException(502,'AI unavailable or invalid draft; manual review required')

@app.post('/api/story/{id}/cloud-draft')
def cloud_draft(id:int,d:dict):
    cfg=store.config(); provider=cfg.get('ai_provider','ollama')
    if not cfg['ai_enabled'] or provider not in cloud_ai.PROVIDERS or d.get('confirm')!='ALLOW BILLABLE CLOUD DRAFT':raise HTTPException(409,'Select a cloud provider and confirm potential cost and data transfer')
    with store.db() as c:r=c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone()
    if not r:raise HTTPException(404,'Not found')
    if not cfg['source_cloud_ai'].get(r['source']):raise HTTPException(409,'Source permission for cloud AI required')
    if not cloud_ai.readiness()[provider]:raise HTTPException(409,'Cloud API key and model required')
    # Operator initiated only; bounded process-wide concurrency, no retries or silent fallbacks.
    if not engine.ai_lock.acquire(blocking=False):raise HTTPException(429,'Another draft is running')
    try:
        if time.monotonic()<engine.ai_next:raise HTTPException(429,'Cloud draft cooldown')
        engine.ai_next=time.monotonic()+15
        store.log('INFO','Operator requested '+provider+' draft for story '+str(id))
        try:return {'headline':cloud_ai.metered_draft(store,r,cfg,OLLAMA_URL,publishable_headline,stamp,ai_summary)}
        except cloud_ai.BudgetError as e:raise HTTPException(409,str(e)) from None
        except Exception:raise HTTPException(502,'Cloud AI unavailable or draft failed numerical validation')
    finally:engine.ai_lock.release()

@app.get('/api/story/{id}/intelligence')
def story_intelligence(id:int):
    with store.db() as c:
        def one(sql):
            r=c.execute(sql,(id,)).fetchone();return dict(r) if r else None
        return {'macro':one('SELECT * FROM macro_observations WHERE story=?'),'statement':one('SELECT story,published,diff FROM fomc_statements WHERE story=?'),'flags':resolution.details(c,id)[:100],'retry':one('SELECT * FROM retry_state WHERE story=?')}

@app.post('/api/forecast')
def forecast(d:dict):
    allowed={'CPI_YOY':'% YoY','PCE_YOY':'% YoY','NFP':'jobs','PPI_MOM':'% MoM','GDP_ANNUAL':'% annualized','UNEMPLOYMENT':'%'}
    series=d.get('series'); period=d.get('period',''); unit=allowed.get(series) if isinstance(series,str) else None; value=d.get('value'); source=d.get('source','')
    if not unit or not isinstance(period,str) or not re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2]|Q[1-4])',period) or (series=='GDP_ANNUAL')!=('Q' in period) or type(value) not in (float,int) or not math.isfinite(value) or abs(value)>1e9 or not isinstance(source,str) or not 5<=len(source)<=500 or d.get('confirm')!='AUTHORIZED PRE-RELEASE FORECAST':raise HTTPException(400,'Valid series, reporting period, forecast and source attestation required')
    with engine.lock,store.db() as c:
        if c.execute('SELECT 1 FROM macro_observations WHERE series=? AND period=?',(series,period)).fetchone():raise HTTPException(409,'Cannot enter a forecast after recorded release')
        c.execute('INSERT INTO forecasts VALUES (?,?,?,?,?,?) ON CONFLICT(series,period,unit) DO UPDATE SET value=excluded.value,source=excluded.source,recorded=excluded.recorded',(series,period,unit,value,source,stamp()))
    return {'ok':True}

@app.post('/api/story/{id}/retry')
def retry(id:int,d:dict):
    if d.get('confirm')!='REQUEUE REJECTED 429':raise HTTPException(400,'Explicit retry confirmation required')
    with engine.lock,store.db() as c:
        r=c.execute('SELECT * FROM retry_state WHERE story=?',(id,)).fetchone(); story=c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone()
        if not r or not story or story['status']!='failed' or r['code']!=429 or date(r['not_before'])>now():raise HTTPException(409,'No eligible retry or cooldown still active')
        dt=date(story['published']);cfg=store.config()
        if not dt or dt<now()-timedelta(minutes=freshness_minutes(cfg,story['source'],story['category'])):raise HTTPException(409,'Story expired')
        engine.armed=False
        c.execute("UPDATE stories SET status='review',approved=0,reason='Explicit 429 rejected; review again before sending' WHERE id=?",(id,));c.execute('DELETE FROM retry_state WHERE story=?',(id,))
    return {'ok':True}

@app.post('/api/story/{id}/abandon')
def abandon(id:int,d:dict):
    if d.get('confirm')!='ABANDON WITHOUT RETRY':raise HTTPException(400,'Explicit abandonment confirmation required')
    with engine.lock,store.db() as c:
        if not c.execute("UPDATE stories SET status='rejected',reason='Uncertain delivery abandoned; never retry' WHERE id=? AND status='unknown'",(id,)).rowcount:raise HTTPException(409,'No unresolved delivery')
        c.execute("UPDATE attempts SET result='abandoned_unknown' WHERE story=? AND result='unknown'",(id,))
    return {'ok':True}

@app.post('/api/story/{id}/lookup')
def lookup(id:int,d:dict):
    if d.get('confirm')!='ALLOW BILLABLE READ':raise HTTPException(400,'Explicit billable read approval required')
    keys=credentials()
    if not engine.x_ready():raise HTTPException(409,'X credentials not configured')
    with store.db() as c:r=c.execute("SELECT * FROM stories WHERE id=? AND status='unknown'",(id,)).fetchone()
    if not r or not date(r['attempted']):raise HTTPException(409,'No unresolved delivery')
    try:
        url='https://api.x.com/2/users/me'; headers,locked=engine.x_headers('GET',url,keys);res=requests.get(url,headers=headers,timeout=(5,15),allow_redirects=False);res.raise_for_status();uid=str(res.json()['data']['id'])
        if locked:
            with store.db() as c: original=c.execute('SELECT uid FROM x_attempt_identity WHERE story=? ORDER BY attempt DESC LIMIT 1',(id,)).fetchone()
            if not original or uid!=locked or uid!=original['uid']:raise ValueError('Unresolved send account mismatch or legacy send; reconcile manually')
        if not uid.isdigit():raise ValueError('invalid ID')
        start=stamp(date(r['attempted'])-timedelta(minutes=2)).replace('+00:00','Z')
        url='https://api.x.com/2/users/'+uid+'/tweets?'+urlencode({'max_results':100,'tweet.fields':'created_at','start_time':start})
        headers,_=engine.x_headers('GET',url,keys);res=requests.get(url,headers=headers,timeout=(5,15),allow_redirects=False);res.raise_for_status()
        matches=[str(x['id']) for x in res.json().get('data',[]) if x.get('text')==r['headline'] and str(x.get('id','')).isdigit() and date(x.get('created_at')) and date(x['created_at'])>=date(r['attempted'])-timedelta(minutes=2)]
        store.log('INFO','Operator X reconciliation lookup for story '+str(id))
        return {'matches':matches,'note':'Exact text matches on authenticated account; verify manually. No match is not proof of non-delivery.'}
    except Exception:raise HTTPException(502,'X lookup unavailable; do not retry uncertain send')

@app.get('/api/weekly')
def weekly_jobs():return weekly.list_jobs(store)
@app.get('/api/weekly/{job}')
def weekly_detail(job:str):
    with store.db() as c:
        r=c.execute('SELECT * FROM weekly_jobs WHERE job=?',(job,)).fetchone()
        if not r:raise HTTPException(404,'No weekly job')
        return {**dict(r),'attempts':[dict(x) for x in c.execute('SELECT part,at,text,uid,cost,result,xid,cooldown FROM weekly_attempts WHERE job=? ORDER BY at,part',(job,))]}
@app.post('/api/weekly/generate')
def weekly_generate(d:dict):
    kind=d.get('kind'); ref=now()
    if kind not in ('recap','events'):raise HTTPException(400,'Invalid weekly type')
    slot=next(x for x in weekly.scheduled(ref) if x[0]==kind)
    if ref>slot[2]+timedelta(hours=2):slot=next(x for x in weekly.scheduled(ref+timedelta(days=7)) if x[0]==kind)
    k,job,due=slot
    # Preview may be prepared early; never publish before due.
    weekly.prepare(engine,k,job,due,ref,force=True)
    return {'job':job}
@app.post('/api/weekly/{job}/edit')
def weekly_edit(job:str,d:dict):
    with engine.lock,store.db() as c:
        r=c.execute('SELECT * FROM weekly_jobs WHERE job=?',(job,)).fetchone()
        if not r or r['status'] not in ('draft','ready') or json.loads(r['parts']):raise HTTPException(409,'Weekly draft cannot be edited')
        body=d.get('body',''); approve=d.get('confirm')=='I VERIFIED EVERY CLAIM AND PUBLICATION RIGHT'
        if not weekly.validate(r['kind'],body):raise HTTPException(400,'Invalid weekly format')
        if approve and not weekly.still_valid(c,r,store.config(),now()):raise HTTPException(409,'Evidence incomplete or changed; regenerate')
        # Human edits require attestation; automated output is limited to stored evidence.
        c.execute('UPDATE weekly_jobs SET body=?,edited=1,approved=?,status=?,reason=?,updated=? WHERE job=?',(body,int(approve),'ready' if approve else 'draft','Operator verified edited weekly content' if approve else 'Edited; approval required',stamp(),job))
    return {'ok':True}
@app.post('/api/weekly/{job}/reset')
def weekly_reset(job:str,d:dict):
    if d.get('confirm')!='DISCARD WEEKLY EDITS':raise HTTPException(400,'Confirmation required')
    with engine.lock,store.db() as c:
        r=c.execute('SELECT * FROM weekly_jobs WHERE job=?',(job,)).fetchone()
        if not r or r['status'] not in ('draft','ready') or json.loads(r['parts']):raise HTTPException(409,'Weekly job not resettable')
        c.execute("UPDATE weekly_jobs SET edited=0,approved=0,updated=?,status='draft' WHERE job=?",('1970-01-01T00:00:00+00:00',job))
    weekly.prepare(engine,r['kind'],job,date(r['due']),force=True);return {'ok':True}
@app.post('/api/weekly/{job}/ai')
def weekly_ai(job:str,d:dict):
    if d.get('confirm')!='ALLOW BILLABLE WEEKLY AI':raise HTTPException(400,'Confirmation required')
    return weekly.rank_ai(engine,job)
@app.post('/api/weekly/{job}/publish')
def weekly_publish(job:str,d:dict):
    if d.get('confirm')!='PUBLISH WEEKLY CONTENT':raise HTTPException(400,'Confirmation required')
    return weekly.publish(engine,job,manual=True)
@app.post('/api/weekly/{job}/retry')
def weekly_retry(job:str,d:dict):
    if d.get('confirm')!='REQUEUE EXPLICIT WEEKLY 429':raise HTTPException(400,'Confirmation required')
    with engine.lock,store.db() as c:
        r=c.execute('SELECT * FROM weekly_jobs WHERE job=?',(job,)).fetchone()
        if not r or r['status'] not in ('failed','partial'):raise HTTPException(409,'Weekly job not retryable')
        a=c.execute('SELECT * FROM weekly_attempts WHERE job=? ORDER BY at DESC,part DESC LIMIT 1',(job,)).fetchone()
        if not a or a['result']!='failed' or not a['cooldown'] or date(a['cooldown'])>now():raise HTTPException(409,'Only an explicit 429 after cooldown can be requeued')
        if not date(r['due'])<=now()<=date(r['due'])+timedelta(hours=2):raise HTTPException(409,'Weekly window expired')
        engine.armed=False
        c.execute('UPDATE weekly_jobs SET status=?,reason=?,updated=? WHERE job=?',('partial' if json.loads(r['receipts']) else 'ready','Explicit 429 requeued by operator; rearm required',stamp(),job))
        return {'ok':True}
@app.post('/api/weekly/{job}/record-manual')
def weekly_record_manual(job:str,d:dict):
    with engine.lock,store.db() as c:
        engine.armed=False
        r=c.execute('SELECT * FROM weekly_jobs WHERE job=?',(job,)).fetchone(); xid=d.get('xid','')
        if d.get('confirm')!='I PUBLISHED THIS WEEKLY CONTENT MANUALLY' or not isinstance(xid,str) or not re.fullmatch(r'[0-9]{1,19}',xid):raise HTTPException(400,'Confirm manually published X post ID')
        if not r or r['status'] not in ('draft','ready') or json.loads(r['parts']) or not weekly.validate(r['kind'],r['body']):raise HTTPException(409,'Weekly job cannot be marked manually published')
        if c.execute('SELECT 1 FROM weekly_attempts WHERE xid=?',(xid,)).fetchone() or c.execute('SELECT 1 FROM stories WHERE xid=?',(xid,)).fetchone():raise HTTPException(409,'Post ID already recorded')
        for row in c.execute("SELECT receipts FROM weekly_jobs WHERE status='published'"):
            if xid in json.loads(row['receipts']):raise HTTPException(409,'Post ID already recorded')
        c.execute("UPDATE weekly_jobs SET status='published',receipts=?,reason='Operator recorded manually published content; no API charge recorded',updated=? WHERE job=?",(json.dumps([xid]),stamp(),job))
        return {'status':'published'}
@app.post('/api/weekly/{job}/resolve')
def weekly_resolve(job:str,d:dict):
    # Never retry unknown delivery. Operator can permanently abandon or record exact confirmed post.
    with engine.lock,store.db() as c:
        engine.armed=False
        r=c.execute('SELECT * FROM weekly_jobs WHERE job=?',(job,)).fetchone()
        if not r or r['status']!='unknown':raise HTTPException(409,'No unknown weekly delivery')
        a=c.execute("SELECT * FROM weekly_attempts WHERE job=? AND result='unknown' ORDER BY at DESC LIMIT 1",(job,)).fetchone()
        if not a:raise HTTPException(409,'Missing uncertain attempt')
        if d.get('confirm')=='ABANDON WITHOUT RETRY':
            c.execute("UPDATE weekly_jobs SET status='abandoned',reason='Uncertain delivery abandoned; never retry',updated=? WHERE job=?",(stamp(),job));return {'status':'abandoned'}
        xid=d.get('xid','')
        if d.get('confirm')!='I INSPECTED X AND CONFIRMED EXACT POST' or not isinstance(xid,str) or not re.fullmatch(r'[0-9]{1,19}',xid):raise HTTPException(400,'Confirm exact X post and ID')
        receipts=json.loads(r['receipts']);parts=json.loads(r['parts'])
        if a['part']!=len(receipts) or a['text']!=parts[a['part']] or xid in receipts or c.execute('SELECT 1 FROM weekly_attempts WHERE xid=?',(xid,)).fetchone() or c.execute('SELECT 1 FROM stories WHERE xid=?',(xid,)).fetchone():raise HTTPException(409,'Receipt mismatch or duplicate ID')
        receipts.append(xid); status='published' if len(receipts)==len(parts) else 'partial'
        c.execute("UPDATE weekly_attempts SET result='published',xid=? WHERE request_id=?",(xid,a['request_id']))
        c.execute('UPDATE weekly_jobs SET status=?,receipts=?,reason=?,updated=? WHERE job=?',(status,json.dumps(receipts),'Operator confirmed exact X post',stamp(),job))
        return {'status':status}

def main():
    import uvicorn, webbrowser
    pw=getpass.getpass('Set session dashboard password (12+ characters): ')
    if len(pw)<12 or len(pw)>256:sys.exit('Password must be 12–256 characters')
    setup(pw);print('NEWSX: http://127.0.0.1:8765 — live publishing disarmed')
    threading.Timer(1.5,lambda:webbrowser.open('http://127.0.0.1:8765')).start()
    uvicorn.run(app,host='127.0.0.1',port=8765,access_log=False)
if __name__=='__main__':main()
