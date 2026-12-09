# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Compare protected persistence snapshots without exporting credentials."""
import json
import sys
from pathlib import Path
import urllib.request
from backup_remote import remote

OUT=Path(__file__).parent/'backups/20261028/singlepage19'

def main():
    before=json.loads((OUT/('first-full-backup.json' if '--original' in sys.argv else 'full-backup.json')).read_text(encoding='utf-8'))
    source=r'''
import json,sqlite3,pathlib,subprocess
base=pathlib.Path('/www/wwwroot/199.7.140.33')
backup=pathlib.Path(BACKUP)
def data(path,sql):
 db=sqlite3.connect(path);rs=db.execute(sql).fetchall();db.close();return rs
now=base/'hub/storage/hub.sqlite3';old=backup/'storage/hub.sqlite3'
ident='SELECT id,name,role,token,relay_key,created_at FROM members ORDER BY id'
keys="SELECT key,value FROM config WHERE key IN ('cp_key','relay_secret','relay_url','planner_model','default_model','prices','deploy_site') ORDER BY key"
files='SELECT path,sha,content FROM files ORDER BY path'
done="SELECT id,status,progress FROM tasks WHERE status='done' ORDER BY id"
result={'legacy_member_tokens_unchanged':data(now,ident)==data(old,ident),
 'upstream_and_price_configuration_unchanged':data(now,keys)==data(old,keys),
 'legacy_repo_unchanged':data(now,files)==data(old,files),
 'completed_tasks_preserved':set(data(old,done)).issubset(data(now,done)),
 'hub_release':str((base/'hub/current').resolve()),
 'other_releases':{n:str((base/n/'current').resolve()) for n in ('relay','demo','hivemind')},
 'services':{str(n):subprocess.run(['systemctl','is-active',f'aidk-python-{n}.service'],capture_output=True,text=True).stdout.strip() for n in (55,56,57,58)}}
result['account_passwords_preserved']=data(base/'hub/storage/accounts.sqlite3','SELECT id,username,password FROM accounts ORDER BY id')==data(backup/'storage/accounts.sqlite3','SELECT id,username,password FROM accounts ORDER BY id')
prior=data(old,files);current={p:(sha,content) for p,sha,content in data(now,files)}
history=sqlite3.connect(now)
result['legacy_files_preserved_in_current_or_history']=all(current.get(p)==(sha,content) or history.execute('SELECT 1 FROM file_history WHERE path=? AND sha IS ? AND content IS ?',(p,sha,content)).fetchone() is not None for p,sha,content in prior)
result['legacy_paths_preserved']=all(p in current for p,sha,content in prior)
result['legacy_changed_files']=sum(current.get(p)!=(sha,content) for p,sha,content in prior)
history.close()
result['team_member_tokens_preserved']=all(data(base/'hub/storage'/p,ident)==data(backup/'storage'/p,ident) for p in [r['path'] for r in json.loads((backup/'manifest.json').read_text())['databases'] if len(r['path'].split('/'))==3 and r['path'].startswith('teams/') and r['path'].endswith('/hub.sqlite3')])
result['legacy_counts']={t:data(now,'SELECT COUNT(*) FROM '+t)[0][0] for t in ('members','tasks','files','usage')}
print(json.dumps(result))
'''.replace('BACKUP',repr(before['backup']))
    report=json.loads(remote(source))
    report['other_sites_unchanged']=report['other_releases']==before['other_releases']
    report['http']={}
    for port in (8024,8025,8026,8027):
        with urllib.request.urlopen(f'http://199.7.140.112:{port}/health',timeout=30) as r:report['http'][str(port)]=r.status
    (OUT/('persistence-audit-original.json' if '--original' in sys.argv else 'persistence-audit.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    assert all(report[k] for k in ('legacy_member_tokens_unchanged','upstream_and_price_configuration_unchanged','legacy_files_preserved_in_current_or_history','legacy_paths_preserved','completed_tasks_preserved','account_passwords_preserved','team_member_tokens_preserved','other_sites_unchanged'))
    assert all(v=='active' for v in report['services'].values())

if __name__=='__main__':main()
