# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Authenticated read-only production contract checks; credentials stay on server."""
import json
from pathlib import Path
from backup_remote import remote

OUT=Path(__file__).parent/'backups/20261028/workspace16'
SOURCE=r'''
import sqlite3,json,urllib.request,urllib.error,pathlib
base=pathlib.Path('/www/wwwroot/199.7.140.33/hub/storage')
result={}
for path in sorted(base.rglob('hub.sqlite3')):
 db=sqlite3.connect(path)
 token=db.execute("SELECT token FROM members WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
 if not token:db.close();continue
 summary={}
 for route in ('/api/overview','/api/agents','/api/agents/messages','/api/agents/experiences','/api/events','/api/chat','/api/logs','/api/repo/tree','/api/budget'):
  req=urllib.request.Request('http://127.0.0.1:8024'+route,headers={'Authorization':'Bearer '+token[0]})
  with urllib.request.urlopen(req,timeout=20) as r:
   data=json.load(r);assert data.get('ok')
   summary[route]={'status':r.status,'keys':sorted(data)}
   if route=='/api/overview':
    roster=data['overview']['members']
    assert all('device_online' in m and 'accepting' in m['agent'] for m in roster)
    runtime={mid for mid, in db.execute("SELECT DISTINCT member_id FROM agent_runtime WHERE accepting=1 AND seen>strftime('%s','now')-60")}
    assert all(not m['online'] or m['id'] in runtime for m in roster)
    summary['agent_device_separation']=True
 db.close();result[str(path.relative_to(base))]=summary
try:
 urllib.request.urlopen('http://127.0.0.1:8024/api/overview',timeout=10)
 raise AssertionError('Unauthenticated request accepted')
except urllib.error.HTTPError as e:assert e.code==401
result['unauthenticated_rejected']=True
print(json.dumps(result))
'''

if __name__=='__main__':
    report=json.loads(remote(SOURCE,timeout=180))
    (OUT/'live-api-verification.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(dict(ok=True,teams_checked=len(report)-1,unauthenticated_rejected=True)))
