import os,tempfile,unittest,threading,json
from unittest.mock import patch,Mock
from datetime import timedelta
from pathlib import Path
from newsx.core import *
from newsx import app as web
from fastapi import HTTPException
from fastapi.testclient import TestClient

class CoreTests(unittest.TestCase):
    def test_rss_and_timestamp(self):
        raw=b'<rss><channel><item><title>CPI</title><link>https://www.bls.gov/test</link><description>All items</description><pubDate>Fri, 11 Dec 2026 13:30:00 GMT</pubDate></item></channel></rss>'
        r=list(parse_feed(raw))[0]; self.assertEqual(r['title'],'CPI');self.assertEqual(r['published'],'2026-12-11T13:30:00+00:00')
    def test_untrusted_xml(self):
        with self.assertRaises(Exception):list(parse_feed(b'<!DOCTYPE x [<!ENTITY a "test">]><rss>&a;</rss>'))
    def test_fomc(self):
        result=extract('fed','FOMC statement','The Committee decided to lower the target range for the federal funds rate by 1/4 percentage point to 3-1/2 to 3-3/4 percent.')
        self.assertIsNotNone(result);self.assertIn('lowers',result[0]);self.assertIn('3-1/2',result[0])
    def test_cpi_no_monthly_confusion(self):
        self.assertIsNone(extract('bls','Consumer Price Index','The all items index rose 0.3 percent in November.'))
        self.assertIn('3.7% year over year',extract('bls','Consumer Price Index','Over the last 12 months, the all items index increased 3.7 percent.')[0])
    def test_ppi_nfp_gdp_pce(self):
        self.assertIn('0.2%',extract('bls','Producer Price Index','The Producer Price Index for final demand increased 0.2 percent in November, seasonally adjusted')[0])
        self.assertIn('150,000',extract('bls','Employment Situation','Total nonfarm payroll employment increased by 150,000 in November')[0])
        self.assertIn('2.1%',extract('bea','Gross Domestic Product','Real gross domestic product (GDP) increased at an annual rate of 2.1 percent in the third quarter of 2026')[0])
        self.assertIn('2.8%',extract('bea','Personal Income and Outlays','From the same month one year ago, the PCE price index increased 2.8 percent')[0])
    def test_untrusted_not_extract(self):self.assertIsNone(extract('gdelt','CPI','Over the last 12 months, the all items index increased 3.7 percent.'))
    def test_text_only(self):
        for x in ('https://abc.com','hello #news','x.com','a\nline','a'*281,'$BTC $ETH'):
            self.assertFalse(valid_headline(x),x)
        self.assertTrue(valid_headline('JUST IN: U.S. CPI rises 3.7%.'))
    def test_dedup(self):
        self.assertTrue(same('JUST IN: U.S. CPI rises 3.7%.','JUST IN: U.S. CPI rises 3.7%'))
        self.assertFalse(same('JUST IN: U.S. CPI rises 3.7%.','JUST IN: U.S. CPI rises 3.8%.'))
    def test_calendar(self):
        future=(now()+timedelta(days=1)).strftime('%Y%m%dT133000Z');raw=f'BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:{future}\nSUMMARY:Consumer Price Index\nEND:VEVENT\nEND:VCALENDAR'
        self.assertEqual(list(parse_calendar(raw,'BLS'))[0]['title'],'Consumer Price Index')
    def test_oauth_signature(self):
        # Twitter published OAuth 1.0 signature example includes form params, so test a fixed JSON-body vector separately.
        header=oauth_header('POST','https://api.x.com/2/tweets',('key','secret','token','toksecret'),'nonce',1234567890)
        self.assertIn('oauth_signature="',header);self.assertNotIn('toksecret',header);self.assertEqual(header,oauth_header('POST','https://api.x.com/2/tweets',('key','secret','token','toksecret'),'nonce',1234567890))

class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=str(Path(self.tmp.name)/'test.db');self.s=Store(self.path);self.e=web.Engine(self.s)
        self.keys=patch.object(web,'credentials',return_value=('k','s','t','ts'));self.keys.start()
    def tearDown(self):self.keys.stop();self.tmp.cleanup()
    def add(self,source='bls',old=False,url='https://www.bls.gov/cpi',title='Consumer Price Index',summary='Over the last 12 months, the all items index increased 3.7 percent.'):
        self.s.add(source,dict(title=title,url=url,summary=summary,published=stamp(now()-timedelta(hours=13)) if old else stamp()))
        with self.s.db() as c:return dict(c.execute('SELECT * FROM stories ORDER BY id DESC LIMIT 1').fetchone())
    def live(self):self.s.set('mode','automatic');self.e.armed=True
    def test_classification(self):
        self.assertEqual(self.add()['status'],'ready');self.assertEqual(self.add(old=True,url='https://www.bls.gov/old',title='CPI prior release')['status'],'stale');self.assertEqual(self.add(source='gdelt',url='https://example.org/cpi',title='Different CPI report')['status'],'review')
    def test_duplicate(self):self.add();self.assertEqual(self.add(url='https://www.bls.gov/cpi2')['status'],'duplicate')
    @patch.object(web.requests,'post')
    def test_disarmed(self,post):
        r=self.add()
        with self.assertRaises(HTTPException):self.e.publish(r['id'],True)
        post.assert_not_called()
    @patch.object(web.requests,'post')
    def test_budget(self,post):
        r=self.add();self.live();self.s.set('budget',0)
        with self.assertRaises(HTTPException):self.e.publish(r['id'],True)
        post.assert_not_called()
    @patch.object(web.requests,'post')
    def test_success_once(self,post):
        r=self.add();self.live();post.return_value=Mock(status_code=201,json=lambda:{'data':{'id':'123'}})
        self.assertEqual(self.e.publish(r['id'],True)['status'],'published')
        with self.assertRaises(HTTPException):self.e.publish(r['id'],True)
        self.assertEqual(post.call_count,1)
    @patch.object(web.requests,'post',side_effect=web.requests.Timeout)
    def test_timeout_no_retry(self,post):
        r=self.add();self.live();self.assertEqual(self.e.publish(r['id'],True)['status'],'unknown');self.assertFalse(self.e.armed)
        self.e.armed=True
        with self.assertRaises(HTTPException):self.e.publish(r['id'],True)
        self.assertEqual(post.call_count,1)
    @patch.object(web.requests,'post')
    def test_stale_at_send(self,post):
        r=self.add();self.live()
        with self.s.db() as c:c.execute('UPDATE stories SET published=? WHERE id=?',(stamp(now()-timedelta(hours=13)),r['id']))
        self.assertEqual(self.e.publish(r['id'],True)['status'],'stale');post.assert_not_called()
    def test_restart_recovery(self):
        r=self.add()
        with self.s.db() as c:c.execute("UPDATE stories SET status='sending' WHERE id=?",(r['id'],))
        s=Store(self.path)
        with s.db() as c:self.assertEqual(c.execute('SELECT status FROM stories').fetchone()[0],'unknown')
    @patch.object(web.requests,'post')
    def test_429_disarm(self,post):
        r=self.add();self.live();post.return_value=Mock(status_code=429);self.assertEqual(self.e.publish(r['id'],True)['status'],'failed');self.assertFalse(self.e.armed)

class SecurityTests(unittest.TestCase):
    def test_api_auth_csrf(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(web,'DATA',Path(tmp)):
            web.setup('testing-long-password');c=TestClient(web.app)
            self.assertEqual(c.get('/api/state').status_code,401)
            self.assertEqual(c.post('/api/login',json={'password':'testing-long-password'}).status_code,403)
            h={'Origin':'http://testserver'};r=c.post('/api/login',json={'password':'testing-long-password'},headers=h);self.assertEqual(r.status_code,200)
            self.assertEqual(c.get('/api/state').status_code,200)
            self.assertEqual(c.post('/api/settings',json={'budget':0},headers=h).status_code,403)
            h['X-CSRF-Token']=r.json()['csrf'];self.assertEqual(c.post('/api/settings',json={'budget':0},headers=h).status_code,200)
            self.assertEqual(c.post('/api/settings',json={'daily_limit':30},headers=h).status_code,400)
            self.assertEqual(c.post('/api/arm',json={'enabled':True,'confirm':'ENABLE LIVE'},headers=h).status_code,409)
            self.assertEqual(c.get('/api/state',headers={'Host':'evil.example'}).status_code,403)
if __name__=='__main__':unittest.main()
