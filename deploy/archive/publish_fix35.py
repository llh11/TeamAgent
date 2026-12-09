# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Publish the local-client startup fix (teamctl._alive crashed under Python 3.15 UTF-8 mode on GBK Windows) to hub :8024.
Only client_dist.zip is expected to change; installed clients pick it up through /client/manifest.
Dry run by default; pass --publish to back up and deploy. The CloudPivot key is read from CP_KEY, falling back to config.json."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / 'backups/20261110/fix35-release'
LAST = HERE / 'backups/20261103/onboard23-release/published.json'
sys.path[:0] = [str(ROOT / 'shared'), str(HERE)]
from backup_remote import remote  # noqa: E402
from backup_hub_full import SOURCE  # noqa: E402
from cpclient import CP, make_zip  # noqa: E402
from deploy_all import collect  # noqa: E402
from deploycheck import prepare_python_package  # noqa: E402

PREVIOUS = OUT / 'published.json'
EXPECTED = json.loads((PREVIOUS if PREVIOUS.is_file() else LAST).read_text(encoding='utf-8'))['version']
LIVE = """import pathlib,hashlib,json
root=pathlib.Path('/www/wwwroot/199.7.140.33/hub/current').resolve(strict=True)
assert root.name.split('_')[1]==EXPECTED,'Unexpected live release: '+root.name
files={str(p.relative_to(root)).replace('\\\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and not any(x in p.relative_to(root).parts for x in ('.venv','__pycache__')) and p.suffix!='.pyc'}
print(json.dumps({'release':str(root),'files':files}))
""".replace('EXPECTED', repr(EXPECTED))


def build():
    extra = {'shared/' + p.name: p.read_bytes() for p in (ROOT / 'shared').glob('*.py')}
    extra['client_dist.zip'] = make_zip(collect(str(ROOT / 'client')))
    files, _ = prepare_python_package(collect(str(ROOT / 'hub'), extra))
    return files


HUB = 'http://199.7.140.112:8024'


def http_compare():
    """Without the SSH key: compare the public client manifest and every publicly served hub file instead."""
    import urllib.request
    get = lambda p: urllib.request.urlopen(HUB + p, timeout=20).read()
    manifest = json.loads(get('/client/manifest'))['files']
    client = {n: hashlib.sha256((ROOT / 'client' / n).read_bytes()).hexdigest() for n in manifest}
    client_changed = sorted(n for n in manifest if client[n] != manifest[n])
    public = [('/s/' + p.name, p) for p in sorted((ROOT / 'hub/web').iterdir()) if p.is_file()]
    public += [('/manual', ROOT / 'hub/AGENTS.md'), ('/skill/teamctl/SKILL.md', ROOT / 'hub/skill/teamctl/SKILL.md')]
    hub_changed = sorted(u for u, p in public if hashlib.sha256(get(u)).digest() != hashlib.sha256(p.read_bytes()).digest())
    return dict(mode='http (no ssh key)', client_changed=client_changed, public_hub_changed=hub_changed, public_hub_checked=len(public))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    files = build()
    ssh = Path(remote.__globals__['SSH'][2]).is_file()
    if ssh:
        live = json.loads(remote(LIVE))
        local = {k.replace('\\', '/'): hashlib.sha256(v).hexdigest() for k, v in files.items()}
        changed = sorted(k for k in local if live['files'].get(k) != local[k])
        removed = sorted(k for k in live['files'] if k not in local and not k.startswith(('storage/', '.')))
        print(json.dumps({'live': live['release'], 'changed': changed, 'missing_locally': removed}, ensure_ascii=False, indent=1))
    else:
        diff = http_compare()
        print(json.dumps(diff, ensure_ascii=False, indent=1))
        assert diff['client_changed'] == ['teamctl.py'] and not diff['public_hub_changed'], 'Live differs beyond this fix; stop and review'
        changed = ['client_dist.zip']
    if '--publish' not in sys.argv:
        return
    cp = CP(os.environ.get('CP_KEY') or json.loads((HERE / 'config.json').read_text(encoding='utf-8'))['cloudpivot_key'], timeout=240)
    assert cp.verify(), 'CloudPivot authentication failed'
    hub = next(s for s in cp.sites() if s['name'] == 'hub')
    assert (hub['id'], hub['port'], hub['runtime']) == (55, 8024, 'python'), 'Unexpected site'
    # Hub data lives in site storage and survives deploys; CloudPivot keeps the previous version for rollback.
    backup = json.loads(remote(SOURCE, timeout=180)) if ssh else {'backup': None, 'release': hub.get('current_version')}
    (OUT / 'full-backup.json').write_text(json.dumps(backup, indent=2), encoding='utf-8')
    version = time.strftime('%m%d.%H%M%S') + '.fix35'
    package = make_zip(files)
    ok, response = cp.deploy_package('hub', package, version, 'python')
    result = dict(ok=ok, version=version, site_id=55, port=8024, backup=backup['backup'], previous_release=backup['release'], changed=changed,
                  package_sha256=hashlib.sha256(package).hexdigest(), verified_url=response.get('verified_url'), message=response.get('message'))
    (OUT / 'published.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))
    assert ok, 'Hub release failed: ' + str(response)[:300]


if __name__ == '__main__':
    main()
