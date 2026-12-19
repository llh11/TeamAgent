"""cite_verify_lib 命令行入口：python -m cite_verify_lib --input refs.json --out verified.json"""
from __future__ import annotations

import argparse
import json
import sys

from .core import verify_citations


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cite_verify_lib", description="零幻觉文献引用交叉核验")
    parser.add_argument("--input", required=True, help="待核验引用 JSON 文件路径")
    parser.add_argument("--out", required=True, help="核验报告输出 JSON 文件路径")
    parser.add_argument("--local-anchors", dest="local_anchors", help="本地锚点白名单 JSON 文件路径")
    parser.add_argument("--offline", action="store_true", help="离线模式：仅使用缓存，不发起网络请求")
    parser.add_argument("--cache", dest="cache", help="缓存 JSON 文件路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    with open(args.input, "r", encoding="utf-8") as f:
        citations = json.load(f)

    local_anchors = None
    if args.local_anchors:
        with open(args.local_anchors, "r", encoding="utf-8") as f:
            local_anchors = json.load(f)

    result = verify_citations(
        citations,
        local_anchors=local_anchors,
        offline_mode=args.offline,
        cache_path=args.cache,
    )

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")

    summary = result["data"]["summary"]
    print(
        f"ok: {result['ok']} total={summary['total']} verified={summary['verified_count']} "
        f"mismatch={summary['mismatch_count']} unverified={summary['unverified_count']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
