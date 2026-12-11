# TeamAgent 2.9.0 本地隔离 Runner 最小路径与试点准入说明

> 本轮交付严格以**本地验证**为边界，未默认向团队全量开放。团队开放须以 2.8.0 试点测量中持续出现明确的环境不一致、断网恢复或算力资源需求证据为前提。

---

## 一、最小 Runner 路径与安全边界

- **接入范围**：从 Studio 验证命令切入，使用 **1 个本地节点**（`kind="local"`）+ **1 个固定镜像**（`python:3.12-slim`），以本地隔离执行和有限资源（`cpus`、`memory_mb`、`timeout_sec`、`max_output_bytes`）为边界。
- **隔离执行与显式宿主机选择**：
  - `mode="isolated"` 使用 hardened Docker 命令：工作区只读挂载（`:/workspace:ro`）、专用输出目录读写挂载（`:/output:rw`、`TEAMAGENT_OUTPUT_DIR=/output`）、`--network none`、`--read-only`、`--cap-drop ALL`、`--pids-limit 128` 与 `--cpus`/`--memory`。
  - 隔离环境（Docker）不可用时返回 `state="isolation_unavailable"` 与明确恢复选项（`start_docker_and_retry` / `explicit_host_mode`），**绝不隐式降级到宿主机**；宿主机执行仅在显式传 `mode="host"` 时启用。
- **专用输出目录与写回比对**：
  - `POST /api/runners/jobs/claim` 登记 `workspace_snapshot`（当前文件 `rev`/`sha`）、`inputs`、`outputs`、`data_scope`、`limits` 并占用 `task_leases` 与 Runner 槽位，返回 `dispatch_state="assigned_and_running"`（界面展示 **「已分配并执行」**，与 `POST /api/runners/route` 的 **「推荐」** 严格区分）。
  - `POST /api/runners/jobs/<id>/complete` 写回前原子校验：① `delivery_id` 幂等去重；② 输出路径在任务 `owns` 及登记的 `outputs` 内（越权返回 `403`）；③ 目标文件当前 `rev == snapshot_rev`（并发修改冲突返回 `409`）；④ 文件 SHA-256 与上报校验值一致，保留 `exit_code` 与 `artifact_digests`。
- **权限与多项目隔离**：
  - `runner_nodes` 纳入团队共享表，`meta.allowed_projects` 严格限制获准项目，未指派项目领取直接返回 `403`。
  - 敏感输入 `data_scope.input_assets` 经 `humans._can_access_asset` 校验，未获授权的受限资料返回 `403`。

---

## 二、本地实测结果分类报告

1. **本地执行测试（显式 `mode="host"` + 合成任务与临时工作区）**
   - 获准项目（`default`）完整领取 → 专用输出目录写入 `src/result.json`（`exit_code=0`）→ 经 `owns` 权限与快照版本比对写回仓库 → 释放 Runner 槽位与租约：**通过**。
   - 越权路径写回（`other/hack.txt`）返回 `403`，重复回传（相同 `delivery_id`）幂等返回 `duplicate=True`：**通过**。
   - 时间限额（`timeout=0.4s` 触发 `timed_out`, `exit_code=-9`）、输出体积限额（`max_output_bytes=512` 触发 `limit_exceeded`）与 `stop_event` 人工停止（`stopped`, `exit_code=-15`）：**全部通过**。
2. **隔离环境测试**
   - `build_docker_cmd(..., output_dir=...)` 校验工作区 `:ro`、专用输出 `/output:rw`、`--network none`、`--read-only`、`--cap-drop ALL`：**通过**。
   - 本机无 Docker 守护进程：`execute_runner_job(..., mode="isolated")` 正确返回 `state="isolation_unavailable"` 与恢复指引，未隐式降级宿主机：**通过**。（真实 Docker 容器内执行标为现场待验收。）
3. **恢复与并发/权限测试**
   - 并发领取同一任务返回 `409`；Runner 离线时领取返回 `503`；`POST /api/runners/jobs/<id>/stop` 人工停止释放槽位与租约；Runner 离线中断后调用 `POST /api/runners/jobs/recover` 标为 `interrupted_recoverable` 并释放槽位，上线后成功重新领取：**全部通过**。
   - 未授权项目（Project B）领取返回 `403`；未授权成员访问受限敏感输入返回 `403`：**全部通过**。

---

## 三、进入团队试用与继续投入的业务条件

由于 2.8.0 真实试点数据目前处于**待收集**状态，本轮不向团队默认开放 Runner 执行，仅保留本地受控验证入口；满足以下业务条件后再启动团队试用与后续投入：
1. 2.8.0 真实试点中，至少 2 个团队的 `failure_reason` 或 `wait_min`/`rollback_min` 记录显示**环境不一致**或**本机资源/断网中断**为高频（≥20% 失败/返工归因）痛点；
2. 参与团队具备受控的本地 Docker 运行条件并完成项目级 `allowed_projects` 与敏感资料范围授权。
