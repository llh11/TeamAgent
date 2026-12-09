"""第 29 步：版本号单一来源、禁止写死版本号、自更新比较。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'client'), str(ROOT / 'deploy')]

import teamctl  # noqa: E402

VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
# 其他组件自身的版本号（Playwright MCP、Forge 引擎、Runner 守护进程、协议版本），不是产品版本
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', 'tests', 'backups', 'vendor', 'docs'}


def test_single_source():
    from teamagent_pkg import config
    import update_hub
    assert teamctl.VERSION == VERSION
    assert config.AGENT_VERSION == VERSION
    assert update_hub.current_version() == VERSION


def test_no_hardcoded_product_version():
    """产品版本号（当前 VERSION 与旧 2.6.1）不得写死在 .py/.js/.json 中；接口/协议/格式自身版本不在此列。"""
    lits = {VERSION, '2.6.1'}
    bad = []
    for p in ROOT.rglob('*'):
        if p.suffix not in ('.py', '.js', '.json') or SKIP_DIRS & set(p.parts):
            continue
        if p.name.endswith('.min.js') or p.name in ('package.json', 'package-lock.json', 'client_release.json'):
            continue
        text = p.read_text(encoding='utf-8', errors='ignore')
        for lit in lits:
            for q in ('"', "'"):
                if q + lit + q in text:
                    bad.append(f'{p.relative_to(ROOT)}: {lit}')
    assert not bad, bad


def test_old_261_upgrades_to_current(monkeypatch):
    monkeypatch.setattr(teamctl, 'executable_sha256', lambda: 'old')
    monkeypatch.setattr(teamctl, 'local_client_version', lambda: '2.6.1')
    assert teamctl.release_needs_update({'available': True, 'sha256': 'new', 'version': VERSION, 'build': 'abc1234'})


def test_same_version_different_build(monkeypatch):
    monkeypatch.setattr(teamctl, 'local_client_version', lambda: VERSION)
    info = {'available': True, 'sha256': 'new', 'version': VERSION, 'build': 'abc1234'}
    monkeypatch.setattr(teamctl, 'executable_sha256', lambda: 'new')
    assert not teamctl.release_needs_update(info)  # 同一个包不重复更新
    monkeypatch.setattr(teamctl, 'executable_sha256', lambda: 'other')
    assert not teamctl.release_needs_update(info)  # 同版本不同构建默认不降级/不重装
    assert teamctl.release_needs_update(dict(info, force=True))  # 需要时由服务端强制
