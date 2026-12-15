import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from newsx import app as web
from newsx.server import settings, exclusive_worker

ORIGIN='https://newsx-example.up.railway.app'
PASSWORD='testing-only-password-123456'

class ServerConfigTests(unittest.TestCase):
    def env(self, **kwargs):
        return dict(NEWSX_PASSWORD=PASSWORD, RAILWAY_PUBLIC_DOMAIN='newsx-example.up.railway.app', NEWSX_DATA='/data', PORT='9876', DATABASE_URL='postgresql://user:pass@postgres.railway.internal:5432/railway', **kwargs)
    def test_railway_domain_and_port(self):
        self.assertEqual(settings(self.env()), (PASSWORD,ORIGIN,Path('/data'),9876,'',self.env()['DATABASE_URL']))
    def test_invalid_configs(self):
        for key,value in [('NEWSX_PASSWORD','short'),('NEWSX_PASSWORD','REPLACE_WITH_RANDOM_PASSWORD'),('NEWSX_PUBLIC_ORIGIN','http://example.com'),('NEWSX_PUBLIC_ORIGIN','https://example.com/'),('NEWSX_PUBLIC_ORIGIN','https://attacker@evil.com'),('NEWSX_DATA','relative'),('PORT','65536'),('NEWSX_OLLAMA_URL','http://example.com:11434')]:
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):settings(dict(self.env(),**{key:value}))
    def test_requires_postgres_not_volume(self):
        env=self.env(RAILWAY_PROJECT_ID='test')
        self.assertEqual(settings(env)[-1],env['DATABASE_URL'])
        for url in ('','sqlite:///data/newsx.db','postgresql:///railway'):
            with self.assertRaises(ValueError):settings(dict(env,DATABASE_URL=url))
    def test_private_ollama(self):
        self.assertEqual(settings(self.env(NEWSX_OLLAMA_URL='http://ollama.railway.internal:11434'))[-2],'http://ollama.railway.internal:11434')
    @unittest.skipIf(os.name=='nt','Linux file lock only')
    def test_single_worker(self):
        with tempfile.TemporaryDirectory() as d:
            with exclusive_worker(Path(d)):
                with self.assertRaises(RuntimeError):
                    with exclusive_worker(Path(d)):pass
            with exclusive_worker(Path(d)):pass

class HostedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        for key,value in [('DATA',Path(self.tmp.name)),('HOSTED_ORIGIN',ORIGIN),('OLLAMA_URL',''),('sessions',{}),('login_attempts',[])]:
            p=patch.object(web,key,value);p.start();self.addCleanup(p.stop)
        web.setup(PASSWORD);self.client=TestClient(web.app,base_url=ORIGIN)
    def login(self):
        r=self.client.post('/api/login',json={'password':PASSWORD},headers={'Origin':ORIGIN});self.assertEqual(r.status_code,200);return r
    def test_host_and_origin(self):
        self.assertEqual(self.client.get('/',headers={'Host':'evil.example'}).status_code,403)
        self.assertEqual(self.client.post('/api/login',json={'password':PASSWORD},headers={'Origin':'https://evil.example'}).status_code,403)
        self.assertEqual(self.client.get('/api/state').status_code,401)
    def test_secure_cookie_csrf_hsts(self):
        r=self.login();cookie=r.headers['set-cookie'].lower();self.assertIn('secure',cookie);self.assertIn('httponly',cookie);self.assertIn('samesite=strict',cookie);self.assertIn('strict-transport-security',r.headers)
        self.assertEqual(self.client.get('/api/state').status_code,200)
        self.assertEqual(self.client.post('/api/settings',json={'budget':0},headers={'Origin':ORIGIN}).status_code,403)
        self.assertEqual(self.client.post('/api/settings',json={'budget':0},headers={'Origin':ORIGIN,'X-CSRF-Token':r.json()['csrf']}).status_code,200)
    def test_probe_minimal(self):
        h={'Host':'healthcheck.railway.app'}
        self.assertEqual(self.client.get('/healthz',headers=h).status_code,503)
        web.engine.running=True
        self.assertEqual(self.client.get('/healthz',headers=h).json(),{'status':'ok'})
        self.assertEqual(self.client.get('/api/state',headers=h).status_code,403)
    def test_disarmed_on_restart_and_no_ollama(self):
        r=self.login();self.assertFalse(web.engine.armed)
        self.assertFalse(self.client.get('/api/state').json()['ollama_configured'])
        self.assertEqual(self.client.post('/api/story/1/draft',json={},headers={'Origin':ORIGIN,'X-CSRF-Token':r.json()['csrf']}).status_code,409)
        web.engine.armed=True;web.setup(PASSWORD);self.assertFalse(web.engine.armed)
