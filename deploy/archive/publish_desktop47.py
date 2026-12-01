"""Build, compare and publish the desktop account release to CloudPivot hub."""
import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from publish_orch36 import ROOT, HUB, CP, make_zip, build, get, http_compare, preflight
import publish_orch36 as flow
from verify_accounts_live import call, client

EXPECTED = '1116.174455.address46'
CLIENT = {'teamagent.py', 'teamctl.py', 'agent_studio.py', 'agent-studio.ui.zip'}
OUT = Path(__file__).parent / 'backups/20261117/desktop47-release'


def verify_switch():
    """Exercise the released Studio code against two disposable, private teams."""
    import secrets
    sys.path.insert(0, str(ROOT/'client'))
    import agent_studio as studio
    import teamctl as ctl
    a = client()
    creds = {'username':'studio_qa_'+secrets.token_hex(5),'name':'Studio 验收','password':secrets.token_urlsafe(24)}
    call(a,'/api/accounts/register',creds)
    try:
        ids = [call(a,'/api/accounts/teams',{'name':'Studio 验收 '+letter})['team_id'] for letter in ('A','B')]
        with tempfile.TemporaryDirectory() as tmp, patch.object(ctl,'HOME',tmp), patch.object(ctl,'CFG',str(Path(tmp)/'config.json')):
            s=studio.Studio(tmp)
            s.acfg['reminder_overlay']=False
            login=s.account_workspace('login',dict(creds,hub=HUB))
            assert [t['id'] for t in login['teams']]==ids
            snapshots=[]
            for tid in (ids[0],ids[1],ids[0]):
                s.account_workspace('enter',{'team_id':tid})
                cfg=s.cfg()
                assert cfg['account_team']==tid and s.remote('/api/team')['team']['id']==tid
                assert cfg['relay_url'].endswith('/v1') and cfg['relay_key']
                snapshots.append((cfg['dir'],cfg['token'],s.team_model()['llm_key']))
            assert snapshots[0]==snapshots[2] and all(a!=b for a,b in zip(*snapshots[:2]))
            s.account_workspace('logout',{})
            assert not s.cfg().get('token')
        return {'password_login':True,'team_switch_A_B_A':True,'workdir_and_model_isolation':True,'logout':True}
    finally:
        call(a,'/api/accounts/delete',{'confirm':creds['username'],'password':creds['password']})


def main():
    flow.TESTS=['tests.test_agent_studio','tests.test_accounts_chat','tests.test_agent_paper']
    tests=preflight()
    diff=http_compare()
    assert set(diff['client_changed'])==CLIENT, diff
    assert not diff['public_hub_changed'] and not diff['public_hub_new'], diff
    print(json.dumps({'tests':tests,**diff},ensure_ascii=False),flush=True)
    files=build()
    if '--publish' not in sys.argv:return
    cp=CP(os.environ.get('CP_KEY') or json.loads(Path(__file__).with_name('config.json').read_text(encoding='utf-8'))['cloudpivot_key'],timeout=180)
    assert cp.verify()
    site=next(s for s in cp.sites() if s['name']=='hub')
    assert (site['id'],site['port'],site['runtime'],site['current_version'])==(55,8024,'python',EXPECTED), 'Unexpected hub identity or baseline'
    version=datetime.now(timezone(timedelta(hours=8))).strftime('%m%d.%H%M%S')+'.desktop47'
    ok,result=cp.deploy_package('hub',make_zip(files),version,'python')
    assert ok, result.get('message')
    OUT.mkdir(parents=True,exist_ok=True)
    record={'version':version,'previous_release':EXPECTED,'site_id':55,'verified_url':result.get('verified_url')}
    target=OUT/'published.json'
    target.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    assert next(s for s in cp.sites() if s['name']=='hub')['current_version']==version
    assert json.loads(get('/health')[1])['ok']
    live=http_compare()
    assert not live['client_changed'] and not live['public_hub_changed'] and not live['public_hub_new'], live
    record.update(health=200,client_manifest=json.loads(get('/client/manifest')[1])['version'],acceptance=verify_switch())
    target.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(record,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
