"""研序科研工作台（B01–B06 + 一页案例卡 + 插件热插拔 + 个人记录）接口与确定性算法测试。"""
import hashlib
import io
import json
import zipfile

import pytest
from flask import Flask

import research_b_kit as kit


@pytest.fixture(scope="module")
def client():
    app = Flask(__name__)
    app.register_blueprint(kit.bp)
    app.config["TESTING"] = True
    return app.test_client()


def test_status_lists_all_real_plugins(client):
    j = client.get("/api/research-b/status").get_json()
    assert j["ok"] and j["project"].startswith("研序")
    mods = {p["module"]: p for p in j["plugins"]}
    for name in ("doc_anchor_lib", "cite_verify_lib", "privacy_vault_lib", "numeric_audit_lib",
                 "report_card_lib", "research_workflow_lib", "ignobel_lab"):
        assert mods[name]["mode"] == "real_plugin", name
    assert "b05-curve-extractor" in j["capabilities"]


def test_workbench_page_and_scripts(client):
    html = client.get("/research-b").get_data(as_text=True)
    assert "研序 · 科研工作台" in html
    assert "/s/research-b.js" in html
    js = client.get("/s/research-b.js")
    assert js.status_code == 200 and "run-workflow" in js.get_data(as_text=True)
    card_js = client.get("/s/research-b-card.js")
    assert card_js.status_code == 200


def test_b02_compare_anchors_quant_matrix_and_fake_doi_blocked(client):
    docs = [
        {"filename": "a.md", "content": "# Paper A\n\nWe report F1=0.88 and Accuracy=0.91 on cohort one.\n\nRefs: DOI: 10.9999/fake.2026.0001"},
        {"filename": "b.md", "content": "# Paper B\n\nA competing method reaches F1=0.81 with p=0.03 (N=120).\n\n[PAGE 2]\nSecond page paragraph about limitations, Recall=0.72."},
    ]
    j = client.post("/api/research-b/run/compare", json={"docs": docs, "offline": True}).get_json()
    assert j["ok"] and j["scene"] == "compare"
    assert j["summary"]["doc_count"] == 2 and j["summary"]["chunk_count"] >= 4
    anchors = [c["anchor_id"] for c in j.get("quant_matrix", [])]
    assert any(a.startswith("D01_p1_c") for a in anchors)
    assert any(a.startswith("D02_p2_c") for a in anchors)  # [PAGE 2] 分页锚点生效
    metrics = {(q["doc_id"], q["metric"], q["value"]) for q in j["quant_matrix"]}
    assert ("D01", "F1", "0.88") in metrics and ("D02", "F1", "0.81") in metrics
    assert ("D02", "p_value", "0.03") in metrics and ("D02", "sample_N", "120") in metrics
    assert ("D02", "Recall", "0.72") in metrics
    cite = {c["doi"]: c for c in j["citations"]}
    assert cite["10.9999/fake.2026.0001"]["status"] == "UNVERIFIED"
    assert cite["10.9999/fake.2026.0001"]["source"] == "redline_blocker"
    assert "10.9999/fake.2026.0001" not in (j.get("bibtex") or "")


def test_b02_default_demo_runs_and_returns_matrix(client):
    j = client.post("/api/research-b/run/compare", json={}).get_json()
    assert j["ok"] and j["summary"]["doc_count"] == 2 and j["docs"]
    assert j["elapsed_ms"] >= 0


def test_b03_privacy_masks_entities_and_checks_isolation(client):
    text = "受试者张伟在青岛附属医院参与课题，电话 13812345678，邮箱 zhangwei@qdhospital.org，节点 10.24.8.19。"
    j = client.post("/api/research-b/run/private", json={
        "text": text,
        "custom_terms": ["青岛附属医院"],
        "run_a": {"params": {"learning_rate": 0.001, "epochs": 10}, "metrics": {"f1": 0.81}},
        "run_b": {"params": {"learning_rate": 0.003, "epochs": 10}, "metrics": {"f1": 0.87}},
    }).get_json()
    assert j["ok"] and j["raw_pii_uploaded"] is False
    masked = j["masked_text"]
    for secret in ("张伟", "13812345678", "zhangwei@qdhospital.org", "10.24.8.19", "青岛附属医院"):
        assert secret not in masked, secret
    assert j["leak_audit"]["leaked_count"] == 0 and j["leak_audit"]["passed"] is True
    assert j["compare"]["changed_parameters"] == ["learning_rate"]
    assert j["compare"]["isolation_valid"] is True
    assert j["compare"]["metric_changes"]["f1"]["before"] == 0.81

    multi = client.post("/api/research-b/run/private", json={
        "text": text,
        "run_a": {"params": {"lr": 0.001, "epochs": 10}, "metrics": {"f1": 0.81}},
        "run_b": {"params": {"lr": 0.003, "epochs": 20}, "metrics": {"f1": 0.87}},
    }).get_json()
    assert multi["compare"]["isolation_valid"] is False
    assert set(multi["compare"]["changed_parameters"]) == {"lr", "epochs"}

    audit_lines = kit.PRIVACY_AUDIT_LOG.read_text(encoding="utf-8").strip().splitlines()
    rec = json.loads(audit_lines[-1])
    assert rec["raw_pii_uploaded"] is False and rec["leaked_count"] == 0 and "ts" in rec


def test_b03_local_4b_probe_falls_back_fast():
    ok, ms = kit._probe_local_4b("http://127.0.0.1:59999/v1", timeout=1.0)
    assert ok is False and 0 <= ms < 2000


def test_b03_uses_local_4b_when_reachable(monkeypatch):
    """当本地 OpenAI 兼容 4B 服务可达时，探活→模型名→/chat/completions→脱敏全链路生效。"""
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, obj):
            body = _json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send({"object": "list", "data": [{"id": "spark-4b", "object": "model"}]})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = _json.loads(self.rfile.read(n).decode("utf-8"))
            seen["model"] = body.get("model")
            content = _json.dumps({"entities": [{"type": "PERSON", "text": "王小明"}]}, ensure_ascii=False)
            self._send({"choices": [{"message": {"role": "assistant", "content": content}}]})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
        text = "王小明负责本课题的数据整理，联系电话 13812345678。"
        r = kit.run_b03_private(text, {"params": {"lr": 0.001}, "metrics": {"f1": 0.81}},
                                {"params": {"lr": 0.003}, "metrics": {"f1": 0.87}}, [], url)
    finally:
        srv.shutdown()
        srv.server_close()
    assert r["ok"] is True and seen.get("model") == "spark-4b"
    assert r["detector_used"] == "local_llm+regex"
    assert r["local_4b_probe"]["reachable"] is True and r["local_4b_probe"]["fallback"] is None
    assert "王小明" not in r["masked_text"] and "13812345678" not in r["masked_text"]
    assert r["leak_audit"]["leaked_count"] == 0 and r["leak_audit"]["passed"] is True


def test_b04_audit_flags_four_rules_and_neutrality_gate(client):
    j = client.post("/api/research-b/run/audit", json={}).get_json()
    assert j["ok"] and j["scene"] == "audit"
    s = j["summary"]
    assert s["total_checks"] >= 4 and s["flagged_count"] >= 4
    assert s["forbidden_hits_before"] >= 1 and s["forbidden_hits_after"] == 0
    assert s["neutrality_passed"] is True
    rules = {c["rule"] for c in j["checks"]}
    assert {"sample_size_sum", "percentage_closure", "grim_consistency", "pvalue_range"} <= rules
    for c in j["checks"]:
        assert "造假" not in c["neutral_note"] and "篡改" not in c["neutral_note"]


def test_b01_workflow_cronbach_table_csv_and_sha256(client):
    matrix = [[4, 5, 4, 5, 4], [3, 4, 4, 4, 5], [5, 5, 4, 5, 4], [4, 3, 4, 4, 4],
              [2, 4, 3, 4, 3], [5, 4, 5, 5, 4], [4, 5, 4, 5, 5], [3, 3, 4, 4, 4]]
    j = client.post("/api/research-b/run/workflow", json={
        "matrix": matrix,
        "table": {"caption": "表 1 测试", "columns": ["A", "B"], "rows": [["<script>x</script>", "2"]]},
        "records": [{"a": 1, "b": "x"}, {"a": 2, "c": {"k": 1}}],
        "inputs": [{"name": "matrix.json", "content": json.dumps(matrix)}],
    }).get_json()
    assert j["ok"] and j["scene"] == "workflow"
    cr = j["cronbach"]
    assert cr["n"] == 8 and cr["k"] == 5 and abs(cr["alpha"] - 0.7688) < 0.002
    assert len(cr["items"]) == 5 and all("citc" in it for it in cr["items"])
    table = j["three_line_table"]
    assert table["ok"] and "three-line-table" in table["html"] and "<script>" not in table["html"]
    assert "&lt;script&gt;" in table["html"] and "| A | B |" in table["markdown"]
    rec = j["records"]
    assert rec["columns"] == ["a", "b", "c"] and rec["row_count"] == 2
    assert rec["csv"].splitlines()[0] == "a,b,c" and '"{""k"": 1}"' in rec["csv"]
    integ = j["integrity"]
    expect = hashlib.sha256(json.dumps(matrix).encode("utf-8")).hexdigest()
    assert integ["files"][0]["sha256"] == expect and len(integ["root"]) == 64
    # 默认示例（留空请求）也能运行
    d = client.post("/api/research-b/run/workflow", json={}).get_json()
    assert d["ok"] and d["cronbach"]["ok"] and d["three_line_table"]["ok"] and d["records"]["ok"]


def test_b06_ignobel_threshold_permutation_paper_and_case_bundle(client):
    j = client.post("/api/research-b/run/ignobel", json={}).get_json()
    assert j["ok"] and j["scene"] == "ignobel"
    st = j["stats"]
    assert st["n"] == 24 and st["pearson_r"] > 0.8 and st["spearman_rho"] > 0.8
    th = st["threshold"]
    assert 6.0 <= th["threshold"] <= 7.5 and th["permutation_p"] < 0.01 and th["step_r2"] > 0.5
    assert "临界点" in j["paper_markdown"] and "置换检验" in j["paper_markdown"]
    assert "不含任何虚构引用" in j["paper_markdown"]
    cb = j["case_bundle"]
    assert cb["title"].startswith("B06") and cb["matrix"]["rows"] and cb["audit_trace"]
    bad = client.post("/api/research-b/run/ignobel", json={"pairs": [[1, 2], [2, 3]]}).get_json()
    assert bad["ok"] is False and "6" in bad["error"]


def test_card_render_is_stateless_and_returns_offline_html(client):
    j = client.post("/api/research-b/card/render", json={"scene": "audit"}).get_json()
    assert j["ok"] and j["scene"] == "audit"
    assert len(j["html"]) > 5000 and "B04" in j["html"]
    assert "报告" in j["markdown"] or "#" in j["markdown"]
    ig = client.post("/api/research-b/run/ignobel", json={}).get_json()
    c = client.post("/api/research-b/card/render", json={"scene": "ignobel", "payload": {"case_bundle": ig["case_bundle"]}}).get_json()
    assert c["ok"] and "B06" in c["html"]


def test_personal_records_isolated_by_client_id(client):
    h1 = {"X-Yanxu-Client": "client-aaa"}
    h2 = {"X-Yanxu-Client": "client-bbb"}
    r = client.post("/api/research-b/me/records", json={"title": "我的审计", "scene": "audit", "summary": {"flagged": 4}}, headers=h1).get_json()
    assert r["ok"] and r["record"]["id"]
    assert len(client.get("/api/research-b/me/records", headers=h1).get_json()["records"]) == 1
    assert client.get("/api/research-b/me/records", headers=h2).get_json()["records"] == []
    rid = r["record"]["id"]
    assert client.post(f"/api/research-b/me/records/{rid}/delete", headers=h1).get_json()["count"] == 0


def test_plugin_upload_hot_swap_and_path_traversal_rejected(client, tmp_path, monkeypatch):
    monkeypatch.setattr(kit, "PLUGINS_DIR", tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("demo_hotplug/__init__.py", "VERSION = '0.1'\n")
        z.writestr("demo_hotplug/plugin.json", '{"name": "demo"}')
    data = {"file": (io.BytesIO(buf.getvalue()), "demo_hotplug.zip")}
    j = client.post("/api/research-b/plugins/upload", data=data, content_type="multipart/form-data").get_json()
    assert j["ok"] and j["extracted_count"] == 2
    assert (kit.PLUGINS_DIR / "demo_hotplug" / "__init__.py").exists()
    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../../escape.txt", "x")
    bad = client.post("/api/research-b/plugins/upload", data={"file": (io.BytesIO(evil.getvalue()), "evil.zip")}, content_type="multipart/form-data")
    assert bad.status_code == 400 and bad.get_json()["ok"] is False


def test_astudio_init_and_bundle_zip(client):
    j = client.post("/api/research-b/astudio/init", json={}).get_json()
    assert j["ok"] and j["init_record"]["config_sha256"]
    assert j["mcp_json"]["mcpServers"]["yanxu-research"]["url"].endswith("/mcp")
    r = client.get("/api/research-b/astudio/bundle.zip")
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        names = z.namelist()
    assert "mcp.json" in names and "README_10MIN.md" in names


def test_b05_curve_peaks_regression_area_and_card(client):
    pts = [[0, 1], [1, 3], [2, 1.5], [3, 4], [4, 2], [5, 3.2], [6, 1.2]]
    j = client.post("/api/research-b/run/curve", json={"points": pts, "x_label": "时间", "x_unit": "s"}).get_json()
    assert j["ok"] and j["scene"] == "curve" and j["deterministic"] is True
    sm = j["summary"]
    assert sm["point_count"] == 7 and sm["peak_count"] == 3 and sm["trough_count"] == 2
    assert abs(sm["area"] - 14.8) < 1e-6 and 0 <= sm["r2"] <= 1
    assert j["peaks"][0]["anchor"] == "peak_1" and "时间=" in j["paper_note"] and " s" in j["paper_note"]
    card = client.post("/api/research-b/card/render", json={"scene": "curve", "payload": j}).get_json()
    assert card["ok"] and "B05" in card["html"] and "曲线寻峰" in card["html"]
    bad = client.post("/api/research-b/run/curve", json={"points": [[0, 1], [1, 2]]}).get_json()
    assert bad["ok"] is False and "3" in bad["error"]


def test_b04_neutral_draft_and_detected_words(client):
    j = client.post("/api/research-b/run/audit", json={}).get_json()
    assert j["neutral_draft"] and j["detected_forbidden_words"]
    assert j["summary"]["draft_neutrality_passed"] is True


def test_b03_probe_attempted_flag_when_unreachable(client):
    j = client.post("/api/research-b/run/private", json={"disable_local_4b": False, "local_4b_url": "http://127.0.0.1:59999/v1"}).get_json()
    assert j["ok"] and j["local_4b_probe"]["attempted"] is True and j["local_4b_probe"]["reachable"] is False
    assert j["local_4b_probe"]["fallback"] == "regex_guard"


def test_server_ai_adapter_status_and_chat(client, monkeypatch):
    monkeypatch.setattr(kit, "CLOUD_API_KEY", "")
    st = client.get("/api/research-b/ai/status").get_json()
    assert st["ok"] and st["cloud"]["configured"] is False and st["mcp"]["endpoint"].endswith("/mcp")
    r = client.post("/api/research-b/ai/chat", json={"prompt": "曲线寻峰和团队协作怎么配合？"}).get_json()
    assert r["ok"] and r["mode"] == "deterministic_fallback" and r["configured"] is False
    assert "不冒充模型生成" in r["reply"] and "曲线" in r["reply"]


def test_mcp_research_tools_registered_in_collab_server_and_init_points_to_native_mcp(client):
    import member_mcp
    for name in ("b01_research_workflow", "b02_compare_documents", "b03_privacy_compare",
                 "b04_audit_paper", "b05_extract_curve", "b06_ignobel_lab", "render_case_card", "team_hub"):
        assert name in member_mcp.TOOLS and name in member_mcp.RESEARCH_TOOLS
    j = client.post("/api/research-b/astudio/init", json={}).get_json()
    srv = j["mcp_json"]["mcpServers"]["yanxu-research"]
    assert srv["url"].endswith("/mcp")
    assert srv["headers"]["Authorization"].startswith("Bearer <")
    r = client.get("/api/research-b/astudio/bundle.zip")
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        names = z.namelist()
    assert "repro_runner.py" in names and "mcp.json" in names
