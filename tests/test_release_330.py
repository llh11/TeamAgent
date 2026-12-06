"""TeamAgent 3.3.0 acceptance tests:
1. Git Issue binding with accept_items, external writeback gate & retry, and Delivery Ledger aggregation
2. Default Single-Executor scheduling & explicit parallel_eligible rationale (orchestration.analyze)
3. MCP 2026-07-28 stateless core + legacy 2025-11-25 compatibility, tiered scopes (read/claim/submit), and short-lived token refresh
4. A2A 1.0 Agent Card + 0.2 compatibility, message/send, and replayable lifecycle stages (claimed / executor_confirmed / human_approved)
5. Workflow Run RO-Crate minimal JSON-LD export (API + repro ZIP)
6. Real pilot study config (arm tags, sample gate, censoring, anomaly categories) and MD/CSV export preserving numerator/denominator/missing/failures
"""
import hashlib
import base64
import csv
import io
import json
import os
import random
import sys
import tempfile
import time
import unittest
import urllib.error
import uuid
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "hub"), str(ROOT / "shared")]

import app as hub_app
import git_bridge
import orchestration
import paper_repro
import store


def _is_mysql_env():
    return bool(os.environ.get("TEAMAGENT_MYSQL_HOST") or os.environ.get("TEAMAGENT_MYSQL_URL"))


class Release330AcceptanceTests(unittest.TestCase):
    _seq = 0

    def setUp(self):
        Release330AcceptanceTests._seq += 1
        self._ip = f"10.33.{random.randint(10, 250)}.{Release330AcceptanceTests._seq}"
        self.owner = hub_app.app.test_client()
        self.worker = hub_app.app.test_client()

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

        suffix = uuid.uuid4().hex[:12]
        self._reg(self.owner, f"owner330_{suffix}")
        self._reg(self.worker, f"worker330_{suffix}")

        team = self._api(self.owner, "/api/accounts/teams", {"name": f"3.3.0真实试点团队_{suffix}"})
        self.team_id = team["team_id"]
        self.owner_tok = team["token"]

        inv = self._api(self.owner, "/api/team/invitations", {"label": "worker"}, self.owner_tok)
        self.worker_tok = self._api(self.worker, "/api/accounts/join", {"code": inv["code"]})["token"]

        p1 = self._api(self.owner, "/api/projects", {"name": f"3.3.0研发主试点_{suffix}", "kind": "dev"}, self.owner_tok)
        self.project_id = p1["project_id"]

        with store.team_scope(self.team_id):
            self.owner_id = store.row("SELECT id FROM members WHERE token=?", (self.owner_tok,))["id"]
            self.worker_id = store.row("SELECT id FROM members WHERE token=?", (self.worker_tok,))["id"]

    def _reg(self, cli, username):
        r = cli.post(
            "/api/accounts/register",
            json={'agree': True, "username": username, "name": username, "password": "strong-password-330"},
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

    def _mcp_call(self, cli, mcp_tok, method, params, proto="2026-07-28", expected_http=200):
        headers = {"Authorization": f"Bearer {mcp_tok}", "MCP-Protocol-Version": proto}
        if proto == "2026-07-28":
            headers["Mcp-Method"] = method
            if method == "tools/call":
                headers["Mcp-Name"] = params["name"]
            params = {**params, "_meta": {
                "io.modelcontextprotocol/protocolVersion": proto,
                "io.modelcontextprotocol/clientInfo": {"name": "contract-tests", "version": "1"},
                "io.modelcontextprotocol/clientCapabilities": {},
            }}
        r = cli.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        self.assertEqual(r.status_code, expected_http, r.get_data(as_text=True))
        return r.get_json()

    def _a2a(self, cli, tok, method, params, proto="1.0", code=200):
        r = cli.post(
            "/a2a",
            headers={
                "Authorization": f"Bearer {tok}",
                "X-Project-ID": self.project_id,
                "A2A-Version": proto,
            },
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    def _acceptance_evidence(self, tid, items):
        content = b"verified fixture artifact\n"
        pushed = self._api(self.worker, "/api/repo/push", {"task_id": tid, "files": [
            {"path": path, "base_rev": 0, "content_b64": base64.b64encode(content).decode()} for _, path in items
        ]}, self.worker_tok)
        revisions = {f["path"]: f["rev"] for f in pushed["accepted"]}
        checks = [{"item_id": item_id, "path": path, "rev": revisions[path],
                   "sha": hashlib.sha256(content).hexdigest(), "check_id": "validation",
                   "verdict": "pass", "evidence": "checked fixture artifact"} for item_id, path in items]
        result = self._api(self.worker, f"/api/tasks/{tid}/agent-review", {
            "checks": checks,
            "verification": [{"check_id": "validation", "command": "verify fixture artifact", "exit": 0,
                              "output_sha256": hashlib.sha256(b"fixture artifact verified\n").hexdigest()}],
        }, self.worker_tok)
        self.assertEqual(result["result"]["verdict"], "pass")

    # 1. Git Issue binding, external writeback gate & Delivery Ledger aggregation
    def test_01_git_issue_bind_signoff_writeback_and_delivery_ledger(self):
        # Configure Git bridge with allow_external_write=False first
        cfg_r = self._api(self.owner, "/api/git/config", {
            "provider": "github",
            "repo_url": "https://git.example.test/teamagent-pilot/demo-app",
            "enabled": True,
            "allow_external_write": False,
            "external_token": "ghp_minimal_scope_token_example",
        }, self.owner_tok)
        self.assertTrue(cfg_r["config"]["has_external_token"])
        self.assertNotIn("external_token", cfg_r["config"])

        # Bind external Issue -> creates task with structured accept_items
        bind = self._api(self.owner, "/api/git/issues/bind-task", {
            "provider": "github",
            "issue_key": "teamagent-pilot/demo-app#42",
            "issue_url": "https://git.example.test/teamagent-pilot/demo-app/issues/42",
            "title": "修复登录态刷新竞态",
            "owns": ["src/auth/", "tests/test_auth.py"],
            "assignee": self.worker_id,
            "accept_items": [
                {"id": "req-fix", "text": "修复 token 刷新竞态", "path": "src/auth/session.py", "kind": "file", "required": True},
                {"id": "req-ut", "text": "补齐单测", "path": "tests/test_auth.py", "kind": "test", "required": True},
            ],
        }, self.owner_tok)
        tid = bind["task_id"]
        self.assertEqual(len(bind["accept_items"]), 2)

        self._api(self.owner, f"/api/git/tasks/{tid}/signoff", {}, self.owner_tok, code=409)
        self._api(self.worker, f"/api/tasks/{tid}/start", {}, self.worker_tok)
        # Seed evidence sources in the fixture and submit acceptance through the normal gate.
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            now = time.time()
            store.run(
                "INSERT INTO git_task_links(provider,kind,remote_id,task_id,state,url,updated,external_key,head_sha,branch,event_ts,meta) "
                "VALUES('github','pr','pr-42',?,'merged','https://git.example.test/teamagent-pilot/demo-app/pull/43',?,'#43','deadbeef1234','task/42-auth',?,'{}')",
                (tid, now, now),
            )
            store.run(
                "INSERT INTO git_task_links(provider,kind,remote_id,task_id,state,url,updated,external_key,head_sha,branch,event_ts,meta) "
                "VALUES('github','ci','ci-42',?,'success','https://github.com/teamagent-pilot/demo-app/actions/runs/99',?,'pytest','deadbeef1234','task/42-auth',?,?)",
                (tid, now, now, json.dumps({"name": "pytest"})),
            )
            store.run(
                "INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path,request_id) VALUES(?,?,?,?,?,?,?,?)",
                (now, self.worker_id, "gpt-4", 500, 300, 4.25, f"/tasks/{tid}/run", f"req-ledger-{tid}"),
            )

        self._acceptance_evidence(tid, [("req-fix", "src/auth/session.py"), ("req-ut", "tests/test_auth.py")])
        submitted = self._api(self.worker, f"/api/tasks/{tid}/progress", {"status": "done"}, self.worker_tok)
        self.assertEqual(submitted["status"], "review")
        self.assertTrue(submitted["human_signoff_required"])
        self._api(self.worker, f"/api/git/tasks/{tid}/signoff", {}, self.worker_tok, code=403)
        self._api(self.owner, f"/api/git/tasks/{tid}/signoff", {"head_sha": "previous-head"}, self.owner_tok, code=409)
        # Signoff with allow_external_write=False -> recorded_local (no external call)
        so = self._api(self.owner, f"/api/git/tasks/{tid}/signoff", {
            "note": "人工终审通过",
            "human_review_min": 15,
            "wait_min": 5,
            "rollback_min": 0,
        }, self.owner_tok)
        self.assertEqual(so["backlink_status"], "recorded_local")
        rec_id = so["record_id"]

        self.assertIn(f"ledger={tid}", so["record"]["backlink"]["markdown"])
        # Mock only network I/O and verify a partial failure retries only the failed target.
        self._api(self.owner, "/api/git/config", {
            "allow_external_write": True, "external_api_base": "https://api.example.test",
        }, self.owner_tok)
        response = MagicMock()
        response.__enter__.return_value.status = 201
        with patch.object(git_bridge.netguard, "urlopen", side_effect=[
            response, urllib.error.HTTPError("https://api.example.test", 503, "unavailable", {}, None), response,
        ]) as post:
            rt = self._api(self.owner, f"/api/git/deliveries/{rec_id}/retry-writeback", {}, self.owner_tok)
            self.assertEqual(rt["backlink_status"], "write_failed")
            rt = self._api(self.owner, f"/api/git/deliveries/{rec_id}/retry-writeback", {}, self.owner_tok)
            self.assertEqual(rt["backlink_status"], "written_external")
            self.assertEqual([c.args[0].full_url.rsplit("/", 2)[-2] for c in post.call_args_list], ["42", "43", "43"])
            self.assertIn("deadbeef1234", json.loads(post.call_args.args[0].data)["body"])

        # Verify Delivery Ledger aggregates issue + revision + CI + signoff + full cost breakdown
        ledger = self._api(self.worker, f"/api/git/tasks/{tid}/ledger", token=self.worker_tok)["ledger"]
        self.assertEqual(ledger["issue"]["key"], "teamagent-pilot/demo-app#42")
        self.assertEqual(ledger["revision"]["head_sha"], "deadbeef1234")
        self.assertEqual(ledger["ci_evidence"]["status"], "success")
        self.assertTrue(ledger["human_signoff"]["signed_off"])
        self.assertEqual(ledger["human_signoff"]["backlink"]["status"], "written_external")
        self.assertEqual(ledger["cost_breakdown"]["model_cost_cny"], 4.25)
        self.assertEqual(ledger["cost_breakdown"]["human_review_min"], 15.0)
        self.assertIsNotNone(ledger["cost_breakdown"]["total_cost_cny"])
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            store.run("UPDATE git_task_links SET head_sha='new-head' WHERE task_id=? AND kind='pr'", (tid,))
        changed = self._api(self.worker, f"/api/git/tasks/{tid}/ledger", token=self.worker_tok)["ledger"]
        self.assertEqual(changed["ci_evidence"]["status"], "none")
        self.assertFalse(changed["human_signoff"]["signed_off"])
        self.assertFalse(changed["human_signoff"]["writeback_retryable"])

    def test_git_provider_comment_endpoints(self):
        cases = (
            ("github", "https://github.com/org/repo/pull/23", "",
             "https://api.github.com/repos/org/repo/issues/23/comments"),
            ("gitlab", "https://gitlab.com/org/group/repo/-/merge_requests/9", "https://gitlab.com/api/v4",
             "https://gitlab.com/api/v4/projects/org%2Fgroup%2Frepo/merge_requests/9/notes"),
            ("gitee", "https://gitee.com/org/repo/issues/I8ABC", "",
             "https://gitee.com/api/v5/repos/org/repo/issues/I8ABC/comments"),
        )
        for provider, target, base, expected in cases:
            with self.subTest(provider=provider):
                self.assertEqual(git_bridge._external_comment_endpoint(provider, target, base), (expected, provider))

    # 2. Default Single-Executor scheduling & explicit parallel_eligible criteria
    def test_02_default_single_executor_and_parallel_eligibility_rationale(self):
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            now = time.time()
            # T1: independent, exclusive owns, has accept -> parallel_eligible=True
            t1 = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('独立模块A','',?,'todo',1,30,'[]',?,'提供单元测试通过',?,'auto')",
                (self.worker_id, json.dumps(["mod_a/"]), now),
            )
            # T2: depends on T1 -> single_executor (unmet dep)
            t2 = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('依赖下游B','',?,'todo',2,30,?,?,'集成测试通过',?,'auto')",
                (self.worker_id, json.dumps([t1]), json.dumps(["mod_b/"]), now),
            )
            # T3: no accept criteria -> single_executor
            t3 = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('缺验收标准C','',?,'todo',2,30,'[]',?,'',?,'auto')",
                (self.worker_id, json.dumps(["mod_c/"]), now),
            )
            # T4 & T5: overlapping owns -> both single_executor
            t4 = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('重叠目录D','',?,'todo',2,30,'[]',?,'验收D',?,'auto')",
                (self.worker_id, json.dumps(["shared_x/"]), now),
            )
            t5 = store.run(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                "VALUES('重叠子目录E','',?,'todo',2,30,'[]',?,'验收E',?,'auto')",
                (self.worker_id, json.dumps(["shared_x/sub/"]), now),
            )
            independent = store.run(
                "INSERT INTO tasks(title,assignee,status,deps,owns,accept,created_at) "
                "VALUES('独立模块F',?,'todo','[]',?,'核验 docs/runbook.md 完整性',?)",
                (self.owner_id, json.dumps(["docs/runbook.md"]), now),
            )
            analysis = orchestration.analyze()

        self.assertEqual(analysis["default_strategy"], "single_executor")
        by_id = {n["id"]: n for n in analysis["nodes"] if n["kind"] == "agent"}
        self.assertTrue(by_id[t1]["parallel_eligible"])
        self.assertEqual(by_id[t1]["recommended_strategy"], "parallel_eligible")
        for tid in (t2, t3, t4, t5):
            self.assertFalse(by_id[tid]["parallel_eligible"])
            self.assertEqual(by_id[tid]["recommended_strategy"], "single_executor")
            self.assertIn("默认单执行者", by_id[tid]["dispatch_rationale"])
        def claim(tid, key):
            return self._a2a(self.worker, self.worker_tok, "tasks/claim", {"id": tid, "idempotency_key": key})
        self.assertIn("result", claim(t1, "start-1"))
        self.assertIn("result", self._a2a(
            self.owner, self.owner_tok, "tasks/claim", {"id": independent, "idempotency_key": "start-independent"},
        ))
        self.assertEqual(claim(t3, "start-3")["error"]["data"]["code"], "single_executor")

    # 3. MCP 2026-07-28 stateless core + 2025-11-25 legacy + tiered scopes + short-lived token refresh
    def test_03_mcp_2026_07_28_dual_protocol_tiered_scopes_and_refresh(self):
        # Generate read-only tiered token
        read_r = self._api(self.worker, "/api/me/mcp-token", {"action": "generate", "scopes": "read", "ttl_sec": 300}, self.worker_tok)
        read_tok = read_r["token"]
        self.assertIsNotNone(read_r["expires_at"])

        discovery = self._mcp_call(self.worker, read_tok, "server/discover", {})["result"]
        self.assertEqual(discovery["resultType"], "complete")
        self.assertIn("2026-07-28", discovery["supportedVersions"])
        self._mcp_call(self.worker, read_tok, "initialize", {"protocolVersion": "2026-07-28"}, expected_http=404)

        # Handshake with legacy 2025-11-25 -> still supported
        init_old = self._mcp_call(self.worker, read_tok, "initialize", {"protocolVersion": "2025-11-25"}, proto="2025-11-25")["result"]
        self.assertEqual(init_old["protocolVersion"], "2025-11-25")

        # Read scope allows whoami & list_claimable_tasks, but denies claim_or_status_task (403 scope_denied)
        who = self._mcp_call(self.worker, read_tok, "tools/call", {"name": "whoami", "arguments": {"project_id": self.project_id}})["result"]
        self.assertFalse(who["isError"])
        denied = self._mcp_call(self.worker, read_tok, "tools/call", {
            "name": "claim_or_status_task", "arguments": {"task_id": 1, "action": "claim", "project_id": self.project_id},
        })["result"]
        self.assertTrue(denied["isError"])
        self.assertEqual(denied["structuredContent"]["data"]["code"], "scope_denied")

        task = self._a2a(self.worker, self.worker_tok, "tasks/send", {
            "metadata": {"title": "MCP 1.0 evidence task", "owns": ["mcp-evidence/"]},
        }, proto="0.2")["result"]
        args = {"project_id": self.project_id, "task_id": int(task["id"]), "client_name": "modern-fixture"}
        claim_tok = self._api(self.worker, "/api/me/mcp-token/refresh", {"scopes": "claim"}, self.worker_tok)["token"]
        self._mcp_call(self.worker, read_tok, "ping", {}, expected_http=401)
        submit_args = {**args, "summary": "提供可复核成果", "filename": "evidence.txt",
                       "content_b64": base64.b64encode(b"verified fixture evidence").decode(),
                       "idempotency_key": "submit-new-mcp", "ai_usage": {"no_ai": True}}
        denied_submit = self._mcp_call(self.worker, claim_tok, "tools/call", {
            "name": "submit_backlink_artifact", "arguments": submit_args,
        })["result"]
        self.assertEqual(denied_submit["structuredContent"]["data"]["code"], "scope_denied")

        ref = self._api(self.worker, "/api/me/mcp-token/refresh", {"scopes": "submit", "ttl_sec": 120}, self.worker_tok)
        submit_tok = ref["token"]
        self._mcp_call(self.worker, claim_tok, "ping", {}, expected_http=401)
        def call_tool(name, arguments):
            data = self._mcp_call(self.worker, submit_tok, "tools/call", {"name": name, "arguments": arguments})["result"]
            self.assertFalse(data["isError"], data)
            return data["structuredContent"]["data"]
        self.assertEqual(call_tool("whoami", {"project_id": self.project_id})["member"]["id"], self.worker_id)
        self.assertTrue(any(t["id"] == args["task_id"] and t["claimable"] for t in
                            call_tool("list_claimable_tasks", {"project_id": self.project_id})["tasks"]))
        self.assertEqual(call_tool("claim_or_status_task", {**args, "action": "claim"})["task"]["status"], "doing")
        self.assertEqual(call_tool("claim_or_status_task", args)["task"]["status"], "doing")
        submitted = call_tool("submit_backlink_artifact", submit_args)
        self.assertEqual(submitted["status"], "review")
        self.assertEqual(submitted["backlink_url"], f"/api/assets/{submitted['asset_id']}/file")
        replay = call_tool("submit_backlink_artifact", submit_args)
        self.assertTrue(replay["duplicate"])
        self.assertEqual(replay["asset_id"], submitted["asset_id"])
        with store.team_scope(self.team_id), store.project_scope("default"):
            self.assertEqual(store.row("SELECT COUNT(*) AS n FROM assets WHERE project=? AND task_id=?",
                                       (self.project_id, args["task_id"]))["n"], 1)

        # Expired token is rejected with 401
        import accounts as acc_mod
        expired_meta = json.dumps({"scopes": ["whoami"], "expires_at": time.time() - 10})
        if ref.get("scope") == "account":
            with acc_mod.registry(True) as db:
                db.execute("UPDATE account_mcp_tokens SET scopes=? WHERE digest=?", (expired_meta, acc_mod.digest(submit_tok)))
        else:
            with store.team_scope(self.team_id), store.project_scope("default"):
                store.run("UPDATE mcp_tokens SET scopes=? WHERE member_id=?", (expired_meta, self.worker_id))
        self._mcp_call(self.worker, submit_tok, "ping", {}, expected_http=401)

    # 4. A2A 1.0 Agent Card + 0.2 compatibility & replayable lifecycle stages
    def test_04_a2a_1_0_card_and_replayable_lifecycle_events(self):
        # Default Agent Card retains 0.2 compatibility and advertises both 0.2 and 1.0
        card_default = self.owner.get("/.well-known/agent.json").get_json()
        self.assertEqual(card_default["protocolVersion"], "0.2")
        self.assertEqual(card_default["supportedProtocolVersions"], ["0.2", "1.0"])

        # A2A 1.0 Agent Card exposes the handoff extension and supported interfaces.
        card_10 = self.owner.get("/.well-known/agent-card.json").get_json()
        extension = card_10["capabilities"]["extensions"][0]
        self.assertEqual(extension["params"]["eventStages"], ["claimed", "executor_confirmed", "human_approved"])
        self.assertTrue(any(i["protocolVersion"] == "1.0" for i in card_10["supportedInterfaces"]))
        self.assertEqual(card_10["securityRequirements"], [{"schemes": {"memberBearer": {"list": []}}}])

        # A2A 1.0 message/send -> tasks/claim (claimed) -> tasks/handoff (executor_confirmed) -> done (human_approved)
        sent = self._a2a(self.worker, self.worker_tok, "SendMessage", {
            "idempotency_key": "a2a10-send-1",
            "message": {"messageId": "a2a10-send-1", "role": "ROLE_USER", "parts": [{"text": "A2A 1.0 交接验证任务"}]},
            "metadata": {"title": "A2A 1.0 任务", "owns": ["a2a_out/"],
                         "accept_items": [{"id": "artifact", "text": "提供成果文件"}]},
        }, proto="1.0")["result"]["task"]
        self.assertEqual(sent["status"]["state"], "TASK_STATE_SUBMITTED")
        tid = int(sent["id"])

        def send_action(action, key, **metadata):
            return self._a2a(self.worker, self.worker_tok, "SendMessage", {"message": {
                "taskId": str(tid), "contextId": sent["contextId"], "messageId": key,
                "role": "ROLE_USER", "parts": [{"text": "提交交接"}],
                "metadata": {"teamagent": {"action": action, "executor": "cursor-a2a-1.0", **metadata}},
            }}, proto="1.0")

        claimed = send_action("claim", "a2a10-claim-1")["result"]["task"]
        self.assertEqual(claimed["status"]["state"], "TASK_STATE_WORKING")
        run = claimed["metadata"]["claim"]["run"]
        self.assertIn("error", send_action("handoff", "a2a10-stale", leaseRun="stale"))
        ho = send_action("handoff", "a2a10-ho-1", leaseRun=run)["result"]["task"]
        self.assertEqual(ho["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(ho["metadata"]["handoff"]["stage"], "executor_confirmed")
        self.assertFalse(ho["metadata"]["handoff"]["human_approved"])

        got_review = self._a2a(self.worker, self.worker_tok, "tasks/get", {"id": tid}, proto="1.0")["result"]
        self.assertEqual(got_review["lifecycle_stage"], "executor_confirmed")

        self._acceptance_evidence(tid, [("artifact", "a2a_out/deliverable.txt")])
        self._api(self.owner, f"/api/git/tasks/{tid}/signoff", {}, self.owner_tok)
        got_done = self._a2a(self.worker, self.worker_tok, "GetTask", {"id": str(tid)}, proto="1.0")["result"]
        self.assertEqual(got_done["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual([e["stage"] for e in got_done["metadata"]["lifecycleEvents"]],
                         ["claimed", "executor_confirmed", "human_approved"])

    # 5. Workflow Run RO-Crate minimal JSON-LD export (API + repro ZIP)
    def test_05_workflow_run_ro_crate_jsonld_export(self):
        rp = self._api(self.owner, "/api/projects", {"name": "3.3.0科研并行验证", "kind": "research"}, self.owner_tok)
        rpid = rp["project_id"]
        p = self._api(self.owner, "/api/papers", {"title": "RO-Crate 溯源论文", "venue": "NeurIPS"}, self.owner_tok, project=rpid)
        paper_id = p.get("paper_id") or p.get("id")
        self._api(self.owner, f"/api/papers/{paper_id}/sections", {"title": "实验", "mode": "human"}, self.owner_tok, project=rpid)
        self._api(self.owner, f"/api/papers/{paper_id}/repro/sample", {"run_now": True}, self.owner_tok, project=rpid)

        # Complete 9 deliverables and freeze snapshot
        pkg_payloads = {
            "paper": ("final.pdf", b"%PDF-1.4\n%Paper\n"),
            "code": None,
            "data": ("data.md", b"# Data\n"),
            "evidence": ("results.json", b'{"n":10}\n'),
            "citations": ("citations.csv", b"key,verified\nr1,1\n"),
            "agent_log": ("agent.log", b"ok\n"),
            "reproduce": ("REPRODUCE.md", b"# Repro\n"),
            "division": ("division.md", b"# Div\n"),
            "slides": ("slides.pdf", b"%PDF-1.4\n%Slides\n"),
        }
        for k, spec in pkg_payloads.items():
            if spec is None:
                body = {"item": k, "url": "https://code.example.test/repo", "note": "ok"}
            else:
                fname, blob = spec
                up = self.owner.post(
                    "/api/assets",
                    headers={"Authorization": f"Bearer {self.owner_tok}", "X-Project-ID": rpid},
                    data={"scope": "project", "folder": f"pkg-{paper_id}", "file": (io.BytesIO(blob), fname)},
                    content_type="multipart/form-data",
                )
                self.assertEqual(up.status_code, 200)
                body = {"item": k, "asset_id": up.get_json()["assets"][0]["id"], "note": "ok"}
            self._api(self.owner, f"/api/papers/{paper_id}/package", body, self.owner_tok, project=rpid)
        with store.team_scope(self.team_id), store.project_scope(rpid):
            for s in store.rows("SELECT id, rev FROM paper_sections WHERE paper_id=?", (paper_id,)):
                store.run("UPDATE paper_sections SET status='done', approved_rev=? WHERE id=?", (s["rev"], s["id"]))
        self._api(self.owner, f"/api/papers/{paper_id}/package/settings", {"freeze": True}, self.owner_tok, project=rpid)
        st = self._api(self.owner, f"/api/papers/{paper_id}/repro/status", token=self.owner_tok, project=rpid)

        # Independent second person submits valid repro run
        self._api(self.worker, f"/api/papers/{paper_id}/repro/runs", {
            "kind": "internal_repro", "ok": True,
            "snapshot_version": st["snapshot"]["version"],
            "snapshot_digest": st["snapshot"]["digest"],
            "metrics": {"n": 10, "slope": 2.0, "intercept": 1.0, "mae": 0.0},
            "data_sha256": paper_repro.SAMPLE_CSV_SHA256,
            "artifacts": {"results_sha256": hashlib.sha256(b"res").hexdigest()},
        }, self.worker_tok, project=rpid)

        # Direct RO-Crate API
        crate = self._api(self.worker, f"/api/papers/{paper_id}/repro/ro-crate", token=self.worker_tok, project=rpid)["ro_crate"]
        self.assertIn("https://w3id.org/ro/crate/1.3/context", crate["@context"])
        graph = crate["@graph"]
        types = {t for e in graph for t in (e["@type"] if isinstance(e["@type"], list) else [e["@type"]])}
        self.assertTrue({"Dataset", "CreateAction", "Person", "SoftwareSourceCode", "ComputationalWorkflow", "File", "PropertyValue"} <= types)
        persons = [e for e in graph if e["@type"] == "Person"]
        self.assertGreaterEqual(len(persons), 2)  # original submitter + independent repro verifier
        by_id = {e["@id"]: e for e in graph}
        root = by_id["./"]
        self.assertIn("https://w3id.org/ro/wfrun/workflow/0.6", {x["@id"] for x in root["conformsTo"]})
        self.assertIn("ComputationalWorkflow", by_id[root["mainEntity"]["@id"]]["@type"])
        self.assertTrue(root["license"])
        self.assertTrue(any(e.get("value") == hashlib.sha256(b"res").hexdigest() for e in graph))

        # Repro ZIP contains ro-crate-metadata.json alongside repro-manifest.json
        dl = self.worker.get(
            f"/api/papers/{paper_id}/repro-bundle?download=1",
            headers={"Authorization": f"Bearer {self.worker_tok}", "X-Project-ID": rpid},
        )
        self.assertEqual(dl.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(dl.data), "r") as zf:
            self.assertIn("repro-manifest.json", zf.namelist())
            self.assertIn("ro-crate-metadata.json", zf.namelist())
            zip_crate = json.loads(zf.read("ro-crate-metadata.json").decode("utf-8"))
            self.assertEqual(zip_crate["@context"], crate["@context"])
            for entity in zip_crate["@graph"]:
                if entity.get("sha256") and entity["@id"] in zf.namelist():
                    self.assertEqual(hashlib.sha256(zf.read(entity["@id"])).hexdigest(), entity["sha256"])
        dl.close()
        legacy_zip = self.worker.get(
            f"/api/papers/{paper_id}/repro-bundle?download=1&rocrate=0",
            headers={"Authorization": f"Bearer {self.worker_tok}", "X-Project-ID": rpid},
        )
        with zipfile.ZipFile(io.BytesIO(legacy_zip.data)) as zf:
            self.assertIn("repro-manifest.json", zf.namelist())
            self.assertNotIn("ro-crate-metadata.json", zf.namelist())
        legacy_zip.close()
        with store.team_scope(self.team_id), store.project_scope(rpid):
            store.run("UPDATE files SET sha=? WHERE path=?",
                      (hashlib.sha256(b"updated script").hexdigest(), root["mainEntity"]["@id"]))
        self._api(self.worker, f"/api/papers/{paper_id}/repro/ro-crate", token=self.worker_tok, project=rpid, code=409)

    # 6. Real pilot study config & MD/CSV comparative export preserving numerator/denominator/missing/failures
    def test_06_real_pilot_study_config_and_comparative_exports(self):
        cfg_r = self._api(self.owner, "/api/pilot/config", {
            "baseline_tag": "study-a:baseline",
            "teamagent_tag": "study-a:teamagent",
            "min_sample_per_arm": 20,
            "censoring_rule": "exclude_open_over_14d",
            "censoring_max_open_days": 14,
            "anomaly_categories": ["upstream_model_outage", "data_mismatch"],
        }, self.owner_tok)
        self.assertEqual(cfg_r["config"]["baseline_tag"], "study-a:baseline")
        self.assertEqual(cfg_r["targets"]["min_sample_per_arm"], 20)

        # Add authorized real_pilot records (1 baseline qualified, 1 teamagent qualified with missing rework, 1 teamagent failed)
        t0 = time.time() - 2 * 86400
        self._api(self.owner, "/api/pilot/records", {
            "source": "real_pilot", "authorized": True, "task_tag": "study-a:baseline", "track": "dev",
            "team_label": "pilot-dev-1", "dedup_key": "rp-b1", "qualified": True, "first_pass": True,
            "confirmed_at": t0, "approved_at": t0 + 36000, "delivered_at": t0 + 36000, "model_cost_cny": 12.0,
        }, self.owner_tok)
        self._api(self.owner, "/api/pilot/records", {
            "source": "real_pilot", "authorized": True, "task_tag": "study-a:baseline", "track": "dev",
            "dedup_key": "rp-open-censored", "confirmed_at": t0 - 16 * 86400,
        }, self.owner_tok)
        self._api(self.owner, "/api/pilot/records", {
            "source": "real_pilot", "authorized": True, "arm": "teamagent", "track": "dev",
            "team_label": "pilot-dev-1", "dedup_key": "rp-t1", "qualified": True, "first_pass": True,
            "rework_within_14d": None, "confirmed_at": t0, "approved_at": t0 + 18000, "delivered_at": t0 + 18000,
            "model_cost_cny": 6.0,
        }, self.owner_tok)
        self._api(self.owner, "/api/pilot/records", {
            "source": "real_pilot", "authorized": True, "arm": "teamagent", "track": "dev",
            "team_label": "pilot-dev-1", "dedup_key": "rp-t2-fail", "qualified": False, "first_pass": False,
            "failure_reason": "upstream_model_outage", "model_cost_cny": 2.0,
        }, self.owner_tok)

        md_resp = self.owner.get(
            "/api/pilot/export?fmt=md",
            headers={"Authorization": f"Bearer {self.owner_tok}", "X-Project-ID": self.project_id},
        )
        self.assertEqual(md_resp.status_code, 200)
        md_text = md_resp.get_data(as_text=True)
        self.assertIn("study-a:baseline", md_text)
        self.assertIn("study-a:teamagent", md_text)
        self.assertIn("样本不足，不给出结论", md_text)
        self.assertIn("upstream_model_outage", md_text)
        self.assertIn("1/2", md_text)  # first_pass numerator/denominator includes failed sample

        csv_resp = self.owner.get(
            "/api/pilot/export?fmt=csv",
            headers={"Authorization": f"Bearer {self.owner_tok}", "X-Project-ID": self.project_id},
        )
        self.assertEqual(csv_resp.status_code, 200)
        csv_text = csv_resp.get_data(as_text=True)
        self.assertIn("rp-t2-fail", csv_text)
        self.assertIn("upstream_model_outage", csv_text)
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        finished = next(r for r in rows if r["record_type"] == "metric"
                        and r["arm"] == "teamagent" and r["metric"] == "first_pass_rate")
        self.assertEqual((finished["numerator"], finished["denominator"], finished["missing_count"]), ("1", "2", "0"))
        self.assertEqual(next(r for r in rows if r["dedup_key"] == "rp-open-censored")["censor_reason"], "open_past_cutoff")
        self._api(self.owner, "/api/pilot/config", {"min_sample_per_arm": 1}, self.owner_tok, code=409)
        self._api(self.owner, "/api/pilot/targets", {"min_sample_per_arm": 1}, self.owner_tok, code=409)


if __name__ == "__main__":
    unittest.main()
