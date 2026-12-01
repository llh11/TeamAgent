"""Publish only hub :8024, with a protected backup and exact site checks."""
import hashlib
import json
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OUT=HERE/'backups/20261027/studio-upgrade'
sys.path[:0]=[str(ROOT/'shared'),str(HERE)]
from backup_remote import remote
from backup_hub_full import SOURCE
from cpclient import CP,make_zip
from deploy_all import collect
from deploycheck import prepare_python_package


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    cp=CP(json.loads((HERE/'config.json').read_text(encoding='utf-8'))['cloudpivot_key'],timeout=240)
    if not cp.verify():
        raise RuntimeError('CloudPivot authentication failed')
    hub=next(s for s in cp.sites() if s['name']=='hub')
    assert (hub['id'],hub['port'],hub['runtime'])==(55,8024,'python'),'Unexpected production site'
    version=time.strftime('%m%d.%H%M%S')+'.studio15'
    backup=json.loads(remote(SOURCE,timeout=180))
    backup_text=json.dumps(backup,indent=2)
    (OUT/('full-backup-'+version+'.json')).write_text(backup_text,encoding='utf-8')
    if not (OUT/'full-backup.json').exists():
        (OUT/'full-backup.json').write_text(backup_text,encoding='utf-8')
    extra={'shared/'+p.name:p.read_bytes() for p in (ROOT/'shared').glob('*.py')}
    extra['client_dist.zip']=make_zip(collect(str(ROOT/'client')))
    files,_=prepare_python_package(collect(str(ROOT/'hub'),extra))
    package=make_zip(files)
    result={'version':version,'site_id':55,'port':8024,'package_sha256':hashlib.sha256(package).hexdigest(),
            'backup':backup['backup'],'previous_release':backup['release']}
    ok,response=cp.deploy_package('hub',package,version,'python')
    result['ok']=ok
    result['verified_url']=response.get('verified_url')
    result['message']=response.get('message')
    report_text=json.dumps(result,ensure_ascii=False,indent=2)
    (OUT/('published-'+version+'.json')).write_text(report_text,encoding='utf-8')
    (OUT/'published.json').write_text(report_text,encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
    if not ok:
        raise RuntimeError('Hub design release failed')


if __name__=='__main__':main()
