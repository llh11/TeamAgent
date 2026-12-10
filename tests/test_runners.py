"""P0-5: runner_jobs_recover 权限收紧与墙钟补记费用。"""
import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "hub"), str(ROOT / "shared")]

import store
from test_release_320 import Release320AcceptanceTests


class RunnerRecoverTests(Release320AcceptanceTests):
    # 不重复执行父类验收用例
    test_01_pilot_evidence_health_first_task_boundaries_and_cost_cap = None
    test_02_pause_resume_restart_recovery_disable_and_operation_logs = None

    def _setup_job(self):
        self._api(self.owner, "/api/runners/register", {
            "id": "managed-rec-1", "kind": "cloud", "label": "回收计费节点",
            "capabilities": ["cpu"], "max_slots": 2,
            "meta": {
                "managed": True, "accepting_jobs": True,
                "allowed_projects": [self.project_id],
                "approved_task_kinds": ["cpu_repro_verify"],
                "max_cost_cny": 100.0, "max_memory_mb": 1024, "max_timeout_sec": 120,
                "rate_cpu_cny_per_cpu_hour": 3.6, "rate_mem_cny_per_gb_hour": 0.0,
            },
        }, self.owner_tok)
        tid = self._create_task("回收计费任务", self.project_id)
        c = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "managed-rec-1", "task_id": tid, "command": "python verify.py",
            "task_kind": "cpu_repro_verify", "limits": {"memory_mb": 512, "timeout_sec": 60, "cpus": 1},
        }, self.worker_tok)
        jid = c["job"]["id"]
        # 节点离线、作业已运行 1 小时
        with store.team_scope(self.team_id), store.project_scope("default"):
            store.run("UPDATE runner_nodes SET last_seen=? WHERE id=?", (time.time() - 300, "managed-rec-1"))
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            store.run("UPDATE runner_jobs SET started_at=? WHERE id=?", (time.time() - 3600, jid))
        return jid

    def test_member_cannot_recover_others_job(self):
        jid = self._setup_job()
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            store.run("UPDATE runner_jobs SET claimed_by=? WHERE id=?", (999999, jid))
        rec = self._api(self.worker, "/api/runners/jobs/recover", {}, self.worker_tok)
        self.assertNotIn(jid, rec["recovered"])
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            row = store.rows("SELECT state FROM runner_jobs WHERE id=?", (jid,))[0]
        self.assertIn(row["state"], ("claimed", "running", "running_confirmed"))

    def test_member_can_recover_own_job(self):
        jid = self._setup_job()
        rec = self._api(self.worker, "/api/runners/jobs/recover", {}, self.worker_tok)
        self.assertIn(jid, rec["recovered"])

    def test_admin_recover_records_wall_clock_cost(self):
        jid = self._setup_job()
        rec = self._api(self.owner, "/api/runners/jobs/recover", {}, self.owner_tok)
        self.assertIn(jid, rec["recovered"])
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            row = store.rows("SELECT wall_ms, data_scope FROM runner_jobs WHERE id=?", (jid,))[0]
        self.assertGreaterEqual(float(row["wall_ms"]), 3_600_000 - 5_000)
        ds = json.loads(row["data_scope"] or "{}")
        self.assertAlmostEqual(ds["cost_cny"], 3.6, delta=0.05)
        self.assertEqual(ds["cost_source"], "recovered_wall_clock")
        with store.team_scope(self.team_id), store.project_scope("default"):
            node = store.rows("SELECT meta FROM runner_nodes WHERE id=?", ("managed-rec-1",))[0]
        self.assertAlmostEqual(json.loads(node["meta"])["spent_cost_cny"], 3.6, delta=0.05)


if __name__ == "__main__":
    unittest.main()
