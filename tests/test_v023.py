import json, os, tempfile, unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient
from newsx.core import Store, stamp, now, publishable_headline, format_headline, same
from newsx import app as web
from newsx.marketdata import Client, parse_finnhub, parse_twelve, observations, treasury

class ProviderTests(unittest.TestCase):
    def test_finnhub(self):
        q=parse_finnhub('SPY',{'c':105,'pc':100,'t':int(now().timestamp())})
        self.assertAlmostEqual(q['change'],5);self.assertEqual(q['basis'],'previous close')
        with self.assertRaises(ValueError):parse_finnhub('SPY',{'c':0,'pc':100,'t':1})
    def test_twelve_date_not_fetch_time(self):
        q=parse_twelve('EUR/USD',{'close':'1.1','previous_close':'1.0','datetime':'2026-12-11','currency':'USD'})
        self.assertEqual(q['observed'],'2026-12-11');self.assertAlmostEqual(q['change'],10)
    def test_yields_in_bps(self):
        rows=[{'date':'2026-12-10','value':'4.0'},{'date':'2026-12-11','value':'4.1'},{'date':'2026-12-12','value':'.'}]
        q=observations('DGS10',rows,'fred','rate %');self.assertAlmostEqual(q['change'],10);self.assertEqual(q['observed'],'2026-12-11')
    def test_treasury_xml(self):
        raw=b'<feed xmlns:m="urn:m" xmlns:d="urn:d"><entry><m:properties><d:NEW_DATE>2026-12-10T00:00:00</d:NEW_DATE><d:BC_2YEAR>4.00</d:BC_2YEAR></m:properties></entry><entry><m:properties><d:NEW_DATE>2026-12-11T00:00:00</d:NEW_DATE><d:BC_2YEAR>4.20</d:BC_2YEAR></m:properties></entry></feed>'
        self.assertAlmostEqual(list(treasury(raw,['BC_2YEAR']))[0]['change'],20)
    def test_eia_and_nyfed_observations(self):
        q=observations('oil',[{'period':'2026-12-01','value':'100'},{'period':'2026-12-08','value':'95'}],'eia','thousand barrels','period');self.assertAlmostEqual(q['change'],-5)
        q=observations('SOFR',[{'effectiveDate':'2026-12-10','percentRate':4},{'effectiveDate':'2026-12-11','percentRate':4.03}],'nyfed','rate %','effectiveDate','percentRate');self.assertAlmostEqual(q['change'],3)
    def test_cache_and_failure_cooldown(self):
        f=Mock(return_value=(b'{"c":100}',{}));client=Client(f)
        client.get('finnhub','https://example.test');client.get('finnhub','https://example.test');self.assertEqual(f.call_count,1)
        f.side_effect=RuntimeError('credential-value');
        with self.assertRaisesRegex(RuntimeError,'provider request failed'):client.get('fred','https://example.test')
        with self.assertRaisesRegex(RuntimeError,'cooling down'):client.get('fred','https://example.test')
        self.assertEqual(f.call_count,2)
    def test_prefix_boundary(self):
        self.assertTrue(publishable_headline('JUST IN: Gold rises.'));self.assertTrue(publishable_headline('BREAKING: Fed cuts rates.'))
        for t in ('NEW: Gold rises.','Gold rises.','JUST IN: BREAKING: Gold rises.','JUST IN: https://example.com','JUST IN: #gold','BREAKING: '):self.assertFalse(publishable_headline(t),t)
        self.assertEqual(format_headline('NEW: Gold rises.'),'JUST IN: Gold rises.');self.assertTrue(same('BREAKING: Gold rises.','JUST IN: Gold rises.'))

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        for k,v in [('DATA',Path(self.tmp.name)),('sessions',{}),('login_attempts',[])]:
            p=patch.object(web,k,v);p.start();self.addCleanup(p.stop)
        web.setup('test-password-12345678');self.s=web.store;self.e=web.engine;self.c=TestClient(web.app);self.h={'Origin':'http://testserver'};self.h['X-CSRF-Token']=self.c.post('/api/login',json={'password':'test-password-12345678'},headers=self.h).json()['csrf']
    def add(self,title,dt,url):
        self.s.add('un',dict(title=title,summary='',published=stamp(dt) if dt else None,url=url))
    def test_fresh_and_order(self):
        t=now();self.add('Fresh report one',t,'https://news.un.org/1');self.add('Old article',t-timedelta(days=5),'https://news.un.org/2');self.add('Fresh report two',t-timedelta(minutes=5),'https://news.un.org/3');self.add('Undated report',None,'https://news.un.org/4')
        r=self.c.get('/api/stories?status=fresh').json();self.assertEqual([x['title'] for x in r],['Fresh report one','Fresh report two']);self.assertEqual(len(self.c.get('/api/stories?status=discovery').json()),1)
        self.assertEqual(self.c.get('/api/state').json()['detected_today'],2)
    def test_market_alert_dedup_and_initial_baseline(self):
        cfg=self.s.config();q={'provider':'finnhub','symbol':'SPY','price':100,'change':0,'observed':stamp(now()-timedelta(minutes=3)),'unit':'USD','basis':'previous close'};self.e.save_quote(q,cfg)
        q.update(price=105,change=5,observed=stamp(now()-timedelta(minutes=2)));self.e.save_quote(q,cfg);self.e.save_quote(q,cfg)
        with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM market_alerts').fetchone()[0],1);self.assertEqual(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0],0)
    def test_diagnostics_requires_consent(self):
        with patch.object(web,'credentials',return_value=('a','b','c','d')),patch.object(web.requests,'get',return_value=Mock(status_code=200)) as get:
            r=self.c.post('/api/x/diagnostics',json={},headers=self.h).json();self.assertEqual(r['authentication'],'not tested');get.assert_not_called()
            r=self.c.post('/api/x/diagnostics',json={'confirm':'ALLOW BILLABLE READ'},headers=self.h).json();self.assertEqual(r['authentication'],'authenticated');self.assertIn('not verified',r['write_permission']);self.assertEqual(get.call_count,1)
    def test_legacy_headline_migration(self):
        self.add('Gold rises',now(),'https://news.un.org/1')
        with self.s.db() as c:c.execute("UPDATE stories SET headline='NEW: Gold rises',status='ready',approved=1")
        s=Store(self.s.path)
        with s.db() as c:r=c.execute('SELECT * FROM stories').fetchone();self.assertEqual(r['headline'],'JUST IN: Gold rises');self.assertEqual(r['status'],'review');self.assertEqual(r['approved'],0)
    def test_review_freshness(self):
        self.add('Gold rises',now()-timedelta(days=1),'https://news.un.org/1');r=self.c.get('/api/stories').json()[0]
        response=self.c.post('/api/story/'+str(r['id'])+'/review',json={'headline':'JUST IN: Gold rises','confirm':'I VERIFIED THE FACTS AND PUBLICATION RIGHTS'},headers=self.h);self.assertEqual(response.status_code,400)
    def test_config_validation(self):
        self.assertEqual(self.c.post('/api/settings',json={'market_thresholds':{'finnhub:SPY':0}},headers=self.h).status_code,400)
        self.assertEqual(self.c.post('/api/settings',json={'market_watch':{'finnhub':['SPY']},'market_thresholds':{'finnhub:SPY':1.5}},headers=self.h).status_code,200)
    def test_source_freshness_and_disabled_source(self):
        self.s.set('source_max_age',{'un':5});self.add('Older source news',now()-timedelta(minutes=10),'https://news.un.org/older');self.assertEqual(self.c.get('/api/stories?status=fresh').json(),[])
        self.s.add('bls',dict(title='Consumer Price Index',url='https://www.bls.gov/cpi',summary='Over the last 12 months, the all items index increased 3.7 percent.',published=stamp()))
        with self.s.db() as c:
            r=c.execute("SELECT id FROM stories WHERE source='bls'").fetchone();c.execute("UPDATE sources SET enabled=0 WHERE id='bls'")
        self.e.armed=True
        with patch.object(web,'credentials',return_value=('a','b','c','d')),patch.object(web.requests,'post') as post:
            self.assertEqual(self.e.publish(r[0],True)['status'],'review');post.assert_not_called()
    def test_unverified_discovery_cannot_block_official_release(self):
        self.s.add('gdelt',dict(title='Consumer Price Index',summary='',url='https://example.org/cpi',published=None))
        self.s.add('bls',dict(title='Consumer Price Index',summary='Over the last 12 months, the all items index increased 3.7 percent.',url='https://www.bls.gov/cpi',published=stamp()))
        with self.s.db() as c:self.assertEqual(c.execute("SELECT status FROM stories WHERE source='bls'").fetchone()[0],'ready')
