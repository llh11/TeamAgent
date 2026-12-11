# TeamAgent 3.1.0 Forge 配对评测与下一轮策略准入建议

本文档记录 TeamAgent 3.1.0 受控 Forge 配对评测的可重复执行方式、实际产出的对照结果、成本计算方式、治理与回退路径，以及下一轮策略准入建议。

## 1. 可重复执行的评测入口

- **命令行入口**：
  ```bash
  python scripts/run_forge_eval.py \
    --strategy-id strat-pilot-csv-chart-lock \
    --strategy-version v1.0 \
    --order-mode alternating \
    --seed 42 \
    --out-md docs/Forge配对评测实测报告-3.1.0样例输出.md
  ```
- **API 与界面入口**：
  - `GET /api/engine/eval/samples`：查看 12 个受控任务样例（6 调优 + 6 盲测）与预设规则。
  - `POST /api/engine/eval/batches`（或网页端「研发控制平面 → Runner & Forge → 运行 12 样例配对评测 (ON/OFF)」）：在团队内执行配对批次并持久化 `forge_eval_batches` 与 `forge_eval_runs`。
  - `POST /api/engine/eval/batches/<batch_id>/decision`：管理员人审决策（`approve_trial` / `keep_candidate` / `quarantine`）。
  - `POST /api/engine/eval/strategies/<strategy_id>/rollback`：已有或试用策略的撤销与回退入口。
  - `POST /api/engine/eval/strategies/<strategy_id>/share`：团队外分享门禁（强制要求 `authorized=true`、≥10 字真实适用性说明及已通过盲测与人审）。

## 2. 实际产出的对照结果摘要（`forge-bench-v1.0`）

完整逐次运行记录（含 24 次运行的退出码、产物 SHA-256、耗时、审核时间与检查说明）见命令行实测产出文件：[Forge配对评测实测报告-3.1.0样例输出.md](Forge配对评测实测报告-3.1.0样例输出.md)。

- **策略 ID / 版本**：`strat-pilot-csv-chart-lock` / `v1.0`
- **样本版本与数量**：`forge-bench-v1.0`，共 **12 个受控任务**（调优 `tuning` 6 个 + 盲测 `blind` 6 个，覆盖 CSV 单位校验、冻结输入 SVG 图表生成、依赖锁缺失识别），交替顺序（`alternating`, `seed=42`）执行 **24 次配对运行**。
- **固定基线**：模型 `fixed-local-eval-v1` · 环境 `teamagent-eval-env-py312` · 单任务预算上限 `¥5.0`。
- **盲测对照结果（Forge ON vs Forge OFF）**：
  - 合格数 / 总运行数：`6 / 6`（ON） vs `3 / 6`（OFF）
  - 检查通过率：`100.00%`（ON） vs `50.00%`（OFF），提升 `+50.00%`
  - 严重错误数：`0`（ON） vs `0`（OFF）（规则上限 `0`）
  - 平均审核时间：`18.0s`（ON） vs `49.0s`（OFF），减少 `31.00s`
  - 返工率：`0.00% (0/6)`（ON） vs `50.00% (3/6)`（OFF），降低 `-50.00%`
  - 每份合格成果成本：`¥0.42`（ON） vs `¥0.80`（OFF），成本比 `0.525`（规则上限 `1.15`）
- **成本计算方式**：
  `cost_per_qualified = sum(cost_cny) / qualified_count`，其中 `qualified_count` 仅计入 `exit_code == 0` 且 `severe_error == 0` 的运行；当 `qualified_count == 0` 时记为 `null` 并触发退化拦截。

## 3. 退化与证据不足拦截验证（隔离 MySQL 8.0.45）

- **检查退化 / 严重错误**（`profile="check_regression"`）：判定 `reject_check_regression`，自动进入 `quarantined` 状态，拒绝 `approve_trial`（HTTP `422`）。
- **成本劣化**（`profile="cost_degradation"`）：每份合格成果成本比超限（`> 1.15`），判定 `reject_cost_degradation`，留在 `candidate` 状态，拒绝 `approve_trial`（HTTP `422`）。
- **盲测样本不足**（`max_blind_tasks=2 < 6`）：判定 `insufficient_evidence`，留在 `candidate` 状态，拒绝 `approve_trial`（HTTP `422`）。

## 4. 下一轮策略准入建议

1. **先单团队试用，再扩充真实脱敏盲测集**：`strat-pilot-csv-chart-lock@v1.0` 已在合成盲测集上满足通过率、零严重错误与单位成本规则，建议经管理员人审后先在 **1 个获准试点团队** 内进入 `trial` 状态，并收集至少 10 条真实脱敏任务作为 `forge-bench-v2.0` 的盲测补充集。
2. **保留回退开关**：试用期内若在真实任务出现检查失败或每份合格成果成本比高于 `1.15`，立即通过 `/api/engine/eval/strategies/<id>/rollback` 回退至 `candidate` 或 `quarantined`。
3. **跨团队分享前提**：仅在单团队试用期无严重错误且完成真实适用边界复核后，方可按明确授权（`authorized=true` + 适用性说明）开放团队外共享。
