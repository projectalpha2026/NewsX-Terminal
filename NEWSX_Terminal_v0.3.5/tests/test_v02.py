import unittest,tempfile,sqlite3
from pathlib import Path
from newsx.core import Store,stamp,now
from newsx.intelligence import related,conflict,parse_fomc,surprise,CATEGORIES
from newsx import app as web
from unittest.mock import patch
from fastapi.testclient import TestClient
class UpgradeTests(unittest.TestCase):
    def test_default_settings(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(str(Path(d)/'db')); c=s.config()
            self.assertEqual(c['mode'],'automatic');self.assertEqual(c['interval'],15);self.assertEqual(c['budget'],50);self.assertEqual(c['categories'],CATEGORIES);self.assertFalse(web.Engine(s).armed)
    def test_migration(self):
        with tempfile.TemporaryDirectory() as d:
            path=str(Path(d)/'db');s=Store(path);s.set('budget',8);s.set('interval',60)
            with s.db() as c:
                c.execute('DROP TABLE story_links');c.execute('DROP TABLE fomc_dates');c.execute("DELETE FROM config WHERE k='ai_enabled'");c.execute('PRAGMA user_version=1')
            t=Store(path);self.assertEqual(t.config()['budget'],8);self.assertEqual(t.config()['interval'],60);self.assertTrue(t.config()['ai_enabled'])
            with t.db() as c:self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],14)
    def test_related_conflict(self):
        a='US consumer price index inflation rises 3.7 percent in November';b='US consumer price index inflation rises 3.8 percent in November'
        self.assertTrue(related(a,b));self.assertTrue(conflict(a,b));self.assertFalse(conflict(a,a))
        with tempfile.TemporaryDirectory() as d:
            s=Store(str(Path(d)/'db'))
            for i,title in enumerate((a,b)):
                s.add('un',dict(title=title,summary='',url='https://news.un.org/'+str(i),published=stamp()))
            with s.db() as c:self.assertEqual(c.execute('SELECT kind FROM story_links').fetchone()[0],'possible conflict')
    def test_fomc_dates_only(self):
        y=now().year+1
        raw=f'<div class="panel"><div class="panel-heading">{y} FOMC Meetings</div><div class="fomc-meeting"><div class="fomc-meeting__month">January</div><div class="fomc-meeting__date">26-27*</div></div></div>'
        result=parse_fomc(raw,now());self.assertEqual(result[0][0],f'{y}-01-27');self.assertIn('time not confirmed',result[0][1]);self.assertEqual(parse_fomc('<html></html>',now()),[])
    def test_category_filter(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(str(Path(d)/'db'));s.set('categories',[]);s.add('un',dict(title='Global story',summary='',url='https://news.un.org/test',published=stamp()))
            with s.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM stories').fetchone()[0],0)
    def test_surprise_no_forecast(self):
        self.assertIsNone(surprise(3.7,None));self.assertAlmostEqual(surprise(3.7,3.5),.2)
    def test_config_api(self):
        with tempfile.TemporaryDirectory() as d,patch.object(web,'DATA',Path(d)):
            web.setup('testing-long-password');c=TestClient(web.app);h={'Origin':'http://testserver'};r=c.post('/api/login',json={'password':'testing-long-password'},headers=h);h['X-CSRF-Token']=r.json()['csrf']
            self.assertEqual(c.post('/api/settings',json={'interval':15,'categories':['Economics'],'ai_enabled':False},headers=h).status_code,200)
            self.assertEqual(c.post('/api/settings',json={'categories':['nonsense']},headers=h).status_code,400)
            self.assertEqual(c.post('/api/story/1/draft',json={},headers=h).status_code,409)
            self.assertEqual(c.get('/api/state').json()['detected_today'],0)
            self.assertEqual(c.get('/api/story/1/related').json(),[])
if __name__=='__main__':unittest.main()
