"""Offline evidence, security, queue and provider-contract regressions. No live sends."""
import tempfile, unittest, os, json
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch, Mock
from fastapi.testclient import TestClient
from newsx.core import Store, stamp, now, publishable_headline, same, parse_feed
from newsx import app as web, autonomy as au, ai

class AutonomousTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.s=Store(str(Path(self.temp.name)/'test.db'));self.e=web.Engine(self.s)
        self.p=patch.object(web,'credentials',return_value=('k','s','t','ts'));self.p.start();self.addCleanup(self.p.stop)
    def add(self,sid,url,title,summary='',dt=None,body=''):
        id=self.s.add(sid,dict(title=title,url=url,summary=summary,published=stamp(dt)),body)
        with self.s.db() as c:return dict(c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone())
    def setup_pair(self):
        self.s.set('multi_source_auto',True)
        self.s.set('source_publication',{'ecb':True,'boe':True,'fed':True,'speeches':True})
        self.s.set('source_first_party',{'ecb':True,'boe':True,'fed':True,'speeches':True})
    def pair(self):
        self.setup_pair();t='Central bank announces expansion of international payment system'
        a=self.add('ecb','https://www.ecb.europa.eu/a',t,'Original institutional statement.')
        b=self.add('boe','https://www.bankofengland.co.uk/b',t,'Independent institutional statement.')
        with self.s.db() as c:return [dict(r) for r in c.execute('SELECT * FROM stories ORDER BY id')]
    def test_opt_in_matching_pair_and_send(self):
        a,b=self.pair();self.assertEqual((a['status'],b['status']),('ready','duplicate'))
        self.assertTrue(a['evidence'].startswith('corroborated:'));self.assertTrue(publishable_headline(a['headline']))
        self.e.armed=True
        with patch.object(web.requests,'post',return_value=Mock(status_code=201,json=lambda:{'data':{'id':'123'}})) as p:
            self.assertEqual(self.e.publish(a['id'],True)['status'],'published');p.assert_called_once()
    def test_not_independent_same_agency(self):
        self.setup_pair();t='Central bank announces expansion of international payment system'
        self.add('fed','https://www.federalreserve.gov/a',t);self.add('speeches','https://www.federalreserve.gov/b',t)
        with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM stories WHERE status='ready'").fetchone()[0],0)
    def test_no_automatic_without_rights(self):
        self.setup_pair();self.s.set('source_publication',{'ecb':True})
        t='Central bank announces expansion of international payment system'
        self.add('ecb','https://www.ecb.europa.eu/a',t);self.add('boe','https://www.bankofengland.co.uk/b',t)
        with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM stories WHERE status='ready'").fetchone()[0],0)
    def test_joint_report_not_independent(self):
        self.setup_pair();t='Central bank announces expansion of international payment system'
        self.add('ecb','https://www.ecb.europa.eu/a',t,'Joint statement');self.add('boe','https://www.bankofengland.co.uk/b',t,'Joint statement')
        with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM stories WHERE status='ready'").fetchone()[0],0)
    def test_revoked_partner_permission_before_send(self):
        a,b=self.pair();self.s.set('source_publication',{'ecb':True,'boe':False});self.e.armed=True
        with patch.object(web.requests,'post') as p:
            self.assertEqual(self.e.publish(a['id'],True)['status'],'review');p.assert_not_called()
    def test_spoofed_official_domain(self):
        a=self.add('bls','https://www.bls.gov.evil.example/cpi','Consumer Price Index','Over the last 12 months, the all items index increased 3.7 percent.')
        self.assertEqual(a['status'],'review')
    def test_sensitive_corroboration_blocked(self):
        self.setup_pair();t='Central bank announces fraud allegations involving payment system'
        self.add('ecb','https://www.ecb.europa.eu/a',t);self.add('boe','https://www.bankofengland.co.uk/b',t)
        with self.s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM stories WHERE status='ready'").fetchone()[0],0)
    def test_conflicting_numbers_hold_existing_candidate(self):
        self.setup_pair();t='Central bank raises benchmark interest rate by 25 basis points'
        self.add('ecb','https://www.ecb.europa.eu/a',t);self.add('boe','https://www.bankofengland.co.uk/b',t)
        self.add('ecb','https://www.ecb.europa.eu/c',t.replace('25','50'))
        with self.s.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM stories WHERE status='ready'").fetchone()[0],0)
            self.assertGreater(c.execute('SELECT COUNT(*) FROM editorial_flags').fetchone()[0],0)
    def test_revision_and_forecast_surprise(self):
        with self.s.db() as c:c.execute('INSERT INTO forecasts VALUES (?,?,?,?,?,?)',('CPI_YOY','2026-11','% YoY',3.5,'Authorized fixture',stamp(now()-timedelta(days=1))))
        a=self.add('bls','https://www.bls.gov/a','Consumer Price Index November 2026','Over the last 12 months, the all items index increased 3.7 percent.')
        b=self.add('bls','https://www.bls.gov/b','Consumer Price Index November 2026','Over the last 12 months, the all items index increased 3.8 percent.')
        with self.s.db() as c:
            r=c.execute('SELECT * FROM macro_observations WHERE story=?',(a['id'],)).fetchone();self.assertAlmostEqual(r['surprise'],.2)
            r=c.execute('SELECT * FROM macro_observations WHERE story=?',(b['id'],)).fetchone();self.assertEqual(r['previous_vintage'],3.7)
            self.assertEqual(c.execute('SELECT status FROM stories WHERE id=?',(a['id'],)).fetchone()[0],'review')
    def test_no_unknown_period_or_after_release_forecast(self):
        a=self.add('bls','https://www.bls.gov/a','Consumer Price Index','Over the last 12 months, the all items index increased 3.7 percent.')
        with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM macro_observations').fetchone()[0],0)
        self.assertIsNone(au.macro_observation('bls','CPI','JUST IN: U.S. CPI inflation is 3.7%',''))
    def test_fomc_statement_diff(self):
        txt='The Committee decided to maintain the target range for the federal funds rate at 3.5 to 3.75 percent. Inflation remains elevated.'
        a=self.add('fed','https://www.federalreserve.gov/a','FOMC statement',txt,now()-timedelta(minutes=2),body=txt)
        b=self.add('fed','https://www.federalreserve.gov/b','FOMC statement',txt.replace('elevated','high'),now()-timedelta(minutes=1),body=txt.replace('elevated','high'))
        with self.s.db() as c:r=c.execute('SELECT diff FROM fomc_statements WHERE story=?',(b['id'],)).fetchone();self.assertIn('+Inflation remains high.',r['diff'])
    def test_credit_rejection_and_429_cooldown(self):
        a=self.add('bls','https://www.bls.gov/a','Consumer Price Index','Over the last 12 months, the all items index increased 3.7 percent.');self.e.armed=True
        with patch.object(web.requests,'post',return_value=Mock(status_code=429,headers={'Retry-After':'120'})) as p:
            self.assertEqual(self.e.publish(a['id'],True)['status'],'failed');self.assertFalse(self.e.armed);p.assert_called_once()
        with self.s.db() as c:self.assertEqual(c.execute('SELECT code FROM retry_state').fetchone()[0],429)
    def test_unknown_blocks_other_sends(self):
        a=self.add('bls','https://www.bls.gov/a','Consumer Price Index','Over the last 12 months, the all items index increased 3.7 percent.');self.e.armed=True
        b=self.add('bea','https://www.bea.gov/b','Gross Domestic Product','Real gross domestic product (GDP) increased at an annual rate of 2.1 percent in the third quarter of 2026')
        with patch.object(web.requests,'post',side_effect=web.requests.Timeout) as p:
            self.assertEqual(self.e.publish(a['id'],True)['status'],'unknown');self.e.armed=True
            from fastapi import HTTPException
            with self.assertRaises(HTTPException):self.e.publish(b['id'],True)
            p.assert_called_once()
    def test_same_timestamp_feed_change(self):
        src=next(x for x in web.SOURCES if x[0]=='bls');ts=stamp()
        def xml(n):return f'<rss><channel><item><title>Consumer Price Index November 2026</title><link>https://www.bls.gov/test</link><description>Over the last 12 months, the all items index increased {n} percent.</description><pubDate>{ts}</pubDate></item></channel></rss>'.encode()
        with patch.object(web,'fetch',side_effect=[(xml('3.7'),{}),(xml('3.8'),{})]):self.e.source(src);self.e.source(src)
        with self.s.db() as c:
            self.assertEqual(c.execute('SELECT status FROM stories').fetchone()[0],'review');self.assertEqual(c.execute('SELECT kind FROM editorial_flags').fetchone()[0],'feed changed')
    def test_new_sources_disabled(self):
        with self.s.db() as c:self.assertEqual(c.execute("SELECT SUM(enabled) FROM sources WHERE id IN ('boc','rba','sec_litigation')").fetchone()[0],0)

class FormatAndAITests(unittest.TestCase):
    def test_emoji_and_signs(self):
        for text in ('JUST IN: 🚨 News','JUST IN: News 🇺🇸','BREAKING: News #1','JUST IN: News 1️⃣','NEW: News','JUST IN: https://example.com'):
            self.assertFalse(publishable_headline(text),text)
        self.assertFalse(same('JUST IN: GDP is -3.7%','JUST IN: GDP is 3.7%'))
        self.assertTrue(au.possible_conflict('Central bank raises benchmark interest rate by 25 basis points','Central bank lowers benchmark interest rate by 25 basis points'))
    def test_bad_feed(self):
        with self.assertRaises(ValueError):list(parse_feed(b'<html>Not a feed</html>'))
    def test_numeric_magnitude_guard(self):
        self.assertFalse(ai.valid_draft('JUST IN: Spending is $10 BILLION','Spending is $10 MILLION',publishable_headline))
        self.assertTrue(ai.valid_draft('JUST IN: Spending is $10 MILLION','Spending is $10 million',publishable_headline))
    def test_three_cloud_provider_contracts(self):
        row={'title':'Spending is $10 million','summary':'Spending is $10 million','source':'bea'}
        for name,(key,model,url) in ai.PROVIDERS.items():
            with self.subTest(provider=name),patch.dict(os.environ,{key:'secret-test',model:'configured-model'}):
                cfg={'ai_provider':name,'source_cloud_ai':{'bea':True},'editorial_style':'Short'}
                post=Mock(return_value=Mock(json=lambda:{'choices':[{'message':{'content':'JUST IN: Spending is $10 MILLION'}}]}))
                self.assertEqual(ai.draft(row,cfg,None,publishable_headline,post),'JUST IN: Spending is $10 MILLION')
                self.assertEqual(post.call_args.args[0],url);self.assertFalse(post.call_args.kwargs['allow_redirects'])
                cfg['source_cloud_ai']={};post.reset_mock()
                with self.assertRaises(ValueError):ai.draft(row,cfg,None,publishable_headline,post)
                post.assert_not_called()

class ApiControlTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        p=patch.object(web,'DATA',Path(self.temp.name));p.start();self.addCleanup(p.stop)
        web.setup('unique-testing-password-123456');web.sessions.clear();web.login_attempts.clear()
        self.c=TestClient(web.app); self.h={'Origin':'http://testserver'}
        self.h['X-CSRF-Token']=self.c.post('/api/login',headers=self.h,json={'password':'unique-testing-password-123456'}).json()['csrf']
    def add(self):return web.store.add('bls',dict(title='Consumer Price Index November 2026',url='https://www.bls.gov/cpi',summary='Over the last 12 months, the all items index increased 3.7 percent.',published=stamp()))
    def test_forecast_requires_attestation_and_before_release(self):
        data={'series':'CPI_YOY','period':'2026-11','source':'authorized test fixture','value':3.5,'confirm':'AUTHORIZED PRE-RELEASE FORECAST'}
        self.assertEqual(self.c.post('/api/forecast',headers={'Origin':'http://testserver'},json=data).status_code,403)
        self.assertEqual(self.c.post('/api/forecast',headers=self.h,json=data).status_code,200);self.add()
        self.assertEqual(self.c.post('/api/forecast',headers=self.h,json=data).status_code,409)
    def test_cloud_rights_and_cost_consent(self):
        id=self.add();web.store.set('ai_provider','groq')
        with patch.object(web.requests,'post') as p:
            self.assertEqual(self.c.post(f'/api/story/{id}/cloud-draft',headers=self.h,json={}).status_code,409)
            self.assertEqual(self.c.post(f'/api/story/{id}/cloud-draft',headers=self.h,json={'confirm':'ALLOW BILLABLE CLOUD DRAFT'}).status_code,409);p.assert_not_called()
    def test_abandon_unresolved_never_retry(self):
        id=self.add()
        with web.store.db() as c:
            c.execute("UPDATE stories SET status='unknown',attempted=? WHERE id=?",(stamp(),id));c.execute("INSERT INTO attempts(story,at,cost,result) VALUES (?,?,?,?)",(id,stamp(),.015,'unknown'))
        self.assertEqual(self.c.post(f'/api/story/{id}/abandon',headers=self.h,json={'confirm':'ABANDON WITHOUT RETRY'}).status_code,200)
        with web.store.db() as c:self.assertEqual(c.execute('SELECT result FROM attempts').fetchone()[0],'abandoned_unknown')
        self.assertEqual(self.c.post(f'/api/story/{id}/retry',headers=self.h,json={'confirm':'REQUEUE REJECTED 429'}).status_code,409)
    def test_lookup_explicit_read_and_exact_match(self):
        id=self.add()
        with web.store.db() as c:
            c.execute("UPDATE stories SET status='unknown',attempted=? WHERE id=?",(stamp(),id));headline=c.execute('SELECT headline FROM stories WHERE id=?',(id,)).fetchone()[0]
        with patch.object(web,'credentials',return_value=('k','s','t','ts')),patch.object(web.requests,'get',side_effect=[Mock(json=lambda:{'data':{'id':'100'}}),Mock(json=lambda:{'data':[{'id':'200','text':headline,'created_at':stamp()},{'id':'300','text':headline+' changed','created_at':stamp()}]})]) as get:
            self.assertEqual(self.c.post(f'/api/story/{id}/lookup',headers=self.h,json={}).status_code,400);get.assert_not_called()
            r=self.c.post(f'/api/story/{id}/lookup',headers=self.h,json={'confirm':'ALLOW BILLABLE READ'});self.assertEqual(r.status_code,200);self.assertEqual(r.json()['matches'],['200']);self.assertEqual(get.call_count,2)
