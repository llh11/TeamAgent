# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Authenticated read-only checks; keep member credentials on the server."""
import json
from pathlib import Path
from backup_remote import remote
SOURCE='''
import sqlite3,json,urllib.request,urllib.error
db=sqlite3.connect('/www/wwwroot/199.7.140.33/hub/storage/hub.sqlite3')
token=db.execute("SELECT token FROM members WHERE role='admin' ORDER BY id LIMIT 1").fetchone()[0];db.close()
result={}
for path in ('/api/agents','/api/agents/messages','/api/agents/experiences'):
 req=urllib.request.Request('http://127.0.0.1:8024'+path,headers={'Authorization':'Bearer '+token})
 with urllib.request.urlopen(req,timeout=15) as r:
  data=json.load(r);assert data.get('ok');result[path]={'status':r.status,'keys':sorted(data)}
try:
 urllib.request.urlopen('http://127.0.0.1:8024/api/agents',timeout=10)
 raise RuntimeError('Unauthenticated API unexpectedly accessible')
except urllib.error.HTTPError as e:assert e.code==401
result['unauthenticated_rejected']=True
print(json.dumps(result))
'''
if __name__=='__main__':
    report=json.loads(remote(SOURCE))
    (Path(__file__).parent/'backups/20261027/studio-upgrade/live-api-verification.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report))
