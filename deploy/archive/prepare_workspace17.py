# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Verify the deployment identity and record source drift without exporting secrets."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'shared'), str(ROOT/'deploy')]
from cpclient import CP
from backup_remote import remote

OUT = ROOT/'deploy/backups/20261028/workspace17'
OUT.mkdir(parents=True, exist_ok=True)
cp = CP(json.loads((ROOT/'deploy/config.json').read_text(encoding='utf-8'))['cloudpivot_key'])
sites = [{k:s.get(k) for k in ('id','name','port','runtime','current_version')} for s in cp.sites() if s['name'] in ('hub','relay','demo')]
assert any(s['name']=='hub' and (s['id'],s['port'],s['runtime'])==(55,8024,'python') for s in sites)
source = '''
import pathlib,json,hashlib
root=pathlib.Path('/www/wwwroot/199.7.140.33/hub/current').resolve()
files={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and p.suffix in ('.py','.js','.css','.html','.md') and '.venv' not in p.parts and '__pycache__' not in p.parts}
print(json.dumps(dict(release=str(root),files=files)))
'''
baseline = json.loads(remote(source))
(OUT/'baseline.json').write_text(json.dumps(baseline,indent=2),encoding='utf-8')
drift = [n for n,h in baseline['files'].items() if (ROOT/'hub'/n).is_file() and hashlib.sha256((ROOT/'hub'/n).read_bytes()).hexdigest()!=h]
print(json.dumps(dict(sites=sites,release=baseline['release'],local_differences=drift),ensure_ascii=False))
