"""Single-process Linux server entry point; never arms publishing on startup."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from contextlib import contextmanager


def settings(env):
    password = env.get('NEWSX_PASSWORD', '')
    if not 16 <= len(password) <= 256 or password.startswith('REPLACE_'):
        raise ValueError('Set NEWSX_PASSWORD to a unique random password of 16–256 characters')
    raw = env.get('NEWSX_PUBLIC_ORIGIN') or ('https://' + env['RAILWAY_PUBLIC_DOMAIN'] if env.get('RAILWAY_PUBLIC_DOMAIN') else '')
    u = urlsplit(raw)
    if u.scheme != 'https' or not re.fullmatch(r'[a-z0-9][a-z0-9.-]*\.[a-z]{2,}', u.netloc) or u.path or u.query or u.fragment:
        raise ValueError('Set NEWSX_PUBLIC_ORIGIN to the exact HTTPS origin, no trailing slash')
    data = Path(env.get('NEWSX_DATA', '/tmp/newsx'))
    if not data.is_absolute():
        raise ValueError('NEWSX_DATA must be an absolute path')
    url = env.get('DATABASE_URL','')
    if not url or urlsplit(url).scheme not in ('postgres','postgresql') or not urlsplit(url).hostname:
        raise ValueError('Set DATABASE_URL to the PostgreSQL service connection URL; no SQLite fallback on server')
    port = int(env.get('PORT', '8080'))
    if not 1 <= port <= 65535:
        raise ValueError('PORT must be between 1 and 65535')
    ollama = env.get('NEWSX_OLLAMA_URL', '')
    if ollama:
        o = urlsplit(ollama)
        if (o.scheme != 'http' or not o.hostname or not (o.hostname in ('127.0.0.1','localhost') or o.hostname.endswith('.railway.internal')) or o.username or o.password or o.path or o.query or o.fragment or o.port is None):
            raise ValueError('NEWSX_OLLAMA_URL must be a loopback or private Railway HTTP host with explicit port')
    return password, raw, data, port, ollama, url


@contextmanager
def exclusive_worker(data):
    # flock is held for the life of the process, including graceful shutdown.
    import fcntl
    data.mkdir(parents=True, exist_ok=True)
    with (data / '.newsx.lock').open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another NEWSX process owns this volume; use one replica') from None
        yield


def main():
    try:
        password, origin, data, port, ollama, url = settings(os.environ)
        os.environ['NEWSX_DATA'] = str(data)
        from .postgres import Postgres
        with Postgres(url) as pg:
            import uvicorn
            from . import app as web
            web.HOSTED_ORIGIN = origin
            web.OLLAMA_URL = ollama
            web.setup(password,postgres=pg)
            print('NEWSX server initialized; publishing disarmed', flush=True)
            uvicorn.run(web.app, host='0.0.0.0', port=port, workers=1, proxy_headers=False,
                        access_log=False, timeout_graceful_shutdown=30)
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        raise SystemExit("NEWSX startup failed: " + type(exc).__name__ + "; check database connectivity and configuration") from None

if __name__ == '__main__':
    main()
