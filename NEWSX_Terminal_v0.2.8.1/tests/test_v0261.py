import os, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi.testclient import TestClient
from newsx import app as web
from newsx.postgres import row_factory
from newsx.core import Store, stamp

class PostgreSQLRowSimulation:
    """Use actual SQL on SQLite and apply the production PostgreSQL row mapper.
    Normalize unaliased aggregate names to mimic PostgreSQL naming."""
    def __init__(self, conn): self.conn=conn
    def execute(self, sql, args=()):
        cursor=self.conn.execute(sql,args)
        names=[]
        for col in cursor.description:
            name=col[0]
            if name.upper().startswith('COALESCE('):name='coalesce'
            elif name.upper().startswith('COUNT('):name='count'
            names.append(SimpleNamespace(name=name))
        factory=row_factory(SimpleNamespace(description=names))
        return SimpleNamespace(fetchone=lambda:factory(cursor.fetchone()))

class DashboardHotfixTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=Store(str(Path(self.tmp.name)/'test.db'))
    def test_postgres_aggregate_names_empty_and_populated(self):
        with self.store.db() as c:
            pg=PostgreSQLRowSimulation(c)
            self.assertEqual(web.ai_summary(pg),dict(requests=0,input_tokens=0,output_tokens=0,estimated_cost=0,reserved_cost=0))
            c.execute('INSERT INTO ai_usage VALUES (?,?,?,?,?,?,?,?,?)',('test',stamp(),'openai','test',100,20,0.02,0.03,'complete'))
            self.assertEqual(web.ai_summary(pg),dict(requests=1,input_tokens=100,output_tokens=20,estimated_cost=0.02,reserved_cost=0.03))
    def test_state_error_is_json_and_does_not_leak(self):
        with patch.object(web,'DATA',Path(self.tmp.name)),patch.object(web,'sessions',{}),patch.object(web,'login_attempts',[]),patch.object(web,'HOSTED_ORIGIN',None):
            web.setup('testing-password-123456')
            client=TestClient(web.app)
            self.assertEqual(client.post('/api/login',json={'password':'testing-password-123456'},headers={'Origin':'http://testserver'}).status_code,200)
            with patch.object(web,'ai_summary',side_effect=RuntimeError('SECRET_VALUE')):
                with self.assertLogs('uvicorn.error',level='ERROR') as logs:
                    r=client.get('/api/state')
                self.assertEqual(r.status_code,500)
                self.assertEqual(r.json(),{'detail':'Internal server error. Check Railway deployment logs.'})
                self.assertNotIn('SECRET_VALUE',str(logs.output)+r.text)
            self.assertEqual(client.get('/api/state').status_code,200)
