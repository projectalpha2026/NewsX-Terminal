import os, tempfile, unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch, Mock
from newsx import financial as f, app as web, upgrade, weekly
from newsx.core import Store, now, stamp
from newsx.marketdata import Client

class FinancialTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(str(Path(self.tmp.name)/'test.db'));self.e=web.Engine(self.s)
    def test_defaults_safe(self):
        cfg=self.s.config();self.assertFalse(cfg['financial_collection_authorized']);self.assertEqual(cfg['max_age'],1440);self.assertFalse(self.e.armed)
        with self.s.db() as c:self.assertEqual(c.execute('SELECT enabled FROM sources WHERE id=?',(f.INVESTING,)).fetchone()[0],0)
        with patch.object(self.e.market_client,'get') as get:f.scan(self.e,'earnings');get.assert_not_called()
    def test_earnings_and_missing(self):
        rows=f.rows_for('earnings',{'earningsCalendar':[{'symbol':'TEST','date':'2026-12-15','year':2026,'quarter':4,'epsActual':1.25,'epsEstimate':1.0,'revenueActual':200,'revenueEstimate':None,'hour':'amc'}]})
        r=rows[0];self.assertEqual(r['eps_surprise'],{'difference':.25,'percent':25.0});self.assertIsNone(r['revenue_surprise']);self.assertIsNone(r['previous']);self.assertEqual(r['time'],'2026-12-15')
        self.assertEqual(f.surprise(-.5,-1),{'difference':.5,'percent':50.0});self.assertIsNone(f.surprise(1,0)['percent']);self.assertIsNone(f.surprise(float('nan'),1))
    def test_ipo_not_confirmed_listing(self):
        r=f.rows_for('ipo',{'ipoCalendar':[{'name':'Test issuer','symbol':'TEST','date':'2026-12-15','price':'10-12','status':'expected','exchange':'NASDAQ'}]})[0]
        self.assertEqual(r['status'],'expected');self.assertEqual(r['price'],'10-12');self.assertIsNone(r['actual']);self.assertEqual(r['country'],'Unknown')
    def test_actions_and_holiday(self):
        self.assertEqual(f.rows_for('dividends',[{'date':'2026-12-15','amount':0.3,'currency':'USD'}],'TEST')[0]['actual'],.3)
        self.assertEqual(f.rows_for('splits',[{'date':'2026-12-15','fromFactor':1,'toFactor':4}],'TEST')[0]['to_factor'],4)
        self.assertEqual(f.rows_for('holidays',{'data':[{'atDate':'2026-12-25','eventName':'Holiday','tradingHour':''}]})[0]['time'],'2026-12-25')
    def test_te_precision_and_future_actual(self):
        ref=now();dt=(ref+timedelta(days=1)).isoformat();base={'CalendarId':'1','Event':'Inflation Rate','Country':'Japan','Date':dt,'DateSpan':'0','Actual':'3%','Forecast':'2%','Previous':'1%','TEForecast':'4%','Importance':3}
        r=f.te_rows([base],ref)[0];self.assertIsNone(r['actual']);self.assertEqual(r['forecast'],'2%');self.assertEqual(r['previous'],'1%');self.assertEqual(r['country'],'Japan');self.assertEqual(r['impact'],'High')
        r=f.te_rows([{**base,'DateSpan':'1'}],ref)[0];self.assertEqual(len(r['time']),10);self.assertIsNone(r['actual'])
        r=f.te_rows([{**base,'Date':(ref-timedelta(days=1)).replace(tzinfo=None).isoformat()}],ref)[0];self.assertEqual(r['actual'],'3%');self.assertTrue(r['time'].endswith('+00:00'))
    def test_widget_allowlist(self):
        self.assertTrue(f.widget_url('https://sslecal2.investing.com/?lang=1'))
        for u in ('javascript:alert(1)','https://sslecal2.investing.com.evil.test/?a=1','https://sslecal2.investing.com@evil.test/?a=1','http://sslecal2.investing.com/?a=1','https://sslecal2.investing.com:443/?a=1','https://sslecal2.investing.com/evil?a=1'):
            self.assertFalse(f.widget_url(u))
    def test_bad_payload_not_empty_success(self):
        with self.assertRaises(ValueError):f.rows_for('earnings',{'error':'restricted'})
        with self.assertRaises(ValueError):f.rows_for('earnings',{'earningsCalendar':[{'date':'bad'}]})
        self.assertEqual(f.rows_for('earnings',{'earningsCalendar':[]}),[])
    def test_collection_snapshot_and_failure_not_news(self):
        self.s.set('financial_collection_authorized',True)
        with patch.dict(os.environ,{'FINNHUB_API_KEY':'fake'}),patch.object(self.e.market_client,'get',return_value={'earningsCalendar':[{'symbol':'TEST','date':'2026-12-15'}]}):f.scan(self.e,'earnings')
        with self.s.db() as c:
            self.assertEqual(len(f.view(c,self.s.config())),1);self.assertEqual(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0],0)
        with patch.dict(os.environ,{'FINNHUB_API_KEY':'fake'}),patch.object(self.e.market_client,'get',side_effect=RuntimeError('secret token')):f.scan(self.e,'earnings')
        with self.s.db() as c:
            rows=f.view(c,self.s.config());self.assertEqual(len(rows),1);self.assertIn('refresh failed',rows[0]['data_status']);self.assertNotIn('secret',c.execute('SELECT error FROM calendar_checks').fetchone()[0])
        self.s.set('financial_collection_authorized',False)
        with self.s.db() as c:self.assertEqual(f.view(c,self.s.config()),[])
    def test_optional_entitlement_does_not_disable_news(self):
        fetch=Mock(side_effect=[RuntimeError('HTTP 403'),(b'[]',{})]);cl=Client(fetch)
        with patch('newsx.marketdata.time.sleep'):
            with self.assertRaises(RuntimeError):cl.get('finnhub','https://finnhub.io/api/v1/stock/split')
            self.assertEqual(cl.get('finnhub','https://finnhub.io/api/v1/news'),[])
            with self.assertRaises(RuntimeError):cl.get('finnhub','https://finnhub.io/api/v1/stock/split')
        self.assertEqual(fetch.call_count,2)
    def test_rss_authorization_gate(self):
        src=next(x for x in web.SOURCES if x[0]==f.INVESTING)
        with self.s.db() as c:c.execute('UPDATE sources SET enabled=1 WHERE id=?',(f.INVESTING,))
        with patch.object(web,'fetch') as fetch:self.e._source(src);fetch.assert_not_called()
    def test_weekly_financial_rights_and_revalidation(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        due=datetime(2026,12,13,12,tzinfo=ZoneInfo('Asia/Manila'));ref=due-timedelta(minutes=10)
        self.s.set('financial_collection_authorized',True);self.s.set('weekly_financial_rights',['earnings']);self.s.set('financial_symbols',['TEST'])
        with self.s.db() as c:
            for provider in ('BLS','BEA','FOMC'):weekly.calendar_health(c,provider,ref)
            f.save(c,'earnings',f.rows_for('earnings',{'earningsCalendar':[{'symbol':'TEST','date':'2026-12-15'}]}),ref)
            c.execute('UPDATE calendar_checks SET checked=?',(stamp(ref),))
            body,ev=weekly.events(c,self.s.config(),due,ref);self.assertIn('TEST earnings',body);self.assertTrue(ev['complete'])
        self.s.set('weekly_financial_rights',[])
        with self.s.db() as c:self.assertNotIn('TEST earnings',weekly.events(c,self.s.config(),due,ref)[0])
