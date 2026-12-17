"""Synthetic SQLite editorial benchmark; no provider/network requests."""
import tempfile,time
from pathlib import Path
from newsx.core import Store,stamp
from newsx import resolution

def main():
    with tempfile.TemporaryDirectory() as d:
        s=Store(str(Path(d)/'benchmark.db'));at=stamp();n=1000;stories=[];flags=[]
        for i in range(n):
            a,b=i*2+1,i*2+2
            if i%4==0:source='coinbase';t1='BTC-USD falls 3.1% over 24 hours on Coinbase';t2='BTC-USD falls 4.2% over 24 hours on Coinbase'
            else:source='fixture';t1='US CPI inflation rises 3.7% YoY in November 2026';t2='US CPI inflation rises 3.8% YoY in '+('November' if i%4==1 else 'December')+' 2026'
            for id,title in ((a,t1),(b,t2)):stories.append((id,source,title,'https://example.invalid/'+str(id),at,at,'review','Synthetic fixture',90,0))
            flags.append((a,b,'conflict','Synthetic legacy alert',at))
        with s.db() as c:
            c.executemany('INSERT INTO stories(id,source,title,url,published,detected,status,reason,score,approved) VALUES (?,?,?,?,?,?,?,?,?,?)',stories);c.executemany('INSERT INTO editorial_flags VALUES (?,?,?,?,?)',flags)
        total={k:0 for k in ('checked','resolved','archived','held')};start=time.perf_counter()
        for _ in range(5):
            with s.db() as c:
                r=resolution.reconcile(c,at,limit=200)
                for k,v in r.items():total[k]+=v
        seconds=time.perf_counter()-start
        with s.db() as c:
            start=time.perf_counter();page=resolution.alerts(c,'all');page_ms=(time.perf_counter()-start)*1000
            active=c.execute('SELECT COUNT(*) FROM active_editorial_flags').fetchone()[0]
        assert total=={'checked':1000,'resolved':500,'archived':250,'held':250},total
        assert active==250
        print(f'Synthetic SQLite reconciliation: {n} pairs in {seconds:.3f}s ({n/seconds:.1f} pairs/s), {total}')
        print(f'Grouped alert page: {len(page["groups"])} groups in {page_ms:.2f}ms; {active} genuine/ambiguous active alerts retained')
if __name__=='__main__':main()
