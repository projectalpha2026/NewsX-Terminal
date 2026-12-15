"""Offline regression for migration 011 and subsequent startup."""
import unittest
from contextlib import contextmanager
from pathlib import Path
import re
from newsx.postgres import migrate

class SimulatedDatabase:
    """Minimal SQL recorder; not a substitute for real PostgreSQL."""
    def __init__(self,version):
        self.version=version
        self.statements=[]
    @contextmanager
    def db(self):
        yield self
    def execute(self,sql):
        self.statements.append(sql)
        match=re.search(r'INSERT INTO newsx_schema\(version\) VALUES \((\d+)\)',sql,re.I)
        if match:
            self.version=max(self.version,int(match.group(1)))
        return self
    def __iter__(self):
        return iter((v,) for v in range(1,self.version+1))
    def fetchone(self):
        return (self.version,)

class SchemaGuardTests(unittest.TestCase):
    def test_current_schema_can_restart(self):
        db=SimulatedDatabase(12)
        migrate(db)
        self.assertEqual(db.version,12)
        self.assertEqual(len(db.statements),2)
    def test_upgrade_then_restart(self):
        db=SimulatedDatabase(11)
        migrate(db)
        self.assertEqual(db.version,12)
        self.assertTrue(any('editorial_resolutions' in s for s in db.statements))
        db.statements.clear()
        migrate(db)
        self.assertEqual(len(db.statements),2)
    def test_future_schema_still_rejected(self):
        db=SimulatedDatabase(13)
        with self.assertRaisesRegex(RuntimeError,'schema is newer'):
            migrate(db)
        self.assertEqual(len(db.statements),2)
    def test_fresh_migration_then_restart(self):
        db=SimulatedDatabase(0)
        migrate(db)
        versions=[int(v) for s in db.statements for v in re.findall(r'INSERT INTO newsx_schema\(version\) VALUES \((\d+)\)',s,re.I)]
        self.assertEqual(versions,list(range(1,13)))
        migrate(db)
        self.assertEqual(db.version,12)
