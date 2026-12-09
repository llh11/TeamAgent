# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Publish the site admin backend, per-team model relay and landing updates: hub :8024 and relay.
Dry run by default; pass --publish to back up both services and deploy. Pass --claim to (re)create the one-time
site-admin claim code in hub storage (printed once). The CloudPivot key is read from CP_KEY, falling back to config.json."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / 'backups/20261103/onboard23-release'
LAST = HERE / 'backups/20261103/platform22-release/published.json'
sys.path[:0] = [str(ROOT / 'shared'), str(HERE)]
from backup_remote import remote  # noqa: E402
from backup_hub_full import SOURCE  # noqa: E402
from cpclient import CP, make_zip  # noqa: E402
from deploy_all import collect  # noqa: E402
from deploycheck import prepare_python_package  # noqa: E402

BASE = '/www/wwwroot/199.7.140.33'
PREVIOUS = OUT / 'published.json'
EXPECTED = json.loads((PREVIOUS if PREVIOUS.is_file() else LAST).read_text(encoding='utf-8'))['version']
LIVE = """import pathlib,hashlib,json
root=pathlib.Path('BASE/hub/current').resolve(strict=True)
assert root.name.split('_')[1]==EXPECTED,'Unexpected live release: '+root.name
files={str(p.relative_to(root)).replace('\\\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and not any(x in p.relative_to(root).parts for x in ('.venv','__pycache__')) and p.suffix!='.pyc'}
relay=pathlib.Path('BASE/relay/current').resolve(strict=True)
rfiles={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in relay.iterdir() if p.is_file()}
print(json.dumps({'release':str(root),'files':files,'relay':str(relay),'relay_files':rfiles,'relay_boot':(relay/'relay.json').read_text()}))
""".replace('EXPECTED', repr(EXPECTED)).replace('BASE', BASE)
RELAY_BACKUP = """import pathlib,tarfile,datetime,json
base=pathlib.Path('BASE/relay')
rel=(base/'current').resolve(strict=True)
out=pathlib.Path('/root')/('relay-backup-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'.tar.gz')
with tarfile.open(out,'w:gz') as t:
    t.add(rel,arcname='release',filter=lambda m: None if '/.venv' in m.name or '__pycache__' in m.name else m)
    t.add(base/'storage',arcname='storage')
out.chmod(0o600)
print(json.dumps({'backup':str(out),'release':str(rel)}))
""".replace('BASE', BASE)
CLAIM = """import pathlib,os
p=pathlib.Path('BASE/hub/storage/site-admin.code')
p.write_text('CODE'); st=os.stat(p.parent); os.chown(p,st.st_uid,st.st_gid); os.chmod(p,0o600)   # 与 hub 进程同一用户可读
print('ok')
""".replace('BASE', BASE)


def build_hub():
    extra = {'shared/' + p.name: p.read_bytes() for p in (ROOT / 'shared').glob('*.py')}
    extra['client_dist.zip'] = make_zip(collect(str(ROOT / 'client')))
    files, _ = prepare_python_package(collect(str(ROOT / 'hub'), extra))
    return files


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    live = json.loads(remote(LIVE))
    files = build_hub()
    local = {k.replace('\\', '/'): hashlib.sha256(v).hexdigest() for k, v in files.items()}
    changed = sorted(k for k in local if live['files'].get(k) != local[k])
    removed = sorted(k for k in live['files'] if k not in local and not k.startswith(('storage/', '.')))
    relay_files = collect(str(ROOT / 'relay'), {'relay.json': live['relay_boot'].encode()})   # 沿用线上的 hub 地址与中转密钥
    relay_local = {k: hashlib.sha256(v).hexdigest() for k, v in relay_files.items()}
    relay_changed = sorted(k for k in relay_local if live['relay_files'].get(k) != relay_local[k])
    print(json.dumps({'live': live['release'], 'changed': changed, 'missing_locally': removed,
                      'relay_live': live['relay'], 'relay_changed': relay_changed}, ensure_ascii=False, indent=1))
    if '--publish' in sys.argv:
        cp = CP(os.environ.get('CP_KEY') or json.loads((HERE / 'config.json').read_text(encoding='utf-8'))['cloudpivot_key'], timeout=240)
        assert cp.verify(), 'CloudPivot authentication failed'
        sites = {s['name']: s for s in cp.sites()}
        hub = sites['hub']
        assert (hub['id'], hub['port'], hub['runtime']) == (55, 8024, 'python'), 'Unexpected hub site'
        assert 'relay' in sites, 'relay site missing'
        backup = json.loads(remote(SOURCE, timeout=180))
        relay_backup = json.loads(remote(RELAY_BACKUP, timeout=180))
        (OUT / 'full-backup.json').write_text(json.dumps(dict(hub=backup, relay=relay_backup), indent=2), encoding='utf-8')
        version = time.strftime('%m%d.%H%M%S') + '.onboard23'
        package = make_zip(files)
        ok, response = cp.deploy_package('hub', package, version, 'python')
        result = dict(ok=ok, version=version, site_id=55, port=8024, backup=backup['backup'], previous_release=backup['release'], changed=changed,
                      package_sha256=hashlib.sha256(package).hexdigest(), verified_url=response.get('verified_url'), message=response.get('message'))
        assert ok, 'Hub release failed: ' + str(response)[:300]
        rok, rresp = cp.deploy_package('relay', make_zip(relay_files), version, 'python') if relay_changed else (True, {'message': 'relay unchanged, skipped'})
        result.update(relay_ok=rok, relay_backup=relay_backup['backup'], relay_previous=relay_backup['release'], relay_message=rresp.get('message'),
                      relay_url=rresp.get('verified_url'))
        (OUT / 'published.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(result, ensure_ascii=False))
        assert rok, 'Relay release failed: ' + str(rresp)[:300]
    if '--claim' in sys.argv:
        code = secrets.token_urlsafe(12)
        print(remote(CLAIM.replace('CODE', code), timeout=60).decode().strip())
        print('SITE_ADMIN_CLAIM_CODE=' + code)


if __name__ == '__main__':
    main()
