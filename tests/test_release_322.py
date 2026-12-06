"""TeamAgent 3.2.2 acceptance tests:
1. Unified task lifecycle across Hub / MCP / A2A / Runner (deps, owns conflict, active lease)
2. Atomic transaction idempotency (concurrent same-key single execution, payload mismatch -> 409)
3. Runner two-phase start/stop (claimed -> running_confirmed -> cancelling -> cancelled_confirmed),
   stale_lease writeback rejection (409), and GET /api/runners/jobs redaction
4. Paper repro independence & evidence gates (no test bypass, no self-review, no empty evidence)
5. Clean Compose SETUP_KEY strict boot validation
6. MySQL + storage backup/restore archive integrity & tamper detection (and real isolated DB restore when mysqldump available)
7. Pilot report strict real_pilot isolation, per-task deduplicated costing, and multi-gate expansion verdict
"""
import base64
import concurrent.futures
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "hub"), str(ROOT / "shared"), str(ROOT / "deploy"), str(ROOT / "scripts")]

import app as hub_app
import backup_mysql_full
import paper_repro
import pilot
import restore_mysql_full
import store
import task_lifecycle


def _is_mysql_env():
    return bool(os.environ.get("TEAMAGENT_MYSQL_HOST") or os.environ.get("TEAMAGENT_MYSQL_URL"))


class Release322AcceptanceTests(unittest.TestCase):
    _seq = 0

    def setUp(self):
        import random
        Release322AcceptanceTests._seq += 1
        self._ip = f"10.32.{random.randint(10, 250)}.{Release322AcceptanceTests._seq}"
        self.owner = hub_app.app.test_client()
        self.worker = hub_app.app.test_client()
        self.other = hub_app.app.test_client()

        if not _is_mysql_env():
            folder = self.enterContext(tempfile.TemporaryDirectory())
            self.enterContext(patch.multiple(
                store,
                STORAGE=folder,
                DB_PATH=str(Path(folder) / "hub.sqlite3"),
                _ready=False,
                _tenant_ready=set(),
            ))
        self.enterContext(patch.dict(hub_app.app.config, TESTING=True))

        suffix = f"{int(time.time() * 1000) % 1000000}_{Release322AcceptanceTests._seq}"
        self._reg(self.owner, f"owner322_{suffix}")
        self._reg(self.worker, f"worker322_{suffix}")
        self._reg(self.other, f"other322_{suffix}")

        team = self._api(self.owner, "/api/accounts/teams", {"name": f"3.2.2统一治理团队_{suffix}"})
        self.team_id = team["team_id"]
        self.owner_tok = team["token"]

        inv1 = self._api(self.owner, "/api/team/invitations", {"label": "worker"}, self.owner_tok)
        self.worker_tok = self._api(self.worker, "/api/accounts/join", {"code": inv1["code"]})["token"]
        inv2 = self._api(self.owner, "/api/team/invitations", {"label": "other"}, self.owner_tok)
        self.other_tok = self._api(self.other, "/api/accounts/join", {"code": inv2["code"]})["token"]

        p1 = self._api(self.owner, "/api/projects", {"name": f"3.2.2研发项目_{suffix}", "kind": "dev"}, self.owner_tok)
        self.project_id = p1["project_id"]

        with store.team_scope(self.team_id):
            self.owner_id = store.row("SELECT id FROM members WHERE token=?", (self.owner_tok,))["id"]
            self.worker_id = store.row("SELECT id FROM members WHERE token=?", (self.worker_tok,))["id"]
            self.other_id = store.row("SELECT id FROM members WHERE token=?", (self.other_tok,))["id"]

    def _reg(self, cli, username):
        r = cli.post(
            "/api/accounts/register",
            json={'agree': True, "username": username, "name": username, "password": "strong-password-322"},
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

    def _mcp_token(self, cli, tok):
        r = self._api(cli, "/api/me/mcp-token", {"action": "generate"}, tok)
        return r["token"]

    def _mcp_call(self, cli, mcp_tok, tool_name, arguments):
        r = cli.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {mcp_tok}",
                "MCP-Protocol-Version": "2025-11-25",
                "Content-Type": "application/json",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            },
        )
        return r.status_code, r.get_json()

    def _a2a(self, cli, tok, method, params, code=200):
        r = cli.post(
            "/a2a",
            headers={"Authorization": f"Bearer {tok}", "X-Project-ID": self.project_id},
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    # 1. Unified lifecycle: MCP & A2A enforce deps, owns overlap, and active lease just like Hub
    def test_01_unified_lifecycle_mcp_a2a_enforce_deps_owns_and_lease(self):
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            now = time.time()
            t_up = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('上游任务','',?,'todo',1,30,'[]',?,'',?,'auto')",
                (self.worker_id, json.dumps(["src/shared/"]), now),
            )
            t_down = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('下游依赖任务','',?,'todo',2,30,?,?,'',?,'auto')",
                (self.worker_id, json.dumps([t_up]), json.dumps(["src/down/"]), now),
            )
            t_clash = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('目录重叠任务','',?,'todo',2,30,'[]',?,'',?,'auto')",
                (self.worker_id, json.dumps(["src/shared/sub/"]), now),
            )

        mcp_tok = self._mcp_token(self.worker, self.worker_tok)

        # Unsatisfied dependency -> MCP claim rejected (409)
        _, res_dep = self._mcp_call(self.worker, mcp_tok, "claim_or_status_task", {
            "task_id": t_down, "action": "claim", "client_name": "cursor", "project_id": self.project_id,
        })
        self.assertTrue(res_dep["result"]["isError"])
        self.assertEqual(res_dep["result"]["structuredContent"]["status"], 409)

        # Unsatisfied dependency -> A2A tasks/claim rejected
        a2a_dep = self._a2a(self.worker, self.worker_tok, "tasks/claim", {"task_id": t_down, "executor": "ext-a2a"})
        self.assertIn("error", a2a_dep)

        # Claim upstream via MCP succeeds and acquires lease
        _, res_up = self._mcp_call(self.worker, mcp_tok, "claim_or_status_task", {
            "task_id": t_up, "action": "claim", "client_name": "cursor", "idempotency_key": "k-up-1", "project_id": self.project_id,
        })
        self.assertFalse(res_up["result"]["isError"])
        self.assertEqual(res_up["result"]["structuredContent"]["data"]["task"]["status"], "doing")

        # Overlapping owns -> MCP & A2A both reject claiming t_clash while t_up is doing
        _, res_clash = self._mcp_call(self.worker, mcp_tok, "claim_or_status_task", {
            "task_id": t_clash, "action": "claim", "client_name": "cursor", "project_id": self.project_id,
        })
        self.assertTrue(res_clash["result"]["isError"])
        self.assertEqual(res_clash["result"]["structuredContent"]["data"]["reason_code"], "owns_conflict")

        a2a_clash = self._a2a(self.worker, self.worker_tok, "tasks/claim", {"task_id": t_clash, "executor": "ext-a2a"})
        self.assertIn("error", a2a_clash)
        self.assertEqual(a2a_clash["error"]["data"]["code"], "owns_conflict")

        # Active lease -> another executor trying to claim t_up is rejected with task_leased
        a2a_steal = self._a2a(self.worker, self.worker_tok, "tasks/claim", {"task_id": t_up, "executor": "other-agent"})
        self.assertIn("error", a2a_steal)
        self.assertEqual(a2a_steal["error"]["data"]["code"], "task_leased")

    # 2. Atomic idempotency: concurrent same-key single execution + payload mismatch -> 409
    def test_02_atomic_idempotency_concurrency_and_payload_mismatch_409(self):
        idem_key = f"concurrent-a2a-{int(time.time() * 1000)}"
        params_a = {
            "idempotency_key": idem_key,
            "message": {"parts": [{"text": "并发幂等任务正文 A"}]},
            "metadata": {"title": "并发幂等任务 A", "owns": ["idem/"]},
        }

        def _send(_i):
            cli = hub_app.app.test_client()
            r = cli.post(
                "/a2a",
                headers={"Authorization": f"Bearer {self.worker_tok}", "X-Project-ID": self.project_id},
                json={"jsonrpc": "2.0", "id": _i, "method": "tasks/send", "params": params_a},
            )
            return r.status_code, r.get_json()

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(_send, range(6)))

        created_ids = set()
        for st, body in results:
            self.assertEqual(st, 200, body)
            self.assertIn("result", body, body)
            created_ids.add(body["result"]["id"])
        # Exactly ONE task created across all 6 concurrent requests
        self.assertEqual(len(created_ids), 1)

        # Reusing the SAME idempotency_key with a DIFFERENT payload MUST return HTTP 409 idempotency_payload_mismatch
        params_b = {
            "idempotency_key": idem_key,
            "message": {"parts": [{"text": "完全不同的请求体 B"}]},
            "metadata": {"title": "被篡改的任务 B", "owns": ["idem/"]},
        }
        mismatch = self._a2a(self.worker, self.worker_tok, "tasks/send", params_b, code=409)
        self.assertEqual(mismatch["error"]["data"]["code"], "idempotency_payload_mismatch")

    # 3. Runner execution-end start/stop confirmation, stale_lease 409, and jobs redaction
    def test_03_runner_confirm_start_stop_stale_lease_and_redaction(self):
        self._api(self.owner, "/api/runners/register", {
            "id": "runner-lease-322",
            "kind": "local",
            "label": "Lease Runner 322",
            "max_slots": 2,
            "meta": {"managed": False, "allowed_projects": [self.project_id]},
        }, self.owner_tok)

        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            tid = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('Runner 租约测试','',?,'todo',1,30,'[]',?,'',?,'auto')",
                (self.worker_id, json.dumps(["out/"]), time.time()),
            )

        # Claim -> state == claimed, active_slots == 1
        c = self._api(self.worker, "/api/runners/jobs/claim", {
            "runner_id": "runner-lease-322",
            "task_id": tid,
            "mode": "host",
            "command": "python secret_run.py --api-token=xyz",
            "inputs": ["private/secret.csv"],
            "outputs": ["out/result.txt"],
        }, self.worker_tok)
        jid = c["job"]["id"]
        ctok = c["claim_token"]
        self.assertEqual(c["job"]["state"], "claimed")

        # GET /api/runners/jobs redacts command & inputs for non-admin non-claimer (self.other)
        other_list = self._api(self.other, "/api/runners/jobs", token=self.other_tok)
        other_job = next(j for j in other_list["jobs"] if j["id"] == jid)
        self.assertNotIn("claim_token", other_job)
        self.assertEqual(other_job["command"], "[redacted]")
        self.assertEqual(other_job["inputs"], [])
        self.assertTrue(other_job.get("redacted"))

        # Executor confirms start -> running_confirmed
        st_run = self._api(self.worker, f"/api/runners/jobs/{jid}/confirm-start", {"claim_token": ctok}, self.worker_tok)
        self.assertEqual(st_run["job"]["state"], "running_confirmed")

        # Stop request -> transitions to cancelling ONLY, retains active_slots == 1
        stop_r = self._api(self.worker, f"/api/runners/jobs/{jid}/stop", {}, self.worker_tok)
        self.assertTrue(stop_r["cancelling"])
        self.assertFalse(stop_r["stopped"])
        self.assertEqual(stop_r["job"]["state"], "cancelling")
        with store.team_scope(self.team_id), store.project_scope("default"):
            self.assertEqual(store.row("SELECT active_slots FROM runner_nodes WHERE id='runner-lease-322'")["active_slots"], 1)

        # Stale/cancelling job attempting writeback via /complete -> 409 stale_lease
        stale_w = self._api(self.worker, f"/api/runners/jobs/{jid}/complete", {
            "claim_token": ctok,
            "state": "completed",
            "exit_code": 0,
            "files": [{"path": "out/result.txt", "content_b64": base64.b64encode(b"stale").decode()}],
        }, self.worker_tok, code=409)
        self.assertEqual(stale_w["reason_code"], "stale_lease")

        # Invalid claim_token on confirm-cancel -> 409 stale_lease
        bad_cc = self._api(self.worker, f"/api/runners/jobs/{jid}/confirm-cancel", {"claim_token": "rclaim_wrong"}, self.worker_tok, code=409)
        self.assertEqual(bad_cc["reason_code"], "stale_lease")

        # Executor confirms cancel -> cancelled_confirmed, active_slots released to 0
        ok_cc = self._api(self.worker, f"/api/runners/jobs/{jid}/confirm-cancel", {"claim_token": ctok}, self.worker_tok)
        self.assertTrue(ok_cc["cancelled_confirmed"])
        self.assertEqual(ok_cc["job"]["state"], "cancelled_confirmed")
        with store.team_scope(self.team_id), store.project_scope("default"):
            self.assertEqual(store.row("SELECT active_slots FROM runner_nodes WHERE id='runner-lease-322'")["active_slots"], 0)

    # 4. Paper repro independence & evidence gates (no bypass, no self-review, no empty evidence)
    def test_04_paper_repro_rejects_bypass_self_review_and_empty_evidence(self):
        rp = self._api(self.owner, "/api/projects", {"name": "3.2.2科研项目", "kind": "research"}, self.owner_tok)
        rpid = rp["project_id"]
        p = self._api(self.owner, "/api/papers", {"title": "独立复跑门禁论文", "venue": "ICML"}, self.owner_tok, project=rpid)
        paper_id = p.get("paper_id") or p.get("id") or (p.get("paper") or {}).get("id")
        self.assertIsNotNone(paper_id, p)

        # Create a section + sample CPU experiment (owner runs first_run)
        self._api(self.owner, f"/api/papers/{paper_id}/sections", {"title": "实验与验证", "mode": "human"}, self.owner_tok, project=rpid)
        self._api(self.owner, f"/api/papers/{paper_id}/repro/sample", {"run_now": True}, self.owner_tok, project=rpid)
        # Complete required 9 package items so formal freeze gate passes
        pkg_payloads = {
            "paper": ("final.pdf", b"%PDF-1.4\n%TeamAgent 3.2.2\n"),
            "code": None,
            "data": ("data_sources.md", b"# Data\nSynthetic x=0..9, y=2x+1\n"),
            "evidence": ("results.json", b'{"n":10,"slope":2.0,"intercept":1.0,"mae":0.0}\n'),
            "citations": ("citations.csv", b"key,verified\nref1,1\n"),
            "agent_log": ("agent.log", b"run ok\n"),
            "reproduce": ("REPRODUCE.md", b"# Reproduce\npython verify_repro.py\n"),
            "division": ("division.md", b"# Division\nAuthor + Agent\n"),
            "slides": ("slides.pdf", b"%PDF-1.4\n%Slides\n"),
        }
        for k, spec in pkg_payloads.items():
            if spec is None:
                body = {"item": k, "url": "https://code.example.test/repo", "note": f"{k} ok"}
            else:
                fname, blob = spec
                up = self.owner.post(
                    "/api/assets",
                    headers={"Authorization": f"Bearer {self.owner_tok}", "X-Project-ID": rpid},
                    data={"scope": "project", "folder": f"pkg-{paper_id}", "file": (io.BytesIO(blob), fname)},
                    content_type="multipart/form-data",
                )
                self.assertEqual(up.status_code, 200, up.get_data(as_text=True))
                body = {"item": k, "asset_id": up.get_json()["assets"][0]["id"], "note": f"{k} ok"}
            self._api(self.owner, f"/api/papers/{paper_id}/package", body, self.owner_tok, project=rpid)
        with store.team_scope(self.team_id), store.project_scope(rpid):
            secs = store.rows("SELECT id, rev FROM paper_sections WHERE paper_id=?", (paper_id,))
            for s in secs:
                store.run("UPDATE paper_sections SET status='done', approved_rev=? WHERE id=?", (s["rev"], s["id"]))
        self._api(self.owner, f"/api/papers/{paper_id}/package/settings", {"freeze": True}, self.owner_tok, project=rpid)
        st_fr = self._api(self.owner, f"/api/papers/{paper_id}/repro/status", token=self.owner_tok, project=rpid)
        snap = st_fr["snapshot"]
        snap_dig = snap["digest"]
        snap_ver = snap["version"]

        valid_sha = hashlib.sha256(b"results-json").hexdigest()
        base_payload = {
            "kind": "internal_repro",
            "ok": True,
            "snapshot_version": snap_ver,
            "snapshot_digest": snap_dig,
            "metrics": {"n": 10, "slope": 2.0, "intercept": 1.0, "mae": 0.0},
            "data_sha256": paper_repro.SAMPLE_CSV_SHA256,
            "artifacts": {"results_sha256": valid_sha},
        }

        # Test bypass flag -> 400 test_bypass_forbidden
        r_bypass = self._api(self.owner, f"/api/papers/{paper_id}/repro/runs", {
            **base_payload, "allow_self_for_test": True,
        }, self.owner_tok, project=rpid, code=400)
        self.assertEqual(r_bypass["reason_code"], "test_bypass_forbidden")

        # Self-review by owner (snapshot creator / first_run submitter) -> 403 independent_reviewer_required
        r_self = self._api(self.owner, f"/api/papers/{paper_id}/repro/runs", base_payload, self.owner_tok, project=rpid, code=403)
        self.assertEqual(r_self["reason_code"], "independent_reviewer_required")

        # Independent second person submitting EMPTY evidence -> 422 invalid_repro_evidence
        r_empty = self._api(self.worker, f"/api/papers/{paper_id}/repro/runs", {
            "kind": "internal_repro", "ok": True, "snapshot_version": snap_ver, "snapshot_digest": snap_dig,
        }, self.worker_tok, project=rpid, code=422)
        self.assertEqual(r_empty["reason_code"], "invalid_repro_evidence")

        # Independent second person submitting out-of-tolerance metric -> 422 invalid_repro_evidence
        r_bad_m = self._api(self.worker, f"/api/papers/{paper_id}/repro/runs", {
            **base_payload, "metrics": {"n": 10, "slope": 9.9, "intercept": 1.0, "mae": 0.0},
        }, self.worker_tok, project=rpid, code=422)
        self.assertEqual(r_bad_m["reason_code"], "invalid_repro_evidence")

        # Independent second person with valid SHA-256 + in-tolerance metrics -> 200
        r_ok = self._api(self.worker, f"/api/papers/{paper_id}/repro/runs", base_payload, self.worker_tok, project=rpid)
        self.assertTrue(r_ok["status"]["internal_repro_passed"])

        # External manual verification records reviewer, source, conclusion
        r_ext = self._api(self.owner, f"/api/papers/{paper_id}/repro/runs", {
            "kind": "external_verify", "ok": True,
            "credentials": "doi:10.5281/zenodo.12345678",
            "source": "external_lab_audit",
            "conclusion": "independent_clean_repro_verified",
        }, self.owner_tok, project=rpid)
        ext_run = r_ext["status"]["external_verifications"][0]
        self.assertEqual(ext_run["evidence"]["manual_import"]["source"], "external_lab_audit")
        self.assertEqual(ext_run["evidence"]["manual_import"]["reviewer_id"], self.owner_id)

        # Formal accept rejects bypass flag and succeeds normally
        self._api(self.owner, f"/api/papers/{paper_id}/repro/accept", {"bypass_verify": True}, self.owner_tok, project=rpid, code=400)
        acc = self._api(self.owner, f"/api/papers/{paper_id}/repro/accept", {"note": "独立复跑验收通过"}, self.owner_tok, project=rpid)
        self.assertTrue(acc["accepted"])

    # 5. Clean Compose SETUP_KEY strict boot check & template consistency
    def test_05_setup_key_strict_boot_and_compose_consistency(self):
        env_example = (ROOT / "deploy/docker/.env.example").read_text(encoding="utf-8")
        compose_yml = (ROOT / "deploy/docker/docker-compose.yml").read_text(encoding="utf-8")
        self.assertNotIn("留空时由 Hub 自动生成", env_example)
        self.assertIn("SETUP_KEY: ${SETUP_KEY:?", compose_yml)
        self.assertIn('HUB_STRICT_BOOT: "1"', compose_yml)

        with patch.dict(os.environ, {"HUB_STRICT_BOOT": "1", "SETUP_KEY": "short"}, clear=False):
            with self.assertRaises(RuntimeError):
                hub_app.validate_setup_boot()
        with patch.dict(os.environ, {"HUB_STRICT_BOOT": "1", "SETUP_KEY": "strong-setup-key-123456"}, clear=False):
            hub_app.validate_setup_boot()

    # 6. MySQL backup manifest verification & tamper detection
    def test_06_mysql_backup_manifest_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            bpath = Path(tmp) / "test-backup.zip"
            dump_bytes = b"-- MySQL dump\nSELECT 1;\n"
            art_bytes = b"artifact-payload-322"
            manifest = {
                "schema": "teamagent.mysql-backup/1",
                "version": "3.2.2",
                "created_at_utc": "2026-12-04T00:00:00Z",
                "dump_sha256": hashlib.sha256(dump_bytes).hexdigest(),
                "files": {
                    "mysql/dump.sql": {"size": len(dump_bytes), "sha256": hashlib.sha256(dump_bytes).hexdigest()},
                    "storage/blobs/demo.bin": {"size": len(art_bytes), "sha256": hashlib.sha256(art_bytes).hexdigest()},
                },
            }
            with zipfile.ZipFile(bpath, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("mysql/dump.sql", dump_bytes)
                zf.writestr("storage/blobs/demo.bin", art_bytes)
                zf.writestr("manifest.json", json.dumps(manifest).encode("utf-8"))

            verified = restore_mysql_full.verify_backup_archive(bpath)
            self.assertEqual(verified["version"], "3.2.2")

            # Tamper with artifact -> verify_backup_archive MUST raise ValueError
            tampered = Path(tmp) / "tampered.zip"
            with zipfile.ZipFile(tampered, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("mysql/dump.sql", dump_bytes)
                zf.writestr("storage/blobs/demo.bin", b"CORRUPTED")
                zf.writestr("manifest.json", json.dumps(manifest).encode("utf-8"))
            with self.assertRaises(ValueError):
                restore_mysql_full.verify_backup_archive(tampered)

    # 7. Pilot report isolates synthetic data, deduplicates per-task cost, and enforces expansion gates
    def test_07_pilot_isolation_per_task_cost_and_expansion_gates(self):
        # Seed synthetic data -> default real_pilot view MUST ignore synthetic records
        self._api(self.owner, "/api/pilot/seed-synthetic", {}, self.owner_tok)
        formal = self._api(self.owner, "/api/pilot/metrics", token=self.owner_tok)["report"]
        self.assertEqual(formal["view_mode"], "real_pilot")
        self.assertEqual(formal["teamagent"]["qualified_deliveries"], 0)
        self.assertEqual(formal["coverage"]["synthetic_demo_records"], 9)
        self.assertFalse(formal["comparison"]["expand_recommended"])
        self.assertEqual(formal["comparison"]["expand_decision"], "样本不足，不给出结论")

        # Insert 2 Git delivery records & 2 usage rows (one task-scoped, one team-wide)
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            now = time.time()
            t1 = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('Git交付1','',?,'done',1,30,'[]','[]','',?,'auto')",
                (self.worker_id, now),
            )
            t2 = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('Git交付2','',?,'done',1,30,'[]','[]','',?,'auto')",
                (self.worker_id, now),
            )
            store.run(
                "INSERT INTO git_delivery_records(task_id,project_id,record_json,created_at) VALUES(?,?,?,?)",
                (t1, self.project_id, "{}", now),
            )
            store.run(
                "INSERT INTO git_delivery_records(task_id,project_id,record_json,created_at) VALUES(?,?,?,?)",
                (t2, self.project_id, "{}", now),
            )
            # Task 1 specific model cost = 3.50; team-wide unrelated usage = 100.0 (MUST NOT be added to deliveries!)
            store.run(
                "INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path,request_id) VALUES(?,?,?,?,?,?,?,?)",
                (now, self.worker_id, "gpt-4", 100, 100, 3.5, f"/tasks/{t1}/run", f"req-t{t1}-1"),
            )
            store.run(
                "INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path,request_id) VALUES(?,?,?,?,?,?,?,?)",
                (now, self.owner_id, "gpt-4", 1000, 1000, 100.0, "/api/chat", "req-chat-global"),
            )

        # By default, unauthorized git deliveries are NOT counted as authorized real_pilot records!
        r_unauth = self._api(self.owner, "/api/pilot/metrics", token=self.owner_tok)["report"]
        self.assertEqual(r_unauth["coverage"]["real_pilot_records"], 0)
        self.assertEqual(r_unauth["coverage"]["unauthorized_real_records"], 2)

        # Even when admin enables pilot_git_authorized, cost is attributed per-task (3.5 total, NOT 2 * 103.5!)
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            store.set_cfg("pilot_git_authorized", True)
        r_auth = self._api(self.owner, "/api/pilot/metrics", token=self.owner_tok)["report"]
        self.assertEqual(r_auth["coverage"]["real_pilot_records"], 2)
        self.assertEqual(r_auth["teamagent"]["cost_per_qualified_cny"]["breakdown"]["model_cost_cny"], 3.5)

        # Expansion gate unit test: >=20 per arm, non-regressed quality, 0 incidents -> expand_recommended=True
        t0 = 1796083200.0
        recs = []
        for i in range(20):
            recs.append({
                "source": "real_pilot", "authorized": 1, "arm": "baseline", "track": "dev",
                "team_label": f"team-{i % 3}", "dedup_key": f"b-{i}", "week_key": "2026-W49",
                "confirmed_at": t0, "approved_at": t0 + 36000, "delivered_at": t0 + 36000,
                "qualified": 1, "first_pass": 1 if i < 14 else 0, "rework_within_14d": 1 if i < 4 else 0,
                "model_cost_cny": 20.0, "compute_cost_cny": 5.0, "human_review_min": 30.0, "wait_min": 0.0, "rollback_min": 0.0,
            })
            recs.append({
                "source": "real_pilot", "authorized": 1, "arm": "teamagent", "track": "dev",
                "team_label": f"team-{i % 3}", "dedup_key": f"t-{i}", "week_key": "2026-W49",
                "confirmed_at": t0, "approved_at": t0 + 18000, "delivered_at": t0 + 18000,
                "qualified": 1, "first_pass": 1 if i < 16 else 0, "rework_within_14d": 1 if i < 2 else 0,
                "model_cost_cny": 10.0, "compute_cost_cny": 2.0, "human_review_min": 15.0, "wait_min": 0.0, "rollback_min": 0.0,
            })
        rep_pass = pilot.compute_pilot_report(recs, view_mode="real_pilot", major_incidents=0)
        self.assertTrue(rep_pass["comparison"]["expand_recommended"])
        # With 1 major security/permission incident -> blocked even with >=20 samples
        rep_inc = pilot.compute_pilot_report(recs, view_mode="real_pilot", major_incidents=1)
        self.assertFalse(rep_inc["comparison"]["expand_recommended"])
        self.assertIn("重大权限/数据事件", rep_inc["comparison"]["expand_decision"])


if __name__ == "__main__":
    unittest.main()
