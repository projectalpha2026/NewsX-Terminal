"""PostgreSQL backend. One locked database session owns all transactions.
No automatic reconnect: losing the session loses the publishing lease.
"""
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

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
    def __enter__(self):
        import psycopg
        try:
            self.conn = psycopg.connect(self.url, autocommit=True, row_factory=row_factory,
                                        connect_timeout=10, application_name='newsx',
                                        options='-c statement_timeout=30000 -c lock_timeout=10000')
            if not self.conn.execute('SELECT pg_try_advisory_lock(%s)', (LOCK_ID,)).fetchone()[0]:
                raise RuntimeError('Another NEWSX process owns the PostgreSQL database; use one replica')
            return self
        except Exception:
            if self.conn is not None: self.conn.close()
            raise
    def __exit__(self, *_):
        if self.conn is not None:
            with self.lock: self.conn.close()
    @contextmanager
    def db(self):
        with self.lock:
            if self.conn is None or self.conn.closed or self.conn.broken:
                raise RuntimeError('PostgreSQL session unavailable; restart required, no automatic reconnect')
            # Nested calls use savepoints; other threads cannot interleave transactions.
            with self.conn.transaction():
                yield Connection(self.conn)

def migrate(pg):
    with pg.db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS newsx_schema(version INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)')
        version=c.execute('SELECT COALESCE(MAX(version),0) FROM newsx_schema').fetchone()[0]
        if version>1: raise RuntimeError('Database schema is newer than this NEWSX build')
        if version<1:
            sql=(Path(__file__).parent/'migrations'/'001_initial.sql').read_text(encoding='utf-8')
            for statement in sql.split(';'):
                if statement.strip(): c.execute(statement)
