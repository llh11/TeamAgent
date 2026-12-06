"""TeamAgent 3.0.0 acceptance tests: external MCP clients (Claude Code & Cursor), pilot scoping,
idempotent retries, revoked auth, unsupported protocol versions, and structured A2A handoff/receipt.
"""
import base64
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


class Release300AcceptanceTests(unittest.TestCase):
    _seq = 0

    def setUp(self):
        Release300AcceptanceTests._seq += 1
        self._ip = f"10.30.0.{Release300AcceptanceTests._seq}"
        self.client = hub_app.app.test_client()
        self.mcp = hub_app.app.test_client(use_cookies=False)
        self.owner = hub_app.app.test_client()
        self.worker = hub_app.app.test_client()
        self.outsider = hub_app.app.test_client()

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
        self._reg(self.owner, f"owner300_{suffix}")
        self._reg(self.worker, f"worker300_{suffix}")
        self._reg(self.outsider, f"outsider300_{suffix}")

        team = self._api(self.owner, "/api/accounts/teams", {"name": f"3.0.0联调团队_{suffix}"})
        self.team_id = team["team_id"]
        self.owner_tok = team["token"]

        inv1 = self._api(self.owner, "/api/team/invitations", {"label": "worker"}, self.owner_tok)
        self.worker_tok = self._api(self.worker, "/api/accounts/join", {"code": inv1["code"]})["token"]

        inv2 = self._api(self.owner, "/api/team/invitations", {"label": "outsider"}, self.owner_tok)
        self.outsider_tok = self._api(self.outsider, "/api/accounts/join", {"code": inv2["code"]})["token"]

        # Create an isolated pilot project
        proj = self._api(self.owner, "/api/projects", {"name": f"3.0.0隔离试点_{suffix}", "kind": "dev"}, self.owner_tok)
        self.project_id = proj["project_id"]

        # Also create another project to verify partition isolation
        proj2 = self._api(self.owner, "/api/projects", {"name": f"其他项目_{suffix}", "kind": "dev"}, self.owner_tok)
        self.other_project_id = proj2["project_id"]

    def _reg(self, cli, username):
        r = cli.post(
            "/api/accounts/register",
            json={'agree': True, "username": username, "name": username, "password": "strong-password-300"},
            environ_base={"REMOTE_ADDR": self._ip},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def _api(self, cli, path, body=None, token=None, project="default", code=200):
        headers = {"X-Project-ID": project}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        r = cli.open(path, method="GET" if body is None else "POST", json=body, headers=headers)
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    def _mcp_rpc(self, token, method, params=None, headers=None, http=200, notify=False):
        hdr = {"Accept": "application/json, text/event-stream", **(headers or {})}
        if token:
            hdr["Authorization"] = f"Bearer {token}"
        body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            body["id"] = 300
        r = self.mcp.post("/mcp", json=body, headers=hdr)
        self.assertEqual(r.status_code, http, r.get_data(as_text=True))
        return r

    def _mcp_tool(self, token, name, code=200, headers=None, **args):
        r = self._mcp_rpc(token, "tools/call", {"name": name, "arguments": args}, headers=headers).get_json()
        out = r["result"]
        self.assertEqual(out["structuredContent"]["status"], code, out)
        self.assertEqual(out["isError"], code >= 400)
        return out["structuredContent"]["data"]

    def _a2a(self, token, method, params=None, project=None, headers=None, http=200):
        hdr = {
            "Authorization": f"Bearer {token}",
            "X-Project-ID": project or self.project_id,
            **(headers or {}),
        }
        r = self.mcp.post("/a2a", json={"jsonrpc": "2.0", "id": "a2a-300", "method": method, "params": params or {}}, headers=hdr)
        self.assertEqual(r.status_code, http, r.get_data(as_text=True))
        return r.get_json()

    def _create_task(self, title, assignee_id, project_id):
        with store.team_scope(self.team_id), store.project_scope(project_id):
            return store.run(
                "INSERT INTO tasks(title, detail, assignee, status, priority, est_min, deps, owns, accept, created_at, confirm_state) "
                "VALUES(?, ?, ?, 'todo', 3, 20, '[]', '[]', '交付可回链文档', ?, 'auto')",
                (title, "3.0.0 外部客户端联调任务", assignee_id, time.time()),
            )

    def test_01_claude_code_existing_client_full_collab_flow(self):
        """Existing client (Claude Code) compatibility: initialize -> whoami -> list -> claim -> submit backlinkable artifact."""
        tok_resp = self._api(self.worker, "/api/me/mcp-token", {"action": "generate"}, self.worker_tok)
        mcp_tok = tok_resp["token"]

        init = self._mcp_rpc(mcp_tok, "initialize", {"protocolVersion": "2025-11-25"}).get_json()["result"]
        self.assertEqual(init["protocolVersion"], "2025-11-25")
        self.assertTrue(str(init["serverInfo"]["version"]).startswith("3."))
        self._mcp_rpc(mcp_tok, "notifications/initialized", http=202, notify=True)

        hdrs = {"MCP-Protocol-Version": "2025-11-25"}
        who = self._mcp_tool(mcp_tok, "whoami", headers=hdrs, project_id=self.project_id)
        member_id = who["member"]["id"]
        self.assertEqual(who["initiator"]["member_id"], member_id)
        self.assertEqual(who["executor"]["member_id"], member_id)
        self.assertEqual(who["partition"]["team_id"], self.team_id)
        self.assertEqual(who["partition"]["project_id"], self.project_id)
        self.assertIn("2025-11-25", who["protocol_versions"])

        tid = self._create_task("Claude Code 联调任务", member_id, self.project_id)
        other_tid = self._create_task("其他项目任务", member_id, self.other_project_id)

        listed = self._mcp_tool(mcp_tok, "list_claimable_tasks", headers=hdrs, project_id=self.project_id)
        ids = [t["id"] for t in listed["tasks"]]
        titles = [t["title"] for t in listed["tasks"]]
        self.assertIn(tid, ids)
        self.assertIn("Claude Code 联调任务", titles)
        self.assertNotIn("其他项目任务", titles)

        claimed = self._mcp_tool(
            mcp_tok, "claim_or_status_task", headers=hdrs,
            task_id=tid, action="claim", client_name="claude-code",
            idempotency_key="cc-claim-1", project_id=self.project_id,
        )
        self.assertEqual(claimed["task"]["status"], "doing")
        self.assertEqual(claimed["lease"]["node"], "claude-code")
        self.assertFalse(claimed["duplicate"])

        # Status check
        status = self._mcp_tool(
            mcp_tok, "claim_or_status_task", headers=hdrs,
            task_id=tid, action="status", project_id=self.project_id,
        )
        self.assertEqual(status["task"]["status"], "doing")

        # Submit backlinkable artifact with attachment + idempotency key
        payload_b64 = base64.b64encode(b"# Deliverable\nVerified by Claude Code fixture\n").decode("ascii")
        submitted = self._mcp_tool(
            mcp_tok, "submit_backlink_artifact", headers=hdrs,
            task_id=tid, summary="Claude Code 完成交付并附回链",
            backlink_url="https://git.example/pilot/repo/pull/300",
            filename="deliverable_300.md", content_b64=payload_b64,
            client_name="claude-code", idempotency_key="cc-submit-1",
            ai_usage={"tool": "Claude Code", "model": "fixture-model", "stage": "编码"},
            project_id=self.project_id,
        )
        self.assertEqual(submitted["status"], "review")
        self.assertTrue(submitted["review_required"])
        self.assertTrue(submitted["human_review_preserved"])
        self.assertIsNotNone(submitted["asset_id"])
        self.assertEqual(submitted["backlink_url"], "https://git.example/pilot/repo/pull/300")
        self.assertFalse(submitted["duplicate"])

        # Replay with same idempotency_key must not create duplicate assets or events
        replayed = self._mcp_tool(
            mcp_tok, "submit_backlink_artifact", headers=hdrs,
            task_id=tid, summary="Claude Code 完成交付并附回链",
            backlink_url="https://git.example/pilot/repo/pull/300",
            filename="deliverable_300.md", content_b64=payload_b64,
            client_name="claude-code", idempotency_key="cc-submit-1",
            ai_usage={"tool": "Claude Code", "model": "fixture-model", "stage": "编码"},
            project_id=self.project_id,
        )
        self.assertTrue(replayed["duplicate"])
        self.assertEqual(replayed["asset_id"], submitted["asset_id"])

        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            ev_count = store.row("SELECT COUNT(*) AS c FROM events WHERE task_id=? AND kind='mcp_submit'", (tid,))["c"]
            self.assertEqual(ev_count, 1)

    def test_02_cursor_new_client_auth_scope_retry_revoked_and_version_errors(self):
        """New client (Cursor) pilot: scoped token, timeout/retry idempotency, revoked token 401, unsupported version 400."""
        # Verify user config exposes protocol versions, pilot clients, scopes, and idempotency example
        cfg = self._api(self.worker, "/api/me/mcp-config", token=self.worker_tok)
        self.assertEqual(cfg["pilot_clients"], ["claude_code", "cursor"])
        self.assertIn("2025-11-25", cfg["protocols"])
        self.assertIn("0.2", cfg["a2a_protocols"])
        self.assertIn("submit_backlink_artifact", cfg["pilot_scopes"])
        self.assertIn("idempotency_example", cfg)
        self.assertIn("cursor", cfg["clients"])

        # Generate pilot-scoped token
        tok_resp = self._api(self.worker, "/api/me/mcp-token", {"action": "generate", "scopes": "pilot"}, self.worker_tok)
        cursor_tok = tok_resp["token"]
        self.assertIn("submit_backlink_artifact", tok_resp["scopes"])

        # tools/list only exposes pilot scopes
        listing = self._mcp_rpc(cursor_tok, "tools/list", headers={"MCP-Protocol-Version": "2025-06-18"}).get_json()["result"]["tools"]
        listed_names = {t["name"] for t in listing}
        self.assertEqual(listed_names, set(tok_resp["scopes"]))
        self.assertNotIn("call_team_api", listed_names)

        # Out-of-scope tool rejected with 403
        denied = self._mcp_tool(cursor_tok, "call_team_api", code=403, method="GET", path="/api/team")
        self.assertEqual(denied["code"], "scope_denied")

        # Unsupported MCP-Protocol-Version header returns 400 with clear explanation & supported list
        bad_ver = self._mcp_rpc(cursor_tok, "tools/list", headers={"MCP-Protocol-Version": "2024-01-01"}, http=400).get_json()
        self.assertEqual(bad_ver["error"]["code"], -32600)
        self.assertEqual(bad_ver["error"]["data"]["code"], "unsupported_protocol_version")
        self.assertIn("2025-11-25", bad_ver["error"]["data"]["supported_versions"])

        # Strict unsupported initialize version also returns 400 with explanation
        bad_init = self._mcp_rpc(cursor_tok, "initialize", {"protocolVersion": "2024-01-01", "strictVersion": True}, http=400).get_json()
        self.assertEqual(bad_init["error"]["data"]["code"], "unsupported_protocol_version")

        # Simulated timeout + retry with idempotency_key produces single claim
        who = self._mcp_tool(cursor_tok, "whoami", project_id=self.project_id)
        member_id = who["member"]["id"]
        tid = self._create_task("Cursor 超时重试联调任务", member_id, self.project_id)

        first = self._mcp_tool(
            cursor_tok, "claim_or_status_task",
            task_id=tid, action="claim", client_name="cursor",
            idempotency_key="cursor-retry-k1", project_id=self.project_id,
        )
        self.assertFalse(first["duplicate"])
        # Client experienced network timeout and retries with same idempotency_key
        retry = self._mcp_tool(
            cursor_tok, "claim_or_status_task",
            task_id=tid, action="claim", client_name="cursor",
            idempotency_key="cursor-retry-k1", project_id=self.project_id,
        )
        self.assertTrue(retry["duplicate"])
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            claims = store.row("SELECT COUNT(*) AS c FROM events WHERE task_id=? AND kind='mcp_claim'", (tid,))["c"]
            self.assertEqual(claims, 1)

        # Revoke token -> 401 with clear explanation
        self._api(self.worker, "/api/me/mcp-token", {"action": "revoke"}, self.worker_tok)
        revoked = self._mcp_rpc(cursor_tok, "tools/list", http=401).get_json()
        self.assertEqual(revoked["error"]["data"]["code"], "token_invalid_or_revoked")
        self.assertIn("撤销", revoked["error"]["message"])

    def test_03_a2a_agent_card_versioning_and_structured_handoff_receipt(self):
        """A2A: accurate Agent Card, unsupported version error, idempotent tasks/send, structured tasks/handoff preserving human review."""
        card = self.mcp.get("/.well-known/agent.json").get_json()
        self.assertTrue(str(card["version"]).startswith("3."))
        self.assertEqual(card["protocolVersion"], "0.2")
        self.assertFalse(card["capabilities"]["streaming"])
        self.assertIn("tasks/handoff", card["methods"])
        self.assertTrue(card["governance"]["humanReviewPreserved"])

        # Unsupported A2A protocol version -> 400 with explanation
        bad = self._a2a(self.worker_tok, "agent/card", headers={"X-A2A-Protocol-Version": "0.1"}, http=400)
        self.assertEqual(bad["error"]["data"]["code"], "unsupported_protocol_version")
        self.assertIn("0.2", bad["error"]["data"]["supported_versions"])

        # Idempotent tasks/send
        send_params = {
            "idempotency_key": "a2a-send-300",
            "message": {"parts": [{"text": "A2A 跨执行器联调任务"}]},
            "metadata": {"title": "A2A 跨执行器联调任务", "priority": 3},
        }
        t1 = self._a2a(self.worker_tok, "tasks/send", send_params)["result"]
        t2 = self._a2a(self.worker_tok, "tasks/send", send_params)["result"]
        self.assertEqual(t1["id"], t2["id"])
        self.assertTrue(t2["duplicate"])
        tid = int(t1["id"])

        # Eligibility preserved: outsider (not assignee, not admin) cannot hand off
        unauth = self._a2a(
            self.outsider_tok, "tasks/handoff",
            {"task_id": tid, "summary": "越权交接", "executor": "rogue-agent"},
        )
        self.assertEqual(unauth["error"]["code"], -32003)

        # Assignee performs structured handoff -> receipt returned, task moves to review (NOT done)
        ho_params = {
            "task_id": tid,
            "summary": "外部执行器完成实现并提交回链，等待站内人审",
            "executor": "cursor-a2a-executor",
            "backlink_url": "https://git.example/pilot/repo/pull/301",
            "artifact_refs": ["report_301.md", "sha256:abc123"],
            "idempotency_key": "a2a-ho-300",
        }
        r1 = self._a2a(self.worker_tok, "tasks/handoff", ho_params)["result"]
        self.assertEqual(r1["status"], "review")
        self.assertTrue(r1["review_required"])
        self.assertTrue(r1["human_review_preserved"])
        self.assertEqual(r1["executor"], "cursor-a2a-executor")
        self.assertFalse(r1["duplicate"])

        # Replay returns same receipt_id
        r2 = self._a2a(self.worker_tok, "tasks/handoff", ho_params)["result"]
        self.assertTrue(r2["duplicate"])
        self.assertEqual(r2["receipt_id"], r1["receipt_id"])

        # Verify task in DB is 'review' (never bypassed to 'done')
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            row = store.row("SELECT status, review_required FROM tasks WHERE id=?", (tid,))
            self.assertEqual(row["status"], "review")
            self.assertEqual(row["review_required"], 1)


if __name__ == "__main__":
    unittest.main()
