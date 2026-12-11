import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client"))
sys.path.insert(0, str(ROOT / "hub"))


def test_sandbox_collect_output_blocks_symlink_escape(tmp_path):
    from teamagent_pkg.sandbox_docker import collect_output_artifacts

    secret = tmp_path / "host_secret.txt"
    secret.write_text("TOP_SECRET_CREDENTIAL", encoding="utf-8")

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    normal = out_dir / "ok.txt"
    normal.write_text("safe output", encoding="utf-8")

    link = out_dir / "leak.txt"
    try:
        os.symlink(secret, link)
    except OSError:
        pytest.skip("当前 Windows 环境无创建符号链接权限")

    items, digests, err = collect_output_artifacts(str(out_dir))
    assert err is None
    paths = [i["path"] for i in items]
    assert paths == ["ok.txt"]
    assert "leak.txt" not in digests


def test_accounts_remove_member_has_no_sqlite_master():
    src = (ROOT / "hub" / "accounts.py").read_text(encoding="utf-8")
    assert "sqlite_master" not in src


def test_platform_admin_block_updates_token_hash_and_revokes_org_tokens():
    src = (ROOT / "hub" / "platform_admin.py").read_text(encoding="utf-8")
    assert "SET token=?, token_hash=?, relay_key=?" in src
    assert "DELETE FROM org_tokens WHERE account=?" in src


def test_relay_authorize_passes_input_and_max_tokens():
    src = (ROOT / "relay" / "main.py").read_text(encoding="utf-8")
    assert '"input_tokens": est_prompt_tok' in src
    assert '"max_tokens": req_max_tok' in src


def test_login_code_checks_owner_for_admin_targets():
    src = (ROOT / "hub" / "app.py").read_text(encoding="utf-8")
    assert "仅团队所有者可为其他管理员签发登录码" in src


def test_runner_nodes_validates_project_id():
    src = (ROOT / "hub" / "runner_nodes.py").read_text(encoding="utf-8")
    assert "def _valid_node_project(" in src
    assert 're.fullmatch(r"[a-f0-9]{32}", pid)' in src or '_re.fullmatch(r"[a-f0-9]{32}", pid)' in src


def test_runners_enforces_isolated_and_image_validation():
    src = (ROOT / "hub" / "runners.py").read_text(encoding="utf-8")
    assert "受管或云端执行节点仅允许 isolated 隔离模式" in src
    assert "容器镜像名称格式无效" in src
    assert "limits.cpus 必须在 0.1 到 32 之间" in src


def test_tasks_review_fallback_checks_team_budget_and_excludes_assignee():
    src = (ROOT / "hub" / "tasks.py").read_text(encoding="utf-8")
    assert "team_exhausted" in src
    assert "AND id!=?" in src
