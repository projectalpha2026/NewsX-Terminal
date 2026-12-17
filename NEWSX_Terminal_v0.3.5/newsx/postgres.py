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
        # Psycopg parses literal percent signs whenever parameters are supplied.
        # Escape SQL wildcards/modulo first, then translate our qmark placeholders.
        return self.conn.execute(query.replace('%', '%%').replace('?', '%s') if params else query, params if params else None)
    def executemany(self, query, params):
        with self.conn.cursor() as cursor:
            cursor.executemany(query.replace('%', '%%').replace('?', '%s'), params)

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

def migration_files(directory=None):
    """Discover the supported schema from bundled, contiguous numbered migrations."""
    import re
    root=Path(directory) if directory is not None else Path(__file__).parent/'migrations'
    files=sorted(root.glob('*.sql'))
    versions=[]
    for file in files:
        match=re.fullmatch(r'(\d{3})_[a-z0-9_]+\.sql',file.name)
        if not match:raise RuntimeError('Invalid migration filename')
        version=int(match[1]); text=file.read_text(encoding='utf-8')
        declared=re.findall(r'INSERT INTO newsx_schema\(version\) VALUES \((\d+)\)',text,re.I)
        if declared!=[str(version)]:raise RuntimeError('Migration version declaration mismatch')
        versions.append((version,text))
    if not versions or [v for v,_ in versions]!=list(range(1,len(versions)+1)):
        raise RuntimeError('Migration sequence has gaps or duplicate versions')
    return versions


def migrate(pg):
    migrations=migration_files()
    with pg.db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS newsx_schema(version INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)')
        applied=[r[0] for r in c.execute('SELECT version FROM newsx_schema ORDER BY version')]
        version=applied[-1] if applied else 0
        if version>migrations[-1][0]:raise RuntimeError('Database schema is newer than this NEWSX build')
        if applied!=list(range(1,version+1)):raise RuntimeError('Database migration ledger has gaps; inspect before starting')
        for number,sql in migrations:
            if number>version:
                for statement in sql.split(';'):
                    if statement.strip():c.execute(statement)
