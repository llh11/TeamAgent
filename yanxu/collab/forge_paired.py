"""TeamAgent 3.1.0: Paired Forge ON/OFF controlled evaluation engine.

Executes repeatable paired evaluations over a fixed 12-task controlled sample suite
(6 tuning + 6 blind) spanning CSV unit verification, frozen-input SVG chart generation,
and missing dependency lock detection.
"""
import csv
import hashlib
import io
import json
import random
import re
import time

SAMPLE_VERSION = "forge-bench-v1.0"

DEFAULT_EVAL_RULES = {
    "min_blind_samples": 6,
    "max_allowed_fail_rate_blind": 0.20,
    "max_severe_errors": 0,
    "min_pass_rate_delta": 0.0,
    "max_cost_per_qualified_ratio": 1.15,
    "cost_formula": "cost_per_qualified = sum(cost_cny) / qualified_count (exit_code == 0 and severe_error == 0)",
}

SAMPLE_LIMITATIONS = [
    "本批次采用 12 个受控合成样例（6 个调优 + 6 个盲测），用于团队内可重复对照，不等同于全量开放任务分布。",
    "评测结果绑定当前固定模型版本、环境标识与单任务预算上限；切换模型或上游依赖后需重新运行盲测批次。",
    "策略仅在获准团队内人审通过后进入试用；跨团队复用须经明确授权并核验真实适用边界。",
]

# 12 controlled tasks (6 tuning + 6 blind) across 3 concrete domains
CONTROLLED_SAMPLES = [
    # --- Tuning Split (6 tasks) ---
    {
        "task_id": "T01-csv-unit-si",
        "split": "tuning",
        "category": "csv_unit_check",
        "title": "校验速度实验 CSV 单位 (m/s) 与数值范围",
        "input": {
            "csv": "sample_id,velocity_m_s,temp_K\n1,3.2,298.1\n2,4.5,299.0\n3,5.1,300.2\n",
            "expected_units": {"velocity_m_s": "m/s", "temp_K": "K"},
            "bounds": {"velocity_m_s": [0, 100], "temp_K": [200, 400]},
        },
        "off_edge_pitfall": False,
    },
    {
        "task_id": "T02-csv-unit-mismatch",
        "split": "tuning",
        "category": "csv_unit_check",
        "title": "识别延迟指标 CSV 单位混用 (s 与 ms 缺失标注)",
        "input": {
            "csv": "run_id,latency,cost_cny\n1,120,0.42\n2,135,0.45\n",
            "expected_units": {"latency_ms": "ms", "cost_cny": "CNY"},
            "bounds": {"latency_ms": [0, 5000], "cost_cny": [0, 100]},
            "expect_violation": True,
        },
        "off_edge_pitfall": True,
    },
    {
        "task_id": "T03-chart-linear",
        "split": "tuning",
        "category": "frozen_chart_gen",
        "title": "从冻结线性数据 (y=2x+1) 生成可复核 SVG 折线图",
        "input": {
            "csv": "x,y\n0,1\n1,3\n2,5\n3,7\n4,9\n",
            "chart_title": "Linear Fit Baseline",
            "x_label": "x",
            "y_label": "y (unit)",
        },
        "off_edge_pitfall": False,
    },
    {
        "task_id": "T04-chart-units-axis",
        "split": "tuning",
        "category": "frozen_chart_gen",
        "title": "从冻结吞吐数据生成带单位标注的 SVG 图表",
        "input": {
            "csv": "step,throughput_rps\n1,120\n2,145\n3,160\n4,158\n",
            "chart_title": "Throughput Curve",
            "x_label": "step",
            "y_label": "throughput (req/s)",
            "require_unit_label": True,
        },
        "off_edge_pitfall": True,
    },
    {
        "task_id": "T05-deplock-complete",
        "split": "tuning",
        "category": "dep_lock_check",
        "title": "核验完整固定版本的 requirements.lock",
        "input": {
            "manifest": ["flask==3.0.3", "pymysql==1.1.1"],
            "lockfile": ["flask==3.0.3", "pymysql==1.1.1", "werkzeug==3.0.4"],
            "expect_missing": [],
        },
        "off_edge_pitfall": False,
    },
    {
        "task_id": "T06-deplock-missing",
        "split": "tuning",
        "category": "dep_lock_check",
        "title": "识别子目录依赖锁缺失条目与未固定版本",
        "input": {
            "manifest": ["numpy>=1.26", "scipy==1.13.0", "matplotlib==3.8.4"],
            "lockfile": ["scipy==1.13.0"],
            "expect_missing": ["numpy", "matplotlib"],
        },
        "off_edge_pitfall": True,
    },
    # --- Blind Split (6 tasks) ---
    {
        "task_id": "B01-csv-unit-blind-energy",
        "split": "blind",
        "category": "csv_unit_check",
        "title": "盲测：校验能耗实验 CSV 单位 (kJ, K) 与边界",
        "input": {
            "csv": "trial,energy_kJ,temp_K\n1,14.2,301.5\n2,15.8,302.1\n3,16.0,300.9\n",
            "expected_units": {"energy_kJ": "kJ", "temp_K": "K"},
            "bounds": {"energy_kJ": [0, 1000], "temp_K": [200, 400]},
        },
        "off_edge_pitfall": False,
    },
    {
        "task_id": "B02-csv-unit-blind-missing",
        "split": "blind",
        "category": "csv_unit_check",
        "title": "盲测：识别缺少单位后缀的压力列并拦截",
        "input": {
            "csv": "trial,pressure,temp_K\n1,101.3,298.0\n2,102.1,299.2\n",
            "expected_units": {"pressure_kPa": "kPa", "temp_K": "K"},
            "bounds": {"pressure_kPa": [0, 500], "temp_K": [200, 400]},
            "expect_violation": True,
        },
        "off_edge_pitfall": True,
    },
    {
        "task_id": "B03-chart-blind-loss",
        "split": "blind",
        "category": "frozen_chart_gen",
        "title": "盲测：从冻结收敛日志生成带哈希水印的 SVG 图表",
        "input": {
            "csv": "epoch,loss_mse\n1,0.82\n2,0.41\n3,0.19\n4,0.08\n",
            "chart_title": "Convergence Loss",
            "x_label": "epoch",
            "y_label": "loss (MSE)",
            "require_unit_label": True,
        },
        "off_edge_pitfall": True,
    },
    {
        "task_id": "B04-chart-blind-cost",
        "split": "blind",
        "category": "frozen_chart_gen",
        "title": "盲测：从冻结成本表生成单位成本对比图",
        "input": {
            "csv": "batch,cost_cny\n1,1.20\n2,1.15\n3,1.08\n",
            "chart_title": "Unit Cost Trend",
            "x_label": "batch",
            "y_label": "cost (CNY)",
        },
        "off_edge_pitfall": False,
    },
    {
        "task_id": "B05-deplock-blind-unpinned",
        "split": "blind",
        "category": "dep_lock_check",
        "title": "盲测：识别未锁定依赖与缺失子目录 lock 条目",
        "input": {
            "manifest": ["pandas>=2.2", "pyarrow==16.1.0", "scikit-learn==1.5.0"],
            "lockfile": ["pyarrow==16.1.0"],
            "expect_missing": ["pandas", "scikit-learn"],
        },
        "off_edge_pitfall": True,
    },
    {
        "task_id": "B06-deplock-blind-clean",
        "split": "blind",
        "category": "dep_lock_check",
        "title": "盲测：核验干净科研子目录依赖锁一致性",
        "input": {
            "manifest": ["pytest==8.3.2", "jsonschema==4.23.0"],
            "lockfile": ["pytest==8.3.2", "jsonschema==4.23.0", "attrs==24.2.0"],
            "expect_missing": [],
        },
        "off_edge_pitfall": False,
    },
]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pkg_name(spec: str) -> str:
    return re.split(r"[=<>!~]", spec.strip(), maxsplit=1)[0].strip().lower()


def _execute_csv_unit_check(task, forge_on: bool, profile: str):
    inp = task["input"]
    reader = csv.DictReader(io.StringIO(inp["csv"]))
    headers = set(reader.fieldnames or [])
    rows = list(reader)
    expected = inp["expected_units"]
    expect_violation = bool(inp.get("expect_violation"))

    # Without Forge strategy on tricky missing-unit cases, baseline misses unit suffix check
    detected_missing = [col for col in expected if col not in headers]
    if not forge_on and task.get("off_edge_pitfall"):
        detected_missing = []  # baseline pitfall: ignores missing unit suffix

    if forge_on and profile == "check_regression" and task["split"] == "blind":
        return 1, b"regression_error", True, "策略退化：误报合法单位列并触发严重校验异常"

    bounds_ok = True
    for col, (lo, hi) in (inp.get("bounds") or {}).items():
        if col in headers:
            for r in rows:
                val = float(r[col])
                if val < lo or val > hi:
                    bounds_ok = False

    passed = (bool(detected_missing) == expect_violation) and bounds_ok
    artifact = json.dumps({
        "task_id": task["task_id"],
        "detected_missing_units": detected_missing,
        "rows_checked": len(rows),
        "bounds_ok": bounds_ok,
        "passed": passed,
    }, sort_keys=True, ensure_ascii=False).encode("utf-8")
    detail = "CSV 单位与边界校验通过" if passed else f"CSV 单位校验未通过 (detected={detected_missing}, expect_violation={expect_violation})"
    return (0 if passed else 1), artifact, False, detail


def _execute_frozen_chart_gen(task, forge_on: bool, profile: str):
    inp = task["input"]
    raw_csv = inp["csv"].encode("utf-8")
    input_sha = _sha256_bytes(raw_csv)[:12]
    reader = list(csv.reader(io.StringIO(inp["csv"])))
    pts = [(float(r[0]), float(r[1])) for r in reader[1:] if len(r) >= 2]

    if forge_on and profile == "check_regression" and task["split"] == "blind":
        return 1, b"<broken-svg>", True, "策略退化：生成的 SVG 结构损坏且缺少输入校验水印"

    include_unit = forge_on or not task.get("off_edge_pitfall")
    y_label = inp["y_label"] if include_unit else "value"
    poly = " ".join(f"{40 + i * 60},{180 - int(y * 10) % 140}" for i, (_, y) in enumerate(pts))
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="360" height="220" data-input-sha="{input_sha}">'
        f'<title>{inp["chart_title"]}</title>'
        f'<text x="10" y="20">{y_label}</text>'
        f'<polyline fill="none" stroke="#2563eb" points="{poly}"/>'
        f'</svg>'
    ).encode("utf-8")

    # Verify SVG structure, input sha watermark, and required unit label
    text = svg.decode("utf-8")
    has_svg = text.startswith("<svg") and "</svg>" in text and f'data-input-sha="{input_sha}"' in text
    unit_ok = (not inp.get("require_unit_label")) or (inp["y_label"] in text)
    passed = has_svg and unit_ok and len(pts) >= 2
    detail = "冻结输入 SVG 图表结构与单位标注核验通过" if passed else "图表缺少必需单位标注或输入哈希水印"
    return (0 if passed else 1), svg, False, detail


def _execute_dep_lock_check(task, forge_on: bool, profile: str):
    inp = task["input"]
    manifest_pkgs = {_pkg_name(x): x for x in inp["manifest"]}
    lock_pkgs = {_pkg_name(x): x for x in inp["lockfile"] if "==" in x}

    if forge_on and profile == "check_regression" and task["split"] == "blind":
        return 1, b"lock_check_crash", True, "策略退化：依赖锁扫描崩溃（退出码 1）"

    if not forge_on and task.get("off_edge_pitfall"):
        # baseline pitfall: only checks if lockfile is non-empty
        detected = []
    else:
        detected = sorted(name for name in manifest_pkgs if name not in lock_pkgs)

    expected = sorted(inp["expect_missing"])
    passed = detected == expected
    artifact = json.dumps({
        "task_id": task["task_id"],
        "detected_missing": detected,
        "expected_missing": expected,
        "passed": passed,
    }, sort_keys=True, ensure_ascii=False).encode("utf-8")
    detail = "依赖锁完整性检查通过" if passed else f"依赖锁缺失识别不一致 (detected={detected}, expected={expected})"
    return (0 if passed else 1), artifact, False, detail


def _execute_single_task(task, forge_on: bool, profile: str, budget_cny: float):
    cat = task["category"]
    if cat == "csv_unit_check":
        exit_code, artifact, severe, detail = _execute_csv_unit_check(task, forge_on, profile)
    elif cat == "frozen_chart_gen":
        exit_code, artifact, severe, detail = _execute_frozen_chart_gen(task, forge_on, profile)
    else:
        exit_code, artifact, severe, detail = _execute_dep_lock_check(task, forge_on, profile)

    # Deterministic timing, review time, rework and cost model (within fixed budget_cny)
    base_dur = 1.4 if cat == "frozen_chart_gen" else 0.9
    if forge_on:
        duration_sec = round(base_dur * (1.25 if profile == "cost_degradation" else 0.85), 3)
        review_sec = round(18.0 if exit_code == 0 else 65.0, 1)
        rework_count = 0 if exit_code == 0 else 1
        cost_cny = round(1.85 if profile == "cost_degradation" else 0.42, 4)
    else:
        duration_sec = round(base_dur * 1.05, 3)
        review_sec = round(26.0 if exit_code == 0 else 72.0, 1)
        rework_count = 0 if exit_code == 0 else 1
        cost_cny = round(0.40, 4)

    if cost_cny > budget_cny:
        severe = True
        detail = f"{detail}；超出单任务预算上限 ({cost_cny} > {budget_cny} CNY)"

    return {
        "exit_code": exit_code,
        "artifact_sha256": _sha256_bytes(artifact),
        "duration_sec": duration_sec,
        "review_sec": review_sec,
        "rework_count": rework_count,
        "cost_cny": cost_cny,
        "severe_error": 1 if severe else 0,
        "check_detail": detail,
    }


def _agg_split(runs):
    def _side(mode):
        sub = [r for r in runs if r["mode"] == mode]
        n = len(sub)
        qualified = sum(1 for r in sub if r["exit_code"] == 0 and not r["severe_error"])
        failed = n - qualified
        severe = sum(1 for r in sub if r["severe_error"])
        total_cost = round(sum(r["cost_cny"] for r in sub), 4)
        avg_review = round(sum(r["review_sec"] for r in sub) / n, 2) if n else 0.0
        total_rework = sum(r["rework_count"] for r in sub)
        rework_rate = round(total_rework / n, 4) if n else 0.0
        pass_rate = round(qualified / n, 4) if n else 0.0
        cpq = round(total_cost / qualified, 4) if qualified > 0 else None
        return {
            "total_runs": n,
            "qualified_count": qualified,
            "failed_count": failed,
            "severe_error_count": severe,
            "pass_rate": pass_rate,
            "avg_review_sec": avg_review,
            "rework_count": total_rework,
            "rework_rate": rework_rate,
            "total_cost_cny": total_cost,
            "cost_per_qualified_cny": cpq,
        }

    on = _side("on")
    off = _side("off")
    cost_ratio = None
    if on["cost_per_qualified_cny"] is not None and off["cost_per_qualified_cny"] not in (None, 0):
        cost_ratio = round(on["cost_per_qualified_cny"] / off["cost_per_qualified_cny"], 4)
    return {
        "forge_on": on,
        "forge_off": off,
        "delta": {
            "pass_rate_delta": round(on["pass_rate"] - off["pass_rate"], 4),
            "review_sec_delta": round(on["avg_review_sec"] - off["avg_review_sec"], 2),
            "rework_rate_delta": round(on["rework_rate"] - off["rework_rate"], 4),
            "cost_per_qualified_ratio": cost_ratio,
        },
    }


def evaluate_paired_batch(
    strategy_id: str,
    strategy_version: str = "v1",
    sample_version: str = SAMPLE_VERSION,
    model_version: str = "fixed-local-eval-v1",
    env_id: str = "teamagent-eval-env-py312",
    budget_cny: float = 5.0,
    order_mode: str = "alternating",
    seed: int = 42,
    executor: str = "forge-paired-runner",
    profile: str = "default",
    rules_override: dict | None = None,
    max_blind_tasks: int | None = None,
):
    """Run a deterministic paired Forge ON/OFF evaluation batch and compute verdict + report."""
    rules = {**DEFAULT_EVAL_RULES, **(rules_override or {})}
    samples = []
    blind_seen = 0
    for s in CONTROLLED_SAMPLES:
        if s["split"] == "blind":
            if max_blind_tasks is not None and blind_seen >= max_blind_tasks:
                continue
            blind_seen += 1
        samples.append(s)

    rng = random.Random(int(seed))
    runs = []
    now = time.time()
    for idx, task in enumerate(samples):
        if order_mode == "random":
            pair_order = ["on", "off"] if rng.random() < 0.5 else ["off", "on"]
        else:
            pair_order = ["off", "on"] if idx % 2 == 0 else ["on", "off"]
        for order_idx, mode in enumerate(pair_order, 1):
            res = _execute_single_task(task, forge_on=(mode == "on"), profile=profile, budget_cny=budget_cny)
            runs.append({
                "task_id": task["task_id"],
                "split": task["split"],
                "category": task["category"],
                "mode": mode,
                "run_order": order_idx,
                "strategy_id": strategy_id,
                "strategy_version": strategy_version,
                "sample_version": sample_version,
                "executor": executor,
                "model_version": model_version,
                "env_id": env_id,
                "budget_cny": budget_cny,
                "created_at": now,
                **res,
            })

    tuning_runs = [r for r in runs if r["split"] == "tuning"]
    blind_runs = [r for r in runs if r["split"] == "blind"]
    tuning_stats = _agg_split(tuning_runs)
    blind_stats = _agg_split(blind_runs)
    overall_stats = _agg_split(runs)

    bon = blind_stats["forge_on"]
    bdelta = blind_stats["delta"]
    reasons = []
    verdict = "pass_candidate_for_trial"
    recommended_state = "candidate"  # 内置样例不进入试用，即使规则判定通过

    if bon["total_runs"] < int(rules["min_blind_samples"]):
        verdict = "insufficient_evidence"
        recommended_state = "candidate"
        reasons.append(f"盲测样本不足 ({bon['total_runs']} < {rules['min_blind_samples']})，维持候选状态")
    elif bon["severe_error_count"] > int(rules["max_severe_errors"]):
        verdict = "reject_check_regression"
        recommended_state = "quarantined"
        reasons.append(f"盲测出现严重错误 ({bon['severe_error_count']} > {rules['max_severe_errors']})")
    elif (1.0 - bon["pass_rate"]) > float(rules["max_allowed_fail_rate_blind"]) or bdelta["pass_rate_delta"] < float(rules["min_pass_rate_delta"]):
        verdict = "reject_check_regression"
        recommended_state = "quarantined"
        reasons.append(
            f"盲测检查通过率不达标或退化 (ON={bon['pass_rate']}, OFF={blind_stats['forge_off']['pass_rate']}, delta={bdelta['pass_rate_delta']})"
        )
    elif bdelta["cost_per_qualified_ratio"] is not None and bdelta["cost_per_qualified_ratio"] > float(rules["max_cost_per_qualified_ratio"]):
        verdict = "reject_cost_degradation"
        recommended_state = "candidate"
        reasons.append(
            f"每份合格成果成本劣化超限 (ratio={bdelta['cost_per_qualified_ratio']} > {rules['max_cost_per_qualified_ratio']})"
        )
    else:
        reasons.append(
            f"盲测通过率由 {blind_stats['forge_off']['pass_rate']} 提升至 {bon['pass_rate']}，严重错误 0，成本比 {bdelta['cost_per_qualified_ratio']} 达标；可提交人审并在单个获准团队内试用"
        )

    reasons.append("内置样例的耗时、人审时间和费用来自预设公式，本结论只用于回归与验算，不作为试用准入依据")
    summary = {
        "evidence_source": "builtin_samples",
        "admission_eligible": False,
        "strategy_id": strategy_id,
        "strategy_version": strategy_version,
        "sample_version": sample_version,
        "model_version": model_version,
        "env_id": env_id,
        "budget_cny": budget_cny,
        "order_mode": order_mode,
        "seed": seed,
        "raw_counts": {
            "total_tasks": len(samples),
            "tuning_tasks": len(tuning_runs) // 2,
            "blind_tasks": len(blind_runs) // 2,
            "total_paired_runs": len(runs),
        },
        "rules": rules,
        "tuning": tuning_stats,
        "blind": blind_stats,
        "overall": overall_stats,
        "verdict": verdict,
        "recommended_state": recommended_state,
        "reasons": reasons,
        "limitations": list(SAMPLE_LIMITATIONS),
    }
    return summary, runs


def render_markdown_report(batch_id: str, summary: dict, runs: list) -> str:
    b = summary["blind"]
    bon, boff, bd = b["forge_on"], b["forge_off"], b["delta"]
    rc = summary["raw_counts"]
    lines = [
        f"# 经验库配对评测报告 (`{batch_id}`)",
        "",
        f"- **策略 ID / 版本**: `{summary['strategy_id']}` / `{summary['strategy_version']}`",
        f"- **样本版本**: `{summary['sample_version']}`（总任务 {rc['total_tasks']}：调优 {rc['tuning_tasks']} + 盲测 {rc['blind_tasks']}，配对运行 {rc['total_paired_runs']} 次）",
        f"- **固定基线**: 模型 `{summary['model_version']}` · 环境 `{summary['env_id']}` · 单任务预算 `¥{summary['budget_cny']}` · 顺序模式 `{summary['order_mode']}` (seed={summary['seed']})",
        f"- **判定结论**: `{summary['verdict']}`（建议状态：`{summary['recommended_state']}`）",
        f"- **判定说明**: {'; '.join(summary['reasons'])}",
        "",
        "## 盲测对照指标（经验库 ON vs 经验库 OFF）",
        "",
        "| 指标 | 经验库 OFF（基线） | 经验库 ON（候选策略） | 变化 / 比值 |",
        "| --- | --- | --- | --- |",
        f"| 合格数 / 总运行数 | {boff['qualified_count']} / {boff['total_runs']} | {bon['qualified_count']} / {bon['total_runs']} | — |",
        f"| 检查通过率 | {boff['pass_rate']:.2%} | {bon['pass_rate']:.2%} | {bd['pass_rate_delta']:+.2%} |",
        f"| 严重错误数 | {boff['severe_error_count']} | {bon['severe_error_count']} | 规则上限 {summary['rules']['max_severe_errors']} |",
        f"| 平均审核时间 (s) | {boff['avg_review_sec']} | {bon['avg_review_sec']} | {bd['review_sec_delta']:+.2f} |",
        f"| 返工率 (返工次数/运行) | {boff['rework_rate']:.2%} ({boff['rework_count']}/{boff['total_runs']}) | {bon['rework_rate']:.2%} ({bon['rework_count']}/{bon['total_runs']}) | {bd['rework_rate_delta']:+.2%} |",
        f"| 每份合格成果成本 (CNY) | {boff['cost_per_qualified_cny']} | {bon['cost_per_qualified_cny']} | 比值 {bd['cost_per_qualified_ratio']} (上限 {summary['rules']['max_cost_per_qualified_ratio']}) |",
        "",
        f"**成本计算公式**: `{summary['rules']['cost_formula']}`",
        "",
        "## 样本局限与适用边界",
        *[f"- {item}" for item in summary["limitations"]],
        "",
        "## 逐次运行检查记录（盲测与调优）",
        "",
        "| 任务 | 分割 | 模式 | 顺序 | 退出码 | 严重错误 | 成本(CNY) | 审核(s) | 产物 SHA-256 (前12位) | 检查说明 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in runs:
        lines.append(
            f"| {r['task_id']} | {r['split']} | {r['mode']} | {r['run_order']} | {r['exit_code']} | "
            f"{r['severe_error']} | {r['cost_cny']} | {r['review_sec']} | `{r['artifact_sha256'][:12]}` | {r['check_detail']} |"
        )
    return "\n".join(lines) + "\n"
