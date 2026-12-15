import os, tempfile, unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch, Mock
from fastapi.testclient import TestClient
from newsx import app as web, multiasset as m, weekly
from newsx.core import Store, now, stamp, classify
from newsx.marketdata import Client, PROVIDERS, DEFAULT_WATCH, parse_twelve

class MultiAssetTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/'test.db'); self.s=Store(self.path);self.e=web.Engine(self.s)
    def q(self,s='BTC-USD',price=100,change=-3.2,minutes=3,provider='coinbase',unit='USD',basis='24h rolling; fetch time only'):
        return dict(provider=provider,symbol=s,price=price,change=change,observed=stamp(now()-timedelta(minutes=minutes)),unit=unit,basis=basis)
    def test_market_classification(self):
        for sym in ('BTC-USD','ETH-USD','SOL-USD','XRP-USD','DOGE-USD'):
            self.assertEqual(classify(sym+' falls 3.5% over 24 hours','')[0],'Crypto')
        self.assertEqual(classify('XRP falls 3.5%','')[0],'Crypto')
        for provider,sym,unit,group in [('finnhub','NVDA','USD','Stocks'),('finnhub','IBIT','USD','ETFs'),('twelve','XAU/USD','USD','Commodities'),('fred','SP500','index','Indices'),('fred','DGS10','rate %','Bonds'),('fred','VIXCLS','index','Volatility'),('twelve','USD/JPY','JPY','Forex')]:self.assertEqual(m.asset(provider,sym,unit)[0],group)
    def test_no_quote_news_false_conflict(self):
        cfg=self.s.config()
        for minute,price,change in [(4,100,-3.05),(3,99,-3.07),(2,98,-3.13),(1,97,-6.2)]:
            self.e.save_quote(self.q(price=price,change=change,minutes=minute),cfg)
        with self.s.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_flags').fetchone()[0],0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM market_signals WHERE kind='movement'").fetchone()[0],1)
            self.assertGreater(c.execute("SELECT priority FROM market_signals WHERE kind='movement'").fetchone()[0],70)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM market_snapshots').fetchone()[0],4)
            self.assertIn('NOT an all-time low',c.execute("SELECT message FROM market_signals WHERE kind='milestone'").fetchone()[0])
        self.e.save_quote(self.q(price=100,change=-.1,minutes=0),cfg)
        with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM market_signals WHERE kind='movement'").fetchone()[0],0)
    def test_legacy_migration_preserves_receipts(self):
        with self.s.db() as c:
            c.execute("DELETE FROM config WHERE k='multiasset_v031'")
            for i,status in enumerate(('review','ready','published','unknown')):
                title=f'XRP-USD falls 3.{i}% over 24 hours on Coinbase'
                c.execute('INSERT INTO stories(source,title,url,summary,published,detected,category,score,headline,evidence,status,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',('coinbase',title,'https://exchange.coinbase.com/trade/XRP-USD?i='+str(i),'',stamp(),stamp(),'Global',60,'JUST IN: '+title,'',status,'old'))
        s=Store(self.path)
        with s.db() as c:self.assertEqual([r['status'] for r in c.execute('SELECT status FROM stories ORDER BY id')],['duplicate','duplicate','published','unknown'])
        self.assertIsNone(s.add('coinbase',dict(title='XRP-USD falls 3.1% over 24 hours on Coinbase',url='https://exchange.coinbase.com/',published=stamp(),summary='')))
    def test_quality_timestamp_not_live(self):
        ref=now();q=self.q(minutes=1)
        self.assertEqual(m.quality(q,ref),'Recently fetched · quote time unknown')
        self.assertEqual(m.quality(self.q(minutes=9),ref),'Stale')
        q=self.q(s='NVDA',provider='finnhub',minutes=10,basis='previous close');self.assertEqual(m.quality(q,ref),'Delayed')
        self.assertEqual(m.quality(q,ref,{'state':'Closed','fetched':stamp(ref)}),'Closed market · last quote')
        self.assertEqual(m.quality({'price':None},ref),'Unavailable')
        self.assertEqual(m.quality({**q,'observed':ref.date().isoformat()},ref),'Dated / delayed')
    def test_threshold_overrides_and_units(self):
        cfg=self.s.config();q=self.q(s='DGS10',provider='fred',unit='rate %',change=11)
        self.assertEqual(m.threshold(q,cfg),10);cfg['market_group_thresholds']={'Bonds':5};self.assertEqual(m.threshold(q,cfg),5);cfg['market_thresholds']={'fred:DGS10':8};self.assertEqual(m.threshold(q,cfg),8)
    def test_missing_assets_and_out_of_order(self):
        self.e.save_quote(self.q(price=101,minutes=2),self.s.config());self.e.save_quote(self.q(price=999,minutes=4),self.s.config())
        with self.s.db() as c:
            rows=m.view(c,self.s.config(),now(),PROVIDERS,DEFAULT_WATCH)
            self.assertEqual(next(x for x in rows if x['symbol']=='BTC-USD')['price'],101)
            self.assertIsNone(next(x for x in rows if x['symbol']=='NVDA')['price'])
    def test_cap_only_real_dated_observations(self):
        ref=now();day=ref.date().isoformat();prior=(ref.date()-timedelta(days=1)).isoformat();d={'symbol':'NVDA','currency':'USD','data':[{'atDate':prior,'marketCapitalization':100},{'atDate':day,'marketCapitalization':105}]}
        rows=m.parse_caps('NVDA',d,ref);self.assertEqual(len(rows),2)
        with self.s.db() as c:c.executemany('INSERT INTO market_cap_observations VALUES (?,?,?,?,?)',[(*r,stamp()) for r in rows])
        self.s.set('market_cap_monitoring',True)
        with self.s.db() as c:
            cap=next(x for x in m.view(c,self.s.config(),ref,PROVIDERS,DEFAULT_WATCH) if x['symbol']=='NVDA')['market_cap_change'];self.assertEqual(cap['change_percent'],5);self.assertEqual(cap['raw_change'],5);self.assertIn('unverified',cap['scale'])
        with self.assertRaises(ValueError):m.parse_caps('TSLA',d,ref)
        self.assertIsNone(m.cap_change(0,100));self.assertIsNone(m.cap_change(float('nan'),100))
    def test_optional_cap_no_calls(self):
        with patch.object(self.e.market_client,'get') as get:self.e.historical_caps();get.assert_not_called()
    def test_quote_symbol_entitlement_isolated(self):
        f=Mock(side_effect=[RuntimeError('HTTP 403'),(b'{"c":100}',{})]);cl=Client(f);url='https://api.twelvedata.com/quote'
        with self.assertRaises(ValueError):cl.get('twelve',url,{'symbol':'DXY'})
        with self.assertRaises(ValueError):cl.get('twelve',url,{'symbol':'DXY'})
        with patch('newsx.marketdata.time.sleep'):self.assertEqual(cl.get('twelve',url,{'symbol':'XAU/USD'})['c'],100)
        self.assertEqual(f.call_count,2)
    def test_reject_ambiguous_index_and_invalid_symbol(self):
        with self.assertRaises(ValueError):parse_twelve('DAX',{'symbol':'DAX','type':'ETF','close':100,'previous_close':99,'datetime':'2026-12-01'})
        with patch.object(self.e.market_client,'get') as get:
            with self.assertRaises(ValueError):list(self.e.market_client.read('coinbase',['../../foo']))
            get.assert_not_called()
    def test_api_blockers_and_history_security(self):
        with patch.object(web,'DATA',Path(self.tmp.name)),patch.object(web,'sessions',{}),patch.object(web,'login_attempts',[]):
            web.setup('test-password-12345678');client=TestClient(web.app)
            self.assertIn(client.get('/api/market/history?provider=coinbase&symbol=BTC-USD').status_code,(401,403))
            h={'Origin':'http://testserver'};h['X-CSRF-Token']=client.post('/api/login',json={'password':'test-password-12345678'},headers=h).json()['csrf']
            web.engine.save_quote(self.q(),web.store.config());self.assertEqual(len(client.get('/api/market/history?provider=coinbase&symbol=BTC-USD').json()),1)
            self.assertEqual(client.get('/api/market/history?provider=bad&symbol=x').status_code,400)
            self.assertEqual(client.post('/api/settings',headers=h,json={'market_watch':{'coinbase':['../../foo']}}).status_code,400)
            id=web.store.add('finnhub_news',dict(title='Nvidia announces investment in AI infrastructure',summary='',published=stamp(),url='https://www.reuters.com/business/fixture',publisher='Reuters'))
            result=client.get(f'/api/story/{id}/blockers').json()['blockers'];self.assertIn('Live publishing disarmed',result);self.assertIn('Source publication rights not authorized',result)
            self.assertEqual(client.post('/api/settings',headers=h,json={'market_group_thresholds':{'Stocks':0}}).status_code,400)
            self.assertFalse(web.engine.armed)
    def test_weekly_new_series(self):
        self.assertEqual(weekly.MARKETS['DGS30'][1],'bps');self.assertIn('DHHNGSP',weekly.MARKETS)
        self.assertIn('SOL-USD',weekly.MARKETS)
