"""时间感知: 把 AI 估算的工时校准成接近真实的挂钟时间, 并估算项目完成时间。

背景(依据搜索到的几个时间感知类 skill 的共同结论, 以及本项目线上 18 个已完成任务的实测):
  1. 模型凭训练数据按“人类团队”估时(“写一个模块=半天”), 对本地 AI 自动编码严重偏高。线上实测:
     估 45 分钟的任务实际 4~8 分钟, 实际/估算中位数仅 0.19。
  2. 但失败重试、受阻、等依赖的任务会拖到估算的 4~9 倍, 平均值会掩盖这种两头错, 所以不能只用一个固定倍数。
  3. 因此: 用本项目已完成任务的“实际耗时/估算”做校准系数(取稳健的中位数, 样本不足时用先验平滑),
     预计完成时间 = 各成员队列的关键路径(按并行度、依赖和人员实际吞吐), 再叠加受阻重试的期望损耗。
所有函数都是纯函数, 方便单测; 数据由调用方从 tasks 表读出。"""
import statistics

# 先验: 没有足够样本时的校准系数。AI 自动编码通常比模型估的快得多, 取保守的 0.5 而不是实测的 0.19。
PRIOR_RATIO = 0.5
PRIOR_WEIGHT = 4        # 先验相当于 4 个样本, 样本越多越信实测
MIN_RATIO, MAX_RATIO = 0.12, 2.5
FLOOR_MIN = 3.0         # 任何任务至少要这么久(拉代码、起步、提交、汇报)
RETRY_COST = 0.35       # 每次受阻重试额外损耗: 估算时长的 35%


def done_samples(tasks):
    """已完成且有起止时间的任务 -> [(估算分钟, 实际分钟)]。排除重试过的(attempts 在完成时被清零, 用 started 间隔近似)。"""
    out = []
    for t in tasks:
        if t.get("status") != "done" or not t.get("started_at") or not t.get("finished_at"):
            continue
        est = float(t.get("est_min") or 0)
        act = (t["finished_at"] - t["started_at"]) / 60.0
        if est > 0 and 0 < act < 24 * 60:
            out.append((est, act))
    return out


def calibration(tasks):
    """返回 {ratio, samples, spread}: 实际/估算 的校准系数。
    用“加权中位数 + 先验平滑”: 工时越大的任务权重越大(更能代表整体), 先验按 PRIOR_WEIGHT 个样本折入。"""
    s = done_samples(tasks)
    if not s:
        return {"ratio": PRIOR_RATIO, "samples": 0, "spread": None}
    ratios = sorted((a / e, e) for e, a in s)
    half, acc, med = sum(w for _, w in ratios) / 2.0, 0.0, ratios[-1][0]
    for r, w in ratios:
        acc += w
        if acc >= half:
            med = r
            break
    n = len(s)
    ratio = (med * n + PRIOR_RATIO * PRIOR_WEIGHT) / (n + PRIOR_WEIGHT)
    ratio = max(MIN_RATIO, min(MAX_RATIO, ratio))
    spread = round(statistics.pstdev([a / e for e, a in s]), 2) if n > 1 else None
    return {"ratio": round(ratio, 3), "samples": n, "spread": spread}


def task_minutes(t, ratio):
    """单个任务的真实预期耗时(分钟): 校准后的估算 * 剩余比例, 并叠加受阻重试的期望损耗。"""
    est = float(t.get("est_min") or 30)
    left = 0.0 if t.get("status") == "done" else (1.0 - max(0, min(99, t.get("progress") or 0)) / 100.0)
    base = max(FLOOR_MIN, est * ratio) * left
    attempts = int(t.get("attempts") or 0)
    if t.get("status") == "blocked":
        base += est * ratio * RETRY_COST * min(attempts, 5)
    return base


def forecast(tasks, members_online, now_min=0.0, slots_per_member=2, ratio=None):
    """模拟调度, 估算项目还需多少分钟。
    模型: 每位成员最多并行 slots_per_member 个任务; 依赖满足才能开始; 负责人离线的任务由空闲者接手(吞吐按在线人数算);
    用事件模拟(最早完成优先), 得到 makespan 和关键路径。返回 {remaining_min, per_member:{id:分钟}, critical:[task ids]}。"""
    cal = calibration(tasks) if ratio is None else {"ratio": ratio}
    r = cal["ratio"]
    todo = [t for t in tasks if t.get("status") != "done"]
    if not todo:
        return {"remaining_min": 0.0, "per_member": {}, "critical": [], "ratio": r}
    by_id = {t["id"]: t for t in tasks}
    dur = {t["id"]: task_minutes(t, r) for t in todo}
    # 有效依赖: 忽略环的回边、忽略指向已完成任务的依赖
    deps = {t["id"]: [d for d in t.get("deps_eff", t.get("deps", [])) if d in dur] for t in todo}
    online = set(members_online)
    free_at = {}          # (member, slot) -> 可用时间
    finish = {}           # task id -> 完成时刻
    pending = sorted(todo, key=lambda t: (t.get("priority") or 5, t["id"]))
    guard = 0
    while pending and guard < 10000:
        guard += 1
        progressed = False
        for t in list(pending):
            if any(d not in finish for d in deps[t["id"]]):
                continue
            who = t.get("assignee")
            if who not in online and online:      # 负责人不在线: 由最空闲的在线成员接手
                who = min(online, key=lambda m: min((free_at.get((m, s), 0.0) for s in range(slots_per_member)), default=0.0))
            slot = min(range(slots_per_member), key=lambda s: free_at.get((who, s), 0.0))
            ready = max([finish[d] for d in deps[t["id"]]] + [0.0])
            st = max(ready, free_at.get((who, slot), 0.0))
            fin = st + dur[t["id"]]
            free_at[(who, slot)] = fin
            finish[t["id"]] = fin
            pending.remove(t)
            progressed = True
        if not progressed:
            break
    makespan = max(finish.values(), default=0.0)
    per_member = {}
    for t in todo:
        per_member[t.get("assignee") or 0] = per_member.get(t.get("assignee") or 0, 0.0) + dur[t["id"]]
    # 关键路径: 从最晚完成的任务沿“最晚完成的前驱”回溯
    crit, cur = [], max(finish, key=finish.get, default=None)
    while cur is not None:
        crit.append(cur)
        ds = deps[cur]
        cur = max(ds, key=lambda d: finish[d]) if ds else None
    return {"remaining_min": round(makespan, 1), "per_member": {k: round(v, 1) for k, v in per_member.items()},
            "critical": crit[::-1], "ratio": r, "unscheduled": [t["id"] for t in pending]}


def fairness(tasks, members):
    """负载均衡指标: 每位成员当前待做的“真实分钟数”, 以及最忙/最闲之比。用于调度器判断是否需要再平衡。"""
    cal = calibration(tasks)
    load = {m: 0.0 for m in members}
    for t in tasks:
        if t.get("status") != "done" and t.get("assignee") in load:
            load[t["assignee"]] += task_minutes(t, cal["ratio"])
    vals = sorted(load.values())
    hi, lo = (vals[-1], vals[0]) if vals else (0.0, 0.0)
    return {"load": {k: round(v, 1) for k, v in load.items()}, "max": round(hi, 1), "min": round(lo, 1),
            "imbalance": round(hi / max(lo, 5.0), 2)}
