# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Zero-model-call production checks, mutating only the named isolated QA team."""
import base64
import io
import json
from pathlib import Path
import time
import urllib.error
import urllib.request
import zipfile
from backup_remote import remote

HERE=Path(__file__).parent
OUT=HERE/'backups/20261027'
BASE='http://199.7.140.112:8024'


def call(path,token,body=None,expected=200):
    req=urllib.request.Request(BASE+path,data=json.dumps(body).encode() if body is not None else None,
          headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    try:r=urllib.request.urlopen(req,timeout=30)
    except urllib.error.HTTPError as e:r=e
    data=json.loads(r.read())
    assert r.status==expected,(path,r.status,data.get('error'))
    return data


def main():
    p=json.loads((HERE/'backups/20261026/accounts-live-private.json').read_text(encoding='utf-8'))
    tid,at,bt=p['team_id'],p['owner_token'],p['member_token']
    assert tid=='d7c28ea92aeced6447ec9d97528490b9'
    ov=call('/api/overview',at)['overview'];owner=next(m['id'] for m in ov['members'] if m['role']=='admin');worker=p['worker_id']
    before=call('/api/budget',at)['budget']['spent']

    def sql(source):
        prefix=f'''import sqlite3,time,json,pathlib
path=pathlib.Path('/www/wwwroot/199.7.140.33/hub/storage/teams/{tid}/hub.sqlite3')
assert path.parent.name=='{tid}'
db=sqlite3.connect(path)
assert json.loads(db.execute("SELECT value FROM config WHERE key='project_name'").fetchone()[0])=='功能验收团队'
'''
        return json.loads(remote(prefix+source+"\ndb.commit()\nprint(json.dumps(result))\n"))

    def ping(token):call('/api/agent/ping',token,dict(host='isolated-qa',mode='cli',ver='qa-1.3'))
    def fixture(label,status='doing',age=10):
        return sql(f"""now=time.time()
task=db.execute('INSERT INTO tasks(title,detail,assignee,status,progress,owns,created_at,started_at,assignment_locked) VALUES(?,?,?,?,?,?,?,?,1)',('调度验收：{label}','只测试调度，不调用模型',{worker},'{status}',65,json.dumps(['qa-recovery/{label}/']),now-{age},now-{age})).lastrowid
result={{'id':task}}
""")['id']
    def wait_move(task):
        start=time.monotonic()
        while time.monotonic()-start<25:
            t=call(f'/api/tasks/{task}',at)['task']
            if t['assignee']==owner:return t,round(time.monotonic()-start,2)
            time.sleep(2)
        raise AssertionError('watchdog did not reassign '+str(task))
    def finish(task):call(f'/api/tasks/{task}/progress',at,{'status':'done','note':'隔离调度验收完成'})

    ping(at);ping(bt)
    task=fixture('受阻即调度')
    call(f'/api/tasks/{task}/progress',bt,{'status':'blocked','note':'隔离验收：模拟测试失败'})
    t,delay=wait_move(task)
    assert t['status']=='todo' and t['progress']==65 and t['owns']==['qa-recovery/受阻即调度/']
    for path,body in [(f'/api/tasks/{task}/start',{}),(f'/api/tasks/{task}/progress',{'status':'done'}),('/api/logs',{'task_id':task,'text':'旧端测试日志'}),('/api/repo/push',{'task_id':task,'files':[{'path':'qa-recovery/受阻即调度/main.py','content_b64':base64.b64encode(b'bad').decode()}]})]:
        call(path,bt,body,403)
    assert task in [t['id'] for t in call('/api/tasks/ready',at)['tasks']]
    finish(task)
    report={'blocked_immediate':True,'blocked_delay_s':delay,'old_owner_start_progress_log_push_403':True,'new_owner_ready':True,'preserved_progress_and_owns':True}
    # Only task reads are polled below; they never invoke the recovery scanner.
    task=fixture('离线自动接手',age=20)
    sql(f"db.execute('UPDATE presence SET seen=? WHERE member_id=?',(time.time()-95,{worker}))\nresult={{'aged':True}}")
    t,delay=wait_move(task);assert '离线' in t['recovery_note'];finish(task)
    report.update(offline_watchdog=True,offline_delay_s=delay)
    ping(bt);ping(at)
    task=fixture('停滞自动接手',age=185)
    t,delay=wait_move(task);assert '3 分钟' in t['recovery_note'];finish(task)
    report.update(stall_watchdog=True,stall_delay_s=delay)
    sql("db.execute('UPDATE presence SET seen=?',(time.time()-95,))\nresult={'aged':True}")
    task=fixture('等待可用成员','blocked')
    start=time.monotonic()
    while time.monotonic()-start<25:
        t=call(f'/api/tasks/{task}',at)['task']
        if '暂无' in t['recovery_note']:break
        time.sleep(2)
    assert t['assignee']==worker and '暂无' in t['recovery_note']
    ping(at);t,delay=wait_move(task);finish(task)
    report.update(wait_reason_visible=True,new_candidate_triggers_recovery=True)
    call(f'/api/tasks/{p["task_id"]}/reassign',bt,{},403)
    call('/api/admin/recover',bt,{},403)
    call(f'/api/tasks/{p["task_id"]}/reassign',at,{'assignee':worker,'note':'准备浏览器按钮验收'})
    report['manual_member_403']=True
    # Existing tokens/configuration and downloadable client remain usable.
    original=json.loads((HERE/'team_credentials.json').read_text(encoding='utf-8'))
    ot=next(m['token'] for m in original['members'] if m['role']=='admin')
    assert call('/api/overview',ot)['team_id']=='legacy'
    req=urllib.request.Request(BASE+'/api/me/installer?os=win',headers={'Authorization':'Bearer '+ot})
    with urllib.request.urlopen(req,timeout=30) as r:assert r.status==200 and len(r.read())>300
    with urllib.request.urlopen(BASE+'/client.zip',timeout=30) as r:z=zipfile.ZipFile(io.BytesIO(r.read()))
    assert b'AGENT_VERSION = "1.3"' in z.read('teamagent.py')
    assert call('/api/budget',at)['budget']['spent']==before==0
    report.update(legacy_token_and_installer=True,client_version='1.3',model_spend_cny=0)
    sql("db.execute('DELETE FROM presence WHERE host=\"isolated-qa\"')\nresult={'test_heartbeats_cleared':True}")
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/'recovery-live.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
