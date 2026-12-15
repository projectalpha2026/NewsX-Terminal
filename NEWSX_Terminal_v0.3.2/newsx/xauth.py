"""Single-account OAuth2 PKCE. Never log tokens or provider response bodies."""
import os, secrets, hashlib, base64, json, time, hmac, threading
from urllib.parse import urlencode
import requests
from cryptography.fernet import Fernet, InvalidToken

SCOPES=frozenset(('tweet.read','tweet.write','users.read','offline.access'))
TOKEN='https://api.x.com/2/oauth2/token'
REVOKE='https://api.x.com/2/oauth2/revoke'
ME='https://api.x.com/2/users/me'
AUTHORIZE='https://x.com/i/oauth2/authorize'
class AuthError(RuntimeError): pass

def selected():
    return any(os.getenv(k,'').strip() for k in ('X_CLIENT_ID','X_CLIENT_SECRET','NEWSX_TOKEN_ENCRYPTION_KEY'))

def challenge(verifier):return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')

class Account:
    def __init__(self,store):
        self.store=store;self.pending={};self.lock=threading.RLock()
    def config(self):
        cid=os.getenv('X_CLIENT_ID','').strip(); secret=os.getenv('X_CLIENT_SECRET','').strip(); key=os.getenv('NEWSX_TOKEN_ENCRYPTION_KEY','').strip()
        if not cid or not secret or not key:raise AuthError('OAuth2 client ID, client secret and encryption key required')
        try:return cid,secret,Fernet(key.encode())
        except Exception:raise AuthError('Invalid Fernet encryption key') from None
    def row(self):
        with self.store.db() as c:
            r=c.execute('SELECT * FROM x_account WHERE slot=1').fetchone();return dict(r) if r else None
    def binding(self,cid):return hashlib.sha256(cid.encode()).hexdigest()
    def decode(self,row):
        cid,_,f=self.config()
        if row['client_hash']!=self.binding(cid):raise AuthError('OAuth client changed; reconnect required')
        try:
            data=json.loads(f.decrypt(row['cipher'].encode()))
            if data['uid']!=row['uid'] or data['client_hash']!=row['client_hash'] or data['expires']!=row['expires']:raise ValueError()
            return data
        except (InvalidToken,ValueError,KeyError,TypeError):raise AuthError('Stored OAuth token cannot be decrypted; reconnect required') from None
    def status(self):
        result={'mode':'oauth2','configured':False,'connected':False,'ready':False,'status':'not connected','fields':{k:bool(os.getenv(k,'').strip()) for k in ('X_CLIENT_ID','X_CLIENT_SECRET','NEWSX_TOKEN_ENCRYPTION_KEY')}}
        try:self.config();result['configured']=True
        except AuthError as e:result['status']=str(e);return result
        r=self.row()
        if not r:return result
        result.update(uid=r['uid'],username=r['username'],name=r['name'],expires=r['expires'],status=r['status'],connected=bool(r['cipher']))
        if r['status']=='connected':
            if os.getenv('X_EXPECTED_ACCOUNT_ID','').strip() not in ('',r['uid']):
                result['status']='expected account mismatch';return result
            try:
                d=self.decode(r); result['scopes']=sorted(d['scope']);result['ready']=SCOPES<=set(d['scope']) and bool(d['refresh']);result['refresh_due']=r['expires']<=time.time()+120
            except AuthError as e:result['status']=str(e)
        return result
    def start(self,session,origin):
        cid,_,_=self.config()
        if not origin:raise AuthError('HTTPS public origin required for OAuth2')
        with self.lock:
            self.pending={k:v for k,v in self.pending.items() if v[2]>time.time() and v[0]!=session}
            if len(self.pending)>=32:raise AuthError('Too many pending authorization requests')
            state=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(64);redirect=origin+'/auth/x/callback'
            self.pending[state]=(session,verifier,time.time()+600,redirect,cid)
            return AUTHORIZE+'?'+urlencode({'response_type':'code','client_id':cid,'redirect_uri':redirect,'scope':' '.join(sorted(SCOPES)),'state':state,'code_challenge':challenge(verifier),'code_challenge_method':'S256'})
    def consume(self,state,session):
        with self.lock:
            p=self.pending.get(state)
            if not p or not session or not hmac.compare_digest(p[0],session) or p[2]<=time.time():raise AuthError('Invalid or expired authorization state')
            del self.pending[state];return p
    def token(self,params,old=None):
        cid,secret,_=self.config()
        r=requests.post(TOKEN,data={**params,'client_id':cid},auth=(cid,secret),timeout=(5,15),allow_redirects=False)
        if r.status_code!=200:raise AuthError('X token exchange failed (HTTP '+str(r.status_code)+')')
        d=r.json(); access=d.get('access_token');refresh=d.get('refresh_token') or (old or {}).get('refresh'); scope=set(d.get('scope',' '.join((old or {}).get('scope',[]))).split()); expires=d.get('expires_in')
        if not isinstance(access,str) or not access or not isinstance(refresh,str) or not refresh or str(d.get('token_type','')).lower()!='bearer' or not SCOPES<=scope or type(expires) not in (int,float) or not 30<=expires<=86400*366:raise AuthError('X did not grant required user scopes or valid tokens')
        return {'access':access,'refresh':refresh,'scope':sorted(scope),'expires':int(time.time()+expires)}
    def identity(self,access):
        r=requests.get(ME,headers={'Authorization':'Bearer '+access},timeout=(5,15),allow_redirects=False)
        if r.status_code!=200:raise AuthError('X account lookup failed (HTTP '+str(r.status_code)+')')
        d=r.json()['data'];uid=str(d['id']); username=d['username']; name=d.get('name','')
        if not uid.isdigit() or not isinstance(username,str) or not username or not isinstance(name,str):raise AuthError('Invalid X identity')
        return uid,username[:80],name[:200]
    def save(self,t,uid,username,name):
        cid,_,f=self.config(); binding=self.binding(cid);t={**t,'uid':uid,'client_hash':binding};cipher=f.encrypt(json.dumps(t).encode()).decode()
        with self.store.db() as c:
            c.execute('INSERT INTO x_account(slot,uid,username,name,client_hash,cipher,expires,status) VALUES (1,?,?,?,?,?,?,?) ON CONFLICT(slot) DO UPDATE SET uid=excluded.uid,username=excluded.username,name=excluded.name,client_hash=excluded.client_hash,cipher=excluded.cipher,expires=excluded.expires,status=excluded.status',(uid,username,name,binding,cipher,t['expires'],'connected'))
    def finish(self,state,session,code):
        with self.lock:
            _,verifier,_,redirect,cid=self.consume(state,session)
            if not code or len(code)>4096 or self.config()[0]!=cid:raise AuthError('Invalid OAuth callback')
            t=self.token({'grant_type':'authorization_code','code':code,'code_verifier':verifier,'redirect_uri':redirect})
            uid,user,name=self.identity(t['access']); old=self.row();expected=os.getenv('X_EXPECTED_ACCOUNT_ID','').strip() or (old or {}).get('uid')
            if expected and uid!=expected:raise AuthError('Account mismatch; existing identity lock retained')
            if old and uid!=old['uid']:raise AuthError('Account mismatch; existing identity lock retained')
            self.save(t,uid,user,name);return self.status()
    def mark(self,status):
        with self.store.db() as c:c.execute('UPDATE x_account SET status=? WHERE slot=1',(status,))
    def access(self,force=False):
        with self.lock:
            r=self.row()
            if not r or r['status']!='connected':raise AuthError('Connect or reconnect X account')
            d=self.decode(r)
            if os.getenv('X_EXPECTED_ACCOUNT_ID','').strip() not in ('',r['uid']):raise AuthError('X expected account mismatch')
            if not SCOPES<=set(d['scope']):raise AuthError('Missing required X scopes')
            if not force and d['expires']>time.time()+120:return d['access'],r['uid']
            # Persist uncertainty before token rotation. A crash or timeout requires reconnect, never replay old refresh token.
            self.mark('refreshing')
            try:
                t=self.token({'grant_type':'refresh_token','refresh_token':d['refresh']},d)
                uid,user,name=self.identity(t['access'])
                if uid!=r['uid']:raise AuthError('Refreshed token account mismatch')
                self.save(t,uid,user,name);return t['access'],uid
            except Exception:
                self.mark('reconnect required');raise AuthError('Token renewal failed; reconnect required') from None
    def disconnect(self):
        with self.lock:
            r=self.row();revoked=False
            if r and r['cipher']:
                try:
                    d=self.decode(r);cid,secret,_=self.config()
                    res=requests.post(REVOKE,data={'token':d['refresh'],'token_type_hint':'refresh_token','client_id':cid},auth=(cid,secret),timeout=(5,15),allow_redirects=False);revoked=res.status_code==200
                except Exception:pass
            with self.store.db() as c:c.execute("UPDATE x_account SET cipher='',expires=0,status='disconnected' WHERE slot=1")
            self.pending.clear();return revoked
