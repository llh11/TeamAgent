"""B01 · 日常科研流程插件化套件（研序内置科研精算库）。

纯 Python 标准库实现，零数据库配置、零第三方运行时依赖：
  - Cronbach α 信度系数（总量表 + 分维度 + 校正项总相关 CITC）
  - 顶刊三线表排版（HTML booktabs 三线表 + Markdown 管道表）
  - 异构实验记录规范化转标准 CSV
  - 输入语料 SHA-256 完整性清单
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import math
from typing import Any, Iterable

MODULE_NAME = "research_workflow_lib"
VERSION = "1.0.0"

__all__ = [
    "MODULE_NAME",
    "VERSION",
    "cronbach_alpha",
    "cronbach_by_dimensions",
    "three_line_table",
    "normalize_records",
    "sha256_manifest",
    "run_workflow",
]


def _to_float(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else None
    try:
        x = float(str(v).strip())
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _pvar(xs: list[float]) -> float:
    """总体方差（与经典 Cronbach α 公式一致）。"""
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return sum((x - m) ** 2 for x in xs) / len(xs)


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = min(len(xs), len(ys))
    if n < 2:
        return None
    xs, ys = xs[:n], ys[:n]
    mx, my = _mean(xs), _mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))


def cronbach_alpha(matrix: Iterable[Iterable[Any]]) -> dict[str, Any]:
    """计算 Cronbach α。

    matrix: 行 = 受试者/样本，列 = 题目（至少 2 题、2 个样本）。
    返回 alpha、样本量 n、题目数 k、题目均值/方差、校正项总相关 CITC 与解读。
    """
    rows: list[list[float]] = []
    for raw in matrix or []:
        vals = [_to_float(v) for v in (raw or [])]
        if vals and all(v is not None for v in vals):
            rows.append([float(v) for v in vals])  # type: ignore[arg-type]
    if not rows:
        return {"ok": False, "error": "没有可用的数值型作答数据（每行是一份问卷，每列是一道题）。"}
    k = len(rows[0])
    if any(len(r) != k for r in rows):
        return {"ok": False, "error": "数据矩阵每行列数必须一致。"}
    if k < 2:
        return {"ok": False, "error": "Cronbach α 至少需要 2 道题目。"}
    n = len(rows)
    if n < 2:
        return {"ok": False, "error": "Cronbach α 至少需要 2 份有效样本。"}

    item_means = [_mean([r[j] for r in rows]) for j in range(k)]
    item_vars = [_pvar([r[j] for r in rows]) for j in range(k)]
    totals = [sum(r) for r in rows]
    total_var = _pvar(totals)
    sum_item_vars = sum(item_vars)
    if total_var <= 1e-12:
        alpha = None
        note = "总分方差为 0（所有作答完全相同），α 无法估计。"
    else:
        alpha = (k / (k - 1)) * (1 - sum_item_vars / total_var)
        alpha = round(alpha, 4)
        note = ""
    if alpha is None:
        level = "无法估计"
    elif alpha >= 0.9:
        level = "优秀（≥0.90）"
    elif alpha >= 0.8:
        level = "良好（0.80–0.90）"
    elif alpha >= 0.7:
        level = "可接受（0.70–0.80）"
    elif alpha >= 0.6:
        level = "尚可（0.60–0.70）"
    else:
        level = "偏低（<0.60）"

    citc: list[dict[str, Any]] = []
    for j in range(k):
        rest = [sum(r) - r[j] for r in rows]
        item = [r[j] for r in rows]
        r_it = _pearson(item, rest)
        citc.append({
            "item": j + 1,
            "mean": round(item_means[j], 4),
            "variance": round(item_vars[j], 4),
            "citc": round(r_it, 4) if r_it is not None else None,
        })

    return {
        "ok": True,
        "n": n,
        "k": k,
        "alpha": alpha,
        "level": level,
        "mean_total": round(_mean(totals), 4),
        "sd_total": round(math.sqrt(total_var), 4),
        "total_variance": round(total_var, 4),
        "sum_item_variance": round(sum_item_vars, 4),
        "items": citc,
        "note": note,
    }


def cronbach_by_dimensions(dimensions: dict[str, Iterable[Iterable[Any]]]) -> dict[str, Any]:
    """按维度计算 α 并给出总量表 α（各维度题目按顺序拼接）。"""
    out: dict[str, Any] = {}
    stacked: list[list[float]] = []
    ok_any = False
    for name, matrix in (dimensions or {}).items():
        res = cronbach_alpha(matrix)
        out[str(name)] = res
        if res.get("ok"):
            ok_any = True
            for raw in matrix or []:
                vals = [_to_float(v) for v in (raw or [])]
                if vals and all(v is not None for v in vals):
                    stacked.append([float(v) for v in vals])  # type: ignore[arg-type]
    total = cronbach_alpha(stacked) if ok_any and stacked else {"ok": False, "error": "没有可用维度数据。"}
    return {"ok": ok_any, "dimensions": out, "total": total}


def three_line_table(columns: list[Any], rows: list[list[Any]], caption: str = "", note: str = "") -> dict[str, Any]:
    """生成学术期刊规范的三线表（顶线/栏目线/底线，无竖线）。"""
    cols = [str(c) for c in (columns or [])]
    body = [["" if c is None else str(c) for c in (r or [])] for r in (rows or [])]
    width = len(cols) or (max((len(r) for r in body), default=0))
    if width == 0:
        return {"ok": False, "error": "三线表至少需要 1 列。"}
    cols = cols + [""] * (width - len(cols))
    body = [r + [""] * (width - len(r)) for r in body]
    esc = lambda s: html.escape(s, quote=True)
    head_html = "".join(f"<th>{esc(c)}</th>" for c in cols)
    body_html = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in body)
    cap_html = f'<caption>{esc(caption)}</caption>' if caption else ""
    note_html = f'<div class="tbl-note">{esc(note)}</div>' if note else ""
    table_html = (
        '<table class="three-line-table">'
        f"{cap_html}<thead><tr>{head_html}</tr></thead><tbody>{body_html}</tbody></table>{note_html}"
    )
    md_lines = []
    if caption:
        md_lines.append(f"**{caption}**")
        md_lines.append("")
    md_lines.append("| " + " | ".join(c.replace("|", "\\|") for c in cols) + " |")
    md_lines.append("| " + " | ".join("---" for _ in cols) + " |")
    for r in body:
        md_lines.append("| " + " | ".join(c.replace("|", "\\|").replace("\n", " ") for c in r) + " |")
    if note:
        md_lines.extend(["", f"> {note}"])
    return {"ok": True, "columns": cols, "rows": body, "html": table_html, "markdown": "\n".join(md_lines)}


def normalize_records(records: Iterable[Any]) -> dict[str, Any]:
    """把异构实验记录（list[dict] 或 JSON 字符串/JSONL 文本）规范化并输出标准 CSV。"""
    if isinstance(records, str):
        text = records.strip()
        try:
            parsed = json.loads(text)
            records = parsed if isinstance(parsed, list) else [parsed]
        except ValueError:
            records = []
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except ValueError as exc:
                    return {"ok": False, "error": f"第 {len(records) + 1} 行不是合法 JSON：{exc}"}
    if isinstance(records, dict):
        records = [records]
    items = [r for r in (records or []) if isinstance(r, dict)]
    if not items:
        return {"ok": False, "error": "请提供至少一条 JSON 记录（对象或对象数组，也可使用 JSONL）。"}
    columns: list[str] = []
    for r in items:
        for k in r.keys():
            key = str(k)
            if key not in columns:
                columns.append(key)
    norm_rows: list[list[str]] = []
    for r in items:
        row: list[str] = []
        for c in columns:
            v = r.get(c)
            if v is None:
                row.append("")
            elif isinstance(v, bool):
                row.append("true" if v else "false")
            elif isinstance(v, (dict, list)):
                row.append(json.dumps(v, ensure_ascii=False, sort_keys=True))
            else:
                row.append(str(v))
        norm_rows.append(row)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(norm_rows)
    return {"ok": True, "columns": columns, "rows": norm_rows, "row_count": len(norm_rows), "csv": buf.getvalue()}


def sha256_manifest(items: Iterable[Any]) -> dict[str, Any]:
    """为输入语料生成 SHA-256 清单与汇总指纹。"""
    files: list[dict[str, Any]] = []
    for idx, item in enumerate(items or [], 1):
        if isinstance(item, str):
            name, content = f"input_{idx}.txt", item
        elif isinstance(item, dict):
            name = str(item.get("name") or item.get("filename") or f"input_{idx}.txt")
            content = item.get("content")
            if content is None:
                content = item.get("text", "")
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False, sort_keys=True)
        else:
            continue
        raw = content.encode("utf-8")
        files.append({"name": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
    root = hashlib.sha256("".join(f["sha256"] + "  " + f["name"] + "\n" for f in files).encode("utf-8")).hexdigest() if files else ""
    return {"ok": bool(files), "algorithm": "SHA-256", "files": files, "root": root, "count": len(files)}


def run_workflow(payload: dict[str, Any]) -> dict[str, Any]:
    """B01 统一入口：一次请求可运行 Cronbach α / 三线表 / CSV 规范化 / SHA-256 清单。"""
    payload = payload if isinstance(payload, dict) else {}
    out: dict[str, Any] = {"ok": True, "scene": "workflow", "module": MODULE_NAME, "version": VERSION}

    matrix = payload.get("matrix")
    dimensions = payload.get("dimensions")
    if isinstance(dimensions, dict) and dimensions:
        out["cronbach"] = cronbach_by_dimensions(dimensions)
    elif isinstance(matrix, list) and matrix:
        out["cronbach"] = cronbach_alpha(matrix)

    table = payload.get("table")
    if isinstance(table, dict) and table.get("columns"):
        out["three_line_table"] = three_line_table(table.get("columns") or [], table.get("rows") or [],
                                                   str(table.get("caption") or ""), str(table.get("note") or ""))
    elif payload.get("rows") and payload.get("columns"):
        out["three_line_table"] = three_line_table(payload.get("columns") or [], payload.get("rows") or [],
                                                   str(payload.get("caption") or ""), str(payload.get("note") or ""))

    if "records" in payload and payload.get("records") is not None:
        out["records"] = normalize_records(payload.get("records"))

    inputs = payload.get("inputs") or payload.get("files")
    if not inputs and isinstance(matrix, list) and matrix:
        inputs = [{"name": "cronbach_matrix.json", "content": json.dumps(matrix, ensure_ascii=False)}]
    if inputs:
        out["integrity"] = sha256_manifest(inputs)

    if not any(k in out for k in ("cronbach", "three_line_table", "records", "integrity")):
        return {"ok": False, "scene": "workflow", "error": "请至少提供 matrix / dimensions / table / records / inputs 之一。"}
    return out
