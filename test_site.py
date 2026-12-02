from pathlib import Path
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
    page=browser.new_page(viewport={'width':1365,'height':900},accept_downloads=True)
    page.clock.install(time=__import__('datetime').datetime(2026,12,2,11,0))
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.evaluate("Object.defineProperty(window,'localStorage',{value:{data:{},getItem(k){return this.data[k]??null},setItem(k,v){this.data[k]=v},clear(){this.data={}}}})");page.set_content((Path(__file__).parent/'index.html').read_text())
    assert page.locator('.job').count()==4
    page.locator('#q').fill('综合管理'); assert page.locator('.job').count()==1
    page.locator('#q').fill('');page.locator('#province').select_option('福建');assert page.locator('.job').count()==2
    page.locator('#degree').select_option('本科');assert page.locator('.job').count()==0
    page.locator('#reset').click(); assert page.locator('.job').count()==4
    page.locator('.star').first.click(); assert page.locator('#favCount').inner_text()=='1'
    page.locator('#favNav').click();assert page.locator('.job').count()==1
    page.locator('#reset').click();page.locator('button[data-action=detail]').first.click();assert page.locator('dialog').is_visible();page.locator('#close').click()
    page.locator('button[data-action=compare]').nth(0).click();page.locator('button[data-action=compare]').nth(1).click();page.locator('#compareBtn').click();assert page.locator('dialog table th').count()>=3;page.locator('#close').click()
    page.locator('select[data-action=progress]').first.select_option('已投递');assert page.evaluate("JSON.parse(localStorage.getItem('weitu-personal-v1')).progress['cdc-20260908-admin']")=='已投递'
    with page.expect_download() as dl:page.locator('#export').click()
    assert dl.value.suggested_filename=='weitu-results.csv'
    with page.expect_download() as dl:page.locator('#backup').click()
    assert dl.value.suggested_filename=='weitu-personal.json'
    page.locator('#importJobs').click();page.locator('#file').set_input_files(str(Path(__file__).parent/'jobs.json'));page.wait_for_timeout(150);assert page.locator('#total').inner_text()=='4';assert '导入完成' in page.locator('#message').inner_text()
    page.locator('.star').first.click();page.locator('select[data-action=progress]').first.select_option('未投递');page.screenshot(path='/mnt/data/health-careers-preview.png',full_page=True)
    page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth');assert page.locator('.job').count()==4
    assert not errors,errors
    browser.close()
print('PASS: 4 jobs; search; combined filters; reset; favorite; detail; comparison; storage write (mocked); CSV/JSON export; deduplicated import; mobile overflow; no JS errors.')
