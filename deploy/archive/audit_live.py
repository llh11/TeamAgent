# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Read-only release and persistence checks; output contains no credentials."""
import json
from pathlib import Path
import urllib.request
from backup_remote import remote

SOURCE = '''
import json,sqlite3,pathlib,subprocess
base=pathlib.Path('/www/wwwroot/199.7.140.33')
db=sqlite3.connect(base/'hub/storage/hub.sqlite3')
result={'counts':{t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ('members','tasks','files','usage')},
        'spent':db.execute('SELECT SUM(spent_cny) FROM members').fetchone()[0],
        'billing_statuses':db.execute('SELECT billing_status,COUNT(*),SUM(cost) FROM usage GROUP BY billing_status').fetchall(),
        'releases':{name:str((base/name/'current').resolve()) for name in ('hub','relay','demo')},
        'services':{str(n):subprocess.run(['systemctl','is-active',f'aidk-python-{n}.service'],capture_output=True,text=True).stdout.strip() for n in (55,56,58)}}
db.close()
outbox=sqlite3.connect(base/'relay/storage/billing-outbox.sqlite3')
result['billing_outbox_pending']=outbox.execute('SELECT COUNT(*) FROM pending').fetchone()[0]
outbox.close()
result['demo_storage_files']=[p.name for p in (base/'demo/storage').iterdir()]
print(json.dumps(result))
'''


def main():
    report=json.loads(remote(SOURCE))
    report['http']={}
    for url in ('http://199.7.140.112/', 'http://199.7.140.112:8024/health',
                'http://199.7.140.112:8025/health','http://199.7.140.112:8027/health',
                'http://199.7.140.112:8027/'):
        with urllib.request.urlopen(url, timeout=30) as response:
            report['http'][url]={'status':response.status,'content_type':response.headers.get('Content-Type')}
    target=Path(__file__).parent/'backups/20261026/live-audit.json'
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
