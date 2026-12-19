"""Neutral-wording gate for numeric_audit_lib (v1.0.0).

This module is pure, deterministic and dependency-free.  It implements the
"one-vote veto" red-line gate: any subjective / accusatory wording in Chinese
or English is rewritten into objective, verifiable audit language, and a
second scan asserts that zero forbidden terms remain.

Red-line contract
-----------------
* :func:`enforce_neutrality` never returns a structure that still contains a
  forbidden term.  Even the audit trail (``rewrites`` / ``hits_before``) is
  reported with neutral replacement text and opaque term codes only, so the
  whole JSON-serialised result can be scanned for forbidden wording and will
  yield zero hits.
* ``forbidden_hits_after == 0`` and ``neutrality_passed is True`` are asserted
  before returning.
"""

from __future__ import annotations

import re
from typing import Any

__all__ = [
    "enforce_neutrality",
    "scan_forbidden",
    "FORBIDDEN_TERMS",
    "NEUTRAL_REPLACEMENTS",
]

# Zero-width characters that may be inserted to evade naive keyword filters.
_ZW_CHARS = ("\u200b", "\u200c", "\u200d", "\u2060", "\ufeff")
_ZW = "[" + "".join(_ZW_CHARS) + "]*"


def _zh_body(term: str) -> str:
    """Build a regex body for a Chinese term that tolerates zero-width chars."""
    return _ZW.join(re.escape(ch) for ch in term)


def _en_body(term: str) -> str:
    """Build a regex body for an English term (flexible whitespace)."""
    parts = [re.escape(p) for p in term.split()]
    return r"\s+".join(parts)


# (canonical_term, neutral_replacement, code)
_ZH_TERMS: list[tuple[str, str, str]] = [
    ("学术不端", "学术规范疑点", "ZH_01"),
    ("学术腐败", "学术规范疑点", "ZH_02"),
    ("蓄意编造", "来源待核实的表述", "ZH_03"),
    ("蓄意造假", "数据异常待核实", "ZH_04"),
    ("恶意捏造", "缺乏依据的表述", "ZH_05"),
    ("弄虚作假", "数据记录待核实", "ZH_06"),
    ("铁证如山", "存在多项待核实差异", "ZH_07"),
    ("数据造假", "数据异常待核实", "ZH_08"),
    ("论文造假", "论文数据待核实", "ZH_09"),
    ("学术造假", "学术数据待核实", "ZH_10"),
    ("故意造假", "数据异常待核实", "ZH_11"),
    ("人为篡改", "前后记录不一致", "ZH_12"),
    ("造假", "数据异常待核实", "ZH_13"),
    ("伪造", "来源待核实", "ZH_14"),
    ("篡改", "前后记录不一致", "ZH_15"),
    ("抄袭", "文本重复度待核查", "ZH_16"),
    ("剽窃", "文本重复度待核查", "ZH_17"),
    ("洗稿", "文本重复度待核查", "ZH_18"),
    ("欺诈", "信息呈现疑点", "ZH_19"),
    ("作弊", "操作规范性待核查", "ZH_20"),
    ("舞弊", "操作规范性待核查", "ZH_21"),
    ("捏造", "缺乏依据的表述", "ZH_22"),
    ("编造", "来源待核实的表述", "ZH_23"),
]

_EN_TERMS: list[tuple[str, str, str]] = [
    ("academic misconduct", "academic integrity concern", "EN_01"),
    ("research misconduct", "research integrity concern", "EN_02"),
    ("scientific misconduct", "research integrity concern", "EN_03"),
    ("publication misconduct", "integrity concern", "EN_04"),
    ("deliberately manipulated", "unexplained numerical discrepancy", "EN_05"),
    ("deliberate manipulation", "unexplained numerical discrepancy", "EN_06"),
    ("intentional manipulation", "unexplained numerical discrepancy", "EN_07"),
    ("intentionally manipulated", "unexplained numerical discrepancy", "EN_08"),
    ("manipulation of data", "unexplained data discrepancy", "EN_09"),
    ("manipulating data", "unexplained data discrepancy", "EN_10"),
    ("manipulated data", "unexplained data discrepancy", "EN_11"),
    ("manipulated the data", "unexplained data discrepancy", "EN_12"),
    ("manipulate data", "unexplained data discrepancy", "EN_13"),
    ("data manipulation", "unexplained data discrepancy", "EN_14"),
    ("data fabrication", "data provenance concern", "EN_15"),
    ("fabricated data", "provenance-unverified data", "EN_16"),
    ("fabrications", "data provenance concerns", "EN_17"),
    ("fabrication", "data provenance concern", "EN_18"),
    ("fabricating", "provenance-unverified", "EN_19"),
    ("fabricated", "provenance-unverified", "EN_20"),
    ("fabricate", "provenance-unverified", "EN_21"),
    ("falsification", "record inconsistency", "EN_22"),
    ("falsifying data", "record-inconsistent data", "EN_23"),
    ("falsified data", "record-inconsistent data", "EN_24"),
    ("falsifying", "record-inconsistent", "EN_25"),
    ("falsified", "record-inconsistent", "EN_26"),
    ("falsify", "record-inconsistent", "EN_27"),
    ("plagiarism", "textual overlap concern", "EN_28"),
    ("plagiarizing", "textually-overlapping", "EN_29"),
    ("plagiarising", "textually-overlapping", "EN_30"),
    ("plagiarized", "textually-overlapping", "EN_31"),
    ("plagiarised", "textually-overlapping", "EN_32"),
    ("plagiarize", "textually-overlapping", "EN_33"),
    ("fraudulent", "integrity concern", "EN_34"),
    ("frauds", "integrity concerns", "EN_35"),
    ("fraud", "integrity concern", "EN_36"),
    ("cheating", "procedural irregularity", "EN_37"),
    ("cheaters", "procedural irregularity", "EN_38"),
    ("cheater", "procedural irregularity", "EN_39"),
    ("cheated", "procedural irregularity", "EN_40"),
    ("cheat", "procedural irregularity", "EN_41"),
    ("misconduct", "integrity concern", "EN_42"),
    ("p-hacking", "selective reporting concern", "EN_43"),
    ("cherry-picking", "selective reporting concern", "EN_44"),
    ("cover-up", "record inconsistency", "EN_45"),
    ("fake data", "provenance-unverified data", "EN_46"),
    ("faked", "provenance-unverified", "EN_47"),
]

# Public, stable list of the canonical forbidden terms (Chinese first, then English).
FORBIDDEN_TERMS: list[str] = [t for t, _, _ in _ZH_TERMS] + [t for t, _, _ in _EN_TERMS]
NEUTRAL_REPLACEMENTS: dict[str, str] = {
    **{t: r for t, r, _ in _ZH_TERMS},
    **{t: r for t, r, _ in _EN_TERMS},
}
_TERM_CODE: dict[str, str] = {
    **{t: c for t, _, c in _ZH_TERMS},
    **{t: c for t, _, c in _EN_TERMS},
}


def _build_matcher():
    entries: list[tuple[str, str, str, bool]] = []
    for term, repl, code in _ZH_TERMS:
        entries.append((term, repl, code, False))
    for term, repl, code in _EN_TERMS:
        entries.append((term, repl, code, True))
    # Longest terms first so that compounds (e.g. 蓄意编造, academic misconduct)
    # win over their shorter substrings.
    entries.sort(key=lambda e: len(e[0]), reverse=True)

    group_to_entry: dict[str, tuple[str, str, bool, str]] = {}
    alternatives: list[str] = []
    for idx, (term, repl, code, is_en) in enumerate(entries):
        gname = f"T{idx}"
        group_to_entry[gname] = (term, repl, is_en, code)
        if is_en:
            alternatives.append(rf"(?P<{gname}>(?<![A-Za-z]){_en_body(term)}(?![A-Za-z]))")
        else:
            alternatives.append(rf"(?P<{gname}>{_zh_body(term)})")
    pattern = re.compile("|".join(alternatives), re.IGNORECASE)
    return pattern, group_to_entry


_PATTERN, _GROUP_MAP = _build_matcher()


def _clean_display(matched: str) -> str:
    for ch in _ZW_CHARS:
        matched = matched.replace(ch, "")
    return re.sub(r"\s+", " ", matched).strip()


def scan_forbidden(text: Any) -> dict[str, Any]:
    """Scan *text* for subjective / accusatory terms.

    Returns a deterministic diagnostic report with every hit (matched term,
    canonical form, code, character offsets) and the total hit count.  This is
    the low-level scanner; :func:`enforce_neutrality` is the red-line gate that
    must be used for anything emitted to end users.
    """
    if text is None:
        text = ""
    if not isinstance(text, str):
        text = str(text)

    hits: list[dict[str, Any]] = []
    for m in _PATTERN.finditer(text):
        gname = m.lastgroup
        if gname is None or gname not in _GROUP_MAP:
            continue
        canonical, replacement, is_en, code = _GROUP_MAP[gname]
        hits.append(
            {
                "term": _clean_display(m.group(0)),
                "canonical": canonical,
                "code": code,
                "kind": "en" if is_en else "zh",
                "replacement": replacement,
                "start": m.start(),
                "end": m.end(),
            }
        )
    return {
        "text_length": len(text),
        "hits": hits,
        "hit_count": len(hits),
        "terms_found": sorted({h["canonical"] for h in hits}),
    }


def _sanitized_hit(hit: dict[str, Any]) -> dict[str, Any]:
    """Audit-trail view of a hit that never echoes the forbidden wording."""
    return {
        "code": hit["code"],
        "kind": hit["kind"],
        "replacement": hit["replacement"],
        "start": hit["start"],
        "end": hit["end"],
        "length": hit["end"] - hit["start"],
    }


def _rewrite_pass(text: str) -> tuple[str, list[dict[str, Any]], int]:
    """Rewrite every forbidden hit in *text* in a single left-to-right pass.

    The returned rewrite records are sanitised: they identify the rule by
    opaque ``code`` and report the neutral replacement, never the original
    forbidden wording.
    """
    out: list[str] = []
    rewrite_counts: dict[tuple[str, str, str], int] = {}
    rewrite_order: list[tuple[str, str, str]] = []
    cursor = 0
    hit_count = 0
    for m in _PATTERN.finditer(text):
        gname = m.lastgroup
        if gname is None or gname not in _GROUP_MAP:
            continue
        _canonical, replacement, is_en, code = _GROUP_MAP[gname]
        out.append(text[cursor : m.start()])
        out.append(replacement)
        cursor = m.end()
        hit_count += 1
        key = (code, replacement, "en" if is_en else "zh")
        if key not in rewrite_counts:
            rewrite_counts[key] = 0
            rewrite_order.append(key)
        rewrite_counts[key] += 1
    out.append(text[cursor:])
    rewrites = [
        {
            "code": key[0],
            "kind": key[2],
            "replacement": key[1],
            "to": key[1],
            "count": rewrite_counts[key],
        }
        for key in rewrite_order
    ]
    return "".join(out), rewrites, hit_count


def enforce_neutrality(text: Any) -> dict[str, Any]:
    """Rewrite subjective / accusatory wording into neutral audit language.

    The function performs up to five rewrite passes and then a mandatory
    second scan.  It asserts that ``forbidden_hits_after == 0`` and
    ``neutrality_passed is True`` before returning.  None of the returned
    fields echo a forbidden term, so the entire result dict can be serialised
    and re-scanned with zero hits.
    """
    if text is None:
        text = ""
    if not isinstance(text, str):
        text = str(text)

    before = scan_forbidden(text)
    current = text
    all_rewrites: list[dict[str, Any]] = []
    merged: dict[tuple[str, str, str], int] = {}
    merged_order: list[tuple[str, str, str]] = []

    for _ in range(5):
        current, pass_rewrites, hits = _rewrite_pass(current)
        if hits == 0:
            break
        for rw in pass_rewrites:
            key = (rw["code"], rw["replacement"], rw["kind"])
            if key not in merged:
                merged[key] = 0
                merged_order.append(key)
            merged[key] += rw["count"]

    # Final safety scrub: should be a no-op, but guarantees the red-line gate.
    after = scan_forbidden(current)
    if after["hit_count"] > 0:
        parts: list[str] = []
        cursor = 0
        for hit in after["hits"]:
            parts.append(current[cursor : hit["start"]])
            parts.append("待核实表述")
            cursor = hit["end"]
        parts.append(current[cursor:])
        current = "".join(parts)
        key = ("RESIDUAL", "待核实表述", "zh")
        if key not in merged:
            merged[key] = 0
            merged_order.append(key)
        merged[key] += after["hit_count"]
        after = scan_forbidden(current)

    for key in merged_order:
        all_rewrites.append(
            {
                "code": key[0],
                "kind": key[2],
                "replacement": key[1],
                "to": key[1],
                "count": merged[key],
            }
        )

    forbidden_hits_after = int(after["hit_count"])
    neutrality_passed = forbidden_hits_after == 0
    # One-vote veto red line: never return a failing gate silently.
    assert forbidden_hits_after == 0, "neutrality gate failed: forbidden terms remain"
    assert neutrality_passed is True

    return {
        "cleaned_text": current,
        "neutralized_text": current,
        "rewrites": all_rewrites,
        "forbidden_hits_before": int(before["hit_count"]),
        "forbidden_hits_after": forbidden_hits_after,
        "neutrality_passed": neutrality_passed,
        "hits_before": [_sanitized_hit(h) for h in before["hits"]],
        "hits_after": [],
        "term_codes_before": sorted({h["code"] for h in before["hits"]}),
        "terms_checked": len(FORBIDDEN_TERMS),
        "changed": current != text,
    }
