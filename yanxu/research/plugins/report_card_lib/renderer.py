"""Public bundle rendering entry point for report_card_lib."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .card_template import render_one_page_card_html
from .index_template import render_index_html
from .markdown_renderer import render_markdown
from .schema import normalize_payload


def render_bundle(payload: dict[str, Any], out_dir: str) -> dict[str, Any]:
    """Render report.md, index.html, and one_page_card.html into out_dir."""
    normalized = normalize_payload(payload)
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    report_md_path = target_dir / "report.md"
    index_html_path = target_dir / "index.html"
    card_html_path = target_dir / "one_page_card.html"

    report_md_path.write_text(render_markdown(normalized), encoding="utf-8")
    index_html_path.write_text(render_index_html(normalized), encoding="utf-8")
    card_html_path.write_text(render_one_page_card_html(normalized), encoding="utf-8")

    return {
        "ok": True,
        "version": "1.0.0",
        "out_dir": str(target_dir.resolve()),
        "files": {
            "report_md": str(report_md_path.resolve()),
            "index_html": str(index_html_path.resolve()),
            "one_page_card_html": str(card_html_path.resolve()),
        },
        "summary": {
            "title": normalized["title"],
            "badges_count": len(normalized["badges"]),
            "matrix_rows": len(normalized["matrix"]["rows"]),
            "findings_count": len(normalized["findings"]),
            "audit_trace_count": len(normalized["audit_trace"]),
        },
    }
