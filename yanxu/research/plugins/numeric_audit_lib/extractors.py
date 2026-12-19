"""Deterministic extractors for statistical statements in paper chunks.

Pure standard library only.  All regexes are intentionally explicit so that
the same input always yields the same extraction result.
"""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

__all__ = [
    "normalize_text",
    "normalize_chunks",
    "split_segments",
    "extract_total_n",
    "extract_group_ns",
    "extract_percentages",
    "has_trend_context",
    "extract_pvalues",
    "extract_grim_pairs",
    "extract_metric_occurrences",
    "grim_valid",
    "segment_claims_significance",
]

# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

_FULLWIDTH = {
    "＝": "=",
    "：": ":",
    "％": "%",
    "，": ",",
    "（": "(",
    "）": ")",
    "；": ";",
    "＜": "<",
    "＞": ">",
    "≤": "<=",
    "≥": ">=",
    "－": "-",
    "–": "-",
    "—": "-",
    "\u00a0": " ",
    "\u3000": " ",
    "\u200b": "",
    "\u200c": "",
    "\u200d": "",
    "\u2060": "",
    "\ufeff": "",
    "**": "",
    "__": "",
    "`": "",
}


def normalize_text(text: Any) -> str:
    """Normalise full-width punctuation / invisible characters for parsing."""
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    for src, dst in _FULLWIDTH.items():
        text = text.replace(src, dst)
    return text


def rows_to_text(rows: Any) -> str:
    """Render a list-of-rows / list-of-dicts table into plain text lines."""
    if not isinstance(rows, list):
        return str(rows)
    lines: list[str] = []
    if rows and all(isinstance(r, dict) for r in rows):
        headers: list[str] = []
        for r in rows:
            for k in r.keys():
                if str(k) not in headers:
                    headers.append(str(k))
        if headers:
            lines.append(" | ".join(headers))
        for r in rows:
            lines.append(" | ".join(str(r.get(h, "")) for h in headers))
        return "\n".join(lines)
    for r in rows:
        if isinstance(r, (list, tuple)):
            lines.append(" | ".join(str(c) for c in r))
        elif isinstance(r, dict):
            lines.append(" | ".join(f"{k}: {v}" for k, v in r.items()))
        else:
            lines.append(str(r))
    return "\n".join(lines)


def _stringify_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(_stringify_text(v) for v in value)
    if isinstance(value, dict):
        return rows_to_text([value])
    return str(value)


def normalize_chunks(chunks: Any) -> list[dict[str, Any]]:
    """Normalise heterogeneous chunk inputs into a stable internal shape.

    Accepted chunk keys (all optional except text):
      anchor_id / id / chunk_id / anchor
      text / content / paragraph / raw / sentence
      kind / type / chunk_type  ("text" or "table")
      table / rows / cells / data (list-of-rows table payload)
      doc_id / document_id, page, seq
    """
    if chunks is None:
        return []
    if isinstance(chunks, dict):
        inner = chunks.get("chunks") or chunks.get("paragraphs") or chunks.get("items")
        if inner is None:
            inner = [chunks]
        chunks = inner
    if isinstance(chunks, str):
        chunks = [{"anchor_id": "chunk_01", "text": chunks}]
    if not isinstance(chunks, (list, tuple)):
        chunks = [chunks]

    out: list[dict[str, Any]] = []
    for idx, item in enumerate(chunks):
        if isinstance(item, str):
            item = {"text": item}
        if not isinstance(item, dict):
            item = {"text": str(item)}

        anchor = (
            item.get("anchor_id")
            or item.get("anchorId")
            or item.get("id")
            or item.get("chunk_id")
            or item.get("anchor")
        )
        doc_id = item.get("doc_id") or item.get("document_id") or item.get("docId")
        page = item.get("page") if item.get("page") is not None else item.get("page_no")
        seq = item.get("seq") if item.get("seq") is not None else item.get("chunk_index")

        if not anchor:
            if doc_id is not None and page is not None and seq is not None:
                try:
                    anchor = f"{doc_id}_p{int(page)}_c{int(seq):02d}"
                except (TypeError, ValueError):
                    anchor = f"{doc_id}_p{page}_c{seq}"
            elif doc_id is not None and page is not None:
                anchor = f"{doc_id}_p{page}_c{idx + 1:02d}"
            else:
                anchor = f"chunk_{idx + 1:02d}"
        anchor = str(anchor)

        raw_text = None
        for key in ("text", "content", "paragraph", "raw", "sentence", "body"):
            if item.get(key) is not None:
                raw_text = item.get(key)
                break
        text = _stringify_text(raw_text) if raw_text is not None else ""

        table_rows: Any = None
        for key in ("table", "rows", "cells", "table_rows"):
            val = item.get(key)
            if isinstance(val, list) and val:
                table_rows = val
                break
        if table_rows is None and isinstance(item.get("data"), list) and item.get("data"):
            table_rows = item.get("data")
        if table_rows is not None and not text.strip():
            text = rows_to_text(table_rows)

        raw_kind = str(item.get("kind") or item.get("type") or item.get("chunk_type") or "").lower()
        if "table" in raw_kind or "表格" in raw_kind or (table_rows is not None and not raw_kind):
            kind = "table"
        else:
            kind = "text"

        out.append(
            {
                "index": idx,
                "anchor_id": anchor,
                "doc_id": str(doc_id) if doc_id is not None else None,
                "page": page,
                "seq": seq,
                "kind": kind,
                "text": normalize_text(text),
                "table_rows": table_rows,
            }
        )
    return out


# ---------------------------------------------------------------------------
# Sentence / segment splitting
# ---------------------------------------------------------------------------

_HARD_SPLIT = re.compile(r"(?<=[。；;！？!?])\s*")
_EN_SENT_SPLIT = re.compile(r"(?<=\.)\s+(?=[A-Z0-9(\"'\u201c])")


def split_segments(text: str) -> list[str]:
    """Split text into deterministic sentence-like segments."""
    if not text:
        return []
    segments: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        for piece in _HARD_SPLIT.split(line):
            piece = piece.strip()
            if not piece:
                continue
            for sub in _EN_SENT_SPLIT.split(piece):
                sub = sub.strip()
                if sub:
                    segments.append(sub)
    return segments


# ---------------------------------------------------------------------------
# Sample size extraction
# ---------------------------------------------------------------------------

_TOTAL_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?:total\s+(?:sample\s+size|number\s+of\s+(?:participants|subjects|patients|cases)|N)"
        r"|overall\s+(?:sample\s+size|N)|sample\s+size\s+of|grand\s+total|total\s+of"
        r"|总共|总计|总样本量|总样本数|样本总量|总例数|总人数|合计样本量|合计)"
        r"\s*(?:为|是|共|of|was|were|is|are|had|has|:|=)?\s*\(?\s*(?:N\s*=\s*)?(\d{1,7})\s*"
        r"(?:例|名|人|份|participants|subjects|patients|cases|samples)?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:共?纳入|共?收集|共?招募|选取|招募|入组)\s*(?:受试者|参与者|患者|样本|病例|研究对象)?\s*"
        r"(\d{1,7})\s*(?:例|名|人|份|participants|subjects|patients|cases)?"
    ),
    re.compile(
        r"(\d{1,7})\s*(?:participants|subjects|patients|cases|samples)\s*"
        r"(?:in\s+total|overall|were\s+(?:enrolled|included|recruited|analyzed|analysed))",
        re.IGNORECASE,
    ),
    re.compile(r"(?<![A-Za-z])N\s*=\s*(\d{1,7})\s*(?:in\s+total|overall|total)", re.IGNORECASE),
]
_BARE_TOTAL_N = re.compile(r"(?<![A-Za-z])N\s*=\s*(\d{1,7})(?![\d.])")

_GROUP_LABELED_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?<![A-Za-z])(?:Group|Arm|Cohort|Class|Condition|Branch|Team|Split)\s*"
        r"[A-Za-z0-9\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341]*\s*\(?\s*"
        r"(?:n\s*=\s*)?(\d{1,7})(?![\d.]|\s*%)\s*"
        r"(?:participants|subjects|patients|cases)?\s*\)?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:实验组|对照组|干预组|观察组|治疗组|安慰剂组|模型组|研究组|试验组|手术组|非手术组|"
        r"男性组|女性组|男性|女性|男童组|女童组|高剂量组|低剂量组|"
        r"[A-Za-z0-9\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341]+组|"
        r"组[A-Za-z0-9\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341]+)"
        r"\s*\(?\s*(?:n\s*=\s*)?(\d{1,7})(?![\d.]|\s*%)\s*(?:例|名|人|份)?\s*\)?"
    ),
    # "62 in the intervention group", "38 were in the control arm"
    re.compile(
        r"(?<![\d.])(\d{1,7})\s*(?:participants|patients|subjects|cases)?\s+"
        r"(?:were\s+|was\s+)?in\s+(?:the\s+)?[A-Za-z][A-Za-z\s-]{0,24}?(?:group|arm|cohort)\b",
        re.IGNORECASE,
    ),
    # "62例在实验组", "49例分入对照组"
    re.compile(
        r"(\d{1,7})\s*(?:例|名|人|份)?\s*(?:在|于|分入|归入)\s*[A-Za-z0-9\u4e00-\u9fff]{0,8}组"
    ),
]
_GENERIC_GROUP_N = re.compile(r"(?<![A-Za-z])n\s*=\s*(\d{1,7})(?![\d.])")


def extract_total_n(text: str) -> int | None:
    """Return the reported total sample size in *text*, or None."""
    for pat in _TOTAL_PATTERNS:
        m = pat.search(text)
        if m:
            try:
                return int(m.group(1))
            except (TypeError, ValueError):
                continue
    m = _BARE_TOTAL_N.search(text)
    if m:
        try:
            return int(m.group(1))
        except (TypeError, ValueError):
            return None
    return None


def extract_group_ns(text: str) -> list[int]:
    """Return ordered, de-duplicated group sample sizes reported in *text*."""
    labeled: list[tuple[int, int]] = []
    seen_spans: set[tuple[int, int]] = set()
    for pat in _GROUP_LABELED_PATTERNS:
        for m in pat.finditer(text):
            try:
                val = int(m.group(1))
            except (TypeError, ValueError):
                continue
            span = (m.start(1), m.end(1))
            if span in seen_spans:
                continue
            seen_spans.add(span)
            labeled.append((m.start(1), val))
    if labeled:
        labeled.sort(key=lambda x: x[0])
        values = [v for _, v in labeled]
        return values

    generic: list[tuple[int, int]] = []
    for m in _GENERIC_GROUP_N.finditer(text):
        try:
            generic.append((m.start(1), int(m.group(1))))
        except (TypeError, ValueError):
            continue
    generic.sort(key=lambda x: x[0])
    values = [v for _, v in generic]
    # A single generic "n=23" is usually a sub-sample for GRIM, not a full
    # group breakdown; require at least two values for an unlabeled sum.
    if len(values) < 2:
        return []
    return values


# ---------------------------------------------------------------------------
# Percentage extraction
# ---------------------------------------------------------------------------

_PCT_RE = re.compile(r"(?<![\d.\-])(\d+(?:\.\d+)?)\s*%|百分之\s*(\d+(?:\.\d+)?)")

_METRIC_CONTEXT_RE = re.compile(
    r"accuracy|precision|recall|sensitivity|specificity|f1|auc|auroc|bleu|rouge|rmse|mae|mse|"
    r"psnr|ssim|ndcg|coverage|response\s+rate|error\s+rate|improvement|increase|decrease|"
    r"higher|lower|准确率|正确率|精确率|精准率|查准率|召回率|查全率|灵敏度|敏感度|特异度|特异性|"
    r"覆盖率|响应率|错误率|误差|提升|提高|增长|上升|下降|降低|减少|优于|置信区间|confidence\s+interval",
    re.IGNORECASE,
)

_DISTRIBUTION_RE = re.compile(
    r"占比|构成|比例|百分比|分布|分组|分别|其中|各组|两组|三组|四组|类别|构成比|份额|"
    r"accounted\s+for|account\s+for|comprised|comprises|comprising|distributed|distribution|"
    r"proportion|percentage\s+of|percent\s+of|respectively|breakdown|share\s+of|"
    r"were\s+as\s+follows|group|category|categories|subgroup",
    re.IGNORECASE,
)


# Sentences that describe change over time (e.g. "rose from 40% to 55%") are
# not mutually exclusive shares and must not be treated as percentage closure.
_TREND_RE = re.compile(
    r"(?:from\s+\d+(?:\.\d+)?\s*%\s+to\s+\d+(?:\.\d+)?\s*%|"
    r"\b(?:rose|rise|risen|increased?|increasing|decreased?|decreasing|dropped?|grew|grown)\b|"
    r"上升|增长|提高|提升|下降|降低|减少|回落|环比|同比|较.{0,6}(?:上升|下降|提高|降低|增加|减少))",
    re.IGNORECASE,
)


def has_trend_context(segment: str) -> bool:
    return bool(_TREND_RE.search(segment))


def extract_percentages(segment: str) -> list[dict[str, Any]]:
    """Return percentage values in a segment that are NOT metric percentages."""
    found: list[dict[str, Any]] = []
    for m in _PCT_RE.finditer(segment):
        raw = m.group(1) if m.group(1) is not None else m.group(2)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        window_before = segment[max(0, m.start() - 18) : m.start()]
        window_after = segment[m.end() : m.end() + 6]
        window = window_before + " " + window_after
        if _METRIC_CONTEXT_RE.search(window):
            continue
        found.append({"value": value, "raw": raw, "start": m.start(), "end": m.end()})
    # de-duplicate overlapping matches (e.g. 百分之 62.5 vs 62.5%)
    dedup: list[dict[str, Any]] = []
    for item in found:
        if dedup and abs(item["start"] - dedup[-1]["start"]) <= 2 and item["value"] == dedup[-1]["value"]:
            continue
        dedup.append(item)
    return dedup


def has_distribution_context(segment: str) -> bool:
    return bool(_DISTRIBUTION_RE.search(segment))


# ---------------------------------------------------------------------------
# p-value extraction
# ---------------------------------------------------------------------------

_P_RE = re.compile(
    r"(?<![A-Za-z])[pP]\s*(?:[-\u2013]?\s*value|值)?\s*"
    r"(?:(?P<op><=|>=|<|>|=)\s*|(?P<eq>为|是|was|is|of)\s*)"
    r"(?P<val>-?(?:\d+(?:\.\d+)?|\.\d+))"
)

_CLAIM_RE = re.compile(
    r"显著|有统计学意义|统计学显著|"
    r"statistically\s+significant|significant(?:ly)?\s+"
    r"(?:difference|differences|higher|lower|increase|decrease|improvement|"
    r"associated|correlated|better|worse|greater|reduced|increased|decreased|improved)|"
    r"significantly\s+(?:higher|lower|better|worse|different|increased|decreased|improved|reduced)|"
    r"(?<![A-Za-z])significant(?:ly)?(?![A-Za-z])",
    re.IGNORECASE,
)

_NEG_BEFORE_ZH = re.compile(r"(?:无|未见|未发现|未达|没有|不存在|不|并非|非)\s*(?:统计学)?\s*$")
_NEG_BEFORE_EN = re.compile(
    r"(?:(?:not|no|without|never|failed\s+to|did\s+not)\b[^.;]{0,26}$|non-?\s*$)",
    re.IGNORECASE,
)


def segment_claims_significance(segment: str) -> bool:
    """True if the segment contains at least one un-negated significance claim."""
    for m in _CLAIM_RE.finditer(segment):
        before = segment[max(0, m.start() - 30) : m.start()]
        if _NEG_BEFORE_ZH.search(before) or _NEG_BEFORE_EN.search(before):
            continue
        return True
    return False


def extract_pvalues(segment: str) -> list[dict[str, Any]]:
    """Return p-value statements from a segment."""
    out: list[dict[str, Any]] = []
    for m in _P_RE.finditer(segment):
        op = m.group("op") or "="
        raw = m.group("val")
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        out.append({"op": op, "value": val, "raw": raw, "start": m.start(), "end": m.end()})
    return out


# ---------------------------------------------------------------------------
# GRIM extraction
# ---------------------------------------------------------------------------

_N_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?<![A-Za-z])[Nn]\s*=\s*(\d{1,3})(?![\d.])"),
    re.compile(r"(?:样本量|样本数|受试者数|参与者数|例数|纳入人数)\s*(?:为|是|=|:)?\s*(\d{1,3})(?![\d.])"),
    re.compile(
        r"(?<![\d.])(\d{1,3})\s*(?:participants|subjects|patients|respondents|students|cases)\b",
        re.IGNORECASE,
    ),
]

_MEAN_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?<![A-Za-z])(?:M|Mean|mean)\s*(?:score|value)?\s*(?:=|:|\bwas\b|\bwere\b|\bis\b|\bare\b|\bof\b)\s*"
        r"(\d+\.\d{2})(?!\d)"
    ),
    re.compile(r"(?:均值|平均数|平均分|平均值为|平均为|平均得分)\s*(?:为|是|=|:)?\s*(\d+\.\d{2})(?!\d)"),
    re.compile(
        r"(?<![A-Za-z])(?:mean|average)\s+(?:of|was|were|is|are|=)\s*(\d+\.\d{2})(?!\d)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<![A-Za-z])(?:M|Mean|mean)\s*(?:score|value)?\s+(\d+\.\d{2})(?!\d)"
    ),
]


def _find_ns(segment: str) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for pat in _N_PATTERNS:
        for m in pat.finditer(segment):
            try:
                val = int(m.group(1))
            except (TypeError, ValueError):
                continue
            key = (m.start(1), m.end(1))
            if key in seen:
                continue
            seen.add(key)
            hits.append({"n": val, "start": m.start(), "end": m.end()})
    hits.sort(key=lambda h: h["start"])
    return hits


def _find_means(segment: str) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for pat in _MEAN_PATTERNS:
        for m in pat.finditer(segment):
            key = (m.start(1), m.end(1))
            if key in seen:
                continue
            seen.add(key)
            try:
                val = Decimal(m.group(1))
            except Exception:
                continue
            hits.append({"mean": val, "raw": m.group(1), "start": m.start(), "end": m.end()})
    hits.sort(key=lambda h: h["start"])
    return hits


def extract_grim_pairs(text: str) -> list[dict[str, Any]]:
    """Extract (N, mean) pairs eligible for GRIM: integer 1 <= N <= 100, 2-dp mean."""
    segments = split_segments(text)
    pairs: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()

    all_ns: set[int] = set()
    for seg in segments:
        for hit in _find_ns(seg):
            if 1 <= hit["n"] <= 100:
                all_ns.add(hit["n"])
    fallback_n = next(iter(all_ns)) if len(all_ns) == 1 else None

    for seg in segments:
        ns = [h for h in _find_ns(seg) if 1 <= h["n"] <= 100]
        means = _find_means(seg)
        if not means:
            continue
        for mean_hit in means:
            chosen: int | None = None
            if ns:
                # Prefer the closest N in the same segment (slightly favour preceding).
                def dist(h: dict[str, Any]) -> tuple[int, int]:
                    if h["end"] <= mean_hit["start"]:
                        return (mean_hit["start"] - h["end"], 0)
                    return (h["start"] - mean_hit["end"], 1)

                chosen = sorted(ns, key=dist)[0]["n"]
            elif fallback_n is not None:
                chosen = fallback_n
            if chosen is None:
                continue
            key = (chosen, str(mean_hit["mean"]))
            if key in seen:
                continue
            seen.add(key)
            pairs.append(
                {
                    "n": chosen,
                    "mean": mean_hit["mean"],
                    "mean_raw": mean_hit["raw"],
                    "segment": seg,
                }
            )
    return pairs


def grim_valid(n: int, mean: Decimal) -> dict[str, Any]:
    """GRIM test: can an integer sum divided by *n* round to *mean* (2 dp)?"""
    m = Decimal(mean).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    exact = m * Decimal(n)
    k = exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    recomputed = (Decimal(k) / Decimal(n)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    valid = recomputed == m
    return {
        "valid": valid,
        "n": n,
        "mean": m,
        "integer_sum": int(k),
        "recomputed": recomputed,
        "nearest_valid": recomputed,
    }


# ---------------------------------------------------------------------------
# Cross-table / text metric extraction
# ---------------------------------------------------------------------------

METRIC_DEFS: list[tuple[str, str, str]] = [
    ("f1", "F1", r"F1(?:\s*[-\s]?\s*score)?"),
    ("accuracy", "Accuracy", r"accuracy|准确率|正确率"),
    ("precision", "Precision", r"precision|精确率|精准率|查准率"),
    ("recall", "Recall", r"recall|召回率|查全率"),
    ("auc", "AUC", r"(?:ROC[-\s]?)?AUC|AUROC"),
    ("sensitivity", "Sensitivity", r"sensitivity|敏感度|灵敏度|真阳性率"),
    ("specificity", "Specificity", r"specificity|特异度|特异性|真阴性率"),
    ("bleu", "BLEU", r"BLEU(?:-4)?"),
    ("rouge_l", "ROUGE-L", r"ROUGE[-\s]?L"),
    ("rmse", "RMSE", r"RMSE|均方根误差"),
    ("mae", "MAE", r"MAE|平均绝对误差"),
    ("mse", "MSE", r"MSE|均方误差"),
    ("r2", "R2", r"R\s*[²2]|R-squared|决定系数"),
    ("psnr", "PSNR", r"PSNR"),
    ("ssim", "SSIM", r"SSIM"),
    ("ndcg", "NDCG", r"NDCG(?:@\d+)?"),
    ("wer", "WER", r"WER|词错误率"),
    ("perplexity", "Perplexity", r"perplexity|困惑度"),
]

_METRIC_GROUP_TO_CANON: dict[str, str] = {}
_METRIC_DISPLAY: dict[str, str] = {}
_metric_alternatives: list[str] = []
for _i, (_canon, _display, _body) in enumerate(METRIC_DEFS):
    _gname = f"G{_i}"
    _METRIC_GROUP_TO_CANON[_gname] = _canon
    _METRIC_DISPLAY[_canon] = _display
    _metric_alternatives.append(rf"(?P<{_gname}>(?<![A-Za-z])(?:{_body})(?![A-Za-z]))")

_METRIC_ALT = "|".join(_metric_alternatives)

_METRIC_NAME_RE = re.compile(rf"^(?:{_METRIC_ALT})$", re.IGNORECASE)

_PAIR_RE = re.compile(
    rf"(?:{_METRIC_ALT})\s*(?:score|value|值|分数|指标|系数)?\s*"
    r"(?:(?:=|:|\bwas\b|\bwere\b|\bis\b|\bare\b|\bof\b|\breached\b|\bachieved\b|"
    r"为|是|达到|达|约|about|approximately)\s*)?"
    r"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<pct>%)?",
    re.IGNORECASE,
)

_NUM_RE = re.compile(r"^\s*[\u2248~\u2248]?\s*(-?\d+(?:\.\d+)?)\s*(?P<pct>%)?")


def _metric_from_match(m: re.Match[str]) -> str | None:
    gname = m.lastgroup
    if gname and gname in _METRIC_GROUP_TO_CANON:
        return _METRIC_GROUP_TO_CANON[gname]
    # lastgroup may be val/pct for pair regex; find the metric group explicitly.
    for g, canon in _METRIC_GROUP_TO_CANON.items():
        if m.groupdict().get(g) is not None:
            return canon
    return None


def match_metric_name(cell: str) -> str | None:
    """Return canonical metric name if the whole cell is a metric label."""
    if cell is None:
        return None
    s = str(cell).strip().strip("*").strip()
    s = re.sub(r"\s*[\(（]\s*%?\s*[\)）]\s*$", "", s).strip()
    if not s or len(s) > 40:
        return None
    m = _METRIC_NAME_RE.match(s)
    if not m:
        return None
    return _metric_from_match(m)


def _make_occurrence(
    canon: str,
    val_raw: str,
    pct: bool,
    anchor_id: str,
    source: str,
    pos: int,
) -> dict[str, Any]:
    value = float(val_raw)
    normalized = value / 100.0 if pct else value
    return {
        "metric": canon,
        "display": _METRIC_DISPLAY.get(canon, canon),
        "value": value,
        "normalized": round(normalized, 10),
        "is_percent": bool(pct),
        "raw": f"{val_raw}%" if pct else val_raw,
        "anchor_id": anchor_id,
        "source": source,
        "pos": pos,
    }


def _parse_value_cell(cell: str) -> tuple[str, bool] | None:
    if cell is None:
        return None
    s = str(cell).strip()
    if not s:
        return None
    m = _NUM_RE.search(s)
    if not m:
        return None
    return m.group(1), bool(m.group("pct"))


def parse_table_rows(
    rows: list[Any], anchor_id: str
) -> list[dict[str, Any]]:
    """Parse table rows (header tables or key-value tables) into occurrences."""
    clean_rows: list[list[str]] = []
    for r in rows:
        if isinstance(r, (list, tuple)):
            clean_rows.append([str(c).strip() for c in r])
        elif isinstance(r, dict):
            clean_rows.append([str(v).strip() for v in r.values()])
        elif isinstance(r, str):
            cells = [c.strip() for c in r.strip().strip("|").split("|")]
            clean_rows.append(cells)
    if not clean_rows:
        return []

    # Locate a header row: contains metric label(s), no numeric cell.
    header_idx = -1
    header_metrics: dict[int, str] = {}
    for i, row in enumerate(clean_rows):
        metric_cols = {j: match_metric_name(c) for j, c in enumerate(row)}
        metric_cols = {j: c for j, c in metric_cols.items() if c}
        has_number = any(_parse_value_cell(c) is not None for c in row)
        if metric_cols and not has_number:
            header_idx = i
            header_metrics = metric_cols
            break

    occurrences: list[dict[str, Any]] = []
    for i, row in enumerate(clean_rows):
        if i == header_idx:
            continue
        if not any(c.strip() for c in row):
            continue
        # separator rows like |---|---|
        if all(re.fullmatch(r":?-{2,}:?", c.strip() or "-") for c in row):
            continue
        emitted = False
        # 1) key-value row: first cell is a metric label
        if len(row) >= 2:
            canon = match_metric_name(row[0])
            if canon:
                parsed = None
                for cell in row[1:]:
                    parsed = _parse_value_cell(cell)
                    if parsed:
                        break
                if parsed:
                    occurrences.append(
                        _make_occurrence(canon, parsed[0], parsed[1], anchor_id, "table", i)
                    )
                    emitted = True
        # 2) header-driven column mapping
        if not emitted and header_metrics:
            for j, canon in header_metrics.items():
                if j < len(row):
                    parsed = _parse_value_cell(row[j])
                    if parsed:
                        occurrences.append(
                            _make_occurrence(canon, parsed[0], parsed[1], anchor_id, "table", i * 100 + j)
                        )
    return occurrences


def _is_pipe_row(line: str) -> bool:
    s = line.strip()
    if "|" not in s:
        return False
    cells = [c for c in s.strip("|").split("|")]
    return len(cells) >= 2


def _extract_pairs_from_text_line(
    line: str, anchor_id: str, source: str, line_idx: int
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in _PAIR_RE.finditer(line):
        canon = _metric_from_match(m)
        if not canon:
            continue
        val_raw = m.group("val")
        pct = bool(m.group("pct"))
        out.append(_make_occurrence(canon, val_raw, pct, anchor_id, source, line_idx * 1000 + m.start()))
    return out


def extract_metric_occurrences(chunk: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract metric/value occurrences from one normalised chunk."""
    anchor_id = chunk["anchor_id"]
    kind = chunk["kind"]
    text = chunk.get("text") or ""
    table_rows = chunk.get("table_rows")
    occurrences: list[dict[str, Any]] = []

    if kind == "table" and table_rows:
        occurrences.extend(parse_table_rows(table_rows, anchor_id))
        return occurrences

    lines = text.splitlines()
    pipe_lines: list[str] = []
    non_pipe_lines: list[str] = []
    for line in lines:
        if _is_pipe_row(line):
            pipe_lines.append(line)
        else:
            non_pipe_lines.append(line)

    if pipe_lines:
        rows: list[Any] = []
        for line in pipe_lines:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
                continue
            rows.append(cells)
        occurrences.extend(parse_table_rows(rows, anchor_id))

    pair_source = "table" if kind == "table" else "text"
    for idx, line in enumerate(non_pipe_lines):
        if not line.strip():
            continue
        occurrences.extend(_extract_pairs_from_text_line(line, anchor_id, pair_source, idx))

    return occurrences
