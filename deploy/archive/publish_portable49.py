"""CloudPivot release for the portable Windows client and paper blocks."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import urllib.request
from zipfile import ZipFile

import publish_orch36 as flow
from publish_fastdraft48 import compare
from publish_desktop47 import verify_switch
from verify_accounts_live import call, client


EXPECTED='1117.193617.fastdraft48'
OUT=Path(__file__).parent/'backups/20261117/portable49-release'
PORTABLE='TeamAgent-Windows-x64.zip'
CLIENT={'teamagent.py','teamctl.py','agent_studio.py','agent-studio.ui.zip'}
WEB={'/s/paper-views.js','/s/onboarding.js','/s/admin.js','/s/index.html','/s/landing.js'}
flow.TESTS=['tests.test_fastdraft.FastDraft','tests.test_paper_work','tests.test_papers','tests.test_agent_paper',
            'tests.test_recovery_planning','tests.test_research_projects','tests.test_agent_studio']


def verify_blocks():
    account=client()
    creds={'username':'block_qa_'+secrets.token_hex(5),'name':'板块验收','password':secrets.token_urlsafe(24)}
    call(account,'/api/accounts/register',creds)
    try:
        team=call(account,'/api/accounts/teams',{'name':'板块验收','kind':'research'})['token']
        pid=call(account,'/api/papers',token=team)['papers'][0]['id']
        assert call(account,f'/api/papers/{pid}/dispatch-writing',{'mode':'blocks'},team)['created']==4
        items=call(account,f'/api/papers/{pid}/work',token=team)['items']
        assert len(items)==4 and all(l['block'] and l['prefix'] and l['assignee'] for l in items)
        assert len({l['prefix'] for l in items})==4
        call(account,f"/api/papers/{pid}/package/block/{items[0]['id']}",{},team,409)
        call(account,f"/api/tasks/{items[0]['ref_id']}/progress",{'status':'done'},team,409)
        return {'blocks_with_owner_and_directory':len(items),'package_requires_review':True,'done_requires_review':True}
    finally:
        call(account,'/api/accounts/delete',{'confirm':creds['username'],'password':creds['password']})


def main():
    tests=flow.preflight()
    c,w,_=compare()
    assert c<=CLIENT and w<=WEB,(sorted(c),sorted(w))
    path=OUT/PORTABLE
    with ZipFile(path) as portable:
        assert portable.read('TeamAgent/app/agent-studio.ui.zip')==(flow.ROOT/'client/agent-studio.ui.zip').read_bytes()
        assert portable.read('TeamAgent/app/teamagent.py')==(flow.ROOT/'client/teamagent.py').read_bytes()
        assert portable.read('TeamAgent/TeamAgent.exe')==portable.read('TeamAgent/pythonw.exe')
        assert not any(x.startswith('TeamAgent/app/') and x.endswith(('/config.json','/agent.json','.bat','.ps1'))
                       for x in portable.namelist())
    data=path.read_bytes()
    sha=hashlib.sha256(data).hexdigest()
    print(json.dumps({'tests':tests,'client':sorted(c),'web':sorted(w),'portable_bytes':len(data)},ensure_ascii=False),flush=True)
    if '--publish' not in sys.argv:return
    package=flow.build()
    package[PORTABLE]=data
    cp=flow.CP(os.environ.get('CP_KEY') or json.loads(Path(__file__).with_name('config.json').read_text(encoding='utf-8'))['cloudpivot_key'],timeout=240)
    assert cp.verify()
    hub=next(s for s in cp.sites() if s['name']=='hub')
    assert (hub['id'],hub['port'],hub['runtime'],hub['current_version'])==(55,8024,'python',EXPECTED)
    version=datetime.now(timezone(timedelta(hours=8))).strftime('%m%d.%H%M%S')+'.portable49'
    ok,response=cp.deploy_package('hub',flow.make_zip(package),version,'python')
    assert ok,response.get('message')
    verified=dict(version=version,previous_release=EXPECTED,verified_url=response.get('verified_url'),tests=tests)
    result=OUT/'published.json'
    result.write_text(json.dumps(verified,ensure_ascii=False,indent=2),encoding='utf-8')
    c,w,manifest=compare()
    assert not c and not w,(sorted(c),sorted(w))
    assert next(s for s in cp.sites() if s['name']=='hub')['current_version']==version
    assert json.loads(flow.get('/health')[1])['ok']
    with urllib.request.urlopen(flow.HUB+'/download/teamagent/windows',timeout=60) as response:
        assert PORTABLE in response.headers['Content-Disposition']
        remote=hashlib.file_digest(response,'sha256').hexdigest()
    assert remote==sha
    verified.update(health=200,client_manifest=manifest,windows_download_sha256=sha,desktop=verify_switch(),blocks=verify_blocks())
    result.write_text(json.dumps(verified,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(verified,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
