"""Production PostgreSQL parameter binding and approval failure telemetry."""
import unittest, tempfile
from pathlib import Path
from unittest.mock import Mock, patch
from newsx.postgres import Connection
from newsx.core import Store, stamp
from newsx import app

class AdapterTests(unittest.TestCase):
    def test_parameterized_literal_percent(self):
        driver=Mock(); c=Connection(driver)
        c.execute("SELECT * FROM t WHERE evidence NOT LIKE 'corroborated:%' AND score>=?",(50,))
        driver.execute.assert_called_once_with("SELECT * FROM t WHERE evidence NOT LIKE 'corroborated:%%' AND score>=%s",(50,))
    def test_no_parameters_preserves_sql(self):
        driver=Mock(); c=Connection(driver); c.execute("SELECT '100%'")
        driver.execute.assert_called_once_with("SELECT '100%'",None)
    def test_bound_values_not_modified(self):
        driver=Mock(); c=Connection(driver); c.execute('SELECT ?',('%ABC%',))
        driver.execute.assert_called_once_with('SELECT %s',('%ABC%',))
    def test_batch_insert(self):
        from unittest.mock import MagicMock
        driver=MagicMock(); c=Connection(driver); c.executemany("INSERT INTO t VALUES (?, '100%')",[(1,),(2,)])
        driver.cursor.return_value.__enter__.return_value.executemany.assert_called_once_with("INSERT INTO t VALUES (%s, '100%%')",[(1,),(2,)])

class WorkerTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.s=Store(str(Path(tmp.name)/'test.db')); self.e=app.Engine(self.s)
    def test_failure_report_persists_and_recovers(self):
        class FakeDBError(Exception):sqlstate='42601'
        with patch.object(self.e,'_trusted_approval',side_effect=FakeDBError('secret not exposed')):
            with self.assertRaises(FakeDBError):self.e.trusted_approval()
        self.assertEqual(self.e.approval_batch['error'],'FakeDBError'); self.assertEqual(self.e.approval_batch['sqlstate'],'42601');self.assertNotIn('secret',str(self.e.approval_batch))
        self.e.trusted_approval(); self.assertNotIn('error',self.e.approval_batch)
    def test_disabled_is_visible(self):
        self.s.set('auto_editorial_approval',False); self.e.trusted_approval();self.assertIn('disabled',self.e.approval_batch['skipped'])
    def test_prefix_filter_preserves_corroboration(self):
        self.s.set('importance',50); self.s.set('source_publication',{'fed':True})
        i=self.s.add('fed',dict(title='Federal Reserve announces new policy initiative',url='https://www.federalreserve.gov/fixture.htm',summary='',published=stamp()))
        with self.s.db() as c:c.execute("UPDATE stories SET status='review',approved=0,evidence='corroborated:fixture' WHERE id=?",(i,))
        result=self.e.trusted_approval();self.assertEqual(result['checked'],0)
        with self.s.db() as c:self.assertEqual(c.execute('SELECT status FROM stories WHERE id=?',(i,)).fetchone()[0],'review')
    def test_breaking_filter(self):
        i=self.s.add('fed',dict(title='Federal Reserve announces new policy initiative',url='https://www.federalreserve.gov/fixture.htm',summary='',published=stamp()))
        with self.s.db() as c:c.execute("UPDATE stories SET headline='BREAKING: Federal Reserve announces new policy initiative' WHERE id=?",(i,))
        with patch.object(app,'store',self.s): self.assertEqual([r['id'] for r in app.stories('breaking')],[i])
