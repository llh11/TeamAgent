"""B06 · 趣研实验室（ignobel_lab）：严肃统计 × 趣味命题。

纯 Python 标准库实现：
  - 对一组 (x, y) 观测做相关分析（Pearson r、Spearman ρ）与临界点检测（两段均值分割 + 置换检验）
  - 依据真实计算结果生成一篇“一本正经”的幽默短论文（Markdown）
  - 生成与 report_card_lib 同构的一页总结卡 bundle
所有结论都来自实际输入数据的确定性重算；样本量过小时会明确标注“仅作演示，不足以推断因果”。
"""
from __future__ import annotations

import math
import random
from typing import Any, Iterable

MODULE_NAME = "ignobel_lab"
VERSION = "1.0.0"

__all__ = [
    "MODULE_NAME",
    "VERSION",
    "DEFAULT_DATASET",
    "pearson",
    "spearman",
    "threshold_analysis",
    "generate_paper",
    "run_ignobel",
]

DEFAULT_DATASET: dict[str, Any] = {
    "topic": "下午茶甜度与灵感闪现次数的临界效应",
    "x_label": "下午茶甜度（0–10 分）",
    "y_label": "两小时内自称“灵感闪现”的次数（次）",
    "x_unit": "分",
    "y_unit": "次",
    "pairs": [
        [2.0, 1.0], [2.5, 2.0], [3.0, 1.5], [3.5, 2.0], [4.0, 2.5],
        [4.5, 2.0], [5.0, 3.0], [5.5, 2.5], [6.0, 3.0], [6.5, 3.5],
        [7.0, 6.0], [7.2, 6.5], [7.5, 6.0], [7.8, 7.0], [8.0, 7.5],
        [8.2, 6.5], [8.5, 7.0], [8.8, 7.5], [9.0, 8.0], [9.2, 7.0],
        [9.5, 8.5], [9.8, 8.0], [6.8, 5.5], [5.2, 3.5],
    ],
}


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = min(len(xs), len(ys))
    if n < 3:
        return None
    xs, ys = xs[:n], ys[:n]
    mx, my = _mean(xs), _mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if min(len(xs), len(ys)) < 3:
        return None
    return pearson(_ranks(xs), _ranks(ys))


def _sse(ys: list[float]) -> float:
    m = _mean(ys)
    return sum((y - m) ** 2 for y in ys)


def _best_split(xs: list[float], ys: list[float], min_group: int = 3) -> dict[str, Any] | None:
    """按 x 排序后寻找使两段均值模型 SSE 最小的单临界点。"""
    n = len(xs)
    if n < min_group * 2:
        return None
    order = sorted(range(n), key=lambda i: xs[i])
    sx = [xs[i] for i in order]
    sy = [ys[i] for i in order]
    base_sse = _sse(sy)
    best: dict[str, Any] | None = None
    for cut in range(min_group, n - min_group + 1):
        # 相同 x 值不能被切开：切点两侧 x 必须有严格间隔
        if sx[cut - 1] == sx[cut]:
            continue
        left, right = sy[:cut], sy[cut:]
        sse = _sse(left) + _sse(right)
        gain = base_sse - sse
        if best is None or gain > best["gain"]:
            best = {
                "cut": cut,
                "threshold": round((sx[cut - 1] + sx[cut]) / 2, 4),
                "left_n": cut,
                "right_n": n - cut,
                "left_mean": round(_mean(left), 4),
                "right_mean": round(_mean(right), 4),
                "sse": round(sse, 4),
                "base_sse": round(base_sse, 4),
                "gain": round(gain, 4),
            }
    if best is None:
        return None
    best["step_r2"] = round(best["gain"] / best["base_sse"], 4) if best["base_sse"] > 1e-12 else 0.0
    best["effect"] = round(best["right_mean"] - best["left_mean"], 4)
    return best


def threshold_analysis(xs: list[float], ys: list[float], n_perm: int = 2000, seed: int = 42, min_group: int = 3) -> dict[str, Any]:
    """临界点分析 + 置换检验（max-statistic，控制“到处找切点”的多重比较问题）。"""
    n = min(len(xs), len(ys))
    xs, ys = [float(v) for v in xs[:n]], [float(v) for v in ys[:n]]
    obs = _best_split(xs, ys, min_group)
    if obs is None:
        return {"ok": False, "error": f"至少需要 {min_group * 2} 组有效观测才能做临界点检测。"}
    rng = random.Random(seed)
    perm_ys = list(ys)
    exceed = 0
    for _ in range(max(1, int(n_perm))):
        rng.shuffle(perm_ys)
        other = _best_split(xs, perm_ys, min_group)
        if other and other["gain"] >= obs["gain"] - 1e-12:
            exceed += 1
    p_value = (1 + exceed) / (n_perm + 1)
    return {
        "ok": True,
        "n": n,
        "method": "两段均值分割（最小化组内平方和）+ 置换检验（max-statistic）",
        "threshold": obs["threshold"],
        "left_n": obs["left_n"],
        "right_n": obs["right_n"],
        "left_mean": obs["left_mean"],
        "right_mean": obs["right_mean"],
        "effect": obs["effect"],
        "step_r2": obs["step_r2"],
        "permutation_p": round(p_value, 4),
        "n_perm": int(n_perm),
        "min_group": min_group,
    }


def _fmt(v: Any, nd: int = 2) -> str:
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def generate_paper(topic: str, x_label: str, y_label: str, stats: dict[str, Any]) -> str:
    n = stats.get("n", 0)
    r = stats.get("pearson_r")
    rho = stats.get("spearman_rho")
    th = stats.get("threshold") or {}
    caveat = (
        "⚠️ 本研究为趣味统计演示，样本量有限，所有结论仅限于当前输入数据，不足以推断因果关系。"
        if n < 30 else
        "本研究基于所给观测数据做确定性复算；观察性相关仍不等同于因果关系。"
    )
    if th:
        result_line = (
            f"临界点检测把观测按 **{x_label}** 排序后，在 **{_fmt(th.get('threshold'))}** 处取得最小两段平方和："
            f"阈值以下平均 **{_fmt(th.get('left_mean'))}**（n={th.get('left_n')}），"
            f"阈值以上平均 **{_fmt(th.get('right_mean'))}**（n={th.get('right_n')}），"
            f"跳变效应 {_fmt(th.get('effect'))}，阶跃模型 R²={_fmt(th.get('step_r2'), 3)}，"
            f"置换检验 p={_fmt(th.get('permutation_p'), 3)}。"
        )
    else:
        result_line = "有效观测不足以拟合临界点模型，因此仅报告整体相关。"
    return f"""# {topic}：一项一本正经的临界点研究

## 摘要

我们招募了 **{n}** 组“观测样本”（主要是实验室里顺手记录的数据），检验 **{x_label}** 与 **{y_label}** 之间是否存在传说中的“过线就变”现象。
结果显示：Pearson r = {_fmt(r, 3)}，Spearman ρ = {_fmt(rho, 3)}。{result_line}

## 1. 引言

自古以来，人类就相信“适量最好，过量出事”。为了把这一朴素信念包装成学术论文，我们决定用一个两段均值模型，认真地找一找那条线到底在哪。

## 2. 方法

- 变量 X：{x_label}；变量 Y：{y_label}。
- 相关分析：Pearson 积矩相关与 Spearman 等级相关。
- 临界点检测：按 X 排序，穷举所有合法切点，选择组内平方和（SSE）最小者；切点两侧至少保留 3 个观测，且相同 X 值不拆分。
- 显著性：对 Y 做 {stats.get('n_perm', 0)} 次随机置换并重新搜索最优切点，采用 max-statistic 置换检验控制多重比较。

## 3. 结果

{result_line}

## 4. 讨论

如果临界点真的存在，它可能意味着“过线”之后系统进入了另一种快乐/效率/专注状态；也可能只是我们的样本恰好如此。
学术上的标准回答是：需要更大样本、随机对照与预注册分析计划。

## 5. 局限与声明

{caveat}

> 本论文由 ignobel_lab v{VERSION} 依据实际输入数据自动计算并排版，不含任何虚构引用。
"""


def run_ignobel(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """B06 统一入口：计算统计量、生成幽默短论文与一页总结卡 bundle。"""
    data = dict(DEFAULT_DATASET)
    if isinstance(payload, dict):
        for k in ("topic", "x_label", "y_label", "x_unit", "y_unit"):
            if payload.get(k):
                data[k] = str(payload[k])
        if payload.get("pairs"):
            data["pairs"] = payload["pairs"]
        elif payload.get("x") and payload.get("y"):
            data["pairs"] = [[a, b] for a, b in zip(payload["x"], payload["y"])]

    xs: list[float] = []
    ys: list[float] = []
    for pair in data.get("pairs") or []:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        x, y = _num(pair[0]), _num(pair[1])
        if x is not None and y is not None:
            xs.append(x)
            ys.append(y)
    n = len(xs)
    if n < 6:
        return {"ok": False, "scene": "ignobel", "error": "请至少提供 6 组有效 (x, y) 观测。"}

    r = pearson(xs, ys)
    rho = spearman(xs, ys)
    th = threshold_analysis(xs, ys, n_perm=int((payload or {}).get("n_perm") or 2000) if isinstance(payload, dict) else 2000)
    stats = {
        "n": n,
        "x_label": data["x_label"],
        "y_label": data["y_label"],
        "pearson_r": round(r, 4) if r is not None else None,
        "spearman_rho": round(rho, 4) if rho is not None else None,
        "n_perm": 2000,
        "threshold": {k: th[k] for k in ("threshold", "left_n", "right_n", "left_mean", "right_mean", "effect", "step_r2", "permutation_p")} if th.get("ok") else None,
        "x_min": min(xs), "x_max": max(xs), "y_min": min(ys), "y_max": max(ys),
    }
    paper_md = generate_paper(data["topic"], data["x_label"], data["y_label"], stats)

    rows: list[list[str]] = []
    if th.get("ok"):
        rows = [
            ["临界阈值", _fmt(th["threshold"])],
            ["阈值以下均值", f"{_fmt(th['left_mean'])}（n={th['left_n']}）"],
            ["阈值以上均值", f"{_fmt(th['right_mean'])}（n={th['right_n']}）"],
            ["阶跃效应 / R²", f"{_fmt(th['effect'])} / {_fmt(th['step_r2'], 3)}"],
            ["置换检验 p", _fmt(th["permutation_p"], 3)],
            ["Pearson r / Spearman ρ", f"{_fmt(r, 3)} / {_fmt(rho, 3)}"],
        ]
    findings = [
        {"id": "IG-01", "title": f"临界点候选：{data['x_label']} ≈ {th.get('threshold')}" if th.get("ok") else "未找到稳定临界点",
         "status": "warn" if (th.get("ok") and th.get("permutation_p", 1) < 0.1) else "info",
         "category": "临界点检测", "metric": f"p={th.get('permutation_p')}" if th.get("ok") else "n<6",
         "summary": "两段均值模型在候选切点处取得最小 SSE；是否可推广仍需更大样本复核。", "anchor_id": "IGN:threshold"},
        {"id": "IG-02", "title": "整体相关方向与强度", "status": "info", "category": "相关分析",
         "metric": f"r={_fmt(r, 3)}", "summary": f"n={n} 组观测；观察性相关不等同于因果。", "anchor_id": "IGN:corr"},
    ]
    case_bundle = {
        "title": f"B06 · {data['topic']}",
        "subtitle": "趣研实验室：临界点检测 × 置换检验 × 一页总结卡（数据来自本次输入）",
        "meta": {"project": "研序 · 趣研实验室", "track": "B06 趣味科研", "generated_at": "实时计算"},
        "badges": [
            {"label": f"n={n} 组观测", "status": "info"},
            {"label": "确定性复算", "status": "pass"},
            {"label": "置换检验", "status": "pass"},
            {"label": "不虚构引用", "status": "pass"},
        ],
        "kpis": [
            {"label": "Pearson r", "value": _fmt(r, 3), "subtext": "线性相关", "tone": "cyan"},
            {"label": "Spearman ρ", "value": _fmt(rho, 3), "subtext": "等级相关", "tone": "indigo"},
            {"label": "临界点", "value": _fmt(th.get("threshold")) if th.get("ok") else "—", "subtext": data["x_label"], "tone": "amber"},
            {"label": "置换 p 值", "value": _fmt(th.get("permutation_p"), 3) if th.get("ok") else "—", "subtext": "max-statistic 2000 次", "tone": "emerald"},
        ],
        "matrix": {"columns": ["统计量", "取值"], "rows": rows or [["观测数", str(n)]]},
        "findings": findings,
        "audit_trace": [
            {"id": "IGN:threshold", "anchor": "IGN:threshold", "source": "ignobel_lab · threshold_analysis",
             "quote": f"threshold={th.get('threshold')} step_r2={th.get('step_r2')} p={th.get('permutation_p')}",
             "status": "pass" if th.get("ok") else "info", "note": "按 x 排序穷举合法切点并做置换检验。"},
            {"id": "IGN:corr", "anchor": "IGN:corr", "source": "ignobel_lab · pearson / spearman",
             "quote": f"r={r} rho={rho} n={n}", "status": "info", "note": "观察性相关不等同于因果。"},
        ],
        "outline_markdown": paper_md,
    }
    return {
        "ok": True,
        "scene": "ignobel",
        "module": MODULE_NAME,
        "version": VERSION,
        "stats": stats,
        "paper_markdown": paper_md,
        "case_bundle": case_bundle,
    }
