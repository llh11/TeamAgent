"""Patch two frontend files on the backed-up live 8024 release."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OUT=HERE/'backups/20261027/hub-layout'
sys.path[:0]=[str(ROOT/'shared'),str(HERE)]
from backup_remote import remote
from backup_hub_full import SOURCE
from cpclient import CP,make_zip

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    cp=CP(json.loads((HERE/'config.json').read_text(encoding='utf-8'))['cloudpivot_key'],timeout=240)
    assert cp.verify(),'CloudPivot authentication failed'
    hub=next(s for s in cp.sites() if s['name']=='hub')
    assert (hub['id'],hub['port'],hub['runtime'])==(55,8024,'python')
    backup=json.loads(remote(SOURCE,timeout=180))
    (OUT/'full-backup.json').write_text(json.dumps(backup,indent=2),encoding='utf-8')
    # Reuse the exact live release rather than replacing unrelated source/client files.
    archive=base64.b64decode(remote("import pathlib,base64\nprint(base64.b64encode((pathlib.Path("+repr(backup['backup'])+")/'hub-release.tar.gz').read_bytes()).decode())",timeout=90))
    files={}
    with tarfile.open(fileobj=io.BytesIO(archive),mode='r:gz') as tar:
        for m in tar.getmembers():
            if m.isfile():
                assert m.name.startswith('hub/') and '..' not in Path(m.name).parts
                files[m.name[4:]]=tar.extractfile(m).read()
    before={n:hashlib.sha256(v).hexdigest() for n,v in files.items()}
    for name in ('web/index.html','web/style.css'):files[name]=(ROOT/'hub'/name).read_bytes()
    changed=[n for n,v in files.items() if hashlib.sha256(v).hexdigest()!=before[n]]
    assert sorted(changed)==['web/index.html','web/style.css'],changed
    version=time.strftime('%m%d.%H%M%S')+'.layoutfix'
    package=make_zip(files)
    success,response=cp.deploy_package('hub',package,version,'python')
    result=dict(ok=success,version=version,site_id=55,port=8024,changed=changed,previous_release=backup['release'],
                backup=backup['backup'],package_sha256=hashlib.sha256(package).hexdigest(),
                client_zip_unchanged=hashlib.sha256(files['client_dist.zip']).hexdigest()==before['client_dist.zip'],message=response.get('message'))
    (OUT/'published.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
    assert success,'Hub layout release failed'

if __name__=='__main__':main()
