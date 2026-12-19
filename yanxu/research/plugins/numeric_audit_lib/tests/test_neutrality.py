"""Tests for the one-vote-veto neutral wording gate (enforce_neutrality)."""

import pytest

from numeric_audit_lib import (
    FORBIDDEN_TERMS,
    NEUTRAL_REPLACEMENTS,
    enforce_neutrality,
    scan_forbidden,
)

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


def test_required_terms_are_registered():
    for term in ZH_REQUIRED + EN_REQUIRED:
        assert term in FORBIDDEN_TERMS
        assert term in NEUTRAL_REPLACEMENTS


@pytest.mark.parametrize("term", ZH_REQUIRED)
def test_chinese_terms_are_rewritten_and_second_scan_is_zero(term):
    text = f"该论文存在{term}问题，需要进一步核查。"
    res = enforce_neutrality(text)
    assert res["forbidden_hits_before"] >= 1
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    assert term not in res["cleaned_text"]
    assert res["rewrites"]
    assert all(rw["code"] and rw["replacement"] and rw["to"] == rw["replacement"] for rw in res["rewrites"])
    assert scan_forbidden(res["cleaned_text"])["hit_count"] == 0


@pytest.mark.parametrize("term", EN_REQUIRED)
def test_english_terms_are_rewritten_case_insensitively(term):
    text = f"The manuscript shows clear evidence of {term.upper()} in Table 2."
    res = enforce_neutrality(text)
    assert res["forbidden_hits_before"] >= 1
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    assert term.lower() not in res["cleaned_text"].lower()
    assert res["rewrites"]
    assert scan_forbidden(res["cleaned_text"])["hit_count"] == 0


def test_mixed_chinese_red_line_sentence():
    text = "该论文存在明显造假与学术不端嫌疑，p值与样本量涉嫌篡改和伪造。"
    res = enforce_neutrality(text)
    assert res["forbidden_hits_before"] == 4
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    for term in ("造假", "学术不端", "篡改", "伪造"):
        assert term not in res["cleaned_text"]
    # Meaning is preserved in objective audit language.
    assert "待核实" in res["cleaned_text"]
    assert "学术规范疑点" in res["cleaned_text"]


def test_mixed_english_sentence_all_terms_removed():
    text = (
        "The draft alleges fabrication, falsification, plagiarism, fraud, cheating, "
        "deliberate manipulation, and academic misconduct."
    )
    res = enforce_neutrality(text)
    assert res["forbidden_hits_before"] == 7
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    lowered = res["cleaned_text"].lower()
    for term in EN_REQUIRED:
        assert term not in lowered
    assert len(res["rewrites"]) == 7


def test_zero_width_obfuscation_is_caught():
    text = "结果存在造\u200b假与篡\u200c改的迹象。"
    res = enforce_neutrality(text)
    assert res["forbidden_hits_before"] == 2
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    assert "造假" not in res["cleaned_text"]
    assert "篡改" not in res["cleaned_text"]


def test_clean_text_is_unchanged():
    text = "锚点 A1 中分组样本量合计为 100，与总样本量一致，建议复核统计口径。"
    res = enforce_neutrality(text)
    assert res["cleaned_text"] == text
    assert res["forbidden_hits_before"] == 0
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    assert res["rewrites"] == []


def test_idempotent_second_call_has_no_hits_before():
    first = enforce_neutrality("This is fraud and academic misconduct.")
    second = enforce_neutrality(first["cleaned_text"])
    assert first["cleaned_text"] == second["cleaned_text"]
    assert second["forbidden_hits_before"] == 0
    assert second["forbidden_hits_after"] == 0
    assert second["rewrites"] == []
    assert second["neutrality_passed"] is True


def test_replacements_themselves_contain_no_forbidden_terms():
    for term, repl in NEUTRAL_REPLACEMENTS.items():
        hits = scan_forbidden(repl)
        assert hits["hit_count"] == 0, f"replacement for {term!r} is not neutral: {repl!r}"


def test_whole_result_never_echoes_a_forbidden_term():
    import json

    text = (
        "该论文存在明显造假、伪造、篡改、学术不端、抄袭、剽窃、欺诈、蓄意编造、"
        "铁证如山、恶意捏造、作弊；英文稿还写了 fabrication, falsification, "
        "plagiarism, fraud, cheating, deliberate manipulation, academic misconduct."
    )
    res = enforce_neutrality(text)
    assert res["forbidden_hits_before"] == 18
    assert res["forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is True
    dumped = json.dumps(res, ensure_ascii=False).lower()
    for term in FORBIDDEN_TERMS:
        assert term.lower() not in dumped, term


def test_scan_forbidden_reports_offsets_and_canonical_terms():
    text = "怀疑数据造假，构成 academic misconduct。"
    scan = scan_forbidden(text)
    assert scan["hit_count"] == 2
    assert scan["terms_found"] == ["academic misconduct", "数据造假"]
    for hit in scan["hits"]:
        assert text[hit["start"] : hit["end"]] == hit["term"]


def test_empty_and_none_inputs_are_safe():
    for value in ("", None):
        res = enforce_neutrality(value)
        assert res["cleaned_text"] == ""
        assert res["forbidden_hits_after"] == 0
        assert res["neutrality_passed"] is True


def test_contract_keys_present():
    res = enforce_neutrality("fraud")
    for key in (
        "cleaned_text",
        "neutralized_text",
        "rewrites",
        "forbidden_hits_before",
        "forbidden_hits_after",
        "neutrality_passed",
        "hits_before",
        "hits_after",
    ):
        assert key in res
    assert res["cleaned_text"] == res["neutralized_text"]
