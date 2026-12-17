import tempfile,unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch
from fastapi import HTTPException
from newsx import app,editorial,upgrade
from newsx.core import Store,now,stamp,freshness_minutes,classify

class FreshnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.s=Store(str(Path(self.tmp.name)/'db'))
    def add(self,title,age,url='https://example.org/a'):
        return self.s.add('finnhub_news',dict(title=title,summary='',url=url,published=stamp(now()-timedelta(minutes=age))))
    def row(self,id):
        with self.s.db() as c:return dict(c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone())
    def test_exact_defaults_and_caps(self):
        cfg=self.s.config();self.assertEqual(cfg['max_age'],1440)
        for cat,expected in [('Fed',720),('Macro',720),('Markets',360),('Crypto',720),('Corporate',1440),('Global',1440),('Politics',1440),('Geopolitics',1440),('Technology',1440),('Trending',1440)]:self.assertEqual(freshness_minutes(cfg,'finnhub_news',cat),expected)
        cfg['source_max_age']={'finnhub_news':20};self.assertEqual(freshness_minutes(cfg,'finnhub_news','Global'),20)
    def test_new_delayed_story_review_not_ready(self):
        r=self.row(self.add('Australian prime minister urges human control of AI amid cyberattacks - Reuters',57))
        self.assertEqual(r['status'],'review');v=app.story_view(r,self.s.config());self.assertNotIn('Reuters',v['display_headline']);self.assertIn('Reuters',v['headline']);self.assertEqual(v['freshness_limit_minutes'],1440);self.assertTrue(v['delivery_delayed']);self.assertEqual(v['freshness_state'],'fresh')
    def test_stale_replay_and_timestamp_tampering(self):
        id=self.add('Company announces investment - Reuters',1500)
        self.assertEqual(self.row(id)['status'],'stale');self.assertIsNone(self.add('Company announces investment - Reuters',0))
        with patch.object(app,'store',self.s),patch.object(app,'engine',app.Engine(self.s)):
            with self.assertRaises(HTTPException):app.review(id,{'headline':'JUST IN: Company announces investment, Reuters reports.','published':stamp(),'confirm':'I VERIFIED THE FACTS AND PUBLICATION RIGHTS'})
    def test_required_public_attribution_and_urgency(self):
        id=self.add('Company announces investment - Reuters',25)
        with patch.object(app,'store',self.s),patch.object(app,'engine',app.Engine(self.s)):
            for text in ('JUST IN: Company announces investment.','BREAKING: Company announces investment, Reuters reports.'):
                with self.assertRaises(HTTPException):app.review(id,{'headline':text,'confirm':'I VERIFIED THE FACTS AND PUBLICATION RIGHTS'})
            self.assertTrue(app.review(id,{'headline':'JUST IN: Company announces investment, Reuters reports.','confirm':'I VERIFIED THE FACTS AND PUBLICATION RIGHTS'})['ok'])
    def test_display_immutable(self):
        r=self.row(self.add('Company reportedly raises $10 million - Reuters',5));v=app.story_view(r,self.s.config());self.assertIn('reportedly',v['display_headline']);self.assertIn('$10 MILLION',v['display_headline']);self.assertEqual(self.row(r['id']),r)
        self.assertEqual(app.story_view({**r,'status':'published'})['display_headline'],r['headline'])
    def test_one_time_migration(self):
        id=self.add('Company announces investment - Reuters',1500)
        with self.s.db() as c:c.execute("DELETE FROM config WHERE k='freshness_v029'")
        self.s.set('max_age',30);self.s.set('budget',13);self.s.set('source_max_age',{'finnhub_news':20})
        self.s=Store(self.s.path);self.assertEqual(self.s.config()['max_age'],1440);self.assertEqual(self.s.config()['budget'],13);self.assertEqual(self.s.config()['source_max_age'],{'finnhub_news':20});self.assertEqual(self.row(id)['status'],'stale')
        self.s.set('max_age',90);self.assertEqual(Store(self.s.path).config()['max_age'],90)
    def test_calendar_conservative_merge(self):
        rows=[dict(source='FRED date only',title='Advance Monthly Sales for Retail and Food Services',time='2026-12-16',country='US'),dict(source='Census',title='Advance Monthly Sales for Retail and Food Services — November 2026',time='2026-12-16T13:30:00+00:00',country='US'),dict(source='Census',title='Other report',time='2026-12-16T15:00:00+00:00',country='US')]
        self.assertEqual(len(upgrade.consolidate_events(rows)),2);self.assertEqual(len(rows),3)
    def test_poll_backoff(self):
        self.assertEqual(editorial.scan_interval(300,15),300);self.assertEqual(editorial.scan_interval(300,15,2),1200);self.assertEqual(editorial.scan_interval(7200,15,5),7200)
    def test_publisher_suffix_not_subject(self):
        self.assertEqual(editorial.display_title('JUST IN: Reuters appoints new editor.'),'JUST IN: Reuters appoints new editor.')
        self.assertEqual(editorial.display_title('JUST IN: Company signs deal, Bloomberg reports.'),'JUST IN: Company signs deal.')
if __name__=='__main__':unittest.main()
