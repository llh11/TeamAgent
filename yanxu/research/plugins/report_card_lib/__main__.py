"""CLI entry point for report_card_lib."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .renderer import render_bundle


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m report_card_lib",
        description="Render offline-ready report.md, index.html, and one_page_card.html from a bundle JSON.",
    )
    parser.add_argument(
        "--input",
        default="",
        help="Path to input bundle JSON file.",
    )
    parser.add_argument(
        "--out-dir",
        required=True,
        help="Directory where output artifacts will be written.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Use the built-in sample_bundle.json when --input is omitted.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.demo and not args.input:
        input_path = Path(__file__).resolve().parent / "sample_bundle.json"
    elif args.input:
        input_path = Path(args.input)
    else:
        parser.error("必须提供 --input <bundle.json>（或传入 --demo 使用内置样例）")
        return 2

    raw_text = input_path.read_text(encoding="utf-8")
    payload = json.loads(raw_text)
    result = render_bundle(payload, args.out_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
