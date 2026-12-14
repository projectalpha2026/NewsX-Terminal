"""Offline synthetic scheduler/render benchmark: no real news, provider calls or X publishing."""
import tempfile,time
from pathlib import Path
from datetime import datetime,timezone,timedelta
from newsx.core import Store,stamp
from newsx import weekly as w
with tempfile.TemporaryDirectory() as d:
    s=Store(str(Path(d)/'bench.db'));due=datetime(2026,12,13,4,tzinfo=timezone.utc);cfg=s.config()
    with s.db() as c:
        for src in ('BLS','BEA','FOMC'):w.calendar_health(c,src,due)
        # Synthetic distinct authorized calendar records for timing only, never persisted in package.
        for i in range(120):
            day=due.date()+timedelta(days=1+i%7)
            c.execute('INSERT INTO calendar VALUES (?,?,?)',('BLS',day.isoformat(),f'Consumer Price Index test event {i}'))
        start=time.perf_counter();n=100
        for i in range(n):body,ev=w.events(c,cfg,due,due)
        elapsed=time.perf_counter()-start
        print(f'Offline weekly calendar render: {len(ev["events"])} synthetic events, {n} renders in {elapsed:.3f}s; {elapsed/n*1000:.2f} ms/render. No network calls.')
