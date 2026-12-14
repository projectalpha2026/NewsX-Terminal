import os,tempfile,unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch,Mock
from newsx import editorial, app, ai, autonomy
from newsx.core import Store,stamp,now,date,format_headline,publishable_headline,freshness_minutes

class EditorialTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(str(Path(self.tmp.name)/'db'))
    def test_attribution_and_original_preserved(self):
        title='Company reportedly raises $10 million - Reuters'
        self.s.add('finnhub_news',dict(title=title,url='https://example.org/1',summary='',published=stamp()))
        with self.s.db() as c:r=dict(c.execute('SELECT * FROM stories').fetchone())
        self.assertEqual(r['title'],title)
        self.assertEqual(r['headline'],'JUST IN: Company reportedly raises $10 MILLION, Reuters reports.')
        self.assertNotEqual(r['status'],'ready')
        self.assertFalse(editorial.attribution_ok('JUST IN: Company reportedly raises $10 MILLION',title))
        self.assertEqual(app.story_view(r)['publisher'],'Reuters')
    def test_primary_suffix_only_when_verified_origin(self):
        title='Official release - Federal Reserve'
        self.assertEqual(editorial.clean_title(title,'fed',True),'Official release')
        self.assertIn('Federal Reserve reports',editorial.clean_title(title,'fed',False))
        self.assertEqual(editorial.clean_title('Federal Reserve says policy is unchanged - Federal Reserve','fed',False),'Federal Reserve says policy is unchanged')
        self.assertEqual(editorial.clean_title('Oil rises - unexpected development'),'Oil rises - unexpected development')
    def test_uncertainty_negation_and_ticker(self):
        self.assertFalse(ai.valid_draft('JUST IN: Company launches new product','Company has not launched new product',publishable_headline))
        self.assertFalse(ai.valid_draft('JUST IN: Nvidia ($TSLA) expands operations','Nvidia ($NVDA) expands operations',publishable_headline))
        self.assertEqual(editorial.add_ticker('JUST IN: Nvidia expands operations','Nvidia ($NVDA) expands operations'),'JUST IN: Nvidia ($NVDA) expands operations')
        self.assertEqual(editorial.add_ticker('JUST IN: Nvidia expands operations','Nvidia expands operations'),'JUST IN: Nvidia expands operations')
        self.assertFalse(ai.valid_draft('JUST IN: Revenue is $10 BILLION','Revenue is $10 MILLION',publishable_headline))
    def test_cache_rights_and_evidence_change(self):
        cfg=self.s.config();cfg.update(ai_provider='openai',source_cloud_ai={'bea':True})
        row={'source':'bea','title':'Spending is $10 million','summary':'Spending is $10 million'}
        r=Mock(json=lambda:{'usage':{'prompt_tokens':100,'completion_tokens':10},'choices':[{'message':{'content':'JUST IN: Spending is $10 MILLION'}}]})
        with patch.dict(os.environ,{'OPENAI_API_KEY':'test','OPENAI_MODEL':'test'}),patch.object(ai.requests,'post',return_value=r) as p:
            for _ in range(2):ai.metered_draft(self.s,row,cfg,None,publishable_headline,stamp,app.ai_summary)
            self.assertEqual(p.call_count,1)
            cfg['source_cloud_ai']={}
            with self.assertRaises(ValueError):ai.metered_draft(self.s,row,cfg,None,publishable_headline,stamp,app.ai_summary)
            cfg['source_cloud_ai']={'bea':True}
            ai.metered_draft(self.s,{**row,'summary':'Spending is $10 million in the release'},cfg,None,publishable_headline,stamp,app.ai_summary)
            self.assertEqual(p.call_count,2)
    def test_measured_scan_and_missing_time(self):
        e=app.Engine(self.s)
        def fetch():
            self.s.add('un',dict(title='Story with date',url='https://news.un.org/1',summary='',published=stamp(now()-timedelta(minutes=8))))
            self.s.add('un',dict(title='No date',url='https://news.un.org/2',summary='',published=None))
        e.measured_source('un',fetch)
        with self.s.db() as c:r=c.execute('SELECT * FROM source_scan_metrics').fetchone()
        self.assertEqual(r['records'],2);self.assertEqual(r['latency_samples'],1)
        self.assertGreaterEqual(r['median_latency_seconds'],479)
        self.assertEqual(editorial.latency_stats([{'published':None,'detected':stamp()}],date),(0,None))
    def test_category_caps_never_widen_and_ingestion(self):
        self.s.set('max_age',30);self.s.set('category_max_age',{'Federal Reserve':5,'Economics':60});self.s.set('source_max_age',{'bls':10})
        cfg=self.s.config();self.assertEqual(freshness_minutes(cfg,'fed','Fed'),5);self.assertEqual(freshness_minutes(cfg,'bls','Macro'),10)
        self.assertEqual(freshness_minutes(cfg,'bea','Macro'),30)
        self.s.add('fed',dict(title='FOMC statement',url='https://www.federalreserve.gov/1',summary='',published=stamp(now()-timedelta(minutes=6))))
        with self.s.db() as c:self.assertEqual(c.execute('SELECT status FROM stories').fetchone()[0],'stale')
    def test_display_does_not_change_published_or_approved(self):
        row=dict(source='finnhub_news',title='Company announces acquisition - Reuters',headline='JUST IN: Company announces acquisition - Reuters',url='https://example.org/1',status='published',approved=1,published=stamp(),detected=stamp(),evidence='')
        self.assertEqual(app.story_view(row)['headline'],row['headline'])
        row.update(status='ready');self.assertEqual(app.story_view(row)['headline'],row['headline'])
        row.update(status='review',approved=0);self.assertIn('Reuters reports.',app.story_view(row)['headline'])
        self.assertTrue(row['headline'].endswith('- Reuters'))
    def test_semantic_suggestions_not_independent_evidence(self):
        self.assertTrue(autonomy.semantic_candidate('U.S. consumer price index rises by 3 percent','U.S. CPI rises by 3 percent'))
        self.assertIsNone(autonomy.evidence_title(dict(source='fed',title='Company announces major investment - Reuters')))
    def test_sqlite_additive_tables_reopen(self):
        self.s.set('budget',17)
        reopened=Store(self.s.path)
        self.assertEqual(reopened.config()['budget'],17)
        with reopened.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_cache').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM source_scan_metrics').fetchone()[0],0)

if __name__=='__main__':unittest.main()
