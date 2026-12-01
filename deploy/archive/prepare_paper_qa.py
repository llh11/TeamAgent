from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=ROOT/'deploy/verify_twosurface19.py';s=p.read_text(encoding='utf-8').replace('20261028/twosurface19','20261029/paper19')
s=s.replace("assert page.locator('.surface-nav button').count()==2;", "assert page.locator('.surface-nav button').count()==0;")
s=s.replace("assert local.locator('#nav button').count()==2;", "assert local.locator('#nav').count()==0;")
for line in ["page.locator('button[data-hub-view=manage]').click();", "page.locator('button[data-hub-view=work]').click();", "peer.locator('[data-hub-view=manage]').click();", "local.locator('[data-view=manage]').click();", "local.locator('#nav [data-view=team]').click();", "page.locator('#project-engine').click();", "peer.locator('#project-engine').click();", "local.locator('#manage-forge>summary').click();"]:
    s=s.replace(line,'')
s=s.replace("page.locator('#msgs').get_by_text('验收消息 139',exact=False).wait_for();", "assert page.locator('#manage-code').is_visible() and page.locator('#manage-engine').is_visible();assert page.locator('#hub-main').is_visible();\n     page.locator('#msgs').get_by_text('验收消息 139',exact=False).wait_for();")
s=s.replace("local.locator('#manage-team>summary').click();", "assert local.locator('#manage-forge .engine-about').count()==1;assert local.locator('#chat-scroll').is_visible() and local.locator('#manage-code').is_visible();local.locator('#manage-team>summary').click();")
s=s.replace("local.screenshot(path=str(OUT/'local-network-desktop.png'),full_page=True)","local.locator('#forge-query input').fill('保留的引擎查询');local.evaluate('loadTeam()');local.wait_for_timeout(500);assert local.locator('#forge-query input').input_value()=='保留的引擎查询';assert local.locator('#settings-form input[name=model]').input_value()=='保留的设置草稿';local.screenshot(path=str(OUT/'local-network-desktop.png'),full_page=True)")
s=s.replace("store.set_cfg('downgrade',", "\n    for title,status,pct in [('统一任务调度接口','doing',45),('对齐网页与本地页面','todo',0),('验证项目分区和权限','review',100)]:store.run(\"INSERT INTO tasks(title,detail,status,progress,assignee,est_min) VALUES(?,?,?,?,?,?)\",(title,'隔离验收任务，用于检查真实内容的排列与长页面阅读。',status,pct,owner,30))\n    store.set_cfg('downgrade',")
(ROOT/'deploy/verify_paper19.py').write_text(s,encoding='utf-8')
for name in ('publish','audit','verify_resources','update_installed'):
    src={'publish':'publish_twosurface19.py','audit':'audit_twosurface19.py','verify_resources':'verify_twosurface19_resources.py','update_installed':'update_installed_twosurface19.py'}[name]
    dest={'publish':'publish_paper19.py','audit':'audit_paper19.py','verify_resources':'verify_paper19_resources.py','update_installed':'update_installed_paper19.py'}[name]
    code=(ROOT/'deploy'/src).read_text(encoding='utf-8').replace('20261028/twosurface19','20261029/paper19')
    if name=='publish':code=code.replace('20261028/singlepage19/published.json','20261028/twosurface19/published.json').replace("+'.twosurface19'","+'.paper19'")
    (ROOT/'deploy'/dest).write_text(code,encoding='utf-8')
