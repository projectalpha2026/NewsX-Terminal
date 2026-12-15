"""Synthetic trusted approval benchmark; does not call real providers or publish."""
import tempfile,time
from pathlib import Path
from datetime import timedelta
from newsx.core import Store,now,stamp
from newsx.app import Engine
with tempfile.TemporaryDirectory() as d:
    s=Store(str(Path(d)/'test.db'));s.set('source_publication',{'finnhub_news':True});s.set('trusted_publisher_rights',{'Reuters':True});s.set('auto_ai_drafts',False)
    with s.db() as c:
        for i in range(100):
            id=c.execute('INSERT INTO stories(source,title,url,summary,published,detected,category,score,headline,evidence,status,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id',('finnhub_news',f'Company {i} announces investment in semiconductor manufacturing facility - Reuters',f'https://www.reuters.com/business/benchmark-{i}','Company announced investment.',stamp(now()-timedelta(hours=2)),stamp(),'Technology',75,'JUST IN: Fixture.','','review','fixture')).fetchone()[0]
            c.execute('INSERT INTO publisher_metadata VALUES (?,?,?)',(id,'Reuters',None))
    start=time.perf_counter();Engine(s).trusted_approval();elapsed=time.perf_counter()-start
    with s.db() as c:n=c.execute("SELECT COUNT(*) FROM stories WHERE status='ready'").fetchone()[0]
    print(f'Offline trusted approval benchmark: {n}/100 synthetic records moved to READY in {elapsed:.3f}s; {n/elapsed:.1f} approvals/s. No ingestion, AI or X requests.')
