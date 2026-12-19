"""Automated tests for report_card_lib."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from report_card_lib import __version__, render_bundle

SAMPLE_PATH = Path(__file__).resolve().parent.parent / "sample_bundle.json"

EXTERNAL_URL_RE = re.compile(
    r'(?:href|src)\s*=\s*["\']\s*(?:https?:)?//|@import\s+["\']?\s*https?://|url\(\s*["\']?\s*https?://',
    re.IGNORECASE,
)


def _load_sample() -> dict:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def test_version_and_full_render(tmp_path: Path) -> None:
    assert __version__ == "1.0.0"
    payload = _load_sample()
    result = render_bundle(payload, str(tmp_path))

    assert result["ok"] is True
    assert result["version"] == "1.0.0"
    for key in ("report_md", "index_html", "one_page_card_html"):
        file_path = Path(result["files"][key])
        assert file_path.exists()
        assert file_path.stat().st_size > 200


def test_zero_external_cdn_references(tmp_path: Path) -> None:
    result = render_bundle(_load_sample(), str(tmp_path))
    for html_key in ("index_html", "one_page_card_html"):
        content = Path(result["files"][html_key]).read_text(encoding="utf-8")
        assert not EXTERNAL_URL_RE.search(content), f"Found external URL in {html_key}"


def test_xss_escaping_across_all_fields(tmp_path: Path) -> None:
    xss_a = "<script>alert('xss1')</script>"
    xss_b = '<img src=x onerror="alert(2)">'
    xss_c = '</script><svg onload=alert(3)>'

    malicious_payload = {
        "title": f"标题 {xss_a}",
        "subtitle": f"副标 {xss_b}",
        "badges": [xss_c, {"label": f"徽章 {xss_a}", "status": "pass"}],
        "kpis": [{"label": f"指标 {xss_b}", "value": f"100 {xss_a}", "subtext": xss_c}],
        "matrix": {
            "columns": [f"列A {xss_a}", f"列B {xss_b}"],
            "rows": [[f"值1 {xss_c}", f"值2 {xss_a}"]],
        },
        "findings": [
            {
                "id": f"ID{xss_a}",
                "title": f"发现 {xss_b}",
                "status": "warn",
                "category": xss_c,
                "summary": f"详情 {xss_a}",
                "metric": xss_b,
                "anchor_id": f"A{xss_c}",
            }
        ],
        "audit_trace": [
            {
                "id": f"T{xss_a}",
                "anchor": f"锚点 {xss_b}",
                "source": f"来源 {xss_c}",
                "quote": f"原文 {xss_a}",
                "note": f"备注 {xss_b}",
            }
        ],
        "outline_markdown": f"# 大纲 {xss_a}\n\n- 列表 {xss_b}\n\n> 引用 {xss_c}",
    }

    result = render_bundle(malicious_payload, str(tmp_path))
    for html_key in ("index_html", "one_page_card_html"):
        html_text = Path(result["files"][html_key]).read_text(encoding="utf-8")
        assert "<script>alert" not in html_text
        assert "<img src=x" not in html_text
        assert "<svg onload=" not in html_text
        assert "&lt;script&gt;alert" in html_text


def test_graceful_degradation_on_empty_and_dirty_payloads(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty"
    res_empty = render_bundle({}, str(empty_dir))
    assert res_empty["ok"] is True
    assert res_empty["summary"]["badges_count"] == 4
    card_html = Path(res_empty["files"]["one_page_card_html"]).read_text(encoding="utf-8")
    assert "0 假引文" in card_html
    assert "0 隐私泄露" in card_html
    assert "0 主观定罪词" in card_html
    assert "10 分钟异机复现" in card_html

    dirty_dir = tmp_path / "dirty"
    dirty_payload = {
        "title": None,
        "badges": "not-a-list",
        "matrix": "invalid",
        "findings": [None, 123, {"title": "仅标题"}],
        "audit_trace": None,
        "outline_markdown": None,
    }
    res_dirty = render_bundle(dirty_payload, str(dirty_dir))  # type: ignore[arg-type]
    assert res_dirty["ok"] is True
    assert Path(res_dirty["files"]["index_html"]).exists()


def test_card_and_index_features_present(tmp_path: Path) -> None:
    result = render_bundle(_load_sample(), str(tmp_path))
    card_html = Path(result["files"]["one_page_card_html"]).read_text(encoding="utf-8")
    index_html = Path(result["files"]["index_html"]).read_text(encoding="utf-8")

    assert "#060B16" in card_html
    assert "#38BDF8" in card_html
    assert "#F59E0B" in card_html
    assert "@media print" in card_html
    assert 'class="kpi-grid"' in card_html
    assert 'class="trace-drawer"' in card_html

    assert 'data-tab="matrix"' in index_html
    assert 'data-status-filter="all"' in index_html
    assert 'id="theme-toggle"' in index_html


def test_markdown_pipe_and_newline_escaping(tmp_path: Path) -> None:
    payload = {
        "title": "表格转义验证",
        "matrix": {
            "columns": ["指标", "说明"],
            "rows": [["A|B", "第一行\n第二行"]],
        },
    }
    result = render_bundle(payload, str(tmp_path))
    md_text = Path(result["files"]["report_md"]).read_text(encoding="utf-8")
    assert "A\\|B" in md_text
    assert "第一行 第二行" in md_text


def test_cli_input_and_demo_modes(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent.parent
    out_cli = tmp_path / "cli_out"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_card_lib",
            "--input",
            str(SAMPLE_PATH),
            "--out-dir",
            str(out_cli),
        ],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    parsed = json.loads(proc.stdout)
    assert parsed["ok"] is True
    assert (out_cli / "report.md").exists()
    assert (out_cli / "index.html").exists()
    assert (out_cli / "one_page_card.html").exists()

    out_demo = tmp_path / "demo_out"
    proc_demo = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_card_lib",
            "--demo",
            "--out-dir",
            str(out_demo),
        ],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_demo.returncode == 0, proc_demo.stderr
    assert (out_demo / "one_page_card.html").exists()


def test_strict_csp_zero_inline_handlers(tmp_path: Path) -> None:
    result = render_bundle(_load_sample(), str(tmp_path))
    inline_handler_re = re.compile(r"\bon(?:click|change|input|load|error|submit)\s*=", re.IGNORECASE)
    for html_key in ("index_html", "one_page_card_html"):
        html_text = Path(result["files"][html_key]).read_text(encoding="utf-8")
        assert not inline_handler_re.search(html_text), f"Inline handler found in {html_key}"


def test_live_backend_scene_payloads(tmp_path: Path) -> None:
    samples = [
        {
            "ok": True,
            "scene": "compare",
            "summary": {
                "doc_count": 2,
                "chunk_count": 6,
                "total_tokens_est": 208,
                "within_1m_budget": True,
                "citations_total": 3,
                "verified_count": 2,
                "blocked_unverified_count": 1,
            },
            "matrix": [
                {"doc_id": "D01", "title": "Transformer", "anchor_span": "D01_p1_c01~c03"},
                {"doc_id": "D02", "title": "Edge-Cloud", "anchor_span": "D02_p1_c01~c03"},
            ],
            "citations": [
                {"doc_id": "D01", "anchor_id": "D01_p1_c03", "doi": "10.48550/arXiv.1706.03762", "status": "VERIFIED", "source": "arxiv"},
                {"doc_id": "D01", "anchor_id": "D01_p1_c03", "doi": "10.9999/fake.2026.0001", "status": "UNVERIFIED", "source": "redline_blocker"},
            ],
        },
        {
            "ok": True,
            "scene": "private",
            "detector_used": "regex_only",
            "masked_text": "受试者张伟在<<CUSTOM_001>>参与科研，<<PHONE_001>>",
            "vault": {"token_map": {"<<CUSTOM_001>>": "青岛附属医院", "<<PHONE_001>>": "13812345678"}},
            "leak_audit": {"checked_entities": 2, "leaked_count": 0, "passed": True},
            "compare": {
                "changed_parameters": ["learning_rate"],
                "isolation_valid": True,
                "parameter_changes": {"learning_rate": {"before": 0.001, "after": 0.003, "pct_change": 200.0}},
                "metric_changes": {"auc": {"before": 0.86, "after": 0.91, "pct_change": 5.8}},
            },
        },
        {
            "ok": True,
            "scene": "audit",
            "summary": {"total_checks": 2, "flagged_count": 2, "high_severity_count": 2, "forbidden_hits_before": 4, "forbidden_hits_after": 0, "neutrality_passed": True},
            "checks": [
                {"check_id": "CHK_01", "rule": "sample_size_sum", "anchor_id": "D01_p1_c02", "status": "flagged", "observed": "111", "expected": "100", "neutral_note": "偏差 11"},
                {"check_id": "CHK_03", "rule": "grim_consistency", "anchor_id": "D01_p1_c03", "status": "flagged", "observed": "3.45", "expected": "3.43", "neutral_note": "GRIM 偏差"},
            ],
        },
    ]
    inline_handler_re = re.compile(r"\bon(?:click|change|input|load|error|submit)\s*=", re.IGNORECASE)
    for idx, sample in enumerate(samples):
        out_sub = tmp_path / f"scene_{idx}"
        res = render_bundle(sample, str(out_sub))
        assert res["ok"] is True
        card_html = Path(res["files"]["one_page_card_html"]).read_text(encoding="utf-8")
        index_html = Path(res["files"]["index_html"]).read_text(encoding="utf-8")
        assert "0 假引文" in card_html
        assert not inline_handler_re.search(index_html)
        assert not EXTERNAL_URL_RE.search(index_html)
