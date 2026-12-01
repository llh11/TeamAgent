"""Protected release archive and consistent backups of every hub SQLite database."""
import json
from pathlib import Path
from backup_remote import remote

SOURCE = r'''
import pathlib,sqlite3,json,os,datetime,tarfile,hashlib
base=pathlib.Path('/www/wwwroot/199.7.140.33')
root=base/'hub'
release=(root/'current').resolve(strict=True)
assert release.is_relative_to(root/'releases')
backup=pathlib.Path('/root')/('project-hub-full-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
backup.mkdir(mode=0o700)
with tarfile.open(backup/'hub-release.tar.gz','w:gz') as tar:
 tar.add(release,arcname='hub',filter=lambda m: None if '/.venv' in m.name or '/__pycache__' in m.name else m)
info={'backup':str(backup),'release':str(release),'databases':[], 'other_releases':{name:str((base/name/'current').resolve()) for name in ('relay','demo','hivemind')}}
for path in sorted((root/'storage').rglob('*.sqlite3')):
 rel=path.relative_to(root/'storage');target=backup/'storage'/rel;target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
 src=sqlite3.connect(path);dst=sqlite3.connect(target);src.backup(dst);dst.close();src.close();target.chmod(0o600)
 info['databases'].append({'path':str(rel),'bytes':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()})
(backup/'manifest.json').write_text(json.dumps(info,indent=2))
for p in backup.iterdir():
 if p.is_file():p.chmod(0o600)
print(json.dumps(info))
'''

if __name__ == '__main__':
    report=json.loads(remote(SOURCE,timeout=180))
    target=Path(__file__).parent/'backups/20261027/full-backup.json'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
