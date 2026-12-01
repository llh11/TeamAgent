from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from upgrade_ui19 import ROOT,read,write,change

def main():
 change('hub/web/index.html','<button data-forward="project-engine">','<button id="project-engine">')
 change('hub/web/projects.js',"const forgeButton=document.createElement('button');forgeButton.className='btn ghost';forgeButton.id='project-engine';forgeButton.textContent='协进引擎';forgeButton.onclick=showForge;projectBar.appendChild(forgeButton);","const forgeButton=$('project-engine');forgeButton.onclick=showForge;")
 change('hub/web/workspace.css','#project-engine{display:none}','')
 for name in ('verify_forge18','verify_workspace17'):
  text=read('deploy/'+name+'.py').replace('backups/20261028/forge18','backups/20261028/ui19').replace('backups/20261028/workspace17','backups/20261028/ui19')
  if name=='verify_forge18':
   text=text.replace("localpage.locator('#forge-settings select[name=mode]')","localpage.locator('.engine-settings>summary').click();localpage.locator('#forge-settings select[name=mode]')")
   text=text.replace("localpage.locator('[data-action=workspace][data-workspace=personal]').click()","localpage.locator('#menu-toggle').click();localpage.locator('[data-action=workspace][data-workspace=personal]').click()")
   text=text.replace("localpage.locator('[data-view=forge]').click();localpage.get_by_text", "localpage.locator('#menu-toggle').click();localpage.locator('[data-view=forge]').click();localpage.get_by_text")
   # Additional UI coverage before opening engine details.
   needle="page.goto(base+'/?t=qa-owner');page.locator('#project-engine').click();"
   replacement="""page.goto(base+'/?t=qa-owner');page.locator('#project-picker').wait_for()
   assert page.locator('.hub-logo .app-symbol').evaluate('(e)=>e.complete&&e.naturalWidth>0');report['web_brand_loaded']=True
   page.screenshot(path=str(OUT/'web-overview-desktop.png'),full_page=True)
   page.locator('[data-hub-view=tasks]').click();assert page.locator('#cols').is_visible();assert not page.locator('.conv').is_visible()
   page.locator('[data-hub-view=conversation]').click();assert page.locator('#msgs').is_visible();assert not page.locator('.task-panel').is_visible()
   page.locator('[data-hub-view=code]').click();assert page.locator('#pane-code').is_visible()
   page.locator('[data-hub-view=overview]').first.click();page.locator('#project-agents').click();page.locator('.coord-summary').wait_for();page.screenshot(path=str(OUT/'web-coordination-desktop.png'),full_page=True);page.locator('[data-close]').click();report['web_navigation_and_coordination']=True
   page.locator('#project-engine').click();"""
   assert needle in text;text=text.replace(needle,replacement)
   text=text.replace("page.locator('.forge-asset').wait_for()", """page.locator('.forge-asset').wait_for()
   page.locator('[data-engine-tab=evidence]').click();assert page.locator('.engine-evidence-item').count()==2
   page.locator('[data-engine-tab=events]').click();assert page.locator('#engine-pane-events').is_visible()
   page.locator('[data-engine-tab=strategies]').click();page.locator('[data-engine-filter=quarantined]').click();assert page.locator('.engine-filter-empty').is_visible()
   page.locator('[data-engine-filter=all]').click();report['web_engine_tabs_and_filters']=True""",1)
   text=text.replace("localpage.locator('.forge-card').wait_for()", """localpage.locator('.forge-card').wait_for()
   localpage.locator('[data-engine-tab=evidence]').click();assert localpage.locator('.engine-evidence-item').count()==2
   localpage.locator('[data-engine-tab=events]').click();assert localpage.locator('#engine-pane-events').is_visible()
   localpage.locator('[data-engine-tab=strategies]').click();assert localpage.locator('.app-symbol').evaluate('(e)=>e.complete&&e.naturalWidth>0');report['local_engine_tabs_and_brand']=True""",1)
   text=text.replace("member=browser.new_page();", """page.set_viewport_size({'width':390,'height':844});page.locator('#hub-menu').click();page.locator('[data-hub-view=tasks]').click();assert not page.locator('#hub-menu').get_attribute('aria-expanded')=='true';page.screenshot(path=str(OUT/'web-overview-mobile.png'),full_page=True);report['web_mobile_menu']=True
   member=browser.new_page();""")
   text=text.replace("localpage.locator('#forge-query input').fill", """localpage.locator('[data-view=exchange]').click();localpage.locator('.coord-summary').wait_for();localpage.screenshot(path=str(OUT/'local-coordination-desktop.png'),full_page=True)
   localpage.locator('[data-view=team]').click();localpage.locator('.project-navigation').wait_for();localpage.screenshot(path=str(OUT/'local-overview-desktop.png'),full_page=True)
   localpage.locator('[data-view=forge]').click();localpage.locator('.forge-card').wait_for()
   localpage.locator('#forge-query input').fill""",1)
  else:
   text=text.replace("localpage.locator('[data-action=workspace][data-workspace=personal]').click()","localpage.locator('#menu-toggle').click();localpage.locator('[data-action=workspace][data-workspace=personal]').click()")
  write('deploy/'+name+'_ui19.py',text)

if __name__=='__main__':main()
