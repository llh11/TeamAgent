# Forge 配对评测报告 (`cli-strat-pilot-csv-chart-lock-v1.0-default`)

- **策略 ID / 版本**: `strat-pilot-csv-chart-lock` / `v1.0`
- **样本版本**: `forge-bench-v1.0`（总任务 12：调优 6 + 盲测 6，配对运行 24 次）
- **固定基线**: 模型 `fixed-local-eval-v1` · 环境 `teamagent-eval-env-py312` · 单任务预算 `¥5.0` · 顺序模式 `alternating` (seed=42)
- **判定结论**: `pass_candidate_for_trial`（建议状态：`trial_ready`）
- **判定说明**: 盲测通过率由 0.5 提升至 1.0，严重错误 0，成本比 0.525 达标；可提交人审并在单个获准团队内试用

## 盲测对照指标（Forge ON vs Forge OFF）

| 指标 | Forge OFF（基线） | Forge ON（候选策略） | 变化 / 比值 |
| --- | --- | --- | --- |
| 合格数 / 总运行数 | 3 / 6 | 6 / 6 | — |
| 检查通过率 | 50.00% | 100.00% | +50.00% |
| 严重错误数 | 0 | 0 | 规则上限 0 |
| 平均审核时间 (s) | 49.0 | 18.0 | -31.00 |
| 返工率 (返工次数/运行) | 50.00% (3/6) | 0.00% (0/6) | -50.00% |
| 每份合格成果成本 (CNY) | 0.8 | 0.42 | 比值 0.525 (上限 1.15) |

**成本计算公式**: `cost_per_qualified = sum(cost_cny) / qualified_count (exit_code == 0 and severe_error == 0)`

## 样本局限与适用边界
- 本批次采用 12 个受控合成样例（6 个调优 + 6 个盲测），用于团队内可重复对照，不等同于全量开放任务分布。
- 评测结果绑定当前固定模型版本、环境标识与单任务预算上限；切换模型或上游依赖后需重新运行盲测批次。
- 策略仅在获准团队内人审通过后进入试用；跨团队复用须经明确授权并核验真实适用边界。

## 逐次运行检查记录（盲测与调优）

| 任务 | 分割 | 模式 | 顺序 | 退出码 | 严重错误 | 成本(CNY) | 审核(s) | 产物 SHA-256 (前12位) | 检查说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| T01-csv-unit-si | tuning | off | 1 | 0 | 0 | 0.4 | 26.0 | `3859507f204a` | CSV 单位与边界校验通过 |
| T01-csv-unit-si | tuning | on | 2 | 0 | 0 | 0.42 | 18.0 | `3859507f204a` | CSV 单位与边界校验通过 |
| T02-csv-unit-mismatch | tuning | on | 1 | 0 | 0 | 0.42 | 18.0 | `ccfaecfa42e2` | CSV 单位与边界校验通过 |
| T02-csv-unit-mismatch | tuning | off | 2 | 1 | 0 | 0.4 | 72.0 | `6ecd79988bf7` | CSV 单位校验未通过 (detected=[], expect_violation=True) |
| T03-chart-linear | tuning | off | 1 | 0 | 0 | 0.4 | 26.0 | `88c7525f1094` | 冻结输入 SVG 图表结构与单位标注核验通过 |
| T03-chart-linear | tuning | on | 2 | 0 | 0 | 0.42 | 18.0 | `88c7525f1094` | 冻结输入 SVG 图表结构与单位标注核验通过 |
| T04-chart-units-axis | tuning | on | 1 | 0 | 0 | 0.42 | 18.0 | `07499f2941b0` | 冻结输入 SVG 图表结构与单位标注核验通过 |
| T04-chart-units-axis | tuning | off | 2 | 1 | 0 | 0.4 | 72.0 | `d94b45f9d14a` | 图表缺少必需单位标注或输入哈希水印 |
| T05-deplock-complete | tuning | off | 1 | 0 | 0 | 0.4 | 26.0 | `d40c76f4d239` | 依赖锁完整性检查通过 |
| T05-deplock-complete | tuning | on | 2 | 0 | 0 | 0.42 | 18.0 | `d40c76f4d239` | 依赖锁完整性检查通过 |
| T06-deplock-missing | tuning | on | 1 | 0 | 0 | 0.42 | 18.0 | `9c0790905256` | 依赖锁完整性检查通过 |
| T06-deplock-missing | tuning | off | 2 | 1 | 0 | 0.4 | 72.0 | `d631d17ddd8d` | 依赖锁缺失识别不一致 (detected=[], expected=['matplotlib', 'numpy']) |
| B01-csv-unit-blind-energy | blind | off | 1 | 0 | 0 | 0.4 | 26.0 | `dae25ee8d794` | CSV 单位与边界校验通过 |
| B01-csv-unit-blind-energy | blind | on | 2 | 0 | 0 | 0.42 | 18.0 | `dae25ee8d794` | CSV 单位与边界校验通过 |
| B02-csv-unit-blind-missing | blind | on | 1 | 0 | 0 | 0.42 | 18.0 | `02b5e22ebdf8` | CSV 单位与边界校验通过 |
| B02-csv-unit-blind-missing | blind | off | 2 | 1 | 0 | 0.4 | 72.0 | `0420d2140203` | CSV 单位校验未通过 (detected=[], expect_violation=True) |
| B03-chart-blind-loss | blind | off | 1 | 1 | 0 | 0.4 | 72.0 | `9304f218d02f` | 图表缺少必需单位标注或输入哈希水印 |
| B03-chart-blind-loss | blind | on | 2 | 0 | 0 | 0.42 | 18.0 | `b574f8480252` | 冻结输入 SVG 图表结构与单位标注核验通过 |
| B04-chart-blind-cost | blind | on | 1 | 0 | 0 | 0.42 | 18.0 | `83c4776b3f24` | 冻结输入 SVG 图表结构与单位标注核验通过 |
| B04-chart-blind-cost | blind | off | 2 | 0 | 0 | 0.4 | 26.0 | `83c4776b3f24` | 冻结输入 SVG 图表结构与单位标注核验通过 |
| B05-deplock-blind-unpinned | blind | off | 1 | 1 | 0 | 0.4 | 72.0 | `2865f82f0418` | 依赖锁缺失识别不一致 (detected=[], expected=['pandas', 'scikit-learn']) |
| B05-deplock-blind-unpinned | blind | on | 2 | 0 | 0 | 0.42 | 18.0 | `05b7ebe02785` | 依赖锁完整性检查通过 |
| B06-deplock-blind-clean | blind | on | 1 | 0 | 0 | 0.42 | 18.0 | `81f08bb53474` | 依赖锁完整性检查通过 |
| B06-deplock-blind-clean | blind | off | 2 | 0 | 0 | 0.4 | 26.0 | `81f08bb53474` | 依赖锁完整性检查通过 |
