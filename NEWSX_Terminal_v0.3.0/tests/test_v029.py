"""Offline autonomous publishing regression tests. All provider sends are mocked."""
import tempfile,unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch,Mock
from fastapi import HTTPException
from newsx import app, trusted, weekly
from newsx.core import Store,now,stamp,freshness_minutes

class TrustedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.s=Store(str(Path(self.tmp.name)/'db'));self.e=app.Engine(self.s)
        self.s.set('source_publication',{'finnhub_news':True,'bls':True,'fed':True});self.s.set('trusted_publisher_rights',{'Reuters':True})
        self.s.set('auto_ai_drafts',False)
    def add(self, title='Nvidia announces $50 billion investment in AI infrastructure - Reuters',age=120,url='https://www.reuters.com/business/fixture',publisher='Reuters',summary='Company announced investment.',**kw):
        item=dict(title=title,summary=summary,url=url,published=stamp(now()-timedelta(minutes=age)),publisher=publisher,**kw)
        return self.s.add('finnhub_news',item)
    def row(self,id):
        with self.s.db() as c:return dict(c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone())
    def clear_checks(self):
        with self.s.db() as c:c.execute('DELETE FROM trusted_checks')
    def send(self,id,code=201):
        self.e.armed=True
        with patch.object(app,'credentials',return_value=('a','b','c','d')),patch.object(app.requests,'post',return_value=Mock(status_code=code,json=lambda:{'data':{'id':'123'}})) as post:
            result=self.e.publish(id,True)
            return result,post
    def test_default_caps(self):
        cfg=self.s.config();self.assertEqual(cfg['max_age'],1440);self.assertEqual(cfg['importance'],70)
        for cat,cap in [('Fed',720),('Macro',720),('Markets',360),('Commodities',360),('Crypto',720),('Corporate',1440),('Global',1440),('Politics',1440),('Geopolitics',1440),('Technology',1440),('Trending',1440)]:self.assertEqual(freshness_minutes(cfg,'finnhub_news',cat),cap)
        self.assertFalse(self.e.armed)
    def test_ordinary_single_source_delayed_auto_send(self):
        i=self.add();self.assertEqual(self.row(i)['status'],'review');self.e.trusted_approval();r=self.row(i)
        self.assertEqual(r['status'],'ready');self.assertEqual(r['evidence'],'trusted:Reuters');self.assertIn('Reuters reported on',r['headline']);self.assertIn('$50 BILLION',r['headline']);self.assertNotIn('Reuters',app.story_view(r)['display_headline']);self.assertFalse(self.e.armed)
        result,p=self.send(i);self.assertEqual(result['status'],'published');p.assert_called_once();self.assertIn('Reuters reported on',p.call_args.kwargs['json']['text'])
        self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'published')
    def test_rights_required_and_revocation_blocks(self):
        self.s.set('trusted_publisher_rights',{});i=self.add();self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'review');self.assertIn('rights',self.row(i)['reason'])
        self.s.set('trusted_publisher_rights',{'Reuters':True});self.clear_checks();self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'ready')
        self.s.set('trusted_publisher_rights',{});r,p=self.send(i);self.assertEqual(r['status'],'review');p.assert_not_called()
    def test_spoof_missing_identity_and_unapproved_proxy(self):
        for n,(u,p) in enumerate([('https://reuters.com.evil.invalid/news','Reuters'),('https://www.reuters.com/business/no-name',''),('https://www.reuters.com@evil.invalid/a','Reuters'),('https://finnhub.io/api/news?id=12','Reuters'),('https://www.reuters.com/business/wrong','Bloomberg')]):
            i=self.add(title=f'Company announces new semiconductor manufacturing facility in region {n} - Reuters',url=u,publisher=p);self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'review')
    def test_proxy_resolver_no_ssrf_or_redirect_follow(self):
        request=Mock();response=request.return_value.__enter__.return_value if hasattr(request.return_value,'__enter__') else None
        from unittest.mock import MagicMock
        request=MagicMock();response=request.return_value.__enter__.return_value;response.status_code=302;response.headers={'Location':'https://www.reuters.com/business/report'}
        for u in ('http://finnhub.io/api/news?id=2','https://finnhub.io.evil.invalid/api/news?id=2','https://finnhub.io/api/news?id=http://127.0.0.1','https://finnhub.io/api/news?id=2&token=secret','https://finnhub.io@evil.invalid/api/news?id=2'):
            self.assertIsNone(trusted.provider_redirect(u,request))
        request.assert_not_called();origin=trusted.provider_redirect('https://finnhub.io/api/news?id=2',request);self.assertEqual(origin,'https://www.reuters.com/business/report');self.assertFalse(request.call_args.kwargs['allow_redirects'])
        i=self.add(url='https://finnhub.io/api/news?id=2',origin_url=origin);self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'ready')
    def test_sensitive_and_current_market_claim_hold(self):
        i=self.add('Government announces investigation into alleged fraud at major company - Reuters');j=self.add('Bitcoin price is now $90,000 as traders react to announcement - Reuters',url='https://www.reuters.com/markets/btc');self.e.trusted_approval()
        self.assertEqual(self.row(i)['status'],'review');self.assertEqual(self.row(j)['status'],'review')
    def test_historical_market_report_can_be_dated(self):
        i=self.add('Crude oil rises as producers announce supply reductions - Reuters',age=100);self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'ready');self.assertIn('reported on',self.row(i)['headline'])
    def test_stale_rows_not_revived_on_migration(self):
        self.s.set('max_age',180);i=self.add(age=240);self.assertEqual(self.row(i)['status'],'stale');self.s.set('budget',17)
        with self.s.db() as c:c.execute("DELETE FROM config WHERE k='freshness_v029'")
        self.s=Store(self.s.path);self.e=app.Engine(self.s);self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'stale');self.assertEqual(self.s.config()['budget'],17);self.assertEqual(self.s.config()['max_age'],1440)
    def test_report_revision_blocks_pending_send(self):
        i=self.add();self.e.trusted_approval();r=self.row(i)
        self.s.add('finnhub_news',dict(title=r['title'].replace('50 billion','60 billion'),summary='Correction',url=r['url'],published=r['published'],publisher='Reuters'))
        self.assertEqual(self.row(i)['status'],'review');self.e.trusted_approval();self.assertEqual(self.row(i)['status'],'review')
        with self.s.db() as c:self.assertEqual(c.execute('SELECT kind FROM editorial_flags').fetchone()[0],'feed changed')
    def test_unsafe_ai_rewrite_not_accepted(self):
        self.s.set('auto_ai_drafts',True);self.s.set('source_cloud_ai',{'finnhub_news':True});i=self.add()
        with patch.object(app.cloud_ai,'readiness',return_value={'openai':True}),patch.object(app.cloud_ai,'metered_draft',return_value='JUST IN: Nvidia cancels $50 BILLION investment in AI infrastructure, Reuters reports.') as m:self.e.trusted_approval();m.assert_called_once()
        r=self.row(i);self.assertEqual(r['status'],'ready');self.assertIn('announces',r['headline']);self.assertNotIn('cancels',r['headline'])
    def test_safe_editorial_rewrite_and_reevaluation(self):
        self.s.set('auto_ai_drafts',True);self.s.set('source_cloud_ai',{'finnhub_news':True});i=self.add('Nvidia announces investment in AI infrastructure - Reuters')
        with patch.object(app.cloud_ai,'readiness',return_value={'openai':True}),patch.object(app.cloud_ai,'metered_draft',return_value='JUST IN: Nvidia announces an investment in AI infrastructure, Reuters reports.'):self.e.trusted_approval()
        self.assertIn('announces an investment',self.row(i)['headline']);r,p=self.send(i);self.assertEqual(r['status'],'published');self.assertIn('announces an investment',p.call_args.kwargs['json']['text'])
    def test_delayed_official_fomc_uses_original_time(self):
        i=self.s.add('fed',dict(title='FOMC statement',summary='The Committee decided to maintain the target range for the federal funds rate at 3.5 to 3.75 percent.',url='https://www.federalreserve.gov/monetarypolicy/fixture.htm',published=stamp(now()-timedelta(hours=3))))
        self.assertEqual(self.row(i)['status'],'ready');r,p=self.send(i);self.assertEqual(r['status'],'published');self.assertTrue(p.call_args.kwargs['json']['text'].startswith('JUST IN: In the '))
    def test_duplicate_title_across_dated_variants(self):
        i=self.add();self.e.trusted_approval();self.send(i)
        j=self.add(url='https://www.reuters.com/business/duplicate');self.assertEqual(self.row(j)['status'],'duplicate')
    def test_unauthorized_cloud_never_called(self):
        self.s.set('auto_ai_drafts',True);i=self.add()
        with patch.object(app.cloud_ai,'metered_draft') as m:self.e.trusted_approval();m.assert_not_called()
        self.assertEqual(self.row(i)['status'],'ready')
    def test_weekly_can_revalidate_trusted_story(self):
        i=self.add();self.e.trusted_approval();r=self.row(i)
        with self.s.db() as c:
            enabled={x['id']:bool(x['enabled']) for x in c.execute('SELECT id,enabled FROM sources')};self.assertTrue(weekly.verified_story(c,r,self.s.config(),enabled))

if __name__=='__main__':unittest.main()
