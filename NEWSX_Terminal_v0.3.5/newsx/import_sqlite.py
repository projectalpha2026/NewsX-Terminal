"""Offline, one-time import from a stopped NEWSX v0.2.x SQLite database.
Run only against a dedicated empty PostgreSQL database, with NEWSX stopped.
"""
import argparse
import os
from pathlib import Path
import sqlite3
from .postgres import Postgres, migrate

TABLES=('config','sources','stories','calendar','fomc_dates','market','logs','story_links','attempts')
OPTIONAL=('market_quotes','provider_health','market_alerts','editorial_flags','macro_observations','forecasts','fomc_statements','feed_fingerprints','retry_state','calendar_checks','calendar_changes','custom_feeds','diagnostics','auto_drafts','editorial_cache','source_scan_metrics','publisher_metadata','trusted_checks','financial_events','market_snapshots','market_signals','market_sessions','market_cap_observations','editorial_resolutions','editorial_checks','rapid_approvals','rapid_batches','rapid_market_jobs')

def transfer(source, pg):
    path=Path(source).resolve()
    if not path.is_file(): raise ValueError('SQLite source file not found')
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as old:
        old.execute('BEGIN')
        names={r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(TABLES)<=names: raise ValueError('Source is not a complete NEWSX v0.2.x database')
        migrate(pg)
        tables=TABLES+tuple(t for t in OPTIONAL if t in names)
        with pg.db() as c:
            for table in TABLES+OPTIONAL:
                if c.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]:
                    raise ValueError('Destination must be empty; no existing data will be overwritten')
            counts={}
            for table in tables:
                cur=old.execute(f'SELECT * FROM {table}')
                cols=[x[0] for x in cur.description]
                # Column names must exactly match the target schema before constructing SQL.
                expected=[r[0] for r in c.execute('SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=? ORDER BY ordinal_position',(table,))]
                if cols!=expected: raise ValueError('Schema mismatch in '+table)
                sql=f'INSERT INTO {table} ({",".join(cols)}) VALUES ({",".join("?" for _ in cols)})'
                n=0
                while rows:=cur.fetchmany(500):
                    c.executemany(sql,rows); n+=len(rows)
                counts[table]=n
            for table in ('stories','logs','attempts','market_alerts'):
                # ALTER SEQUENCE RESTART is transactional; identity names are schema-generated.
                nxt=c.execute(f'SELECT COALESCE(MAX(id),0)+1 FROM {table}').fetchone()[0]
                c.execute(f'ALTER TABLE {table} ALTER COLUMN id RESTART WITH {int(nxt)}')
            c.execute("UPDATE stories SET status='unknown',reason='Imported interrupted send; reconcile manually' WHERE status='sending'")
            c.execute("UPDATE attempts SET result='unknown' WHERE result='sending'")
        return counts

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source'); parser.add_argument('--confirm-empty-target',action='store_true',required=True)
    args=parser.parse_args()
    if not os.environ.get('DATABASE_URL'): parser.error('DATABASE_URL is required')
    try:
        with Postgres(os.environ['DATABASE_URL']) as pg: counts=transfer(args.source,pg)
    except Exception as exc:
        raise SystemExit('Import refused or rolled back: '+type(exc).__name__+('. Check source schema, empty destination, and connection.')) from None
    print('Imported:',counts)
if __name__=='__main__':main()
