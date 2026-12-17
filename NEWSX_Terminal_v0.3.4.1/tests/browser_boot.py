"""Offline Chromium boot tests. Run python tests/browser_boot.py (Playwright required)."""
import asyncio, os, re, shutil, sys
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from newsx.core import DEFAULTS
STATE=dict(config=DEFAULTS,counts={},detected_today=0,today=0,cost=0,armed=False,running=True,credentials=False,database='PostgreSQL',hosted=True,ollama_configured=False,sources=[],source_meta=[],calendar=[],fomc_dates=[],markets=[],logs=[],quotes=[],alerts=[],provider_meta=[],provider_health=[],credential_fields={})
STORY=dict(id=1,headline='JUST IN: Boot fixture',title='Boot fixture',status='review',source='test',reason='fixture',published='2026-12-13T00:00:00Z',category='Global',score=80)
MOCK='''({state,story,mode})=>{window.fixture={state,story,mode,calls:[],release:null};const f=window.fixture;window.fetch=async(path,opts)=>{f.calls.push([path,opts.method||'GET']);const ok=(v)=>({ok:true,status:200,json:async()=>v});const err=(status,detail)=>({ok:false,status,json:async()=>({detail})});const gate=()=>new Promise((resolve,reject)=>{f.release=resolve;opts.signal?.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError')),{once:true})});if(path==='/api/session'){if(f.mode==='login')return err(401,'Authentication required');if(f.mode==='sessionfail')return err(503,'offline');return ok({csrf:'fixture'})}if(path==='/api/login'){f.mode='slow';return ok({csrf:'fixture'})}if(path==='/api/state'){if(f.mode==='statefail')return err(503,'offline');if(f.mode==='slow'||f.mode==='timeout'){await gate();}return ok(f.state)}if(path.startsWith('/api/stories')){if(f.mode==='slownews'||f.mode==='navslow')await gate();if(f.mode==='newsfail')return err(503,'offline');return ok([f.story])}return ok({})}}'''
async def new(browser,mode,reduced=False):
    page=await browser.new_page(reduced_motion='reduce' if reduced else 'no-preference');errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    html=re.sub(r'<link[^>]+>|<script[^>]+></script>','',(ROOT/'newsx/static/index.html').read_text())
    await page.set_content(html);await page.add_style_tag(content=(ROOT/'newsx/static/style.css').read_text());await page.evaluate(MOCK,dict(state=STATE,story=STORY,mode=mode));await page.add_script_tag(content=(ROOT/'newsx/static/app.js').read_text());return page,errors
async def progress(page,value):
    await page.wait_for_function('(p)=>document.querySelector("#bootProgress").value===p',arg=value)
async def finished(page):
    await page.locator('#boot').wait_for(state='hidden');assert await page.locator('#app').is_visible();assert not await page.locator('#app').evaluate('(e)=>e.inert');assert await page.locator('#bootProgress').evaluate('(e)=>e.value')==100
async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page,errors=await new(browser,'slow');await progress(page,20);assert await page.locator('#boot').is_visible();assert not await page.locator('#login').is_visible();await page.evaluate("fixture.mode='slownews';fixture.release()")
        await progress(page,70);assert await page.locator('#app').evaluate('(e)=>e.inert');await page.wait_for_function("fixture.calls.some(c=>c[0].startsWith('/api/stories'))");await page.evaluate("fixture.mode='ok';fixture.release()")
        await finished(page);await page.get_by_text('JUST IN: Boot fixture',exact=True).wait_for();assert all(x[1]=='GET' for x in await page.evaluate('fixture.calls'))
        # Silent refresh never reopens boot; navigation uses only the small wordmark.
        await page.evaluate("fixture.mode='slow';void refresh(true)");await page.wait_for_timeout(100);assert not await page.locator('#boot').is_visible();assert not await page.locator('#navLoader').is_visible();await page.evaluate("fixture.mode='ok';fixture.release()")
        await page.wait_for_function('!busy');await page.evaluate("fixture.mode='navslow'");await page.get_by_role('button',name='Live News',exact=True).click();await page.locator('#navLoader').wait_for(state='visible');assert not await page.locator('#boot').is_visible();await page.evaluate("fixture.mode='ok';fixture.release()")
        await page.locator('#navLoader').wait_for(state='hidden');assert not errors,errors;await page.close()
        page,errors=await new(browser,'login');await page.locator('#login').wait_for(state='visible');assert not await page.locator('#boot').is_visible();await page.locator('#password').fill('fixture-password');await page.get_by_role('button',name='Unlock terminal').click();await progress(page,20);await page.evaluate("fixture.mode='ok';fixture.release()")
        await finished(page);assert await page.locator('#password').input_value()=='';assert not errors;await page.close()
        for mode in ['sessionfail','statefail']:
            page,errors=await new(browser,mode);await page.get_by_role('button',name='Retry connection').wait_for();assert not await page.locator('#app').is_visible();assert await page.locator('#bootProgress').evaluate('(e)=>e.value')<100;await page.evaluate("fixture.mode='ok'");await page.get_by_role('button',name='Retry connection').click();await finished(page);assert not errors;await page.close()
        page,errors=await new(browser,'newsfail',True);await finished(page);await page.get_by_text('Latest news unavailable. Retrying during automatic refresh.',exact=True).wait_for();assert await page.locator('.boot-fuel').evaluate('(e)=>getComputedStyle(e).animationName')=='none';await page.evaluate("fixture.mode='ok';void refresh(true)");await page.get_by_text('JUST IN: Boot fixture',exact=True).wait_for();assert not errors;await page.close()
        # Real 10-second request deadline (mock responds to the actual AbortSignal).
        page,errors=await new(browser,'timeout');await page.get_by_role('button',name='Retry connection').wait_for(timeout=13000);assert not await page.locator('#app').is_visible();await page.evaluate("fixture.mode='ok'");await page.get_by_role('button',name='Retry connection').click();await finished(page);assert not errors;await page.close()
        await browser.close()
        print('PASS: startup milestones, login, retry, 10s read timeout, degraded news panel, reduced motion, quiet refresh, navigation loader, no startup mutations.')
if __name__=='__main__':asyncio.run(main())
