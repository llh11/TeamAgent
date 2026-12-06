"""TeamAgent 3.2.1 acceptance tests:
1. Artifact allowlist & sensitive-file leak scanner + clean git-archive export
2. Unix install.sh one-time install_code exchange (no plaintext token/relay_key/OPENAI_API_KEY)
3. Runner heartbeat authorization & admin-state (paused/disabled/accepting_jobs=false) protection
4. Cross-project route_task() hitting shared runner_nodes in non-default projects
5. Cursor / Claude Code MCP pure machine-readable JSON split & JSON.parse compatibility
6. accept_items editing preserving kind & required attributes
7. /download/teamagent/windows concurrent cold-build atomic safety
8. Single-source-of-truth mirror consistency verification
"""
import concurrent.futures
import io
import json
import os
import re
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
import artifact_guard
import build_studio_ui
import export_clean_archive
import mysql_backend
import runners
import store
import task_review


def _is_mysql_env():
    return bool(os.environ.get("TEAMAGENT_MYSQL_HOST") or os.environ.get("TEAMAGENT_MYSQL_URL"))


class Release321AcceptanceTests(unittest.TestCase):
    _seq = 0

    def setUp(self):
        Release321AcceptanceTests._seq += 1
        self._ip = f"10.32.1.{Release321AcceptanceTests._seq}"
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

        suffix = f"{int(time.time() * 1000) % 1000000}_{Release321AcceptanceTests._seq}"
        self._reg(self.owner, f"owner321_{suffix}")
        self._reg(self.worker, f"worker321_{suffix}")

        team = self._api(self.owner, "/api/accounts/teams", {"name": f"3.2.1安全加固团队_{suffix}"})
        self.team_id = team["team_id"]
        self.owner_tok = team["token"]

        inv = self._api(self.owner, "/api/team/invitations", {"label": "worker"}, self.owner_tok)
        self.worker_tok = self._api(self.worker, "/api/accounts/join", {"code": inv["code"]})["token"]

        p1 = self._api(self.owner, "/api/projects", {"name": f"非默认研发项目_{suffix}", "kind": "dev"}, self.owner_tok)
        self.project_id = p1["project_id"]
        p2 = self._api(self.owner, "/api/projects", {"name": f"隔离项目_{suffix}", "kind": "dev"}, self.owner_tok)
        self.other_project_id = p2["project_id"]

    def _reg(self, cli, username):
        r = cli.post(
            "/api/accounts/register",
            json={'agree': True, "username": username, "name": username, "password": "strong-password-321"},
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

    # 1. Artifact sensitive-file blocking & clean archive export
    def test_artifact_sensitive_file_blocking_and_clean_archive(self):
        bad_paths = [
            "deploy/docker/.env",
            ".env.production",
            "deploy/config.json",
            "deploy/team_credentials.json",
            "hub/setup.key",
            "relay/relay.json",
            "certs/server.pem",
            "keys/id_rsa",
            "hub/data/hub.sqlite3",
            "d1.png",
            "backup.7z",
            "stray-dump.zip",
        ]
        for bp in bad_paths:
            violations = artifact_guard.scan_artifact_paths([bp])
            self.assertTrue(violations, f"Expected sensitive path to be blocked: {bp}")

        # Allowed files must pass
        good_paths = [
            "deploy/docker/.env.example",
            "deploy/config.example.json",
            "client/agent-studio.ui.zip",
            "hub/app.py",
        ]
        self.assertEqual(artifact_guard.scan_artifact_paths(good_paths), [])

        # Zip scanner blocks nested secrets
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("hub/app.py", b"print('ok')\n")
            zf.writestr("hub/setup.key", b"secret-key")
        zip_violations = artifact_guard.scan_zip_bytes(buf.getvalue(), allowed_top_dirs={"hub"})
        self.assertTrue(any("setup.key" in v for v in zip_violations))

        # Docker context scanner passes on the real workspace (with .dockerignore)
        self.assertEqual(artifact_guard.scan_docker_context(ROOT), [])

        # Clean git archive export works and passes allowlist scan
        res = export_clean_archive.export_clean_archive(None, repo_root=ROOT, check_only=True)
        self.assertTrue(res["ok"])
        self.assertGreater(res["files"], 100)

    # 2. Unix install.sh uses one-time install_code & never leaks permanent secrets
    def test_unix_install_script_uses_one_time_code_and_exchanges_once(self):
        with store.team_scope(self.team_id):
            store.run("UPDATE members SET relay_key='rk_secret_321' WHERE token=?", (self.owner_tok,))
            store.run("INSERT OR REPLACE INTO config VALUES('relay_url',?)", ('"https://www.teamagents.top/relay"',))

        # Issue one-time code and fetch /install.sh
        code_res = self._api(self.owner, "/api/me/install-code", {}, self.owner_tok)
        ic = code_res["code"]
        resp = self.owner.get(f"/install.sh?code={ic}", base_url="https://www.teamagents.top")
        self.assertEqual(resp.status_code, 200)
        script = resp.get_data(as_text=True)

        # Must NOT embed permanent token, relay_key, or append OPENAI_API_KEY to shell rc files
        self.assertNotIn(self.owner_tok, script)
        self.assertNotIn("rk_secret_321", script)
        self.assertNotIn("OPENAI_API_KEY", script)
        self.assertIn("--install-code", script)

        m = re.search(r"CODE='(ic_[0-9a-f]+)'", script)
        self.assertIsNotNone(m, "install.sh must contain a fresh one-time ic_ code")
        inner_code = m.group(1)
        self.assertNotEqual(inner_code, ic)

        # Exchange the inner one-time code once -> succeeds and returns credentials
        ex = self.owner.post("/api/install-code/exchange", json={"code": inner_code})
        self.assertEqual(ex.status_code, 200, ex.get_data(as_text=True))
        ex_data = ex.get_json()
        self.assertEqual(ex_data["token"], self.owner_tok)
        self.assertEqual(ex_data["relay_key"], "rk_secret_321")
        self.assertEqual(ex_data["relay_url"], "https://www.teamagents.top/relay")

        # Replaying the same inner_code fails with 403
        ex_replay = self.owner.post("/api/install-code/exchange", json={"code": inner_code})
        self.assertEqual(ex_replay.status_code, 403)

        # /api/me/installer?os=unix also omits permanent secrets
        dl = self.owner.get(
            "/api/me/installer?os=unix",
            headers={"Authorization": f"Bearer {self.owner_tok}"},
            base_url="https://www.teamagents.top",
        )
        self.assertEqual(dl.status_code, 200)
        dl_text = dl.get_data(as_text=True)
        self.assertNotIn(self.owner_tok, dl_text)
        self.assertNotIn("rk_secret_321", dl_text)
        self.assertNotIn("OPENAI_API_KEY", dl_text)
        self.assertIn("--install-code", dl_text)

    # 3. Runner heartbeat cannot overwrite admin paused/disabled/accepting_jobs=false
    def test_runner_heartbeat_cannot_overwrite_admin_states_and_checks_auth(self):
        # Register a local (non-managed) runner allowed for self.project_id
        self._api(self.owner, "/api/runners/register", {
            "id": "local-edge-321",
            "kind": "local",
            "label": "Local Edge 321",
            "max_slots": 2,
            "meta": {"managed": False, "allowed_projects": [self.project_id]},
        }, self.owner_tok)

        # Active node: authorized member heartbeat succeeds
        hb_ok = self._api(self.worker, "/api/runners/heartbeat", {
            "id": "local-edge-321", "status": "busy", "active_slots": 1,
        }, self.worker_tok, project=self.project_id)
        self.assertEqual(hb_ok["runner"]["status"], "busy")
        # 槽位由服务端按领取/回传记账，成员心跳不能改写（防止清空占用槽位）
        self.assertEqual(hb_ok["runner"]["active_slots"], 0)

        # Unauthorized project member heartbeat -> 403
        hb_unauth = self._api(self.worker, "/api/runners/heartbeat", {
            "id": "local-edge-321", "status": "ready", "active_slots": 0,
        }, self.worker_tok, project=self.other_project_id, code=403)
        self.assertEqual(hb_unauth["reason_code"], "runner_heartbeat_forbidden")

        # Admin pauses node -> member heartbeat MUST NOT overwrite paused -> 403
        self._api(self.owner, "/api/runners/local-edge-321/control", {"action": "pause"}, self.owner_tok)
        hb_paused = self._api(self.worker, "/api/runners/heartbeat", {
            "id": "local-edge-321", "status": "ready", "active_slots": 0,
        }, self.worker_tok, project=self.project_id, code=403)
        self.assertEqual(hb_paused["reason_code"], "runner_admin_locked")

        # Even admin heartbeat keeps paused status intact (must use /control resume)
        hb_admin_paused = self._api(self.owner, "/api/runners/heartbeat", {
            "id": "local-edge-321", "status": "ready", "active_slots": 0,
        }, self.owner_tok, project=self.project_id)
        self.assertEqual(hb_admin_paused["runner"]["status"], "paused")
        self.assertFalse(hb_admin_paused["runner"]["accepting_jobs"])

        # Admin disables node -> member heartbeat rejected & disabled preserved
        self._api(self.owner, "/api/runners/local-edge-321/control", {"action": "disable"}, self.owner_tok)
        self._api(self.worker, "/api/runners/heartbeat", {
            "id": "local-edge-321", "status": "ready", "active_slots": 0,
        }, self.worker_tok, project=self.project_id, code=403)
        lst = self._api(self.owner, "/api/runners", token=self.owner_tok)
        node = next(x for x in lst["runners"] if x["id"] == "local-edge-321")
        self.assertEqual(node["status"], "disabled")
        self.assertFalse(node["accepting_jobs"])

    # 4. Cross-project route_task() hits shared runner_nodes in non-default project
    def test_route_task_hits_shared_runners_in_non_default_project(self):
        self.assertIn("runner_nodes", mysql_backend.SHARED_TABLES)
        self._api(self.owner, "/api/runners/register", {
            "id": "cloud-shared-321",
            "kind": "cloud",
            "label": "Cloud Shared 321",
            "max_slots": 4,
            "meta": {"allowed_projects": [self.project_id]},
        }, self.owner_tok)

        # Route inside non-default project_id -> MUST find cloud-shared-321
        rt = self._api(self.worker, "/api/runners/route", {
            "title": "运行常规单元测试", "detail": "非 default 项目路由验证",
        }, self.worker_tok, project=self.project_id)
        self.assertEqual(rt["target"], "cloud")
        self.assertIsNotNone(rt["runner"])
        self.assertEqual(rt["runner"]["id"], "cloud-shared-321")

        # Direct route_task() call inside non-default project_scope also hits
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            decision = runners.route_task("常规接口测试")
        self.assertIsNotNone(decision["runner"])
        self.assertEqual(decision["runner"]["id"], "cloud-shared-321")

        # Route inside unauthorized other_project_id -> respects allowed_projects and does NOT leak node
        rt_other = self._api(self.worker, "/api/runners/route", {
            "title": "运行常规单元测试", "detail": "未授权项目",
        }, self.worker_tok, project=self.other_project_id)
        self.assertIsNone(rt_other["runner"])

    # 5. Cursor / Claude Code MCP JSON is strictly parseable & UI splits blocks
    def test_mcp_config_json_strictly_parseable_and_surface_split(self):
        cfg = self._api(self.worker, "/api/me/mcp-config", token=self.worker_tok)
        for client_key in ("cursor", "claude_code", "windsurf", "antigravity"):
            c = cfg["clients"][client_key]
            raw_json = json.dumps(c["json"], indent=2)
            parsed = json.loads(raw_json)
            self.assertIn("mcpServers", parsed)
            self.assertIn("teamagent", parsed["mcpServers"])

        # 阶段 4：客户端配置、命令与调试示例在“个人接入”中分开呈现；A2A 调试示例保留在研发控制面板
        page = (ROOT / "hub/web/index.html").read_text(encoding="utf-8")
        admin_js = (ROOT / "hub/web/admin.js").read_text(encoding="utf-8")
        for marker in ("mcp_config_out", "mcp_copy_config", "mcp_cmd", "mcp_copy_cmd", "mcp_idem", "mcp_check"):
            self.assertIn(marker, page)
        # 配置预览与复制都是纯 JSON.stringify 结果，不拼接命令或注释
        self.assertIn("JSON.stringify(c.json, null, 2)", admin_js)
        surface_js = (ROOT / "hub/web/surface.js").read_text(encoding="utf-8")
        for marker in ("sfMcpIdem", "sfMcpCopyIdem", "data-open-access"):
            self.assertIn(marker, surface_js)

    # 6. accept_items preserves existing kind & required attributes on edit
    def test_accept_items_preserves_kind_and_required_on_edit(self):
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            owner_row = store.row("SELECT id FROM members WHERE token=?", (self.owner_tok,))
            tid = store.run(
                "INSERT INTO tasks(title,detail,owns,accept,assignee,status,review_required,created_at) VALUES(?,?,?,?,?,'doing',1,?)",
                ("结构化验收项保留测试", "详情", json.dumps(["hub/"]), "完成验收", owner_row["id"], time.time()),
            )

        # Initial save with mixed kind & required=False
        init_items = [
            {"id": "req-doc", "text": "交付设计文档", "path": "hub/README.md", "kind": "file", "required": False},
            {"id": "req-unit", "text": "运行单测", "path": "tests/test_release_321.py", "kind": "test", "required": True},
        ]
        r1 = self._api(self.owner, f"/api/tasks/{tid}/accept-items", {"accept_items": init_items}, self.owner_tok)
        self.assertEqual(r1["accept_items"][0]["kind"], "file")
        self.assertFalse(r1["accept_items"][0]["required"])
        self.assertEqual(r1["accept_items"][1]["kind"], "test")
        self.assertTrue(r1["accept_items"][1]["required"])

        # Subsequent edit omitting kind/required preserves prior attributes
        r2 = self._api(self.owner, f"/api/tasks/{tid}/accept-items", {
            "accept_items": [
                {"id": "req-doc", "text": "交付设计文档（已修订）", "path": "hub/README.md"},
                {"id": "req-unit", "text": "运行单测并归档日志", "path": "tests/test_release_321.py"},
            ],
        }, self.owner_tok)
        self.assertEqual(r2["accept_items"][0]["kind"], "file")
        self.assertFalse(r2["accept_items"][0]["required"])
        self.assertEqual(r2["accept_items"][1]["kind"], "test")
        self.assertTrue(r2["accept_items"][1]["required"])

        # Frontend recovery.js exposes kind selector & required checkbox
        recovery_js = (ROOT / "hub/web/recovery.js").read_text(encoding="utf-8")
        self.assertIn('name="kind"', recovery_js)
        self.assertIn('name="required"', recovery_js)
        self.assertNotIn("required: true,\n    }));", recovery_js)

    # 7. /download/teamagent/windows concurrent cold-start atomic safety
    def test_windows_download_concurrent_atomic_safety(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(store, "STORAGE", tmpdir):
                def _fetch(_i):
                    cli = hub_app.app.test_client()
                    resp = cli.get("/download/teamagent/windows")
                    return resp.status_code, resp.data, dict(resp.headers)

                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    results = list(pool.map(_fetch, range(8)))

                for status, data, headers in results:
                    self.assertEqual(status, 200)
                    self.assertIn("X-TeamAgent-Portable-Source", headers)
                    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
                        names = set(zf.namelist())
                        self.assertIn("TeamAgent/TeamAgent.bat", names)
                        self.assertIn("TeamAgent/PORTABLE-README.txt", names)
                        self.assertIsNone(zf.testzip())

                # No stray .tmp files left behind
                leftovers = [f for f in os.listdir(tmpdir) if f.endswith(".tmp")]
                self.assertEqual(leftovers, [])

    # 8. Single-source-of-truth mirror consistency check
    def test_single_source_mirrors_consistent(self):
        self.assertEqual(build_studio_ui.verify_single_source_mirrors(ROOT), [])


if __name__ == "__main__":
    unittest.main()
