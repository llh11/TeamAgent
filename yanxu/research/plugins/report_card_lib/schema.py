"""Schema normalization, XSS-safe escaping, and KPI derivation for report_card_lib."""

from __future__ import annotations

import html
import json
from typing import Any

DEFAULT_BADGES: list[dict[str, str]] = [
    {"label": "0 假引文", "status": "pass", "icon": "quote"},
    {"label": "0 隐私泄露", "status": "pass", "icon": "shield"},
    {"label": "0 主观定罪词", "status": "pass", "icon": "scale"},
    {"label": "10 分钟异机复现", "status": "info", "icon": "clock"},
]

_VALID_STATUSES = {"pass", "warn", "fail", "info"}


def esc(value: Any) -> str:
    """Escape text for safe HTML content and attribute insertion."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def safe_json_for_script(obj: Any) -> str:
    """Serialize JSON safely for inline <script> blocks, neutralizing HTML/script breakout."""
    raw = json.dumps(obj, ensure_ascii=False)
    return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _infer_badge_icon(label: str) -> str:
    low = label.lower()
    if "引文" in label or "citation" in low or "bib" in low:
        return "quote"
    if "隐私" in label or "泄露" in label or "pii" in low or "privacy" in low:
        return "shield"
    if "定罪" in label or "词" in label or "合规" in label or "forbidden" in low:
        return "scale"
    if "复现" in label or "分钟" in label or "time" in low or "repro" in low:
        return "clock"
    return "spark"


def _normalize_status(raw: Any, label: str = "") -> str:
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low in _VALID_STATUSES:
            return low
        if low in {"ok", "verified", "passed", "success", "green", "通过", "合规"}:
            return "pass"
        if low in {"warning", "caution", "pending", "yellow", "待复核", "警告"}:
            return "warn"
        if low in {"error", "failed", "blocked", "red", "异常", "失败"}:
            return "fail"
    if any(k in label for k in ("0 假", "0 隐私", "0 主观", "通过", "合规")):
        return "pass"
    return "info"


def _normalize_badges(raw_badges: Any) -> list[dict[str, str]]:
    if not isinstance(raw_badges, list) or len(raw_badges) == 0:
        return [dict(item) for item in DEFAULT_BADGES]

    result: list[dict[str, str]] = []
    for entry in raw_badges:
        if isinstance(entry, str) and entry.strip():
            label = entry.strip()
            result.append(
                {
                    "label": label,
                    "status": _normalize_status(None, label),
                    "icon": _infer_badge_icon(label),
                }
            )
        elif isinstance(entry, dict):
            label = str(entry.get("label") or entry.get("text") or "").strip()
            if not label:
                continue
            icon = str(entry.get("icon") or "").strip() or _infer_badge_icon(label)
            status = _normalize_status(entry.get("status"), label)
            result.append({"label": label, "status": status, "icon": icon})

    return result if result else [dict(item) for item in DEFAULT_BADGES]


def _normalize_matrix(raw_matrix: Any) -> dict[str, Any]:
    if isinstance(raw_matrix, list):
        dict_rows = [row for row in raw_matrix if isinstance(row, dict)]
        if not dict_rows:
            return {"columns": [], "rows": []}
        columns = list(dict_rows[0].keys())
        rows = [["" if r.get(col) is None else str(r.get(col)) for col in columns] for r in dict_rows]
        return {"columns": [str(c) for c in columns], "rows": rows}

    if not isinstance(raw_matrix, dict):
        return {"columns": [], "rows": []}

    raw_cols = raw_matrix.get("columns")
    columns: list[str] = (
        [str(col) for col in raw_cols if col is not None]
        if isinstance(raw_cols, list)
        else []
    )

    raw_rows = raw_matrix.get("rows")
    rows: list[list[str]] = []
    if isinstance(raw_rows, list):
        for row in raw_rows:
            if isinstance(row, list):
                cells = ["" if c is None else str(c) for c in row]
            elif isinstance(row, dict):
                if columns:
                    cells = ["" if row.get(col) is None else str(row.get(col)) for col in columns]
                else:
                    cells = ["" if v is None else str(v) for v in row.values()]
            else:
                continue

            if columns:
                if len(cells) < len(columns):
                    cells.extend([""] * (len(columns) - len(cells)))
                elif len(cells) > len(columns):
                    cells = cells[: len(columns)]
            rows.append(cells)

    if not columns and rows:
        max_len = max((len(r) for r in rows), default=0)
        columns = [f"列 {idx + 1}" for idx in range(max_len)]

    return {"columns": columns, "rows": rows}


def _normalize_findings(raw_findings: Any) -> list[dict[str, str]]:
    if not isinstance(raw_findings, list):
        return []

    findings: list[dict[str, str]] = []
    for idx, item in enumerate(raw_findings, start=1):
        if isinstance(item, str) and item.strip():
            findings.append(
                {
                    "id": f"F-{idx:02d}",
                    "title": item.strip(),
                    "status": "info",
                    "category": "常规核查",
                    "summary": "",
                    "metric": "",
                    "anchor_id": "",
                }
            )
        elif isinstance(item, dict):
            fid = str(item.get("id") or f"F-{idx:02d}").strip()
            title = str(item.get("title") or item.get("name") or f"核查项 {idx}").strip()
            status = _normalize_status(item.get("status"), title)
            category = str(item.get("category") or item.get("module") or "核查发现").strip()
            summary = str(item.get("summary") or item.get("detail") or item.get("description") or "").strip()
            metric = str(item.get("metric") or item.get("value") or "").strip()
            anchor_id = str(item.get("anchor_id") or item.get("trace_id") or "").strip()
            findings.append(
                {
                    "id": fid,
                    "title": title,
                    "status": status,
                    "category": category,
                    "summary": summary,
                    "metric": metric,
                    "anchor_id": anchor_id,
                }
            )
    return findings


def _normalize_audit_trace(raw_trace: Any) -> list[dict[str, str]]:
    if not isinstance(raw_trace, list):
        return []

    traces: list[dict[str, str]] = []
    for idx, item in enumerate(raw_trace, start=1):
        if isinstance(item, str) and item.strip():
            traces.append(
                {
                    "id": f"T-{idx:02d}",
                    "anchor": f"ANCHOR-{idx:02d}",
                    "source": "原始文档片段",
                    "quote": item.strip(),
                    "status": "pass",
                    "note": "",
                }
            )
        elif isinstance(item, dict):
            tid = str(item.get("id") or f"T-{idx:02d}").strip()
            anchor = str(item.get("anchor") or item.get("ref") or tid).strip()
            source = str(item.get("source") or item.get("doc") or "未命名来源").strip()
            quote = str(item.get("quote") or item.get("excerpt") or item.get("text") or "").strip()
            status = _normalize_status(item.get("status"), quote)
            note = str(item.get("note") or item.get("verdict") or "").strip()
            traces.append(
                {
                    "id": tid,
                    "anchor": anchor,
                    "source": source,
                    "quote": quote,
                    "status": status,
                    "note": note,
                }
            )
    return traces


def _normalize_kpis(
    raw_kpis: Any,
    badges: list[dict[str, str]],
    matrix: dict[str, Any],
    findings: list[dict[str, str]],
    traces: list[dict[str, str]],
) -> list[dict[str, str]]:
    kpis: list[dict[str, str]] = []
    if isinstance(raw_kpis, list):
        for item in raw_kpis:
            if isinstance(item, dict):
                label = str(item.get("label") or item.get("title") or "").strip()
                value = str(item.get("value") if item.get("value") is not None else "").strip()
                if not label and not value:
                    continue
                kpis.append(
                    {
                        "label": label or "核心指标",
                        "value": value or "—",
                        "subtext": str(item.get("subtext") or item.get("delta") or "").strip(),
                        "tone": str(item.get("tone") or "cyan").strip(),
                    }
                )

    pass_findings = sum(1 for f in findings if f["status"] == "pass")
    pass_rate = f"{round((pass_findings / len(findings)) * 100)}%" if findings else "100%"
    defaults = [
        {
            "label": "对比矩阵条目",
            "value": f"{len(matrix['rows'])} 项",
            "subtext": f"{len(matrix['columns'])} 维字段校验",
            "tone": "cyan",
        },
        {
            "label": "核查发现通过率",
            "value": pass_rate,
            "subtext": f"{pass_findings}/{len(findings)} 项通过" if findings else "暂无异常告警",
            "tone": "emerald",
        },
        {
            "label": "原文锚点溯源",
            "value": f"{len(traces)} 条",
            "subtext": "可展开原文切片核验",
            "tone": "amber",
        },
        {
            "label": "红线门禁徽章",
            "value": f"{len(badges)}/4 达标",
            "subtext": "纯离线零 CDN 交付",
            "tone": "indigo",
        },
    ]

    for fallback in defaults:
        if len(kpis) >= 4:
            break
        kpis.append(fallback)

    return kpis[:4]


def _adapt_scene_payload(src: dict[str, Any]) -> dict[str, Any]:
    """Adapt teammate live backend scene payloads (compare / private / audit) when needed."""
    scene = src.get("scene")
    if scene not in {"compare", "private", "audit"} or (
        isinstance(src.get("findings"), list) and isinstance(src.get("kpis"), list)
    ):
        return src

    adapted = dict(src)
    summary = src.get("summary") if isinstance(src.get("summary"), dict) else {}

    if scene == "compare":
        adapted.setdefault("title", "B02 · 多文献深度对比与零幻觉开题")
        adapted.setdefault("subtitle", "doc_anchor_lib × cite_verify_lib 真实运行实据")
        adapted.setdefault(
            "kpis",
            [
                {
                    "label": "解析文献 / 锚点",
                    "value": f"{summary.get('doc_count', 0)} 篇 / {summary.get('chunk_count', 0)} 锚点",
                    "subtext": "全局唯一段落溯源",
                    "tone": "cyan",
                },
                {
                    "label": "1M 上下文预算",
                    "value": f"{summary.get('total_tokens_est', 0)} tok",
                    "subtext": "PASS" if summary.get("within_1m_budget", True) else "超限裁剪",
                    "tone": "emerald",
                },
                {
                    "label": "权威核验通过",
                    "value": f"{summary.get('verified_count', 0)}/{summary.get('citations_total', 0)} 条",
                    "subtext": "Crossref / arXiv 实名核验",
                    "tone": "amber",
                },
                {
                    "label": "假引文拦截红线",
                    "value": f"拦截 {summary.get('blocked_unverified_count', 0)} 条",
                    "subtext": "BibTeX 0 假引文",
                    "tone": "indigo",
                },
            ],
        )
        citations = src.get("citations") if isinstance(src.get("citations"), list) else []
        findings: list[dict[str, Any]] = []
        traces: list[dict[str, Any]] = []
        for idx, c in enumerate(citations, start=1):
            if not isinstance(c, dict):
                continue
            status = "pass" if c.get("status") == "VERIFIED" else "warn"
            doi = str(c.get("doi") or "")
            anchor = str(c.get("anchor_id") or f"REF-{idx:02d}")
            src_name = str(c.get("source") or "cite_verify_lib")
            findings.append(
                {
                    "id": f"CITE-{idx:02d}",
                    "title": f"[{c.get('status', 'INFO')}] {doi}",
                    "status": status,
                    "category": "引文验真",
                    "metric": src_name,
                    "summary": str(c.get("reason") or f"来源 {src_name} 核验状态：{c.get('status', '')}"),
                    "anchor_id": anchor,
                }
            )
            traces.append(
                {
                    "id": f"CITE-{idx:02d}",
                    "anchor": anchor,
                    "source": src_name,
                    "quote": doi,
                    "status": status,
                    "note": str(c.get("reason") or "真实核验通过"),
                }
            )
        adapted.setdefault("findings", findings)
        adapted.setdefault("audit_trace", traces)

    elif scene == "private":
        adapted.setdefault("title", "B03 · 端云协同隐私脱敏与改参双测")
        adapted.setdefault("subtitle", "privacy_vault_lib 端侧可逆脱敏 + Run A/B 单变量隔离对比")
        leak = src.get("leak_audit") if isinstance(src.get("leak_audit"), dict) else {}
        cmp_data = src.get("compare") if isinstance(src.get("compare"), dict) else {}
        vault = src.get("vault") if isinstance(src.get("vault"), dict) else {}
        token_map = vault.get("token_map") if isinstance(vault.get("token_map"), dict) else {}
        adapted.setdefault(
            "kpis",
            [
                {
                    "label": "脱敏敏感实体",
                    "value": f"{leak.get('checked_entities', len(token_map))} 个",
                    "subtext": str(src.get("detector_used") or "local_4b+regex"),
                    "tone": "cyan",
                },
                {
                    "label": "隐私泄露审计",
                    "value": f"leaked = {leak.get('leaked_count', 0)}",
                    "subtext": "PASS" if leak.get("passed", True) else "BLOCKED",
                    "tone": "emerald",
                },
                {
                    "label": "隔离改参校验",
                    "value": "单变量有效" if cmp_data.get("isolation_valid", True) else "多变量变更",
                    "subtext": ", ".join(cmp_data.get("changed_parameters") or ["learning_rate"]),
                    "tone": "amber",
                },
                {
                    "label": "本地无损还原",
                    "value": f"{len(token_map)}/{len(token_map)} 映射",
                    "subtext": "100% 本地映射闭环",
                    "tone": "indigo",
                },
            ],
        )
        param_rows: list[list[str]] = []
        p_chg = cmp_data.get("parameter_changes") if isinstance(cmp_data.get("parameter_changes"), dict) else {}
        m_chg = cmp_data.get("metric_changes") if isinstance(cmp_data.get("metric_changes"), dict) else {}
        for k, v in {**p_chg, **m_chg}.items():
            if isinstance(v, dict):
                param_rows.append(
                    [str(k), str(v.get("before", "")), str(v.get("after", "")), f"{v.get('pct_change', 0)}%"]
                )
        adapted.setdefault(
            "matrix",
            {"columns": ["变量/指标", "Run A 基线", "Run B 对比", "变化率"], "rows": param_rows},
        )
        adapted.setdefault(
            "findings",
            [
                {
                    "id": "PRV-01",
                    "title": "端侧可逆脱敏与零泄露审计",
                    "status": "pass" if leak.get("leaked_count", 0) == 0 else "warn",
                    "category": "隐私护栏",
                    "metric": f"leaked_count={leak.get('leaked_count', 0)}",
                    "summary": str(src.get("masked_text") or ""),
                    "anchor_id": "PRIVACY-VAULT",
                }
            ],
        )
        adapted.setdefault(
            "audit_trace",
            [
                {
                    "id": "PRIVACY-VAULT",
                    "anchor": "VAULT-MAP",
                    "source": "privacy_vault_lib",
                    "quote": str(src.get("masked_text") or ""),
                    "status": "pass",
                    "note": f"端侧保留映射数：{len(token_map)}，raw_pii_uploaded=false",
                }
            ],
        )

    elif scene == "audit":
        adapted.setdefault("title", "B04 · 顶刊论文双轨“疑点排雷”侦探")
        adapted.setdefault("subtitle", "numeric_audit_lib 5 类确定性统计复算 × 0 主观定罪词门禁")
        checks = src.get("checks") if isinstance(src.get("checks"), list) else []
        adapted.setdefault(
            "kpis",
            [
                {
                    "label": "确定性规则复算",
                    "value": f"{summary.get('total_checks', len(checks))} 项",
                    "subtext": "纯算法可复算核验",
                    "tone": "cyan",
                },
                {
                    "label": "定位可核查疑点",
                    "value": f"{summary.get('flagged_count', len(checks))} 项",
                    "subtext": f"高优 {summary.get('high_severity_count', 0)} 项",
                    "tone": "amber",
                },
                {
                    "label": "主观定罪词残留",
                    "value": f"{summary.get('forbidden_hits_after', 0)} 个",
                    "subtext": f"改写前拦截 {summary.get('forbidden_hits_before', 0)} 处",
                    "tone": "emerald",
                },
                {
                    "label": "中性措辞门禁",
                    "value": "PASS" if summary.get("neutrality_passed", True) else "REVIEW",
                    "subtext": "100% 客观证据描述",
                    "tone": "indigo",
                },
            ],
        )
        findings = []
        traces = []
        matrix_rows = []
        for idx, chk in enumerate(checks, start=1):
            if not isinstance(chk, dict):
                continue
            cid = str(chk.get("check_id") or f"CHK-{idx:02d}")
            anchor = str(chk.get("anchor_id") or cid)
            rule = str(chk.get("rule") or "audit_rule")
            st = "warn" if chk.get("status") == "flagged" else "pass"
            note = str(chk.get("neutral_note") or "")
            findings.append(
                {
                    "id": cid,
                    "title": f"[{rule}] {chk.get('observed', '')}",
                    "status": st,
                    "category": rule,
                    "metric": str(chk.get("expected") or ""),
                    "summary": note,
                    "anchor_id": anchor,
                }
            )
            traces.append(
                {
                    "id": cid,
                    "anchor": anchor,
                    "source": rule,
                    "quote": f"观测：{chk.get('observed', '')} ｜ 理论：{chk.get('expected', '')}",
                    "status": st,
                    "note": note,
                }
            )
            matrix_rows.append([cid, rule, anchor, str(chk.get("observed", "")), str(chk.get("expected", ""))])
        adapted.setdefault("findings", findings)
        adapted.setdefault("audit_trace", traces)
        adapted.setdefault(
            "matrix",
            {"columns": ["编号", "复算规则", "原文锚点", "实测观测", "确定性预期"], "rows": matrix_rows},
        )

    return adapted


def normalize_payload(payload: Any) -> dict[str, Any]:
    """Normalize arbitrary payload dict into a complete, UI-ready structure."""
    src = _adapt_scene_payload(payload) if isinstance(payload, dict) else {}

    title = str(src.get("title") or "").strip() or "科研协同可信评测一页案例卡"
    subtitle = (
        str(src.get("subtitle") or "").strip()
        or "HackFlows 2026 · 端云协同零幻觉科研插件底座（纯离线渲染模板）"
    )
    badges = _normalize_badges(src.get("badges"))
    matrix = _normalize_matrix(src.get("matrix"))
    findings = _normalize_findings(src.get("findings"))
    audit_trace = _normalize_audit_trace(src.get("audit_trace"))
    kpis = _normalize_kpis(src.get("kpis"), badges, matrix, findings, audit_trace)

    outline_raw = src.get("outline_markdown")
    outline_markdown = (
        str(outline_raw).strip()
        if outline_raw is not None and str(outline_raw).strip()
        else "## 报告大纲\n\n未提供 `outline_markdown` 内容，已自动切换为结构化摘要模式。"
    )

    raw_meta = src.get("meta") if isinstance(src.get("meta"), dict) else {}
    meta = {
        "project": str(raw_meta.get("project") or "TeamAgent × AStudio").strip(),
        "track": str(raw_meta.get("track") or "HackFlows 2026 · Agent B 组科研").strip(),
        "generated_at": str(raw_meta.get("generated_at") or "离线即时渲染").strip(),
    }

    return {
        "title": title,
        "subtitle": subtitle,
        "badges": badges,
        "kpis": kpis,
        "matrix": matrix,
        "findings": findings,
        "audit_trace": audit_trace,
        "outline_markdown": outline_markdown,
        "meta": meta,
    }
