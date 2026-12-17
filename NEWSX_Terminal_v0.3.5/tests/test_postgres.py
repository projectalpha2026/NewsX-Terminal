"""Real PostgreSQL integration tests. Requires dedicated TEST_DATABASE_URL.
Each test uses a separate schema; never point this at production.
"""
import os, unittest, tempfile, uuid
from pathlib import Path
from unittest.mock import patch, Mock
from newsx.core import Store, stamp
from newsx.postgres import Postgres, Row
from newsx import app as web
from newsx.import_sqlite import transfer
from fastapi.testclient import TestClient

class RowTests(unittest.TestCase):
    def test_mapping_and_positional_access(self):
        row=Row(a=1,b='two'); self.assertEqual(row[0],1); self.assertEqual(row['b'],'two'); self.assertEqual(dict(row),{'a':1,'b':'two'})

@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'),'Dedicated PostgreSQL integration database not configured')
class PostgreSQLTests(unittest.TestCase):
    def setUp(self):
        self.url=os.environ['TEST_DATABASE_URL']
        self.pg=Postgres(self.url).__enter__(); self.addCleanup(self.pg.__exit__,None,None,None)
        self.schema='test_'+uuid.uuid4().hex
        self.pg.conn.execute('CREATE SCHEMA '+self.schema)
        self.addCleanup(self.pg.conn.execute,'DROP SCHEMA '+self.schema+' CASCADE')
        self.pg.conn.execute('SET search_path TO '+self.schema)
    def add(self,s,url='https://www.bls.gov/test',title='Consumer Price Index'):
        s.add('bls',dict(title=title,url=url,summary='Over the last 12 months, the all items index increased 3.7 percent.',published=stamp()))
        with s.db() as c:return c.execute('SELECT * FROM stories ORDER BY id DESC LIMIT 1').fetchone()
    def test_v035_schema12_restart_and_rapid_lanes(self):
        from newsx.core import now
        from newsx import rapid
        s=Store(None,self.pg);s.set('importance',50);s.set('source_publication',{'finnhub_news':True});s.set('trusted_publisher_rights',{'Reuters':True});s.set('auto_ai_drafts',False)
        with s.db() as c:
            c.execute('DROP TABLE rapid_market_jobs');c.execute('DROP TABLE rapid_approvals');c.execute('DROP TABLE rapid_batches');c.execute('DELETE FROM newsx_schema WHERE version=13')
        s=Store(None,self.pg); e=web.Engine(s);self.assertFalse(e.armed)
        i=s.add('finnhub_news',dict(title='German manufacturers brace for rising energy costs',summary='',publisher='Reuters',url='https://www.reuters.com/business/fixture',published=stamp()))
        self.assertEqual(e.trusted_approval()['approved'],1)
        s.set('market_auto_publish',True);s.set('market_publish_rights',{'coinbase':True})
        e.save_quote(dict(provider='coinbase',symbol='BTC-USD',price=100,change=5.5,observed=stamp(),unit='USD',basis='24h rolling; fetch time only'),s.config())
        with s.db() as c:
            self.assertEqual(c.execute('SELECT MAX(version) FROM newsx_schema').fetchone()[0],13)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM rapid_market_jobs').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM rapid_approvals').fetchone()[0],2)
        e.armed=True
        with patch.object(web,'credentials',return_value=('a','b','c','d')),patch.object(web.requests,'post',side_effect=[Mock(status_code=201,json=lambda:{'data':{'id':'123'}}),Mock(status_code=201,json=lambda:{'data':{'id':'124'}})]) as post:
            e.auto();self.assertEqual(post.call_count,2)
        with s.db() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM stories WHERE status='published'").fetchone()[0],2)
        restarted=web.Engine(Store(None,self.pg));self.assertFalse(restarted.armed);self.assertEqual(restarted.approval_batch['approved'],1)

    def test_v0341_postgres_parameterized_percent_and_approval(self):
        s=Store(None,self.pg);s.set('importance',50);s.set('source_publication',{'finnhub_news':True});s.set('trusted_publisher_rights',{'Reuters':True});s.set('auto_ai_drafts',False)
        with s.db() as c:
            self.assertEqual(c.execute("SELECT 1 WHERE 'corroborated:abc' LIKE 'corroborated:%' AND ?=1",(1,)).fetchone()[0],1)
        i=s.add('finnhub_news',dict(title='Oil prices extend gains as producers reduce supply',summary='',publisher='Reuters',url='https://www.reuters.com/business/fixture',published=stamp()))
        e=web.Engine(s); result=e.trusted_approval();self.assertEqual(result['approved'],1)
        with s.db() as c:self.assertEqual(c.execute('SELECT status FROM stories WHERE id=?',(i,)).fetchone()[0],'ready')
        e.armed=True
        with patch.object(web,'credentials',return_value=('a','b','c','d')),patch.object(web.requests,'post',return_value=Mock(status_code=201,json=lambda:{'data':{'id':'123'}})) as post:
            self.assertEqual(e.publish(i,True)['status'],'published');post.assert_called_once()

    def test_v033_schema11_upgrade_restart_and_reconciliation(self):
        from newsx import resolution, autonomy as au
        s=Store(None,self.pg);self.add(s);s.set('budget',23)
        a=s.add('un',dict(title='US CPI inflation rises 3.7% YoY in November 2026',url='https://news.un.org/a',summary='Fixture',published=stamp()))
        b=s.add('un',dict(title='US CPI inflation rises 3.8% YoY in December 2026',url='https://news.un.org/b',summary='Fixture',published=stamp()))
        with s.db() as c:
            c.execute('DROP VIEW active_editorial_flags');c.execute('DROP TABLE editorial_resolutions');c.execute('DROP TABLE editorial_checks');c.execute('DROP TABLE rapid_market_jobs');c.execute('DROP TABLE rapid_approvals');c.execute('DROP TABLE rapid_batches');c.execute('DELETE FROM newsx_schema WHERE version>=12')
            c.execute('INSERT INTO editorial_flags VALUES (?,?,?,?,?)',(a,b,'conflict','Legacy fixture',stamp()))
        s=Store(None,self.pg);self.assertEqual(s.config()['budget'],23)
        with s.db() as c:
            self.assertEqual(c.execute('SELECT MAX(version) FROM newsx_schema').fetchone()[0],13)
            self.assertEqual(resolution.reconcile(c,stamp(),dry_run=True)['resolved'],1)
        from concurrent.futures import ThreadPoolExecutor
        e=web.Engine(s)
        with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(lambda _:e.reconcile_editorial(),range(2)))
        self.assertEqual(sum(r['resolved'] for r in result),1)
        s=Store(None,self.pg)
        with s.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_flags').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM active_editorial_flags').fetchone()[0],0)
            self.assertEqual(resolution.alerts(c,'resolved')['groups'][0]['total'],1)
            self.assertEqual(resolution.details(c,a)[0]['state'],'resolved')
        self.assertFalse(web.Engine(s).armed)

    def test_v033_schema_rollback_and_future_guard(self):
        from newsx.postgres import migrate
        s=Store(None,self.pg)
        with s.db() as c:c.execute('INSERT INTO newsx_schema(version) VALUES (14)')
        with self.assertRaisesRegex(RuntimeError,'newer'):migrate(self.pg)
        with s.db() as c:c.execute('DELETE FROM newsx_schema WHERE version=14')
        with self.assertRaises(RuntimeError):
            with s.db() as c:
                c.execute("INSERT INTO editorial_resolutions VALUES (1,2,'conflict','resolved','fixture','2026-12-16','test')")
                raise RuntimeError('rollback')
        with s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_resolutions').fetchone()[0],0)

    def test_v030_additive_financial_migration(self):
        from newsx import financial
        from newsx.core import now
        s=Store(None,self.pg);self.add(s);s.set('budget',23)
        with s.db() as c:
            c.execute('DROP TABLE financial_events');c.execute('DELETE FROM newsx_schema WHERE version>=10')
        s=Store(None,self.pg)
        with s.db() as c:
            financial.save(c,'earnings',financial.rows_for('earnings',{'earningsCalendar':[{'symbol':'TEST','date':'2026-12-15'}]}),now())
            self.assertEqual(c.execute('SELECT COUNT(*) FROM financial_events').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0],1)
        self.assertEqual(s.config()['budget'],23)
    def test_v027_additive_calendar_and_diagnostics(self):
        from newsx import upgrade
        s=Store(None,self.pg);self.add(s)
        with s.db() as c:
            upgrade.replace_calendar(c,'Census',[('Census','2027-01-01','Retail sales November')])
            upgrade.replace_calendar(c,'Census',[('Census','2027-01-02','Retail sales November')])
            self.assertEqual(c.execute('SELECT COUNT(*) FROM calendar_changes').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0],1)
        upgrade.diagnose(web.Engine(s),'database')
        with s.db() as c:self.assertEqual(c.execute('SELECT status FROM diagnostics').fetchone()[0],'passed')
    def test_v028_additive_editorial_tables(self):
        s=Store(None,self.pg);s.set('budget',17);self.add(s)
        with s.db() as c:
            c.execute('DROP TABLE editorial_cache');c.execute('DROP TABLE source_scan_metrics');c.execute('DELETE FROM newsx_schema WHERE version>=7')
        s=Store(None,self.pg)
        with s.db() as c:
            self.assertEqual(c.execute('SELECT MAX(version) FROM newsx_schema').fetchone()[0],13)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM editorial_cache').fetchone()[0],0)
        self.assertEqual(s.config()['budget'],17)
    def test_v029_trusted_migration_and_send(self):
        from datetime import timedelta
        from newsx.core import now
        s=Store(None,self.pg);s.set('budget',19);self.add(s)
        with s.db() as c:
            c.execute('DROP TABLE trusted_checks');c.execute('DROP TABLE publisher_metadata');c.execute('DELETE FROM newsx_schema WHERE version>=9');c.execute("DELETE FROM config WHERE k='freshness_v029'")
        s=Store(None,self.pg);self.assertEqual(s.config()['max_age'],1440);self.assertEqual(s.config()['budget'],19)
        s.set('source_publication',{'finnhub_news':True});s.set('trusted_publisher_rights',{'Reuters':True});s.set('auto_ai_drafts',False)
        i=s.add('finnhub_news',dict(title='Nvidia announces investment in AI infrastructure - Reuters',summary='Company announced investment.',publisher='Reuters',url='https://www.reuters.com/business/test',published=stamp(now()-timedelta(hours=2))))
        e=web.Engine(s);e.trusted_approval();e.armed=True
        with patch.object(web,'credentials',return_value=('a','b','c','d')),patch.object(web.requests,'post',return_value=Mock(status_code=201,json=lambda:{'data':{'id':'123'}})) as post:
            self.assertEqual(e.publish(i,True)['status'],'published');post.assert_called_once()
        with s.db() as c:self.assertEqual(c.execute('SELECT MAX(version) FROM newsx_schema').fetchone()[0],13);self.assertEqual(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0],2)
    def test_schema_persistence_and_lock(self):
        s=Store(None,self.pg); s.set('budget',12); r=self.add(s)
        self.assertEqual(r['status'],'ready')
        self.assertEqual(self.add(s,'https://www.bls.gov/other')['status'],'duplicate')
        self.assertEqual(Store(None,self.pg).config()['budget'],12)
        with self.assertRaises(RuntimeError):
            with Postgres(self.url):pass
    def test_publish_and_recovery(self):
        s=Store(None,self.pg); e=web.Engine(s); r=self.add(s); e.armed=True
        with patch.object(web,'credentials',return_value=('a','b','c','d')),patch.object(web.requests,'post',return_value=Mock(status_code=201,json=lambda:{'data':{'id':'123'}})) as post:
            self.assertEqual(e.publish(r['id'],True)['status'],'published'); self.assertEqual(post.call_count,1)
        with s.db() as c:
            self.assertEqual(c.execute('SELECT result FROM attempts').fetchone()[0],'published')
            c.execute("UPDATE stories SET status='sending' WHERE id=?",(r['id'],))
            c.execute("UPDATE attempts SET result='sending'")
        with Store(None,self.pg).db() as c:
            self.assertEqual(c.execute('SELECT status FROM stories').fetchone()[0],'unknown')
            self.assertEqual(c.execute('SELECT result FROM attempts').fetchone()[0],'unknown')
    def test_dashboard_and_nested_transactions(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(web,'DATA',Path(tmp)),patch.object(web,'sessions',{}),patch.object(web,'login_attempts',[]):
            web.setup('testing-password-123456',self.pg); self.add(web.store); client=TestClient(web.app)
            r=client.post('/api/login',json={'password':'testing-password-123456'},headers={'Origin':'http://testserver'}); self.assertEqual(r.status_code,200)
            self.assertEqual(client.get('/api/state').json()['database'],'PostgreSQL')
            self.assertEqual(len(client.get('/api/stories').json()),1)
    def test_import_and_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'newsx.db'; s=Store(str(source)); r=self.add(s); s.set('budget',77)
            counts=transfer(source,self.pg); self.assertEqual(counts['stories'],1)
            target=Store(None,self.pg); self.assertEqual(target.config()['budget'],77)
            self.assertGreater(self.add(target,'https://www.bls.gov/other')['id'],r['id'])
            with self.assertRaises(ValueError):transfer(source,self.pg)
    def test_rollback(self):
        s=Store(None,self.pg)
        with self.assertRaises(ValueError):
            with s.db() as c:
                c.execute("INSERT INTO logs(at,level,message) VALUES ('a','b','c')"); raise ValueError('rollback')
        with s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM logs').fetchone()[0],0)
    def test_additive_v2_migration_and_pool(self):
        legacy=(Path(__file__).resolve().parents[1]/'newsx/migrations/001_initial.sql').read_text()
        with self.pg.db() as c:
            for statement in legacy.split(';'):
                if statement.strip():c.execute(statement)
            c.execute("INSERT INTO config(k,v) VALUES ('budget','27')")
        s=Store(None,self.pg);self.assertEqual(s.config()['budget'],27)
        with s.db() as c:
            self.assertEqual(c.execute('SELECT MAX(version) FROM newsx_schema').fetchone()[0],13)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM market_quotes').fetchone()[0],0)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(list(pool.map(lambda _:s.config()['budget'],range(6))),[27]*6)
    def test_v3_autonomy_migration_and_evidence(self):
        # Exercise the new SQL on real PostgreSQL CI, not merely SQLite.
        s=Store(None,self.pg)
        s.set('multi_source_auto',True);s.set('source_publication',{'ecb':True,'boe':True});s.set('source_first_party',{'ecb':True,'boe':True})
        title='Central bank announces expansion of international payment system'
        s.add('ecb',dict(title=title,url='https://www.ecb.europa.eu/a',summary='First-party assertion',published=stamp()))
        s.add('boe',dict(title=title,url='https://www.bankofengland.co.uk/b',summary='Independent assertion',published=stamp()))
        with s.db() as c:
            rows=c.execute('SELECT status,evidence FROM stories ORDER BY id').fetchall()
            self.assertEqual([x['status'] for x in rows],['ready','duplicate']);self.assertTrue(rows[0]['evidence'].startswith('corroborated:'))
            self.assertEqual(c.execute('SELECT MAX(version) FROM newsx_schema').fetchone()[0],13)

    def test_v4_encrypted_oauth_migration(self):
        from cryptography.fernet import Fernet
        from newsx.xauth import Account,SCOPES
        import time
        s=Store(None,self.pg); self.add(s)
        with patch.dict(os.environ,{'X_CLIENT_ID':'test-client','X_CLIENT_SECRET':'test-secret','NEWSX_TOKEN_ENCRYPTION_KEY':Fernet.generate_key().decode(),'X_EXPECTED_ACCOUNT_ID':'100'}):
            a=Account(s);a.save({'access':'mock-access','refresh':'mock-refresh','scope':sorted(SCOPES),'expires':int(time.time()+7200)},'100','news','News')
            self.assertEqual(Account(Store(None,self.pg)).access(),('mock-access','100'))
            with s.db() as c:
                self.assertEqual(c.execute('SELECT MAX(version) FROM newsx_schema').fetchone()[0],13)
                self.assertNotIn('mock-access',c.execute('SELECT cipher FROM x_account').fetchone()[0])
                self.assertEqual(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0],1)

    def test_v5_weekly_additive_persistence(self):
        from datetime import datetime,timezone,timedelta
        from newsx import weekly as w
        s=Store(None,self.pg);s.set('budget',21);self.add(s)
        due=datetime(2026,12,13,4,tzinfo=timezone.utc);job='events:2026-12-13'
        with s.db() as c:
            for src in ('BLS','BEA','FOMC'):w.calendar_health(c,src,due-timedelta(minutes=10))
            c.execute('INSERT INTO calendar VALUES (?,?,?)',('BLS','2026-12-15T13:30:00+00:00','Producer Price Index'))
        e=web.Engine(s);w.prepare(e,'events',job,due,due);e.armed=True;e.x_headers=Mock(return_value=({'Authorization':'Bearer mock'},'100'))
        with patch.object(w,'now',return_value=due),patch.object(w.requests,'post',return_value=Mock(status_code=201,json=lambda:{'data':{'id':'987'}})):
            self.assertEqual(w.publish(e,job,manual=True)['status'],'published')
        s2=Store(None,self.pg);self.assertEqual(s2.config()['budget'],21)
        with s2.db() as c:
            self.assertEqual(c.execute('SELECT MAX(version) FROM newsx_schema').fetchone()[0],13)
            self.assertEqual(c.execute('SELECT status FROM weekly_jobs WHERE job=?',(job,)).fetchone()[0],'published')
            self.assertEqual(c.execute('SELECT COUNT(*) FROM stories').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM weekly_attempts').fetchone()[0],1)
