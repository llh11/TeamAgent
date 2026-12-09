# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Exercise the real hub deployment endpoint without exposing credentials."""
import json
from pathlib import Path
import time
import urllib.request
from backup_remote import remote

HERE = Path(__file__).resolve().parent


def main():
    snapshot_source = '''
import sqlite3,pathlib,hashlib,json
p=pathlib.Path('/www/wwwroot/199.7.140.33/demo/storage')
db=sqlite3.connect(p/'app.db')
digest=hashlib.sha256('\n'.join(db.iterdump()).encode()).hexdigest()
db.close()
print(json.dumps({'database':digest,'secret_key':hashlib.sha256((p/'.secret_key').read_bytes()).hexdigest()}))
'''
    before = json.loads(remote(snapshot_source.replace("'\n'", "'\\n'")))
    creds = json.loads((HERE / 'team_credentials.json').read_text(encoding='utf-8'))
    admin = next(m for m in creds['members'] if m['role'] == 'admin')
    base = creds['hub'].rstrip('/')
    def api(path, data=None):
        req = urllib.request.Request(base + path, data=json.dumps(data).encode() if data is not None else None,
                                     headers={'Authorization': 'Bearer ' + admin['token'], 'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)
    started = api('/api/deploy', {})
    jid = started['job_id']
    print('Deployment job:', jid, flush=True)
    last = None
    for _ in range(180):
        stream = api(f'/api/jobs/{jid}/stream')
        if stream.get('stage') != last:
            last = stream.get('stage')
            print(last, flush=True)
        job = stream['job']
        if job['state'] != 'running':
            print(json.dumps(job, ensure_ascii=False), flush=True)
            (HERE / 'backups/20261026/demo-verification.json').write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding='utf-8')
            if job['state'] != 'done':
                raise SystemExit(1)
            after = json.loads(remote(snapshot_source.replace("'\n'", "'\\n'")))
            persistence = {key: before[key] == after[key] for key in before}
            (HERE / 'backups/20261026/demo-persistence.json').write_text(json.dumps(persistence, indent=2), encoding='utf-8')
            print('Persistent data preserved:', json.dumps(persistence), flush=True)
            if not all(persistence.values()):
                raise RuntimeError('Demo persistent data changed during deployment; inspect before claiming preservation')
            return
        time.sleep(2)
    raise RuntimeError('Deployment still running after six minutes')


if __name__ == '__main__':
    main()
