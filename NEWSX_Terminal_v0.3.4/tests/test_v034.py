"""Approval reliability regression fixtures; no external network."""
import tempfile, unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch, Mock
from newsx import app, trusted
from newsx.core import Store, now, stamp

class ApprovalReliability(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.s=Store(str(Path(self.tmp.name)/'db')); self.e=app.Engine(self.s)
        self.s.set('source_publication',{'finnhub_news':True,'boe':True,'fed':True})
        self.s.set('trusted_publisher_rights',{'Reuters':True,'CNBC':True})
        self.s.set('importance',50);self.s.set('auto_ai_drafts',False)
    def row(self,i):
        with self.s.db() as c:return dict(c.execute('SELECT * FROM stories WHERE id=?',(i,)).fetchone())
    def add(self,title,source='finnhub_news',url='https://www.reuters.com/business/fixture',publisher='Reuters',summary='',age=2):
        return self.s.add(source,dict(title=title,url=url,summary=summary,publisher=publisher,published=stamp(now()-timedelta(minutes=age))))
    def clear(self):
        with self.s.db() as c:c.execute('DELETE FROM trusted_checks')
    def test_cnbc_votes_and_reuters_extends(self):
        a=self.add('City council votes on delivery bill Amazon has fought for months',url='https://www.cnbc.com/2026/12/17/council.html',publisher='CNBC')
        b=self.add('Oil prices extend gains as producers reduce supply')
        result=self.e.trusted_approval();self.assertEqual(result['approved'],2)
        for i in (a,b):self.assertEqual(self.row(i)['status'],'ready')
    def test_boe_official_rate(self):
        dt=now()-timedelta(minutes=2)
        i=self.add('Bank Rate maintained at 4% - '+dt.strftime('%B %Y')+' Monetary Policy Summary and Minutes',source='boe',url='https://www.bankofengland.co.uk/monetary-policy-summary-and-minutes/fixture',publisher='',summary='Inflation is expected to fall. Policy could change.')
        self.e.trusted_approval();r=self.row(i);self.assertEqual(r['status'],'ready',r['reason']);self.assertIn('Bank of England: Bank Rate maintained at 4%',r['headline']);self.assertNotIn('could',r['headline'])
        self.e.armed=True
        with patch.object(app,'credentials',return_value=('a','b','c','d')),patch.object(app.requests,'post',return_value=Mock(status_code=201,json=lambda:{'data':{'id':'123'}})) as post:
            self.assertEqual(self.e.publish(i,True)['status'],'published');post.assert_called_once()
    def test_boe_correction_and_uncertainty_hold(self):
        dt=now()-timedelta(minutes=2)
        i=self.add('Bank Rate maintained at 4% - '+dt.strftime('%B %Y')+' Monetary Policy Summary and Minutes',source='boe',url='https://www.bankofengland.co.uk/monetary-policy-summary-and-minutes/fixture',publisher='',summary='Correction to the decision.')
        self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'review')
    def test_rights_restored_extracted_fed_release(self):
        i=self.add('FOMC statement',source='fed',url='https://www.federalreserve.gov/monetarypolicy/fixture.htm',publisher='',summary='The Committee decided to maintain the target range for the federal funds rate at 3.5 to 3.75 percent.')
        self.assertEqual(self.row(i)['status'],'ready');self.s.set('source_publication',{'fed':False});self.e.armed=True
        with patch.object(app,'credentials',return_value=('a','b','c','d')),patch.object(app.requests,'post') as post:
            self.assertEqual(self.e.publish(i,True)['status'],'review');post.assert_not_called()
        self.s.set('source_publication',{'fed':True});self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'ready',self.row(i)['reason'])
    def test_rights_and_risk_not_bypassed(self):
        self.s.set('source_publication',{'finnhub_news':False})
        i=self.add('Company votes to expand manufacturing capacity in Europe');result=self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'review');self.assertIn('Source publication rights not authorized',result['held'])
        self.s.set('source_publication',{'finnhub_news':True});self.s.set('trusted_publisher_rights',{});self.clear();self.e.trusted_approval();self.assertIn('Publisher-specific',self.row(i)['reason'])
        self.s.set('trusted_publisher_rights',{'Reuters':True});self.clear();j=self.add('Company votes on proposal amid alleged fraud investigation',url='https://www.reuters.com/business/other');self.e.trusted_approval();self.assertEqual(self.row(j)['status'],'review')
    def test_stale_reason_is_not_current_diagnostic(self):
        self.s.set('source_publication',{'finnhub_news':False});i=self.add('Company votes to expand manufacturing capacity in Europe');self.e.trusted_approval();self.assertIn('rights',self.row(i)['reason'])
        self.s.set('source_publication',{'finnhub_news':True})
        with patch.object(app,'store',self.s),patch.object(app,'engine',self.e):diag=app.story_blockers(i)
        self.assertTrue(diag['auto_eligible']);self.assertNotIn('Source publication rights not authorized',diag['blockers']);self.assertIn('rights',diag['stored_reason'])
    def test_reapproval_disabled(self):
        i=self.add('Company votes to expand manufacturing capacity in Europe');self.s.set('auto_editorial_approval',False);self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'review')
    def test_freshness_and_identity_still_required(self):
        i=self.add('Company votes to expand manufacturing capacity in Europe',age=1500)
        j=self.add('Company appoints new executive to lead global operations',url='https://www.reuters.com.evil.invalid/news')
        self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'stale');self.assertEqual(self.row(j)['status'],'review')

if __name__=='__main__':unittest.main()
