import json, os, tempfile, unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
from newsx import weekly as w, app as web
from newsx.core import Store, stamp

SAT=datetime(2026,12,12,4,tzinfo=timezone.utc)
SUN=SAT+timedelta(days=1)

class WeeklyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/'test.db');self.s=Store(self.path);self.e=web.Engine(self.s)
        self.e.armed=True; self.e.x_headers=Mock(return_value=({'Authorization':'Bearer mock'},'100'))
        self.s.set('weekly_auto',True)
    def calendar(self,when=SUN):
        with self.s.db() as c:
            for source in ('BLS','BEA','FOMC'):w.calendar_health(c,source,when-timedelta(minutes=10))
            c.executemany('INSERT INTO calendar VALUES (?,?,?)',[('BLS','2026-12-15T13:30:00+00:00','Producer Price Index'),('BEA','2026-12-17T13:30:00+00:00','Gross Domestic Product'),('BLS','2026-12-22T13:30:00+00:00','Outside week Consumer Price Index'),('BLS','2026-12-14T13:30:00+00:00','Unrelated event')])
    def event_job(self):
        self.calendar();w.prepare(self.e,'events','events:2026-12-13',SUN,SUN);return 'events:2026-12-13'
    def row(self,job):
        with self.s.db() as c:return dict(c.execute('SELECT * FROM weekly_jobs WHERE job=?',(job,)).fetchone())
    def recap_job(self):
        with self.s.db() as c:
            for i,(title,head) in enumerate([('Company announces new project','Company announces new project'),('Company reports earnings','Company reports earnings'),('New corporate filing','New corporate filing')]):
                c.execute('INSERT INTO stories(source,title,url,summary,published,detected,category,score,headline,evidence,status,approved) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',('bea',title,'https://www.bea.gov/fixture'+str(i),title,stamp(SAT-timedelta(days=2)),stamp(SAT-timedelta(days=2)),'Corporate',90,'JUST IN: '+head,'','ready',1))
        w.prepare(self.e,'recap','recap:2026-12-12',SAT,SAT);return 'recap:2026-12-12'
    def response(self,xid):return Mock(status_code=201,json=lambda:{'data':{'id':str(xid)}})
    def test_schedule_utc_and_week(self):
        slots=list(w.scheduled(SUN));self.assertEqual(slots[0][2],SAT);self.assertEqual(slots[1][2],SUN)
        self.assertEqual(w.window('events',SUN)[0].isoformat(),'2026-12-14');self.assertEqual(w.window('recap',SAT)[0].isoformat(),'2026-12-07T00:00:00-05:00')
        self.assertEqual(w.scheduled(datetime(2026,7,12,4,tzinfo=timezone.utc)).__next__()[2].hour,12)
    def test_calendar_dynamic_chronology_and_source_health(self):
        job=self.event_job();r=self.row(job);self.assertEqual(r['status'],'ready');self.assertIn('1. Producer Price Index - Tuesday',r['body']);self.assertIn('2. Gross Domestic Product - Thursday',r['body']);self.assertNotIn('Outside week',r['body']);self.assertNotIn('Unrelated',r['body']);self.assertTrue(w.validate('events',r['body']))
        with self.s.db() as c:
            self.assertTrue(w.still_valid(c,r,self.s.config(),SUN));c.execute("DELETE FROM weekly_calendar_health WHERE source='BEA'");self.assertFalse(w.still_valid(c,r,self.s.config(),SUN))
    def test_market_math_no_invention(self):
        friday=SAT.date()-timedelta(days=1); rows=[{'date':'2026-12-04','value':'100'},{'date':'2026-12-11','value':'95'}];self.assertAlmostEqual(w.weekly_change(rows,friday,'%')['change'],-5)
        self.assertIsNone(w.weekly_change(rows[:1],friday,'%'));self.assertAlmostEqual(w.weekly_change([{'date':'2026-12-04','value':'4.1'},{'date':'2026-12-11','value':'4.2'}],friday,'bps')['change'],10)
    def test_crypto_candles_only_with_rights(self):
        self.s.set('weekly_market_rights',['BTC-USD']); t=int(datetime(2026,12,4,tzinfo=timezone.utc).timestamp()); self.e.market_client.get=Mock(return_value=[[t,1,3,1,2,1],[t+7*86400,1,4,2,3,1]])
        rows=w.market_rows(self.e,SAT,self.s.config());self.assertAlmostEqual(rows[0]['change'],50);self.assertEqual(rows[0]['provider'],'Coinbase UTC daily close')
    def test_recap_verified_including_unpublished(self):
        job=self.recap_job(); r=self.row(job);self.assertIn(w.OPENING,r['body']);self.assertEqual(len(json.loads(r['evidence'])['stories']),3);self.assertTrue(w.validate('recap',r['body']));self.assertIn(w.NEUTRAL,r['body'])
        self.s.set('source_publication',{'bea':False});
        with self.s.db() as c:self.assertFalse(w.still_valid(c,r,self.s.config(),SAT))
    def test_thread_format_and_short_news_unchanged(self):
        from newsx.core import publishable_headline
        body=w.OPENING+'\n\n'+'\n'.join('• '+str(i)+' '+('word '*35).strip() for i in range(6))+'\n\n'+w.NEUTRAL
        parts=w.split_thread(body);self.assertGreater(len(parts),1);self.assertTrue(all(w.weight(x)<=280 for x in parts));self.assertFalse(publishable_headline(body));self.assertTrue(publishable_headline('BREAKING: Real news'));self.assertFalse(w.validate('recap',body+' #tag'))
    def test_schedule_disarmed_and_duplicate_no_send(self):
        job=self.event_job();self.e.armed=False
        with patch.object(w,'now',return_value=SUN),patch.object(w.requests,'post') as p:
            w.tick(self.e,SUN);p.assert_not_called();self.e.armed=True;p.return_value=self.response(101);w.tick(self.e,SUN);w.tick(self.e,SUN+timedelta(seconds=15));p.assert_called_once()
        self.assertEqual(self.row(job)['status'],'published');self.assertEqual(Store(self.path).config()['weekly_auto'],True)
    def test_recovery_window_and_manual_mode(self):
        job=self.event_job();self.s.set('weekly_format','manual')
        with patch.object(w,'now',return_value=SUN+timedelta(minutes=45)),patch.object(w.requests,'post') as p:
            w.tick(self.e,SUN+timedelta(minutes=45));p.assert_not_called()
        w.tick(self.e,SUN+timedelta(hours=3));self.assertEqual(self.row(job)['status'],'missed')
    def test_long_fallback_and_reply_chain(self):
        job=self.recap_job();r=self.row(job);body=w.OPENING+'\n\n'+'\n'.join('• '+str(i)+' '+('word '*35).strip() for i in range(3))+'\n\n'+w.NEUTRAL
        with self.s.db() as c:c.execute('UPDATE weekly_jobs SET body=?,edited=1,approved=1 WHERE job=?',(body,job))
        self.s.set('weekly_format','long'); parts=w.split_thread(body); reject=Mock(status_code=400,json=lambda:{'detail':'Text too long: maximum 280 characters'})
        with patch.object(w,'now',return_value=SAT),patch.object(w.requests,'post',side_effect=[reject]+[self.response(i+100) for i in range(len(parts))]) as p:
            result=w.publish(self.e,job,manual=True);self.assertEqual(result['status'],'published');self.assertEqual(p.call_count,1+len(parts));self.assertEqual(p.call_args_list[2].kwargs['json']['reply']['in_reply_to_tweet_id'],'100')
        with self.s.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM weekly_attempts').fetchone()[0],len(parts)+1);self.assertAlmostEqual(w.used(c,SAT),.015*(len(parts)+1))
    def test_unknown_delivery_never_falls_back_and_blocks_all(self):
        job=self.event_job()
        with patch.object(w,'now',return_value=SUN),patch.object(w.requests,'post',side_effect=w.requests.Timeout) as p:
            self.assertEqual(w.publish(self.e,job,manual=True)['status'],'unknown');self.e.armed=True
            with self.assertRaises(HTTPException):w.publish(self.e,job,manual=True)
            p.assert_called_once()
        with Store(self.path).db() as c:self.assertTrue(w.blocked(c))
    def test_partial_restart_no_duplicate(self):
        job=self.recap_job();body=w.OPENING+'\n\n'+'\n'.join('• '+str(i)+' '+('word '*35).strip() for i in range(3))+'\n\n'+w.NEUTRAL
        with self.s.db() as c:c.execute('UPDATE weekly_jobs SET body=?,edited=1,approved=1 WHERE job=?',(body,job))
        with patch.object(w,'now',return_value=SAT),patch.object(w.requests,'post',side_effect=[self.response(100),Mock(status_code=403,json=lambda:{})]) as p:
            self.assertEqual(w.publish(self.e,job,manual=True)['status'],'partial');self.assertEqual(p.call_count,2)
        e=web.Engine(Store(self.path));e.armed=True;e.x_headers=Mock(return_value=({'Authorization':'Bearer mock'},'100'))
        with patch.object(w,'now',return_value=SAT),patch.object(w.requests,'post',side_effect=[self.response(i+101) for i in range(len(w.split_thread(body))-1)]) as p:
            self.assertEqual(w.publish(e,job,manual=True)['status'],'published');self.assertEqual(p.call_args_list[0].kwargs['json']['reply']['in_reply_to_tweet_id'],'100')
    def test_budget_and_wrong_account(self):
        job=self.event_job();self.s.set('budget',0)
        with patch.object(w,'now',return_value=SUN),patch.object(w.requests,'post') as p:
            with self.assertRaises(HTTPException):w.publish(self.e,job,manual=True)
            p.assert_not_called();self.s.set('budget',50);self.e.armed=True
            with self.s.db() as c:c.execute('UPDATE weekly_jobs SET uid=? WHERE job=?',('999',job))
            with self.assertRaises(HTTPException):w.publish(self.e,job,manual=True)
            p.assert_not_called()
    def test_ai_only_reorders_verified_ids(self):
        job=self.recap_job();self.s.set('weekly_ai',True);self.s.set('source_cloud_ai',{'bea':True});r=self.row(job);ids=[x['id'] for x in json.loads(r['evidence'])['stories']]
        result=Mock(json=lambda:{'usage':{'prompt_tokens':100,'completion_tokens':20},'choices':[{'message':{'content':json.dumps(ids[::-1])}}]})
        with patch.dict(os.environ,{'OPENAI_API_KEY':'mock','OPENAI_MODEL':'mock'}),patch.object(w.requests,'post',return_value=result) as p:
            out=w.rank_ai(self.e,job);self.assertEqual(sorted(x for x in out['body'].splitlines() if x.startswith('•')),sorted(x for x in r['body'].splitlines() if x.startswith('•')));p.assert_called_once()
        self.assertEqual(self.row(job)['status'],'draft')
    def test_calendar_changed_after_approval(self):
        job=self.event_job()
        with self.s.db() as c:c.execute("UPDATE calendar SET title='Producer Price Index revised' WHERE title='Producer Price Index'")
        with patch.object(w,'now',return_value=SUN),patch.object(w.requests,'post') as p:
            with self.assertRaises(HTTPException):w.publish(self.e,job,manual=True)
            p.assert_not_called()
    def test_explicit_403_is_not_length_fallback(self):
        job=self.recap_job();self.s.set('weekly_format','long')
        body=w.OPENING+'\n\n'+'\n'.join('• '+str(i)+' '+('word '*35).strip() for i in range(3))+'\n\n'+w.NEUTRAL
        with self.s.db() as c:c.execute('UPDATE weekly_jobs SET body=?,edited=1,approved=1 WHERE job=?',(body,job))
        with patch.object(w,'now',return_value=SAT),patch.object(w.requests,'post',return_value=Mock(status_code=403,json=lambda:{'detail':'Account forbidden'})) as p:
            self.assertEqual(w.publish(self.e,job,manual=True)['status'],'failed');p.assert_called_once()
    def test_shared_monthly_budget_and_429(self):
        job=self.event_job();self.s.set('budget',.02)
        with self.s.db() as c:c.execute('INSERT INTO attempts(story,at,cost,result) VALUES (?,?,?,?)',(1,stamp(SUN),.015,'published'))
        with patch.object(w,'now',return_value=SUN),patch.object(w.requests,'post') as p:
            with self.assertRaises(HTTPException):w.publish(self.e,job,manual=True)
            p.assert_not_called()
            self.s.set('budget',50);self.e.armed=True;p.return_value=Mock(status_code=429,headers={'Retry-After':'300'})
            self.assertEqual(w.publish(self.e,job,manual=True)['status'],'failed');self.assertFalse(self.e.armed)
        with patch.object(w,'now',return_value=SUN),self.s.db() as c:self.assertTrue(w.cooldown(c));self.assertGreater(w.used(c),.015)
    def test_auth_guard_weekly(self):
        with patch.object(web,'store',self.s),patch.object(web,'engine',self.e),patch.object(web,'HOSTED_ORIGIN',None):
            client=TestClient(web.app);self.assertEqual(client.get('/api/weekly').status_code,401);self.assertEqual(client.post('/api/weekly/generate',json={'kind':'recap'},headers={'Origin':'http://testserver'}).status_code,401)
