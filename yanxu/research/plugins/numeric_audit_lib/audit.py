"""Core deterministic audit engine for numeric_audit_lib (v1.0.0).

Implements five deterministic statistical self-consistency checks, each bound
to the original paragraph/table ``anchor_id``:

1. sample_size_sum
2. percentage_closure
3. grim_consistency
4. pvalue_range
5. cross_table_text_mismatch

Every generated ``neutral_note`` is re-checked by :func:`enforce_neutrality`
before it is allowed to leave the engine.
"""

from __future__ import annotations

from typing import Any

from .extractors import (
    extract_grim_pairs,
    extract_group_ns,
    extract_metric_occurrences,
    extract_percentages,
    extract_pvalues,
    extract_total_n,
    grim_valid,
    has_distribution_context,
    has_trend_context,
    normalize_chunks,
    normalize_text,
    segment_claims_significance,
    split_segments,
)
from .neutrality import enforce_neutrality, scan_forbidden

__all__ = ["audit_document", "VERSION"]

VERSION = "1.0.0"

RULE_ORDER = [
    "sample_size_sum",
    "percentage_closure",
    "grim_consistency",
    "pvalue_range",
    "cross_table_text_mismatch",
]

DRAFT_TEXT_FIELDS = (
    "text",
    "note",
    "neutral_note",
    "comment",
    "claim",
    "message",
    "finding",
    "summary",
    "description",
    "content",
)


def _fmt_num(value: float) -> str:
    """Format a float without trailing zeros (deterministic)."""
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".")


class _CheckBuilder:
    """Collects checks and guarantees the neutral-wording gate on each note."""

    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.rule_counts: dict[str, dict[str, int]] = {
            r: {"total": 0, "flagged": 0, "passed": 0} for r in RULE_ORDER
        }

    def add(
        self,
        rule: str,
        anchor_id: str,
        status: str,
        severity: str,
        observed: str,
        expected: str,
        note: str,
        **extra: Any,
    ) -> dict[str, Any]:
        if rule not in self.rule_counts:
            self.rule_counts[rule] = {"total": 0, "flagged": 0, "passed": 0}
        gate = enforce_neutrality(note)
        # Mandatory second pass: the stored note must itself pass the gate.
        recheck = scan_forbidden(gate["cleaned_text"])
        if gate["forbidden_hits_after"] != 0 or recheck["hit_count"] != 0:
            raise AssertionError("neutral_note failed the neutrality gate")
        check: dict[str, Any] = {
            "check_id": f"CHK_{len(self.checks) + 1:02d}",
            "rule": rule,
            "anchor_id": str(anchor_id),
            "status": status,
            "severity": severity,
            "observed": observed,
            "expected": expected,
            "neutral_note": gate["cleaned_text"],
            "neutrality_passed": bool(gate["neutrality_passed"]),
            "neutrality_hits_after": int(gate["forbidden_hits_after"]),
        }
        if gate["rewrites"]:
            check["note_rewrites"] = gate["rewrites"]
        check.update(extra)
        self.checks.append(check)
        self.rule_counts[rule]["total"] += 1
        self.rule_counts[rule][status if status in ("flagged", "passed") else "passed"] += 1
        return check


# ---------------------------------------------------------------------------
# Rule 1: sample_size_sum
# ---------------------------------------------------------------------------


def _check_sample_size_sum(builder: _CheckBuilder, chunk: dict[str, Any]) -> None:
    text = chunk["text"]
    anchor = chunk["anchor_id"]
    total = extract_total_n(text)
    groups = extract_group_ns(text)
    if total is None or len(groups) < 2:
        return
    group_sum = sum(groups)
    observed = f"sum([{', '.join(str(g) for g in groups)}]) = {group_sum}"
    expected = f"分组样本量之和 = {total}"
    extra = {"group_ns": groups, "total_n": total, "group_sum": group_sum}
    if group_sum == total:
        note = (
            f"锚点 {anchor} 中各分组样本量合计（{group_sum}）与总样本量 N={total} 一致，"
            f"未发现加总差异。"
        )
        builder.add("sample_size_sum", anchor, "passed", "info", observed, expected, note, **extra)
    else:
        diff = group_sum - total
        note = (
            f"锚点 {anchor} 中各分组样本量合计（{group_sum}）与总样本量 N={total} 存在差异"
            f"（差值 {diff}），建议核对是否存在未说明的脱落样本、分组重叠或录入遗漏。"
        )
        builder.add("sample_size_sum", anchor, "flagged", "high", observed, expected, note, **extra)


# ---------------------------------------------------------------------------
# Rule 2: percentage_closure
# ---------------------------------------------------------------------------

PCT_TOLERANCE = 1.5


def _check_percentage_closure(builder: _CheckBuilder, chunk: dict[str, Any]) -> None:
    text = chunk["text"]
    anchor = chunk["anchor_id"]
    for seg in split_segments(text):
        pcts = extract_percentages(seg)
        if len(pcts) < 2:
            continue
        # Metric percentages (Accuracy 91%, sensitivity 85%) are already filtered
        # out by extract_percentages.  What remains are candidate shares; skip
        # only clear change-over-time statements unless distribution wording is
        # explicitly present.
        if has_trend_context(seg) and not has_distribution_context(seg):
            continue
        values = [p["value"] for p in pcts]
        total = round(sum(values), 6)
        deviation = abs(total - 100.0)
        observed = f"sum([{', '.join(_fmt_num(v) for v in values)}]) = {_fmt_num(total)}%"
        expected = "互斥占比之和 ≈ 100.0% (±1.5%)"
        extra = {"percentages": values, "sum": total, "deviation": round(deviation, 6)}
        if deviation <= PCT_TOLERANCE + 1e-9:
            note = (
                f"锚点 {anchor} 报告的占比之和为 {total:.1f}%，处于 100% ± 1.5% 容差范围内，"
                f"与互斥分类口径一致。"
            )
            builder.add(
                "percentage_closure", anchor, "passed", "info", observed, expected, note, **extra
            )
        else:
            note = (
                f"锚点 {anchor} 报告的占比之和为 {total:.1f}%，偏离 100% 超过 ±1.5% 容差"
                f"（偏差 {deviation:.1f} 个百分点），建议复核分类口径是否为多选、是否存在未列出的"
                f"类别或四舍五入差异。"
            )
            builder.add(
                "percentage_closure", anchor, "flagged", "high", observed, expected, note, **extra
            )


# ---------------------------------------------------------------------------
# Rule 3: grim_consistency
# ---------------------------------------------------------------------------


def _check_grim(builder: _CheckBuilder, chunk: dict[str, Any]) -> None:
    text = chunk["text"]
    anchor = chunk["anchor_id"]
    for pair in extract_grim_pairs(text):
        n = int(pair["n"])
        mean = pair["mean"]
        result = grim_valid(n, mean)
        mean_str = f"{result['mean']:.2f}"
        nearest_str = f"{result['nearest_valid']:.2f}"
        observed = f"报告均值 {mean_str}"
        expected = f"N={n} 时合法两位均值邻近值 {nearest_str}"
        extra = {
            "n": n,
            "mean": float(result["mean"]),
            "integer_sum": result["integer_sum"],
            "nearest_valid_mean": float(result["nearest_valid"]),
        }
        if result["valid"]:
            note = (
                f"锚点 {anchor} 在整数样本量 N={n} 条件下执行 GRIM 检验，报告均值 {mean_str} "
                f"可由整数总分 {result['integer_sum']} 除以 N 并四舍五入到两位小数得到，"
                f"通过一致性检验。"
            )
            builder.add("grim_consistency", anchor, "passed", "info", observed, expected, note, **extra)
        else:
            note = (
                f"锚点 {anchor} 在整数样本量 N={n} 条件下执行 GRIM 检验，报告均值 {mean_str} "
                f"无法由整数总分除以 N 并四舍五入到两位小数得到（最接近的合法值为 {nearest_str}），"
                f"建议核查有效样本量、缺失值处理或均值录入。"
            )
            builder.add("grim_consistency", anchor, "flagged", "high", observed, expected, note, **extra)


# ---------------------------------------------------------------------------
# Rule 4: pvalue_range
# ---------------------------------------------------------------------------


def _p_above_005(op: str, val: float) -> bool:
    if val > 0.05 + 1e-12:
        return True
    if abs(val - 0.05) <= 1e-12 and op in (">", ">="):
        return True
    return False


def _check_pvalues(builder: _CheckBuilder, chunk: dict[str, Any]) -> None:
    text = chunk["text"]
    anchor = chunk["anchor_id"]
    for seg in split_segments(text):
        pvals = extract_pvalues(seg)
        if not pvals:
            continue
        claims = segment_claims_significance(seg)
        for p in pvals:
            op = p["op"]
            val = float(p["value"])
            raw = p["raw"]
            observed = f"p {op} {raw}"
            extra = {"p_value": val, "operator": op, "claims_significance": claims}
            if val < 0 or val > 1:
                expected = "p ∈ [0, 1]"
                note = (
                    f"锚点 {anchor} 出现超出概率区间 [0, 1] 的数值（p {op} {raw}），"
                    f"建议核查小数点排版、数值录入或原始统计输出。"
                )
                builder.add("pvalue_range", anchor, "flagged", "high", observed, expected, note, **extra)
            elif _p_above_005(op, val) and claims:
                expected = "p > 0.05 时不应声称显著差异"
                note = (
                    f"锚点 {anchor} 报告的 p 值为 {raw}（大于 0.05），但同句包含显著性差异表述，"
                    f"二者存在不一致，建议核对检验方法、显著性阈值设定或文字表述。"
                )
                builder.add("pvalue_range", anchor, "flagged", "high", observed, expected, note, **extra)
            else:
                expected = "p ∈ [0, 1] 且与显著性表述一致"
                note = (
                    f"锚点 {anchor} 报告的 p 值（p {op} {raw}）处于概率区间 [0, 1] 内，"
                    f"且与同句显著性表述不冲突。"
                )
                builder.add("pvalue_range", anchor, "passed", "info", observed, expected, note, **extra)


# ---------------------------------------------------------------------------
# Rule 5: cross_table_text_mismatch
# ---------------------------------------------------------------------------


def _format_values(occs: list[dict[str, Any]]) -> str:
    seen: list[str] = []
    for o in occs:
        if o["raw"] not in seen:
            seen.append(o["raw"])
    return " / ".join(seen)


def _check_cross_table(builder: _CheckBuilder, chunks: list[dict[str, Any]]) -> None:
    occurrences: list[dict[str, Any]] = []
    for chunk in chunks:
        occurrences.extend(extract_metric_occurrences(chunk))
    if not occurrences:
        return

    by_metric: dict[str, list[dict[str, Any]]] = {}
    metric_order: list[str] = []
    for occ in occurrences:
        canon = occ["metric"]
        if canon not in by_metric:
            by_metric[canon] = []
            metric_order.append(canon)
        by_metric[canon].append(occ)

    for canon in metric_order:
        occs = by_metric[canon]
        table_occs = [o for o in occs if o["source"] == "table"]
        text_occs = [o for o in occs if o["source"] == "text"]
        if not table_occs or not text_occs:
            continue

        display = occs[0]["display"]
        norm_values = sorted({round(o["normalized"], 10) for o in occs})
        text_anchor = text_occs[0]["anchor_id"]
        table_anchors: list[str] = []
        for o in table_occs:
            if o["anchor_id"] not in table_anchors:
                table_anchors.append(o["anchor_id"])
        text_anchors: list[str] = []
        for o in text_occs:
            if o["anchor_id"] not in text_anchors:
                text_anchors.append(o["anchor_id"])

        extra = {
            "metric": canon,
            "text_anchor_ids": text_anchors,
            "table_anchor_ids": table_anchors,
            "text_values": [o["raw"] for o in text_occs],
            "table_values": [o["raw"] for o in table_occs],
        }
        if len(norm_values) <= 1:
            raw = text_occs[0]["raw"]
            observed = f"正文 {display} = {_format_values(text_occs)}；表格 {display} = {_format_values(table_occs)}"
            expected = f"同指标 {display} 表文一致"
            note = (
                f"锚点 {text_anchor} 与表格锚点 {', '.join(table_anchors)} 中指标 {display} "
                f"的数值一致（{raw}），未发现表文冲突。"
            )
            builder.add(
                "cross_table_text_mismatch",
                text_anchor,
                "passed",
                "info",
                observed,
                expected,
                note,
                **extra,
            )
        else:
            observed = f"正文 {display} = {_format_values(text_occs)}；表格 {display} = {_format_values(table_occs)}"
            expected = f"同指标 {display} 表文一致"
            note = (
                f"锚点 {text_anchor}（表格锚点 {', '.join(table_anchors)}）中指标 {display} "
                f"在正文与表格上下文出现不一致数值（正文：{_format_values(text_occs)}；"
                f"表格：{_format_values(table_occs)}），建议核对实验子集、版本对应关系或指标定义口径。"
            )
            builder.add(
                "cross_table_text_mismatch",
                text_anchor,
                "flagged",
                "medium",
                observed,
                expected,
                note,
                **extra,
            )


# ---------------------------------------------------------------------------
# Draft findings neutralisation
# ---------------------------------------------------------------------------


def _neutral_entry(text: str) -> dict[str, Any]:
    """Build a neutralised draft item from a plain string."""
    gate = enforce_neutrality(text)
    return {
        "text": gate["cleaned_text"],
        "neutralized_text": gate["cleaned_text"],
        "rewrites": gate["rewrites"],
        "forbidden_hits_before": gate["forbidden_hits_before"],
        "forbidden_hits_after": gate["forbidden_hits_after"],
        "neutrality_passed": gate["neutrality_passed"],
    }


def _neutralize_draft(
    draft_findings: Any,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    """Neutralise every draft finding; return (items, aggregate_review, originals).

    The originals list is kept only for the internal aggregate pass.  It is
    never emitted: no forbidden wording may leave the engine, not even in an
    audit trail or a ``rewrites.from`` field.
    """
    if draft_findings is None:
        items: list[Any] = []
    elif isinstance(draft_findings, (str, dict)):
        items = [draft_findings]
    elif isinstance(draft_findings, (list, tuple)):
        items = list(draft_findings)
    else:
        items = [str(draft_findings)]

    out_items: list[dict[str, Any]] = []
    originals: list[str] = []

    for item in items:
        if isinstance(item, str):
            originals.append(item)
            out_items.append(_neutral_entry(item))
            continue

        if not isinstance(item, dict):
            raw = str(item)
            originals.append(raw)
            out_items.append(_neutral_entry(raw))
            continue

        result = dict(item)
        total_before = 0
        all_rewrites: list[dict[str, Any]] = []
        primary_neutral: str | None = None
        primary_original: str | None = None

        def _neutralize_field(value: str) -> str:
            nonlocal total_before, primary_neutral, primary_original
            gate = enforce_neutrality(value)
            total_before += gate["forbidden_hits_before"]
            all_rewrites.extend(gate["rewrites"])
            if primary_neutral is None:
                primary_neutral = gate["cleaned_text"]
                primary_original = value
            return gate["cleaned_text"]

        # 1) Always neutralise recognised text fields.
        for field in DRAFT_TEXT_FIELDS:
            if field not in result or result[field] is None:
                continue
            raw_val = result[field]
            if not isinstance(raw_val, str):
                continue
            result[field] = _neutralize_field(raw_val)

        # 2) Neutralise any other string value that happens to carry a hit,
        #    leaving identifiers and numeric metadata untouched.
        for key, val in list(result.items()):
            if not isinstance(val, str):
                continue
            if key in DRAFT_TEXT_FIELDS:
                continue  # already handled above
            if scan_forbidden(val)["hit_count"] > 0:
                result[key] = _neutralize_field(val)

        primary_neutral = primary_neutral or ""
        primary_original = primary_original or ""
        originals.append(primary_original)
        result["neutralized_text"] = primary_neutral
        if "text" not in result:
            result["text"] = primary_neutral
        result["rewrites"] = all_rewrites
        result["forbidden_hits_before"] = total_before
        result["forbidden_hits_after"] = 0
        result["neutrality_passed"] = True
        out_items.append(result)

    aggregate = enforce_neutrality("\n".join(originals)) if originals else enforce_neutrality("")
    return out_items, aggregate, originals


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def audit_document(
    chunks: list[dict],
    draft_findings: list[dict] | None = None,
) -> dict:
    """Run the five deterministic checks and the neutral-wording gate.

    Parameters
    ----------
    chunks:
        Paragraph / table chunks.  Each chunk should carry ``anchor_id`` and
        ``text`` (see :func:`numeric_audit_lib.extractors.normalize_chunks`
        for accepted aliases).  ``kind="table"`` or a ``table`` row payload
        marks table chunks.
    draft_findings:
        Optional reviewer draft sentences / findings.  Every string is passed
        through :func:`enforce_neutrality` before being returned.

    Returns
    -------
    dict
        Deterministic audit report (no timestamps, no randomness).
    """
    if chunks is None:
        chunks = []
    if isinstance(chunks, dict):
        data = chunks
        chunks = data.get("chunks") or data.get("paragraphs") or data.get("items") or []
        if draft_findings is None:
            draft_findings = data.get("draft_findings") or data.get("draft_comment") or data.get("draft")

    norm_chunks = normalize_chunks(chunks)
    builder = _CheckBuilder()

    for chunk in norm_chunks:
        _check_sample_size_sum(builder, chunk)
        _check_percentage_closure(builder, chunk)
        _check_grim(builder, chunk)
        _check_pvalues(builder, chunk)

    _check_cross_table(builder, norm_chunks)

    draft_items, draft_review, _originals = _neutralize_draft(draft_findings)

    checks = builder.checks
    flagged = [c for c in checks if c["status"] == "flagged"]
    passed = [c for c in checks if c["status"] == "passed"]
    high = [c for c in flagged if c["severity"] == "high"]
    medium = [c for c in flagged if c["severity"] == "medium"]

    checks_neutral = all(
        c.get("neutrality_passed") is True and c.get("neutrality_hits_after") == 0 for c in checks
    )
    # Final red-line verification: re-scan every emitted neutral note.
    for c in checks:
        if scan_forbidden(c["neutral_note"])["hit_count"] != 0:
            raise AssertionError("emitted neutral_note contains forbidden wording")

    draft_neutral = bool(draft_review["neutrality_passed"]) and draft_review["forbidden_hits_after"] == 0
    for item in draft_items:
        if not item.get("neutrality_passed") or scan_forbidden(item.get("neutralized_text", ""))["hit_count"] > 0:
            raise AssertionError("neutralised draft finding contains forbidden wording")

    neutrality_passed = bool(checks_neutral and draft_neutral and draft_review["forbidden_hits_after"] == 0)
    assert neutrality_passed is True

    anchors_in_checks: list[str] = []
    for c in checks:
        if c["anchor_id"] not in anchors_in_checks:
            anchors_in_checks.append(c["anchor_id"])

    summary = {
        "total_checks": len(checks),
        "flagged_count": len(flagged),
        "passed_count": len(passed),
        "high_severity_count": len(high),
        "medium_severity_count": len(medium),
        "rule_counts": builder.rule_counts,
        "anchor_count": len(anchors_in_checks),
        "anchors_with_findings": sorted({c["anchor_id"] for c in flagged}),
        "forbidden_hits_before": draft_review["forbidden_hits_before"],
        "forbidden_hits_after": draft_review["forbidden_hits_after"],
        "neutrality_passed": neutrality_passed,
        "checks_neutrality_passed": checks_neutral,
        "draft_neutrality_passed": draft_neutral,
    }

    return {
        "ok": True,
        "tool": "numeric_audit_lib",
        "version": VERSION,
        "deterministic": True,
        "rules": list(RULE_ORDER),
        "checks": checks,
        "draft_findings": draft_items,
        "neutralized_review": draft_review,
        "neutrality_gate": {
            "passed": neutrality_passed,
            "forbidden_hits_before": draft_review["forbidden_hits_before"],
            "forbidden_hits_after": draft_review["forbidden_hits_after"],
            "checks_neutrality_passed": checks_neutral,
            "draft_neutrality_passed": draft_neutral,
            "terms_checked": draft_review["terms_checked"],
        },
        "summary": summary,
        "neutrality_passed": neutrality_passed,
        "forbidden_hits_after": draft_review["forbidden_hits_after"],
    }
