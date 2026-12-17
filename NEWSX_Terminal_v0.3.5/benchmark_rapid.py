"""Offline end-to-end fixtures: no authenticated calls, no real X posts."""
import tempfile,time
from pathlib import Path
from unittest.mock import patch,Mock
from newsx.core import Store,now,stamp
from newsx.app import Engine
from newsx import app
with tempfile.TemporaryDirectory() as d:
    s=Store(str(Path(d)/'db'));s.set('importance',50);s.set('source_publication',{'finnhub_news':True});s.set('trusted_publisher_rights',{'Reuters':True});s.set('auto_ai_drafts',False);s.set('market_auto_publish',True);s.set('market_publish_rights',{'coinbase':True})
    e=Engine(s); t=time.perf_counter(); i=s.add('finnhub_news',dict(title='German manufacturers brace for rising energy costs',summary='',publisher='Reuters',url='https://www.reuters.com/business/fixture',published=stamp())); e.trusted_approval();e.save_quote(dict(provider='coinbase',symbol='BTC-USD',price=100,change=4.3,observed=stamp(),unit='USD',basis='24h rolling; fetch time only'),s.config());e.armed=True
    with patch.object(app,'credentials',return_value=('a','b','c','d')),patch.object(app.requests,'post',side_effect=[Mock(status_code=201,json=lambda:{'data':{'id':'123'}}),Mock(status_code=201,json=lambda:{'data':{'id':'124'}})]) as post:
        e.auto();assert post.call_count==2
    with s.db() as c: assert c.execute("SELECT COUNT(*) FROM stories WHERE status='published'").fetchone()[0]==2
    print(f'Offline direct pipeline: one synthetic news story and one synthetic market observation ingested, approved and mock-confirmed in {time.perf_counter()-t:.3f}s. Excludes scheduler, network, AI and real provider calls.')
