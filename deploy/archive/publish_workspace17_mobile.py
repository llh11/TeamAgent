# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Publish the mobile layout follow-up against the verified 1.7 release."""
import hashlib
import json
from pathlib import Path
import publish_workspace17 as publisher
from backup_remote import remote


def main():
    previous = json.loads((publisher.OUT / 'published.json').read_text(encoding='utf-8'))
    destination = publisher.OUT / 'mobile-followup'
    destination.mkdir(exist_ok=True)
    baseline = json.loads(remote('''
import pathlib,hashlib,json
root=pathlib.Path('/www/wwwroot/199.7.140.33/hub/current').resolve(strict=True)
assert root.name.split('_')[1]==VERSION, 'Unexpected release'
files={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and not any(x in p.relative_to(root).parts for x in ('.venv','__pycache__')) and p.suffix!='.pyc'}
print(json.dumps({'release':str(root),'files':files}))
'''.replace('VERSION', repr(previous['version']))))
    # Only the intended CSS adjustment may differ from the deployed source.
    for relative, digest in baseline['files'].items():
        source = publisher.ROOT / 'hub' / relative
        if source.is_file() and relative != 'web/style.css':
            assert hashlib.sha256(source.read_bytes()).hexdigest() == digest, relative
    (destination / 'baseline.json').write_text(json.dumps(baseline, indent=2), encoding='utf-8')
    publisher.OUT = destination
    publisher.main()


if __name__ == '__main__':
    main()
