# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Publish TeamAgent 1.9 UI / Forge 1.0 only to verified hub :8024 after drift and backup checks."""
import hashlib
import json
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OUT=HERE/'backups/20261028/twosurface19'
sys.path[:0]=[str(ROOT/'shared'),str(HERE)]
from backup_remote import remote
from backup_hub_full import SOURCE
from cpclient import CP,make_zip
from deploy_all import collect
from deploycheck import prepare_python_package


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    previous_path=OUT/'published.json' if '--follow-up' in sys.argv else HERE/'backups/20261028/singlepage19/published.json'
    previous=json.loads(previous_path.read_text(encoding='utf-8'))
    if '--follow-up' in sys.argv:
        (OUT/'first-published.json').write_bytes(previous_path.read_bytes())
        for name in ('full-backup.json','baseline.json'):
            (OUT/('first-'+name)).write_bytes((OUT/name).read_bytes())
    baseline=json.loads(remote("""import pathlib,hashlib,json
root=pathlib.Path('/www/wwwroot/199.7.140.33/hub/current').resolve(strict=True)
assert root.name.split('_')[1]==EXPECTED, 'Unexpected live release; investigate before publishing'
files={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and not any(x in p.relative_to(root).parts for x in ('.venv','__pycache__')) and p.suffix!='.pyc'}
print(json.dumps({'release':str(root),'files':files}))
""".replace('EXPECTED',repr(previous['version']))))
    (OUT/'baseline.json').write_text(json.dumps(baseline,indent=2),encoding='utf-8')
    baseline=json.loads((OUT/'baseline.json').read_text(encoding='utf-8'))
    check="""import pathlib,hashlib,json
root=(pathlib.Path('/www/wwwroot/199.7.140.33/hub/current')).resolve()
expected=EXPECTED
assert str(root)==expected['release'],'Production release changed; rebase before publishing'
drift=[n for n,h in expected['files'].items() if not (root/n).is_file() or hashlib.sha256((root/n).read_bytes()).hexdigest()!=h]
assert not drift,'Production files changed: '+str(drift)
print(json.dumps({'baseline_matches':True,'release':str(root)}))
""".replace('EXPECTED',repr(baseline))
    print(remote(check).decode().strip())
    cp=CP(json.loads((HERE/'config.json').read_text(encoding='utf-8'))['cloudpivot_key'],timeout=240)
    assert cp.verify(),'CloudPivot authentication failed'
    hub=next(s for s in cp.sites() if s['name']=='hub')
    assert (hub['id'],hub['port'],hub['runtime'])==(55,8024,'python'),'Unexpected site'
    backup=json.loads(remote(SOURCE,timeout=180))
    (OUT/'full-backup.json').write_text(json.dumps(backup,indent=2),encoding='utf-8')
    version=time.strftime('%m%d.%H%M%S')+'.twosurface19'
    extra={'shared/'+p.name:p.read_bytes() for p in (ROOT/'shared').glob('*.py')}
    extra['client_dist.zip']=make_zip(collect(str(ROOT/'client')))
    files,_=prepare_python_package(collect(str(ROOT/'hub'),extra))
    package=make_zip(files)
    ok,response=cp.deploy_package('hub',package,version,'python')
    result=dict(ok=ok,version=version,site_id=55,port=8024,backup=backup['backup'],previous_release=backup['release'],
                package_sha256=hashlib.sha256(package).hexdigest(),verified_url=response.get('verified_url'),message=response.get('message'))
    (OUT/'published.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
    assert ok,'Hub release failed'

if __name__=='__main__':main()
