"""End-to-end API tests for audit_document + the neutrality gate."""

import json

from numeric_audit_lib import (
    RULE_ORDER,
    __version__,
    audit_document,
    enforce_neutrality,
    scan_forbidden,
)

TRAPPED_CHUNKS = [
    {"anchor_id": "D01_p1_c01", "kind": "text", "text": "Total N=100, Group A (n=62), Group B (n=49)."},
    {
        "anchor_id": "D01_p1_c02",
        "kind": "text",
        "text": "Group A accounted for 63.0% and Group B accounted for 49.0%, respectively.",
    },
    {
        "anchor_id": "D01_p1_c03",
        "kind": "text",
        "text": "For the secondary scale (N = 23), M = 3.45 (SD = 1.02).",
    },
    {"anchor_id": "D01_p1_c04", "kind": "text", "text": "The difference was significant (p = 1.25)."},
    {"anchor_id": "D01_p1_c05", "kind": "text", "text": "Another comparison was significant (p = 0.08)."},
    {
        "anchor_id": "D01_p1_c06",
        "kind": "text",
        "text": "The proposed model achieved F1 = 0.81 and Accuracy = 91.0% on the test set.",
    },
    {
        "anchor_id": "D01_p1_c07",
        "kind": "table",
        "text": "| Metric | Value |\n| F1 | 0.88 |\n| Accuracy | 0.91 |",
    },
]

CLEAN_CHUNKS = [
    {
        "anchor_id": "C_p1_c01",
        "text": "A total of 100 participants were enrolled. Group A (n=62) and Group B (n=38) completed all sessions.",
    },
    {
        "anchor_id": "C_p1_c02",
        "text": "Group A accounted for 62.0% and Group B accounted for 38.0%, respectively.",
    },
    {
        "anchor_id": "C_p1_c03",
        "text": "For the primary scale (N = 100), the mean score was 4.21 (SD = 0.58).",
    },
    {
        "anchor_id": "C_p1_c04",
        "text": "The intervention group showed a significant improvement over the control group (p = 0.032).",
    },
    {
        "anchor_id": "C_p1_c05",
        "text": "The proposed model achieved F1 = 0.88 and Accuracy = 91.0% on the test set.",
    },
    {
        "anchor_id": "C_p1_c06",
        "kind": "table",
        "text": "| Metric | Value |\n| F1 | 0.88 |\n| Accuracy | 0.91 |",
    },
]


def test_version_is_1_0_0():
    assert __version__ == "1.0.0"


def test_trapped_document_flags_all_five_rule_classes():
    report = audit_document(TRAPPED_CHUNKS)
    assert report["ok"] is True
    assert report["tool"] == "numeric_audit_lib"
    assert report["version"] == "1.0.0"
    assert report["rules"] == RULE_ORDER
    flagged_rules = {c["rule"] for c in report["checks"] if c["status"] == "flagged"}
    assert flagged_rules == set(RULE_ORDER)
    summary = report["summary"]
    assert summary["flagged_count"] == 6  # pvalue_range appears twice
    assert summary["high_severity_count"] == 5
    assert summary["medium_severity_count"] == 1
    assert summary["total_checks"] == 7
    assert summary["rule_counts"]["pvalue_range"]["flagged"] == 2
    assert summary["rule_counts"]["cross_table_text_mismatch"]["flagged"] == 1
    assert summary["rule_counts"]["cross_table_text_mismatch"]["passed"] == 1


def test_every_check_is_bound_to_an_original_anchor():
    anchors = {c["anchor_id"] for c in TRAPPED_CHUNKS}
    report = audit_document(TRAPPED_CHUNKS)
    for check in report["checks"]:
        assert check["anchor_id"] in anchors
    assert report["summary"]["anchors_with_findings"] == [
        "D01_p1_c01",
        "D01_p1_c02",
        "D01_p1_c03",
        "D01_p1_c04",
        "D01_p1_c05",
        "D01_p1_c06",
    ]


def test_every_neutral_note_passes_enforce_neutrality_independently():
    report = audit_document(TRAPPED_CHUNKS)
    for check in report["checks"]:
        assert check["neutrality_passed"] is True
        assert check["neutrality_hits_after"] == 0
        gate = enforce_neutrality(check["neutral_note"])
        assert gate["forbidden_hits_after"] == 0
        assert gate["neutrality_passed"] is True
        assert scan_forbidden(check["neutral_note"])["hit_count"] == 0


def test_clean_document_has_zero_findings_and_all_passed():
    report = audit_document(CLEAN_CHUNKS)
    summary = report["summary"]
    assert summary["flagged_count"] == 0
    assert summary["total_checks"] == 6
    assert summary["passed_count"] == 6
    assert summary["neutrality_passed"] is True
    assert all(c["status"] == "passed" for c in report["checks"])


def test_draft_findings_string_and_dict_are_neutralized():
    draft = [
        "该论文存在明显造假与学术不端嫌疑，p值与样本量涉嫌篡改和伪造。",
        {
            "anchor_id": "D01_p1_c01",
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
        assert scan_forbidden(item["text"])["hit_count"] == 0
    assert report["draft_findings"][1]["anchor_id"] == "D01_p1_c01"
    assert report["draft_findings"][1]["severity"] == "high"
    assert report["neutralized_review"]["forbidden_hits_after"] == 0
    assert report["neutralized_review"]["neutrality_passed"] is True
    assert report["neutralized_review"]["forbidden_hits_before"] >= 7
    assert report["summary"]["forbidden_hits_after"] == 0
    assert report["summary"]["neutrality_passed"] is True
    assert report["forbidden_hits_after"] == 0
    assert report["neutrality_passed"] is True
    assert report["neutrality_gate"]["passed"] is True
    assert scan_forbidden(report["neutralized_review"]["cleaned_text"])["hit_count"] == 0


def test_entire_audit_report_contains_zero_forbidden_terms():
    from numeric_audit_lib import FORBIDDEN_TERMS

    draft = [
        "该论文存在明显造假与学术不端嫌疑，p值与样本量涉嫌篡改和伪造。",
        {
            "anchor_id": "D01_p1_c01",
            "note": "This looks like fabrication and deliberate manipulation, i.e. academic misconduct.",
            "severity": "high",
        },
    ]
    report = audit_document(TRAPPED_CHUNKS, draft_findings=draft)
    dumped = json.dumps(report, ensure_ascii=False).lower()
    for term in FORBIDDEN_TERMS:
        assert term.lower() not in dumped, term
    assert report["forbidden_hits_after"] == 0
    assert report["neutrality_passed"] is True


def test_draft_finding_dict_with_text_field_is_rewritten_in_place():
    draft = [{"text": "数据造假 and plagiarism", "id": "F1"}]
    report = audit_document([], draft_findings=draft)
    item = report["draft_findings"][0]
    assert item["id"] == "F1"
    assert "造假" not in item["text"]
    assert "plagiarism" not in item["text"].lower()
    assert item["neutralized_text"] == item["text"]


def test_deterministic_output_is_json_serializable_and_has_no_timing_fields():
    first = audit_document(TRAPPED_CHUNKS, draft_findings=["存在造假"])
    second = audit_document(TRAPPED_CHUNKS, draft_findings=["存在造假"])
    assert first == second
    dumped = json.dumps(first, ensure_ascii=False, sort_keys=True)
    assert dumped == json.dumps(second, ensure_ascii=False, sort_keys=True)
    assert "elapsed_ms" not in dumped
    assert "timestamp" not in dumped


def test_empty_chunks_are_safe():
    report = audit_document([])
    assert report["ok"] is True
    assert report["summary"]["total_checks"] == 0
    assert report["summary"]["flagged_count"] == 0
    assert report["summary"]["neutrality_passed"] is True
    assert report["checks"] == []
    assert report["draft_findings"] == []


def test_dict_input_with_chunks_and_draft_comment():
    payload = {
        "chunks": TRAPPED_CHUNKS,
        "draft_comment": "该论文存在明显造假与学术不端嫌疑。",
    }
    report = audit_document(payload)
    assert report["summary"]["flagged_count"] == 6
    assert report["summary"]["forbidden_hits_before"] >= 2
    assert report["summary"]["forbidden_hits_after"] == 0


def test_check_ids_are_sequential():
    report = audit_document(TRAPPED_CHUNKS)
    ids = [c["check_id"] for c in report["checks"]]
    assert ids == [f"CHK_{i:02d}" for i in range(1, len(ids) + 1)]


def test_chunk_alias_fields_are_supported():
    chunks = [
        {"id": "X1", "content": "Total N=100, Group A (n=62), Group B (n=49)."},
        {"chunk_id": "X2", "paragraph": "N = 23, mean = 3.45"},
    ]
    report = audit_document(chunks)
    anchors = {c["anchor_id"] for c in report["checks"]}
    assert "X1" in anchors
    assert "X2" in anchors


def test_string_chunks_and_missing_anchor_get_fallback_anchor():
    report = audit_document(["The difference was significant (p = 1.25)."])
    assert report["summary"]["flagged_count"] == 1
    assert report["checks"][0]["anchor_id"] == "chunk_01"
