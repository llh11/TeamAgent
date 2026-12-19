"""CLI for privacy_vault_lib."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import compare_param_runs, restore_payload, sanitize_payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m privacy_vault_lib")
    sub = parser.add_subparsers(dest="command", required=True)
    sanitize = sub.add_parser("sanitize")
    sanitize.add_argument("--input", required=True)
    sanitize.add_argument("--out", required=True)
    restore = sub.add_parser("restore")
    restore.add_argument("--input", required=True)
    restore.add_argument("--out", required=True)
    compare = sub.add_parser("compare")
    compare.add_argument("--input", required=True)
    compare.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    source = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if args.command == "sanitize":
        if isinstance(source, dict):
            result = sanitize_payload(source.get("text", ""), source.get("tables"), source.get("custom_terms"),
                                      source.get("local_llm_base_url"), source.get("local_llm_model"))
        else:
            result = sanitize_payload(source)
    elif args.command == "restore":
        result = restore_payload(source.get("masked_text", source.get("text", "")), source.get("vault", {}))
    else:
        result = compare_param_runs(source.get("run_a", {}), source.get("run_b", {}))
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
