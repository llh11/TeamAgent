#!/usr/bin/env python3
"""Repeatable CLI runner for TeamAgent 3.1.0 Forge Paired ON/OFF Evaluation.

Usage:
  python scripts/run_forge_eval.py --strategy-id strat-pilot-csv-lock --strategy-version v1.0
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "hub"), str(ROOT / "shared")]

import forge_paired  # noqa: E402


def main():
    p = argparse.ArgumentParser(description="Run repeatable TeamAgent 3.1.0 Forge paired ON/OFF evaluation")
    p.add_argument("--strategy-id", default="strat-pilot-csv-chart-lock", help="Candidate strategy ID")
    p.add_argument("--strategy-version", default="v1.0", help="Candidate strategy version")
    p.add_argument("--sample-version", default=forge_paired.SAMPLE_VERSION, help="Controlled sample suite version")
    p.add_argument("--model-version", default="fixed-local-eval-v1", help="Pinned model version")
    p.add_argument("--env-id", default="teamagent-eval-env-py312", help="Pinned environment identifier")
    p.add_argument("--budget-cny", type=float, default=5.0, help="Per-task budget ceiling (CNY)")
    p.add_argument("--order-mode", choices=("alternating", "random"), default="alternating")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--profile", choices=("default", "check_regression", "cost_degradation"), default="default")
    p.add_argument("--max-blind-tasks", type=int, default=None)
    p.add_argument("--out-json", default="", help="Optional path to save full JSON result")
    p.add_argument("--out-md", default="", help="Optional path to save Markdown report")
    args = p.parse_args()

    summary, runs = forge_paired.evaluate_paired_batch(
        strategy_id=args.strategy_id,
        strategy_version=args.strategy_version,
        sample_version=args.sample_version,
        model_version=args.model_version,
        env_id=args.env_id,
        budget_cny=args.budget_cny,
        order_mode=args.order_mode,
        seed=args.seed,
        executor="cli:run_forge_eval.py",
        profile=args.profile,
        max_blind_tasks=args.max_blind_tasks,
    )
    batch_id = f"cli-{args.strategy_id}-{args.strategy_version}-{args.profile}"
    md = forge_paired.render_markdown_report(batch_id, summary, runs)

    if args.out_json:
        Path(args.out_json).write_text(json.dumps({"batch_id": batch_id, "summary": summary, "runs": runs}, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.out_md:
        Path(args.out_md).write_text(md, encoding="utf-8")

    print(md)


if __name__ == "__main__":
    main()
