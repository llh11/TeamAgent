"""Create protected server backups before replacing the two project services."""
import json
import os
from pathlib import Path
import subprocess

SSH_KEY = os.environ.get("TEAMHUB_SSH_KEY", "")
SSH_TARGET = os.environ.get("TEAMHUB_SSH_TARGET", "")
SSH = (["ssh", *(["-i", SSH_KEY] if SSH_KEY else []), "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=15", SSH_TARGET])


def remote(source, timeout=90):
    if not SSH_TARGET:
        raise RuntimeError("请先通过环境变量 TEAMHUB_SSH_TARGET（及可选 TEAMHUB_SSH_KEY）指定远程服务器")
    r = subprocess.run(SSH + ["python3 -"], input=source.encode(), capture_output=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace")[-2000:])
    return r.stdout


def main():
    source = '''
import pathlib,sqlite3,json,os,datetime,tarfile
base=pathlib.Path('/www/wwwroot/199.7.140.33')
backup=pathlib.Path('/root')/('project-hub-backup-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
backup.mkdir(mode=0o700)
info={'backup':str(backup),'sites':{}}
for name in ('hub','relay'):
 root=base/name
 release=(root/'current').resolve(strict=True)
 assert release.is_relative_to(root/'releases')
 with tarfile.open(backup/(name+'-release.tar.gz'),'w:gz') as tar:
  tar.add(release,arcname=name,filter=lambda member: None if '/.venv/' in member.name or member.name.endswith('/.venv') or '/__pycache__/' in member.name else member)
 if name=='hub':
  src=sqlite3.connect(root/'storage/hub.sqlite3'); dst=sqlite3.connect(backup/'hub.sqlite3');src.backup(dst);dst.close()
  counts={table:src.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in ('members','tasks','files','usage')}
  amount=src.execute('SELECT COALESCE(SUM(spent_cny),0) FROM members').fetchone()[0]
  src.close()
  info['before_counts']=counts;info['before_spent']=amount
 else:
  with tarfile.open(backup/'relay-storage.tar.gz','w:gz') as tar:tar.add(root/'storage',arcname='relay-storage')
 info['sites'][name]={'release':str(release)}
for p in backup.iterdir():p.chmod(0o600)
(backup/'manifest.json').write_text(json.dumps(info,indent=2));(backup/'manifest.json').chmod(0o600)
print(json.dumps(info))
'''
    info = json.loads(remote(source))
    out = Path(__file__).parent / "backups" / "20261026" / "remote-backup.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False))


if __name__ == '__main__':
    main()
