"""2.6.1 源码版 -> 单文件 EXE 过渡：清单只替换 teamctl.py 为桥接版，其余沿用 2.6.1 原哈希。"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]

import app  # noqa: E402

BRIDGE = ROOT / 'hub' / 'legacy' / 'teamctl_bridge.py'
BASE = json.loads((ROOT / 'hub' / 'legacy' / 'manifest_261.json').read_text(encoding='utf-8'))


def test_manifest_covers_all_261_client_files():
    m = app.app.test_client().get('/client/manifest').get_json()
    assert m['package_type'] == 'exe'
    if not (m.get('package') or {}).get('available'):
        return  # 本地没有 TeamAgent.exe 时清单不下发文件
    assert set(m['files']) == set(BASE['files']) | {'teamctl.py'}
    assert m['files']['teamctl.py'] == hashlib.sha256(BRIDGE.read_bytes()).hexdigest()
    for name, digest in BASE['files'].items():
        assert m['files'][name] == digest, name


def test_bridge_served_and_other_sources_gone():
    c = app.app.test_client()
    r = c.get('/teamctl.py')
    assert r.status_code == 200 and r.data == BRIDGE.read_bytes()
    assert c.get('/teamagent.py').status_code == 410


def test_bridge_passes_261_validation():
    compile(BRIDGE.read_bytes().decode('utf-8-sig'), 'teamctl.py', 'exec')


def test_bridge_falls_back_to_bak(tmp_path):
    (tmp_path / 'teamctl.py').write_bytes(BRIDGE.read_bytes())
    (tmp_path / 'teamctl.py.bak').write_text('FALLBACK_OK = True\n', encoding='utf-8')
    home = tmp_path / 'home'
    (home / '.teamhub').mkdir(parents=True)
    env = dict(os.environ, USERPROFILE=str(home), HOME=str(home))  # 没有 config.json，迁移必然失败
    out = subprocess.run([sys.executable, '-c', 'import teamctl;print(teamctl.FALLBACK_OK)'], cwd=tmp_path, env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == 'True', out.stderr
    state = json.loads((home / '.teamhub' / 'exe-migrated.json').read_text(encoding='utf-8'))
    assert state.get('failed_at')
