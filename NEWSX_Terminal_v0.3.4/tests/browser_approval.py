"""Mocked Chromium regression: live publishing toggle and approval diagnostics."""
import asyncio, os, re, shutil, sys
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from newsx.core import DEFAULTS

async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page=await browser.new_page(); errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
        state=dict(config=DEFAULTS,counts={'ready':2,'review':5},detected_today=7,today=0,cost=0,armed=False,running=True,credentials=False,database='PostgreSQL',hosted=True,ollama_configured=False,sources=[],source_meta=[],calendar=[],fomc_dates=[],markets=[],logs=[],quotes=[],alerts=[],provider_meta=[],provider_health=[],credential_fields={},approval_batch={'at':'2026-12-17T00:00:00Z','checked':3,'approved':2,'held':{'Source publication rights not authorized':1}})
        await page.set_content(re.sub(r'<link[^>]+>|<script[^>]+></script>','',(ROOT/'newsx/static/index.html').read_text()))
        await page.add_style_tag(content=(ROOT/'newsx/static/style.css').read_text())
        await page.evaluate('''state=>{window.fixtureState=state;window.arms=[];window.prompt=()=>"ENABLE LIVE";window.fetch=async(path,opts)=>{let value={};if(path==='/api/session')value={csrf:'test'};else if(path==='/api/state')value=window.fixtureState;else if(path.startsWith('/api/stories'))value=[];else if(path==='/api/arm'){const body=JSON.parse(opts.body);window.arms.push(body);window.fixtureState.armed=body.enabled;value={armed:body.enabled}}return {ok:true,json:async()=>value}}}''',state)
        await page.add_script_tag(content=(ROOT/'newsx/static/app.js').read_text())
        await page.get_by_text('Ready queue',exact=True).wait_for();await page.get_by_text('Source publication rights not authorized',exact=True).wait_for()
        await page.get_by_role('button',name='Settings',exact=True).click();await page.get_by_role('button',name='Enable live publishing',exact=True).click()
        await page.get_by_role('button',name='Disarm live publishing',exact=True).wait_for();assert 'LIVE ARMED' in await page.locator('#status').inner_text()
        await page.get_by_role('button',name='Disarm live publishing',exact=True).click();await page.get_by_role('button',name='Enable live publishing',exact=True).wait_for();assert 'DISARMED' in await page.locator('#status').inner_text()
        assert await page.evaluate('window.arms')==[{'enabled':True,'confirm':'ENABLE LIVE'},{'enabled':False}]
        assert not errors,errors
        await browser.close();print('PASS: queue counts, batch hold reasons, confirmed arm/disarm button and top status.')
if __name__=='__main__':asyncio.run(main())
