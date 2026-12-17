"""Synthetic offline benchmark; not provider latency or Railway throughput."""
import tempfile,time
from pathlib import Path
from datetime import timedelta
from newsx.core import Store,now,stamp
from newsx.app import Engine
from newsx.marketdata import PROVIDERS,DEFAULT_WATCH
from newsx.multiasset import view
with tempfile.TemporaryDirectory() as d:
    s=Store(str(Path(d)/'benchmark.db'));e=Engine(s);cfg=s.config();ref=now();t=time.perf_counter()
    for i in range(1000):
        e.save_quote(dict(provider='coinbase',symbol='BTC-USD',price=100+i/100,change=3+i/1000,observed=stamp(ref-timedelta(seconds=1000-i)),unit='USD',basis='24h rolling; fetch time only'),cfg)
    elapsed=time.perf_counter()-t
    with s.db() as c:
        n=c.execute('SELECT COUNT(*) FROM market_snapshots').fetchone()[0]
        start=time.perf_counter();rows=view(c,cfg,ref,PROVIDERS,DEFAULT_WATCH);ms=(time.perf_counter()-start)*1000
    print(f'{n} synthetic snapshot writes in {elapsed:.3f}s ({n/elapsed:.1f}/s); {len(rows)} watchlist rows assembled in {ms:.2f} ms. SQLite; no network.')
