"""科研版 2.7.0 CPU 可复现实验：固定合成样例、子目录依赖校验、干净环境复跑与三阶段状态。"""
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time

from flask import Blueprint, g, request

import humans
import papers
import paper_work
import object_blobs
import store
from auth import fail, member_required, ok

bp = Blueprint('paper_repro', __name__)

SAMPLE_CSV = "x,y\n" + "\n".join(f"{x},{2 * x + 1}" for x in range(10)) + "\n"
SAMPLE_CSV_SHA256 = hashlib.sha256(SAMPLE_CSV.encode("utf-8")).hexdigest()

DEFAULT_METRIC_SPECS = {
    "n": {"expected": 10, "exact": True, "unit": "count"},
    "slope": {"expected": 2.0, "abs_tol": 1e-8, "unit": "y/x"},
    "intercept": {"expected": 1.0, "abs_tol": 1e-8, "unit": "y"},
    "mae": {"expected": 0.0, "abs_tol": 1e-8, "unit": "y"},
}

SAMPLE_REQUIREMENTS_LOCK = (
    "# TeamAgent 2.7.0 CPU synthetic experiment dependency lock\n"
    "# runtime: python>=3.10 (stdlib-only, deterministic CPU)\n"
)

RUN_EXPERIMENT_PY = r'''#!/usr/bin/env python3
"""TeamAgent 2.7.0 CPU synthetic linear-regression experiment entrypoint.

Reads a CSV (default: data/linear_sample.csv with x=0..9, y=2x+1),
verifies data SHA-256 and subdirectory dependency locks, computes OLS fit,
and writes results.json, run.log, and figure.svg.
"""
import argparse
import csv
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import random
import re
import sys
import time


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_lock_deps(base_dir: Path) -> list:
    missing = []
    for fname in ("requirements.lock", "requirements.txt"):
        p = base_dir / fname
        if not p.is_file():
            continue
        for raw in p.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("-"):
                continue
            pkg = re.split(r"[=<>!~;\s\[]", line, maxsplit=1)[0].strip()
            if not pkg:
                continue
            try:
                importlib.metadata.version(pkg)
            except importlib.metadata.PackageNotFoundError:
                missing.append(line)
    return missing


def render_svg(xs, ys, slope, intercept, mae, out_path: Path):
    w, h, pad = 560, 340, 48
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    dx = (max_x - min_x) or 1.0
    dy = (max_y - min_y) or 1.0
    sx = lambda v: pad + (v - min_x) / dx * (w - 2 * pad)
    sy = lambda v: h - pad - (v - min_y) / dy * (h - 2 * pad)
    x0, x1 = min_x, max_x
    y0, y1 = slope * x0 + intercept, slope * x1 + intercept
    pts = "\n".join(
        f'  <circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="4.5" fill="#18304f"/>'
        for x, y in zip(xs, ys)
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">\n'
        f'  <rect width="100%" height="100%" fill="#ffffff"/>\n'
        f'  <text x="{w/2:.0f}" y="24" text-anchor="middle" font-family="sans-serif" font-size="14" font-weight="bold" fill="#18304f">'
        f'Linear Fit: y = {slope:.4g}x + {intercept:.4g} (n={len(xs)}, MAE={mae:.2e})</text>\n'
        f'  <line x1="{pad}" y1="{h-pad}" x2="{w-pad}" y2="{h-pad}" stroke="#6b7280" stroke-width="1.5"/>\n'
        f'  <line x1="{pad}" y1="{pad}" x2="{pad}" y2="{h-pad}" stroke="#6b7280" stroke-width="1.5"/>\n'
        f'  <line x1="{sx(x0):.1f}" y1="{sy(y0):.1f}" x2="{sx(x1):.1f}" y2="{sy(y1):.1f}" stroke="#2563eb" stroke-width="2.5"/>\n'
        f'{pts}\n'
        f'  <text x="{w/2:.0f}" y="{h-12}" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#4b5563">x</text>\n'
        f'  <text x="16" y="{h/2:.0f}" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#4b5563" transform="rotate(-90 16 {h/2:.0f})">y</text>\n'
        f'</svg>\n'
    )
    out_path.write_text(svg, encoding="utf-8")


def main():
    base_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Run deterministic CPU linear regression sample")
    parser.add_argument("--spec", default=str(base_dir / "experiment.json"))
    parser.add_argument("--data", default="")
    parser.add_argument("--out", default=str(base_dir))
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--repeats", type=int, default=None)
    args = parser.parse_args()

    spec_path = Path(args.spec)
    spec = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.is_file() else {}
    params = dict(spec.get("params") or {})
    seed = args.seed if args.seed is not None else int(params.get("seed", 42))
    repeats = max(1, args.repeats if args.repeats is not None else int(params.get("repeats", 1)))
    data_version = str(params.get("data_version") or spec.get("data_version") or "v1.0")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    log_lines = []

    def log(msg):
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
        log_lines.append(line)
        print(line)

    t0 = time.perf_counter()
    log(f"Starting CPU experiment: python={platform.python_version()}, platform={platform.platform()}, seed={seed}, repeats={repeats}")

    missing_deps = check_lock_deps(base_dir)
    if missing_deps:
        log(f"ERROR missing dependencies: {', '.join(missing_deps)}")
        (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        sys.exit(3)

    if args.data:
        data_path = Path(args.data)
    else:
        rel_data = spec.get("data_relpath") or "data/linear_sample.csv"
        data_path = base_dir / rel_data
    if not data_path.is_file():
        log(f"ERROR data file not found: {data_path}")
        (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        sys.exit(2)

    actual_sha = sha256_file(data_path)
    expected_sha = str(spec.get("data_sha256") or "").strip()
    log(f"Data file: {data_path.name}, sha256={actual_sha}")
    if expected_sha and actual_sha != expected_sha:
        log(f"ERROR data checksum mismatch: expected={expected_sha}, actual={actual_sha}")
        (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        sys.exit(2)

    xs, ys = [], []
    with data_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            xs.append(float(row["x"]))
            ys.append(float(row["y"]))
    n = len(xs)
    if n < 2:
        log(f"ERROR insufficient samples: n={n}")
        (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        sys.exit(4)

    rng = random.Random(seed)
    slope = intercept = mae = 0.0
    for _ in range(repeats):
        _ = rng.random()
        mx = sum(xs) / n
        my = sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        slope = sxy / sxx
        intercept = my - slope * mx
        mae = sum(abs(y - (slope * x + intercept)) for x, y in zip(xs, ys)) / n

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    fig_path = out_dir / "figure.svg"
    render_svg(xs, ys, slope, intercept, mae, fig_path)
    fig_sha = sha256_file(fig_path)

    metric_specs = spec.get("metrics") or {}
    results = {
        "n": n,
        "slope": slope,
        "intercept": intercept,
        "mae": mae,
        "metrics": {
            "n": {"value": n, "unit": (metric_specs.get("n") or {}).get("unit", "count")},
            "slope": {"value": slope, "unit": (metric_specs.get("slope") or {}).get("unit", "y/x")},
            "intercept": {"value": intercept, "unit": (metric_specs.get("intercept") or {}).get("unit", "y")},
            "mae": {"value": mae, "unit": (metric_specs.get("mae") or {}).get("unit", "y")},
        },
        "data_version": data_version,
        "data_sha256": actual_sha,
        "seed": seed,
        "repeats": repeats,
        "env_id": spec.get("env_id") or f"python-{platform.python_version()}-stdlib",
        "python_version": platform.python_version(),
        "entrypoint": spec.get("entrypoint") or "run_experiment.py",
        "figure": {"path": "figure.svg", "sha256": fig_sha},
        "elapsed_ms": elapsed_ms,
    }
    (out_dir / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"Completed: n={n}, slope={slope}, intercept={intercept}, mae={mae}, elapsed_ms={elapsed_ms}")
    (out_dir / "run.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
'''

VERIFY_REPRO_PY = r'''#!/usr/bin/env python3
"""Standalone clean-environment verifier shipped inside TeamAgent 2.7.0 frozen repro ZIP."""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_dependencies(root: Path, manifest: dict) -> list:
    missing = []
    dep_specs = list(manifest.get("dependencies") or [])
    for lock_info in manifest.get("dependency_locks") or []:
        rel = lock_info.get("path") if isinstance(lock_info, dict) else str(lock_info)
        p = root / rel
        if p.is_file():
            for raw in p.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw.strip()
                if line and not line.startswith("#") and not line.startswith("-"):
                    dep_specs.append(line)
    seen = set()
    for spec in dep_specs:
        pkg = re.split(r"[=<>!~;\s\[]", str(spec).strip(), maxsplit=1)[0].strip()
        if not pkg or pkg.lower() in seen:
            continue
        seen.add(pkg.lower())
        try:
            importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            missing.append(spec)
    return missing


def verify_dir(root: Path) -> dict:
    root = Path(root).resolve()
    manifest_path = root / "repro-manifest.json"
    if not manifest_path.is_file():
        return {
            "ok": False, "reason_code": "manifest_missing",
            "error": "缺少 repro-manifest.json，无法校验冻结包",
            "next_step": "请重新下载完整的论文复现 ZIP 包",
        }
    manifest_raw = manifest_path.read_bytes()
    manifest_digest = hashlib.sha256(manifest_raw).hexdigest()
    manifest = json.loads(manifest_raw.decode("utf-8"))
    runtime = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "env_id": manifest.get("env_id") or f"python-{platform.python_version()}-stdlib",
    }

    # 1. Verify data assets and code files SHA-256
    for entry in (manifest.get("data_assets") or []) + (manifest.get("code_files") or []):
        rel = entry.get("path", "")
        expected = entry.get("sha256", "")
        if not rel or not expected:
            continue
        fp = root / rel
        if not fp.is_file():
            return {
                "ok": False, "reason_code": "data_mismatch",
                "error": f"冻结文件缺失：{rel}",
                "next_step": "请检查解压是否完整或重新下载冻结包",
                "runtime": runtime, "manifest_digest": manifest_digest,
            }
        actual = sha256_file(fp)
        if actual != expected:
            return {
                "ok": False, "reason_code": "data_mismatch",
                "error": f"文件校验值不匹配：{rel}（期望 {expected[:12]}，实际 {actual[:12]}）",
                "next_step": "请核对原始数据或代码版本，勿在未重新冻结的情况下直接修改冻结包内文件",
                "runtime": runtime, "manifest_digest": manifest_digest,
            }

    # 2. Verify dependencies across root & task subdirectories
    missing_deps = check_dependencies(root, manifest)
    if missing_deps:
        return {
            "ok": False, "reason_code": "missing_dependency",
            "error": "运行环境缺少依赖：" + "、".join(missing_deps[:8]),
            "next_step": "请先按冻结包中的 requirements.lock / requirements.txt 安装缺失依赖后重跑",
            "missing_dependencies": missing_deps,
            "runtime": runtime, "manifest_digest": manifest_digest,
        }

    # 3. Run entrypoint
    exp = manifest.get("experiment") or {}
    entrypoint = exp.get("entrypoint") or ""
    if not entrypoint:
        return {
            "ok": False, "reason_code": "entrypoint_missing",
            "error": "冻结清单未声明实验执行入口 entrypoint",
            "next_step": "请在任务目录补充 experiment.json 与入口脚本后重新冻结",
            "runtime": runtime, "manifest_digest": manifest_digest,
        }
    entry_path = root / entrypoint
    if not entry_path.is_file():
        return {
            "ok": False, "reason_code": "entrypoint_missing",
            "error": f"入口脚本不存在：{entrypoint}",
            "next_step": "请确认冻结包包含完整代码目录",
            "runtime": runtime, "manifest_digest": manifest_digest,
        }
    work_dir = entry_path.parent
    out_dir = root / "_repro_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(entry_path), "--out", str(out_dir)]
    spec_file = work_dir / "experiment.json"
    if spec_file.is_file():
        cmd += ["--spec", str(spec_file)]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=str(work_dir), capture_output=True, text=True, timeout=120)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if proc.returncode != 0:
        rc_map = {2: "data_mismatch", 3: "missing_dependency"}
        code = rc_map.get(proc.returncode, "execution_failed")
        return {
            "ok": False, "reason_code": code,
            "error": f"实验入口退出码 {proc.returncode}：{(proc.stderr or proc.stdout or '').strip()[:400]}",
            "next_step": "请检查 run.log 与报错信息，修复环境或数据后重新验证",
            "runtime": runtime, "elapsed_ms": elapsed_ms, "manifest_digest": manifest_digest,
        }

    # 4. Check outputs (results.json, run.log, figure)
    res_file = out_dir / "results.json"
    log_file = out_dir / "run.log"
    fig_file = next((out_dir / n for n in ("figure.svg", "figure.png", "figure.jpg") if (out_dir / n).is_file()), None)
    if not res_file.is_file() or not log_file.is_file() or fig_file is None:
        return {
            "ok": False, "reason_code": "missing_outputs",
            "error": "实验运行未产出完整的结果文件（需要 results.json、run.log 和图表文件）",
            "next_step": "请检查入口脚本的输出目录与图表生成逻辑",
            "runtime": runtime, "elapsed_ms": elapsed_ms, "manifest_digest": manifest_digest,
        }
    actual_res = json.loads(res_file.read_text(encoding="utf-8"))

    # 5. Compare metrics against configured tolerances
    metric_specs = exp.get("metrics") or {}
    checks = {}
    failures = []
    for mkey, mspec in metric_specs.items():
        if mkey not in actual_res:
            failures.append(f"缺少指标 {mkey}")
            checks[mkey] = {"passed": False, "error": "missing"}
            continue
        actual_val = actual_res[mkey]
        expected_val = mspec.get("expected")
        if mspec.get("exact"):
            passed = int(actual_val) == int(expected_val)
            diff = abs(float(actual_val) - float(expected_val))
            tol = 0
        else:
            tol = float(mspec.get("abs_tol", 1e-8))
            diff = abs(float(actual_val) - float(expected_val))
            passed = diff <= tol
        checks[mkey] = {
            "actual": actual_val, "expected": expected_val,
            "diff": diff, "tol": tol, "exact": bool(mspec.get("exact")),
            "unit": mspec.get("unit", ""), "passed": passed,
        }
        if not passed:
            failures.append(f"{mkey}: 实际 {actual_val} 与期望 {expected_val} 偏差 {diff:.3e} 超出容差 {tol}")

    report = {
        "ok": not failures,
        "reason_code": "" if not failures else "tolerance_exceeded",
        "error": "" if not failures else "指标复跑核对未通过：" + "；".join(failures),
        "next_step": "" if not failures else "请核对数据版本、随机种子、依赖版本或指标容差配置",
        "paper_id": manifest.get("paper_id"),
        "snapshot_version": manifest.get("snapshot_version", 0),
        "snapshot_digest": manifest.get("snapshot_digest", ""),
        "manifest_digest": manifest_digest,
        "runtime": runtime,
        "elapsed_ms": elapsed_ms,
        "metrics": {k: actual_res.get(k) for k in metric_specs},
        "metrics_check": checks,
        "artifacts": {
            "results_sha256": sha256_file(res_file),
            "log_sha256": sha256_file(log_file),
            "figure_path": fig_file.name,
            "figure_sha256": sha256_file(fig_file),
        },
        "data_sha256": actual_res.get("data_sha256", ""),
    }
    (out_dir / "repro-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = verify_dir(Path(__file__).resolve().parent)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    sys.exit(0 if rep.get("ok") else 1)
'''


def verify_repro_dir(root_dir):
    """Run the embedded clean-environment verifier against an extracted repro ZIP directory."""
    root = Path(root_dir).resolve()
    script = root / "verify_repro.py"
    if not script.is_file():
        script.write_text(VERIFY_REPRO_PY, encoding="utf-8")
    proc = subprocess.run([sys.executable, str(script)], cwd=str(root), capture_output=True, text=True, timeout=120)
    out = (proc.stdout or "").strip()
    try:
        return json.loads(out)
    except ValueError:
        return {
            "ok": False, "reason_code": "verifier_error",
            "error": (proc.stderr or out or f"verifier exited {proc.returncode}")[:400],
            "next_step": "请检查 Python 运行环境与冻结包完整性",
        }


def collect_repro_metadata(pid, db=None):
    """Collect subdirectory dependency locks, experiment specs, code versions, data checksums, and results."""
    select = (lambda sql, args=(): [dict(r) for r in db.execute(sql, args).fetchall()]) if db is not None else store.rows
    prefix = f"paper/p{pid}/"
    files = select(
        "SELECT path, rev, sha, size, author, task_id, updated_at FROM files WHERE deleted=0 AND path LIKE ? ORDER BY path",
        (prefix + "%",),
    )
    dep_locks = []
    experiment = None
    results = None
    data_checksums = []
    for f in files:
        p = f["path"]
        name = p.rsplit("/", 1)[-1].lower()
        if name in ("requirements.lock", "requirements.txt"):
            blob_rows = select("SELECT sha,content FROM files WHERE path=? AND deleted=0", (p,))
            raw = (object_blobs.repo_content(blob_rows[0])).decode("utf-8", "replace") if blob_rows else ""
            deps = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("#") and not ln.strip().startswith("-")]
            dep_locks.append({"path": p, "rev": f["rev"], "sha256": f["sha"], "dependencies": deps})
        elif name == "experiment.json" and experiment is None:
            blob_rows = select("SELECT sha,content FROM files WHERE path=? AND deleted=0", (p,))
            if blob_rows:
                try:
                    experiment = json.loads((object_blobs.repo_content(blob_rows[0]) or b"{}").decode("utf-8", "replace"))
                    experiment["spec_path"] = p
                    experiment["spec_rev"] = f["rev"]
                except ValueError:
                    pass
        elif name == "results.json" and results is None:
            blob_rows = select("SELECT sha,content FROM files WHERE path=? AND deleted=0", (p,))
            if blob_rows:
                try:
                    results = json.loads((object_blobs.repo_content(blob_rows[0]) or b"{}").decode("utf-8", "replace"))
                    results["_path"] = p
                    results["_rev"] = f["rev"]
                    results["_sha256"] = f["sha"]
                except ValueError:
                    pass
        elif name.endswith((".csv", ".tsv", ".parquet")):
            data_checksums.append({"path": p, "rev": f["rev"], "sha256": f["sha"], "size": f["size"]})
    env_id = (experiment or {}).get("env_id") or (f"lock:{dep_locks[0]['sha256'][:12]}" if dep_locks else f"python-{platform.python_version()}-stdlib")
    return {
        "dependency_locks": dep_locks,
        "dependencies": [d for lk in dep_locks for d in lk["dependencies"]],
        "env_id": env_id,
        "experiment": experiment or {},
        "data_checksums": data_checksums,
        "results": results or {},
        "code_versions": [{"path": f["path"], "rev": f["rev"], "sha256": f["sha"], "size": f["size"]} for f in files],
    }


def _build_sample_spec(prefix, *, seed=42, repeats=1, data_version="v1.0", metric_specs=None):
    specs = json.loads(json.dumps(DEFAULT_METRIC_SPECS))
    if isinstance(metric_specs, dict):
        for k, v in metric_specs.items():
            if isinstance(v, dict):
                specs[k] = dict(specs.get(k) or {}, **v)
    return {
        "schema": "teamagent.experiment/2.7.0",
        "title": "CPU 合成线性回归复现样例（y = 2x + 1）",
        "entrypoint": prefix + "run_experiment.py",
        "data_path": prefix + "data/linear_sample.csv",
        "data_relpath": "data/linear_sample.csv",
        "data_sha256": SAMPLE_CSV_SHA256,
        "data_version": str(data_version or "v1.0"),
        "env_id": f"python-{platform.python_version()}-stdlib",
        "params": {"seed": int(seed), "repeats": max(1, int(repeats)), "data_version": str(data_version or "v1.0")},
        "metrics": specs,
    }


def build_sample_files(prefix, *, seed=42, repeats=1, data_version="v1.0", metric_specs=None, extra_deps=()):
    """Return dict of {repo_rel_path: bytes} for the deterministic CPU linear-regression sample."""
    spec = _build_sample_spec(prefix, seed=seed, repeats=repeats, data_version=data_version, metric_specs=metric_specs)
    lock_txt = SAMPLE_REQUIREMENTS_LOCK + "".join(f"{d}\n" for d in extra_deps)
    readme = (
        "# CPU 可复现实验样例（y = 2x + 1）\n\n"
        f"- 入口：`python {prefix}run_experiment.py`\n"
        f"- 数据：`{prefix}data/linear_sample.csv`（x=0..9, y=2x+1, SHA-256 `{SAMPLE_CSV_SHA256}`）\n"
        f"- 环境锁定：`{prefix}requirements.lock`（`{spec['env_id']}`）\n"
        f"- 预期指标：n=10（精确相等）、slope=2、intercept=1、mae=0（浮点绝对误差 ≤ 1e-8）\n"
        "- 输出文件：`results.json`、`run.log`、`figure.svg`\n"
    )
    return {
        prefix + "data/linear_sample.csv": SAMPLE_CSV.encode("utf-8"),
        prefix + "requirements.lock": lock_txt.encode("utf-8"),
        prefix + "experiment.json": (json.dumps(spec, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        prefix + "run_experiment.py": RUN_EXPERIMENT_PY.encode("utf-8"),
        prefix + "README.md": readme.encode("utf-8"),
    }


def _put_repo_file(path, data_bytes, author_id, task_id):
    sha = hashlib.sha256(data_bytes).hexdigest()
    inline = object_blobs.write_repo(data_bytes, sha)
    now = time.time()
    with store.tx() as db:
        old = db.execute("SELECT rev FROM files WHERE path=?", (path,)).fetchone()
        rev = (old["rev"] + 1) if old else 1
        if old:
            db.execute("UPDATE files SET rev=?, sha=?, size=?, content=?, author=?, task_id=?, updated_at=?, deleted=0 WHERE path=?",
                       (rev, sha, len(data_bytes), inline, author_id, task_id, now, path))
        else:
            db.execute("INSERT INTO files(path,rev,sha,size,content,author,task_id,updated_at,deleted) VALUES(?,?,?,?,?,?,?,?,0)",
                       (path, rev, sha, len(data_bytes), inline, author_id, task_id, now))
        db.execute("INSERT INTO file_history(path,rev,sha,author,task_id,ts,deleted,content) VALUES(?,?,?,?,?,?,0,?)",
                   (path, rev, sha, author_id, task_id, now, inline))
    return rev, sha


@bp.post('/api/papers/<int:pid>/repro/sample')
@member_required()
def create_sample_experiment(pid):
    """在当前论文下创建并可选运行固定 CPU 合成实验工作项（y=2x+1）。"""
    p, err = papers._get_paper_or_fail(pid)
    if err:
        return err
    if p['status'] != 'active' or not papers._active():
        return fail('论文或项目处于只读状态', 409, next_step='请先恢复论文/项目为活跃状态')
    d = request.get_json(silent=True) or {}
    key = re.sub(r'[^A-Za-z0-9_-]+', '-', str(d.get('key') or 'cpu-sample')).strip('-')[:30] or 'cpu-sample'
    sec_ids = [int(x) for x in (d.get('sections') or []) if str(x).isdigit()]
    assignee = d.get('assignee') or g.me['id']
    prefix = paper_work.prefix(pid, key)
    lid = paper_work.create_work(p, {
        'type': 'experiment', 'executor': 'agent', 'assignee': assignee,
        'title': str(d.get('title') or 'CPU 线性回归合成实验样例（y=2x+1）')[:120],
        'detail': '运行固定合成 CSV（x=0..9, y=2x+1），输出 results.json、run.log 与 figure.svg，满足 n=10、slope=2、intercept=1、mae=0（误差 ≤ 1e-8）。',
        'prefix': prefix, 'est_hours': 0.5,
        'accept': f'{prefix}results.json、{prefix}run.log 与 {prefix}figure.svg 齐全且指标误差 ≤ 1e-8',
    }, g.me['id'], sec_ids, key=key)
    link = store.row('SELECT * FROM paper_links WHERE id=?', (lid,))
    tid = link['ref_id']
    files = build_sample_files(
        prefix,
        seed=d.get('seed', 42),
        repeats=d.get('repeats', 1),
        data_version=d.get('data_version', 'v1.0'),
        metric_specs=d.get('metrics'),
        extra_deps=d.get('extra_deps') or (),
    )
    saved = []
    for rel, raw in files.items():
        rev, sha = _put_repo_file(rel, raw, int(assignee), tid)
        saved.append({'path': rel, 'rev': rev, 'sha256': sha})

    run_result = None
    if d.get('run_now', True):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            for rel, raw in files.items():
                fp = td_path / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_bytes(raw)
            entry = td_path / (prefix + "run_experiment.py")
            proc = subprocess.run([sys.executable, str(entry)], cwd=str(entry.parent), capture_output=True, text=True, timeout=60)
            if proc.returncode != 0:
                return fail(f"样例运行失败（退出码 {proc.returncode}）：{(proc.stderr or proc.stdout)[:300]}", 500)
            for out_name in ("results.json", "run.log", "figure.svg"):
                out_fp = entry.parent / out_name
                if out_fp.is_file():
                    raw_out = out_fp.read_bytes()
                    rev, sha = _put_repo_file(prefix + out_name, raw_out, int(assignee), tid)
                    saved.append({'path': prefix + out_name, 'rev': rev, 'sha256': sha})
            run_result = json.loads((entry.parent / "results.json").read_text(encoding="utf-8"))
        now = time.time()
        store.run("UPDATE tasks SET status='done', progress=100, finished_at=?, last_note='CPU 合成样例运行完成并已提交结果与图表' WHERE id=?",
                  (now, tid))
        _record_repro_run(
            pid, snapshot_version=0, snapshot_digest='', kind='first_run',
            runner_id=int(assignee), status='passed', reason_code='', error='', next_step='',
            env_info={'python': platform.python_version(), 'platform': platform.platform(), 'env_id': run_result.get('env_id', '')},
            metrics={k: run_result.get(k) for k in ('n', 'slope', 'intercept', 'mae')},
            evidence={'task_id': tid, 'prefix': prefix, 'data_sha256': run_result.get('data_sha256', ''),
                      'files_sha256': {f['path']: f['sha256'] for f in saved}},
            credentials='',
        )
    return ok(link_id=lid, task_id=tid, prefix=prefix, files=saved, results=run_result)


def _record_repro_run(pid, *, snapshot_version, snapshot_digest, kind, runner_id, status,
                      reason_code='', error='', next_step='', env_info=None, metrics=None,
                      evidence=None, credentials=''):
    now = time.time()
    m = store.row('SELECT name FROM members WHERE id=?', (runner_id,)) if runner_id else None
    rname = m['name'] if m else '外部验证者'
    rid = store.run(
        "INSERT INTO paper_repro_runs(paper_id,snapshot_version,snapshot_digest,kind,runner_id,runner_name,status,"
        "reason_code,error,next_step,env_info,metrics,evidence,credentials,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, int(snapshot_version or 0), str(snapshot_digest or ''), kind, runner_id, rname, status,
         str(reason_code or '')[:60], str(error or '')[:500], str(next_step or '')[:300],
         json.dumps(env_info or {}, ensure_ascii=False), json.dumps(metrics or {}, ensure_ascii=False),
         json.dumps(evidence or {}, ensure_ascii=False), str(credentials or '')[:1000], now),
    )
    # 试点里程碑事件：首次运行 / 首次组内复跑
    if status == 'passed' and kind == 'first_run':
        prev = store.row("SELECT COUNT(*) n FROM paper_repro_runs WHERE paper_id=? AND kind='first_run' AND status='passed' AND id<?", (pid, rid))
        if not prev or prev['n'] == 0:
            humans.audit('pilot.first_run', f'paper:{pid}', {'run_id': rid, 'runner_id': runner_id, 'metrics': metrics or {}}, runner_id)
            store.event(runner_id, 'pilot', f"论文 #{pid} 完成首次实验运行（run #{rid}）")
    elif status == 'passed' and kind == 'internal_repro':
        prev = store.row("SELECT COUNT(*) n FROM paper_repro_runs WHERE paper_id=? AND kind='internal_repro' AND status='passed' AND id<?", (pid, rid))
        if not prev or prev['n'] == 0:
            humans.audit('pilot.first_repro', f'paper:{pid}', {'run_id': rid, 'runner_id': runner_id, 'snapshot_version': snapshot_version, 'snapshot_digest': snapshot_digest}, runner_id)
            store.event(runner_id, 'pilot', f"论文 #{pid} 完成首次组内复跑验证（run #{rid}）")
    return rid


def repro_status(pid):
    """Compute the three explicit verified milestones: 材料已冻结 / 实验可运行 / 组内复跑通过."""
    p = papers._paper(pid)
    if not p:
        return None
    snap_row = store.row('SELECT * FROM paper_snapshots WHERE paper_id=? ORDER BY version DESC LIMIT 1', (pid,))
    snap = papers._json(snap_row['snapshot'], {}) if snap_row else None
    secs = store.rows('SELECT id, title, rev, status, approved_rev FROM paper_sections WHERE paper_id=? ORDER BY ord, id', (pid,))
    stale_snapshot = False
    stale_sections = []
    if snap:
        frozen_revs = {s['id']: s['rev'] for s in (snap.get('sections') or [])}
        for s in secs:
            if s['id'] not in frozen_revs or frozen_revs[s['id']] != s['rev'] or s['status'] != 'done':
                stale_snapshot = True
                stale_sections.append({'id': s['id'], 'title': s['title'], 'current_rev': s['rev'], 'frozen_rev': frozen_revs.get(s['id']), 'status': s['status']})
    repro_meta = collect_repro_metadata(pid)
    frozen_files = (snap or {}).get('repro', {}).get('code_versions')
    current_files = repro_meta['code_versions']
    stale_files = []
    if frozen_files is not None:
        frozen_hashes = {f['path']: f['sha256'] for f in frozen_files}
        current_hashes = {f['path']: f['sha256'] for f in current_files}
        stale_files = sorted(path for path in frozen_hashes.keys() | current_hashes.keys()
                             if frozen_hashes.get(path) != current_hashes.get(path))
        stale_snapshot = stale_snapshot or bool(stale_files)

    materials_frozen = bool(snap_row and not stale_snapshot)
    runs = [
        dict(r, env_info=papers._json(r['env_info'], {}), metrics=papers._json(r['metrics'], {}), evidence=papers._json(r['evidence'], {}))
        for r in store.rows('SELECT * FROM paper_repro_runs WHERE paper_id=? ORDER BY id DESC LIMIT 50', (pid,))
    ]
    first_passed = next((r for r in runs if r['kind'] == 'first_run' and r['status'] == 'passed'), None)
    cur_digest = snap_row['digest'] if snap_row else ''
    cur_ver = snap_row['version'] if snap_row else 0
    internal_passed = next(
        (r for r in runs if r['kind'] == 'internal_repro' and r['status'] == 'passed'
         and materials_frozen and r['snapshot_digest'] and r['snapshot_digest'] == cur_digest
         and r['snapshot_version'] == cur_ver),
        None,
    )
    experiment_runnable = bool(first_passed or internal_passed)
    internal_repro_passed = bool(materials_frozen and internal_passed)
    external_verifications = [r for r in runs if r['kind'] == 'external_verify' and r['credentials']]

    proj = store.project_id()
    accept_audit = store.row(
        "SELECT id, ts, actor, detail FROM audit_log WHERE project=? AND target=? AND kind='pilot.formal_accept' ORDER BY id DESC LIMIT 1",
        (proj, f'paper:{pid}'),
    )
    formal_accepted = bool(
        accept_audit and materials_frozen and internal_repro_passed
        and papers._json(accept_audit['detail'], {}).get('snapshot_digest') == cur_digest
    )

    if formal_accepted:
        stage_label = '正式验收通过'
    elif internal_repro_passed:
        stage_label = '组内复跑通过'
    elif materials_frozen and experiment_runnable:
        stage_label = '材料已冻结 · 实验可运行'
    elif materials_frozen:
        stage_label = '材料已冻结'
    elif experiment_runnable:
        stage_label = '实验可运行（待冻结材料）'
    else:
        stage_label = '待冻结材料'

    return {
        'paper_id': pid,
        'materials_frozen': materials_frozen,
        'experiment_runnable': experiment_runnable,
        'internal_repro_passed': internal_repro_passed,
        'formal_accepted': formal_accepted,
        'stale_snapshot': stale_snapshot,
        'stale_sections': stale_sections,
        'stale_files': stale_files,
        'stage_label': stage_label,
        'snapshot': {'id': snap_row['id'], 'version': cur_ver, 'digest': cur_digest, 'created_at': snap_row['created_at'], 'created_by': snap_row['created_by']} if snap_row else None,
        'evidence': {
            'first_run': first_passed,
            'internal_repro': internal_passed,
            'formal_accept': dict(accept_audit, detail=papers._json(accept_audit['detail'], {})) if accept_audit else None,
        },
        'external_verifications': external_verifications,
        'runs': runs,
        'repro_meta': repro_meta,
    }


@bp.get('/api/papers/<int:pid>/repro/status')
@member_required()
def repro_status_get(pid):
    p, err = papers._get_paper_or_fail(pid)
    if err:
        return err
    return ok(**repro_status(pid))


_SHA256_RE = re.compile(r'^[0-9a-fA-F]{64}$')
_FORBIDDEN_BYPASS_KEYS = ('allow_self_for_test', 'skip_evidence', 'bypass_verify', 'test_bypass', 'skip_independence')


def _original_experiment_submitters(pid, snap_row=None):
    """Collect member IDs of the snapshot creator and original experiment submitters."""
    submitters = set()
    if snap_row and snap_row.get('created_by'):
        submitters.add(int(snap_row['created_by']))
    first = store.row(
        "SELECT runner_id FROM paper_repro_runs WHERE paper_id=? AND kind='first_run' AND status='passed' ORDER BY id ASC LIMIT 1",
        (pid,),
    )
    if first and first.get('runner_id'):
        submitters.add(int(first['runner_id']))
    for row in store.rows(
        "SELECT t.assignee FROM paper_links l JOIN tasks t ON t.id=l.ref_id "
        "WHERE l.paper_id=? AND l.kind='agent' AND l.category IN ('experiment','data') AND t.assignee IS NOT NULL",
        (pid,),
    ):
        submitters.add(int(row['assignee']))
    return submitters


def _validate_repro_evidence(pid, d):
    """Verify non-empty repro artifacts SHA-256 and metric tolerance compliance."""
    ev = d.get('evidence') if isinstance(d.get('evidence'), dict) else {}
    artifacts = d.get('artifacts') if isinstance(d.get('artifacts'), dict) else (ev.get('artifacts') if isinstance(ev.get('artifacts'), dict) else {})
    metrics = d.get('metrics') if isinstance(d.get('metrics'), dict) else (ev.get('metrics') if isinstance(ev.get('metrics'), dict) else {})
    metrics_check = d.get('metrics_check') if isinstance(d.get('metrics_check'), dict) else (ev.get('metrics_check') if isinstance(ev.get('metrics_check'), dict) else {})
    data_sha = str(d.get('data_sha256') or ev.get('data_sha256') or '').strip()

    sha_entries = {k: str(v or '').strip() for k, v in artifacts.items() if 'sha256' in str(k).lower()}
    if not sha_entries or not any(_SHA256_RE.fullmatch(v) for v in sha_entries.values()):
        return '组内复跑通过必须提供有效的关联产物 SHA-256 校验值（如 results_sha256）'
    for k, v in sha_entries.items():
        if v and not _SHA256_RE.fullmatch(v):
            return f'产物校验值 {k} 不是合法的 64 位 SHA-256'

    meta = collect_repro_metadata(pid)
    exp = meta.get('experiment') or {}
    expected_data_sha = str((meta.get('results') or {}).get('data_sha256') or exp.get('data_sha256') or '').strip()
    if expected_data_sha and not data_sha:
        return '复跑证据缺少输入数据的 SHA-256（data_sha256），无法确认复跑用的是冻结数据'
    if expected_data_sha and data_sha.lower() != expected_data_sha.lower():
        return f'复跑数据 SHA-256 与冻结输入不一致（期望 {expected_data_sha[:12]}，实际 {data_sha[:12]}）'

    expected_metrics = exp.get('expected_metrics') or exp.get('metrics') or {}
    tolerances = exp.get('tolerances') or {}
    if not expected_metrics:
        return '冻结的实验说明（experiment.json）没有声明指标与容差，无法核对复跑结果；请先补充 metrics 后重新冻结'
    if expected_metrics:
        if not metrics:
            return '组内复跑通过必须提交与容差规则核对后的指标结果（metrics）'
        for mk, spec in expected_metrics.items():
            if mk not in metrics or metrics[mk] is None:
                return f'复跑证据缺少必验指标: {mk}'
            try:
                actual_val = float(metrics[mk])
                if isinstance(spec, dict):
                    target_val = float(spec.get('expected'))
                    tol = 0.0 if spec.get('exact') else float(spec.get('abs_tol', tolerances.get(mk, 1e-8)))
                else:
                    target_val = float(spec)
                    tol = float(tolerances.get(mk, 1e-8))
            except (TypeError, ValueError):
                return f'复跑指标 {mk} 数值格式无效'
            if not all(math.isfinite(v) for v in (actual_val, target_val, tol)) or tol < 0:
                return f'复跑指标 {mk} 数值或容差无效'
            if abs(actual_val - target_val) > tol:
                return f'指标 {mk} 超出容差范围（期望 {target_val} ± {tol}，实际 {actual_val}）'

    if metrics_check:
        for mk, chk in metrics_check.items():
            if isinstance(chk, dict) and chk.get('passed') is False:
                return f'校验器报告指标 {mk} 未通过容差检查'
    return None


@bp.post('/api/papers/<int:pid>/repro/runs')
@member_required()
def repro_run_submit(pid):
    """提交首次运行、组内复跑或外部验证记录（严禁测试旁路与空证据）。"""
    p, err = papers._get_paper_or_fail(pid)
    if err:
        return err
    if p['status'] != 'active' or not papers._active():
        return fail('论文或项目处于只读状态', 409)
    d = request.get_json(silent=True) or {}
    for bad_k in _FORBIDDEN_BYPASS_KEYS:
        if d.get(bad_k):
            return fail(f'正式复跑接口禁止使用测试旁路参数: {bad_k}', 400, reason_code='test_bypass_forbidden')
    kind = str(d.get('kind') or 'internal_repro').strip()
    if kind not in ('first_run', 'internal_repro', 'external_verify'):
        return fail('kind 只能是 first_run、internal_repro 或 external_verify')
    status = 'passed' if d.get('status') == 'passed' or d.get('ok') is True else 'failed'
    st = repro_status(pid)
    snap_row = store.row('SELECT * FROM paper_snapshots WHERE paper_id=? ORDER BY version DESC LIMIT 1', (pid,))
    snap_ver = int(d.get('snapshot_version') or (snap_row['version'] if snap_row else 0))
    snap_dig = str(d.get('snapshot_digest') or '').strip()

    if kind == 'internal_repro':
        if not snap_row or not st['materials_frozen']:
            return fail('请先冻结未过期的正式交付快照后再提交组内复跑记录', 409,
                        reason_code='snapshot_not_frozen_or_stale', next_step='先在交付包中完成或重新冻结快照')
        if d.get('snapshot_id') is not None and int(d['snapshot_id']) != int(snap_row['id']):
            return fail('复跑记录绑定的快照 ID 与当前最新冻结快照不一致', 409, reason_code='snapshot_mismatch')
        if not snap_dig or snap_dig != snap_row['digest'] or snap_ver != int(snap_row['version']):
            return fail('复跑记录必须绑定当前未过期冻结快照的版本与摘要', 409,
                        reason_code='snapshot_mismatch', next_step='请下载最新冻结包重新复跑')
        if status == 'passed':
            submitters = _original_experiment_submitters(pid, snap_row)
            if g.me['id'] in submitters:
                return fail('组内复跑须由与原实验提交人/冻结人不同的第二位成员独立执行验证', 403,
                            reason_code='independent_reviewer_required',
                            next_step='请由另一位团队成员在干净环境运行冻结包并提交复跑报告')
            ev_err = _validate_repro_evidence(pid, d)
            if ev_err:
                return fail(ev_err, 422, reason_code='invalid_repro_evidence',
                            next_step='请运行冻结包内 verify_repro.py 并提交完整校验报告与产物 SHA-256')

    credentials = str(d.get('credentials') or '').strip()
    evidence = dict(d.get('evidence') or {})
    if d.get('metrics_check') and 'metrics_check' not in evidence:
        evidence['metrics_check'] = d.get('metrics_check')
    if d.get('artifacts') and 'artifacts' not in evidence:
        evidence['artifacts'] = d.get('artifacts')
    if d.get('data_sha256') and 'data_sha256' not in evidence:
        evidence['data_sha256'] = d.get('data_sha256')
    if snap_row and kind == 'internal_repro':
        evidence['snapshot_id'] = snap_row['id']

    if kind == 'external_verify':
        if len(credentials) < 8:
            return fail('外部验证记录必须提供可核验的实际凭据（如外部复现报告哈希、评审链接或签名编号）', 422,
                        reason_code='invalid_external_credentials',
                        next_step='请填写有效的外部验证凭据后再提交')
        evidence['manual_import'] = {
            'reviewer_id': g.me['id'],
            'reviewer_name': g.me['name'],
            'source': str(d.get('source') or 'manual_external_import')[:120],
            'conclusion': str(d.get('conclusion') or ('verified_passed' if status == 'passed' else 'verified_failed'))[:200],
            'verified_at': time.time(),
        }

    rid = _record_repro_run(
        pid, snapshot_version=snap_ver, snapshot_digest=snap_dig or (snap_row['digest'] if snap_row else ''),
        kind=kind, runner_id=g.me['id'], status=status,
        reason_code=d.get('reason_code') or '',
        error=d.get('error') or '',
        next_step=d.get('next_step') or '',
        env_info=d.get('env_info') or d.get('runtime') or {},
        metrics=d.get('metrics') or {},
        evidence=evidence,
        credentials=credentials,
    )
    return ok(run_id=rid, status=repro_status(pid))


RO_CRATE_VERSION = 'https://w3id.org/ro/crate/1.3'
WORKFLOW_RUN_PROFILE = 'https://w3id.org/ro/wfrun/workflow/0.6'
PROCESS_RUN_PROFILE = 'https://w3id.org/ro/wfrun/process/0.6'
WORKFLOW_PROFILE = 'https://w3id.org/workflowhub/workflow-ro-crate/1.1'


def build_ro_crate_metadata(pid, manifest=None):
    """Build a Workflow Run RO-Crate when the export has an actual workflow entry point."""
    from datetime import datetime, timezone
    from urllib.parse import quote
    st = repro_status(pid) or {}
    meta = st.get('repro_meta') or collect_repro_metadata(pid)
    paper = papers._paper(pid) or {}
    snap = st.get('snapshot') or {}
    snap_ver = (manifest or {}).get('snapshot_version', snap.get('version', 0))
    snap_dig = (manifest or {}).get('snapshot_digest', snap.get('digest', ''))
    exp = (manifest or {}).get('experiment') or meta.get('experiment') or {}
    dep_locks = (manifest or {}).get('dependency_locks') or meta.get('dependency_locks') or []
    code_files = (manifest or {}).get('code_files') or meta.get('code_versions') or []
    data_assets = (manifest or {}).get('data_assets') or []
    results = meta.get('results') or {}
    ev = st.get('evidence') or {}
    first_run = ev.get('first_run')
    internal_repro = ev.get('internal_repro')
    entrypoint = str(exp.get('entrypoint') or '')
    if not entrypoint or (manifest is not None and entrypoint not in {f['path'] for f in code_files}):
        return None

    if snap_ver and (st.get('stale_snapshot') or snap.get('version') != snap_ver or snap.get('digest') != snap_dig):
        return None
    if first_run:
        recorded = first_run['evidence'].get('files_sha256') or {}
        actual = {f['path']: f.get('sha256') for f in code_files}
        has_outputs = any(_SHA256_RE.fullmatch(str(sha))
                          for sha in (first_run['evidence'].get('artifacts') or {}).values())
        matches_snapshot = bool(has_outputs and snap_dig and first_run['snapshot_digest'] == snap_dig
                               and first_run['snapshot_version'] == snap_ver)
        matches_files = bool(entrypoint in recorded and all(actual.get(path) == sha for path, sha in recorded.items()))
        if not matches_snapshot and not matches_files:
            first_run = None
    if internal_repro and (internal_repro.get('snapshot_version') != snap_ver
                           or internal_repro.get('snapshot_digest') != snap_dig):
        internal_repro = None
    created_iso = datetime.fromtimestamp(
        snap.get('created_at') or (manifest or {}).get('generated_at') or time.time(), timezone.utc,
    ).isoformat()
    profiles = [(WORKFLOW_PROFILE, 'Workflow RO-Crate')]
    if first_run or internal_repro:
        profiles.extend([(WORKFLOW_RUN_PROFILE, 'Workflow Run Crate'), (PROCESS_RUN_PROFILE, 'Process Run Crate')])
    graph = [
        {
            '@id': 'ro-crate-metadata.json',
            '@type': 'CreativeWork',
            'conformsTo': {'@id': RO_CRATE_VERSION},
            'about': {'@id': './'},
        },
        *[{'@id': uri, '@type': 'CreativeWork', 'name': name} for uri, name in profiles],
    ]
    has_part = []
    mentions = []
    seen_ids = set()

    def _add_entity(entity):
        eid = entity['@id']
        if eid in seen_ids:
            return
        seen_ids.add(eid)
        graph.append(entity)

    # Code entrypoint & files
    entry_id = quote(entrypoint, safe='/')
    code_sha_by_path = {f.get('path'): f.get('sha256') or f.get('sha') or '' for f in code_files}
    bundled = set(code_sha_by_path) if manifest is not None else None
    if entrypoint:
        _add_entity({
            '@id': entry_id,
            '@type': ['File', 'SoftwareSourceCode', 'ComputationalWorkflow'],
            'name': Path(entrypoint).name,
            'programmingLanguage': {'@id': '#python'},
            'conformsTo': {'@id': 'https://bioschemas.org/profiles/ComputationalWorkflow/1.0-RELEASE'},
            'sha256': code_sha_by_path.get(entrypoint, ''),
        })
        _add_entity({'@id': '#python', '@type': 'ComputerLanguage', 'name': 'Python',
                     'url': {'@id': 'https://www.python.org/'}})
        has_part.append({'@id': entry_id})

    # Dependency lock files
    lock_refs = []
    for lk in dep_locks:
        lp = lk.get('path')
        if lp and (bundled is None or lp in bundled):
            lp_id = quote(lp, safe='/')
            _add_entity({
                '@id': lp_id,
                '@type': 'File',
                'name': Path(lp).name,
                'description': 'Dependency lock file',
                'sha256': lk.get('sha256', ''),
            })
            has_part.append({'@id': lp_id})
            lock_refs.append({'@id': lp_id})

    # Input data checksums & data assets
    input_refs = []
    data_path = str(exp.get('data_path') or '')
    if data_path and (bundled is None or data_path in bundled):
        data_id = quote(data_path, safe='/')
        _add_entity({
            '@id': data_id,
            '@type': 'File',
            'name': Path(data_path).name,
            'sha256': code_sha_by_path.get(data_path) or exp.get('data_sha256', ''),
            'version': exp.get('data_version', ''),
        })
        has_part.append({'@id': data_id})
        input_refs.append({'@id': data_id})
    for asset in data_assets:
        ap = asset.get('path')
        if ap:
            ap_id = quote(ap, safe='/')
            _add_entity({
                '@id': ap_id,
                '@type': 'File',
                'name': asset.get('name') or Path(ap).name,
                'encodingFormat': asset.get('mime', ''),
                'sha256': asset.get('sha256', ''),
            })
            has_part.append({'@id': ap_id})
            input_refs.append({'@id': ap_id})

    # Output artifacts
    output_refs = []
    res_path = results.get('_path')
    if res_path and (bundled is None or res_path in bundled):
        result_id = quote(res_path, safe='/')
        _add_entity({
            '@id': result_id,
            '@type': 'File',
            'name': Path(res_path).name,
            'encodingFormat': 'application/json',
            'sha256': code_sha_by_path.get(res_path) or results.get('_sha256', ''),
        })
        has_part.append({'@id': result_id})
        output_refs.append({'@id': result_id})
    fig = results.get('figure') if isinstance(results.get('figure'), dict) else {}
    if fig.get('path') and (bundled is None or fig['path'] in bundled):
        fig_id = quote(fig['path'], safe='/')
        _add_entity({
            '@id': fig_id,
            '@type': 'File',
            'name': Path(fig['path']).name,
            'encodingFormat': 'image/svg+xml',
            'sha256': code_sha_by_path.get(fig['path']) or fig.get('sha256', ''),
        })
        has_part.append({'@id': fig_id})
        output_refs.append({'@id': fig_id})

    # Parameters as PropertyValue entities
    param_refs = []
    params = dict(exp.get('params') or {})
    if meta.get('env_id'):
        params.setdefault('env_id', meta['env_id'])
    for pk, pv in sorted(params.items()):
        formal_id = '#input-' + quote(pk, safe='')
        pid_ref = '#param-' + quote(pk, safe='')
        if not isinstance(pv, (str, int, float, bool)):
            pv = json.dumps(pv, ensure_ascii=False, sort_keys=True)
        _add_entity({'@id': formal_id, '@type': 'FormalParameter', 'name': pk})
        _add_entity({'@id': pid_ref, '@type': 'PropertyValue', 'name': pk, 'value': pv,
                     'exampleOfWork': {'@id': formal_id}})
        param_refs.append({'@id': pid_ref})
    if param_refs:
        workflow = next(entity for entity in graph if entity['@id'] == entry_id)
        workflow['input'] = [{'@id': '#input-' + quote(key, safe='')} for key in sorted(params)]

    # People + CreateActions (original run & independent second-person repro run)
    for tag, run_obj, desc in (
        ('first-run', first_run, 'Original experiment execution'),
        ('independent-repro', internal_repro, 'Independent second-person verification run'),
    ):
        if not run_obj:
            continue
        person_id = f"#person-{run_obj.get('runner_id') or tag}"
        _add_entity({
            '@id': person_id,
            '@type': 'Person',
            'name': run_obj.get('runner_name') or 'Unknown',
            'identifier': str(run_obj.get('runner_id') or ''),
        })
        act_id = f"#action-{tag}-{run_obj.get('id', 0)}"
        run_outputs = [] if tag == 'independent-repro' else output_refs.copy()
        run_evidence = run_obj.get('evidence') or {}
        for name, sha in sorted((run_evidence.get('artifacts') or {}).items()):
            if _SHA256_RE.fullmatch(str(sha)):
                proof_id = act_id + '-' + quote(name, safe='')
                _add_entity({'@id': proof_id, '@type': 'PropertyValue',
                             'name': name, 'propertyID': 'SHA-256', 'value': sha})
                run_outputs.append({'@id': proof_id})
        action = {
            '@id': act_id,
            '@type': 'CreateAction',
            'name': desc,
            'actionStatus': {'@id': 'http://schema.org/CompletedActionStatus'},
            'agent': {'@id': person_id},
            'object': input_refs + lock_refs + param_refs,
            'result': run_outputs,
            'endTime': datetime.fromtimestamp(run_obj['created_at'], timezone.utc).isoformat(),
            'additionalProperty': [
                {'@type': 'PropertyValue', 'name': 'snapshot_version', 'value': run_obj.get('snapshot_version') or 0},
                {'@type': 'PropertyValue', 'name': 'snapshot_digest', 'value': run_obj.get('snapshot_digest') or ''},
                {'@type': 'PropertyValue', 'name': 'metrics', 'value': json.dumps(run_obj.get('metrics') or {}, sort_keys=True)},
                {'@type': 'PropertyValue', 'name': 'tolerance_status', 'value': run_obj.get('status', '')},
                {'@type': 'PropertyValue', 'name': 'tolerances', 'value': json.dumps(exp.get('tolerances') or {}, sort_keys=True)},
                {'@type': 'PropertyValue', 'name': 'metric_specs', 'value': json.dumps(exp.get('metrics') or {}, sort_keys=True)},
            ],
        }
        if entrypoint:
            action['instrument'] = {'@id': entry_id}
        _add_entity(action)
        mentions.append({'@id': act_id})

    root_dataset = {
        '@id': './',
        '@type': 'Dataset',
        'name': paper.get('title') or f'TeamAgent Paper #{pid} Repro Crate',
        'datePublished': created_iso,
        'version': f'v{snap_ver}',
        'identifier': snap_dig,
        'mainEntity': {'@id': entry_id},
        'description': 'TeamAgent research workflow and recorded execution evidence',
        'license': {'@id': '#project-terms'},
        'conformsTo': [{'@id': uri} for uri, _ in profiles],
        'hasPart': [{'@id': uri} for uri in dict.fromkeys(ref['@id'] for ref in has_part)],
        'mentions': mentions,
    }
    _add_entity({'@id': '#project-terms', '@type': 'CreativeWork',
                 'name': 'Project material access terms',
                 'description': 'Access and reuse are governed by the project and the applicable terms of each source material.'})
    if manifest is not None:
        manifest_id = 'repro-manifest.json'
        _add_entity({'@id': manifest_id, '@type': 'File', 'name': 'Reproducibility manifest', 'encodingFormat': 'application/json'})
        root_dataset['hasPart'].append({'@id': manifest_id})
    graph.insert(1, root_dataset)
    return {
        '@context': [
            RO_CRATE_VERSION + '/context',
            'https://w3id.org/ro/terms/workflow-run/context',
        ],
        '@graph': graph,
    }


@bp.get('/api/papers/<int:pid>/repro/ro-crate')
@member_required()
def repro_ro_crate_get(pid):
    """导出轻量级 Workflow Run RO-Crate JSON-LD 元数据（无需重型外部依赖）。"""
    import runners
    return runners.paper_repro_bundle(pid, metadata_only=True)


@bp.post('/api/papers/<int:pid>/repro/accept')
@member_required()
def repro_formal_accept(pid):
    """正式验收门禁：需满足材料已冻结、实验可运行且经独立第二人非空证据复跑通过，写入 pilot.formal_accept 事件。"""
    p, err = papers._get_paper_or_fail(pid)
    if err:
        return err
    if not papers._can_manage(p):
        return fail('只有论文发起人或管理员可以确认正式验收', 403)
    if p['status'] != 'active' or not papers._active():
        return fail('论文或项目处于只读状态', 409)
    d = request.get_json(silent=True) or {}
    for bad_k in _FORBIDDEN_BYPASS_KEYS:
        if d.get(bad_k):
            return fail(f'正式验收接口禁止使用测试旁路参数: {bad_k}', 400, reason_code='test_bypass_forbidden')
    st = repro_status(pid)
    missing = []
    if not st['materials_frozen']:
        missing.append('材料已冻结')
    if not st['experiment_runnable']:
        missing.append('实验可运行')
    if not st['internal_repro_passed']:
        missing.append('组内复跑通过')
    if missing:
        return fail('尚未满足正式验收条件，缺少：' + '、'.join(missing), 409,
                    repro_status=st, next_step='请先完成 ' + '、'.join(missing))
    irun = st['evidence']['internal_repro']
    snap_row = store.row('SELECT * FROM paper_snapshots WHERE paper_id=? ORDER BY version DESC LIMIT 1', (pid,))
    submitters = _original_experiment_submitters(pid, snap_row)
    if not irun or irun.get('runner_id') in submitters:
        return fail('当前组内复跑记录不满足独立第二人校验，禁止正式验收', 403, reason_code='independent_reviewer_required')
    irun_artifacts = (irun.get('evidence') or {}).get('artifacts') or {}
    if not irun_artifacts or not any(_SHA256_RE.fullmatch(str(v or '').strip()) for v in irun_artifacts.values()):
        return fail('当前组内复跑记录缺少有效产物 SHA-256 证据，禁止正式验收', 422, reason_code='invalid_repro_evidence')
    note = str(d.get('note') or '组内复跑与交付材料验收通过')[:300]
    detail = {
        'snapshot_id': st['snapshot']['id'],
        'snapshot_version': st['snapshot']['version'],
        'snapshot_digest': st['snapshot']['digest'],
        'internal_repro_run_id': irun['id'],
        'internal_repro_runner_id': irun['runner_id'],
        'note': note,
    }
    humans.audit('pilot.formal_accept', f'paper:{pid}', detail, g.me['id'])
    store.event(g.me['id'], 'pilot', f"论文 #{pid} 通过正式复现验收（快照 v{st['snapshot']['version']}）")
    return ok(accepted=True, status=repro_status(pid))
