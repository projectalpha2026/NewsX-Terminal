"""Offline synthetic ingestion benchmark, never sends posts or reads live sources."""
import tempfile,time
from pathlib import Path
from newsx.core import Store,stamp
with tempfile.TemporaryDirectory() as d:
    s=Store(str(Path(d)/'bench.db'));n=300;start=time.perf_counter()
    for i in range(n):
        s.add('un',dict(title=f'Synthetic benchmark story {i} unique reference {i*17}',url=f'https://example.invalid/{i}',summary='',published=stamp()))
    elapsed=time.perf_counter()-start
    with s.db() as c: rows=c.execute('SELECT count(*) FROM stories').fetchone()[0]
    print(f'Offline synthetic benchmark: {rows} records in {elapsed:.3f}s; {rows/elapsed:.1f} records/s. No network calls. Not a live latency benchmark.')
