"""Read-only browser verification of the actually running, upgraded Windows Studio."""
import base64,hashlib,json,os,subprocess,sys,urllib.request,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'client'))
import teamctl as C
OUT=ROOT/'deploy/backups/20261028/singlepage19'

def main():
 lease=json.loads((Path(C.HOME)/'studio-running.json').read_text(encoding='utf-8'))
 base='http://127.0.0.1:'+str(lease['port'])
 report=json.loads((OUT/'local-installed-qa.json').read_text(encoding='utf-8'));errors=[]
 with zipfile.ZipFile(ROOT/'client/agent-studio.ui.zip') as z:
  for name in ('index.html','app.js','style.css'):
   with urllib.request.urlopen(base+('/' if name=='index.html' else '/'+name),timeout=10) as r:assert r.read()==z.read(name)
 report['installed_http_resources_match_release']=True
 with sync_playwright() as p:
  browser=p.chromium.launch(headless=True);ctx=browser.new_context(viewport={'width':1440,'height':1000},reduced_motion='reduce')
  ctx.add_init_script('sessionStorage.setItem("teamagent-session",'+json.dumps(lease['token'])+');')
  page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
  page.goto(base);page.locator('[data-view=forge]').click();page.locator('.engine-tabs').wait_for()
  assert page.locator('.stats,.forge-flow').count()==0
  assert page.locator('#version').text_content()=='TeamAgent 1.9'
  assert page.locator('.app-symbol').evaluate('(e)=>e.complete&&e.naturalWidth>0')
  page.locator('[data-engine-tab=evidence]').click();assert page.locator('#engine-pane-evidence').is_visible()
  page.locator('[data-engine-tab=events]').click();assert page.locator('#engine-pane-events').is_visible()
  page.locator('[data-engine-tab=strategies]').click();page.screenshot(path=str(OUT/'installed-engine-desktop.png'),full_page=True)
  page.locator('[data-view=exchange]').click();page.locator('.coord-member').first.wait_for()
  assert page.locator('[data-action=refresh-exchange]').count()==1
  assert page.get_by_role('heading',name='团队设备',exact=True).count()==0
  page.locator('[data-view=team]').click();page.locator('#team-project-picker').wait_for()
  assert not page.locator('[data-action=team-manage]').is_visible()
  page.locator('details[data-disclosure=project-management]>summary').click()
  assert page.locator('[data-action=team-manage]').is_visible()
  page.keyboard.press('Escape');assert not page.locator('[data-action=team-manage]').is_visible()
  page.set_viewport_size({'width':390,'height':844});page.locator('#menu-toggle').click();assert page.locator('#menu-toggle').get_attribute('aria-expanded')=='true'
  page.keyboard.press('Escape');assert page.locator('#menu-toggle').get_attribute('aria-expanded')=='false'
  assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2');page.screenshot(path=str(OUT/'installed-coordination-mobile.png'),full_page=True)
  browser.close()
 assert not errors,errors;report.update(actual_installed_browser_desktop_mobile=True,browser_errors=errors,paid_model_calls=0)
 script="""[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new();$p=Join-Path ([Environment]::GetFolderPath('Desktop')) 'TeamAgent.lnk';if(Test-Path -LiteralPath $p){$s=New-Object -ComObject WScript.Shell;$l=$s.CreateShortcut($p);@{exists=$true;icon=$l.IconLocation}|ConvertTo-Json -Compress}else{@{exists=$false}|ConvertTo-Json -Compress}"""
 raw=subprocess.check_output(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(script.encode('utf-16-le')).decode()],stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
 desktop=json.loads(raw.decode('utf-8-sig'));report['desktop_shortcut_exists']=desktop['exists']
 if desktop['exists']:
  icon=Path(desktop['icon'].rsplit(',',1)[0]);assert icon.read_bytes()==(ROOT/'client/teamagent.ico').read_bytes();report['actual_desktop_shortcut_icon_matches']=True
 (OUT/'local-installed-qa.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':main()
