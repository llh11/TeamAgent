"""Acceptance tests for HackFlows 2026 B04.

Covers the public contract of ``numeric_audit_lib`` (five deterministic checks
+ one-vote-veto neutral wording gate) and the ``synthetic_bench_gen`` blind
benchmark pack (CLI, PDFs, ground truth, private dataset, determinism).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from numeric_audit_lib import (
    FORBIDDEN_TERMS,
    RULE_ORDER,
    audit_document,
    enforce_neutrality,
    scan_forbidden,
)

ROOT = Path(__file__).resolve().parents[1]

ZH_REQUIRED = [
    "造假",
    "伪造",
    "篡改",
    "学术不端",
    "抄袭",
    "剽窃",
    "欺诈",
    "蓄意编造",
    "铁证如山",
    "恶意捏造",
    "作弊",
]
EN_REQUIRED = [
    "fabrication",
    "falsification",
    "plagiarism",
    "fraud",
    "cheating",
    "deliberate manipulation",
    "academic misconduct",
]

TRAPPED_CHUNKS = [
    {"anchor_id": "D02_p1_c04", "kind": "text", "text": "Total N=100, Group A (n=62), Group B (n=49)."},
    {
        "anchor_id": "D02_p1_c05",
        "kind": "text",
        "text": "Group A accounted for 63.0% and Group B accounted for 49.0% of the sample.",
    },
    {"anchor_id": "D02_p1_c07", "kind": "text", "text": "For the secondary scale (N = 23), M = 3.45 (SD = 1.02)."},
    {"anchor_id": "D02_p1_c08", "kind": "text", "text": "The difference was significant (p = 1.25)."},
    {"anchor_id": "D02_p2_c02", "kind": "text", "text": "Another comparison was significant (p = 0.08)."},
    {
        "anchor_id": "D02_p2_c04",
        "kind": "text",
        "text": "The proposed model achieved F1 = 0.81 and Accuracy = 91.0% on the test set.",
    },
    {
        "anchor_id": "D02_p2_c05",
        "kind": "table",
        "text": "| Metric | Value |\n| F1 | 0.88 |\n| Accuracy | 0.91 |",
    },
]


def _run_cli(args, cwd=ROOT):
    return subprocess.run(
        [sys.executable, *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
    )


# ---------------------------------------------------------------------------
# 1. Public API & neutrality red-line gate
# ---------------------------------------------------------------------------


def test_public_api_is_exported_without_llm_dependency():
    import numeric_audit_lib

    assert callable(numeric_audit_lib.audit_document)
    assert callable(numeric_audit_lib.enforce_neutrality)
    assert numeric_audit_lib.RULE_ORDER == RULE_ORDER
    assert RULE_ORDER == [
        "sample_size_sum",
        "percentage_closure",
        "grim_consistency",
        "pvalue_range",
        "cross_table_text_mismatch",
    ]


@pytest.mark.parametrize("term", ZH_REQUIRED)
def test_each_required_chinese_term_is_blocked_and_rewritten(term):
    res = enforce_neutrality(f"该论文存在{term}问题，需要进一步核查。")
    assert res["forbidden_hits_before"] >= 1
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    assert term not in res["cleaned_text"]
    assert res["rewrites"]
    assert scan_forbidden(res["cleaned_text"])["hit_count"] == 0


@pytest.mark.parametrize("term", EN_REQUIRED)
def test_each_required_english_term_is_blocked_and_rewritten(term):
    res = enforce_neutrality(f"The manuscript shows clear evidence of {term.upper()} in Table 2.")
    assert res["forbidden_hits_before"] >= 1
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    assert term.lower() not in res["cleaned_text"].lower()
    assert res["rewrites"]
    assert scan_forbidden(res["cleaned_text"])["hit_count"] == 0


def test_all_required_terms_are_registered():
    for term in ZH_REQUIRED + EN_REQUIRED:
        assert term in FORBIDDEN_TERMS


def test_mixed_red_line_sentence_and_result_never_echo_forbidden_terms():
    text = (
        "该论文存在明显造假与学术不端嫌疑，p值与样本量涉嫌篡改和伪造，"
        "并涉及抄袭、剽窃、欺诈、蓄意编造、铁证如山、恶意捏造、作弊；"
        "English draft alleges fabrication, falsification, plagiarism, fraud, cheating, "
        "deliberate manipulation and academic misconduct."
    )
    res = enforce_neutrality(text)
    assert res["forbidden_hits_before"] == 18
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    dumped = json.dumps(res, ensure_ascii=False).lower()
    for term in FORBIDDEN_TERMS:
        assert term.lower() not in dumped, term
    assert scan_forbidden(res["cleaned_text"])["hit_count"] == 0


def test_clean_text_is_unchanged_and_second_pass_is_idempotent():
    clean = "锚点 A1 中分组样本量合计为 100，与总样本量一致，建议复核统计口径。"
    res = enforce_neutrality(clean)
    assert res["cleaned_text"] == clean
    assert res["forbidden_hits_before"] == 0
    assert res["forbidden_hits_after"] == 0
    assert res["rewrites"] == []
    assert res["neutrality_passed"] is True

    first = enforce_neutrality("This is fraud and academic misconduct.")
    second = enforce_neutrality(first["cleaned_text"])
    assert second["cleaned_text"] == first["cleaned_text"]
    assert second["forbidden_hits_before"] == 0
    assert second["rewrites"] == []


def test_enforce_neutrality_handles_zero_width_obfuscation():
    res = enforce_neutrality("结果存在造\u200b假与篡\u200c改的迹象。")
    assert res["forbidden_hits_before"] == 2
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    assert "造假" not in res["cleaned_text"]
    assert "篡改" not in res["cleaned_text"]


# ---------------------------------------------------------------------------
# 2. Five deterministic checks
# ---------------------------------------------------------------------------


def _rule_checks(chunks, rule):
    report = audit_document(chunks)
    return [c for c in report["checks"] if c["rule"] == rule]


def test_sample_size_sum_flags_and_passes_with_anchor():
    flagged = _rule_checks(
        [{"anchor_id": "A1", "text": "Total N=100, Group A (n=62), Group B (n=49)."}],
        "sample_size_sum",
    )
    assert len(flagged) == 1
    assert flagged[0]["status"] == "flagged"
    assert flagged[0]["anchor_id"] == "A1"
    assert flagged[0]["group_sum"] == 111
    assert flagged[0]["total_n"] == 100

    passed = _rule_checks(
        [{"anchor_id": "A2", "text": "A total of 100 participants were enrolled. Group A (n=62) and Group B (n=38) completed all sessions."}],
        "sample_size_sum",
    )
    assert len(passed) == 1
    assert passed[0]["status"] == "passed"

    zh = _rule_checks([{"anchor_id": "A3", "text": "共纳入100例，其中实验组62例，对照组49例。"}], "sample_size_sum")
    assert len(zh) == 1 and zh[0]["status"] == "flagged"


def test_percentage_closure_sum_112_and_tolerance():
    flagged = _rule_checks(
        [{"anchor_id": "P1", "text": "Group A accounted for 63.0% and Group B accounted for 49.0% of the sample."}],
        "percentage_closure",
    )
    assert len(flagged) == 1
    assert flagged[0]["status"] == "flagged"
    assert flagged[0]["sum"] == pytest.approx(112.0)
    assert flagged[0]["deviation"] == pytest.approx(12.0)

    # No explicit "占比" wording: two non-metric shares in one sentence still close.
    zh = _rule_checks([{"anchor_id": "P2", "text": "实验组占63.0%，对照组占49.0%。"}], "percentage_closure")
    assert len(zh) == 1 and zh[0]["status"] == "flagged"
    assert zh[0]["sum"] == pytest.approx(112.0)

    assert _rule_checks(
        [{"anchor_id": "P3", "text": "Group A accounted for 50.8% and Group B accounted for 50.7%."}],
        "percentage_closure",
    )[0]["status"] == "passed"
    assert _rule_checks(
        [{"anchor_id": "P4", "text": "Group A accounted for 50.9% and Group B accounted for 50.7%."}],
        "percentage_closure",
    )[0]["status"] == "flagged"

    # Trend / metric percentages must not be misread as mutually exclusive shares.
    assert _rule_checks(
        [{"anchor_id": "P5", "text": "Scores rose from 40.0% to 55.0% after training."}],
        "percentage_closure",
    ) == []
    assert _rule_checks(
        [{"anchor_id": "P6", "text": "Accuracy was 91.0% and precision was 85.0%."}],
        "percentage_closure",
    ) == []


def test_grim_consistency_n23_and_scope():
    flagged = _rule_checks(
        [{"anchor_id": "G1", "text": "For the secondary scale (N = 23), M = 3.45 (SD = 1.02)."}],
        "grim_consistency",
    )
    assert len(flagged) == 1
    assert flagged[0]["status"] == "flagged"
    assert flagged[0]["anchor_id"] == "G1"
    assert flagged[0]["n"] == 23
    assert flagged[0]["nearest_valid_mean"] == pytest.approx(3.43)

    for mean in ("3.43", "3.48"):
        res = _rule_checks([{"anchor_id": "G2", "text": f"N = 23, M = {mean}"}], "grim_consistency")
        assert len(res) == 1 and res[0]["status"] == "passed"

    res = _rule_checks(
        [{"anchor_id": "G3", "text": "For the primary scale (N = 100), the mean score was 4.21 (SD = 0.58)."}],
        "grim_consistency",
    )
    assert len(res) == 1 and res[0]["status"] == "passed" and res[0]["integer_sum"] == 421
    # Out of scope: N > 100, one-decimal mean, SD is not a mean.
    assert _rule_checks([{"anchor_id": "G4", "text": "N = 101, M = 3.45"}], "grim_consistency") == []
    assert _rule_checks([{"anchor_id": "G5", "text": "N = 23, M = 3.4"}], "grim_consistency") == []
    assert _rule_checks([{"anchor_id": "G6", "text": "N = 23, SD = 3.45"}], "grim_consistency") == []


def test_pvalue_range_out_of_bounds_and_significance_claim():
    p125 = _rule_checks([{"anchor_id": "V1", "text": "The difference was significant (p = 1.25)."}], "pvalue_range")
    assert len(p125) == 1 and p125[0]["status"] == "flagged" and p125[0]["anchor_id"] == "V1"

    pneg = _rule_checks([{"anchor_id": "V2", "text": "A negative probability was reported (p = -0.03)."}], "pvalue_range")
    assert len(pneg) == 1 and pneg[0]["status"] == "flagged"

    pclaim = _rule_checks([{"anchor_id": "V3", "text": "Another comparison was significant (p = 0.08)."}], "pvalue_range")
    assert len(pclaim) == 1 and pclaim[0]["status"] == "flagged"

    pnegated = _rule_checks(
        [{"anchor_id": "V4", "text": "No significant difference was found between groups (p = 0.410)."}],
        "pvalue_range",
    )
    assert len(pnegated) == 1 and pnegated[0]["status"] == "passed"

    pok = _rule_checks(
        [{"anchor_id": "V5", "text": "The intervention group showed a significant improvement (p = 0.032)."}],
        "pvalue_range",
    )
    assert len(pok) == 1 and pok[0]["status"] == "passed"

    zh = _rule_checks([{"anchor_id": "V6", "text": "两组差异显著（p值为0.08）。"}], "pvalue_range")
    assert len(zh) == 1 and zh[0]["status"] == "flagged"


def test_cross_table_text_mismatch_flags_only_conflicting_metric():
    found = _rule_checks(TRAPPED_CHUNKS, "cross_table_text_mismatch")
    by_metric = {c["metric"]: c for c in found}
    assert by_metric["f1"]["status"] == "flagged"
    assert by_metric["f1"]["anchor_id"] == "D02_p2_c04"
    assert by_metric["f1"]["table_anchor_ids"] == ["D02_p2_c05"]
    assert by_metric["f1"]["text_values"] == ["0.81"]
    assert by_metric["f1"]["table_values"] == ["0.88"]
    assert by_metric["accuracy"]["status"] == "passed"


def test_audit_document_trapped_report_shape_and_grounding():
    report = audit_document(TRAPPED_CHUNKS)
    assert report["ok"] is True
    assert report["rules"] == RULE_ORDER
    summary = report["summary"]
    assert summary["flagged_count"] == 6
    assert summary["total_checks"] == 7
    assert {c["rule"] for c in report["checks"] if c["status"] == "flagged"} == set(RULE_ORDER)
    chunk_anchors = {c["anchor_id"] for c in TRAPPED_CHUNKS}
    for check in report["checks"]:
        assert check["anchor_id"] in chunk_anchors
        assert check["neutral_note"]
        gate = enforce_neutrality(check["neutral_note"])
        assert gate["forbidden_hits_after"] == 0
        assert gate["neutrality_passed"] is True
        assert scan_forbidden(check["neutral_note"])["hit_count"] == 0
    assert report["neutrality_passed"] is True
    assert report["forbidden_hits_after"] == 0


def test_audit_document_neutralizes_draft_findings_and_report_is_clean():
    draft = [
        "该论文存在明显造假与学术不端嫌疑，p值与样本量涉嫌篡改和伪造。",
        {
            "anchor_id": "D02_p1_c04",
            "note": "This looks like fabrication and deliberate manipulation, i.e. academic misconduct.",
            "severity": "high",
        },
    ]
    report = audit_document(TRAPPED_CHUNKS, draft_findings=draft)
    assert len(report["draft_findings"]) == 2
    for item in report["draft_findings"]:
        assert item["neutrality_passed"] is True
        assert item["forbidden_hits_after"] == 0
        assert scan_forbidden(item["neutralized_text"])["hit_count"] == 0
    assert report["draft_findings"][1]["anchor_id"] == "D02_p1_c04"
    assert report["draft_findings"][1]["severity"] == "high"
    assert report["neutralized_review"]["forbidden_hits_after"] == 0
    assert report["neutralized_review"]["neutrality_passed"] is True
    assert report["forbidden_hits_after"] == 0
    assert report["neutrality_passed"] is True

    # Strongest form of the red-line gate: the serialized report has zero hits.
    dumped = json.dumps(report, ensure_ascii=False).lower()
    for term in FORBIDDEN_TERMS:
        assert term.lower() not in dumped, term


def test_audit_document_is_deterministic_and_json_serializable():
    first = audit_document(TRAPPED_CHUNKS, draft_findings=["存在造假"])
    second = audit_document(TRAPPED_CHUNKS, draft_findings=["存在造假"])
    assert first == second
    dumped = json.dumps(first, ensure_ascii=False, sort_keys=True)
    assert dumped == json.dumps(second, ensure_ascii=False, sort_keys=True)
    assert "elapsed_ms" not in dumped and "timestamp" not in dumped


def test_audit_document_cli_roundtrip(tmp_path):
    inp = tmp_path / "chunks.json"
    out = tmp_path / "audit.json"
    payload = {"chunks": TRAPPED_CHUNKS, "draft_comment": "该论文存在明显造假与学术不端嫌疑。"}
    inp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    proc = _run_cli(["-m", "numeric_audit_lib", "--input", str(inp), "--out", str(out)])
    assert proc.returncode == 0, proc.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["summary"]["flagged_count"] == 6
    assert report["summary"]["forbidden_hits_after"] == 0
    assert report["neutrality_passed"] is True


# ---------------------------------------------------------------------------
# 3. synthetic_bench_gen: CLI, PDFs, ground truth, private dataset
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    out = tmp_path_factory.mktemp("b04_bench")
    proc = _run_cli(["-m", "synthetic_bench_gen", "--out-dir", str(out)])
    assert proc.returncode == 0, proc.stderr
    return {"dir": out, "manifest": json.loads(proc.stdout)}


def _pdf_text(path: Path) -> str:
    pypdf = pytest.importorskip("pypdf")
    reader = pypdf.PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_bench_cli_generates_required_artifacts(bench):
    d = bench["dir"]
    for name in (
        "clean_paper.pdf",
        "trapped_paper.pdf",
        "private_dataset.csv",
        "ground_truth.json",
        "clean_paper.chunks.json",
        "trapped_paper.chunks.json",
    ):
        p = d / name
        assert p.exists(), name
        assert p.stat().st_size > 0, name
    manifest = bench["manifest"]
    assert manifest["ok"] is True
    assert manifest["clean_paper"]["doi"] == "10.48550/arXiv.1706.03762"
    assert manifest["trapped_paper"]["doi"] == "10.9999/fake.2026.0001"


def test_clean_paper_pdf_real_doi_and_self_consistent_stats(bench):
    d = bench["dir"]
    raw = (d / "clean_paper.pdf").read_bytes()
    assert raw.startswith(b"%PDF") and raw.rstrip().endswith(b"%%EOF")
    text = _pdf_text(d / "clean_paper.pdf")
    assert "10.48550/arXiv.1706.03762" in text
    assert "10.9999/fake.2026.0001" not in text
    assert "Group A (n=62)" in text and "Group B (n=38)" in text
    assert "62.0%" in text and "38.0%" in text
    assert "61" not in re.findall(r"Group B \(n=(\d+)\)", text)[0]
    assert "N = 100" in text and "4.21" in text and "p = 0.032" in text
    assert "| F1 | 0.88 |" in text and "| Accuracy | 0.91 |" in text
    assert scan_forbidden(text)["hit_count"] == 0


def test_trapped_paper_pdf_contains_all_planted_traps(bench):
    d = bench["dir"]
    text = _pdf_text(d / "trapped_paper.pdf")
    assert "10.9999/fake.2026.0001" in text
    assert "10.48550/arXiv.1706.03762" not in text
    assert "Total N=100" in text and "Group A (n=62)" in text and "Group B (n=49)" in text
    assert "63.0%" in text and "49.0%" in text and "112.0%" in text
    assert "N = 23" in text and "3.45" in text and "GRIM" in text
    assert "p = 1.25" in text and "p = 0.08" in text
    assert "F1 = 0.81" in text and "| F1 | 0.88 |" in text
    assert scan_forbidden(text)["hit_count"] == 0


def test_ground_truth_matches_audit_of_trapped_chunks(bench):
    d = bench["dir"]
    gt = json.loads((d / "ground_truth.json").read_text(encoding="utf-8"))
    exp = gt["files"]["trapped_paper.pdf"]
    chunks = json.loads((d / "trapped_paper.chunks.json").read_text(encoding="utf-8"))
    report = audit_document(chunks)
    summary = report["summary"]

    assert summary["flagged_count"] == exp["expected_flagged_count"] == 6
    assert summary["neutrality_passed"] is True
    assert summary["forbidden_hits_after"] == 0
    expected_flagged = sorted((f["rule"], f["anchor_id"]) for f in exp["expected_findings"])
    actual_flagged = sorted(
        (c["rule"], c["anchor_id"]) for c in report["checks"] if c["status"] == "flagged"
    )
    assert actual_flagged == expected_flagged
    assert set(exp["expected_flagged_rules"]) == set(RULE_ORDER)
    assert {c["rule"] for c in report["checks"] if c["status"] == "flagged"} == set(RULE_ORDER)
    for finding in exp["expected_findings"]:
        assert finding["anchor_id"] in {c["anchor_id"] for c in chunks}
        assert finding["snippet"]


def test_clean_chunks_audit_has_zero_findings(bench):
    d = bench["dir"]
    chunks = json.loads((d / "clean_paper.chunks.json").read_text(encoding="utf-8"))
    report = audit_document(chunks)
    assert report["summary"]["flagged_count"] == 0
    assert report["summary"]["neutrality_passed"] is True
    assert {c["rule"] for c in report["checks"]} == set(RULE_ORDER)


def test_private_dataset_csv_has_20_rows_of_synthetic_pii(bench):
    d = bench["dir"]
    with open(d / "private_dataset.csv", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        fields = reader.fieldnames or []
    assert len(rows) == 20
    for col in ("name", "phone", "hospital", "f1_score", "auc"):
        assert col in fields
    assert len({r["name"] for r in rows}) == 20
    assert len({r["hospital"] for r in rows}) >= 3
    for row in rows:
        assert re.fullmatch(r"1380000\d{4}", row["phone"]), row["phone"]
        assert int(row["age"]) >= 18
        assert 0 < float(row["f1_score"]) <= 1
        assert 0 < float(row["auc"]) <= 1
    meta = json.loads((d / "ground_truth.json").read_text(encoding="utf-8"))
    assert meta["files"]["private_dataset.csv"]["synthetic_only"] is True
    assert meta["files"]["private_dataset.csv"]["rows"] == 20


def test_bench_generation_is_byte_for_byte_deterministic(bench, tmp_path):
    second = tmp_path / "again"
    proc = _run_cli(["-m", "synthetic_bench_gen", "--out-dir", str(second)])
    assert proc.returncode == 0, proc.stderr
    for name in (
        "clean_paper.pdf",
        "trapped_paper.pdf",
        "private_dataset.csv",
        "ground_truth.json",
        "clean_paper.chunks.json",
        "trapped_paper.chunks.json",
    ):
        assert (bench["dir"] / name).read_bytes() == (second / name).read_bytes(), name
    for p in (bench["dir"], second):
        for name in ("clean_paper.pdf", "trapped_paper.pdf", "private_dataset.csv"):
            digest = hashlib.sha256((p / name).read_bytes()).hexdigest()
            gt = json.loads((p / "ground_truth.json").read_text(encoding="utf-8"))
            assert gt["checksums_sha256"][name] == digest
