"""CloudPivot release and authenticated smoke test for the paper and Agent workflow."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sys
import zipfile

import publish_orch36 as flow
from publish_desktop47 import verify_switch
from verify_accounts_live import call, client, BASE


CLIENT={'teamagent.py','teamctl.py','agent_studio.py','agent-studio.ui.zip'}
WEB={'/s/paper-views.js','/s/human-views.js'}
EXPECTED='1117.191453.desktop47'
OUT=Path(__file__).parent/'backups/20261117/fastdraft48-release'
flow.TESTS=['tests.test_fastdraft.FastDraft','tests.test_paper_work','tests.test_papers','tests.test_agent_paper',
            'tests.test_recovery_planning','tests.test_research_projects','tests.test_humans','tests.test_orchestration','tests.test_agent_studio']


def compare():
    manifest=json.loads(flow.get('/client/manifest')[1])
    changed={n for n,d in manifest['files'].items() if hashlib.sha256((flow.ROOT/'client'/n).read_bytes()).hexdigest()!=d}
    web={f'/s/{p.name}':p for p in (flow.ROOT/'hub/web').iterdir() if p.is_file()}
    web['/manual']=flow.ROOT/'hub/AGENTS.md'
    web['/skill/teamctl/SKILL.md']=flow.ROOT/'hub/skill/teamctl/SKILL.md'
    def same(x):
        path,p=x
        return path,flow.get(path)==(200,p.read_bytes())
    with ThreadPoolExecutor(max_workers=8) as pool:
        mismatch={path for path,ok in pool.map(same,web.items()) if not ok}
    return changed,mismatch,manifest['version']


def smoke():
    c=client()
    creds={'username':'draft_qa_'+secrets.token_hex(5),'name':'初稿验收','password':secrets.token_urlsafe(24)}
    call(c,'/api/accounts/register',creds)
    try:
        team=call(c,'/api/accounts/teams',{'name':'初稿流程验收','kind':'research'})['token']
        pid=call(c,'/api/papers',token=team)['papers'][0]['id']
        paper=call(c,f'/api/papers/{pid}',token=team)
        assert len(paper['sections'])==4
        result=call(c,f'/api/papers/{pid}/triage',{},team)
        assert result['moves']==[]
        package=call(c,f'/api/papers/{pid}/package/generate',{},team)
        import urllib.request
        req=urllib.request.Request(BASE+f"/api/assets/{package['asset']['id']}/file",headers={'Authorization':'Bearer '+team})
        with c.open(req,timeout=20) as response, zipfile.ZipFile(io.BytesIO(response.read())) as z:
            assert {'draft.md','README.md','references.bib'}<=set(z.namelist())
            assert '尚未撰写' in z.read('README.md').decode()
        h=call(c,'/api/human/tasks',{'title':'撰写测试简报','deliverable':'brief.md','criteria':['说明已提供的三项记录']},team)['task']
        assert h['agent_task']
        call(c,f"/api/tasks/{h['agent_task']}/progress",{'status':'done'},team,409)
        return {'outline_sections':4,'triage_without_creation':True,'draft_zip_download':True,
                'automatic_agent_queue':True,'cannot_bypass_independent_review':True}
    finally:
        call(c,'/api/accounts/delete',{'confirm':creds['username'],'password':creds['password']})


def main():
    tests=flow.preflight()
    c,w,_=compare()
    assert c<=CLIENT and w<=WEB,(sorted(c),sorted(w))
    print(json.dumps({'tests':tests,'client':sorted(c),'web':sorted(w)},ensure_ascii=False),flush=True)
    package=flow.make_zip(flow.build())
    if '--publish' not in sys.argv:return
    cp=flow.CP(os.environ.get('CP_KEY') or json.loads((Path(__file__).parent/'config.json').read_text(encoding='utf-8'))['cloudpivot_key'],timeout=180)
    assert cp.verify()
    hub=next(s for s in cp.sites() if s['name']=='hub')
    assert (hub['id'],hub['port'],hub['runtime'],hub['current_version'])==(55,8024,'python',EXPECTED)
    v=datetime.now(timezone(timedelta(hours=8))).strftime('%m%d.%H%M%S')+'.fastdraft48'
    ok,response=cp.deploy_package('hub',package,v,'python')
    assert ok,response.get('message')
    OUT.mkdir(parents=True,exist_ok=True)
    result=dict(version=v,previous_release=EXPECTED,verified_url=response.get('verified_url'),package_sha256=hashlib.sha256(package).hexdigest(),
                tests=tests)
    path=OUT/'published.json'
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    assert next(s for s in cp.sites() if s['name']=='hub')['current_version']==v
    assert json.loads(flow.get('/health')[1])['ok']
    c,w,manifest=compare()
    assert not c and not w,(sorted(c),sorted(w))
    result.update(health=200,client_manifest=manifest,acceptance=smoke(),desktop=verify_switch())
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
