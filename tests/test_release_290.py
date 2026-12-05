"""TeamAgent 2.9.0 minimal local Runner execution, isolation, limits, recovery & authorization tests."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import threading
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
HUB_DIR = ROOT / "hub"
CLIENT_DIR = ROOT / "client"
for p in (str(ROOT), str(HUB_DIR), str(CLIENT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as hub_app
import store
from teamagent_pkg import sandbox_docker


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

    monkeypatch.setenv("SETUP_KEY", "setup-key-290-strong-secret")
    r = client.post(
        "/api/setup",
        json={
            "setup_key": "setup-key-290-strong-secret",
            "project_name": "2.9.0 本地 Runner 验证项目",
            "relay_url": "https://relay.example.test",
            "relay_secret": "relay-secret-290-strong-key",
            "members": [
                {"name": "管理员", "role": "admin", "skills": "运维,审批"},
                {"name": "成员甲", "role": "member", "skills": "计算,验证"},
            ],
        },
    )
    assert r.status_code == 200, r.get_data(as_text=True)
    by_name = {m["name"]: m for m in r.get_json()["members"]}
    return {"tmp": tmp_path, "client": client, "members": by_name}


def _hdr(token, project_id="default"):
    return {"Authorization": f"Bearer {token}", "X-Project-ID": project_id}


def _create_task(title, assignee, owns=("src/",)):
    return store.run(
        "INSERT INTO tasks(title,detail,assignee,priority,est_min,deps,owns,accept,created_at) VALUES(?,?,?,5,30,'[]',?,?,?)",
        (title, title, assignee, json.dumps(list(owns)), "验证通过", time.time()),
    )


def test_authorized_project_complete_run_dedicated_output_writeback_and_idempotency(isolated_env):
    client = isolated_env["client"]
    admin = isolated_env["members"]["管理员"]
    alice = isolated_env["members"]["成员甲"]

    # 1. 注册 1 个本地节点 + 固定镜像 python:3.12-slim，仅授权给 default 项目
    reg = client.post(
        "/api/runners/register",
        headers=_hdr(admin["token"]),
        json={
            "id": "local-cpu-1", "kind": "local", "label": "本机隔离节点",
            "capabilities": ["cpu", "verify"], "max_slots": 2,
            "meta": {"allowed_projects": ["default"], "image": "python:3.12-slim"},
        },
    )
    assert reg.status_code == 200 and reg.get_json()["runner"]["online"] is True

    # 2. 路由接口明确返回「推荐」状态（与「已分配并执行」区分）
    rt = client.post("/api/runners/route", headers=_hdr(alice["token"]), json={"title": "CPU 验证任务", "prefer_local": True})
    assert rt.status_code == 200
    assert rt.get_json()["dispatch_state"] == "recommended"
    assert rt.get_json()["dispatch_label"] == "推荐"

    # 3. 领取合成验证任务 -> 返回「已分配并执行」
    tid = _create_task("合成 CPU 验证命令", alice["id"], owns=("src/",))
    cl = client.post(
        "/api/runners/jobs/claim",
        headers=_hdr(alice["token"]),
        json={
            "runner_id": "local-cpu-1", "task_id": tid, "mode": "host",
            "command": "verify_sample", "inputs": ["src/in.csv"], "outputs": ["src/result.json"],
            "limits": {"cpus": "1", "memory_mb": 256, "timeout_sec": 30, "max_output_bytes": 65536},
        },
    )
    assert cl.status_code == 200, cl.get_data(as_text=True)
    job = cl.get_json()["job"]
    ctok = cl.get_json()["claim_token"]
    # 领取后只是"已分配"，执行端确认启动后才算执行中
    assert job["dispatch_state"] == "assigned_awaiting_start"
    assert job["dispatch_label"] == "已分配，等待执行端确认启动"
    early = client.post(f"/api/runners/jobs/{job['id']}/complete", headers=_hdr(alice["token"]),
                        json={"claim_token": ctok, "state": "completed", "exit_code": 0})
    assert early.status_code == 409 and early.get_json()["reason_code"] == "start_not_confirmed"
    not_claimer = client.post(f"/api/runners/jobs/{job['id']}/confirm-start", headers=_hdr(admin["token"]),
                              json={"claim_token": ctok})
    assert not_claimer.status_code == 403 and not_claimer.get_json()["reason_code"] == "not_job_claimer"
    started = client.post(f"/api/runners/jobs/{job['id']}/confirm-start", headers=_hdr(alice["token"]),
                          json={"claim_token": ctok})
    assert started.status_code == 200 and started.get_json()["job"]["dispatch_state"] == "assigned_and_running"
    assert job["image"] == "python:3.12-slim"

    # 并发领取守卫：同一任务二次领取返回 409
    cl_dup = client.post(
        "/api/runners/jobs/claim",
        headers=_hdr(admin["token"]),
        json={"runner_id": "local-cpu-1", "task_id": tid, "mode": "host", "command": "verify_sample"},
    )
    assert cl_dup.status_code == 409

    # 4. 在临时工作区执行显式宿主机验证命令，输出到专用输出目录
    ws_dir = isolated_env["tmp"] / "synth_ws"
    out_dir = isolated_env["tmp"] / "dedicated_out"
    ws_dir.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    cmd = f'"{py}" -c "import os, pathlib; p=pathlib.Path(os.environ[\'TEAMAGENT_OUTPUT_DIR\'])/\'src/result.json\'; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(\'{{\\\"ok\\\":true,\\\"val\\\":42}}\', encoding=\'utf-8\'); print(\'verify-ok\')"'
    exec_res = sandbox_docker.execute_runner_job(cmd, str(ws_dir), str(out_dir), mode="host", timeout=20, max_output_bytes=65536)
    assert exec_res["ok"] is True, exec_res
    assert exec_res["exit_code"] == 0
    assert "src/result.json" in exec_res["artifact_digests"]

    # 越权路径写回被 403 拒绝（在提交正常结果前验证）
    bad_out = client.post(
        f"/api/runners/jobs/{job['id']}/complete",
        headers=_hdr(alice["token"]),
        json={
            "claim_token": ctok, "delivery_id": "del-bad-owns", "state": "completed", "exit_code": 0,
            "files": [{"path": "other/hack.txt", "content_b64": base64.b64encode(b"x").decode()}],
        },
    )
    assert bad_out.status_code == 403

    # 5. 正常经权限与版本快照比对后写回，记录退出码与校验值，并释放槽位
    art = exec_res["artifacts"][0]
    comp = client.post(
        f"/api/runners/jobs/{job['id']}/complete",
        headers=_hdr(alice["token"]),
        json={
            "claim_token": ctok, "delivery_id": "del-job-1", "state": "completed",
            "exit_code": exec_res["exit_code"], "artifact_digests": exec_res["artifact_digests"],
            "files": [{"path": art["path"], "content_b64": base64.b64encode(art["content"]).decode(), "sha256": art["sha256"]}],
        },
    )
    assert comp.status_code == 200, comp.get_data(as_text=True)
    assert comp.get_json()["duplicate"] is False
    assert comp.get_json()["written"][0]["path"] == "src/result.json"
    assert store.row("SELECT sha FROM files WHERE path='src/result.json'")["sha"] == art["sha256"]
    assert store.row("SELECT active_slots FROM runner_nodes WHERE id='local-cpu-1'")["active_slots"] == 0

    # 6. 重复回传幂等：相同 delivery_id 返回 duplicate=True
    comp_dup = client.post(
        f"/api/runners/jobs/{job['id']}/complete",
        headers=_hdr(alice["token"]),
        json={"claim_token": ctok, "delivery_id": "del-job-1", "state": "completed", "exit_code": 0},
    )
    assert comp_dup.status_code == 200 and comp_dup.get_json()["duplicate"] is True


def test_isolation_unavailable_limits_stop_recovery_unassigned_project_and_sensitive_scope(isolated_env):
    client = isolated_env["client"]
    admin = isolated_env["members"]["管理员"]
    alice = isolated_env["members"]["成员甲"]
    ws_dir = isolated_env["tmp"] / "ws2"
    out_dir = isolated_env["tmp"] / "out2"
    ws_dir.mkdir(parents=True, exist_ok=True)

    # 1. 隔离环境命令构造校验（工作区 :ro + 专用输出目录 /output:rw + 硬限额）
    argv = sandbox_docker.build_docker_cmd("echo hi", str(ws_dir), image="python:3.12-slim", cpus="1", memory="256m", output_dir=str(out_dir))
    assert any(a.endswith(":/workspace:ro") for a in argv)
    assert any(a.endswith(":/output:rw") for a in argv)
    assert "--network" in argv and "none" in argv

    # 2. 隔离环境不可用时拒绝隐式降级，给出明确状态与恢复入口
    iso_fail = sandbox_docker.execute_runner_job("echo hi", str(ws_dir), str(out_dir), mode="isolated", docker_check=lambda: False)
    assert iso_fail["ok"] is False
    assert iso_fail["state"] == "isolation_unavailable"
    assert "explicit_host_mode" in iso_fail["recovery_options"]

    # 3. 时间限额测试
    py = sys.executable
    to_res = sandbox_docker.execute_runner_job(f'"{py}" -c "import time; time.sleep(5)"', str(ws_dir), str(out_dir), mode="host", timeout=0.4)
    assert to_res["ok"] is False and to_res["state"] == "timed_out"

    # 4. 输出资源限额测试
    out_lim_dir = isolated_env["tmp"] / "out_lim"
    lim_cmd = f'"{py}" -c "import os, pathlib; (pathlib.Path(os.environ[\'TEAMAGENT_OUTPUT_DIR\'])/\'big.bin\').write_bytes(b\'x\'*4096)"'
    lim_res = sandbox_docker.execute_runner_job(lim_cmd, str(ws_dir), str(out_lim_dir), mode="host", timeout=10, max_output_bytes=512)
    assert lim_res["ok"] is False and lim_res["state"] == "limit_exceeded"

    # 5. 人工停止测试（本地执行 stop_event）
    ev = threading.Event()
    threading.Timer(0.2, ev.set).start()
    stop_res = sandbox_docker.execute_runner_job(f'"{py}" -c "import time; time.sleep(5)"', str(ws_dir), str(isolated_env["tmp"] / "out_stop"), mode="host", timeout=10, stop_event=ev)
    assert stop_res["ok"] is False and stop_res["state"] == "stopped"

    # 6. 注册本地 Runner（仅授权 default），测试未授权项目、敏感输入、人工停止 API、离线报错与重启恢复
    client.post(
        "/api/runners/register",
        headers=_hdr(admin["token"]),
        json={"id": "local-cpu-2", "kind": "local", "label": "受控本地节点", "max_slots": 1, "meta": {"allowed_projects": ["default"]}},
    )
    # 未指派项目不可领任务（403）
    pid_b = client.post("/api/projects", headers=_hdr(admin["token"]), json={"name": "未授权项目B"}).get_json()["project_id"]
    with store.project_scope(pid_b):
        tid_b = _create_task("未授权项目任务", alice["id"])
    unauth_proj = client.post(
        "/api/runners/jobs/claim",
        headers=_hdr(alice["token"], pid_b),
        json={"runner_id": "local-cpu-2", "task_id": tid_b, "mode": "host", "command": "echo hi"},
    )
    assert unauth_proj.status_code == 403

    # 敏感输入受项目授权保护（受限资料未授权给成员甲 -> 403）
    up_r = client.post(
        "/api/assets",
        headers=_hdr(admin["token"]),
        data={"scope": "project", "folder": "sec", "tags": "restricted", "file": (io.BytesIO(b"secret"), "secret.csv")},
        content_type="multipart/form-data",
    )
    sec_aid = up_r.get_json()["assets"][0]["id"]
    tid1 = _create_task("敏感数据校验任务", alice["id"])
    sens_deny = client.post(
        "/api/runners/jobs/claim",
        headers=_hdr(alice["token"]),
        json={"runner_id": "local-cpu-2", "task_id": tid1, "mode": "host", "command": "echo hi", "data_scope": {"input_assets": [sec_aid]}},
    )
    assert sens_deny.status_code == 403

    # 人工停止 API：先置 cancelling 保留槽位，执行端确认终止后释放槽位与租约
    c1_resp = client.post(
        "/api/runners/jobs/claim",
        headers=_hdr(alice["token"]),
        json={"runner_id": "local-cpu-2", "task_id": tid1, "mode": "host", "command": "echo hi"},
    ).get_json()
    j1, j1_tok = c1_resp["job"], c1_resp["claim_token"]
    st_r = client.post(f"/api/runners/jobs/{j1['id']}/stop", headers=_hdr(alice["token"]), json={})
    assert st_r.status_code == 200 and st_r.get_json()["cancelling"] is True
    assert store.row("SELECT active_slots FROM runner_nodes WHERE id='local-cpu-2'")["active_slots"] == 1
    cf_r = client.post(f"/api/runners/jobs/{j1['id']}/confirm-cancel", headers=_hdr(alice["token"]), json={"claim_token": j1_tok})
    assert cf_r.status_code == 200 and cf_r.get_json()["stopped"] is True
    assert store.row("SELECT active_slots FROM runner_nodes WHERE id='local-cpu-2'")["active_slots"] == 0

    # 重启恢复：领取后 Runner 离线 -> 不可再领（503），调用 /recover 释放槽位 -> 上线后可重新领取
    j2 = client.post(
        "/api/runners/jobs/claim",
        headers=_hdr(alice["token"]),
        json={"runner_id": "local-cpu-2", "task_id": tid1, "mode": "host", "command": "echo hi"},
    ).get_json()["job"]
    client.post("/api/runners/heartbeat", headers=_hdr(admin["token"]), json={"id": "local-cpu-2", "status": "offline", "active_slots": 1})
    off_claim = client.post(
        "/api/runners/jobs/claim",
        headers=_hdr(alice["token"]),
        json={"runner_id": "local-cpu-2", "task_id": tid1, "mode": "host", "command": "echo hi"},
    )
    assert off_claim.status_code == 503
    rec = client.post("/api/runners/jobs/recover", headers=_hdr(admin["token"]), json={})
    assert rec.status_code == 200 and j2["id"] in rec.get_json()["recovered"]
    assert store.row("SELECT active_slots FROM runner_nodes WHERE id='local-cpu-2'")["active_slots"] == 0
    # Runner 重新上线后可再次领取
    client.post("/api/runners/heartbeat", headers=_hdr(admin["token"]), json={"id": "local-cpu-2", "status": "ready", "active_slots": 0})
    j3 = client.post(
        "/api/runners/jobs/claim",
        headers=_hdr(alice["token"]),
        json={"runner_id": "local-cpu-2", "task_id": tid1, "mode": "host", "command": "echo hi"},
    )
    assert j3.status_code == 200
