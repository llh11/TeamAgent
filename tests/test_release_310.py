"""TeamAgent 3.1.0 acceptance tests: Forge paired ON/OFF controlled evaluation,
repeatability, check/cost degradation detection, human review trial, rollback, and authorized sharing.
"""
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


class Release310AcceptanceTests(unittest.TestCase):
    _seq = 0

    def setUp(self):
        Release310AcceptanceTests._seq += 1
        self._ip = f"10.31.0.{Release310AcceptanceTests._seq}"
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
        self._reg(self.owner, f"owner310_{suffix}")
        self._reg(self.worker, f"worker310_{suffix}")

        team = self._api(self.owner, "/api/accounts/teams", {"name": f"3.1.0Forge评测团队_{suffix}"})
        self.team_id = team["team_id"]
        self.owner_tok = team["token"]

        inv = self._api(self.owner, "/api/team/invitations", {"label": "worker"}, self.owner_tok)
        self.worker_tok = self._api(self.worker, "/api/accounts/join", {"code": inv["code"]})["token"]

    def _reg(self, cli, username):
        r = cli.post(
            "/api/accounts/register",
            json={"username": username, "name": username, "password": "strong-password-310"},
            environ_base={"REMOTE_ADDR": self._ip},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def _api(self, cli, path, body=None, token=None, code=200):
        headers = {"X-Project-ID": "default"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        r = cli.open(path, method="GET" if body is None else "POST", json=body, headers=headers)
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    def test_01_repeatable_paired_eval_and_traceability(self):
        """Preset 12-task batch (6 tuning + 6 blind) is repeatable with identical digests and full traceability."""
        samples = self._api(self.worker, "/api/engine/eval/samples", token=self.worker_tok)
        self.assertEqual(samples["total"], 12)
        self.assertEqual(samples["tuning_count"], 6)
        self.assertEqual(samples["blind_count"], 6)
        self.assertEqual(samples["sample_version"], "forge-bench-v1.0")

        req = {
            "strategy_id": "strat-csv-chart-lock",
            "strategy_version": "v1.0",
            "model_version": "fixed-local-eval-v1",
            "env_id": "teamagent-eval-env-py312",
            "budget_cny": 5.0,
            "order_mode": "alternating",
            "seed": 42,
        }
        r1 = self._api(self.owner, "/api/engine/eval/batches", req, self.owner_tok)
        r2 = self._api(self.owner, "/api/engine/eval/batches", req, self.owner_tok)

        self.assertEqual(r1["summary"]["verdict"], "pass_candidate_for_trial")
        self.assertEqual(r1["summary"]["blind"], r2["summary"]["blind"])
        self.assertEqual(r1["summary"]["tuning"], r2["summary"]["tuning"])
        self.assertEqual(
            [(x["task_id"], x["mode"], x["run_order"], x["artifact_sha256"]) for x in r1["runs"]],
            [(x["task_id"], x["mode"], x["run_order"], x["artifact_sha256"]) for x in r2["runs"]],
        )
        # Verify alternating order: task 0 starts with 'off', task 1 starts with 'on'
        self.assertEqual(r1["runs"][0]["mode"], "off")
        self.assertEqual(r1["runs"][1]["mode"], "on")
        self.assertEqual(r1["runs"][2]["mode"], "on")
        self.assertEqual(r1["runs"][3]["mode"], "off")

        # Verify traceability via GET batch detail
        detail = self._api(self.worker, f"/api/engine/eval/batches/{r1['batch_id']}", token=self.worker_tok)
        self.assertEqual(detail["batch"]["strategy_version"], "v1.0")
        self.assertEqual(detail["batch"]["sample_version"], "forge-bench-v1.0")
        self.assertEqual(len(detail["runs"]), 24)
        self.assertIn("样本局限", detail["markdown"])
        self.assertIn("成本计算公式", detail["markdown"])

    def test_02_detects_check_regression_cost_degradation_and_insufficient_evidence(self):
        """Evaluator flags check regression (quarantined), cost degradation (candidate), and insufficient evidence."""
        # 1) Check regression -> reject_check_regression + quarantined
        reg = self._api(self.owner, "/api/engine/eval/batches", {
            "strategy_id": "strat-broken",
            "strategy_version": "v0.9-bad",
            "profile": "check_regression",
        }, self.owner_tok)
        self.assertEqual(reg["summary"]["verdict"], "reject_check_regression")
        self.assertGreater(reg["summary"]["blind"]["forge_on"]["severe_error_count"], 0)
        self.assertEqual(reg["governance"]["state"], "quarantined")
        self._api(self.owner, f"/api/engine/eval/batches/{reg['batch_id']}/decision",
                  {"decision": "approve_trial"}, self.owner_tok, code=422)

        # 2) Cost degradation -> reject_cost_degradation + stays candidate
        cost = self._api(self.owner, "/api/engine/eval/batches", {
            "strategy_id": "strat-expensive",
            "strategy_version": "v1.1-costly",
            "profile": "cost_degradation",
        }, self.owner_tok)
        self.assertEqual(cost["summary"]["verdict"], "reject_cost_degradation")
        self.assertGreater(cost["summary"]["blind"]["delta"]["cost_per_qualified_ratio"], 1.15)
        self.assertEqual(cost["governance"]["state"], "candidate")
        self._api(self.owner, f"/api/engine/eval/batches/{cost['batch_id']}/decision",
                  {"decision": "approve_trial"}, self.owner_tok, code=422)

        # 3) Insufficient blind samples -> insufficient_evidence + stays candidate
        insuff = self._api(self.owner, "/api/engine/eval/batches", {
            "strategy_id": "strat-small-sample",
            "strategy_version": "v1.0-small",
            "max_blind_tasks": 2,
        }, self.owner_tok)
        self.assertEqual(insuff["summary"]["verdict"], "insufficient_evidence")
        self.assertEqual(insuff["governance"]["state"], "candidate")
        self._api(self.owner, f"/api/engine/eval/batches/{insuff['batch_id']}/decision",
                  {"decision": "approve_trial"}, self.owner_tok, code=422)

    def test_03_human_review_trial_rollback_and_authorized_share(self):
        """Passing strategy enters approved-team trial after human review, supports authorized share and rollback."""
        batch = self._api(self.owner, "/api/engine/eval/batches", {
            "strategy_id": "strat-governed",
            "strategy_version": "v2.0",
            "order_mode": "random",
            "seed": 7,
        }, self.owner_tok)
        self.assertEqual(batch["summary"]["verdict"], "pass_candidate_for_trial")

        # Non-admin cannot approve trial
        self._api(self.worker, f"/api/engine/eval/batches/{batch['batch_id']}/decision",
                  {"decision": "approve_trial"}, self.worker_tok, code=403)

        # Admin approves trial for this team
        dec = self._api(self.owner, f"/api/engine/eval/batches/{batch['batch_id']}/decision", {
            "decision": "approve_trial",
            "approved_team": self.team_id,
            "note": "盲测 6/6 通过，批准在本团队内试用",
        }, self.owner_tok)
        self.assertEqual(dec["governance"]["state"], "trial")
        self.assertEqual(dec["governance"]["approved_team"], self.team_id)

        # Cross-team share requires explicit authorization + applicability note
        self._api(self.owner, "/api/engine/eval/strategies/strat-governed/share",
                  {"authorized": False, "applicability_note": "适用于科研 CSV 单位核验"}, self.owner_tok, code=403)
        self._api(self.owner, "/api/engine/eval/strategies/strat-governed/share",
                  {"authorized": True, "applicability_note": "太短"}, self.owner_tok, code=422)
        shared = self._api(self.owner, "/api/engine/eval/strategies/strat-governed/share", {
            "authorized": True,
            "applicability_note": "仅适用于科研/研发固定输入 CSV 单位检查与依赖锁核验场景",
        }, self.owner_tok)
        self.assertEqual(shared["governance"]["share_authorized"], 1)

        # Rollback revokes trial & clears sharing
        rb = self._api(self.owner, "/api/engine/eval/strategies/strat-governed/rollback", {
            "target_state": "candidate",
            "reason": "发现新边界场景，回退至候选重新盲测",
        }, self.owner_tok)
        self.assertEqual(rb["governance"]["state"], "candidate")
        self.assertEqual(rb["governance"]["share_authorized"], 0)
        self.assertEqual(rb["governance"]["approved_team"], "")


if __name__ == "__main__":
    unittest.main()
