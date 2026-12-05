"""TeamAgent 2.6.5 release acceptance & regression tests."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
HUB_DIR = ROOT / "hub"
CLIENT_DIR = ROOT / "client"
RELAY_DIR = ROOT / "relay"
for p in (str(ROOT), str(HUB_DIR), str(CLIENT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as hub_app
import admin as hub_admin
import jobs as hub_jobs
import llm as hub_llm
import paper_work
import papers
import store
import teamagent
import teamctl
import agent_skills
import agent_studio
from teamagent_pkg.agent_runtime import (
    load_pending_done_store,
    pending_done_path,
    pending_record_key,
)


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    storage = tmp_path / "hub_storage"
    storage.mkdir(parents=True, exist_ok=True)
    home = tmp_path / "client_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CLOUDPIVOT_STORAGE", str(storage))
    monkeypatch.setattr(store, "STORAGE", str(storage), raising=False)
    monkeypatch.setattr(store, "DB_PATH", str(storage / "hub.sqlite3"), raising=False)
    monkeypatch.setattr(store, "_ready", False, raising=False)
    monkeypatch.setattr(store, "_tenant_ready", set(), raising=False)
    monkeypatch.setattr(teamctl, "HOME", str(home), raising=False)
    monkeypatch.setattr(teamctl, "CFG", str(home / "config.json"), raising=False)
    monkeypatch.setattr(teamagent, "ACFG", str(home / "agent.json"), raising=False)
    hub_app.app.config["TESTING"] = True
    return {"tmp": tmp_path, "storage": storage, "home": home, "client": hub_app.app.test_client()}


def _setup_team(client, setup_key="setup-key-265-strong-secret"):
    r = client.post(
        "/api/setup",
        json={
            "setup_key": setup_key,
            "project_name": "2.6.5 验收项目",
            "relay_url": "https://relay.example.test",
            "relay_secret": "relay-secret-265-strong-key",
            "members": [
                {"name": "管理员", "role": "admin", "skills": "规划,审核"},
                {"name": "甲同学", "role": "member", "skills": "开发,实验"},
                {"name": "乙同学", "role": "member", "skills": "开发,写作"},
            ],
        },
    )
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()
    assert data["ok"] is True
    by_name = {m["name"]: m for m in data["members"]}
    return by_name


def _hdr(token, project_id=None):
    h = {"Authorization": f"Bearer {token}"}
    if project_id:
        h["X-Project"] = project_id
    return h


def _make_hub_bridge(client):
    """Bridge teamagent.Agent.call() directly to Flask test_client with project header."""
    calls = []

    def _bridge(cfg, path, body=None):
        calls.append((cfg.get("project_id", "default"), path, body))
        headers = _hdr(cfg["token"], cfg.get("project_id", "default"))
        if body is None:
            resp = client.get(path, headers=headers)
        else:
            resp = client.post(path, json=body, headers=headers)
        try:
            return resp.get_json()
        except Exception:
            return None

    return _bridge, calls


def _create_task(title, assignee, owns=("src/",), accept="完成验收", project_id="default"):
    with store.project_scope(project_id):
        return store.run(
            "INSERT INTO tasks(title,detail,assignee,priority,est_min,deps,owns,accept,created_at) VALUES(?,?,?,5,30,'[]',?,?,?)",
            (title, title, assignee, json.dumps(list(owns)), accept, time.time()),
        )


# ---------- 1. Studio 待同步持久化、对账重试（请求丢失 / 回执丢失 / 改派 / 切项目 / 同任务号） ----------

def test_pending_done_request_never_reached_hub_and_restart_reconcile(isolated_env, monkeypatch):
    client = isolated_env["client"]
    monkeypatch.setenv("SETUP_KEY", "setup-key-265-strong-secret")
    members = _setup_team(client)
    alice = members["甲同学"]

    # 创建并领取任务
    tid = _create_task("实现待同步模块", alice["id"], owns=("src/",))
    sr = client.post(f"/api/tasks/{tid}/start", headers=_hdr(alice["token"]), json={})
    assert sr.status_code == 200 and sr.get_json()["ok"]

    cfg = {"hub": "http://hub.test", "token": alice["token"], "project_id": "default", "dir": str(isolated_env["tmp"] / "work_a")}
    Path(cfg["dir"]).mkdir(parents=True, exist_ok=True)
    bridge, calls = _make_hub_bridge(client)

    # 模拟首次汇报失败（请求未到达 Hub），落盘 pending_done.json
    a1 = teamagent.Agent({}, lambda _m: None)
    a1._task_owners = {tid: alice["id"]}
    rec = a1.record_pending_done(cfg, tid, "实现待同步模块", "本地测试全部通过", task={"id": tid, "assignee": alice["id"], "owns": ["src/"]})
    assert rec["project_id"] == "default"
    assert rec["task_id"] == tid
    assert rec["run_id"]
    assert pending_done_path().is_file()
    assert rec["key"] in load_pending_done_store()

    # 模拟 Studio 重启：全新 Agent 实例启动对账并重试
    a2 = teamagent.Agent({}, lambda _m: None)
    a2.call = bridge
    outcomes = a2.reconcile_pending_done(cfg)
    assert len(outcomes) == 1
    assert outcomes[0]["outcome"] == "synced_done"
    assert a2.stats["done"] == 1
    assert load_pending_done_store() == {}

    # 再次对账不会重复入账
    outcomes2 = a2.reconcile_pending_done(cfg)
    assert outcomes2 == []
    assert a2.stats["done"] == 1
    t_after = client.get(f"/api/tasks/{tid}", headers=_hdr(alice["token"])).get_json()["task"]
    assert t_after["status"] == "done"


def test_pending_done_hub_already_completed_ack_lost_no_double_post(isolated_env, monkeypatch):
    client = isolated_env["client"]
    monkeypatch.setenv("SETUP_KEY", "setup-key-265-strong-secret")
    members = _setup_team(client)
    alice = members["甲同学"]

    tid = _create_task("回执丢失任务", alice["id"], owns=("mod/",))
    assert client.post(f"/api/tasks/{tid}/start", headers=_hdr(alice["token"]), json={}).get_json()["ok"]
    # Hub 实际已经完成，但客户端没收到回执
    assert client.post(f"/api/tasks/{tid}/progress", headers=_hdr(alice["token"]), json={"status": "done", "note": "已完成"}).get_json()["ok"]

    cfg = {"hub": "http://hub.test", "token": alice["token"], "project_id": "default", "dir": str(isolated_env["tmp"] / "work_b")}
    Path(cfg["dir"]).mkdir(parents=True, exist_ok=True)
    a1 = teamagent.Agent({}, lambda _m: None)
    a1._task_owners = {tid: alice["id"]}
    a1.record_pending_done(cfg, tid, "回执丢失任务", "已完成")

    bridge, calls = _make_hub_bridge(client)
    a2 = teamagent.Agent({}, lambda _m: None)
    a2.call = bridge
    outcomes = a2.reconcile_pending_done(cfg)
    assert outcomes == [{"task_id": tid, "project_id": "default", "outcome": "reconciled_already_done"}]
    assert a2.stats["done"] == 1
    assert load_pending_done_store() == {}
    # 确认没有再次 POST /progress
    assert not any(path.endswith("/progress") for _, path, _ in calls)


def test_pending_done_project_isolation_same_task_id_and_reassignment(isolated_env, monkeypatch):
    client = isolated_env["client"]
    monkeypatch.setenv("SETUP_KEY", "setup-key-265-strong-secret")
    members = _setup_team(client)
    admin = members["管理员"]
    alice = members["甲同学"]
    bob = members["乙同学"]

    # 项目 A (default) 任务 #1
    t_a = _create_task("项目A任务", alice["id"], owns=("a/",), project_id="default")
    # 创建项目 B，任务同样是 #1
    pr = client.post("/api/projects", headers=_hdr(admin["token"]), json={"name": "项目B"})
    pr_j = pr.get_json()
    pid_b = pr_j.get("project_id") or pr_j.get("id") or (pr_j.get("project") or {}).get("id")
    assert pid_b, pr_j
    t_b = _create_task("项目B同号任务", alice["id"], owns=("b/",), project_id=pid_b)
    assert t_a == t_b  # 两项目任务号相同

    cfg_a = {"hub": "http://hub.test", "token": alice["token"], "project_id": "default", "dir": str(isolated_env["tmp"] / "wa")}
    cfg_b = {"hub": "http://hub.test", "token": alice["token"], "project_id": pid_b, "dir": str(isolated_env["tmp"] / "wb")}
    Path(cfg_a["dir"]).mkdir(parents=True, exist_ok=True)
    Path(cfg_b["dir"]).mkdir(parents=True, exist_ok=True)

    a1 = teamagent.Agent({}, lambda _m: None)
    a1._task_owners = {t_a: alice["id"]}
    rec_a = a1.record_pending_done(cfg_a, t_a, "项目A任务", "A已完成")

    # 切到项目 B 对账：绝不触碰项目 A 的记录，也绝不把项目 B 的 #1 标为 done
    bridge, _ = _make_hub_bridge(client)
    a_b = teamagent.Agent({}, lambda _m: None)
    a_b.call = bridge
    assert a_b.reconcile_pending_done(cfg_b) == []
    assert rec_a["key"] in load_pending_done_store()
    tb_state = client.get(f"/api/tasks/{t_b}", headers=_hdr(alice["token"], pid_b)).get_json()["task"]
    assert tb_state["status"] == "todo"

    # 项目 A 的任务被改派给乙同学后，回到项目 A 对账应清理旧待同步记录，不能入账
    bob_hdr = {**_hdr(bob["token"], "default"), "X-Agent-Node": "bob-node", "X-Task-Run": "bob-run"}
    client.post(
        "/api/agent/ping",
        headers=bob_hdr,
        json={"mode": "executor", "accepting": True, "node": "bob-node"},
    )
    rr = client.post(
        f"/api/tasks/{t_a}/reassign",
        headers=_hdr(admin["token"], "default"),
        json={"assignee": bob["id"], "note": "改派给乙"},
    )
    assert rr.status_code == 200 and rr.get_json()["ok"], rr.get_data(as_text=True)

    a_a = teamagent.Agent({}, lambda _m: None)
    a_a.call = bridge
    outcomes = a_a.reconcile_pending_done(cfg_a)
    assert outcomes == [{"task_id": t_a, "project_id": "default", "outcome": "dropped_stale"}]
    assert a_a.stats["done"] == 0
    assert load_pending_done_store() == {}
    ta_state = client.get(f"/api/tasks/{t_a}", headers=_hdr(bob["token"], "default")).get_json()["task"]
    assert ta_state["assignee"] == bob["id"]
    assert ta_state["status"] == "todo"


def test_studio_stop_and_quit_release_busy_and_preserve_disk_pending(isolated_env):
    studio = agent_studio.Studio(home=isolated_env["home"])
    cfg = {"hub": "http://hub.test", "token": "tok-1", "project_id": "default", "dir": str(isolated_env["tmp"] / "ws")}
    Path(cfg["dir"]).mkdir(parents=True, exist_ok=True)
    agent = teamagent.Agent({}, lambda _m: None)
    agent.executor_ping = lambda *a, **kw: None
    agent.running[7] = "待同步任务"
    agent.active_owns[7] = ["src/"]
    agent.record_pending_done(cfg, 7, "待同步任务", "已完成")

    studio.team = agent
    studio.agents[agent.parent_id] = agent
    dead_thread = threading.Thread(target=lambda: None)
    dead_thread.start()
    dead_thread.join()
    studio.threads[agent.parent_id] = dead_thread

    # 停止前 busy 为 True
    assert studio.busy() is True
    assert studio.team_running() is True

    # 停止后立即释放内存忙碌状态，但磁盘 pending_done.json 保留供恢复
    studio.action("stop", {"id": agent.parent_id})
    assert studio.busy() is False
    assert studio.team_running() is False
    assert pending_record_key(cfg, 7, "default") in load_pending_done_store()

    st = studio.state()
    assert st["busy"] is False
    assert len(st["pending_sync"]) == 1
    assert st["pending_sync"][0]["task_id"] == 7

    # 退出时同样干净释放
    studio.action("quit", {})
    assert studio.closed.is_set() is True


# ---------- 2. 云端起草失败转本地接手、防重复抢回、已有成果/审核记录恢复 ----------

def test_cloud_draft_failure_handoff_no_regrab_and_artifact_recovery(isolated_env, monkeypatch):
    client = isolated_env["client"]
    monkeypatch.setenv("SETUP_KEY", "setup-key-265-strong-secret")
    members = _setup_team(client)
    admin = members["管理员"]
    alice = members["甲同学"]

    pid = papers.create_paper({"title": "2.6.5 云端起草接手测试", "goal": "验证失败退避与恢复", "auto_draft": True, "template": False}, admin["id"])
    sr = client.post(
        f"/api/papers/{pid}/sections",
        headers=_hdr(admin["token"]),
        json={"title": "方法设计", "brief": "给出方法与公式", "owner": alice["id"], "mode": "ai", "dispatch": False},
    )
    assert sr.status_code == 200, sr.get_data(as_text=True)
    sr_j = sr.get_json()
    sid = sr_j.get("section_id") or (sr_j.get("section") or {}).get("id") or sr_j.get("id")
    p = papers._paper(pid)
    s = papers._section(sid)
    paper_work.ensure_writing_task(p, s, admin["id"])
    wlink = paper_work.writing_link(pid, sid)
    tid = wlink["ref_id"]

    # 模拟首次云端起草失败
    now = time.time()
    sug1 = store.run(
        "INSERT INTO paper_suggestions(section_id,kind,state,base_rev,requested_by,created) VALUES(?,'draft','running',0,?,?)",
        (sid, alice["id"], now),
    )
    store.run("UPDATE tasks SET status='doing', cloud_draft=? WHERE id=?", (sug1, tid))
    from papers.ai_assist import _finish_cloud_draft
    res1 = _finish_cloud_draft(tid, store.row("SELECT * FROM paper_suggestions WHERE id=?", (sug1,)), error="上游 503 暂不可用")
    assert res1["state"] == "failed"
    assert res1["handoff_state"] == "backoff"

    # link_states 暴露可解释的 backoff 状态
    ls1 = next(x for x in paper_work.link_states(pid) if x["ref_id"] == tid)
    assert ls1["cloud_state"] == "failed"
    assert ls1["handoff_state"] == "backoff"
    assert "503" in ls1["cloud_error"]
    assert ls1["retry_after"] > now

    # 退避期间 start_cloud_draft 不重复抢回
    assert paper_work.start_cloud_draft() is None

    # 连续第 2 次失败进入 manual_retry，即使时间过去也不再自动抢回
    sug2 = store.run(
        "INSERT INTO paper_suggestions(section_id,kind,state,base_rev,requested_by,created) VALUES(?,'draft','running',0,?,?)",
        (sid, alice["id"], now - 4000),
    )
    store.run("UPDATE paper_suggestions SET created=? WHERE id=?", (now - 4000, sug1))
    store.run("UPDATE tasks SET status='doing', cloud_draft=? WHERE id=?", (sug2, tid))
    res2 = _finish_cloud_draft(tid, store.row("SELECT * FROM paper_suggestions WHERE id=?", (sug2,)), error="上游连接超时")
    assert res2["handoff_state"] == "manual_retry"
    assert paper_work.start_cloud_draft() is None

    ls2 = next(x for x in paper_work.link_states(pid) if x["ref_id"] == tid)
    assert ls2["handoff_state"] == "manual_retry"

    # 本地 Agent 接手任务：先提交成功产出 draft.md 与通过审核记录
    start_r = client.post(f"/api/tasks/{tid}/start", headers=_hdr(alice["token"]), json={})
    assert start_r.status_code == 200 and start_r.get_json()["ok"]
    ls_local = next(x for x in paper_work.link_states(pid) if x["ref_id"] == tid)
    assert ls_local["handoff_state"] == "local_handoff"

    draft_path = wlink["prefix"] + "draft.md"
    store.run(
        "INSERT INTO files(path,rev,sha,size,content,author,task_id,updated_at,deleted) VALUES(?,1,?,?,?, ?,?,?,0)",
        (draft_path, "a" * 64, 48, "这是本地已生成的真实章节初稿内容，用于恢复验证。".encode("utf-8"), alice["id"], tid, time.time()),
    )
    store.run(
        "UPDATE tasks SET status='todo', started_at=NULL, review_result=? WHERE id=?",
        (json.dumps({"verdict": "pass", "summary": "已通过独立验收"}, ensure_ascii=False), tid),
    )

    # 已有成功成果与通过审核记录时，start_cloud_draft 不抢回；/retry-draft 直接恢复完成
    assert paper_work.start_cloud_draft() is None
    rec_r = client.post(f"/api/papers/sections/{sid}/retry-draft", headers=_hdr(alice["token"]), json={"mode": "auto"})
    assert rec_r.status_code == 200, rec_r.get_data(as_text=True)
    rec_data = rec_r.get_json()
    assert rec_data["ok"] is True
    assert rec_data["recovered"] is True
    assert rec_data["source"] == "artifact"
    assert rec_data["review_passed"] is True
    sec_after = papers._section(sid)
    assert "本地已生成的真实章节初稿" in sec_after["content"]


# ---------- 3. 本地插件正常调用与危险命令拦截 ----------

def test_local_plugin_normal_call_and_dangerous_blocked(isolated_env):
    home = isolated_env["home"]
    wdir = isolated_env["tmp"] / "plug_work"
    wdir.mkdir(parents=True, exist_ok=True)
    pdir = home / "plugins" / "demo-plug"
    pdir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": "demo-plug",
        "name": "Demo Plugin",
        "description": "测试本地插件正常调用",
        "tools": [
            {
                "name": "hello",
                "description": "输出问候",
                "command": "echo plugin-ok-265",
            },
            {
                "name": "evil",
                "description": "危险命令测试",
                "command": "rm -rf /",
            },
        ],
    }
    (pdir / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    agent_skills.toggle_plugin(str(home), "demo-plug", True)

    res = agent_skills.run_plugin_tool(str(home), str(wdir), "demo-plug", "hello", "world")
    assert res["exit"] == 0, res
    assert "plugin-ok-265" in res["output"]

    with pytest.raises(ValueError, match="危险命令"):
        agent_skills.run_plugin_tool(str(home), str(wdir), "demo-plug", "evil", "")


# ---------- 4. A2A 获准身份基础交互与权限守卫 ----------

def test_a2a_authorized_basic_flow_and_auth_guard(isolated_env, monkeypatch):
    client = isolated_env["client"]
    monkeypatch.setenv("SETUP_KEY", "setup-key-265-strong-secret")
    members = _setup_team(client)
    alice = members["甲同学"]
    bob = members["乙同学"]

    # 未认证拒绝
    unauth = client.post("/a2a", json={"jsonrpc": "2.0", "id": 1, "method": "tasks/send", "params": {"message": {"parts": [{"text": "测试"}]}}})
    assert unauth.status_code == 401

    # 获准身份正常发送、查询、取消
    send_r = client.post(
        "/a2a",
        headers=_hdr(alice["token"]),
        json={
            "jsonrpc": "2.0",
            "id": "req-1",
            "method": "tasks/send",
            "params": {"message": {"parts": [{"text": "A2A 基础任务\n完成最小协议交互验证"}]}},
        },
    )
    assert send_r.status_code == 200, send_r.get_data(as_text=True)
    send_j = send_r.get_json()
    assert "result" in send_j and send_j["result"]["id"]
    a2a_tid = send_j["result"]["id"]

    get_r = client.post(
        "/a2a",
        headers=_hdr(alice["token"]),
        json={"jsonrpc": "2.0", "id": "req-2", "method": "tasks/get", "params": {"id": a2a_tid}},
    )
    assert get_r.status_code == 200
    assert get_r.get_json()["result"]["id"] == a2a_tid

    # 其他普通成员不能取消甲的任务
    forbid_r = client.post(
        "/a2a",
        headers=_hdr(bob["token"]),
        json={"jsonrpc": "2.0", "id": "req-3", "method": "tasks/cancel", "params": {"id": a2a_tid}},
    )
    assert forbid_r.status_code == 403 or "error" in forbid_r.get_json()

    # 甲本人可以取消
    cancel_r = client.post(
        "/a2a",
        headers=_hdr(alice["token"]),
        json={"jsonrpc": "2.0", "id": "req-4", "method": "tasks/cancel", "params": {"id": a2a_tid}},
    )
    assert cancel_r.status_code == 200
    assert cancel_r.get_json()["result"]["status"]["state"] == "canceled"


# ---------- 5. 干净初始化、幂等重试保数据、模型探测成功与失败 ----------

def test_clean_setup_idempotent_retry_and_model_probe(isolated_env, monkeypatch):
    client = isolated_env["client"]
    monkeypatch.setenv("SETUP_KEY", "env-setup-key-265-abcdef")
    monkeypatch.setenv("RELAY_PUBLIC_URL", "https://relay.example.test")
    monkeypatch.setenv("RELAY_SECRET", "env-relay-secret-265-abcdef")

    # 首次初始化（省略 relay_url / relay_secret，自动从环境继承）
    r1 = client.post(
        "/api/setup",
        json={
            "setup_key": "env-setup-key-265-abcdef",
            "project_name": "干净卷首启",
            "members": [{"name": "首任管理员", "role": "admin", "skills": "全部"}],
        },
    )
    assert r1.status_code == 200, r1.get_data(as_text=True)
    d1 = r1.get_json()
    assert d1["ok"] is True
    assert store.conf()["relay_url"] == "https://relay.example.test"
    admin_id = d1["members"][0]["id"]

    # 创建一条业务任务验证重试不会清库
    tid = _create_task("保留任务", admin_id)

    # 重试 /api/setup 应返回 409 且完整保留原数据
    r2 = client.post(
        "/api/setup",
        json={
            "setup_key": "env-setup-key-265-abcdef",
            "project_name": "试图覆盖",
            "members": [{"name": "新管理员", "role": "admin"}],
        },
    )
    assert r2.status_code == 409
    assert store.conf()["project_name"] == "干净卷首启"
    assert store.row("SELECT title FROM tasks WHERE id=?", (tid,))["title"] == "保留任务"

    # 模型探测成功
    def _probe(*a, on_metrics, **kw):
        on_metrics({"connection": {"source": "platform", "model": "model-selected-by-relay"}})
        return "synthetic-secret-marker"

    monkeypatch.setattr(hub_llm, "chat", _probe)
    ok_res = hub_admin._test()
    assert ok_res["connected"] is True
    assert ok_res["reply"] == "ok"
    assert ok_res["model"] == "model-selected-by-relay"
    assert ok_res["source"] == "platform"

    # 模型探测报告状态码，避免上游正文包含的凭据进入作业结果或日志。
    def _boom(*a, **kw):
        raise hub_llm.ModelHTTPError("Invalid API key: synthetic-secret-marker", 401)

    monkeypatch.setattr(hub_llm, "chat", _boom)
    with pytest.raises(RuntimeError, match="401") as error:
        hub_admin._test()
    assert "synthetic-secret-marker" not in str(error.value)


# ---------- 6. Windows 下载包、空格+中文目录解压启动与旧版升级保留 ----------

def test_windows_download_zip_chinese_space_path_and_upgrade_preserve(isolated_env, monkeypatch):
    client = isolated_env["client"]
    monkeypatch.setenv("SETUP_KEY", "setup-key-265-strong-secret")
    _setup_team(client)

    resp = client.get("/download/teamagent/windows")
    assert resp.status_code == 200
    assert resp.mimetype in ("application/zip", "application/x-zip-compressed")
    zf = zipfile.ZipFile(io.BytesIO(resp.data))
    names = set(zf.namelist())
    assert "TeamAgent/teamagent.py" in names
    assert "TeamAgent/teamctl.py" in names
    assert "TeamAgent/agent_studio.py" in names
    assert "TeamAgent/启动 TeamAgent.bat" in names
    bat_text = zf.read("TeamAgent/启动 TeamAgent.bat").decode("utf-8")
    assert "chcp 65001" in bat_text
    assert '"%APP_DIR%teamagent.py"' in bat_text

    # 解压到带空格和中文的标准用户目录并验证可导入启动
    install_dir = isolated_env["tmp"] / "团队协作 测试" / "TeamAgent 2.6.5"
    install_dir.mkdir(parents=True, exist_ok=True)
    zf.extractall(install_dir)
    app_dir = install_dir / "TeamAgent"
    proc = subprocess.run(
        [sys.executable, "-c", "import teamctl, teamagent, agent_studio; print(teamagent.AGENT_VERSION)"],
        cwd=str(app_dir),
        env=dict(os.environ, PYTHONPATH=str(app_dir), PYTHONUTF8="1"),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip()

    # 模拟旧版升级保留工作目录、登录设置与 pending_done.json
    home = isolated_env["home"]
    work_dir = isolated_env["tmp"] / "旧版工作目录 保留"
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "keep.txt").write_text("legacy-work", encoding="utf-8")
    teamctl.save({"hub": "https://hub.example.test", "token": "legacy-tok-123", "dir": str(work_dir), "project_id": "default"})
    (home / "agent.json").write_text(json.dumps({"model": "deepseek-chat", "parallel": 2}), encoding="utf-8")
    (home / "pending_done.json").write_text(json.dumps({"k1": {"task_id": 9, "project_id": "default"}}), encoding="utf-8")

    # 覆盖解压新版程序文件到同一安装目录
    zf.extractall(install_dir)
    assert teamctl.load()["token"] == "legacy-tok-123"
    assert teamctl.load()["dir"] == str(work_dir)
    assert (work_dir / "keep.txt").read_text(encoding="utf-8") == "legacy-work"
    assert json.loads((home / "agent.json").read_text(encoding="utf-8"))["model"] == "deepseek-chat"
    assert "k1" in load_pending_done_store()


# ---------- 7. Docker Compose 配置与 Relay 生产启动校验分离 ----------

def test_compose_config_and_relay_production_boot_validation():
    compose_txt = (ROOT / "deploy" / "docker" / "docker-compose.yml").read_text(encoding="utf-8")
    env_example = (ROOT / "deploy" / "docker" / ".env.example").read_text(encoding="utf-8")
    for token in (
        "SETUP_KEY:",
        "RELAY_INTERNAL_URL: http://relay:8025",
        "RELAY_PUBLIC_URL:",
        "RELAY_HUB_URL: http://hub:8024",
        "RELAY_STRICT_BOOT: \"1\"",
        "condition: service_healthy",
        "/health",
    ):
        assert token in compose_txt, f"missing {token} in docker-compose.yml"
    for key in ("SETUP_KEY=", "RELAY_PUBLIC_URL=", "RELAY_SECRET=", "HUB_PUBLIC_URL="):
        assert key in env_example, f"missing {key} in .env.example"

    # 测试 Relay 启动配置与生产校验（不依赖测试夹具）
    import importlib.util
    spec = importlib.util.spec_from_file_location("relay_main_265", str(RELAY_DIR / "main.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    boot_default = mod.load_boot_config(env={}, boot_path="")
    assert boot_default["hub_url"] == "http://hub:8024"
    assert boot_default["source"] == "env"

    # 弱密钥或空密钥在生产校验下被拒绝
    with pytest.raises(RuntimeError, match="RELAY_SECRET"):
        mod.validate_production_boot({"hub_url": "http://hub:8024", "relay_secret": "test"})
    with pytest.raises(RuntimeError, match="RELAY_HUB_URL"):
        mod.validate_production_boot({"hub_url": "not-a-url", "relay_secret": "strong-prod-secret-123456"})

    # 合法生产配置通过
    assert mod.validate_production_boot({"hub_url": "http://hub:8024", "relay_secret": "strong-prod-secret-123456"}) is True
