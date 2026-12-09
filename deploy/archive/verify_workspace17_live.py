# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Public API acceptance on a newly-created QA team; never outputs tokens."""
import hashlib,http.cookiejar,io,json,re,secrets,sys,time,urllib.error,urllib.request,zipfile
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'client'),str(ROOT/'deploy')]
from backup_remote import remote
import teamagent as A,teamctl as C
BASE='http://199.7.140.112:8024';OUT=ROOT/'deploy/backups/20261028/workspace17'
def client():return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def call(c,path,body=None,token=None,pid='default',expected=200):
    headers={'Content-Type':'application/json','X-Project-ID':pid}
    if token:headers['Authorization']='Bearer '+token
    req=urllib.request.Request(BASE+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
    try:r=c.open(req,timeout=45)
    except urllib.error.HTTPError as e:r=e
    v=json.loads(r.read());assert r.status==expected,(path,r.status,v.get('error'));return v

def main():
    a,b=client(),client();suffix=time.strftime('%m%d%H%M%S')+secrets.token_hex(2)
    owners=[{'username':'qa17_owner_'+suffix,'name':'1.7验收所有者','password':secrets.token_urlsafe(24)},{'username':'qa17_member_'+suffix,'name':'1.7验收成员','password':secrets.token_urlsafe(24)}]
    (OUT/'live-qa-private.json').write_text(json.dumps(owners),encoding='utf-8')
    call(a,'/api/accounts/register',owners[0]);call(b,'/api/accounts/register',owners[1])
    team=call(a,'/api/accounts/teams',{'name':'1.7发布隔离验收 '+suffix});at=team['token'];tid=team['team_id'];assert re.fullmatch('[a-f0-9]{32}',tid)
    invite=call(a,'/api/team/invitations',{'label':'发布验收'},at)['code'];bt=call(b,'/api/accounts/join',{'code':invite})['token']
    who=call(a,'/api/overview',token=at)['me']['id'];worker=call(b,'/api/overview',token=bt)['me']['id']
    p=call(a,'/api/projects',{'name':'独立项目B','instructions':'验证分区，禁止真实业务变更'},at)['project_id'];assert re.fullmatch('[a-f0-9]{32}',p)
    call(b,'/api/projects',{'name':'越权'},bt,expected=403)
    call(a,'/api/chat',{'text':'隔离验收默认项目消息'},at);call(a,'/api/chat',{'text':'隔离验收B消息'},at,p)
    assert [m['text'] for m in call(a,'/api/chat',token=at,pid=p)['messages']]==['隔离验收B消息']
    seed=r'''
import sqlite3,pathlib,json,time,re
team=TEAM
assert re.fullmatch('[a-f0-9]{32}',team)
pid=PID
assert re.fullmatch('[a-f0-9]{32}',pid)
base=pathlib.Path('/www/wwwroot/199.7.140.33/hub/storage/teams')/team
ids=[]
for path in [base/'hub.sqlite3',base/'projects'/pid/'hub.sqlite3']:
 db=sqlite3.connect(path)
 assert db.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]==0
 ids.append(db.execute("INSERT INTO tasks(title,assignee,status,progress,created_at,owns) VALUES(?,?,'doing',35,?,?)",('发布验收任务',OWNER,time.time(),'["qa/"]')).lastrowid)
 db.commit();db.close()
print(json.dumps({'task_ids':ids}))
'''.replace('TEAM',repr(tid)).replace('PID',repr(p)).replace('OWNER',str(who))
    assert json.loads(remote(seed))['task_ids']==[1,1]
    call(b,'/api/agent/ping',{'mode':'studio'},bt)
    m=next(m for m in call(a,'/api/overview',token=at)['overview']['members'] if m['id']==worker);assert m['device_online'] and not m['online']
    call(b,'/api/agent/ping',{'mode':'executor','node':'qa-worker','accepting':True},bt)
    task=call(b,'/api/tasks/ready',token=bt)['tasks'][0];assert task['assignee']==worker and task['progress']==35
    call(a,'/api/tasks/1/start',{},at,expected=403)
    call(a,'/api/projects/'+p,{'state':'paused','priority':1},at)
    assert call(b,'/api/tasks/ready',token=bt,pid=p)['paused']
    call(b,'/api/repo/push',{},bt,p,expected=409)
    call(a,'/api/projects/'+p,{'state':'active'},at)
    call(b,'/api/agent/ping',{'mode':'executor','node':'qa-worker','accepting':True},bt,p)
    assert call(b,'/api/tasks/ready',token=bt,pid=p)['tasks'][0]['assignee']==worker
    call(b,'/api/agents/control',{'paused':True},bt,p)
    assert call(b,'/api/tasks/ready',token=bt,pid=p)['paused']
    call(b,'/api/agents/control',{'member_id':who,'paused':True},bt,p,expected=403)
    call(b,'/api/agents/control',{'paused':False},bt,p)
    call(a,'/api/agent/ping',{'mode':'executor','node':'qa-owner','accepting':True},at,p)
    call(a,'/api/agents/messages',{'recipient':worker,'node_id':'qa-owner','origin':'agent','nonce':'qa-agent-question','text':'当前任务的项目验收范围是什么？'},at,p)
    agent=A.Agent({},lambda _:None);agent.node_id='qa-worker'
    cfg={'hub':BASE,'token':bt,'project_id':p,'dir':str(OUT/'qa-work'),'_node':'qa-worker'}
    with patch.object(C,'HOME',str(OUT/'qa-home')),patch.object(A,'llm_chat',return_value=('{"reply":"仅隔离团队的项目B验收，不修改真实业务。"}','stop')) as model:
        agent.coordinate(cfg);agent.coordinate(cfg);assert model.call_count==1
    mails=call(a,'/api/agents/messages?node=qa-owner',token=at,pid=p)['messages'];assert len(mails)==2 and mails[-1]['origin']=='agent' and mails[-1]['topic']=='answer'
    manifest=call(a,'/client/manifest');assert all(hashlib.sha256((ROOT/'client'/name).read_bytes()).hexdigest()==digest for name,digest in manifest['files'].items())
    with urllib.request.urlopen(BASE+'/client.zip',timeout=90) as response:z=zipfile.ZipFile(io.BytesIO(response.read()))
    assert all(z.read(name)==(ROOT/'client'/name).read_bytes() for name in manifest['files'])
    assert not any(n.endswith(('.sqlite3','.pyc')) or n.split('/')[-1] in ('agent.json','config.json','setup.key') for n in z.namelist())
    with zipfile.ZipFile(io.BytesIO(z.read('agent-studio.ui.zip'))) as ui:assert json.loads(ui.read('SOURCE.json'))['version']=='1.7'
    # Stop QA leases, archive both projects; leave evidence separate from actual teams.
    for pid in ('default',p):
        for c,t,node in ((a,at,'qa-owner'),(b,bt,'qa-worker')):call(c,'/api/agent/ping',{'mode':'executor','node':node,'accepting':False},t,pid)
        call(a,'/api/projects/'+pid,{'state':'archived'},at)
    result=dict(team_id=tid,project_id=p,latest_chat_isolated=True,device_not_executor=True,single_executor_handoff=True,old_owner_fenced=True,project_pause_resume=True,member_control_permissions=True,autonomous_reply_http=True,model='simulated',reply_deduplicated=True,client_manifest_matches=True,download_package_matches=True,qa_projects_archived=True)
    (OUT/'live-api-qa.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()
