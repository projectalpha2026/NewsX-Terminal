import os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from urllib.parse import urlsplit,parse_qs
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from newsx import app as web,xauth,ai
from newsx.core import Store,stamp,publishable_headline

class OAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.env={'X_CLIENT_ID':'test-client','X_CLIENT_SECRET':'test-secret','NEWSX_TOKEN_ENCRYPTION_KEY':Fernet.generate_key().decode(),'X_EXPECTED_ACCOUNT_ID':'100'}
        p=patch.dict(os.environ,self.env);p.start();self.addCleanup(p.stop)
        for k,v in [('DATA',Path(self.temp.name)),('HOSTED_ORIGIN','https://newsx.example.com'),('sessions',{}),('login_attempts',[])]:
            p=patch.object(web,k,v);p.start();self.addCleanup(p.stop)
        web.setup('testing-password-123456');self.e=web.engine;self.s=web.store
        self.c=TestClient(web.app,base_url='https://newsx.example.com');self.h={'Origin':'https://newsx.example.com'}
        r=self.c.post('/api/login',json={'password':'testing-password-123456'},headers=self.h);self.h['X-CSRF-Token']=r.json()['csrf'];self.assertIn('samesite=lax',r.headers['set-cookie'].lower())
    def token(self,refresh='test-refresh',access='test-access',scope=None):
        return Mock(status_code=200,json=lambda:{'access_token':access,'refresh_token':refresh,'expires_in':7200,'token_type':'bearer','scope':' '.join(scope if scope is not None else xauth.SCOPES)})
    def me(self,uid='100'):
        return Mock(status_code=200,json=lambda:{'data':{'id':uid,'username':'testnews','name':'Test News'}})
    def start(self):
        r=self.c.post('/api/x/connect',json={'confirm':'CONNECT X ACCOUNT'},headers=self.h);self.assertEqual(r.status_code,200);return parse_qs(urlsplit(r.json()['url']).query)
    def connect(self,uid='100'):
        q=self.start()
        with patch.object(xauth.requests,'post',return_value=self.token()) as p,patch.object(xauth.requests,'get',return_value=self.me(uid)):
            r=self.c.get('/auth/x/callback',params={'state':q['state'][0],'code':'test-code'},follow_redirects=False)
            if uid=='100':
                self.assertEqual(r.headers['location'],'/?x=connected');self.assertEqual(q['code_challenge'][0],xauth.challenge(p.call_args.kwargs['data']['code_verifier']))
            return r
    def test_state_pkce_and_encryption(self):
        self.connect();r=self.e.xaccount.row();self.assertNotIn('test-access',r['cipher']);self.assertNotIn('test-refresh',r['cipher']);self.assertEqual(self.e.xaccount.status()['username'],'testnews');self.assertFalse(self.e.armed)
        status=self.c.get('/api/state').json();self.assertNotIn('test-access',str(status));self.assertTrue(status['x_account']['ready'])
    def test_csrf_required(self):
        r=self.c.post('/api/x/connect',json={'confirm':'CONNECT X ACCOUNT'},headers={'Origin':'https://newsx.example.com'});self.assertEqual(r.status_code,403)
    def test_invalid_and_replayed_state(self):
        q=self.start();state=q['state'][0]
        with patch.object(xauth.requests,'post',return_value=self.token()) as p,patch.object(xauth.requests,'get',return_value=self.me()):
            self.assertEqual(self.c.get('/auth/x/callback?state=bad&code=x',follow_redirects=False).headers['location'],'/?x=failed');p.assert_not_called()
            self.c.get('/auth/x/callback',params={'state':state,'code':'ok'},follow_redirects=False)
            self.c.get('/auth/x/callback',params={'state':state,'code':'ok'},follow_redirects=False);p.assert_called_once()
    def test_wrong_session_state(self):
        q=self.start();state=q['state'][0]
        with self.assertRaises(xauth.AuthError):self.e.xaccount.consume(state,'wrong-session')
    def test_required_scope(self):
        q=self.start()
        with patch.object(xauth.requests,'post',return_value=self.token(scope=['tweet.read'])),patch.object(xauth.requests,'get') as get:
            self.assertEqual(self.c.get('/auth/x/callback',params={'state':q['state'][0],'code':'x'},follow_redirects=False).headers['location'],'/?x=failed');get.assert_not_called()
    def test_account_mismatch(self):
        self.connect();old=self.e.xaccount.row()['cipher'];self.assertEqual(self.connect('200').headers['location'],'/?x=failed');self.assertEqual(self.e.xaccount.row()['cipher'],old)
    def test_refresh_rotation_and_restart(self):
        self.connect()
        with patch.object(xauth.requests,'post',return_value=self.token('rotated-refresh','rotated-access')) as p,patch.object(xauth.requests,'get',return_value=self.me()):
            self.assertEqual(self.e.xaccount.access(force=True),('rotated-access','100'));self.assertEqual(p.call_args.kwargs['data']['refresh_token'],'test-refresh')
        recovered=xauth.Account(Store(str(Path(self.temp.name)/'newsx.db')));self.assertEqual(recovered.access(),('rotated-access','100'))
    def test_refresh_uncertainty_fails_closed(self):
        self.connect()
        with patch.object(xauth.requests,'post',side_effect=web.requests.Timeout) as p:
            with self.assertRaises(xauth.AuthError):self.e.xaccount.access(force=True)
            with self.assertRaises(xauth.AuthError):self.e.xaccount.access(force=True)
            p.assert_called_once()
    def test_wrong_key_fails_closed(self):
        self.connect()
        with patch.dict(os.environ,{'NEWSX_TOKEN_ENCRYPTION_KEY':Fernet.generate_key().decode()}):self.assertFalse(self.e.x_ready())
    def test_disconnect_retains_lock(self):
        self.connect();self.e.armed=True
        with patch.object(xauth.requests,'post',return_value=Mock(status_code=200)):
            r=self.c.post('/api/x/disconnect',headers=self.h,json={'confirm':'DISCONNECT X ACCOUNT'});self.assertTrue(r.json()['revoked'])
        self.assertFalse(self.e.armed);self.assertFalse(self.e.x_ready());self.assertEqual(self.e.xaccount.row()['uid'],'100');self.assertEqual(self.e.xaccount.row()['cipher'],'')
    def test_publish_bearer_and_identity_receipt(self):
        self.connect();id=self.s.add('bls',dict(title='Consumer Price Index',url='https://www.bls.gov/cpi',summary='Over the last 12 months, the all items index increased 3.7 percent.',published=stamp()));self.e.armed=True
        with patch.object(web.requests,'post',return_value=Mock(status_code=201,json=lambda:{'data':{'id':'123'}})) as p:
            self.assertEqual(self.e.publish(id,True)['status'],'published');self.assertEqual(p.call_args.kwargs['headers']['Authorization'],'Bearer test-access')
        with self.s.db() as c:self.assertEqual(c.execute('SELECT uid FROM x_attempt_identity').fetchone()[0],'100')
    def test_partial_oauth_does_not_fallback(self):
        with patch.dict(os.environ,{'X_CLIENT_SECRET':''}),patch.object(web,'credentials',return_value=('a','b','c','d')):self.assertFalse(self.e.x_ready())

class MeterTests(unittest.TestCase):
    def test_budget_and_usage(self):
        with tempfile.TemporaryDirectory() as t,patch.dict(os.environ,{'OPENAI_API_KEY':'test','OPENAI_MODEL':'test-model'}):
            s=Store(str(Path(t)/'db'));cfg=s.config();cfg.update(ai_provider='openai',source_cloud_ai={'bea':True})
            row={'source':'bea','title':'Spending is $10 million','summary':'Spending is $10 million'}
            response=Mock(json=lambda:{'usage':{'prompt_tokens':1000,'completion_tokens':100},'choices':[{'message':{'content':'JUST IN: Spending is $10 MILLION'}}]})
            with patch.object(ai.requests,'post',return_value=response) as p:
                self.assertEqual(ai.metered_draft(s,row,cfg,None,publishable_headline,stamp,web.ai_summary),'JUST IN: Spending is $10 MILLION');p.assert_called_once()
                cfg['ai_budget']=0
                self.assertEqual(ai.metered_draft(s,row,cfg,None,publishable_headline,stamp,web.ai_summary),'JUST IN: Spending is $10 MILLION') # cache hit uses no credits
                with self.assertRaises(ai.BudgetError):ai.metered_draft(s,{**row,'summary':'Changed evidence'},cfg,None,publishable_headline,stamp,web.ai_summary)
                p.assert_called_once()
            with s.db() as c:self.assertEqual(web.ai_summary(c)['input_tokens'],1000)
    def test_uncertainty_guard(self):self.assertFalse(ai.valid_draft('JUST IN: Company raises $10 MILLION','Company reportedly raises $10 MILLION',publishable_headline))

    def test_financial_synonyms(self):
        from newsx.autonomy import near_duplicate
        self.assertTrue(near_duplicate('Central bank hikes benchmark interest rate by 25 basis points','Central bank raises benchmark interest rate by 25 basis points'))
        self.assertFalse(near_duplicate('Central bank hikes benchmark interest rate by 25 basis points','Central bank cuts benchmark interest rate by 25 basis points'))
