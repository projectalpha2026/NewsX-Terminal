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
        story=dict(id=1,headline='JUST IN: Test fixture, Reuters reports.',display_headline='JUST IN: Test fixture',publisher='Reuters',title='Test fixture',status='review',source='test',reason='fixture',published='2026-12-13T00:00:00Z',category='Global',score=80)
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
        assert 'V0.2.' not in await page.locator('aside').inner_text()
        assert not await page.get_by_text('JUST IN: Test fixture, Reuters reports.',exact=True).count()
        assert await page.locator('.tag').first.evaluate('(e)=>getComputedStyle(e).whiteSpace')=='nowrap'
        assert 'radial-gradient' in await page.locator('body').evaluate('(e)=>getComputedStyle(e).backgroundImage')
        await page.get_by_role('button',name='Live News',exact=True).click();await page.locator('select').first.select_option('breaking');await page.get_by_role('button',name='Overview',exact=True).click()
        await page.get_by_text('JUST IN: Test fixture',exact=True).wait_for()
        await page.evaluate("window.delay=1500")
        # Directly trigger the same background refresh function; it must not empty the UI.
        await page.evaluate('void refresh()');await page.wait_for_timeout(200)
        assert await page.get_by_text('JUST IN: Test fixture',exact=True).is_visible()
        await page.wait_for_timeout(1700);assert await page.get_by_text('JUST IN: Test fixture',exact=True).is_visible()
        await page.evaluate("window.fail=true;window.delay=300");await page.evaluate('void refresh()');await page.wait_for_timeout(600)
        assert await page.get_by_text('JUST IN: Test fixture',exact=True).is_visible();assert await page.locator('#actionFeedback').is_visible()
        await page.evaluate("window.fail=false;window.delay=0");await page.get_by_role('button',name='Sources',exact=True).click();await page.get_by_text('Traditional markets and official observations').wait_for()
        await page.get_by_role('button',name='Settings',exact=True).click();await page.get_by_text('Test X authentication (may incur read charge)').wait_for();await page.get_by_text('Trusted single-source approval',exact=True).wait_for();await page.get_by_text('Automatic editorial approval',exact=True).wait_for()
        await page.evaluate(r"""() => {const old=window.fetch;window.saveCount=0;window.saveFail=false;window.fetch=async(path,opts)=>{if(path==='/api/settings'){window.saveCount++;await new Promise(r=>setTimeout(r,350));if(window.saveFail)return {ok:false,json:async()=>({detail:'Invalid setting: budget'})};Object.assign(window.fixtureState.config,JSON.parse(opts.body));return {ok:true,json:async()=>({ok:true})}};return old(path,opts)}}""")
        await page.get_by_role('button',name='Save configuration').click();await page.locator('#actionFeedback').get_by_text('Save settings…',exact=True).wait_for();assert await page.get_by_role('button',name='Save configuration …').is_disabled();await page.locator('#actionFeedback').get_by_text('Settings saved. Live publishing disarmed.',exact=True).wait_for();assert await page.evaluate('window.saveCount')==1
        await page.evaluate('window.saveFail=true');await page.get_by_role('button',name='Save configuration').click();await page.locator('#actionFeedback').get_by_text('Invalid setting: budget',exact=True).wait_for();assert await page.locator('#actionFeedback').get_attribute('data-kind')=='error'
        await page.evaluate('window.saveFail=false')
        await page.evaluate("window.fixtureState.x_account={mode:'oauth2',ready:true,username:'testnews',name:'Test News',uid:'100',status:'connected',expires:1900000000,scopes:['tweet.write'],fields:{X_CLIENT_ID:true}}")
        await page.evaluate('void refresh(true)');await page.get_by_text('@testnews · Test News · ID 100',exact=True).wait_for();await page.get_by_role('button',name='Connect / reconnect X').wait_for()
        await page.evaluate(r"""() => {window.fixtureState.weekly_jobs=[{job:'events:2026-12-13',kind:'events',due:'2026-12-13T04:00:00Z',status:'ready',reason:'fixture'}];window.fixtureState.weekly_schedule=[{kind:'events',due:'2026-12-13T04:00:00Z'}];const old=window.fetch;window.fetch=async(path,opts)=>{if(path.startsWith('/api/weekly/'))return {ok:true,json:async()=>({kind:'events',due:'2026-12-13T04:00:00Z',status:'ready',reason:'fixture',body:'Key Events This Week:\n\n1. CPI - Monday\n\nWe have another eventful week ahead.',parts:'[]',evidence:'{}',attempts:[]})};return old(path,opts)}}""" )
        await page.get_by_role('button',name='Posts',exact=True).click();await page.get_by_text('Scheduled weekly content',exact=True).wait_for()
        await page.get_by_role('button',name='Preview / history').click();await page.locator('#editor textarea').wait_for();assert 'Key Events This Week:' in await page.locator('#editor textarea').input_value();await page.get_by_role('button',name='Close',exact=True).click()
        await page.evaluate("window.fixtureState.calendar_advanced=[{source:'Census',title:'Retail sales fixture',time:'2099-01-01',impact:'High'}];window.fixtureState.calendar_checks=[];window.fixtureState.calendar_changes=[]")
        await page.evaluate('void refresh(true)');await page.get_by_role('button',name='Calendar',exact=True).click();await page.get_by_text('Calendar source checks',exact=True).wait_for();await page.locator('select').first.select_option('All');await page.get_by_text('Retail sales fixture',exact=True).wait_for()
        await page.evaluate("window.fixtureState.financial_events=[{kind:'earnings',title:'TEST earnings',time:'2099-01-01',country:'US',source:'Finnhub earnings',actual:1.25,forecast:1,eps_surprise:{difference:.25,percent:25},data_status:'Provider snapshot; not live'}];window.fixtureState.ai_model_names={openai:'fixture-model'}")
        await page.evaluate('void refresh(true)');await page.get_by_role('button',name='Earnings',exact=True).click();await page.get_by_text('TEST earnings',exact=True).wait_for();await page.get_by_text('0.25 (25%)',exact=True).wait_for()
        await page.get_by_placeholder('Search event or symbol').fill('not present');await page.get_by_placeholder('Search event or symbol').press('Tab');await page.get_by_text('No matching records. Check authorization, source status and filters.').wait_for()
        await page.get_by_role('button',name='Settings',exact=True).click();await page.get_by_text('Configured model: fixture-model',exact=True).wait_for();assert not await page.get_by_text('Ollama model',exact=True).is_visible()
        await page.get_by_role('button',name='Sources',exact=True).click();await page.get_by_role('button',name='Test All Connections',exact=True).wait_for();await page.get_by_role('button',name='Add custom feed',exact=True).wait_for();await page.get_by_role('button',name='Reuters: Review only',exact=True).wait_for()
        await page.evaluate("""()=>{window.fixtureState.multiasset_quotes=[{provider:'finnhub',symbol:'NVDA',name:'Nvidia',group:'Stocks',price:100,change:5,unit:'USD',basis:'previous close',observed:'2026-12-16T00:00:00Z',fetched:'2026-12-16T00:00:01Z',quality:'Recent timestamp · latency unverified',session:'Open (provider)',priority:76},{provider:'twelve',symbol:'XAU/USD',name:'Gold',group:'Commodities',price:null,change:null,unit:'',basis:'',quality:'Unavailable',session:'Not confirmed',priority:60}];window.fixtureState.market_signals=[];const oldMarketFetch=window.fetch;window.fetch=async(path,opts)=>{if(path.startsWith('/api/market/history'))return {ok:true,json:async()=>[{observed:'2026-12-16T00:00:00Z',price:100,change:5,unit:'USD',basis:'previous close'}]};if(path.endsWith('/blockers'))return {ok:true,json:async()=>({blockers:['Live publishing disarmed'],note:'Fixture diagnostic'})};if(path.endsWith('/related'))return {ok:true,json:async()=>[]};return oldMarketFetch(path,opts)}}""")
        await page.evaluate('void refresh(true)');await page.get_by_text('Nvidia · NVDA',exact=True).wait_for();await page.get_by_text('Gold · XAU/USD',exact=True).wait_for()
        await page.get_by_role('button',name='Stocks',exact=True).click();await page.get_by_text('Nvidia · NVDA',exact=True).wait_for();assert not await page.get_by_text('Gold · XAU/USD',exact=True).count()
        await page.get_by_role('button',name='History',exact=True).click();await page.get_by_text('NVDA · snapshot history',exact=True).wait_for();await page.get_by_role('button',name='Close',exact=True).click()
        await page.get_by_role('button',name='All',exact=True).click();await page.get_by_text('Gold · XAU/USD',exact=True).wait_for()
        await page.get_by_role('button',name='Live News',exact=True).click();await page.get_by_role('button',name='Inspect',exact=True).click();await page.get_by_text('Publishing eligibility',exact=True).wait_for();await page.get_by_text('Live publishing disarmed',exact=True).wait_for();await page.get_by_role('button',name='Close',exact=True).click()
        assert not errors,errors
        print('PASS: Chromium retained content during slow response and HTTP 503; Sources, Settings, weekly Posts, multi-asset filters, history and blocker diagnostics rendered.')
        await browser.close()
if __name__=='__main__':asyncio.run(main())
