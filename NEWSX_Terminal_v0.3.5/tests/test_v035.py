"""Rapid publishing regression fixtures. No external provider or X requests."""
import tempfile, unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch, Mock
from newsx import app, rapid, trusted
from newsx.core import Store, now, stamp, date, freshness_minutes, publishable_headline
from newsx.marketdata import DEFAULT_WATCH, Client

class RapidTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/'db'); self.s=Store(self.path); self.e=app.Engine(self.s)
        self.s.set('importance',50); self.s.set('source_publication',{'finnhub_news':True,'boe':True,'bls':True,'fed':True,'un':True});self.s.set('trusted_publisher_rights',{'Reuters':True});self.s.set('auto_ai_drafts',False)
    def add(self,title='German manufacturers brace for rising energy costs',suffix='fixture',source='finnhub_news',summary='',age=0):
        domain={'un':'news.un.org','boe':'www.bankofengland.co.uk','fed':'www.federalreserve.gov','bls':'www.bls.gov'}.get(source,'www.reuters.com')
        return self.s.add(source,dict(title=title,url='https://'+domain+'/business/'+suffix,summary=summary,published=stamp(now()-timedelta(minutes=age)),publisher='Reuters'))
    def row(self,i):
        with self.s.db() as c:return dict(c.execute('SELECT * FROM stories WHERE id=?',(i,)).fetchone())
    def market_rows(self):
        with self.s.db() as c:return [dict(x) for x in c.execute("SELECT * FROM stories WHERE source='market_signal' ORDER BY id")]
    def market(self,provider='coinbase',symbol='BTC-USD',delta=4.2,seconds=0,price=100,basis=None):
        q=dict(provider=provider,symbol=symbol,change=delta,price=price,observed=stamp(now()-timedelta(seconds=seconds)),unit='USD',basis=basis or ('24h rolling; fetch time only' if provider=='coinbase' else 'previous close'))
        self.e.save_quote(q,self.s.config());return q
    def allow_market(self,provider='coinbase'):
        self.s.set('market_auto_publish',True); self.s.set('market_publish_rights',{provider:True})
    def send(self,code=201):
        self.e.armed=True
        with patch.object(app,'credentials',return_value=('a','b','c','d')),patch.object(app.requests,'post',return_value=Mock(status_code=code,json=lambda:{'data':{'id':'123'}})) as post:
            self.e.auto();return post
    def test_focused_profile_retains_switches(self):
        cfg=self.s.config();self.assertEqual(cfg['news_source_profile'],'focused');self.assertEqual(len(rapid.FOCUSED),9)
        self.assertFalse(rapid.source_active(cfg,'un')); self.assertTrue(rapid.source_active(cfg,'finnhub_news'))
        with self.s.db() as c:self.assertEqual(c.execute("SELECT enabled FROM sources WHERE id='un'").fetchone()[0],1)
        i=self.add('United Nations opens new regional coordination center',source='un');self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'review');self.assertIn('focused profile',self.row(i)['reason'])
        self.s.set('news_source_profile','all')
        with self.s.db() as c:c.execute('DELETE FROM trusted_checks')
        self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'ready')
    def test_no_fixed_verb_required_and_generic_still_held(self):
        i=self.add();j=self.add('How investors can navigate a turbulent financial market','guide')
        self.assertFalse(trusted.VERB.search(self.row(i)['title']))
        self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'ready');self.assertEqual(self.row(j)['status'],'review')
        self.assertIn('Reuters reports',self.row(i)['headline'])
    def test_rights_and_uncertainty_still_hold(self):
        i=self.add('Company weighs possible expansion amid regulatory uncertainty');j=self.add('Company faces investigation into alleged fraud','risk')
        self.s.set('source_publication',{'finnhub_news':False});self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'review')
        self.s.set('source_publication',{'finnhub_news':True})
        with self.s.db() as c:c.execute('DELETE FROM trusted_checks')
        self.e.trusted_approval();self.assertEqual(self.row(j)['status'],'review')
    def test_e2e_detection_to_send_and_persistent_stats(self):
        i=self.add();b=self.e.trusted_approval();self.assertEqual(b['approved'],1);p=self.send();p.assert_called_once();self.assertEqual(self.row(i)['status'],'published')
        restarted=app.Engine(Store(self.path));self.assertFalse(restarted.armed);self.assertEqual(restarted.approval_batch['approved'],1)
        with self.s.db() as c:self.assertEqual(c.execute('SELECT lane FROM rapid_approvals WHERE story=?',(i,)).fetchone()[0],'news')
        with self.s.db() as c:stats=rapid.stats(c,self.s.config(),now(),now().replace(hour=0,minute=0,second=0,microsecond=0),date,stamp,freshness_minutes)
        self.assertEqual(stats['published_24h'],1);self.assertEqual(stats['published_total'],1);self.assertEqual(stats['active_review'],0)
    def test_source_fetched_finnhub_end_to_end(self):
        with patch.dict('os.environ',{'FINNHUB_API_KEY':'fixture'}),patch.object(self.e.market_client,'get',return_value=[{'headline':'German manufacturers brace for rising energy costs','summary':'','url':'https://www.reuters.com/business/fixture','source':'Reuters','datetime':int(now().timestamp())}]):
            src=next(s for s in app.SOURCES if s[0]=='finnhub_news');self.e.source(src)
        self.assertEqual(self.e.trusted_approval()['approved'],1);self.send().assert_called_once()
    def test_expired_review_not_counted_at_midnight(self):
        i=self.add();j=self.add('Company opens factory near regional port','old',age=1600)
        with self.s.db() as c:c.execute("UPDATE stories SET status='review' WHERE id=?",(j,))
        with self.s.db() as c:stats=rapid.stats(c,self.s.config(),now(),now(),date,stamp,freshness_minutes)
        self.assertEqual(stats['fresh_total'],1);self.assertEqual(stats['active_review'],1);self.assertEqual(stats['expired_review'],1);self.assertEqual(stats['detected_24h'],2)
    def test_ai_unavailable_deterministic_fallback(self):
        self.s.set('auto_ai_drafts',True);self.s.set('source_cloud_ai',{'finnhub_news':True});i=self.add()
        with patch.object(app.cloud_ai,'readiness',return_value={'openai':True}),patch.object(app.cloud_ai,'metered_draft',side_effect=TimeoutError) as ai:
            self.e.trusted_approval();ai.assert_called_once()
        self.assertEqual(self.row(i)['status'],'ready');self.assertIn(self.row(i)['title'],self.row(i)['headline'])
    def test_market_default_monitor_only_and_rights_required(self):
        self.market(seconds=10);self.assertEqual(self.market_rows(),[])
        self.s.set('market_auto_publish',True);self.market(seconds=5,price=101);self.assertEqual(self.market_rows(),[])
    def test_coinbase_market_uses_fetch_time_and_separate_queue(self):
        self.allow_market();self.market();r=self.market_rows()[0];self.assertEqual(r['status'],'ready');self.assertEqual(r['evidence'],'market:observation');self.assertIn('stats fetched',r['headline']);self.assertIn('24h',r['headline'])
        self.assertEqual(self.e.trusted_approval()['checked'],0);self.send().assert_called_once();self.assertEqual(self.row(r['id'])['status'],'published')
        with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_flags').fetchone()[0],0)
    def test_market_rights_revocation_and_expiry_block_send(self):
        self.allow_market();self.market();r=self.market_rows()[0];self.s.set('market_publish_rights',{});self.send().assert_not_called();self.assertEqual(self.row(r['id'])['status'],'stale')
        self.allow_market('finnhub');self.market('finnhub','NVDA',seconds=300);self.assertEqual(len(self.market_rows()),1)
    def test_new_quote_replaces_unsent_market_job_and_threshold_reversal(self):
        self.allow_market();self.market(seconds=30);self.market(seconds=15,delta=5.0,price=101)
        self.assertEqual([r['status'] for r in self.market_rows()],['superseded','ready']);self.market(seconds=0,delta=.1,price=98)
        self.assertEqual([r['status'] for r in self.market_rows()],['superseded','superseded']);self.send().assert_not_called()
    def test_same_observation_and_cooldown_no_duplicate(self):
        self.allow_market();self.market(seconds=30);self.market(seconds=30);self.send().assert_called_once();self.market(seconds=15,delta=6.0,price=102);self.assertEqual(len(self.market_rows()),1)
    def test_finnhub_requires_confirmed_open_session(self):
        self.allow_market('finnhub');self.market('finnhub','NVDA',seconds=30);self.assertEqual(self.market_rows(),[])
        with self.s.db() as c:c.execute('INSERT INTO market_sessions VALUES (?,?,?)',('finnhub','Open (provider)',stamp()))
        self.market('finnhub','NVDA',seconds=0,delta=8.43,price=105);self.assertIn('Nvidia ($NVDA)',self.market_rows()[0]['headline']);self.send().assert_called_once()
    def test_market_tampering_and_newer_quote_send_guard(self):
        self.allow_market();self.market();r=self.market_rows()[0]
        with self.s.db() as c:c.execute('UPDATE stories SET headline=? WHERE id=?',('JUST IN: Bitcoin up 99%.',r['id']))
        self.send().assert_not_called();self.assertEqual(self.row(r['id'])['status'],'stale')
    def test_market_unknown_delivery_disarms_shared_sender(self):
        self.allow_market();self.market();r=self.market_rows()[0];p=self.send(500);p.assert_called_once();self.assertFalse(self.e.armed);self.assertEqual(self.row(r['id'])['status'],'unknown')
        i=self.add();self.e.trusted_approval();self.e.armed=True
        with patch.object(app,'credentials',return_value=('a','b','c','d')),patch.object(app.requests,'post') as post:self.e.auto();post.assert_not_called()
        self.assertEqual(self.row(i)['status'],'ready')
    def test_scheduler_end_to_end_automatic_publish(self):
        import threading, time
        from contextlib import ExitStack
        with self.s.db() as c:c.execute("UPDATE sources SET enabled=CASE WHEN id='finnhub_news' THEN 1 ELSE 0 END")
        self.s.set('provider_enabled',{name:False for name in app.PROVIDERS})
        delivered=threading.Event(); send_calls=[]
        def send(*args,**kwargs):
            send_calls.append(kwargs['json']['text']);delivered.set()
            return Mock(status_code=201,json=lambda:{'data':{'id':'123'}})
        with ExitStack() as stack:
            stack.enter_context(patch.dict('os.environ',{'FINNHUB_API_KEY':'fixture'}))
            stack.enter_context(patch.object(self.e.market_client,'get',return_value=[{'headline':'German manufacturers brace for rising energy costs','summary':'','url':'https://www.reuters.com/business/fixture','source':'Reuters','datetime':int(now().timestamp())}]))
            for method in ('calendar','census_calendar','boc_calendar','fred_calendar','backup','prune_editorial_cache','us_market_session','renew_x','tradfi'):
                stack.enter_context(patch.object(self.e,method,return_value=None))
            stack.enter_context(patch.object(app.weekly,'tick',return_value=None))
            stack.enter_context(patch.object(app,'credentials',return_value=('a','b','c','d')))
            stack.enter_context(patch.object(app.requests,'post',side_effect=send))
            stack.enter_context(patch.object(app.requests,'get',side_effect=AssertionError('unexpected network call')))
            self.e.armed=True;t0=time.monotonic();thread=threading.Thread(target=self.e.run,daemon=True);thread.start()
            try:self.assertTrue(delivered.wait(9),'Automatic scheduler never dispatched');elapsed=time.monotonic()-t0
            finally:self.e.stop.set();self.e.wake.set();thread.join(10)
            self.assertFalse(thread.is_alive());self.assertEqual(len(send_calls),1);self.assertLess(elapsed,10)
        with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM stories WHERE status='published'").fetchone()[0],1)
        print(f'Mocked scheduler startup-to-X-submission: {elapsed:.3f}s')

    def test_cached_coinbase_fetch_timestamp_not_relabelled(self):
        client=Client(Mock(return_value=(b'{"last":"100","open":"95"}',{})))
        a,t=client.get('coinbase','https://api.exchange.coinbase.com/products/BTC-USD/stats',with_time=True)
        with patch('newsx.marketdata.stamp',return_value='2099-01-01T00:00:00+00:00'):
            b,u=client.get('coinbase','https://api.exchange.coinbase.com/products/BTC-USD/stats',with_time=True)
        self.assertEqual(a,b);self.assertEqual(t,u);client.fetch.assert_called_once()

if __name__=='__main__':unittest.main()
