# TeamAgent 2.7.0 科研 CPU 实验复现样例与试点验证记录

> 本文档作为课题组演示与试点入口交接，包含：**可拷贝的固定 CPU 合成实验样例**、**从创建到第二位成员干净环境复跑的标准流程**、**三阶段验收状态与试点事件说明**及**隔离环境实测验证记录（1 次成功 + 1 次失败）**。

---

## 一、固定 CPU 合成样例规格（可拷贝演示模板）

通过 `POST /api/papers/<pid>/repro/sample` 一键在 `paper/p<pid>/<work_key>/` 下生成并执行：

| 文件 | 用途 |
| --- | --- |
| `data/linear_sample.csv` | 固定合成数据：`x` 为 `0..9`，`y = 2x + 1`（10 行，SHA-256 `33383eeafabf9ba13fc7fed3075550d72846574c56fd1ac5e0d1afe1067aed20`） |
| `requirements.lock` | 子目录依赖锁（本样例为纯 Python 3.10+ 标准库零外部依赖；真实任务可按需锁定第三方包版本） |
| `experiment.json` | 声明 `entrypoint`、`data_sha256`、`data_version`、`env_id`、`params`（`seed`、`repeats`、`data_version`）与可配置指标容差 `metrics` |
| `run_experiment.py` | 独立 CPU 执行入口，校验数据 SHA-256 与子目录依赖锁，执行最小二乘拟合，产出 `results.json`、`run.log` 与 `figure.svg` |
| `README.md` | 运行命令、参数与预期输出说明 |

### 样例预期指标与容差规则
- `n = 10`：**精确相等**（`exact: true`，单位 `count`）
- `slope = 2.0`：浮点绝对误差 `≤ 1e-8`（单位 `y/x`）
- `intercept = 1.0`：浮点绝对误差 `≤ 1e-8`（单位 `y`）
- `mae = 0.0`：浮点绝对误差 `≤ 1e-8`（单位 `y`）

> 真实科研任务可在 `POST /api/papers/<pid>/repro/sample` 或 `experiment.json` 中按指标自定义 `unit`、`data_version`、`seed`、`repeats`、`exact` / `abs_tol`。

---

## 二、课题组端到端试点操作步骤

1. **创建、分工与运行**：在论文工作区调用 `POST /api/papers/<pid>/repro/sample`（指定 `assignee`、`sections`、`seed`、`repeats`、`data_version`），系统生成实验代码与数据并执行，自动落盘 `results.json`、`run.log`、`figure.svg`，写入 `pilot.first_run` 审计事件。
2. **撰写、送审与批准**：负责人将结果与图表插入章节正文并提交审核（`POST /api/papers/sections/<sid>/submit`），审核人按修订号批准（`POST /api/papers/sections/<sid>/review`）。
3. **补齐材料与冻结快照**：提交 9 项正式交付材料后执行 `POST /api/papers/<pid>/package/settings`（`{"freeze": true}`），生成 `schema_version: "2.7.0"` 不可变快照，完整关联正文修订号、代码版本、数据校验值、子目录依赖锁、运行环境标识、执行入口、参数、结果与签核记录。
4. **第二位成员干净环境复跑**：
   - 另一位成员下载冻结复现包：`GET /api/papers/<pid>/repro-bundle?download=1`（受限资料未获授权将返回 `403` 拦截）。
   - 解压到全新干净目录并执行：
     ```bash
     python verify_repro.py
     ```
   - 校验器依次核对：① 全部代码与数据文件 SHA-256；② 根目录与子目录 `requirements.lock` / `requirements.txt` 依赖；③ 运行 `entrypoint` 并核验 `results.json`、`run.log`、图表；④ 按配置容差比对全部指标，生成 `_repro_out/repro-report.json`。
5. **回传复跑证据与正式验收**：
   - 第二位成员调用 `POST /api/papers/<pid>/repro/runs`（`kind: "internal_repro"`）提交复跑报告（系统校验非冻结人本人且快照摘要一致），写入 `pilot.first_repro` 事件。
   - 管理员/论文发起人调用 `POST /api/papers/<pid>/repro/accept` 完成正式验收，写入 `pilot.formal_accept` 事件。
   - 外部验证记录通过 `POST /api/papers/<pid>/repro/runs`（`kind: "external_verify"`）登记，强制要求携带实际可核验凭据 `credentials`（否则 `422` 拒绝）。

---

## 三、三阶段状态定义（`GET /api/papers/<pid>/repro/status`）

| 状态字段 | 界面展示文案 | 判定依据 |
| --- | --- | --- |
| `materials_frozen` | **材料已冻结** | 存在最新正式快照且所有章节 `rev` 与 `status='done'` 均与快照一致（章节重新打开修订后自动失效并标出 `stale_snapshot: true`） |
| `experiment_runnable` | **实验可运行** | 存在通过的 `first_run` 或 `internal_repro` 运行记录 |
| `internal_repro_passed` | **组内复跑通过** | 在 `materials_frozen` 成立的前提下，存在由第二位成员针对当前快照摘要执行并通过的 `internal_repro` 记录 |

---

## 四、隔离环境干净复跑实测记录

### 测试环境
- **操作系统**：`Windows-11-10.0.26300-SP0`（AMD64）
- **Python 运行时**：`Python 3.12.10`（`env_id: python-3.12.10-stdlib`）
- **数据库**：隔离 MySQL `8.0.45`（`127.0.0.1:13306`）

### 记录 1：干净环境复跑成功（`verify_repro.py` 退出码 `0`）
- **Manifest SHA-256**：`78ad88f9e65cfc0075e28b2cadd70207abdda14815c8ce2571735513de5fe28d`
- **输入数据 SHA-256**：`33383eeafabf9ba13fc7fed3075550d72846574c56fd1ac5e0d1afe1067aed20`
- **执行耗时**：`163.22 ms`
- **指标核对结果**：
  - `n`：实际 `10` / 期望 `10`（精确相等，`passed: true`）
  - `slope`：实际 `2.0` / 期望 `2.0`（偏差 `0.0 ≤ 1e-8`，`passed: true`）
  - `intercept`：实际 `1.0` / 期望 `1.0`（偏差 `0.0 ≤ 1e-8`，`passed: true`）
  - `mae`：实际 `0.0` / 期望 `0.0`（偏差 `0.0 ≤ 1e-8`，`passed: true`）
- **产物校验**：
  - `results.json` SHA-256：`a4dd455e9247697d4b172a23ce688ef0ab16ba819cebe40ea25ce44449d12792`
  - `run.log` SHA-256：`c6a7d3414657c5a3b753b6661f5e20640cf839aec88ed615b550cd29d9e25848`
  - `figure.svg` SHA-256：`1bde8d342ad671195041feda59e9fe4872703f2d98f0669f636539621ec3067e`

### 记录 2：故障注入复跑失败 — 数据不匹配（`verify_repro.py` 退出码 `1`）
- **故障注入**：将干净目录中的 `paper/p1/cpu-sample/data/linear_sample.csv` 篡改为 `x,y\n0,100\n1,200\n`
- **返回状态**：`ok: false`，`reason_code: "data_mismatch"`
- **错误信息**：`文件校验值不匹配：paper/p1/cpu-sample/data/linear_sample.csv（期望 33383eeafabf，实际 be0af6a76a46）`
- **下一步指引**：`请核对原始数据或代码版本，勿在未重新冻结的情况下直接修改冻结包内文件`
