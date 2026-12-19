"""Offline interactive multi-tab report HTML template (index.html)."""

from __future__ import annotations

import re
from typing import Any

from .schema import esc


def _render_safe_outline_html(markdown_text: str) -> str:
    """Convert outline_markdown to safe escaped HTML without allowing raw HTML/XSS."""
    lines = markdown_text.splitlines()
    blocks: list[str] = []
    in_list = False

    def format_inline(raw: str) -> str:
        escaped = esc(raw)
        return re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            if in_list:
                blocks.append("</ul>")
                in_list = False
            continue

        if stripped.startswith("- ") or stripped.startswith("* "):
            if not in_list:
                blocks.append('<ul class="outline-ul">')
                in_list = True
            blocks.append(f"<li>{format_inline(stripped[2:])}</li>")
            continue

        if in_list:
            blocks.append("</ul>")
            in_list = False

        if stripped.startswith("### "):
            blocks.append(f'<h4 class="outline-h4">{format_inline(stripped[4:])}</h4>')
        elif stripped.startswith("## "):
            blocks.append(f'<h3 class="outline-h3">{format_inline(stripped[3:])}</h3>')
        elif stripped.startswith("# "):
            blocks.append(f'<h2 class="outline-h2">{format_inline(stripped[2:])}</h2>')
        elif stripped.startswith("> "):
            blocks.append(f'<blockquote class="outline-quote">{format_inline(stripped[2:])}</blockquote>')
        elif stripped == "---":
            blocks.append('<hr class="outline-hr" />')
        else:
            blocks.append(f'<p class="outline-p">{format_inline(stripped)}</p>')

    if in_list:
        blocks.append("</ul>")
    return "\n".join(blocks)


def render_index_html(data: dict[str, Any]) -> str:
    """Render full interactive offline HTML report (theme toggle, tabs, status filter, trace drawers)."""
    title = esc(data["title"])
    subtitle = esc(data["subtitle"])
    project = esc(data["meta"]["project"])
    track = esc(data["meta"]["track"])
    generated_at = esc(data["meta"]["generated_at"])

    badges_html = "".join(
        f'<span class="badge badge-{esc(b["status"])}">{esc(b["label"])}</span>'
        for b in data["badges"]
    )
    kpis_html = "".join(
        f'<div class="kpi-box tone-{esc(k["tone"])}">'
        f'<div class="kpi-val tabular-nums">{esc(k["value"])}</div>'
        f'<div class="kpi-lbl">{esc(k["label"])}</div>'
        f'<div class="kpi-sub">{esc(k["subtext"])}</div>'
        "</div>"
        for k in data["kpis"]
    )

    cols = data["matrix"]["columns"]
    rows = data["matrix"]["rows"]
    if cols and rows:
        ths = "".join(f"<th>{esc(c)}</th>" for c in cols)
        trs = "".join(
            "<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>"
            for row in rows
        )
        matrix_html = (
            '<div class="table-wrap"><table class="data-table">'
            f"<thead><tr>{ths}</tr></thead><tbody>{trs}</tbody>"
            "</table></div>"
        )
    else:
        matrix_html = '<div class="empty">暂无对比矩阵记录。</div>'

    if data["findings"]:
        findings_html = "".join(
            f'<article class="finding-card" data-status="{esc(f["status"])}" '
            f'data-search="{esc((f["id"] + " " + f["title"] + " " + f["category"] + " " + f["summary"]).lower())}">'
            '<div class="finding-top">'
            f'<span class="pill pill-{esc(f["status"])}">{esc(f["id"])} · {esc(f["status"]).upper()}</span>'
            f'<span class="cat-tag">{esc(f["category"])}</span>'
            + (f'<span class="metric-tag tabular-nums">{esc(f["metric"])}</span>' if f["metric"] else "")
            + "</div>"
            + f'<h3 class="finding-title">{esc(f["title"])}</h3>'
            + (f'<p class="finding-desc">{esc(f["summary"])}</p>' if f["summary"] else "")
            + (
                f'<button type="button" class="jump-trace-btn" data-anchor="{esc(f["anchor_id"])}">查看原文锚点 {esc(f["anchor_id"])}</button>'
                if f["anchor_id"]
                else ""
            )
            + "</article>"
            for f in data["findings"]
        )
    else:
        findings_html = '<div class="empty">暂无核查发现记录。</div>'

    if data["audit_trace"]:
        traces_html = "".join(
            f'<details class="trace-item" data-id="{esc(t["id"])}" data-anchor="{esc(t["anchor"])}"'
            + (" open" if idx == 0 else "")
            + ">"
            + "<summary>"
            + f'<span class="pill pill-{esc(t["status"])}">{esc(t["anchor"])}</span>'
            + f'<span class="trace-src">{esc(t["source"])}</span>'
            + "</summary>"
            + '<div class="trace-content">'
            + (f'<blockquote class="trace-quote">{esc(t["quote"])}</blockquote>' if t["quote"] else "")
            + (f'<div class="trace-note">核验说明：{esc(t["note"])}</div>' if t["note"] else "")
            + "</div></details>"
            for idx, t in enumerate(data["audit_trace"])
        )
    else:
        traces_html = '<div class="empty">暂无原文锚点证据。</div>'

    outline_html = _render_safe_outline_html(data["outline_markdown"])

    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="dark">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{title} · 交互式离线报告</title>
<style>
  :root {{
    --font-sans: "Inter", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
    --font-mono: "JetBrains Mono", "SFMono-Regular", Consolas, monospace;
    --bg: #060B16;
    --surface: #0C1529;
    --surface-2: #111E38;
    --border: rgba(56, 189, 248, 0.20);
    --border-soft: rgba(148, 163, 184, 0.16);
    --text: #F1F5F9;
    --text-sec: #94A3B8;
    --cyan: #38BDF8;
    --amber: #F59E0B;
    --emerald: #10B981;
    --rose: #F43F5E;
    --indigo: #818CF8;
  }}
  [data-theme="light"] {{
    --bg: #F8FAFC;
    --surface: #FFFFFF;
    --surface-2: #F1F5F9;
    --border: #CBD5E1;
    --border-soft: #E2E8F0;
    --text: #0F172A;
    --text-sec: #475569;
    --cyan: #0284C7;
    --amber: #B45309;
    --emerald: #047857;
    --rose: #BE123C;
    --indigo: #4338CA;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: var(--font-sans);
    font-size: 14px;
    line-height: 1.6;
  }}
  .topbar {{
    position: sticky;
    top: 0;
    z-index: 20;
    background: var(--surface);
    border-bottom: 1px solid var(--border-soft);
    padding: 12px 24px;
  }}
  .topbar-inner, .wrap {{
    max-width: 1320px;
    margin: 0 auto;
  }}
  .topbar-inner {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }}
  .brand {{
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--cyan);
  }}
  .actions {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .btn {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 13px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--surface-2);
    color: var(--text);
    font-size: 12.5px;
    cursor: pointer;
    text-decoration: none;
  }}
  .btn:hover {{ border-color: var(--cyan); }}
  .wrap {{ padding: 24px 24px 48px; }}
  .hero {{
    padding: 24px;
    border-radius: 18px;
    background: var(--surface);
    border: 1px solid var(--border);
  }}
  .hero-meta {{
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: var(--cyan);
  }}
  h1 {{ margin: 8px 0; font-size: clamp(24px, 2.5vw, 34px); line-height: 1.18; }}
  .subtitle {{ margin: 0; color: var(--text-sec); }}
  .badges {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }}
  .badge {{
    padding: 5px 11px;
    border-radius: 999px;
    border: 1px solid var(--border-soft);
    background: var(--surface-2);
    font-size: 12px;
    font-weight: 600;
  }}
  .badge-pass {{ color: var(--emerald); border-color: rgba(16, 185, 129, 0.35); }}
  .badge-info {{ color: var(--cyan); border-color: rgba(56, 189, 248, 0.35); }}
  .badge-warn {{ color: var(--amber); border-color: rgba(245, 158, 11, 0.35); }}
  .badge-fail {{ color: var(--rose); border-color: rgba(244, 63, 94, 0.35); }}
  .kpis {{
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 14px;
    margin: 18px 0;
  }}
  .kpi-box {{
    padding: 16px;
    border-radius: 14px;
    background: var(--surface);
    border: 1px solid var(--border-soft);
  }}
  .kpi-val {{ font-size: 26px; font-weight: 700; }}
  .tabular-nums {{ font-variant-numeric: tabular-nums; }}
  .kpi-lbl {{ font-weight: 600; margin-top: 4px; }}
  .kpi-sub {{ font-size: 12px; color: var(--text-sec); }}
  .tabs {{
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    margin: 18px 0 14px;
  }}
  .tab-btn {{
    padding: 8px 16px;
    border-radius: 999px;
    border: 1px solid var(--border-soft);
    background: var(--surface);
    color: var(--text-sec);
    cursor: pointer;
    font-size: 13px;
  }}
  .tab-btn.is-active {{
    background: rgba(56, 189, 248, 0.16);
    border-color: var(--cyan);
    color: var(--cyan);
    font-weight: 600;
  }}
  .tab-panel {{ display: none; }}
  .tab-panel.is-active {{ display: block; }}
  .card {{
    padding: 20px;
    border-radius: 16px;
    background: var(--surface);
    border: 1px solid var(--border-soft);
  }}
  .table-wrap {{ overflow-x: auto; }}
  .data-table {{ width: 100%; border-collapse: collapse; }}
  .data-table th, .data-table td {{
    padding: 10px 12px;
    text-align: left;
    border-bottom: 1px solid var(--border-soft);
  }}
  .data-table th {{ color: var(--cyan); font-size: 12.5px; border-bottom-color: var(--border); }}
  .controls {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 14px;
    flex-wrap: wrap;
  }}
  .filter-pills {{ display: flex; gap: 6px; flex-wrap: wrap; }}
  .f-pill {{
    padding: 5px 12px;
    border-radius: 999px;
    border: 1px solid var(--border-soft);
    background: var(--surface-2);
    color: var(--text-sec);
    cursor: pointer;
    font-size: 12px;
  }}
  .f-pill.is-active {{ border-color: var(--cyan); color: var(--cyan); font-weight: 600; }}
  .search-box {{
    padding: 7px 12px;
    border-radius: 999px;
    border: 1px solid var(--border-soft);
    background: var(--surface-2);
    color: var(--text);
    min-width: 240px;
  }}
  .findings-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }}
  .finding-card {{
    padding: 14px;
    border-radius: 12px;
    background: var(--surface-2);
    border: 1px solid var(--border-soft);
  }}
  .finding-card.is-hidden {{ display: none; }}
  .finding-top {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .pill {{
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
  .cat-tag {{ font-size: 11.5px; color: var(--text-sec); }}
  .metric-tag {{ margin-left: auto; font-family: var(--font-mono); color: var(--amber); font-size: 12px; }}
  .finding-title {{ margin: 8px 0 4px; font-size: 15px; }}
  .finding-desc {{ margin: 0 0 10px; font-size: 13px; color: var(--text-sec); }}
  .jump-trace-btn {{
    padding: 4px 10px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--cyan);
    font-size: 12px;
    cursor: pointer;
  }}
  .trace-item {{
    border: 1px solid var(--border-soft);
    border-radius: 12px;
    background: var(--surface-2);
    margin-bottom: 10px;
  }}
  .trace-item.is-focus {{ border-color: var(--amber); box-shadow: 0 0 0 1px var(--amber); }}
  .trace-item summary {{
    cursor: pointer;
    padding: 12px 14px;
    display: flex;
    align-items: center;
    gap: 10px;
    font-weight: 600;
  }}
  .trace-content {{ padding: 0 14px 14px; border-top: 1px solid var(--border-soft); }}
  .trace-quote {{
    margin: 10px 0 6px;
    padding: 8px 12px;
    border-left: 3px solid var(--cyan);
    color: var(--text-sec);
  }}
  .trace-note {{ font-size: 12.5px; color: var(--text-sec); }}
  .outline-box code {{
    padding: 2px 6px;
    border-radius: 5px;
    background: var(--surface-2);
    font-family: var(--font-mono);
    font-size: 12px;
  }}
  .empty {{ padding: 20px; color: var(--text-sec); border: 1px dashed var(--border-soft); border-radius: 12px; }}
  @media (max-width: 900px) {{
    .kpis, .findings-grid {{ grid-template-columns: 1fr; }}
  }}
  @media print {{
    .topbar, .tabs, .controls {{ display: none !important; }}
    .tab-panel {{ display: block !important; margin-bottom: 16px; }}
    body {{ background: #FFFFFF; color: #111827; }}
    .card, .hero, .kpi-box, .finding-card, .trace-item {{ background: #FFFFFF; border-color: #D1D5DB; }}
  }}
</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <span class="brand">{track} · {project} · {generated_at}</span>
      <div class="actions">
        <a href="./one_page_card.html" class="btn">打开一页案例卡</a>
        <button type="button" class="btn" id="theme-toggle">切换深浅主题</button>
        <button type="button" class="btn" id="print-report" data-action="print-card">打印报告</button>
      </div>
    </div>
  </header>

  <main class="wrap">
    <section class="hero">
      <div class="hero-meta">REPORT_CARD_LIB // OFFLINE INTERACTIVE REPORT</div>
      <h1>{title}</h1>
      <p class="subtitle">{subtitle}</p>
      <div class="badges">{badges_html}</div>
    </section>

    <section class="kpis">{kpis_html}</section>

    <nav class="tabs" role="tablist">
      <button type="button" class="tab-btn is-active" data-tab="matrix">对比矩阵总览</button>
      <button type="button" class="tab-btn" data-tab="findings">核查发现 ({len(data["findings"])})</button>
      <button type="button" class="tab-btn" data-tab="traces">原文锚点审计 ({len(data["audit_trace"])})</button>
      <button type="button" class="tab-btn" data-tab="outline">报告大纲</button>
    </nav>

    <section class="tab-panel is-active card" data-panel="matrix">
      {matrix_html}
    </section>

    <section class="tab-panel card" data-panel="findings">
      <div class="controls">
        <div class="filter-pills">
          <button type="button" class="f-pill is-active" data-status-filter="all">全部</button>
          <button type="button" class="f-pill" data-status-filter="pass">通过</button>
          <button type="button" class="f-pill" data-status-filter="warn">关注</button>
          <button type="button" class="f-pill" data-status-filter="info">说明</button>
        </div>
        <input type="search" id="finding-search" class="search-box" placeholder="按关键词检索发现项..." />
      </div>
      <div class="findings-grid">{findings_html}</div>
    </section>

    <section class="tab-panel card" data-panel="traces">
      <div class="controls">
        <span style="color: var(--text-sec); font-size: 13px;">点击展开任意原文锚点，核验具体引文与页码段落位置</span>
        <button type="button" class="btn" id="expand-all-traces">展开 / 收起全部</button>
      </div>
      <div id="traces-container">{traces_html}</div>
    </section>

    <section class="tab-panel card outline-box" data-panel="outline">
      {outline_html}
    </section>
  </main>

<script>
(function () {{
  var root = document.documentElement;
  var themeBtn = document.getElementById("theme-toggle");
  if (themeBtn) {{
    themeBtn.addEventListener("click", function () {{
      var next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
      root.setAttribute("data-theme", next);
    }});
  }}
  var printBtn = document.getElementById("print-report");
  if (printBtn) {{
    printBtn.addEventListener("click", function () {{
      window.print();
    }});
  }}

  var tabBtns = document.querySelectorAll(".tab-btn");
  var panels = document.querySelectorAll(".tab-panel");
  function activateTab(tabName) {{
    for (var i = 0; i < tabBtns.length; i++) {{
      tabBtns[i].classList.toggle("is-active", tabBtns[i].getAttribute("data-tab") === tabName);
    }}
    for (var j = 0; j < panels.length; j++) {{
      panels[j].classList.toggle("is-active", panels[j].getAttribute("data-panel") === tabName);
    }}
  }}
  for (var t = 0; t < tabBtns.length; t++) {{
    tabBtns[t].addEventListener("click", function (ev) {{
      activateTab(ev.currentTarget.getAttribute("data-tab"));
    }});
  }}

  var currentStatus = "all";
  var searchInput = document.getElementById("finding-search");
  function applyFindingFilter() {{
    var q = searchInput ? searchInput.value.trim().toLowerCase() : "";
    var cards = document.querySelectorAll(".finding-card");
    for (var i = 0; i < cards.length; i++) {{
      var st = cards[i].getAttribute("data-status");
      var text = cards[i].getAttribute("data-search") || "";
      var okStatus = currentStatus === "all" || st === currentStatus;
      var okSearch = !q || text.indexOf(q) !== -1;
      cards[i].classList.toggle("is-hidden", !(okStatus && okSearch));
    }}
  }}
  var fPills = document.querySelectorAll("[data-status-filter]");
  for (var p = 0; p < fPills.length; p++) {{
    fPills[p].addEventListener("click", function (ev) {{
      currentStatus = ev.currentTarget.getAttribute("data-status-filter");
      for (var j = 0; j < fPills.length; j++) {{
        fPills[j].classList.toggle("is-active", fPills[j] === ev.currentTarget);
      }}
      applyFindingFilter();
    }});
  }}
  if (searchInput) {{
    searchInput.addEventListener("input", applyFindingFilter);
  }}

  var jumpBtns = document.querySelectorAll(".jump-trace-btn");
  for (var b = 0; b < jumpBtns.length; b++) {{
    jumpBtns[b].addEventListener("click", function (ev) {{
      var anchor = ev.currentTarget.getAttribute("data-anchor");
      activateTab("traces");
      var items = document.querySelectorAll(".trace-item");
      for (var k = 0; k < items.length; k++) {{
        items[k].classList.remove("is-focus");
        if (
          items[k].getAttribute("data-id") === anchor ||
          items[k].getAttribute("data-anchor") === anchor
        ) {{
          items[k].open = true;
          items[k].classList.add("is-focus");
          items[k].scrollIntoView({{ behavior: "smooth", block: "nearest" }});
        }}
      }}
    }});
  }}

  var expandBtn = document.getElementById("expand-all-traces");
  var expanded = false;
  if (expandBtn) {{
    expandBtn.addEventListener("click", function () {{
      expanded = !expanded;
      var items = document.querySelectorAll(".trace-item");
      for (var i = 0; i < items.length; i++) {{
        items[i].open = expanded;
      }}
    }});
  }}
}})();
</script>
</body>
</html>
"""
