"""Regression tests for the 5 strategic directions:
1. Git native bridge & webhooks
2. MCP 2.0 client configs & A2A protocol
3. Docker sandbox, cloud-edge hybrid runners & research repro bundle
4. Forge 3.0 eval harness & SKILL.md market
5. Dual-line product surfaces (dev/research/unified) & SSE job stream
"""
import hashlib
import hmac
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "hub"), str(ROOT), str(ROOT / "shared"), str(ROOT / "client")]

import app  # noqa: E402
import forge  # noqa: E402
import papers  # noqa: E402
import store  # noqa: E402
from teamagent_pkg import sandbox_docker  # noqa: E402


class RoadmapV3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [
            (store, "STORAGE", self.tmp.name),
            (store, "DB_PATH", str(Path(self.tmp.name) / "hub.sqlite3")),
            (store, "_ready", False),
            (store, "_tenant_ready", set()),
        ]:
            p = patch.object(obj, key, val)
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        now = time.time()
        self.admin = store.run(
            "INSERT INTO members(name,role,token,relay_key,created_at) VALUES('管理员','admin','adm','rk_adm',?)",
            (now,),
        )
        self.member = store.run(
            "INSERT INTO members(name,role,token,relay_key,created_at) VALUES('成员','member','mem','rk_mem',?)",
            (now,),
        )

    def req(self, path, body=None, token="adm", base_url="https://www.teamagents.top"):
        h = {"Authorization": "Bearer " + token}
        r = (
            self.c.post(path, json=body, headers=h, base_url=base_url)
            if body is not None
            else self.c.get(path, headers=h, base_url=base_url)
        )
        return r.status_code, r.get_json()

    # Direction 1: Git bridge & webhooks
    def test_git_bridge_config_worktrees_and_webhook(self):
        code, res = self.req("/api/git/config", {"enabled": True, "provider": "github", "default_branch": "main", "rotate_secret": True})
        self.assertEqual(code, 200)
        secret = res["config"]["webhook_secret"]
        self.assertTrue(secret.startswith("whsec_"))
        webhook = res['config']['webhook_path']
        self.assertEqual(webhook, '/api/git/webhook/github/legacy/default')

        # Signed GitHub issue opened webhook -> creates task
        payload = json.dumps({
            "action": "opened",
            "issue": {"number": 42, "title": "Fix login timeout", "body": "Occurs on slow network", "html_url": "https://github.com/org/repo/issues/42"},
        }).encode("utf-8")
        sig = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        bad = self.c.post("/api/git/webhook/github", data=payload, headers={"X-Hub-Signature-256": "sha256=bad"})
        self.assertEqual(bad.status_code, 403)
        ok_r = self.c.post(webhook, data=payload, headers={"X-Hub-Signature-256": sig})
        self.assertEqual(ok_r.status_code, 200)
        tid = ok_r.get_json()["task_id"]

        # Worktrees map includes the synced task branch
        code, wt = self.req("/api/git/worktrees")
        self.assertEqual(code, 200)
        self.assertTrue(any(w["task_id"] == tid and w["branch"].startswith(f"task/{tid}-") for w in wt["worktrees"]))

        review = json.dumps({'digest': 'internal', 'verdict': 'pass'})
        store.run('UPDATE tasks SET review_required=1,review_result=? WHERE id=?', (review, tid))
        # The external lifecycle is independent from internal approval and delivery.
        close_payload = json.loads(payload)
        close_payload['action'] = 'closed'
        close_payload = json.dumps(close_payload).encode()
        close_sig = 'sha256=' + hmac.new(secret.encode(), close_payload, hashlib.sha256).hexdigest()
        closed = self.c.post(webhook, data=close_payload, headers={'X-Hub-Signature-256': close_sig})
        self.assertEqual(closed.get_json()['synced'], 'issue_closed')
        pr_payload = json.dumps({
            "action": "closed",
            "pull_request": {
                "merged": True,
                "title": f"Fix #{tid}",
                "head": {"ref": f"task/{tid}-fix-login"},
                "html_url": "https://github.com/org/repo/pull/99",
            },
        }).encode("utf-8")
        pr_sig = "sha256=" + hmac.new(secret.encode(), pr_payload, hashlib.sha256).hexdigest()
        pr_r = self.c.post(webhook, data=pr_payload, headers={"X-Hub-Signature-256": pr_sig})
        self.assertEqual(pr_r.status_code, 200)
        self.assertTrue(pr_r.get_json()["merged"])
        task = store.row('SELECT status,review_result FROM tasks WHERE id=?', (tid,))
        self.assertEqual(task, {'status': 'todo', 'review_result': review})
        self.assertEqual(store.rows('SELECT kind,state FROM git_task_links WHERE task_id=? ORDER BY kind', (tid,)),
                         [{'kind': 'issue', 'state': 'closed'}, {'kind': 'pr', 'state': 'merged'}])

    # Direction 2: MCP 2.0 configs & A2A protocol
    def test_mcp_configs_and_a2a_protocol(self):
        code, cfg = self.req("/api/me/mcp-config")
        self.assertEqual(code, 200)
        for client_name in ("claude_code", "cursor", "codex", "windsurf", "antigravity"):
            self.assertIn(client_name, cfg["clients"])

        card_r = self.c.get("/.well-known/agent.json", base_url="https://www.teamagents.top")
        self.assertEqual(card_r.status_code, 200)
        card = card_r.get_json()
        self.assertEqual(card["url"], "https://www.teamagents.top/a2a")
        self.assertGreaterEqual(len(card["skills"]), 4)

        code, sent = self.req("/a2a", {
            "jsonrpc": "2.0",
            "id": "req-1",
            "method": "tasks/send",
            "params": {"message": {"role": "user", "parts": [{"text": "Implement OAuth callback\nAdd PKCE support"}]}},
        })
        self.assertEqual(code, 200)
        tid = sent["result"]["id"]
        self.assertEqual(sent["result"]["status"]["state"], "submitted")

        code, got = self.req("/a2a", {"jsonrpc": "2.0", "id": "req-2", "method": "tasks/get", "params": {"id": tid}})
        self.assertEqual(code, 200)
        self.assertEqual(got["result"]["id"], tid)

        code, canceled = self.req("/a2a", {"jsonrpc": "2.0", "id": "req-3", "method": "tasks/cancel", "params": {"id": tid}})
        self.assertEqual(code, 200)
        self.assertEqual(canceled["result"]["status"]["state"], "canceled")

    # Direction 3: Docker sandbox, hybrid runners & research repro bundle
    def test_docker_sandbox_hybrid_runners_and_repro_bundle(self):
        argv = sandbox_docker.build_docker_cmd("pytest -q", self.tmp.name)
        self.assertIn("--network", argv)
        self.assertIn("none", argv)
        self.assertIn("--read-only", argv)
        self.assertIn("--cap-drop", argv)
        with self.assertRaises(ValueError):
            sandbox_docker.build_docker_cmd("echo hi", self.tmp.name, image="bad;rm -rf /")

        self.assertEqual(self.req("/api/runners/register", {"id": "cloud-1", "kind": "cloud", "max_slots": 4})[0], 200)
        self.assertEqual(self.req("/api/runners/register", {"id": "gpu-1", "kind": "local", "capabilities": ["gpu", "cuda"], "max_slots": 2})[0], 200)
        _, route_cloud = self.req("/api/runners/route", {"title": "编写接口文档", "detail": "整理 OpenAPI 说明"})
        self.assertEqual(route_cloud["target"], "cloud")
        self.assertEqual(route_cloud["runner"]["id"], "cloud-1")
        _, route_local = self.req("/api/runners/route", {"title": "训练模型", "detail": "需要本地 GPU CUDA 跑私有数据"})
        self.assertEqual(route_local["target"], "local")
        self.assertEqual(route_local["runner"]["id"], "gpu-1")

        pid = papers.create_paper({"title": "可复现实验论文", "kind": "paper"}, self.admin)
        code, repro = self.req(f"/api/papers/{pid}/repro-bundle")
        self.assertEqual(code, 200)
        self.assertIn("FROM python:3.12-slim", repro["dockerfile"])
        self.assertEqual(repro["manifest"]["schema"], "teamagent.repro/1")

    # Direction 4: Forge 3.0 eval & SKILL.md market
    def test_forge_eval_and_skill_export(self):
        f = forge.engine()
        strategy = {
            "title": "Fix PyMySQL strict mode",
            "when": "When MySQL 8.0 STRICT_ALL_TABLES rejects missing NOT NULL defaults",
            "intent": "repair",
            "signals": ["OperationalError", "STRICT_ALL_TABLES"],
            "preconditions": "MySQL 8.0 with STRICT_ALL_TABLES enabled",
            "steps": ["Check NOT NULL defaults in DDL", "Run migration test"],
            "validation": "pytest tests/test_security_review.py passes",
            "limits": "Only applies to MySQL storage backend",
        }
        evidence = {
            "run_id": "r-1",
            "status": "done",
            "outcome": "checks_passed",
            "signals": ["STRICT_ALL_TABLES"],
            "checks": [{"command": "pytest tests/test_security_review.py", "exit": 0}],
            "turning_point": {"step": 1, "resolved": ["STRICT_ALL_TABLES"]},
        }
        aid = f.record(strategy, evidence)
        code, ev = self.req("/api/engine/eval")
        self.assertEqual(code, 200)
        self.assertEqual(ev["summary"]["total"], 1)
        self.assertEqual(ev["strategies"][0]["id"], aid)

        code, sk = self.req("/api/engine/skills")
        self.assertEqual(code, 200)
        self.assertEqual(len(sk["skills"]), 1)

        r = self.c.get(f"/api/engine/skills/{aid}/SKILL.md", headers={"Authorization": "Bearer adm"})
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"name: fix-pymysql-strict-mode", r.data)
        self.assertIn(b"## Ordered Steps", r.data)

    # Direction 5: Unified main site with retired dev/research subdomain redirects & SSE job stream
    def test_dual_line_surfaces_and_sse_events(self):
        _, u = self.req("/api/surface", base_url="https://www.teamagents.top")
        _, d = self.req("/api/surface?kind=dev", base_url="https://www.teamagents.top")
        _, r = self.req("/api/surface?kind=research", base_url="https://www.teamagents.top")
        self.assertEqual((u["surface"], d["surface"], r["surface"]), ("unified", "dev", "research"))
        self.assertEqual((d["default_project_kind"], r["default_project_kind"]), ("dev", "research"))

        html_dev = self.c.get("/app?kind=dev", base_url="https://www.teamagents.top")
        html_res = self.c.get("/app?kind=research", base_url="https://www.teamagents.top")
        self.assertEqual(html_dev.headers.get("X-TeamAgent-Surface"), "dev")
        self.assertEqual(html_res.headers.get("X-TeamAgent-Surface"), "research")

        # Unified landing on www; retired dev/research subdomains 301 redirect to main site
        land_www = self.c.get("/", base_url="https://www.teamagents.top").data.decode("utf-8")
        self.assertIn("一个团队，", land_www)
        self.assertNotIn("dev.teamagents.top", land_www)
        self.assertNotIn("research.teamagents.top", land_www)
        redir_dev = self.c.get("/", base_url="https://dev.teamagents.top")
        redir_res = self.c.get("/app", base_url="https://research.teamagents.top")
        self.assertEqual(redir_dev.status_code, 301)
        self.assertEqual(redir_dev.headers.get("Location"), "https://www.teamagents.top/")
        self.assertEqual(redir_res.status_code, 301)
        self.assertEqual(redir_res.headers.get("Location"), "https://www.teamagents.top/app?kind=research")

        jid = store.run("INSERT INTO jobs(kind,state,result,created_at,finished_at) VALUES('plan','done','{\"ok\":true}',?,?)", (time.time(), time.time()))
        sse = self.c.get(f"/api/jobs/{jid}/events?once=1", headers={"Authorization": "Bearer adm"})
        self.assertEqual(sse.status_code, 200)
        self.assertEqual(sse.mimetype, "text/event-stream")
        self.assertIn(b"event: progress", sse.data)
        self.assertIn(b"event: done", sse.data)


if __name__ == "__main__":
    unittest.main()
