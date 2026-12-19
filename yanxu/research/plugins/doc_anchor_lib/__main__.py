"""doc_anchor_lib 命令行入口：python -m doc_anchor_lib --input <dir> --out <json>"""
from __future__ import annotations

import argparse
import json
import sys

from .core import parse_corpus


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="doc_anchor_lib", description="多文献解析与段落锚点库")
    parser.add_argument("--input", required=True, help="待解析文献目录")
    parser.add_argument("--out", required=True, help="输出 JSON 文件路径")
    parser.add_argument("--max-tokens", dest="max_tokens", type=int, default=800000, help="Token 预算（默认 800000）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    result = parse_corpus(args.input, max_tokens=args.max_tokens)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    summary = result["data"]
    print(
        f"ok: {result['ok']} docs={summary['doc_count']} "
        f"tokens={summary['total_tokens_est']} within_budget={summary['within_budget']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
