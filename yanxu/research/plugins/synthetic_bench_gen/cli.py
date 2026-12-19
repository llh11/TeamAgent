"""CLI entry point: ``python -m synthetic_bench_gen --out-dir bench_data/``."""

from __future__ import annotations

import argparse
import json

from . import __version__
from .generator import generate_bench


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m synthetic_bench_gen",
        description=(
            "Generate a deterministic, copyright-free blind benchmark pack: "
            "clean_paper.pdf, trapped_paper.pdf (+ ground_truth.json), private_dataset.csv."
        ),
    )
    parser.add_argument(
        "--out-dir",
        default="bench_data",
        help="Output directory (default: bench_data)",
    )
    parser.add_argument("--version", action="version", version=f"synthetic_bench_gen {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    manifest = generate_bench(args.out_dir)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
