"""TeamAgent.exe self-update: swap script, version gate, sha cache, source-mode migration (no network)."""
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT / "client"), str(ROOT / "deploy")):
    if p not in sys.path:
        sys.path.insert(0, p)

import teamctl  # noqa: E402


def test_swap_script_ascii_env_and_retry():
    s = teamctl.build_swap_script()
    s.encode("ascii")
    for var in ("%TA_SRC%", "%TA_DST%", "%TA_PID%", "%TA_LOG%", "TA_ARGS"):
        assert var in s
    assert "timeout /t" not in s
    assert "GEQ 60" in s and "goto move" in s
    assert 'del /F /Q "%TA_SRC%"' in s
    assert s.index(":fail") < s.index(":launch")  # failure still restarts the old exe
    assert "\r\n" in s and "\n" not in s.replace("\r\n", "")


@pytest.mark.parametrize("remote,local,want", [
    ("2.6.5", "2.6.1", True), ("2.6.1", "2.6.1", False), ("2.6.0", "2.6.1", False),
    ("v2.10.0", "2.9.9", True), ("2.7", "2.6.9", True), ("nightly", "2.6.1", None), (None, "2.6.1", None),
])
def test_version_newer(remote, local, want):
    assert teamctl._version_newer(remote, local) is want


def test_release_needs_update(monkeypatch):
    monkeypatch.setattr(teamctl, "executable_sha256", lambda: "aaa")
    monkeypatch.setattr(teamctl, "local_client_version", lambda: "2.6.5")
    base = {"available": True, "sha256": "bbb"}
    assert teamctl.release_needs_update(dict(base, version="2.6.6"))
    assert not teamctl.release_needs_update(dict(base, version="2.6.4"))
    assert teamctl.release_needs_update(dict(base, version="2.6.4", force=True))
    assert teamctl.release_needs_update(dict(base, version="2.6.4"), force=True)
    assert teamctl.release_needs_update(dict(base, version="build-x"))  # sha fallback
    assert not teamctl.release_needs_update(dict(base, sha256="AAA", force=True))
    assert not teamctl.release_needs_update({"available": False, "sha256": "bbb"})


def test_executable_sha_cached_by_mtime_size(monkeypatch, tmp_path):
    exe = tmp_path / "中文 目录" / "TeamAgent.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"one")
    monkeypatch.setattr(teamctl, "is_frozen", lambda: True)
    monkeypatch.setattr(sys, "executable", str(exe))
    teamctl._EXE_SHA_CACHE.clear()
    first = teamctl.executable_sha256()
    assert first and len(teamctl._EXE_SHA_CACHE) == 1
    assert teamctl.executable_sha256() == first
    exe.write_bytes(b"second-version")
    assert teamctl.executable_sha256() != first


@pytest.mark.parametrize("manifest", [
    {"files": {}},
    {"files": None, "package_type": "exe"},
    {"files": {"x": "y"}, "package": {"package_type": "exe"}},
])
def test_source_mode_migration_message(monkeypatch, manifest):
    monkeypatch.setattr(teamctl, "call", lambda *a, **k: manifest)
    monkeypatch.setattr(teamctl, "NEEDS_EXE_MIGRATION", False)
    assert teamctl._selfupdate({"hub": "https://hub.example.cn/"}) == []
    assert "https://hub.example.cn/download/teamagent/windows" in teamctl.LAST_UPDATE_ERROR
    assert "下一步" in teamctl.LAST_UPDATE_ERROR
    assert teamctl.NEEDS_EXE_MIGRATION


def test_permission_message_is_chinese():
    msg = teamctl.install_dir_permission_message(r"C:\Program Files\TeamAgent")
    assert "没有写入权限" in msg and "可写目录" in msg


def test_build_read_version_fails_loudly(monkeypatch):
    import build_client_exe
    monkeypatch.setitem(sys.modules, "teamagent_pkg.config", types.ModuleType("teamagent_pkg.config"))
    with pytest.raises(RuntimeError):
        build_client_exe._read_version()
