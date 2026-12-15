"""Deterministic editorial resolution, authorization and migration regressions."""
import tempfile, unittest, sqlite3, threading
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch, Mock
from fastapi import HTTPException
from fastapi.testclient import TestClient
from newsx import resolution, autonomy as au, app as web, weekly
from newsx.core import Store, stamp, now
from newsx.postgres import migration_files, migrate

NOV='US CPI inflation rises 3.7% YoY in November 2026'
DEC='US CPI inflation rises 3.8% YoY in December 2026'

def story(title, source='finnhub_news'):
    return {'title':title,'source':source}

class ContextTests(unittest.TestCase):
    def test_distinct_periods(self):
        self.assertEqual(resolution.compare(story(NOV),story(DEC))[0],'resolved')
    def test_actual_and_forecast(self):
        self.assertEqual(resolution.compare(story('US CPI forecast 3.7% YoY in November 2026'),story(NOV))[0],'resolved')
    def test_same_period_different_values(self):
        self.assertIsNone(resolution.compare(story(NOV),story(NOV.replace('3.7','3.8'))))
    def test_missing_year_unit_multiple_figures_and_corrections(self):
        for t in ('US CPI rises 3.7% YoY in November','US CPI rises 3.7% in November 2026','US CPI rises 3.7% YoY in November 2026 versus 3.5%','US CPI revised to 3.7% YoY in November 2026','US CPI rises 3.7% YoY in November 2026 while Fed raises rates','US CPI forecast 3.7% YoY in November 2026 reports actual','US CPI rises 3.7% YoY in November 2026 and Fed cuts rates'):
            with self.subTest(t=t):self.assertIsNone(resolution.compare(story(t),story(DEC)))
    def test_units_entities_and_distinct_quote_times(self):
        self.assertIsNone(resolution.compare(story(NOV),story(DEC.replace('YoY','MoM'))))
        self.assertEqual(resolution.compare(story(NOV),story(DEC.replace('US','Japan')))[0],'resolved')
        a=story('BTC-USD falls 3.1% over 24 hours as of 2026-12-16 00:00 UTC');b=story('BTC-USD falls 4.2% over 24 hours as of 2026-12-16 00:05 UTC')
        self.assertEqual(resolution.compare(a,b)[0],'resolved');self.assertIsNone(resolution.compare(a,{**b,'title':b['title'].replace('00:05','00:00')}))
    def test_legacy_only_source_and_exact_format(self):
        a=story('BTC-USD falls 3.1% over 24 hours on Coinbase','coinbase');b=story('BTC-USD falls 4.2% over 24 hours on Coinbase','coinbase')
        self.assertEqual(resolution.compare(a,b)[0],'archived');self.assertIsNone(resolution.compare(a,{**b,'source':'finnhub_news'}))
    def test_explicit_company_earnings_context(self):
        a=story('Nvidia ($NVDA) reports Q3 2026 revenue of $50 billion');b=story('Nvidia ($NVDA) reports Q4 2026 revenue of $55 billion')
        self.assertEqual(resolution.compare(a,b)[0],'resolved')
        self.assertEqual(resolution.compare(a,story(a['title'].replace('reports','forecasts').replace('$50','$45')))[0],'resolved')
        self.assertIsNone(resolution.compare(a,story(a['title'].replace('$50','$45'))))
        self.assertIsNone(resolution.compare(a,story(b['title']+' after announcing acquisition')))
    def test_bundled_migration_sequence(self):
        self.assertEqual([v for v,_ in migration_files()],list(range(1,13)))
        with tempfile.TemporaryDirectory() as d:
            Path(d,'002_gap.sql').write_text('INSERT INTO newsx_schema(version) VALUES (2);')
            with self.assertRaisesRegex(RuntimeError,'gaps'):migration_files(d)
        with tempfile.TemporaryDirectory() as d:
            Path(d,'001_bad.sql').write_text('INSERT INTO newsx_schema(version) VALUES (2);')
            with self.assertRaisesRegex(RuntimeError,'mismatch'):migration_files(d)

class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.s=Store(str(Path(self.tmp.name)/'db'));self.e=web.Engine(self.s);self.s.set('auto_ai_drafts',False)
        self.s.set('source_publication',{'finnhub_news':True});self.s.set('trusted_publisher_rights',{'Reuters':True})
    def insert(self,title,source='finnhub_news',status='review',age=5):
        with self.s.db() as c:
            id=c.execute('INSERT INTO stories(source,title,url,summary,published,detected,category,score,headline,evidence,status,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id',(source,title,'https://www.reuters.com/report/'+str(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0]),'Fixture',stamp(now()-timedelta(minutes=age)),stamp(),'Macro',90,'JUST IN: '+title,'',status,'Fixture')).fetchone()[0]
            if source=='finnhub_news':c.execute('INSERT INTO publisher_metadata VALUES (?,?,?)',(id,'Reuters',None))
            return id
    def flag(self,a,b,kind='conflict'):
        with self.s.db() as c:au.flag(c,a,b,kind,'Fixture flag',stamp())
    def row(self,id):
        with self.s.db() as c:return dict(c.execute('SELECT * FROM stories WHERE id=?',(id,)).fetchone())
    def test_ingest_distinct_periods_no_flag(self):
        for i,title in enumerate((NOV,DEC)):
            self.s.add('finnhub_news',dict(title=title,summary='',url='https://www.reuters.com/business/'+str(i),published=stamp(),publisher='Reuters'))
        with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_flags').fetchone()[0],0)
    def test_dry_run_no_writes_then_resolve_and_restart(self):
        a,b=self.insert(NOV),self.insert(DEC);self.flag(a,b)
        with self.s.db() as c:
            self.assertEqual(resolution.reconcile(c,stamp(),dry_run=True)['resolved'],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_resolutions').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_checks').fetchone()[0],0)
        self.assertEqual(self.e.reconcile_editorial()['resolved'],1);self.assertEqual(self.e.reconcile_editorial()['checked'],0)
        self.assertEqual(self.row(a)['status'],'review');self.assertEqual(self.row(a)['approved'],0)
        s=Store(self.s.path)
        with s.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_flags').fetchone()[0],1);self.assertEqual(c.execute('SELECT COUNT(*) FROM active_editorial_flags').fetchone()[0],0)
            self.assertEqual(resolution.alerts(c,'resolved')['groups'][0]['total'],1)
            self.assertEqual(resolution.details(c,a)[0]['state'],'resolved')
            au.flag(c,a,b,'conflict','Replayed pair',stamp());au.flag(c,b,a,'conflict','Reverse replay',stamp())
            self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_flags').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM active_editorial_flags').fetchone()[0],0)
    def test_archives_legacy_and_preserves_published_receipt(self):
        a=self.insert('BTC-USD falls 3.1% over 24 hours on Coinbase','coinbase',status='published');b=self.insert('BTC-USD falls 4.2% over 24 hours on Coinbase','coinbase')
        with self.s.db() as c:c.execute("UPDATE stories SET xid='123',sent=?,cost=0.015 WHERE id=?",(stamp(),a))
        self.flag(a,b);self.assertEqual(self.e.reconcile_editorial()['archived'],1);self.assertEqual(self.row(a)['xid'],'123');self.assertEqual(self.row(a)['status'],'published');self.assertEqual(self.row(b)['status'],'duplicate')
    def test_genuine_and_nonconflict_flags_remain_active(self):
        a,b=self.insert(NOV),self.insert(NOV.replace('3.7','4.1'));c=self.insert(DEC)
        self.flag(a,b);self.flag(a,c,'revision');self.flag(a,c)
        self.assertEqual(self.e.reconcile_editorial()['resolved'],1)
        with self.s.db() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM active_editorial_flags').fetchone()[0],2)
        self.e.trusted_approval();self.assertEqual(self.row(a)['status'],'review')
    def test_normal_approval_after_resolution_requires_rights(self):
        a,b=self.insert(NOV),self.insert(DEC);self.flag(a,b);self.e.reconcile_editorial();self.s.set('source_publication',{})
        self.e.trusted_approval();self.assertEqual(self.row(a)['status'],'review');self.assertIn('rights',self.row(a)['reason'])
        self.s.set('source_publication',{'finnhub_news':True});self.s.set('trusted_publisher_rights',{'Reuters':True})
        with self.s.db() as c:c.execute('DELETE FROM trusted_checks')
        self.e.trusted_approval();self.assertEqual(self.row(a)['status'],'ready');self.assertFalse(self.e.armed)
    def test_stale_resolved_not_approved(self):
        a,b=self.insert(NOV,age=2000),self.insert(DEC,age=2000);self.flag(a,b);self.e.reconcile_editorial();self.e.trusted_approval();self.assertEqual(self.row(a)['status'],'review')
    def test_active_conflict_blocks_even_operator_approved_send(self):
        a,b=self.insert(NOV),self.insert(NOV.replace('3.7','3.8'));self.flag(a,b)
        with self.s.db() as c:c.execute("UPDATE stories SET status='ready',approved=1 WHERE id=?",(a,))
        self.e.armed=True
        with patch.object(web,'credentials',return_value=('a','b','c','d')),patch.object(web.requests,'post') as m:
            self.assertEqual(self.e.publish(a,True)['status'],'review');m.assert_not_called()
        self.assertEqual(self.row(a)['approved'],0)
    def test_explicit_official_revision_supersedes_older_unsent_only(self):
        def release(value,age,suffix):
            return self.s.add('bls',dict(title='Consumer Price Index November 2026',summary=f'Over the last 12 months, the all items index increased {value} percent.',url='https://www.bls.gov/fixture/'+suffix,published=stamp(now()-timedelta(minutes=age))))
        a=release('3.7',10,'a');b=release('3.8',5,'b')
        self.assertEqual(self.row(a)['status'],'superseded');self.assertEqual(self.row(b)['status'],'review')
        self.e.reconcile_editorial()
        with self.s.db() as c:self.assertTrue(c.execute("SELECT 1 FROM active_editorial_flags WHERE kind='revision' AND story=?",(b,)).fetchone())
    def test_pagination_search_and_health(self):
        a=self.insert(NOV);bs=[self.insert(DEC) for _ in range(3)]
        for b in bs:self.flag(a,b)
        self.e.reconcile_editorial()
        with self.s.db() as c:
            result=resolution.alerts(c,'resolved','december');self.assertEqual(len(result['groups']),1);self.assertEqual(result['groups'][0]['total'],3)
            self.assertEqual(resolution.alerts(c,'active')['groups'],[]);self.assertEqual(resolution.alerts(c,'all',"%' OR 1=1 --")['groups'],[])
            self.assertEqual(resolution.health(c,stamp(now()-timedelta(days=1)))['resolved'],3)
    def test_concurrent_reconcile_idempotent(self):
        a,b=self.insert(NOV),self.insert(DEC);self.flag(a,b)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:self.e.reconcile_editorial(),range(2)))
        self.assertEqual(sum(r['resolved'] for r in results),1)
    def test_sqlite_newer_schema_rejected(self):
        with sqlite3.connect(self.s.path) as c:c.execute('PRAGMA user_version=99')
        with self.assertRaisesRegex(RuntimeError,'newer'):Store(self.s.path)
    def test_transaction_rollback_keeps_alert_active(self):
        a,b=self.insert(NOV),self.insert(DEC);self.flag(a,b)
        with self.assertRaises(RuntimeError):
            with self.s.db() as c:
                resolution.reconcile(c,stamp());raise RuntimeError('fixture')
        with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM active_editorial_flags').fetchone()[0],1)

class ApiSecurity(unittest.TestCase):
    def test_editorial_api_authentication_and_read_only(self):
        with tempfile.TemporaryDirectory() as d,patch.object(web,'DATA',Path(d)),patch.object(web,'HOSTED_ORIGIN',None),patch.object(web,'sessions',{}),patch.object(web,'login_attempts',[]):
            web.setup('test-only-password-123456');client=TestClient(web.app)
            paths=['/api/editorial/alerts','/api/editorial/dry-run','/api/editorial/1/details','/api/editorial/story/1']
            for path in paths:self.assertEqual(client.get(path).status_code,401)
            self.assertEqual(client.post('/api/login',json={'password':'test-only-password-123456'},headers={'Origin':'http://testserver'}).status_code,200)
            self.assertEqual(client.get(paths[0]).status_code,200);self.assertEqual(client.get(paths[1]).status_code,200)
            self.assertEqual(client.get(paths[0]+'?status=invalid').status_code,400);self.assertEqual(client.get(paths[3]).status_code,404)
            self.assertEqual(client.post(paths[1],json={},headers={'Origin':'http://testserver'}).status_code,403)
