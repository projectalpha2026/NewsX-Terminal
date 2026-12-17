import tempfile, unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from newsx import app as web
from newsx.core import Store, now, stamp

class NewsVisibilityTests(unittest.TestCase):
    def test_recent_is_separate_from_publish_freshness(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(str(Path(d)/'test.db')); t=now()
            with s.db() as c:
                for title,source,pub,det,status in [('fresh','bea',t-timedelta(minutes=5),t,'ready'),('older','bea',t-timedelta(hours=2),t,'stale'),('archive','bea',t-timedelta(days=10),t,'stale'),('discovery','gdelt',None,t,'stale'),('unknown date','bea',None,t,'stale'),('duplicate','bea',t,t,'duplicate'),('future','bea',t+timedelta(days=1),t,'stale')]:
                    c.execute('INSERT INTO stories(source,title,url,published,detected,category,status,score) VALUES (?,?,?,?,?,?,?,?)',(source,title,'https://example.org/'+title,stamp(pub) if pub else None,stamp(det),'Global',status,80))
            with patch.object(web,'store',s):
                self.assertEqual({x['title'] for x in web.stories('recent')},{'fresh','older','discovery'})
                self.assertEqual([x['title'] for x in web.stories('fresh')],['fresh'])
                self.assertEqual([x['title'] for x in web.stories('recent','older')],['older'])
                self.assertEqual(s.config()['max_age'],1440)
