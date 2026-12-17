"""Offline synthetic calendar benchmark; no provider calls."""
from newsx import financial
from newsx.core import Store,now
from pathlib import Path
import tempfile,time
with tempfile.TemporaryDirectory() as d:
    s=Store(str(Path(d)/'bench.db'));s.set('financial_collection_authorized',True)
    records={'earningsCalendar':[{'date':'2026-12-15','symbol':'TEST'+str(i),'epsActual':1.25,'epsEstimate':1.0,'year':2026,'quarter':4} for i in range(1000)]}
    t=time.perf_counter(); rows=financial.rows_for('earnings',records)
    with s.db() as c:financial.save(c,'earnings',rows,now())
    elapsed=time.perf_counter()-t
    print(f'Synthetic calendar: parsed and persisted {len(rows)} events in {elapsed:.4f}s ({len(rows)/elapsed:.1f}/s), SQLite; no network.')
