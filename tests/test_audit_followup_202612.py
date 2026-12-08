"""第 02 步：审查遗留核验后补齐的缺口（docs/审查遗留核验-2026-12.md）。每条测试在修复前会失败。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "hub"), str(ROOT / "shared"), str(ROOT / "deploy"), str(ROOT / "scripts"), str(ROOT / "tests")]

import app as hub_app  # noqa: E402
import paper_repro  # noqa: E402
import pilot  # noqa: E402
import store  # noqa: E402
import test_release_322 as r322  # noqa: E402  (复用账号/团队搭建，不重复收集其用例)


class _Base(unittest.TestCase):
    setUp = r322.Release322AcceptanceTests.setUp
    _reg = r322.Release322AcceptanceTests._reg
    _api = r322.Release322AcceptanceTests._api
    _seq = 0


class RunnerFollowupTests(_Base):
    """审查第 2 条：托管执行器作业身份、停止权限、槽位记账、字段收敛与节点取走。"""

    def _job(self, runner_id="runner-fu-1"):
        self._api(self.owner, "/api/runners/register", {
            "id": runner_id, "kind": "local", "label": "复核节点", "max_slots": 2,
            "meta": {"managed": False, "allowed_projects": [self.project_id]},
        }, self.owner_tok)
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            tid = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('复核作业','',?,'todo',1,30,'[]',?,'',?,'auto')",
                (self.worker_id, json.dumps(["out/"]), time.time()),
            )
        c = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": runner_id, "task_id": tid, "mode": "host", "command": "python run.py", "outputs": ["out/r.txt"],
        }, self.worker_tok)
        return c["job"]["id"], c["claim_token"], runner_id

    def _slots(self, runner_id):
        with store.team_scope(self.team_id), store.project_scope("default"):
            return store.row("SELECT active_slots FROM runner_nodes WHERE id=?", (runner_id,))["active_slots"]

    def test_only_claimer_acts_as_executor_and_start_must_be_confirmed(self):
        jid, tok, _ = self._job()
        r = self._api(self.other, f"/api/runners/jobs/{jid}/confirm-start", {"claim_token": tok}, self.other_tok, code=403)
        self.assertEqual(r["reason_code"], "not_job_claimer")
        early = self._api(self.worker, f"/api/runners/jobs/{jid}/complete",
                          {"claim_token": tok, "state": "completed", "exit_code": 0}, self.worker_tok, code=409)
        self.assertEqual(early["reason_code"], "start_not_confirmed")
        listed = self._api(self.worker, "/api/runners/jobs", token=self.worker_tok)
        self.assertEqual(next(j for j in listed["jobs"] if j["id"] == jid)["dispatch_state"], "assigned_awaiting_start")

    def test_stop_limited_to_claimer_or_admin(self):
        jid, _, _ = self._job()
        r = self._api(self.other, f"/api/runners/jobs/{jid}/stop", {}, self.other_tok, code=403)
        self.assertEqual(r["reason_code"], "runner_stop_forbidden")
        self.assertTrue(self._api(self.worker, f"/api/runners/jobs/{jid}/stop", {}, self.worker_tok)["cancelling"])

    def test_member_heartbeat_cannot_free_occupied_slot(self):
        _, _, rid = self._job()
        self.assertEqual(self._slots(rid), 1)
        self._api(self.other, "/api/runners/heartbeat", {"id": rid, "status": "ready", "active_slots": 0}, self.other_tok)
        self.assertEqual(self._slots(rid), 1)

    def test_redacted_list_hides_logs(self):
        jid, _, _ = self._job()
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            store.run("UPDATE runner_jobs SET data_scope=? WHERE id=?",
                      (json.dumps({"logs": {"stdout_tail": "TOKEN=abc"}, "owns": ["secret/"]}), jid))
        other = self._api(self.other, "/api/runners/jobs", token=self.other_tok)
        ds = next(j for j in other["jobs"] if j["id"] == jid)["data_scope"]
        self.assertNotIn("logs", ds)
        self.assertNotIn("owns", ds)

    def test_node_pull_hands_job_to_one_process_only(self):
        jid, _, rid = self._job("runner-fu-node")
        key = self._api(self.owner, f"/api/runners/{rid}/node-key", {"action": "issue"}, self.owner_tok)["node_key"]
        node = hub_app.app.test_client()
        hdr = {"Authorization": f"Bearer {key}"}
        first = node.post("/api/runner-node/jobs/claim", headers=hdr, json={}).get_json()
        second = node.post("/api/runner-node/jobs/claim", headers=hdr, json={}).get_json()
        self.assertEqual(first["job"]["id"], jid)
        self.assertIsNone(second["job"])


class ReproEvidenceTests(unittest.TestCase):
    """审查第 4 条：组内复跑必须对上冻结数据，并且冻结实验必须声明可核对的指标。"""

    def _validate(self, experiment, payload):
        meta = {"experiment": experiment, "results": {}}
        with patch.object(paper_repro, "collect_repro_metadata", return_value=meta):
            return paper_repro._validate_repro_evidence(1, payload)

    def test_missing_data_hash_is_rejected(self):
        exp = {"data_sha256": "a" * 64, "metrics": {"slope": {"expected": 2.0, "abs_tol": 1e-6}}}
        payload = {"artifacts": {"results_sha256": "b" * 64}, "metrics": {"slope": 2.0}}
        self.assertIn("data_sha256", self._validate(exp, payload))
        self.assertIsNone(self._validate(exp, dict(payload, data_sha256="a" * 64)))

    def test_experiment_without_metric_specs_cannot_pass(self):
        payload = {"artifacts": {"results_sha256": "b" * 64}, "metrics": {"anything": 1}}
        self.assertIn("没有声明指标", self._validate({}, payload))


class PilotConclusionTests(unittest.TestCase):
    """审查第 8 条：样本不足时不给改善百分比、达标判断和分片对比。"""

    def test_small_samples_give_no_conclusion_even_with_lowered_threshold(self):
        recs = []
        for arm, hours, cost in (("baseline", 10, 50.0), ("teamagent", 5, 20.0)):
            recs.append({
                "source": "real_pilot", "authorized": 1, "arm": arm, "track": "dev", "team_label": "t",
                "dedup_key": arm, "week_key": "2026-W49", "confirmed_at": 0, "approved_at": hours * 3600,
                "delivered_at": hours * 3600, "qualified": 1, "first_pass": 1, "rework_within_14d": 0,
                "model_cost_cny": cost, "compute_cost_cny": 0, "human_review_min": 0, "wait_min": 0, "rollback_min": 0,
            })
        rep = pilot.compute_pilot_report(recs, {"min_sample_per_arm": 1}, view_mode="real_pilot")
        cmp = rep["comparison"]
        self.assertIsNone(cmp["cycle_improvement_pct"])
        self.assertIsNone(cmp["unit_cost_reduction_pct"])
        self.assertFalse(cmp["cycle_target_met"])
        self.assertFalse(cmp["unit_cost_target_met"])
        self.assertEqual(rep["by_slice"], [])
        self.assertEqual(cmp["expand_decision"], "样本不足，不给出结论")


class WindowsDownloadInfoTests(unittest.TestCase):
    """客户端仅分发编译后的可执行程序/预构建包，不暴露源码。"""

    def test_info_reports_compiled_exe_and_blocks_source(self):
        cli = hub_app.app.test_client()
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(hub_app, "HERE", tmp):
                self.assertFalse(cli.get("/download/teamagent/windows/info").get_json()["available"])
                # Raw source archive must NOT be exposed as a fallback
                Path(tmp, "client_dist.zip").write_bytes(b"PK")
                self.assertFalse(cli.get("/download/teamagent/windows/info").get_json()["available"])
                self.assertEqual(cli.get("/client.zip").status_code, 410)
                self.assertEqual(cli.get("/teamagent.py").status_code, 410)
                self.assertEqual(cli.get("/teamctl.py").status_code, 410)
                self.assertEqual(cli.get("/teamagent_pkg/config.py").status_code, 410)
                # Prebuilt zip is supported without requiring Python
                Path(tmp, "TeamAgent-Windows-x64.zip").write_bytes(b"PK")
                full = cli.get("/download/teamagent/windows/info").get_json()
                self.assertEqual((full["source"], full["requires_python"]), ("prebuilt", False))
                # Standalone TeamAgent.exe takes priority
                Path(tmp, "TeamAgent.exe").write_bytes(b"MZ" + b"\x00" * 1024)
                exe_info = cli.get("/download/teamagent/windows/info").get_json()
                self.assertEqual((exe_info["available"], exe_info["source"], exe_info["filename"], exe_info["requires_python"]),
                                 (True, "exe", "TeamAgent.exe", False))
                rel = cli.get("/client/release").get_json()
                self.assertTrue(rel["available"])
                self.assertEqual(rel["filename"], "TeamAgent.exe")
                self.assertTrue(rel["sha256"])
        page = (ROOT / "hub/web/admin.js").read_text(encoding="utf-8")
        self.assertIn("/download/teamagent/windows/info", page)
        web_html = (ROOT / "hub/web/index.html").read_text(encoding="utf-8")
        self.assertIn('id="userMenu"', web_html)
        self.assertIn('id="themeToggle"', web_html)
        self.assertIn('id="userMenuLogout"', web_html)
        self.assertNotIn("/client.zip", web_html)
        studio_html = (ROOT / "client/studio/index.html").read_text(encoding="utf-8")
        self.assertIn('id="studio-user-menu"', studio_html)
        self.assertIn('id="studio-theme-toggle"', studio_html)
        self.assertIn('id="studio-menu-logout"', studio_html)


if __name__ == "__main__":
    unittest.main()
