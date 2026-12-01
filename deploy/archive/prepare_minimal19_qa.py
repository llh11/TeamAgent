"""Reuse the real HTTP regression scenarios with explicit disclosure navigation."""
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def main():
    for old,new in [('verify_forge18_ui19.py','verify_minimal19_engine.py'),('verify_workspace17_ui19.py','verify_minimal19_workspace.py'),('verify_ui19_live.py','verify_minimal19_live.py'),('verify_installed_ui19.py','verify_minimal19_installed.py'),('update_installed_ui19.py','update_installed_minimal19.py'),('audit_ui19.py','audit_minimal19.py'),('verify_brand19.py','verify_minimal19_brand.py')]:
        s=(ROOT/old).read_text(encoding='utf-8').replace('backups/20261028/ui19','backups/20261028/minimal19')
        if 'workspace' in new:
            s=s.replace("page.get_by_role('button',name='新建项目',exact=True).click();", "page.locator('.top .compact-menu>summary').click();page.get_by_role('button',name='新建项目',exact=True).click();")
            s=s.replace("page.get_by_role('button',name='项目调控',exact=True).click();", "page.locator('.top .compact-menu>summary').click();page.get_by_role('button',name='项目调控',exact=True).click();")
            s=s.replace("local.locator('[data-action=refresh-team]').click();", "local.locator('details[data-disclosure=project-management]>summary').click();local.locator('[data-action=refresh-team]').click();")
            s=s.replace("local.locator('[data-action=team-manage]').click();", "local.locator('details[data-disclosure=project-management]>summary').click();local.locator('[data-action=team-manage]').click();")
            s=s.replace("local.locator('[data-action=team-select-project][data-id=\"'+pid+'\"]').click();", "local.locator('#team-project-picker').select_option(pid);")
            anchor="assert bottom(page,'#msgs')<5,bottom(page,'#msgs');report['web_latest_initial']=True"
            s=s.replace(anchor,anchor+'''
      assert page.locator('#project-agents').count()==1
      assert page.locator('#plan').is_visible() and not page.locator('#recoverNow').is_visible()
      page.locator('.track-panel .compact-menu>summary').click();assert page.locator('#recoverNow').is_visible()
      page.keyboard.press('Escape');assert not page.locator('#recoverNow').is_visible()
      page.locator('.top .compact-menu>summary').click();assert page.locator('#dl').is_visible() and page.locator('#deploy').is_visible()
      page.locator('#workspace-title').click();assert not page.locator('#dl').is_visible()
      report['web_single_entry_and_secondary_menu_keyboard']=True''')
            anchor="local.screenshot(path=str(OUT/'local-desktop.png'),full_page=True)"
            s=s.replace(anchor,anchor+'''
      assert local.locator('#team-project-picker').count()==1 and local.locator('[data-action=team-select-project]').count()==0
      assert not local.locator('[data-action=team-edit-project]').is_visible()
      summary=local.locator('details[data-disclosure=project-management]>summary');summary.click()
      local.evaluate('loadTeam()');local.wait_for_timeout(1200)
      assert local.locator('details[data-disclosure=project-management]').get_attribute('open') is not None
      assert local.locator('details[data-disclosure=project-management]>summary').evaluate('(e)=>e===document.activeElement')
      local.keyboard.press('Escape');assert not local.locator('[data-action=team-edit-project]').is_visible()
      report['local_project_selector_and_polling_menu_focus']=True''')
        if 'engine' in new:
            s=s.replace("report['local_engine_tabs_and_brand']=True", "report['local_engine_tabs_and_brand']=True;assert localpage.locator('.forge-flow').count()==0;assert localpage.locator('.stats').count()==0")
            s=s.replace("localpage.locator('.coord-summary').wait_for();assert", "localpage.locator('.coord-summary').wait_for();assert localpage.locator('[data-action=refresh-exchange]').count()==1;assert localpage.get_by_role('heading',name='团队设备',exact=True).count()==0;assert")
        if not (ROOT/new).exists():
            (ROOT/new).write_text(s,encoding='utf-8')
    p=ROOT/'publish_ui19.py';s=p.read_text(encoding='utf-8').replace('backups/20261028/ui19','backups/20261028/minimal19').replace("HERE/'backups/20261028/forge18/published.json'","HERE/'backups/20261028/ui19/published.json'").replace("+'.ui19'","+'.minimal19'")
    if not (ROOT/'publish_minimal19.py').exists():
        (ROOT/'publish_minimal19.py').write_text(s,encoding='utf-8')
    print('Minimal UI acceptance and publication helpers prepared.')

if __name__=='__main__':main()
