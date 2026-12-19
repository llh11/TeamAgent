"""CLI entry point: ``python -m numeric_audit_lib --input chunks.json --out audit.json``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .audit import audit_document


def _load_input(path: str) -> tuple[list[Any], Any]:
    if path == "-":
        raw = sys.stdin.read()
    else:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"input file not found: {path}")
        raw = p.read_text(encoding="utf-8")
    data = json.loads(raw)
    if isinstance(data, list):
        return data, None
    if isinstance(data, dict):
        chunks = data.get("chunks")
        if chunks is None:
            chunks = data.get("paragraphs") or data.get("items") or []
        draft = data.get("draft_findings")
        if draft is None:
            draft = data.get("draft_comment")
        if draft is None:
            draft = data.get("draft")
        return chunks, draft
    raise ValueError("input JSON must be a list of chunks or an object with a 'chunks' field")


def _load_draft(path: str) -> Any:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"draft file not found: {path}")
    raw = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return raw


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m numeric_audit_lib",
        description=(
            "Deterministic statistical audit (sample_size_sum, percentage_closure, "
            "grim_consistency, pvalue_range, cross_table_text_mismatch) with a "
            "neutral-wording red-line gate."
        ),
    )
    parser.add_argument("--input", required=True, help="Path to chunks JSON file (or '-' for stdin)")
    parser.add_argument("--out", required=True, help="Path to write the audit JSON report")
    parser.add_argument(
        "--draft",
        default=None,
        help="Optional path to reviewer draft findings (plain text or JSON)",
    )
    parser.add_argument("--indent", type=int, default=2, help="JSON indent (default: 2)")
    parser.add_argument("--version", action="version", version=f"numeric_audit_lib {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        chunks, embedded_draft = _load_input(args.input)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
        return 2  # pragma: no cover

    draft = embedded_draft
    if args.draft is not None:
        try:
            draft = _load_draft(args.draft)
        except OSError as exc:
            parser.error(str(exc))
            return 2  # pragma: no cover

    report = audit_document(chunks, draft_findings=draft)
    out_path = Path(args.out)
    if out_path.parent and str(out_path.parent) not in ("", "."):
        out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=args.indent) + "\n", encoding="utf-8"
    )

    summary = report["summary"]
    print(
        json.dumps(
            {
                "ok": True,
                "out": str(out_path),
                "total_checks": summary["total_checks"],
                "flagged_count": summary["flagged_count"],
                "forbidden_hits_after": summary["forbidden_hits_after"],
                "neutrality_passed": summary["neutrality_passed"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
