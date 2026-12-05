"""Clean Docker Compose first-install end-to-end smoke verification (TeamAgent v3.2.2).

Covers:
1. Optional `docker compose up -d --build` (when `--compose-up` is passed)
2. `/health` (and `/relay/health` when `--check-relay` is enabled)
3. `/api/setup` first initialization + idempotent 409 guard on repeat setup
4. Admin login / overview verification (`GET /api/overview`)
5. Creating first task via A2A `tasks/send` and verifying persistence
6. Recovery check (`POST /api/admin/recover` + `/api/overview` re-check)

Usage:
    python scripts/verify_clean_compose.py --base-url http://localhost --setup-key <SETUP_KEY>
    python scripts/verify_clean_compose.py --compose-up --teardown
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = ROOT / "deploy" / "docker" / "docker-compose.yml"


def _http(url: str, *, method: str = "GET", body=None, headers: dict | None = None, timeout: int = 15):
    hdrs = {"Accept": "application/json", **(headers or {})}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw)
            except ValueError:
                return resp.status, {"raw": raw}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"raw": raw}


def wait_health(base_url: str, *, check_relay: bool = False, timeout_sec: int = 90) -> dict:
    deadline = time.time() + timeout_sec
    last_err = None
    while time.time() < deadline:
        try:
            st, body = _http(f"{base_url.rstrip('/')}/health", timeout=5)
            if st == 200 and body.get("ok"):
                if check_relay:
                    rst, rbody = _http(f"{base_url.rstrip('/')}/relay/health", timeout=5)
                    if rst != 200 or not rbody.get("ok"):
                        last_err = f"relay health status={rst} body={rbody}"
                        time.sleep(2)
                        continue
                return body
            last_err = f"hub health status={st} body={body}"
        except Exception as exc:
            last_err = str(exc)
        time.sleep(2)
    raise RuntimeError(f"服务健康检查超时 ({timeout_sec}s): {last_err}")


def run_smoke(base_url: str, setup_key: str, *, check_relay: bool = False, project_name: str = "CleanComposeSmoke") -> dict:
    base = base_url.rstrip("/")
    t0 = time.time()
    steps: dict[str, dict] = {}

    # 1. Health check
    health = wait_health(base, check_relay=check_relay, timeout_sec=90)
    steps["health"] = {"ok": True, "detail": health}

    # 2. First-time /api/setup
    st, setup_res = _http(
        f"{base}/api/setup",
        method="POST",
        body={
            "setup_key": setup_key,
            "project_name": project_name,
            "members": [{"name": "管理员"}, {"name": "成员A"}],
        },
    )
    if st != 200 or not setup_res.get("ok") or not setup_res.get("members"):
        raise RuntimeError(f"/api/setup 失败 (HTTP {st}): {setup_res}")
    admin = setup_res["members"][0]
    admin_tok = admin["token"]
    steps["setup"] = {"ok": True, "members": len(setup_res["members"])}

    # Verify repeat /api/setup is rejected with 409
    st_dup, dup_res = _http(
        f"{base}/api/setup",
        method="POST",
        body={"setup_key": setup_key, "project_name": "ShouldFail"},
    )
    if st_dup != 409:
        raise RuntimeError(f"重复 /api/setup 应返回 409，实际 HTTP {st_dup}: {dup_res}")
    steps["setup_repeat_guard"] = {"ok": True, "status": st_dup}

    auth_hdr = {"Authorization": f"Bearer {admin_tok}"}

    # 3. Login / overview verification
    st_ov, ov = _http(f"{base}/api/overview", headers=auth_hdr)
    if st_ov != 200 or not ov.get("ok") or ov.get("me", {}).get("role") != "admin":
        raise RuntimeError(f"管理员登录态验证失败 (HTTP {st_ov}): {ov}")
    steps["login_overview"] = {"ok": True, "admin_name": ov["me"]["name"]}

    # 4. Create first task via A2A tasks/send
    st_t, t_res = _http(
        f"{base}/a2a",
        method="POST",
        headers=auth_hdr,
        body={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tasks/send",
            "params": {
                "idempotency_key": f"smoke-first-task-{int(t0)}",
                "message": {"parts": [{"text": "干净首装冒烟任务：验证持久化与恢复"}]},
                "metadata": {"title": "干净首装冒烟任务", "owns": ["smoke/"]},
            },
        },
    )
    task_id = (t_res.get("result") or {}).get("id")
    if st_t != 200 or not task_id:
        raise RuntimeError(f"创建首任务失败 (HTTP {st_t}): {t_res}")
    steps["first_task"] = {"ok": True, "task_id": task_id}

    # 5. Recovery check
    st_rec, rec = _http(f"{base}/api/admin/recover", method="POST", headers=auth_hdr, body={})
    if st_rec != 200 or not rec.get("ok"):
        raise RuntimeError(f"恢复检查失败 (HTTP {st_rec}): {rec}")
    st_ov2, ov2 = _http(f"{base}/api/overview", headers=auth_hdr)
    task_ids = [str(t["id"]) for t in (ov2.get("tasks") or [])]
    if st_ov2 != 200 or str(task_id) not in task_ids:
        raise RuntimeError(f"恢复后任务未在概览中出现: task_id={task_id}, got={task_ids}")
    steps["recovery_check"] = {"ok": True, "tasks_visible": len(task_ids)}

    return {
        "ok": True,
        "base_url": base,
        "elapsed_sec": round(time.time() - t0, 2),
        "steps": steps,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1", help="Target Hub URL (default: http://127.0.0.1)")
    parser.add_argument("--setup-key", default=os.environ.get("SETUP_KEY", ""), help="SETUP_KEY (>= 16 chars)")
    parser.add_argument("--compose-up", action="store_true", help="Launch fresh Docker Compose stack before smoke check")
    parser.add_argument("--teardown", action="store_true", help="Tear down Compose stack + volumes after smoke check")
    parser.add_argument("--check-relay", action="store_true", help="Also verify /relay/health")
    args = parser.parse_args(argv)

    setup_key = args.setup_key.strip() or ("smoke_" + secrets.token_hex(16))
    compose_env = dict(os.environ)
    if args.compose_up:
        compose_env.setdefault("MYSQL_ROOT_PASSWORD", "smoke_root_" + secrets.token_hex(8))
        compose_env.setdefault("TEAMAGENT_MYSQL_PASSWORD", "smoke_ta_" + secrets.token_hex(8))
        compose_env.setdefault("RELAY_SECRET", "smoke_relay_" + secrets.token_hex(12))
        compose_env["SETUP_KEY"] = setup_key
        subprocess.run(
            ["docker", "compose", "-f", str(COMPOSE_FILE), "up", "-d", "--build"],
            env=compose_env,
            check=True,
        )

    try:
        report = run_smoke(args.base_url, setup_key, check_relay=args.check_relay)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"[SMOKE FAILED] {exc}", file=sys.stderr)
        return 1
    finally:
        if args.compose_up and args.teardown:
            subprocess.run(
                ["docker", "compose", "-f", str(COMPOSE_FILE), "down", "-v"],
                env=compose_env,
                check=False,
            )


if __name__ == "__main__":
    raise SystemExit(main())
