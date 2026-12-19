"""Offline single-file One-Page Case Card HTML template (HackFlows Deep Space + Print A4)."""

from __future__ import annotations

from typing import Any

from .schema import esc


def _svg_icon(name: str) -> str:
    icons = {
        "quote": (
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<path d="M3 21c3 0 7-1 7-8V5c0-1.25-.756-2.017-2-2H4c-1.25 0-2 .75-2 1.972V11c0 1.25.75 2 2 2 1 0 1 0 1 1v1c0 1-1 2-2 2s-1 .008-1 1.031V20c0 1 0 1 1 1z"/>'
            '<path d="M15 21c3 0 7-1 7-8V5c0-1.25-.757-2.017-2-2h-4c-1.25 0-2 .75-2 1.972V11c0 1.25.75 2 2 2h.75c0 2.25.25 4-2.75 4v3c0 1 0 1 1 1z"/>'
            "</svg>"
        ),
        "shield": (
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'
            '<path d="m9 12 2 2 4-4"/>'
            "</svg>"
        ),
        "scale": (
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/>'
            '<path d="m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/>'
            '<path d="M7 21h10"/>'
            '<path d="M12 3v18"/>'
            '<path d="M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/>'
            "</svg>"
        ),
        "clock": (
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<circle cx="12" cy="12" r="10"/>'
            '<polyline points="12 6 12 12 16 14"/>'
            "</svg>"
        ),
        "spark": (
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/>'
            "</svg>"
        ),
        "chevron": (
            '<svg class="chev" width="14" height="14" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<polyline points="6 9 12 15 18 9"/>'
            "</svg>"
        ),
        "print": (
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<polyline points="6 9 6 2 18 2 18 9"/>'
            '<path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/>'
            '<rect width="12" height="8" x="6" y="14"/>'
            "</svg>"
        ),
    }
    return icons.get(name, icons["spark"])


def _render_badges(badges: list[dict[str, str]]) -> str:
    items = []
    for badge in badges:
        status = esc(badge.get("status", "info"))
        icon = _svg_icon(badge.get("icon", "spark"))
        label = esc(badge.get("label", ""))
        items.append(
            f'<span class="status-badge status-{status}">'
            f'<span class="badge-dot"></span>{icon}<span>{label}</span>'
            "</span>"
        )
    return "\n".join(items)


def _render_kpis(kpis: list[dict[str, str]]) -> str:
    cards = []
    for idx, kpi in enumerate(kpis, start=1):
        tone = esc(kpi.get("tone", "cyan"))
        label = esc(kpi.get("label", ""))
        value = esc(kpi.get("value", "—"))
        subtext = esc(kpi.get("subtext", ""))
        cards.append(
            f'<article class="kpi-card tone-{tone}">'
            f'<div class="kpi-top"><span class="kpi-idx">KPI 0{idx}</span><span class="kpi-bar"></span></div>'
            f'<div class="kpi-value tabular-nums">{value}</div>'
            f'<div class="kpi-label">{label}</div>'
            f'<div class="kpi-sub">{subtext}</div>'
            "</article>"
        )
    return "\n".join(cards)


def _render_matrix(matrix: dict[str, Any]) -> str:
    cols = matrix.get("columns", [])
    rows = matrix.get("rows", [])
    if not cols or not rows:
        return '<div class="empty-state">暂无对比矩阵数据（可在 payload.matrix 中传入 columns 与 rows）。</div>'

    ths = "".join(f"<th>{esc(col)}</th>" for col in cols)
    body_rows = []
    for row in rows:
        tds = []
        for idx, cell in enumerate(row):
            cls = ' class="col-strong"' if idx == 0 else ""
            tds.append(f"<td{cls}>{esc(cell)}</td>")
        body_rows.append(f"<tr>{''.join(tds)}</tr>")

    return (
        '<div class="table-scroll">'
        '<table class="matrix-table">'
        f"<thead><tr>{ths}</tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody>"
        "</table>"
        "</div>"
    )


def _render_findings(findings: list[dict[str, str]]) -> str:
    if not findings:
        return '<div class="empty-state">暂无核查发现记录。</div>'

    items = []
    for f in findings:
        status = esc(f["status"])
        fid = esc(f["id"])
        cat = esc(f["category"])
        title = esc(f["title"])
        summary = esc(f["summary"])
        metric = esc(f["metric"])
        anchor_id = esc(f["anchor_id"])

        metric_html = f'<span class="finding-metric tabular-nums">{metric}</span>' if metric else ""
        anchor_btn = (
            f'<button type="button" class="anchor-jump" data-jump-anchor="{anchor_id}">'
            f"定位锚点 {anchor_id}</button>"
            if anchor_id
            else ""
        )
        items.append(
            f'<article class="finding-item" data-status="{status}">'
            '<div class="finding-head">'
            '<div class="finding-title-wrap">'
            f'<span class="pill pill-{status}">{fid}</span>'
            f'<span class="finding-cat">{cat}</span>'
            f'<h3 class="finding-title">{title}</h3>'
            "</div>"
            f'<div class="finding-right">{metric_html}{anchor_btn}</div>'
            "</div>"
            + (f'<p class="finding-summary">{summary}</p>' if summary else "")
            + "</article>"
        )
    return "\n".join(items)


def _render_traces(traces: list[dict[str, str]]) -> str:
    if not traces:
        return '<div class="empty-state">暂无原文锚点证据（可在 payload.audit_trace 中传入）。</div>'

    items = []
    for idx, t in enumerate(traces):
        open_attr = " open" if idx == 0 else ""
        tid = esc(t["id"])
        anchor = esc(t["anchor"])
        source = esc(t["source"])
        quote = esc(t["quote"])
        status = esc(t["status"])
        note = esc(t["note"])
        chevron = _svg_icon("chevron")
        items.append(
            f'<details class="trace-drawer" data-trace-id="{tid}" data-trace-anchor="{anchor}"{open_attr}>'
            "<summary>"
            '<div class="trace-sum-left">'
            f'<span class="pill pill-{status}">{anchor}</span>'
            f'<span class="trace-source">{source}</span>'
            "</div>"
            f'<span class="trace-chevron">{chevron}</span>'
            "</summary>"
            '<div class="trace-body">'
            + (f'<blockquote class="trace-quote">{quote}</blockquote>' if quote else "")
            + (f'<div class="trace-note">核验结论：{note}</div>' if note else "")
            + "</div>"
            "</details>"
        )
    return "\n".join(items)


def render_one_page_card_html(data: dict[str, Any]) -> str:
    """Render self-contained offline One-Page Case Card HTML (no external CDNs)."""
    title = esc(data["title"])
    subtitle = esc(data["subtitle"])
    project = esc(data["meta"]["project"])
    track = esc(data["meta"]["track"])
    generated_at = esc(data["meta"]["generated_at"])

    badges_html = _render_badges(data["badges"])
    kpis_html = _render_kpis(data["kpis"])
    matrix_html = _render_matrix(data["matrix"])
    findings_html = _render_findings(data["findings"])
    traces_html = _render_traces(data["audit_trace"])
    print_icon = _svg_icon("print")

    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-mode="space">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{title} · 一页案例卡</title>
<style>
  :root {{
    --font-sans: "Inter", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
    --font-mono: "JetBrains Mono", "SFMono-Regular", Consolas, monospace;
    --bg: #060B16;
    --surface: rgba(12, 21, 41, 0.78);
    --surface-strong: rgba(17, 29, 54, 0.92);
    --border: rgba(56, 189, 248, 0.20);
    --border-soft: rgba(148, 163, 184, 0.16);
    --text: #F1F5F9;
    --text-sec: #94A3B8;
    --text-muted: #64748B;
    --cyan: #38BDF8;
    --amber: #F59E0B;
    --emerald: #10B981;
    --rose: #F43F5E;
    --indigo: #818CF8;
    --shadow: 0 20px 50px -24px rgba(0, 0, 0, 0.75);
  }}
  [data-mode="paper"] {{
    --bg: #F8FAFC;
    --surface: #FFFFFF;
    --surface-strong: #F1F5F9;
    --border: #CBD5E1;
    --border-soft: #E2E8F0;
    --text: #0F172A;
    --text-sec: #334155;
    --text-muted: #64748B;
    --cyan: #0284C7;
    --amber: #B45309;
    --emerald: #047857;
    --rose: #BE123C;
    --indigo: #4338CA;
    --shadow: 0 10px 30px -18px rgba(15, 23, 42, 0.15);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: var(--font-sans);
    font-size: 13.5px;
    line-height: 1.5;
    min-height: 100vh;
    position: relative;
    overflow-x: hidden;
  }}
  .orbit-backdrop {{
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 0;
    opacity: 0.9;
  }}
  [data-mode="paper"] .orbit-backdrop {{ opacity: 0.16; }}
  .toolbar {{
    position: sticky;
    top: 0;
    z-index: 30;
    backdrop-filter: blur(12px);
    background: rgba(6, 11, 22, 0.84);
    border-bottom: 1px solid var(--border-soft);
    padding: 10px 20px;
  }}
  [data-mode="paper"] .toolbar {{
    background: rgba(248, 250, 252, 0.92);
  }}
  .toolbar-inner {{
    max-width: 1280px;
    margin: 0 auto;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }}
  .toolbar-brand {{
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--cyan);
    letter-spacing: 0.04em;
  }}
  .toolbar-actions {{
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }}
  .btn {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 32px;
    padding: 0 12px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--text);
    font-size: 12px;
    cursor: pointer;
    text-decoration: none;
    transition: border-color 160ms ease, transform 160ms ease;
  }}
  .btn:hover {{ border-color: var(--cyan); transform: translateY(-1px); }}
  .btn-accent {{
    background: rgba(56, 189, 248, 0.16);
    border-color: var(--cyan);
    color: var(--cyan);
    font-weight: 600;
  }}
  .card-shell {{
    position: relative;
    z-index: 1;
    max-width: 1280px;
    margin: 14px auto 22px;
    padding: 20px 24px;
    border-radius: 20px;
    background: var(--surface);
    border: 1px solid var(--border);
    box-shadow: var(--shadow);
    backdrop-filter: blur(16px);
  }}
  .card-header {{
    display: grid;
    grid-template-columns: 1.35fr 1fr;
    gap: 18px;
    align-items: start;
    padding-bottom: 14px;
    border-bottom: 1px solid var(--border-soft);
  }}
  .track-tag {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 4px 10px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: rgba(56, 189, 248, 0.10);
    color: var(--cyan);
    font-family: var(--font-mono);
    font-size: 11px;
  }}
  .card-title {{
    margin: 10px 0 6px;
    font-size: clamp(22px, 2.3vw, 30px);
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1.18;
  }}
  .card-subtitle {{
    margin: 0;
    color: var(--text-sec);
    font-size: 13.5px;
  }}
  .meta-line {{
    margin-top: 10px;
    display: flex;
    gap: 14px;
    flex-wrap: wrap;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--text-muted);
  }}
  .badge-grid {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }}
  .status-badge {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 9px 12px;
    border-radius: 12px;
    border: 1px solid var(--border-soft);
    background: var(--surface-strong);
    font-size: 12px;
    font-weight: 600;
  }}
  .badge-dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    flex-shrink: 0;
  }}
  .status-pass {{ border-color: rgba(16, 185, 129, 0.38); color: var(--emerald); }}
  .status-pass .badge-dot {{ background: var(--emerald); box-shadow: 0 0 8px var(--emerald); }}
  .status-info {{ border-color: rgba(56, 189, 248, 0.38); color: var(--cyan); }}
  .status-info .badge-dot {{ background: var(--cyan); box-shadow: 0 0 8px var(--cyan); }}
  .status-warn {{ border-color: rgba(245, 158, 11, 0.42); color: var(--amber); }}
  .status-warn .badge-dot {{ background: var(--amber); }}
  .status-fail {{ border-color: rgba(244, 63, 94, 0.42); color: var(--rose); }}
  .status-fail .badge-dot {{ background: var(--rose); }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 12px;
    margin: 14px 0;
  }}
  .kpi-card {{
    padding: 14px 16px;
    border-radius: 14px;
    background: var(--surface-strong);
    border: 1px solid var(--border-soft);
    position: relative;
    overflow: hidden;
  }}
  .kpi-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 6px;
  }}
  .kpi-idx {{
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: var(--text-muted);
  }}
  .kpi-bar {{
    width: 28px;
    height: 3px;
    border-radius: 999px;
    background: var(--cyan);
  }}
  .tone-emerald .kpi-bar {{ background: var(--emerald); }}
  .tone-amber .kpi-bar {{ background: var(--amber); }}
  .tone-indigo .kpi-bar {{ background: var(--indigo); }}
  .kpi-value {{
    font-size: 26px;
    font-weight: 700;
    letter-spacing: -0.03em;
    line-height: 1.1;
  }}
  .tabular-nums {{ font-variant-numeric: tabular-nums; }}
  .kpi-label {{
    margin-top: 5px;
    font-size: 12.5px;
    font-weight: 600;
  }}
  .kpi-sub {{
    margin-top: 2px;
    font-size: 11px;
    color: var(--text-muted);
  }}
  .main-grid {{
    display: grid;
    grid-template-columns: 1.25fr 0.95fr;
    gap: 18px;
    align-items: start;
  }}
  .panel {{
    padding: 16px 18px;
    border-radius: 16px;
    background: var(--surface-strong);
    border: 1px solid var(--border-soft);
  }}
  .panel + .panel {{ margin-top: 14px; }}
  .panel-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 12px;
    flex-wrap: wrap;
  }}
  .panel-title {{
    margin: 0;
    font-size: 14px;
    font-weight: 700;
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  .panel-code {{
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--cyan);
  }}
  .table-scroll {{ overflow-x: auto; }}
  .matrix-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 12.5px;
  }}
  .matrix-table th {{
    text-align: left;
    padding: 8px 10px;
    font-size: 11.5px;
    font-weight: 600;
    color: var(--cyan);
    border-bottom: 1px solid var(--border);
    white-space: nowrap;
  }}
  .matrix-table td {{
    padding: 7px 9px;
    border-bottom: 1px solid var(--border-soft);
    color: var(--text-sec);
    vertical-align: top;
  }}
  .matrix-table td:nth-child(4),
  .matrix-table td:nth-child(5) {{
    white-space: nowrap;
  }}
  .matrix-table td.col-strong {{
    color: var(--text);
    font-weight: 600;
  }}
  .matrix-table tbody tr:last-child td {{ border-bottom: none; }}
  .filter-bar {{
    display: inline-flex;
    gap: 6px;
    flex-wrap: wrap;
  }}
  .filter-chip {{
    padding: 3px 9px;
    border-radius: 999px;
    border: 1px solid var(--border-soft);
    background: transparent;
    color: var(--text-sec);
    font-size: 11px;
    cursor: pointer;
  }}
  .filter-chip.is-active {{
    background: rgba(56, 189, 248, 0.16);
    border-color: var(--cyan);
    color: var(--cyan);
    font-weight: 600;
  }}
  .finding-list {{
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .finding-item {{
    padding: 9px 12px;
    border-radius: 12px;
    border: 1px solid var(--border-soft);
    background: rgba(6, 11, 22, 0.35);
  }}
  [data-mode="paper"] .finding-item {{ background: #FFFFFF; }}
  .finding-item.is-hidden {{ display: none; }}
  .finding-head {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
  }}
  .finding-title-wrap {{
    display: flex;
    align-items: center;
    gap: 7px;
    flex-wrap: wrap;
    min-width: 0;
  }}
  .finding-cat {{
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--text-muted);
    white-space: nowrap;
  }}
  .finding-title {{
    margin: 0;
    font-size: 13px;
    font-weight: 600;
  }}
  .finding-right {{
    display: flex;
    align-items: center;
    gap: 8px;
    flex-shrink: 0;
    white-space: nowrap;
  }}
  .finding-metric {{
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: var(--amber);
    font-weight: 600;
  }}
  .finding-summary {{
    margin: 6px 0 0;
    font-size: 12px;
    color: var(--text-sec);
  }}
  .pill {{
    display: inline-flex;
    align-items: center;
    padding: 2px 7px;
    border-radius: 6px;
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 600;
  }}
  .pill-pass {{ background: rgba(16, 185, 129, 0.16); color: var(--emerald); }}
  .pill-info {{ background: rgba(56, 189, 248, 0.16); color: var(--cyan); }}
  .pill-warn {{ background: rgba(245, 158, 11, 0.18); color: var(--amber); }}
  .pill-fail {{ background: rgba(244, 63, 94, 0.18); color: var(--rose); }}
  .anchor-jump {{
    padding: 2px 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--cyan);
    font-family: var(--font-mono);
    font-size: 10.5px;
    cursor: pointer;
  }}
  .trace-list {{
    display: flex;
    flex-direction: column;
    gap: 9px;
  }}
  .trace-drawer {{
    border-radius: 12px;
    border: 1px solid var(--border-soft);
    background: rgba(6, 11, 22, 0.35);
    overflow: hidden;
    transition: border-color 180ms ease;
  }}
  [data-mode="paper"] .trace-drawer {{ background: #FFFFFF; }}
  .trace-drawer.is-highlighted {{
    border-color: var(--amber);
    box-shadow: 0 0 0 1px var(--amber);
  }}
  .trace-drawer summary {{
    list-style: none;
    cursor: pointer;
    padding: 10px 12px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }}
  .trace-drawer summary::-webkit-details-marker {{ display: none; }}
  .trace-sum-left {{
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }}
  .trace-source {{
    font-size: 12px;
    font-weight: 500;
    color: var(--text);
  }}
  .trace-chevron {{
    color: var(--text-muted);
    transition: transform 180ms ease;
  }}
  .trace-drawer[open] .trace-chevron {{ transform: rotate(180deg); }}
  .trace-body {{
    padding: 0 12px 12px;
    border-top: 1px solid var(--border-soft);
  }}
  .trace-quote {{
    margin: 10px 0 6px;
    padding: 8px 10px;
    border-left: 3px solid var(--cyan);
    background: rgba(56, 189, 248, 0.07);
    font-size: 12px;
    color: var(--text-sec);
  }}
  .trace-note {{
    font-size: 11.5px;
    color: var(--text-muted);
  }}
  .empty-state {{
    padding: 16px;
    border-radius: 10px;
    border: 1px dashed var(--border-soft);
    color: var(--text-muted);
    font-size: 12.5px;
  }}
  .card-footer {{
    margin-top: 16px;
    padding-top: 12px;
    border-top: 1px solid var(--border-soft);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--text-muted);
  }}
  @media (max-width: 960px) {{
    .card-header, .main-grid, .kpi-grid {{ grid-template-columns: 1fr; }}
  }}
  /* === @media print 学术期刊白底印刷级 A4/PDF 样式 === */
  @page {{ size: A4 portrait; margin: 12mm; }}
  @media print {{
    body {{
      background: #FFFFFF !important;
      color: #111827 !important;
      font-size: 11pt;
    }}
    .toolbar, .orbit-backdrop, .filter-bar, .anchor-jump, .trace-chevron {{
      display: none !important;
    }}
    .card-shell {{
      margin: 0 !important;
      padding: 0 !important;
      max-width: 100% !important;
      border: none !important;
      box-shadow: none !important;
      background: #FFFFFF !important;
      backdrop-filter: none !important;
    }}
    .panel, .kpi-card, .finding-item, .trace-drawer, .status-badge {{
      background: #FFFFFF !important;
      border-color: #D1D5DB !important;
      color: #111827 !important;
      box-shadow: none !important;
    }}
    .card-subtitle, .finding-summary, .trace-quote, .meta-line, .kpi-sub, .trace-note {{
      color: #374151 !important;
    }}
    .card-header {{
      grid-template-columns: 1.4fr 1fr !important;
    }}
    .kpi-grid {{
      grid-template-columns: repeat(4, 1fr) !important;
      gap: 8px !important;
    }}
    .main-grid {{
      grid-template-columns: 1fr !important;
      gap: 12px !important;
    }}
    /* 顶刊三线表样式 */
    .matrix-table {{
      border-top: 2px solid #111827 !important;
      border-bottom: 2px solid #111827 !important;
    }}
    .matrix-table th {{
      color: #111827 !important;
      border-bottom: 1px solid #111827 !important;
    }}
    .matrix-table td {{
      color: #1F2937 !important;
      border-bottom: 1px solid #E5E7EB !important;
    }}
    .trace-drawer {{ break-inside: avoid; }}
    .kpi-card, .finding-item {{ break-inside: avoid; }}
  }}
</style>
</head>
<body>
  <svg class="orbit-backdrop" viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <defs>
      <radialGradient id="glowCyan" cx="18%" cy="12%" r="48%">
        <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.24" />
        <stop offset="100%" stop-color="#060B16" stop-opacity="0" />
      </radialGradient>
      <radialGradient id="glowAmber" cx="88%" cy="85%" r="44%">
        <stop offset="0%" stop-color="#F59E0B" stop-opacity="0.14" />
        <stop offset="100%" stop-color="#060B16" stop-opacity="0" />
      </radialGradient>
    </defs>
    <rect width="1440" height="900" fill="url(#glowCyan)" />
    <rect width="1440" height="900" fill="url(#glowAmber)" />
    <g fill="none" stroke="#38BDF8" stroke-opacity="0.12">
      <circle cx="1180" cy="140" r="240" stroke-dasharray="6 8" />
      <circle cx="1180" cy="140" r="390" stroke-dasharray="2 10" />
      <circle cx="180" cy="780" r="310" stroke-dasharray="5 9" />
    </g>
  </svg>

  <div class="toolbar">
    <div class="toolbar-inner">
      <span class="toolbar-brand">HACKFLOWS 2026 // ONE-PAGE CASE CARD · PURE OFFLINE</span>
      <div class="toolbar-actions">
        <a href="./index.html" class="btn">完整交互报告</a>
        <button type="button" class="btn" id="toggle-mode-btn">切换学术白底预览</button>
        <button type="button" class="btn" id="toggle-traces-btn">展开全部证据</button>
        <button type="button" class="btn btn-accent" id="print-btn">{print_icon}<span>打印 A4 / PDF</span></button>
      </div>
    </div>
  </div>

  <main class="card-shell">
    <header class="card-header">
      <div>
        <span class="track-tag">{track}</span>
        <h1 class="card-title">{title}</h1>
        <p class="card-subtitle">{subtitle}</p>
        <div class="meta-line">
          <span>底座：{project}</span>
          <span>模式：深空星轨 / 印刷级双模</span>
          <span>渲染：{generated_at}</span>
        </div>
      </div>

      <div class="badge-grid" aria-label="合规与复现红线徽章">
        {badges_html}
      </div>
    </header>

    <section class="kpi-grid" aria-label="核心指标 4 宫格">
      {kpis_html}
    </section>

    <section class="main-grid">
      <div>
        <div class="panel">
          <div class="panel-head">
            <h2 class="panel-title"><span class="panel-code">01 //</span><span>数据对比矩阵</span></h2>
            <span class="panel-code">DETERMINISTIC MATRIX</span>
          </div>
          {matrix_html}
        </div>

        <div class="panel">
          <div class="panel-head">
            <h2 class="panel-title"><span class="panel-code">02 //</span><span>核查发现与客观结论</span></h2>
            <div class="filter-bar" role="tablist" aria-label="按状态筛选核查发现">
              <button type="button" class="filter-chip is-active" data-filter="all">全部</button>
              <button type="button" class="filter-chip" data-filter="pass">通过</button>
              <button type="button" class="filter-chip" data-filter="warn">关注</button>
              <button type="button" class="filter-chip" data-filter="info">说明</button>
            </div>
          </div>
          <div class="finding-list" id="finding-list">
            {findings_html}
          </div>
        </div>
      </div>

      <div>
        <div class="panel">
          <div class="panel-head">
            <h2 class="panel-title"><span class="panel-code">03 //</span><span>原文锚点证据抽屉</span></h2>
            <span class="panel-code">AUDIT TRACE</span>
          </div>
          <div class="trace-list" id="trace-list">
            {traces_html}
          </div>
        </div>
      </div>
    </section>

    <footer class="card-footer">
      <span>report_card_lib v1.0.0 · 100% 内联 CSS/SVG/JS（零外网 CDN）</span>
      <span>支持 @media print 自动切换学术期刊白底三线表排版</span>
    </footer>
  </main>

<script>
(function () {{
  var root = document.documentElement;
  var modeBtn = document.getElementById("toggle-mode-btn");
  var tracesBtn = document.getElementById("toggle-traces-btn");
  var printBtn = document.getElementById("print-btn");

  if (modeBtn) {{
    modeBtn.addEventListener("click", function () {{
      var next = root.getAttribute("data-mode") === "paper" ? "space" : "paper";
      root.setAttribute("data-mode", next);
      modeBtn.textContent = next === "paper" ? "切回深空星轨" : "切换学术白底预览";
    }});
  }}

  var allOpen = false;
  if (tracesBtn) {{
    tracesBtn.addEventListener("click", function () {{
      allOpen = !allOpen;
      var drawers = document.querySelectorAll(".trace-drawer");
      for (var i = 0; i < drawers.length; i++) {{
        drawers[i].open = allOpen;
      }}
      tracesBtn.textContent = allOpen ? "收起全部证据" : "展开全部证据";
    }});
  }}

  if (printBtn) {{
    printBtn.addEventListener("click", function () {{
      var drawers = document.querySelectorAll(".trace-drawer");
      for (var i = 0; i < drawers.length; i++) {{
        drawers[i].open = true;
      }}
      window.print();
    }});
  }}

  window.addEventListener("beforeprint", function () {{
    var drawers = document.querySelectorAll(".trace-drawer");
    for (var i = 0; i < drawers.length; i++) {{
      drawers[i].open = true;
    }}
  }});

  var chips = document.querySelectorAll(".filter-chip");
  for (var c = 0; c < chips.length; c++) {{
    chips[c].addEventListener("click", function (ev) {{
      var target = ev.currentTarget;
      var filter = target.getAttribute("data-filter");
      for (var j = 0; j < chips.length; j++) {{
        chips[j].classList.remove("is-active");
      }}
      target.classList.add("is-active");
      var items = document.querySelectorAll(".finding-item");
      for (var k = 0; k < items.length; k++) {{
        var st = items[k].getAttribute("data-status");
        if (filter === "all" || st === filter) {{
          items[k].classList.remove("is-hidden");
        }} else {{
          items[k].classList.add("is-hidden");
        }}
      }}
    }});
  }}

  var jumps = document.querySelectorAll("[data-jump-anchor]");
  for (var a = 0; a < jumps.length; a++) {{
    jumps[a].addEventListener("click", function (ev) {{
      var anchor = ev.currentTarget.getAttribute("data-jump-anchor");
      var drawers = document.querySelectorAll(".trace-drawer");
      for (var d = 0; d < drawers.length; d++) {{
        drawers[d].classList.remove("is-highlighted");
        if (
          drawers[d].getAttribute("data-trace-id") === anchor ||
          drawers[d].getAttribute("data-trace-anchor") === anchor
        ) {{
          drawers[d].open = true;
          drawers[d].classList.add("is-highlighted");
          drawers[d].scrollIntoView({{ behavior: "smooth", block: "nearest" }});
        }}
      }}
    }});
  }}
}})();
</script>
</body>
</html>
"""
