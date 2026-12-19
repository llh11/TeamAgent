"""Markdown report renderer for report_card_lib."""

from __future__ import annotations

from typing import Any


def _escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ")


def render_markdown(data: dict[str, Any]) -> str:
    """Render normalized bundle data into clean GitHub-Flavored Markdown."""
    lines: list[str] = [
        f"# {data['title']}",
        "",
        f"> {data['subtitle']}",
        "",
        f"- **项目底座**：{data['meta']['project']}  ",
        f"- **赛道归属**：{data['meta']['track']}  ",
        f"- **渲染状态**：{data['meta']['generated_at']}",
        "",
        "## 状态门禁徽章",
        "",
    ]

    badge_str = " | ".join(f"`{b['label']}`" for b in data["badges"])
    lines.append(badge_str)
    lines.extend(["", "## 核心指标（4 宫格 KPI）", ""])

    for kpi in data["kpis"]:
        sub = f"（{kpi['subtext']}）" if kpi.get("subtext") else ""
        lines.append(f"- **{kpi['label']}**：`{kpi['value']}` {sub}".rstrip())

    lines.extend(["", "## 数据对比矩阵", ""])
    cols: list[str] = data["matrix"]["columns"]
    rows: list[list[str]] = data["matrix"]["rows"]
    if cols and rows:
        lines.append("| " + " | ".join(_escape_md_cell(c) for c in cols) + " |")
        lines.append("| " + " | ".join("---" for _ in cols) + " |")
        for row in rows:
            lines.append("| " + " | ".join(_escape_md_cell(c) for c in row) + " |")
    else:
        lines.append("_暂无对比矩阵记录。_")

    lines.extend(["", "## 核查发现与结论", ""])
    if data["findings"]:
        for f in data["findings"]:
            metric_tag = f" [`{f['metric']}`]" if f.get("metric") else ""
            anchor_tag = f"（锚点：`{f['anchor_id']}`）" if f.get("anchor_id") else ""
            lines.append(
                f"- **[{f['status'].upper()}] {f['id']} · {f['title']}**{metric_tag}{anchor_tag}"
            )
            if f.get("summary"):
                lines.append(f"  - {f['summary']}")
    else:
        lines.append("_暂无核查发现条目。_")

    lines.extend(["", "## 原文锚点证据溯源", ""])
    if data["audit_trace"]:
        for t in data["audit_trace"]:
            lines.append(f"- **`{t['anchor']}`**（来源：{t['source']}）")
            if t.get("quote"):
                lines.append(f"  > {t['quote']}")
            if t.get("note"):
                lines.append(f"  - 复核说明：{t['note']}")
    else:
        lines.append("_暂无原文锚点证据。_")

    lines.extend(["", "---", "", data["outline_markdown"], ""])
    return "\n".join(lines)
