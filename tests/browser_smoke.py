"""Optional deterministic Chromium smoke test (Playwright + Chromium required).
Mocks HTTP responses to reproduce slow/failing API calls, not real market data.
Run: python tests/browser_smoke.py
"""
import asyncio, json, os, shutil
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
async def main():
    async with async_playwright() as p:
        executable=os.getenv('CHROMIUM_PATH') or shutil.which('chromium')
        browser=await p.chromium.launch(executable_path=executable,headless=True,args=['--no-sandbox'])
        page=await browser.new_page(); errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        import sys;sys.path.insert(0,str(ROOT));from newsx.core import DEFAULTS
        state=dict(config=DEFAULTS,counts={},detected_today=1,today=0,cost=0,armed=False,running=True,credentials=False,database='PostgreSQL',hosted=True,ollama_configured=False,sources=[],source_meta=[],calendar=[],fomc_dates=[],markets=[],logs=[],quotes=[],alerts=[],provider_meta=[],provider_health=[],credential_fields={})
        story=dict(id=1,headline='JUST IN: Test fixture',title='Test fixture',status='review',source='test',reason='fixture',published='2026-12-13T00:00:00Z',category='Global',score=80)
        delay=0; fail=False; count=0
        # No network: inject deterministic fetch into a real Chromium document.
        html=(ROOT/'newsx/static/index.html').read_text()
        import re
        html=re.sub(r'<link[^>]+>|<script[^>]+></script>','',html)
        await page.set_content(html)
        await page.add_style_tag(content=(ROOT/'newsx/static/style.css').read_text())
        await page.evaluate("""({state,story})=>{window.fixtureState=state;window.fixtureStory=story;window.delay=0;window.fail=false;window.fetch=async(path)=>{let value={};if(path==='/api/session')value={csrf:'test'};else if(path==='/api/state')value=window.fixtureState;else if(path.startsWith('/api/stories')){await new Promise(r=>setTimeout(r,window.delay));if(window.fail)return {ok:false,json:async()=>({detail:'Temporary failure'})};value=[window.fixtureStory]}return {ok:true,json:async()=>value}}}""",{'state':state,'story':story})
        await page.add_script_tag(content=(ROOT/'newsx/static/app.js').read_text())
        await page.get_by_text('JUST IN: Test fixture',exact=True).wait_for()
        await page.evaluate("window.delay=1500")
        # Directly trigger the same background refresh function; it must not empty the UI.
        await page.evaluate('void refresh()');await page.wait_for_timeout(200)
        assert await page.get_by_text('JUST IN: Test fixture',exact=True).is_visible()
        await page.wait_for_timeout(1700);assert await page.get_by_text('JUST IN: Test fixture',exact=True).is_visible()
        await page.evaluate("window.fail=true;window.delay=300");await page.evaluate('void refresh()');await page.wait_for_timeout(600)
        assert await page.get_by_text('JUST IN: Test fixture',exact=True).is_visible();assert await page.get_by_text('Temporary failure',exact=True).is_visible()
        await page.evaluate("window.fail=false;window.delay=0");await page.get_by_role('button',name='Sources',exact=True).click();await page.get_by_text('Traditional markets and official observations').wait_for()
        await page.get_by_role('button',name='Settings',exact=True).click();await page.get_by_text('Test X authentication (may incur read charge)').wait_for()
        await page.evaluate("window.fixtureState.x_account={mode:'oauth2',ready:true,username:'testnews',name:'Test News',uid:'100',status:'connected',expires:1900000000,scopes:['tweet.write'],fields:{X_CLIENT_ID:true}}")
        await page.evaluate('void refresh(true)');await page.get_by_text('@testnews · Test News · ID 100',exact=True).wait_for();await page.get_by_role('button',name='Connect / reconnect X').wait_for()
        await page.evaluate(r"""() => {window.fixtureState.weekly_jobs=[{job:'events:2026-12-13',kind:'events',due:'2026-12-13T04:00:00Z',status:'ready',reason:'fixture'}];window.fixtureState.weekly_schedule=[{kind:'events',due:'2026-12-13T04:00:00Z'}];const old=window.fetch;window.fetch=async(path,opts)=>{if(path.startsWith('/api/weekly/'))return {ok:true,json:async()=>({kind:'events',due:'2026-12-13T04:00:00Z',status:'ready',reason:'fixture',body:'Key Events This Week:\n\n1. CPI - Monday\n\nWe have another eventful week ahead.',parts:'[]',evidence:'{}',attempts:[]})};return old(path,opts)}}""" )
        await page.get_by_role('button',name='Posts',exact=True).click();await page.get_by_text('Scheduled weekly content',exact=True).wait_for()
        await page.get_by_role('button',name='Preview / history').click();await page.locator('#editor textarea').wait_for();assert 'Key Events This Week:' in await page.locator('#editor textarea').input_value();await page.get_by_role('button',name='Close',exact=True).click()
        assert not errors,errors
        print('PASS: Chromium retained content during slow response and HTTP 503; Sources, Settings and weekly Posts preview rendered.')
        await browser.close()
if __name__=='__main__':asyncio.run(main())
