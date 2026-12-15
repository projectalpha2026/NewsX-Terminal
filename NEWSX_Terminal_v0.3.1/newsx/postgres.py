"""PostgreSQL backend: bounded transaction pool plus dedicated advisory-lock session.
The pool may recover individual connections, but the publishing lease never reconnects automatically.
"""
from contextlib import contextmanager
from pathlib import Path
from threading import RLock, local

LOCK_ID = 0x4E45575358

class Row(dict):
    def __getitem__(self, key):
        if isinstance(key, int): return tuple(self.values())[key]
        return super().__getitem__(key)

def row_factory(cursor):
    names = [col.name for col in cursor.description] if cursor.description else []
    return lambda values: Row(zip(names, values))

class Connection:
    def __init__(self, conn): self.conn = conn
    def execute(self, query, params=()):
        # All statements are application-owned SQL; values are bound separately.
        return self.conn.execute(query.replace('?', '%s'), params if params else None)
    def executemany(self, query, params):
        with self.conn.cursor() as cursor:
            cursor.executemany(query.replace('?', '%s'), params)

class Postgres:
    def __init__(self, url):
        self.url = url
        self.lock = RLock()
        self.conn = None
        self.pool = None
        self.local = local()
    def __enter__(self):
        import psycopg
        try:
            self.conn = psycopg.connect(self.url, autocommit=True, row_factory=row_factory,
                                        connect_timeout=10, application_name='newsx',
                                        options='-c statement_timeout=30000 -c lock_timeout=10000')
            if not self.conn.execute('SELECT pg_try_advisory_lock(%s)', (LOCK_ID,)).fetchone()[0]:
                raise RuntimeError('Another NEWSX process owns the PostgreSQL database; use one replica')
            from psycopg_pool import ConnectionPool
            self.pool=ConnectionPool(self.url, min_size=1,max_size=5,timeout=10,kwargs={"autocommit":True,"row_factory":row_factory,"connect_timeout":10,"application_name":"newsx-pool","options":"-c statement_timeout=30000 -c lock_timeout=10000"},open=False)
            self.pool.open(wait=True)
            return self
        except Exception:
            if self.pool is not None: self.pool.close()
            if self.conn is not None: self.conn.close()
            raise
    def __exit__(self, *_):
        if self.pool is not None: self.pool.close()
        if self.conn is not None:
            with self.lock: self.conn.close()
    def check_lease(self):
        with self.lock:
            if self.conn is None or self.conn.closed or self.conn.broken:
                raise RuntimeError('PostgreSQL publishing lease unavailable; restart required')
            return self.conn.execute('SELECT current_schema()').fetchone()[0]
    @contextmanager
    def db(self):
        active=getattr(self.local,'conn',None)
        if active is not None:
            with active.transaction(): yield Connection(active)
            return
        schema=self.check_lease()
        from psycopg import sql
        with self.pool.connection() as conn:
            self.local.conn=conn
            try:
                with conn.transaction():
                    conn.execute(sql.SQL('SET LOCAL search_path TO {}').format(sql.Identifier(schema)))
                    yield Connection(conn)
            finally: self.local.conn=None

def migrate(pg):
    with pg.db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS newsx_schema(version INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)')
        version=c.execute('SELECT COALESCE(MAX(version),0) FROM newsx_schema').fetchone()[0]
        if version>10: raise RuntimeError('Database schema is newer than this NEWSX build')
        if version<1:
            sql=(Path(__file__).parent/'migrations'/'001_initial.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)
        if version<2:
            sql=(Path(__file__).parent/'migrations'/'002_market_intelligence.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)

        if version<3:
            sql=(Path(__file__).parent/'migrations'/'003_autonomy.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)

        if version<4:
            sql=(Path(__file__).parent/'migrations'/'004_oauth_publishing.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)

        if version<5:
            sql=(Path(__file__).parent/'migrations'/'005_weekly.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)

        if version<6:
            sql=(Path(__file__).parent/'migrations'/'006_intelligence.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)

        if version<7:
            sql=(Path(__file__).parent/'migrations'/'007_editorial.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)

        if version<8:
            sql=(Path(__file__).parent/'migrations'/'008_freshness.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)

        if version<9:
            sql=(Path(__file__).parent/'migrations'/'009_trusted.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)

        if version<10:
            sql=(Path(__file__).parent/'migrations'/'010_financial.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)

        if version<11:
            sql=(Path(__file__).parent/'migrations'/'011_multiasset.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)
