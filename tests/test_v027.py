import os, tempfile, unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from newsx import upgrade, autonomy, app
from newsx.core import Store,stamp,now,parse_calendar
class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.store=Store(str(Path(self.tmp.name)/'test.db'))
    def test_census_dates_dst(self):
        html=b'<table><tr><td>Advance Monthly Sales for Retail and Food Services</td><td>March 15, 2027</td><td>8:30 AM</td><td>February 2027</td></tr><tr><td>Test</td><td>Suspended</td><td>10:00 AM</td><td>Test</td></tr></table>'
        rows=upgrade.census_rows(html,datetime(2027,3,1,tzinfo=timezone.utc));self.assertEqual(len(rows),1);self.assertEqual(rows[0][1],'2027-03-15T12:30:00+00:00');self.assertEqual(upgrade.impact(rows[0][2]),'High')
    def test_boc_date_only(self):
        html=b'<h3>Schedule for 2027</h3><table><tr><td>January 27</td><td>Interest rate announcement and Monetary Policy Report</td></tr></table>'
        self.assertEqual(upgrade.boc_rows(html,datetime(2026,12,1,tzinfo=timezone.utc))[0][1],'2027-01-27')
    def test_calendar_change_preserves_history(self):
        with self.store.db() as c:
            upgrade.replace_calendar(c,'Census',[('Census','2027-01-01','Retail sales November')]);upgrade.replace_calendar(c,'Census',[('Census','2027-01-02','Retail sales November')]);r=c.execute('SELECT * FROM calendar_changes').fetchone();self.assertEqual(r['old_time'],'2027-01-01');self.assertEqual(r['new_time'],'2027-01-02')
            with self.assertRaises(ValueError):upgrade.replace_calendar(c,'Census',[])
            self.assertEqual(c.execute('SELECT COUNT(*) FROM calendar').fetchone()[0],1)
    def test_custom_ssrf(self):
        with patch.dict(os.environ,{'NEWSX_FEED_HOSTS':'example.org'}):
            for url in ('http://example.org/rss','https://example.org.evil/rss','https://user:pass@example.org/rss','https://example.org/rss?token=x','https://example.org:8443/rss'):
                with self.assertRaises(ValueError):upgrade.allowed_url(url)
            with patch('socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
                with self.assertRaises(ValueError):upgrade.custom_fetch('https://example.org/rss')
            with patch('socket.getaddrinfo',return_value=[(2,1,6,'',('10.0.0.1',443)),(2,1,6,'',('8.8.8.8',443))]):
                with self.assertRaises(ValueError):upgrade.custom_fetch('https://example.org/rss')
    def test_json_no_fabricated_date(self):
        self.assertIsNone(upgrade.feed_items(b'{"items":[{"title":"Test","url":"https://example.org/story"}]}','json')[0]['published'])
    def test_watchdog(self):
        t=now();rows=upgrade.watchdog_rows([dict(id='fed',enabled=1,error=None,last=stamp(t-timedelta(hours=2)))],[],t);self.assertEqual(rows[0]['status'],'overdue')
    def test_period(self):
        self.assertEqual(upgrade.prior_period('GDP_ANNUAL','2027-Q1'),'2026-Q4');self.assertEqual(upgrade.prior_period('CPI_YOY','2027-01'),'2026-12')
    def test_semantic_review_candidate(self):
        self.assertTrue(autonomy.semantic_candidate('Federal Reserve raises interest rates by 25 basis points','Fed hikes policy rates by 25 basis points'))
    def test_diagnostic_database(self):
        engine=app.Engine(self.store);upgrade.diagnose(engine,'database')
        with self.store.db() as c:self.assertEqual(c.execute('SELECT status FROM diagnostics').fetchone()[0],'passed')
    def test_registration_starts_disabled(self):
        engine=app.Engine(self.store)
        with patch.object(app,'store',self.store),patch.object(app,'engine',engine),patch.dict(os.environ,{'NEWSX_FEED_HOSTS':'example.org'}):
            r=app.custom_feed(dict(name='Test',url='https://example.org/rss',format='xml',interval=300,confirm='AUTHORIZED FEED'))
            with self.store.db() as c:self.assertEqual(c.execute('SELECT enabled FROM sources WHERE id=?',(r['id'],)).fetchone()[0],0)
    def test_ics_date_only(self):
        day=(now()+timedelta(days=2)).strftime('%Y%m%d');r=list(parse_calendar('BEGIN:VEVENT\nDTSTART;VALUE=DATE:'+day+'\nSUMMARY:Test\nEND:VEVENT','BLS'));self.assertEqual(len(r[0]['time']),10)
