"""TeamAgent 3.2.0 acceptance tests: Managed Runner primary track (single managed node,
approved off-host task kind, local-only enforcement, authorized projects, data location,
model routing, resource & cost caps, pause/resume, restart recovery, disable, and operation logs).
"""
import base64
import hashlib
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "hub"), str(ROOT / "shared")]

import app as hub_app
import store


def _is_mysql_env():
    return bool(os.environ.get("TEAMAGENT_MYSQL_HOST") or os.environ.get("TEAMAGENT_MYSQL_URL"))


class Release320AcceptanceTests(unittest.TestCase):
    _seq = 0

    def setUp(self):
        Release320AcceptanceTests._seq += 1
        self._ip = f"10.32.0.{Release320AcceptanceTests._seq}"
        self.owner = hub_app.app.test_client()
        self.worker = hub_app.app.test_client()

        if not _is_mysql_env():
            import tempfile
            folder = self.enterContext(tempfile.TemporaryDirectory())
            self.enterContext(patch.multiple(
                store,
                STORAGE=folder,
                DB_PATH=str(Path(folder) / "hub.sqlite3"),
                _ready=False,
                _tenant_ready=set(),
            ))
        self.enterContext(patch.dict(hub_app.app.config, TESTING=True))

        suffix = str(int(time.time() * 1000))[-6:]
        self._reg(self.owner, f"owner320_{suffix}")
        self._reg(self.worker, f"worker320_{suffix}")

        team = self._api(self.owner, "/api/accounts/teams", {"name": f"3.2.0受管团队_{suffix}"})
        self.team_id = team["team_id"]
        self.owner_tok = team["token"]

        inv = self._api(self.owner, "/api/team/invitations", {"label": "worker"}, self.owner_tok)
        self.worker_tok = self._api(self.worker, "/api/accounts/join", {"code": inv["code"]})["token"]

        p1 = self._api(self.owner, "/api/projects", {"name": f"受管首交付项目_{suffix}", "kind": "dev"}, self.owner_tok)
        self.project_id = p1["project_id"]
        p2 = self._api(self.owner, "/api/projects", {"name": f"未授权项目_{suffix}", "kind": "dev"}, self.owner_tok)
        self.other_project_id = p2["project_id"]

    def _reg(self, cli, username):
        r = cli.post(
            "/api/accounts/register",
            json={'agree': True, "username": username, "name": username, "password": "strong-password-320"},
            environ_base={"REMOTE_ADDR": self._ip},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def _api(self, cli, path, body=None, token=None, project=None, code=200):
        headers = {"X-Project-ID": project or getattr(self, "project_id", "default")}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        r = cli.open(path, method="GET" if body is None else "POST", json=body, headers=headers)
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    def _create_task(self, title, project_id, owns=None, detail="受管执行验证任务"):
        with store.team_scope(self.team_id), store.project_scope(project_id):
            return store.run(
                "INSERT INTO tasks(title, detail, status, priority, est_min, deps, owns, accept, created_at, confirm_state) "
                "VALUES(?, ?, 'todo', 3, 20, '[]', ?, '验证完成', ?, 'auto')",
                (title, detail, json.dumps(owns or ["out/"]), time.time()),
            )

    def _register_managed_node(self, rid="managed-cn-east-1", max_cost=5.0):
        return self._api(self.owner, "/api/runners/register", {
            "id": rid,
            "kind": "cloud",
            "label": "受管验证节点-华东A",
            "capabilities": ["cpu", "docker", "verify"],
            "max_slots": 2,
            "meta": {
                "managed": True,
                "accepting_jobs": True,
                "allowed_projects": [self.project_id],
                "data_location": "cn-east-managed-zone-a",
                "network_policy": "egress-restricted",
                "model_route": "platform-relay",
                "approved_task_kinds": ["cpu_repro_verify"],
                "max_cost_cny": max_cost,
                "max_memory_mb": 1024,
                "max_timeout_sec": 120,
                "ops_owner": "ops-oncall@pilot-team",
                "image": "python:3.12-slim",
            },
        }, self.owner_tok)

    def test_01_pilot_evidence_health_first_task_boundaries_and_cost_cap(self):
        """First startup, health, pilot evidence, authorized project, local-only guard, resource/cost caps, and first task."""
        # Seed 2.8.0 pilot evidence first
        self._api(self.owner, "/api/pilot/seed-synthetic", {}, self.owner_tok)
        self._register_managed_node()

        st = self._api(self.worker, "/api/runners/managed/status", token=self.worker_tok)
        self.assertEqual(st["deployment_track"], "managed_runner")
        self.assertEqual(st["health"]["status"], "ok")
        self.assertEqual(st["health"]["managed_nodes_accepting"], 1)
        self.assertGreater(st["pilot_evidence"]["total_records"], 0)

        t_ok = self._create_task("CPU 合成复现验证首任务", self.project_id)
        t_local = self._create_task("包含私有数据的本地限定分析", self.project_id, detail="私有数据 不可离机")
        t_unauth = self._create_task("未授权项目任务", self.other_project_id)

        # Unauthorized project blocked
        self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t_unauth, "command": "python verify.py",
            "task_kind": "cpu_repro_verify",
        }, self.worker_tok, project=self.other_project_id, code=403)

        # Local-only task kept local (rejected on managed node)
        loc_err = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t_local, "command": "python analyze.py",
            "task_kind": "cpu_repro_verify",
        }, self.worker_tok, code=403)
        self.assertEqual(loc_err["reason_code"], "local_only_required")

        # Unapproved task kind rejected
        kind_err = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t_ok, "command": "python train.py",
            "task_kind": "gpu_unapproved_training",
        }, self.worker_tok, code=403)
        self.assertEqual(kind_err["reason_code"], "task_kind_not_approved")

        # Resource cap exceeded rejected
        res_err = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t_ok, "command": "python verify.py",
            "task_kind": "cpu_repro_verify", "limits": {"memory_mb": 2048, "timeout_sec": 60},
        }, self.worker_tok, code=403)
        self.assertEqual(res_err["reason_code"], "resource_limit_exceeded")

        # Approved first task executes and writes back verified artifact with cost accounting
        claimed = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t_ok, "command": "python verify.py",
            "task_kind": "cpu_repro_verify", "outputs": ["out/result.json"],
            "limits": {"memory_mb": 512, "timeout_sec": 60}, "estimated_cost_cny": 2.0,
        }, self.worker_tok)
        job = claimed["job"]
        self.assertEqual(job["actual_location"], "cloud:managed-cn-east-1@cn-east-managed-zone-a")
        self.assertEqual(job["model_route"], "platform-relay")
        self._api(self.worker, f"/api/runners/jobs/{job['id']}/confirm-start",
                  {"claim_token": claimed["claim_token"]}, self.worker_tok)

        raw = b'{"status":"passed","n":10}\n'
        sha = hashlib.sha256(raw).hexdigest()
        done = self._api(self.worker, f"/api/runners/jobs/{job['id']}/complete", {
            "claim_token": claimed["claim_token"],
            "delivery_id": "del-320-first",
            "state": "completed",
            "exit_code": 0,
            "cost_cny": 3.5,
            "files": [{"path": "out/result.json", "content_b64": base64.b64encode(raw).decode(), "sha256": sha}],
        }, self.worker_tok)
        self.assertEqual(done["job"]["state"], "completed")
        self.assertEqual(done["job"]["cost_cny"], 3.5)

        # Next claim exceeding remaining cost cap (3.5 + 2.0 > 5.0) is blocked
        t_over = self._create_task("超成本上限验证任务", self.project_id)
        cost_err = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t_over, "command": "python verify.py",
            "task_kind": "cpu_repro_verify", "estimated_cost_cny": 2.0,
        }, self.worker_tok, code=403)
        self.assertEqual(cost_err["reason_code"], "cost_limit_exceeded")

    def test_02_pause_resume_restart_recovery_disable_and_operation_logs(self):
        """Pause/resume, restart recovery, disable accepting jobs, and user-visible operation logs & actual location."""
        self._register_managed_node(max_cost=50.0)
        t1 = self._create_task("暂停恢复与重启演练任务", self.project_id)

        # Pause node -> new claim blocked (503 runner_paused)
        p = self._api(self.owner, "/api/runners/managed-cn-east-1/control", {"action": "pause"}, self.owner_tok)
        self.assertTrue(p["runner"]["paused"])
        err_p = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t1, "command": "python verify.py",
            "task_kind": "cpu_repro_verify",
        }, self.worker_tok, code=503)
        self.assertEqual(err_p["reason_code"], "runner_paused")

        # Resume node -> claim succeeds
        r = self._api(self.owner, "/api/runners/managed-cn-east-1/control", {"action": "resume"}, self.owner_tok)
        self.assertTrue(r["runner"]["accepting_jobs"])
        c1 = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t1, "command": "python verify.py",
            "task_kind": "cpu_repro_verify",
        }, self.worker_tok)
        jid1 = c1["job"]["id"]

        # Simulate node crash/restart (offline heartbeat expired) -> recover releases slot & lease
        with store.team_scope(self.team_id), store.project_scope("default"):
            store.run("UPDATE runner_nodes SET last_seen=? WHERE id=?", (time.time() - 300, "managed-cn-east-1"))
        rec = self._api(self.owner, "/api/runners/jobs/recover", {}, self.owner_tok)
        self.assertIn(jid1, rec["recovered"])

        # Node returns online via heartbeat -> task can be reclaimed
        self._api(self.owner, "/api/runners/heartbeat", {"id": "managed-cn-east-1", "status": "ready", "active_slots": 0}, self.owner_tok)
        c2 = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t1, "command": "python verify.py",
            "task_kind": "cpu_repro_verify",
        }, self.worker_tok)
        self._api(self.worker, f"/api/runners/jobs/{c2['job']['id']}/confirm-start",
                  {"claim_token": c2["claim_token"]}, self.worker_tok)
        self._api(self.worker, f"/api/runners/jobs/{c2['job']['id']}/complete", {
            "claim_token": c2["claim_token"], "state": "completed", "exit_code": 0, "cost_cny": 1.2,
        }, self.worker_tok)

        # Disable node -> new claim blocked (409 runner_disabled)
        dis = self._api(self.owner, "/api/runners/managed-cn-east-1/control", {"action": "disable"}, self.owner_tok)
        self.assertTrue(dis["runner"]["disabled"])
        t2 = self._create_task("停用后尝试领取任务", self.project_id)
        err_d = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-cn-east-1", "task_id": t2, "command": "python verify.py",
            "task_kind": "cpu_repro_verify",
        }, self.worker_tok, code=409)
        self.assertEqual(err_d["reason_code"], "runner_disabled")

        # User can inspect actual execution locations and operation logs
        status = self._api(self.worker, "/api/runners/managed/status", token=self.worker_tok)
        self.assertTrue(any(e["actual_location"] == "cloud:managed-cn-east-1@cn-east-managed-zone-a" for e in status["recent_executions"]))
        kinds = {ev["kind"] for ev in status["operation_logs"]}
        self.assertTrue({"runner_claim", "runner_complete", "runner_control"} <= kinds)


if __name__ == "__main__":
    unittest.main()
