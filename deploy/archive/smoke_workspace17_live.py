"""Read-only public browser smoke with the isolated release QA accounts."""
import json
from playwright.sync_api import sync_playwright
from verify_workspace17_live import BASE, OUT, call, client


def main():
    accounts = json.loads((OUT / 'live-qa-private.json').read_text(encoding='utf-8'))
    tid = json.loads((OUT / 'live-api-qa.json').read_text(encoding='utf-8'))['team_id']
    errors = []
    result = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        for index, account in enumerate(accounts):
            c = client()
            call(c, '/api/accounts/login', account)
            token = call(c, '/api/accounts/enter', {'team_id': tid})['token']
            context = browser.new_context(viewport={'width': 1440, 'height': 1000}, reduced_motion='reduce')
            context.add_init_script('localStorage.setItem("tm_token",' + json.dumps(token) + ');')
            page = context.new_page()
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(BASE + '/')
            page.locator('#project-picker').wait_for()
            assert page.locator('#project-picker option').count() == 2
            assert page.locator('#project-picker').inner_text().count('已归档') == 2
            assert page.locator('#new-team-project').count() == (1 if index == 0 else 0)
            result['owner_projects_and_permissions' if index == 0 else 'member_projects_and_permissions'] = True
            if index == 0:
                page.set_viewport_size({'width': 390, 'height': 844})
                page.wait_for_timeout(1000)
                dimensions = page.evaluate('({viewport:innerWidth,scroll:document.documentElement.scrollWidth})')
                if dimensions['scroll'] > dimensions['viewport'] + 2:
                    print(page.evaluate("[...document.querySelectorAll('*')].map(e=>({tag:e.tagName,id:e.id,cls:typeof e.className==='string'?e.className:'',right:e.getBoundingClientRect().right,width:e.getBoundingClientRect().width,display:getComputedStyle(e).display})).filter(e=>e.display!=='none'&&e.right>innerWidth+2).slice(0,20)"))
                assert dimensions['scroll'] <= dimensions['viewport'] + 2, dimensions
                page.screenshot(path=str(OUT / 'public-web-mobile.png'), full_page=True)
                result['mobile_dimensions'] = dimensions
            context.close()
        browser.close()
    assert not errors, errors
    result['browser_errors'] = errors
    (OUT / 'public-browser-qa.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
