"""Chromium fixture: focused/expanded profile, opt-in market rights and rolling counters."""
import asyncio,os,re,shutil,sys
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from newsx.core import DEFAULTS

async def main():
    state=dict(config=DEFAULTS,counts={'review':240},detected_today=0,today=0,cost=0,armed=True,running=True,credentials=False,database='PostgreSQL',hosted=True,ollama_configured=False,sources=[dict(id='un',enabled=1,last='2026-12-17T10:00:00Z',error='Old error'),dict(id='finnhub_news',enabled=1,last='2026-12-17T10:00:00Z',error=None)],source_meta=[dict(id='un',name='UN News',category='Global',provenance='un'),dict(id='finnhub_news',name='Finnhub market news',category='Markets',provenance=None)],calendar=[],fomc_dates=[],markets=[],logs=[],quotes=[],alerts=[],provider_meta=[],provider_health=[],credential_fields={},rapid_stats={'fresh_total':7,'active_review':3,'expired_review':237,'news_ready':1,'market_ready':1,'auto_approved_today':2,'detected_today':0,'detected_24h':12,'published_24h':7,'published_total':10,'avg_approval_seconds':2,'approval_latency_samples':2,'review_by_source':{'finnhub_news':3},'review_reasons':{'Source publication rights not authorized':3}})
    async with async_playwright() as p:
        browser=await p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=await browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        await page.set_content(re.sub(r'<link[^>]+>|<script[^>]+></script>','',(ROOT/'newsx/static/index.html').read_text()));await page.add_style_tag(content=(ROOT/'newsx/static/style.css').read_text())
        await page.evaluate('''state=>{window.fixtureState=state;window.settingsCalls=[];window.confirm=()=>true;window.fetch=async(path,opts)=>{let value={};if(path==='/api/session')value={csrf:'test'};else if(path==='/api/state')value=state;else if(path.startsWith('/api/stories'))value=[];else if(path==='/api/settings'){const body=JSON.parse(opts.body);settingsCalls.push(body);Object.assign(state.config,body);state.armed=false;value={ok:true}}return {ok:true,json:async()=>value}}}''',state)
        await page.add_script_tag(content=(ROOT/'newsx/static/app.js').read_text())
        for text in ['News ready','Market ready','Expired review','Detected last 24h','Published last 24h','Fresh REVIEW by source']:await page.get_by_text(text,exact=True).wait_for()
        assert await page.get_by_text('237',exact=True).count()==1
        await page.get_by_role('button',name='Sources',exact=True).click();await page.get_by_text('Rapid publishing controls',exact=True).wait_for();await page.get_by_text('Optional · paused by profile',exact=True).wait_for()
        await page.get_by_role('button',name='Use expanded news sources',exact=True).click();await page.get_by_role('button',name='Use focused news sources',exact=True).wait_for()
        assert 'DISARMED' in await page.locator('#status').inner_text()
        await page.get_by_role('button',name='coinbase: Monitor only',exact=True).click();await page.get_by_role('button',name='coinbase: Market rights enabled',exact=True).wait_for()
        await page.get_by_role('button',name='Enable market publishing',exact=True).click();await page.get_by_role('button',name='Disable market publishing',exact=True).wait_for()
        assert await page.evaluate('settingsCalls')==[{'news_source_profile':'all'},{'market_publish_rights':{'coinbase':True}},{'market_auto_publish':True}]
        assert not errors,errors
        await browser.close();print('PASS: rolling counters, fresh/expired review split, source profile, market rights and disarm on settings.')
if __name__=='__main__':asyncio.run(main())
