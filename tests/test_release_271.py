"""TeamAgent 2.7.1 Git pilot bridge E2E, event ordering, multi-project & unbind tests."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
HUB_DIR = ROOT / "hub"
for p in (str(ROOT), str(HUB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as hub_app
import git_bridge
import store


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    storage = tmp_path / "hub_storage"
    storage.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CLOUDPIVOT_STORAGE", str(storage))
    monkeypatch.setattr(store, "STORAGE", str(storage), raising=False)
    monkeypatch.setattr(store, "DB_PATH", str(storage / "hub.sqlite3"), raising=False)
    monkeypatch.setattr(store, "_ready", False, raising=False)
    monkeypatch.setattr(store, "_tenant_ready", set(), raising=False)
    hub_app.app.config["TESTING"] = True
    client = hub_app.app.test_client()

    monkeypatch.setenv("SETUP_KEY", "setup-key-271-strong-secret")
    r = client.post(
        "/api/setup",
        json={
            "setup_key": "setup-key-271-strong-secret",
            "project_name": "2.7.1 研发试点项目A",
            "relay_url": "https://relay.example.test",
            "relay_secret": "relay-secret-271-strong-key",
            "members": [
                {"name": "项目管理员", "role": "admin", "skills": "架构,终审"},
                {"name": "研发成员甲", "role": "member", "skills": "后端,测试"},
            ],
        },
    )
    assert r.status_code == 200, r.get_data(as_text=True)
    by_name = {m["name"]: m for m in r.get_json()["members"]}
    return {"tmp": tmp_path, "storage": storage, "client": client, "members": by_name}


def _hdr(token, project_id="default", node=None, run=None):
    h = {"Authorization": f"Bearer {token}", "X-Project-ID": project_id}
    if node:
        h["X-Agent-Node"] = node
    if run:
        h["X-Task-Run"] = run
    return h


def _post_webhook(client, webhook_path, secret, payload_dict, delivery_id):
    raw = json.dumps(payload_dict, ensure_ascii=False).encode("utf-8")
    sig = "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return client.post(
        webhook_path,
        data=raw,
        headers={"X-Hub-Signature-256": sig, "X-GitHub-Delivery": delivery_id, "Content-Type": "application/json"},
    )


def _init_temp_git_repo(repo_dir: Path):
    git_bin = shutil.which("git")
    assert git_bin, "git binary required for temporary repo acceptance"
    repo_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, GIT_AUTHOR_NAME="Pilot Dev", GIT_AUTHOR_EMAIL="dev@pilot.test",
               GIT_COMMITTER_NAME="Pilot Dev", GIT_COMMITTER_EMAIL="dev@pilot.test")
    subprocess.run([git_bin, "init", "-b", "main"], cwd=repo_dir, env=env, check=True, capture_output=True)
    (repo_dir / "README.md").write_text("# Pilot Demo Repo\n", encoding="utf-8")
    subprocess.run([git_bin, "add", "README.md"], cwd=repo_dir, env=env, check=True, capture_output=True)
    subprocess.run([git_bin, "commit", "-m", "chore: initial commit"], cwd=repo_dir, env=env, check=True, capture_output=True)
    return git_bin, env


def _commit_on_branch(git_bin, env, repo_dir: Path, branch: str, rel_file: str, content: str, msg: str, create=False):
    if create:
        subprocess.run([git_bin, "checkout", "-b", branch], cwd=repo_dir, env=env, check=True, capture_output=True)
    else:
        subprocess.run([git_bin, "checkout", branch], cwd=repo_dir, env=env, check=True, capture_output=True)
    fp = repo_dir / rel_file
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text(content, encoding="utf-8")
    subprocess.run([git_bin, "add", rel_file], cwd=repo_dir, env=env, check=True, capture_output=True)
    subprocess.run([git_bin, "commit", "-m", msg], cwd=repo_dir, env=env, check=True, capture_output=True)
    sha = subprocess.run([git_bin, "rev-parse", "HEAD"], cwd=repo_dir, env=env, check=True, capture_output=True, text=True).stdout.strip()
    return sha


def _pass_264_acceptance(client, tid, admin, alice, owns_prefix):
    """Run real 2.6.4 structured acceptance: accept_items + file push + agent-review pass + done."""
    h_adm = _hdr(admin["token"])
    h_ali = _hdr(alice["token"], node="ali-node", run="ali-run")
    client.post("/api/agent/ping", headers=h_ali, json={"mode": "executor", "accepting": True, "node": "ali-node"})
    store.run("UPDATE tasks SET assignee=?, review_required=1 WHERE id=?", (alice["id"], tid))
    ai_r = client.post(
        f"/api/tasks/{tid}/accept-items",
        headers=h_adm,
        json={"accept_items": [{"id": "req-code", "text": "交付实现文件", "path": owns_prefix + "fix.py", "kind": "file", "required": True}]},
    )
    assert ai_r.status_code == 200, ai_r.get_data(as_text=True)
    assert client.post(f"/api/tasks/{tid}/start", headers=h_ali, json={}).status_code == 200
    blob = b"def fix():\n    return True\n"
    push_r = client.post(
        "/api/repo/push",
        headers=h_ali,
        json={"task_id": tid, "files": [{"path": owns_prefix + "fix.py", "content_b64": base64.b64encode(blob).decode(), "base_rev": 0}]},
    )
    assert push_r.status_code == 200, push_r.get_data(as_text=True)
    rev = push_r.get_json()["accepted"][0]["rev"]
    chk_sha = hashlib.sha256(b"pytest passed").hexdigest()
    rev_r = client.post(
        f"/api/tasks/{tid}/agent-review",
        headers=h_ali,
        json={
            "verification": [{"check_id": "chk-1", "command": "pytest -q", "exit": 0, "output_sha256": chk_sha}],
            "checks": [{"item_id": "req-code", "path": owns_prefix + "fix.py", "rev": rev, "check_sha256": chk_sha, "verdict": "pass", "evidence": "ok"}],
        },
    )
    assert rev_r.status_code == 200 and rev_r.get_json()["result"]["verdict"] == "pass"
    done_r = client.post(f"/api/tasks/{tid}/progress", headers=h_ali, json={"status": "done", "note": "2.6.4 验收通过"})
    assert done_r.status_code == 200 and done_r.get_json()["ok"]


def test_temp_repo_full_lifecycle_idempotency_ordering_and_two_deliveries(isolated_env):
    client = isolated_env["client"]
    admin = isolated_env["members"]["项目管理员"]
    alice = isolated_env["members"]["研发成员甲"]
    repo_url = "https://github.example.test/pilot-org/demo-repo"

    # 1. 管理员配置 GitHub 接入并轮换密钥
    cfg_r = client.post(
        "/api/git/config",
        headers=_hdr(admin["token"]),
        json={"enabled": True, "provider": "github", "repo_url": repo_url, "default_branch": "main", "rotate_secret": True},
    )
    assert cfg_r.status_code == 200, cfg_r.get_data(as_text=True)
    cfg = cfg_r.get_json()["config"]
    secret = cfg["webhook_secret"]
    webhook = cfg["webhook_path"]

    # 2. 初始化真实临时 Git 仓库
    repo_dir = isolated_env["tmp"] / "temp_pilot_repo"
    git_bin, env = _init_temp_git_repo(repo_dir)

    # 3. 事件序列 1：外部 Issue #101 打开 -> 生成站内任务 #1
    issue_101 = {
        "action": "opened",
        "repository": {"html_url": repo_url},
        "issue": {"number": 101, "title": "Fix auth timeout", "body": "Timeout under load", "html_url": f"{repo_url}/issues/101", "updated_at": "2026-12-03T10:00:00Z"},
    }
    r1 = _post_webhook(client, webhook, secret, issue_101, "del-issue-101")
    assert r1.status_code == 200 and r1.get_json()["synced"] == "issue_created"
    tid1 = r1.get_json()["task_id"]
    ext_issue_key = r1.get_json()["external_key"]
    assert ext_issue_key == "github:github.example.test/pilot-org/demo-repo#101"

    # 4. 事件序列 2：重复投递同一 delivery_id -> 幂等忽略，不重复建任务/事件
    events_before = len(store.rows("SELECT id FROM events WHERE task_id=?", (tid1,)))
    r_dup = _post_webhook(client, webhook, secret, issue_101, "del-issue-101")
    assert r_dup.status_code == 200 and r_dup.get_json()["duplicate"] is True
    assert len(store.rows("SELECT id FROM events WHERE task_id=?", (tid1,))) == events_before

    # 5. 在临时仓库创建任务特性分支并提交两次真实 commit (sha1 -> sha2)
    branch1 = git_bridge.task_branch_name(tid1, "Fix auth timeout")
    sha1 = _commit_on_branch(git_bin, env, repo_dir, branch1, "issues/github-101/fix.py", "def fix(): return False\n", "wip: first attempt", create=True)
    sha2 = _commit_on_branch(git_bin, env, repo_dir, branch1, "issues/github-101/fix.py", "def fix(): return True\n", "fix: resolve auth timeout", create=False)

    # 6. 事件序列 3 & 4：PR #11 打开 @ sha1 + CI failure @ sha1
    pr_open_sha1 = {
        "action": "opened",
        "repository": {"html_url": repo_url},
        "pull_request": {"number": 11, "title": f"Fix #{tid1}", "head": {"ref": branch1, "sha": sha1}, "html_url": f"{repo_url}/pull/11", "updated_at": "2026-12-03T10:05:00Z"},
    }
    assert _post_webhook(client, webhook, secret, pr_open_sha1, "del-pr-11-v1").status_code == 200
    ci_fail_sha1 = {
        "repository": {"html_url": repo_url},
        "check_run": {"name": "pytest-ci", "head_sha": sha1, "conclusion": "failure", "html_url": f"{repo_url}/runs/1", "completed_at": "2026-12-03T10:06:00Z", "check_suite": {"head_branch": branch1}},
    }
    assert _post_webhook(client, webhook, secret, ci_fail_sha1, "del-ci-sha1").status_code == 200

    # 7. 事件序列 5 & 6：PR #11 更新 @ sha2 (10:10) + CI success @ sha2 (10:11)
    pr_sync_sha2 = {
        "action": "synchronize",
        "repository": {"html_url": repo_url},
        "pull_request": {"number": 11, "title": f"Fix #{tid1}", "head": {"ref": branch1, "sha": sha2}, "html_url": f"{repo_url}/pull/11", "updated_at": "2026-12-03T10:10:00Z"},
    }
    assert _post_webhook(client, webhook, secret, pr_sync_sha2, "del-pr-11-v2").status_code == 200
    ci_pass_sha2 = {
        "repository": {"html_url": repo_url},
        "check_run": {"name": "pytest-ci", "head_sha": sha2, "conclusion": "success", "html_url": f"{repo_url}/runs/2", "completed_at": "2026-12-03T10:11:00Z", "check_suite": {"head_branch": branch1}},
    }
    assert _post_webhook(client, webhook, secret, ci_pass_sha2, "del-ci-sha2").status_code == 200

    # 8. 事件序列 7：乱序迟到事件（PR 旧时间戳 10:03 @ sha1）-> 必须被忽略，保留最新 sha2 状态
    pr_late_stale = {
        "action": "opened",
        "repository": {"html_url": repo_url},
        "pull_request": {"number": 11, "title": f"Fix #{tid1}", "head": {"ref": branch1, "sha": sha1}, "html_url": f"{repo_url}/pull/11", "updated_at": "2026-12-03T10:03:00Z"},
    }
    r_stale = _post_webhook(client, webhook, secret, pr_late_stale, "del-pr-11-late")
    assert r_stale.status_code == 200 and r_stale.get_json()["stale"] is True
    pr_link = next(x for x in client.get(f"/api/git/links?task_id={tid1}&kind=pr", headers=_hdr(admin["token"])).get_json()["links"])
    assert pr_link["head_sha"] == sha2

    # 9. 事件序列 8：外部 PR 合并 & Issue 关闭 -> 仅作外部证据，站内任务仍未 done，且未过 2.6.4 验收前禁止签核
    pr_merged = {
        "action": "closed",
        "repository": {"html_url": repo_url},
        "pull_request": {"number": 11, "merged": True, "head": {"ref": branch1, "sha": sha2}, "html_url": f"{repo_url}/pull/11", "updated_at": "2026-12-03T10:15:00Z"},
    }
    assert _post_webhook(client, webhook, secret, pr_merged, "del-pr-11-merge").status_code == 200
    assert store.row("SELECT status FROM tasks WHERE id=?", (tid1,))["status"] == "todo"
    early_signoff = client.post(f"/api/git/tasks/{tid1}/signoff", headers=_hdr(admin["token"]), json={"require_ci_pass": True})
    assert early_signoff.status_code == 409

    # 10. 完成 2.6.4 结构化验收后，管理员执行人工终审签核 -> 生成首次合格交付记录 (#1)
    _pass_264_acceptance(client, tid1, admin, alice, "issues/github-101/")
    sign1 = client.post(f"/api/git/tasks/{tid1}/signoff", headers=_hdr(admin["token"]), json={"require_ci_pass": True, "note": "首次试点签核通过"})
    assert sign1.status_code == 200, sign1.get_data(as_text=True)
    rec1 = sign1.get_json()["record"]
    assert rec1["delivery_seq"] == 1
    assert rec1["elapsed_from_connect_sec"] is not None and rec1["elapsed_from_connect_sec"] >= 0
    assert rec1["pull_request"]["head_sha"] == sha2
    assert rec1["ci_status"] == "success"
    assert len(rec1["ci_checks"]) == 1 and rec1["ci_checks"][0]["head_sha"] == sha2  # 只绑定当前提交 sha2 的 CI
    assert rec1["backlink"]["url"] == f"{repo_url}/issues/101"

    # 11. 第二次交付（Issue #102 -> PR #12 -> CI -> 2.6.4 验收 -> 交付序号 #2）
    issue_102 = {
        "action": "opened",
        "repository": {"html_url": repo_url},
        "issue": {"number": 102, "title": "Add rate limit", "body": "Protect API", "html_url": f"{repo_url}/issues/102", "updated_at": "2026-12-03T11:00:00Z"},
    }
    tid2 = _post_webhook(client, webhook, secret, issue_102, "del-issue-102").get_json()["task_id"]
    branch2 = git_bridge.task_branch_name(tid2, "Add rate limit")
    subprocess.run([git_bin, "checkout", "main"], cwd=repo_dir, env=env, check=True, capture_output=True)
    sha3 = _commit_on_branch(git_bin, env, repo_dir, branch2, "issues/github-102/fix.py", "def limit(): return 60\n", "feat: add rate limit", create=True)
    _post_webhook(client, webhook, secret, {
        "action": "opened", "repository": {"html_url": repo_url},
        "pull_request": {"number": 12, "head": {"ref": branch2, "sha": sha3}, "html_url": f"{repo_url}/pull/12", "updated_at": "2026-12-03T11:05:00Z"},
    }, "del-pr-12")
    _post_webhook(client, webhook, secret, {
        "repository": {"html_url": repo_url},
        "check_run": {"name": "pytest-ci", "head_sha": sha3, "conclusion": "success", "html_url": f"{repo_url}/runs/3", "completed_at": "2026-12-03T11:06:00Z", "check_suite": {"head_branch": branch2}},
    }, "del-ci-sha3")
    _pass_264_acceptance(client, tid2, admin, alice, "issues/github-102/")
    sign2 = client.post(f"/api/git/tasks/{tid2}/signoff", headers=_hdr(admin["token"]), json={"require_ci_pass": True, "note": "第二次交付签核通过"})
    assert sign2.status_code == 200
    assert sign2.get_json()["delivery_seq"] == 2

    # 导出交付记录（JSON 与 Markdown）
    exp_json = client.get("/api/git/deliveries/export", headers=_hdr(admin["token"])).get_json()
    assert exp_json["count"] == 2
    exp_md = client.get("/api/git/deliveries/export?fmt=md", headers=_hdr(admin["token"]))
    assert exp_md.status_code == 200 and "Fix auth timeout" in exp_md.get_data(as_text=True) and "Add rate limit" in exp_md.get_data(as_text=True)


def test_multiproject_same_task_id_override_retry_and_disconnect_history(isolated_env):
    client = isolated_env["client"]
    admin = isolated_env["members"]["项目管理员"]
    repo_a = "https://github.example.test/pilot-org/repo-a"
    repo_b = "https://github.example.test/pilot-org/repo-b"

    # 项目 A 配置
    cfg_a = client.post("/api/git/config", headers=_hdr(admin["token"], "default"),
                        json={"enabled": True, "provider": "github", "repo_url": repo_a, "rotate_secret": True}).get_json()["config"]
    # 创建项目 B 并配置独立仓库
    pid_b = client.post("/api/projects", headers=_hdr(admin["token"], "default"), json={"name": "研发试点项目B"}).get_json()["project_id"]
    cfg_b = client.post("/api/git/config", headers=_hdr(admin["token"], pid_b),
                        json={"enabled": True, "provider": "github", "repo_url": repo_b, "rotate_secret": True}).get_json()["config"]

    # 两项目各自收到同名同号 Issue #7 -> 各自生成任务 #1，互不串扰
    ra = _post_webhook(client, cfg_a["webhook_path"], cfg_a["webhook_secret"], {
        "action": "opened", "repository": {"html_url": repo_a},
        "issue": {"number": 7, "title": "Shared task name", "html_url": f"{repo_a}/issues/7"},
    }, "del-proj-a-7")
    rb = _post_webhook(client, cfg_b["webhook_path"], cfg_b["webhook_secret"], {
        "action": "opened", "repository": {"html_url": repo_b},
        "issue": {"number": 7, "title": "Shared task name", "html_url": f"{repo_b}/issues/7"},
    }, "del-proj-b-7")
    assert ra.status_code == 200 and "task_id" in ra.get_json(), (ra.status_code, ra.get_data(as_text=True))
    assert rb.status_code == 200 and "task_id" in rb.get_json(), (rb.status_code, rb.get_data(as_text=True))
    assert ra.get_json()["task_id"] == rb.get_json()["task_id"] == 1
    assert ra.get_json()["external_key"] != rb.get_json()["external_key"]

    # 管理员手动纠正链接 + 稳定外部 ID 检索
    ov = client.post(
        "/api/git/links/override",
        headers=_hdr(admin["token"], "default"),
        json={"provider": "github", "kind": "pr", "task_id": 1, "external_key": "github:github.example.test/pilot-org/repo-a!88",
              "url": f"{repo_a}/pull/88", "branch": "task/1-manual-fix", "head_sha": "deadbeef1234", "note": "人工纠偏"},
    )
    assert ov.status_code == 200
    found = client.get("/api/git/links?q=repo-a!88", headers=_hdr(admin["token"], "default")).get_json()["links"]
    assert len(found) == 1 and found[0]["head_sha"] == "deadbeef1234"

    # 模拟失败投递（仓库不匹配 -> 403 记录 failed）后，管理员更新配置并重试成功
    bad_wh = _post_webhook(client, cfg_a["webhook_path"], cfg_a["webhook_secret"], {
        "action": "opened", "repository": {"html_url": "https://github.example.test/pilot-org/repo-new"},
        "issue": {"number": 9, "title": "After migration", "html_url": "https://github.example.test/pilot-org/repo-new/issues/9"},
    }, "del-retry-9")
    assert bad_wh.status_code == 403
    client.post("/api/git/config", headers=_hdr(admin["token"], "default"), json={"repo_url": "https://github.example.test/pilot-org/repo-new"})
    ret = client.post("/api/git/deliveries/del-retry-9/retry", headers=_hdr(admin["token"], "default"), json={})
    assert ret.status_code == 200 and ret.get_json()["retried"] is True and ret.get_json()["task_id"]

    # 解除接入后：新 Webhook 被 403 拒绝，但历史关联与交付导出仍可读
    disc = client.post("/api/git/disconnect", headers=_hdr(admin["token"], "default"), json={})
    assert disc.status_code == 200 and disc.get_json()["disconnected"] is True
    after_wh = _post_webhook(client, cfg_a["webhook_path"], cfg_a["webhook_secret"], {
        "action": "opened", "repository": {"html_url": "https://github.example.test/pilot-org/repo-new"},
        "issue": {"number": 10, "title": "Should reject", "html_url": "https://github.example.test/pilot-org/repo-new/issues/10"},
    }, "del-after-disc")
    assert after_wh.status_code == 403
    hist_links = client.get("/api/git/links", headers=_hdr(admin["token"], "default")).get_json()["links"]
    assert len(hist_links) >= 2
    hist_exp = client.get("/api/git/deliveries/export", headers=_hdr(admin["token"], "default"))
    assert hist_exp.status_code == 200
