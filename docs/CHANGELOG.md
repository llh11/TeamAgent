# TeamAgent 版本记录

## 4.3.2（2026-12-23）

- 修复「所有团队」页面打不开：团队里出现阻塞链风险时，汇总接口会报 500。现在单个团队数据异常时只跳过该团队并提示，其余照常显示。
- 修复设置页「这一项暂时读取失败」：AI 助手卡片与设备列表用了同一个接口地址，卡片一直读不到数据。卡片改用 `/api/agents/cards`，`/api/agents` 不变。
- 从未连接过设备的团队，AI 助手和推荐执行者不再报错。
- 「智能组织」从「提醒」里独立成一个设置分组；指标改为数字卡，点开看明细。读取失败的卡片可以单独重试。
- 接入指南按设备重新排版；「所有团队」页面读取时先占位，失败时在对应区块里提示并可重试。
- 推荐执行者不再推荐任务当前的负责人。
- 后台巡检只对正在使用的团队每 10 秒执行一次，空闲超过 10 分钟的团队改为每分钟一次；同一次请求内的配置只读一次。
- 费用接口不再每次执行建表语句，汇总改为一次查询；释放预占和写入用量现在确实在同一事务内完成。

## 4.3.1（2026-12-23）

- 群机器人使用飞书、钉钉、企业微信的官方图标；明暗切换和菜单箭头改为矢量图标，网页和电脑端一致。
- 设置页每个分组只保留一层卡片；代码块自带复制按钮，不再和其他按钮贴在一起。
- 顶栏不再透出下方内容；弹窗的按钮、下拉框和文件选择样式统一。
- 过小的文字提高到 12px 以上，新手引导换行和间距调整。
- TokenPay 的 App URL 改为 `https://www.teamagents.top/`，授权链接和每次模型请求同时更新。已连接的成员不用重新授权，请求头会覆盖旧 Key 上的归因。

## 4.3.0（2026-12-22）

- 新手引导改为 8 步，按一个项目从写目标到验收的顺序讲；科研项目和普通成员看到对应的内容。
- 群机器人改为粘贴一次链接就能连接：自动识别飞书、钉钉、企业微信，先往群里发确认消息，送达后才保存。
- 提醒、邮件和群机器人的推送范围改为「只发重要的 / 常用 / 全部」，需要时再逐项选择。
- MCP Token 默认长期有效，可随时撤销。以前生成的 Token 仍按原期限到期，重新生成后长期有效。
- 「所有团队」页面重做：项目、目标、关注事项和简报分区更清楚，设置集中到一个窗口。
- 工作台首屏对齐，顶栏和任务工具栏精简，说明文字减少，任务状态不再被截断。

## 4.2.2（2026-12-22）

- 电脑端设置去掉「执行与设计」：并行数、步数、命令执行、页面预览和经验引用由 Agent 自动处理。
- 以前改过这些设置的电脑继续按原设置运行，设置页会显示一行提示，点「恢复自动」即可清除。
- 团队模式的设置页不再显示用不上的模型测试按钮。

## 4.2.1（2026-12-22）

- 电脑端与 teamctl.exe 恢复代码签名。原签名私钥已遗失，改用新证书，公钥同步更新在 `/s/TeamAgent-CodeSign.cer`。
- 打包时签名失败会直接报错；没有签名的电脑端不能发布。
- 发布脚本自动同步 nginx 提供的静态文件并核对内容，不一致时回退。

## 4.2.0（2026-12-22）

### 从写下目标到分好工
- 新建团队和新建项目改用同一个三步向导：做什么 → 要求与资料 → 谁来做。10 个场景各有自己的问题，例如数学建模会问赛题、数据和论文要求。资料支持 Word、Excel、PPT、PDF 和文本，AI 分工、写作和回答时都会读到；标为受限的资料不发给模型。
- 创建后直接开始分工，不再弹「添加第一项任务 / 邀请成员」。首次分工页显示每项任务分给谁和原因。
- 可以先登记还没加入的成员和特长，AI 给他们留好任务；对方用专属邀请加入后直接接手，登录凭证同时换新。
- 分工以能力为准：以前会把任务改派给碰巧在线的人，现在按规划分给本人；负责人还没连接电脑时先等 30 分钟。
- 建团队提速：预先准备好数据表，本机 MySQL 实测从约 1.8 秒降到 30 毫秒左右。
- 老账号刷新页面不再出现新手引导；「使用帮助」在当前页打开。

### teamctl、Skill、MCP
- `teamctl` 回归并支持 Windows、macOS、Linux：`login` 在浏览器确认，`setup` 自动识别 Claude Code、Codex、Gemini CLI、Cursor 等 9 种工具，`run` 持续接单，`doctor` 检查环境。电脑端自带 teamctl，打开一次即可在终端使用。
- 协作规范只有一份：`hub/skill/teamctl/SKILL.md`。`/manual` 与 `/connect` 都从它生成，新增按系统分步的接入指南 `/connect`。

### 首页、体验与总览
- 首页去掉滚动模糊、倾斜和光标特效，内容不再依赖脚本才显示；快速上手移到前面并按新流程重写。
- 免注册体验重做为可操作的模拟项目：目标和特长可改，分工随之变化；要回答队友问题、查出成果里的错误并退回，最后把内容带进注册。
- 组织驾驶舱改为「所有团队」：与工作台互相跳转，点项目直接进入对应团队，自己的团队勾选即可加入，不再需要编号和审批。
- 独立科研站点「研序」下线，代码移除，域名跳转到主站。

### 费用跟人走与 TokenPay

- 新用户注册自动获得 10 元赠送额度：跟随账号、跨团队通用、不过期，不受团队预算、成员额度和用途限制，规划、对话、网页 AI 和 Agent 任务都能用。最后不足一次预估费用的余额也能用完。全站发放上限保留，达到上限时注册的用户会在恢复后自动补发。
- 谁发起 AI，费用归谁：Hub 把发起人一路带到中转，后台作业和 Redis 队列沿用提交人；日报、分身归本人，自动起草归章节负责人，其余没有操作人的定时任务归团队所有者。成员密钥不能替别人付款。
- 新增个人 TokenPay（`hub/tokenpay.py`）替换团队级 TokenDance 授权：每位成员自己连接、充值、设限额、断开。授权和请求都带观猹分配的 App URL `https://tokendance.space/apps/01MAEPB1TKVD0SVZE0C3K73PMS`（此前误用官网域名，调用没有归到应用）。赠送额度用完后自动切换。
- 旧的团队 TokenDance 授权不再扣费，需要成员各自重新连接。团队自填的模型接口保持原样，避免把私有部署的内容改发到别处。没有绑定账号的成员沿用原团队规则。
- `hub/web/index.html`、`landing.html` 与 `v4/desk16` 由 `deploy/web-experience` 生成，源码从 `web-experience-20261218` 分支并入。

## 4.1.0（2026-12-11 大众化公测版）

### 大众化改造与实机修复
- 统一任务列表与顶部进度（AI 任务 + 人工任务合一，支持「全部 / 我的 / 待我审核」筛选），新建任务精简为单行「要做什么」+「添加」，未开始人工任务支持在详情页直接「提交成果」（修复详情页切提交表单时的弹窗白屏竞态）。
- 独立邀请落地页（`sessionStorage` + URL 双保险，修复已是成员幂等加入与已登录态入口）。
- 功能开关补全 `/api/me/daily`、`/api/memory`、`/api/policy` 前缀；首页按开关隐藏未启用页签及无在线电脑端时的协作空白区；提醒设置按外部渠道折叠、主动提醒与智能组织分组。
- 网页 AI 轻执行：修复资料库引用查询，输出自动保存为可下载 Markdown 附件并记录漏斗事件；通用/研发/科研按项目类型分流对话与规划提示词。
- 账号安全：支持邮箱登录、找回密码、一次性图形验证码、按账号 ID 统一计数防绕过、5 分钟过期签名文件下载 URL（`/api/assets/<id>/signed-url`）。
- 电脑端：任务栏标识改为 `TeamAgent`（旧版固定图标可取消固定后重新固定），默认关闭浏览器组件，打包自动进行 Authenticode SHA-256 代码签名并提供公钥证书下载。
- 线上修复：修复 `hub` 与 `relay` 管理密钥文件目录偏差导致的「暂时连不上模型服务」403 问题；新增公开更新记录页 `/changelog`。

### 此前 4.1.0 迭代基线

### 收口与界面减负（01–09）
- 01 源码归档与凭据禁止清单检查（待实机验收）。
- 02 审查遗留问题核验与修复（待实机验收）。
- 03 建团队时即可连接 TokenDance（待实机验收）。
- 04 隐私政策与用户协议（待实机验收）。
- 05 功能开关，低频模块默认关闭（待实机验收）。
- 06 首屏收口，统计卡改为状态条（待实机验收）。
- 07 任务行瘦身，阻塞原因只说一次（待实机验收）。
- 08 导航收口为任务视图、交付、团队设置页（待实机验收）。
- 09 模型账户按来源展开，统一界面术语（待实机验收）。

### 主动式 AI（10–18）
- 10 主动式 AI 信号引擎（待实机验收）。
- 11 通知中心与提醒偏好（待实机验收）。
- 12 提醒卡片一键执行动作（待实机验收）。
- 13 负责人项目雷达（待实机验收）。
- 14 负责人每日与每周简报（待实机验收）。
- 15 飞书、钉钉、企业微信群机器人（待实机验收，需真实测试群）。
- 16 邮件渠道（待实机验收，需真实测试邮箱）。
- 17 成员侧主动提醒（待实机验收）。
- 18 成员今日计划与日报草稿（待实机验收）。

### 组织层（19–24）
- 19 组织层与老板驾驶舱（待实机验收）。
- 20 老板的 AI 参谋，目标驱动（待实机验收）。
- 21 员工的 AI 工作分身（待实机验收）。
- 22 AI 效能与贡献报告（待实机验收）。
- 23 组织记忆（待实机验收）。
- 24 组织级模型与预算策略（待实机验收）。

### 工程（25–27）
- 25 样式底座基线、去掉无用样式与多余的 !important（待实机验收）。
- 26 以 Git 为主的代码协作（待实机验收）。
- 27 外部 AI 编程工具一条命令接入（待实机验收，需 Claude Code、Cursor、Codex 实机）。

### 12-07 / 12-08 修复
- 联调问题修复与注册限流回归测试；hub/org.py 更名为 orgs.py，避免循环导入（已自动化验证）。
- 工作区、设置页、任务行、通知偏好表单与 320px 换行的界面修复（待实机验收）。
- EXE 自更新支持中文路径、等待文件解锁、按版本更新，源码版给出迁移提示（待实机验收）。
- 一键安装脚本写无 BOM 配置并清理旧守护进程（待实机验收）。
- 暗色模式登录页、价格卡片与 Studio 白底修复，Studio 提前设置主题（待实机验收）。
- 部署上传加超时；公开发布前的界面、法律页面与测试整理（已线上验证）。

### 28–29 步
- 28 旧 IP 入口只放行 /health；Hub 与 Relay 的 /health 返回 version、release、git_commit；发布后自动核对版本（已线上验证）。
- 28.5 删除 deploy/archive 与一次性发布脚本，历史验收文档移至 docs/archive/历史验收/（已验证）。
- 29 版本号统一由根目录 VERSION 文件提供；/client/release 增加 version、build、signed 字段；Studio 底部显示“版本 · 构建”；构建预留代码签名，未配置证书时 signed=false（待实机验收 EXE 升级）。

## 4.0.0

面向经验证后的扩展阶段交付渐进迁移、对象存储、工作区工程化和私有化运维入口。生产切库及现场验收的放行条件见运维手册。

- 新增 SQLAlchemy 2.x / Alembic 影子迁移。按团队和项目归并旧前缀表，逐表比对行数和规范化行哈希，并从对象存储回读旧产物对账。支持重复验证及按迁移批次回滚。
- 新增 FS、S3、MinIO 与 OSS 对象存储。配置启用后，仓库新修订、团队资料和科研附件走内容寻址。历史 BLOB 与既有文件仍可直接读取。研发项目可将现有修订同步到团队和项目隔离的原生 Git 裸仓库。
- 论文审核、任务 DAG、受管 Runner 和 Forge 接入 TypeScript/Vite API 模块。CI 增加 Ruff、mypy、ESLint、TypeScript 编译和真实 Hub/MySQL 的 Playwright 路径。
- Forge 增加受管 Runner 冻结配对、独立人审、团队试用版本、可导出的 `SKILL.md`、MCP Prompt 和版本回退。成员工作台可直接下载外部客户端的连接配置。Codex 原生 App Server 完成身份、任务读取、领取、状态和成果提交验证，提交结果进入人工审核。
- 增加 OIDC/SAML 登录及账号绑定、项目角色、Ed25519 签名审计导出和需认证的 Prometheus 指标。私有化套件提供 Compose、Helm、MySQL、Redis、MinIO、独立作业 Worker、Relay、Nginx 与定时备份。
- 兼容路径仍使用前缀 MySQL 表和旧前端装载入口。切换统一表、桌面端图形界面实连、第三方 SSO、受管 Forge 真实评测和私有化现场恢复待验收。详见[私有化运维交付手册](archive/私有化运维交付手册-4.0.0.md)和[外部客户端实机联调清单](archive/外部客户端实机联调验收清单-4.0.0交接.md)。

## 3.3.0

面向 31–90 天授权小试点，支持一支研发团队完成交付闭环，并由一个计算型科研课题组验证复现溯源。

- 研发交付核对单汇集原始 Issue、PR/MR 修订、同一 `head_sha` 的 CI、站内测试证据、独立终审与全成本。外部回写须显式启用并配置评论令牌。Issue 与 PR/MR 分别记录状态，管理员可重试当前已签核修订的失败目标。修订或验收凭据变化时，核对单提示重新签核。
- 单执行者为默认调度起点。领取流程仅在运行中的任务与待领任务均满足独立性条件时并行分派，编排展示依赖、`owns` 冲突及验收依据。
- MCP `2026-07-28` 使用 `server/discover` 和逐请求元数据。保留 `2025-11-25` / `2025-06-18` 握手入口。成员可生成或刷新短期的 `read`、`claim`、`submit` Token，附件登记、提交人审与幂等记录同事务提交。
- A2A 1.0 通过 `A2A-Version` 路由 `SendMessage`、`GetTask` 和 `CancelTask`，在 `/.well-known/agent-card.json` 发布 Agent Card，保留 A2A 0.2 接入。领取和交接经 Card 声明的扩展走 `SendMessage`，校验现行执行租约，并区分领取、执行者确认和人工终审事件。
- 科研复现 ZIP 保留 `repro-manifest.json`。具备工作流入口时可选导出 `ro-crate-metadata.json`，记录输入、依赖锁、代码入口、参数、运行结果校验值、容差与独立复跑者。运行证据匹配时标注 Workflow Run Crate 0.6。代码或数据文件与冻结快照不符时，待重新冻结后导出溯源元数据。
- 真实试点按项目预先约定分组标签、样本门槛、截尾及异常归因。工作台可录入已授权样本，一键导出的 Markdown 和 CSV 均保留两组指标的分子、分母、缺失数及样本失败和截尾明细。
- 新增 v3.3.0 自动化验收。Claude Code、Cursor 和真实 Git 平台的实机结果单独登记在[外部客户端实机联调验收清单](archive/外部客户端实机联调验收清单-3.3.0交接.md)。

## 3.2.2

统一执行/租约/原子幂等规则、科研复跑真门禁、干净首装与 MySQL 一致备份恢复，以及试点报表口径与归集重构：
- 统一任务状态机与事务内原子幂等：新增 [hub/task_lifecycle.py](../hub/task_lifecycle.py)，统一站内（[hub/tasks.py](../hub/tasks.py)）、MCP（[hub/member_mcp.py](../hub/member_mcp.py)）、A2A（[hub/a2a.py](../hub/a2a.py)，含新增 `tasks/claim`）与 Runner（[hub/runners.py](../hub/runners.py)）的领取、依赖检查、目录冲突（`owns_conflict`）、有效租约守卫（`task_leased`）、提交人审与取消规则；将 `protocol_idempotency` 校验/写入合并进同一数据库事务，绑定 `(team_id, project_id, op, actor_id, idempotency_key)` 与请求体 SHA-256 摘要，同键不同载荷返回 `409 idempotency_payload_mismatch`。
- Runner 执行端两阶段确认、旧租约拦截与脱敏：升级 [hub/runners.py](../hub/runners.py)，将 `runner_jobs` 细化为 `claimed` → `running_confirmed`（`POST /api/runners/jobs/<id>/confirm-start`）→ `cancelling`（`POST /api/runners/jobs/<id>/stop`，保留槽位占用）→ `cancelled_confirmed`（`POST /api/runners/jobs/<id>/confirm-cancel` 释放槽位与租约）；任何持有旧租约或失效 `claim_token` 的回传一律以 `409 stale_lease` 拒绝写回；`GET /api/runners/jobs` 移除 `claim_token` 并对非管理员非领取者脱敏敏感输入与命令细节。
- 科研复跑独立性与证据门禁加固：升级 [hub/paper_repro.py](../hub/paper_repro.py)，彻底移除 `allow_self_for_test` 等测试旁路标记（传入即返回 `400 test_bypass_forbidden`）；在 `POST /api/papers/<pid>/repro/runs` 与 `POST /api/papers/<pid>/repro/accept` 强制校验未过期冻结快照绑定、独立第二人（排除冻结人与原实验提交人）、非空产物 SHA-256 及指标容差规则，并在外部验证记录中强制记录审核人、来源与核验结论。
- 干净 Compose `SETUP_KEY` 统一引导与冒烟脚本：统一 [deploy/docker/.env.example](../deploy/docker/.env.example)、[deploy/docker/docker-compose.yml](../deploy/docker/docker-compose.yml) 与 [hub/app.py](../hub/app.py) 的 `SETUP_KEY` 规则（必填且长度 `>= 16`，开启 `HUB_STRICT_BOOT=1` 时启动前快速失败并输出清晰指引）；新增 [scripts/verify_clean_compose.py](../scripts/verify_clean_compose.py) 覆盖容器健康检查、首次 `/api/setup`、登录、创建首任务与恢复检查。
- MySQL + 成果文件一致备份恢复：新增 [deploy/backup_mysql_full.py](../deploy/backup_mysql_full.py)（基于 `mysqldump --single-transaction --routines --triggers --hex-blob` 与 `CLOUDPIVOT_STORAGE` 打包，生成含 SHA-256 与 RPO/RTO 元数据的 `manifest.json`）与 [deploy/restore_mysql_full.py](../deploy/restore_mysql_full.py)（恢复前全量校验 SHA-256、隔离库恢复与逐文件复核）；交付 [MySQL 与成果文件备份恢复手册](archive/MySQL与成果文件备份恢复手册-3.2.2交接.md)。
- 试点报表口径隔离与精确成本归集：重构 [hub/pilot.py](../hub/pilot.py) 与 [hub/web/surface.js](../hub/web/surface.js)，默认统计口径严格限定为 `source == 'real_pilot' AND authorized == 1`，`synthetic_demo` 仅用于显式切换的口径验算/演练视图且不输出正式扩大建议；修复 Git 自动采集默认标 `authorized=1` 及多份交付重复累加团队总模型用量的缺陷，改为按 `task_id` / `request_id` 精确归集；扩大建议默认要求每组 `>= 20` 份已授权合格交付、质量与返工不退化且零重大权限/数据事件，否则一律输出「样本不足，继续观察」。
- 回归测试：新增 [tests/test_release_322.py](../tests/test_release_322.py) 覆盖全部 v3.2.2 验收场景。

## 3.2.1

安全止血、制品防泄密、Runner 越权与跨项目路由修复、高频体验缺陷修复及工程卫生整理：
- 制品安全与凭据防泄密：更新 [.gitignore](../.gitignore) 与 [.dockerignore](../.dockerignore)，明确排除 `deploy/docker/.env`、`deploy/config.json`、`deploy/team_credentials.json`、`hub/setup.key`、`relay/relay.json`、`hub/data/*.sqlite3*`、私钥文件、临时截图及历史备份压缩包；新增 [shared/artifact_guard.py](../shared/artifact_guard.py) 与基于 `git archive` + 允许清单的安全归档脚本 [scripts/export_clean_archive.py](../scripts/export_clean_archive.py)；在 [deploy/update_hub.py](../deploy/update_hub.py)（`--check`）与 [.github/workflows/ci.yml](../.github/workflows/ci.yml) 中接入制品敏感文件扫描与 Docker 构建上下文门禁。
- Unix 安装脚本去明文永久密钥：改造 [hub/app.py](../hub/app.py) 的 `SH_TEMPLATE`（`/install.sh` 与 `/api/me/installer?os=unix`）为与 Windows 一致的一次性短时效 `install_code` 机制，新增 `POST /api/install-code/exchange` 单次换取接口，不再在脚本中明文嵌入永久 `TOKEN` / `RELAY_KEY`，也不再向 `~/.bashrc` / `~/.zshrc` 追加 `OPENAI_API_KEY`；升级 [client/teamctl.py](../client/teamctl.py) 支持 `teamctl login --install-code`，并将 `~/.teamhub/config.json` 以受限权限（`0600`，目录 `0700`）原子写入。
- 修复 Runner 心跳越权与跨项目路由：加固 [hub/runners.py](../hub/runners.py) 的 `POST /api/runners/heartbeat`，校验节点授权（受管节点、归属成员与授权项目），禁止普通成员覆盖管理员设置的 `paused` / `disabled` / `accepting_jobs=false` 状态（管理员心跳同样保留管控状态，恢复须经 `/api/runners/<rid>/control`）；在 [shared/mysql_backend.py](../shared/mysql_backend.py) 的 `SHARED_TABLES` 补齐 `runner_nodes` 并在 `route_task()` 中统一收敛至 `store.project_scope("default")` 且按 `allowed_projects` 过滤，修复非 `default` 项目恒返回「暂无在线 Runner」的缺陷。
- P2 高频体验与打包修复：在 [hub/web/surface.js](../hub/web/surface.js) 将 MCP 纯机器可读 JSON 配置、CLI 命令和幂等调用示例拆分为独立区块与独立复制按钮，确保 Cursor / Claude Code 复制结果可被 `JSON.parse()` 严格解析；在 [hub/web/recovery.js](../hub/web/recovery.js)、[hub/task_review.py](../hub/task_review.py) 与 [hub/tasks.py](../hub/tasks.py) 保留既有 `accept_items` 的 `kind` 与 `required` 属性并按任务 `owns` 范围生成合理示例；在 [hub/app.py](../hub/app.py) 为 `/download/teamagent/windows` 改用互斥锁 + 唯一临时文件 + `os.replace` 原子构建并附带来源与依赖头信息，并在 [deploy/docker/Dockerfile.hub](../deploy/docker/Dockerfile.hub) 明确便携包产物来源。
- 单一真源治理与回归验证：在 [deploy/build_studio_ui.py](../deploy/build_studio_ui.py) 声明 14 组 `shared/` 单一真源镜像映射并新增 `--verify` 一致性校验，接入 `deploy/update_hub.py --check` 与 CI；新增 [tests/test_release_321.py](../tests/test_release_321.py) 覆盖全部 v3.2.1 安全与缺陷修复项。

## 3.2.0

选定「受管 Runner（Managed Runner）」作为本版主线，基于 2.8.0 试点证据与 2.9.0 本地隔离 Runner 协议补齐受管节点治理、边界守卫、运维控制与可追溯状态：
- 受管节点治理与边界守卫：升级 [hub/runners.py](../hub/runners.py)，将 `runner_nodes` 读写统一收敛至团队共享域，扩展节点元数据支持 `managed`、`accepting_jobs`、`data_location`、`network_policy`、`model_route`、`approved_task_kinds`、`max_cost_cny`、`spent_cost_cny`、`max_memory_mb`、`max_timeout_sec` 与 `ops_owner`；在 `POST /api/runners/jobs/claim` 强制校验暂停/停用状态、授权项目、本地限定任务防离机（`403 local_only_required`）、获准任务类型与资源/成本上限，并在完成时累计成本、记录实际运行位置（`actual_location`）与模型路由。
- 运维控制、健康状态与用户可查记录：新增 `POST /api/runners/<rid>/control`（管理员暂停/恢复/停用接单/启用/更新策略）与 `GET /api/runners/managed/status`（聚合受管健康状态、2.8.0 试点证据摘要、最近执行位置与操作日志）。
- 界面与交接文档：更新 [hub/web/surface.js](../hub/web/surface.js) 在现有 Runner 面板展示数据位置、模型路由、成本用量、实际运行位置及管理员暂停/恢复/停用按钮，并重建 Studio UI 包；交付 [受管执行交付与运维交接](archive/受管执行交付与运维交接-3.2.0交接.md)（含隔离验证记录与目标现场待做验收项）。

## 3.1.0

为 Forge 接入受控配对评测（Forge ON vs OFF）与团队级策略治理闭环，确保候选策略以可重复、可追溯的盲测结果作为试用与共享前提：
- 受控配对评测引擎与持久化：新增 `forge_eval_batches`、`forge_eval_runs` 与 `forge_strategy_governance` 表；新增 [hub/forge_paired.py](../hub/forge_paired.py)，内置 `forge-bench-v1.0` 12 个受控任务样例（6 调优 + 6 盲测，覆盖 CSV 单位校验、冻结输入 SVG 图表生成与依赖锁缺失识别），支持固定模型/输入/环境/预算下的交替或随机配对运行，逐次记录策略版本、样本版本、执行者、退出码、产物 SHA-256、审核时间、返工与调用成本，并按预设规则（允许失败上限、零严重错误、通过率不退化、每份合格成果成本比上限 `1.15` 与最小盲测样本数）自动输出原始数量、样本局限与准入判定。
- 评测 API、人审试用、回退与授权分享：扩展 [hub/forge_eval.py](../hub/forge_eval.py)，新增 `GET /api/engine/eval/samples`、`POST/GET /api/engine/eval/batches`、`GET /api/engine/eval/batches/<id>`、`POST /api/engine/eval/batches/<id>/decision`（人审批准单团队试用/维持候选/隔离）、`POST /api/engine/eval/strategies/<id>/rollback`（撤销/回退）与 `POST /api/engine/eval/strategies/<id>/share`（要求明确授权、适用性说明与通过盲测）。
- 命令行入口、界面与实测产出：新增可重复 CLI 评测脚本 [scripts/run_forge_eval.py](../scripts/run_forge_eval.py)，更新 [hub/web/surface.js](../hub/web/surface.js) 集成配对评测入口并重建 Studio UI 包；交付 [Forge 配对评测与准入建议](archive/Forge配对评测与准入建议-3.1.0交接.md) 与实际产出的对照报告 [Forge 配对评测实测报告](archive/Forge配对评测实测报告-3.1.0样例输出.md)。

## 3.0.0

聚焦外部客户端兼容接入与跨执行器结构化交接，选定 Claude Code（已有基线）与 Cursor（新增试点）以及「身份核对 → 可领任务读取 → 领取/查状态 → 提交可回链成果」协作动作，明确权限分区、版本兼容与幂等语义：
- MCP 协作动作、试点限权与错误说明：新增 `protocol_idempotency` 表并在 `mcp_tokens` / `account_mcp_tokens` 增加 `scopes` 列；在 [hub/member_mcp.py](../hub/member_mcp.py) 新增 `list_claimable_tasks`、`claim_or_status_task` 与 `submit_backlink_artifact`（显式返回 `initiator`、`executor`、`partition` 与 `protocol_versions`，支持 `idempotency_key` 幂等重放，提交后进入人审队列且不绕过 2.6.4 验收规则）；支持 `scopes="pilot"` 试点令牌限权（越权返回 `403 scope_denied`），并为撤销/无效令牌（`401`）与不支持的 `MCP-Protocol-Version`（`400`）提供明确错误码与支持版本列表；更新 `GET /api/me/mcp-config` 输出协议版本、试点范围与幂等调用示例。
- A2A 跨执行器交接与真实能力卡：升级 [hub/a2a.py](../hub/a2a.py) 的 Agent Card（`version: "3.0.0"`、`protocolVersion: "0.2"`、`capabilities.streaming: false`、`governance.humanReviewPreserved: true`），新增 `X-A2A-Protocol-Version` 版本校验、`tasks/send` 幂等键支持以及 `tasks/handoff` 结构化交接与回执（保留站内人审与成员资格校验）。
- 前端配置面板与兼容矩阵：更新 [hub/web/surface.js](../hub/web/surface.js) 展示 MCP/A2A 协议版本、推荐联调动作与幂等示例并重新构建 Studio UI 包；新增 [外部客户端兼容矩阵与联调说明](archive/外部客户端兼容矩阵与联调说明-3.0.0交接.md)，如实区分 SDK/夹具验证结果与真实桌面客户端实连（待做）。

## 2.9.0

在本地验证边界内打通最小本地隔离 Runner 领取、执行、写回与恢复路径，并明确团队开放的试点准入条件：
- 受控 Runner 作业生命周期：新增 `runner_jobs` 表并将 `runner_nodes` 纳入团队共享表；在 [hub/runners.py](../hub/runners.py) 新增 `GET /api/runners/jobs`、`POST /api/runners/jobs/claim`（登记工作区快照、输入输出、敏感数据范围与资源上限，校验项目 `allowed_projects`、受限输入权限与并发领取守卫）、`POST /api/runners/jobs/<id>/complete`（`delivery_id` 幂等、越权路径拦截、快照版本冲突比对写回并记录退出码与成果校验值）、`POST /api/runners/jobs/<id>/stop`（人工停止）与 `POST /api/runners/jobs/recover`（离线/超期重启恢复）。
- 隔离执行与显式宿主机选择：升级 [client/teamagent_pkg/sandbox_docker.py](../client/teamagent_pkg/sandbox_docker.py)，支持工作区 `:ro` + 专用输出目录 `/output:rw` 挂载、时间/输出体积限额与人工停止；隔离环境不可用时返回 `isolation_unavailable` 与恢复入口，绝不隐式降级到宿主机，宿主机模式仅支持显式选择。
- 界面区分与准入文档：更新 [hub/web/surface.js](../hub/web/surface.js) 明确区分「推荐」（候选节点）与「已分配并执行」（运行中 Runner 作业，支持停止与中断恢复）；新增 [本地隔离 Runner 验证与试点准入条件](archive/本地隔离Runner验证与试点准入条件-2.9.0交接.md)。

## 2.8.0

补齐最小试点测量与对照工具，帮助课题组与研发团队用现有流程做公平对照并量化周期、成本与返工：
- 试点测量引擎与数据模型：新增 `pilot_records` 表与 [hub/pilot.py](../hub/pilot.py)，复用已有任务、运行、审核、交付与计费记录，补齐首次合格交付、首次复跑、再次独立使用、14 天返工、失败原因与完整成本拆分（模型、算力、人工复核、等待、回退）；所有统计严格保留分子、分母与缺失态（`missing_count`），按 `dedup_key` 去重并将失败样本计入对应分母；明确区分 `synthetic_demo` 与 `real_pilot` 来源，真实试点记录强制校验 `authorized: true`。
- 指标与导出接口：提供 `GET /api/pilot/metrics`、`POST /api/pilot/records`、`POST /api/pilot/targets`（可调周期改善约 20%、单位成本降低约 15% 目标及样本量门禁）、`POST /api/pilot/seed-synthetic`（可手算合成演练样例）及 `GET /api/pilot/export`（管理员权限导出 JSON / CSV / Markdown）；主指标追踪「每周独立完成至少一次可复核交付的团队数」及二次独立交付扩点建议。
- 前端与试点材料：在 [hub/web/surface.js](../hub/web/surface.js) 新增「试点测量」面板与导出入口；新增 [试点流程、对照表与合成演练记录](archive/试点流程对照表与合成演练记录-2.8.0交接.md)。

## 2.7.1

打通研发版 Git 试点闭环（以 GitHub 为基线，兼容 GitLab/Gitee），保留仓库原有分支策略与合并权限，站内完成仍由 2.6.4 验收规则决定：
- 幂等投递、乱序保护与提交级 CI 证据：扩展 `git_task_links` 增加稳定可查外部 ID（`external_key`）、仓库标识、`head_sha`、`branch`、`event_ts` 与 `meta`；新增 `git_webhook_deliveries` 实现重复/并发投递幂等去重，基于事件时间戳忽略乱序迟到事件；新增 `check_run`/`workflow_run`/`status` CI 事件接入并严格绑定到对应提交 `head_sha`。
- 管理员运维与不可变交付记录：新增 `POST /api/git/links/override`（手动纠正关联）、`GET /api/git/deliveries` 与 `POST /api/git/deliveries/<id>/retry`（失败投递重试）、`POST /api/git/disconnect`（解除接入并保留历史关联与交付记录只读可查）；新增 `git_delivery_records` 表与 `POST /api/git/tasks/<tid>/signoff`、`GET /api/git/deliveries/export`（JSON/Markdown），基于 2.6.4 验收门禁完成人工终审签核、记录首次/后续交付指标并生成原入口回链。
- 前端与试点手册：更新 [hub/web/surface.js](../hub/web/surface.js) 增加解除接入、外部关联与提交状态表、失败投递重试与交付记录导出入口；新增 [研发试点操作手册与端到端样例](archive/研发试点操作手册与端到端样例-2.7.1交接.md)。

## 2.7.0

基于 2.6.4 审核快照，将科研版跑通为可由第二位成员在干净环境重跑并核验的 CPU 实验闭环：
- 固定 CPU 合成实验样例与独立校验器：新增 [hub/paper_repro.py](../hub/paper_repro.py) 与 `POST /api/papers/<pid>/repro/sample`，内置 `x=0..9, y=2x+1` 合成 CSV、子目录 `requirements.lock`、可配置 `experiment.json`（支持自定义指标单位、数据版本、随机种子、重复次数与容差）及入口 `run_experiment.py`，执行产出 `results.json`、`run.log` 和 `figure.svg`；冻结复现 ZIP 内嵌 `verify_repro.py`，在干净环境自动校验数据/代码 SHA-256、子目录依赖与指标容差（`n=10` 精确相等，`slope=2`、`intercept=1`、`mae=0` 误差 `≤ 1e-8`）。
- 2.7.0 扩展快照、三阶段里程碑与试点事件：向后兼容扩展 `paper_snapshots`（`schema_version: "2.7.0"`）关联正文修订号、代码版本、数据校验值、子目录依赖锁、运行环境标识、入口、参数、结果与签核；支持修订重审后 `re_freeze` 生成新版本快照；新增 `paper_repro_runs` 表与 `GET /api/papers/<pid>/repro/status`、`POST /api/papers/<pid>/repro/runs`、`POST /api/papers/<pid>/repro/accept`，区分并展示「材料已冻结」「实验可运行」「组内复跑通过」，记录 `pilot.first_run`、`pilot.first_repro`、`pilot.formal_accept` 试点事件，外部验证记录强制要求实际凭据。
- 受限资料权限与复现包升级：在 `hub/humans/assets.py` 与 `hub/runners.py` 强化受限资料（`restricted`/`private`）访问与导出守卫，未授权成员下载受限资料或含受限资料的复现包均返回 `403`；复现包自动扫描任务子目录 `requirements.lock`/`requirements.txt` 并生成 `Dockerfile` 与 `repro-manifest.json`；重开章节时自动清理旧修订残留的 `running` 预审建议。
- 科研界面与交接文档：更新 [shared/paper_views.js](../shared/paper_views.js) 在交付包视图按已验收阶段展示三阶段徽标与过期快照提示；新增 [科研 CPU 实验复现样例与试点验证记录](archive/科研CPU实验复现样例与试点验证记录-2.7.0交接.md)。

## 2.6.5

修复 Studio 待同步恢复、云端起草接手、干净 Compose 引导初始化、Windows 下载落地以及 A2A 与本地插件基础调用：
- Studio 待同步持久化与干净停止/退出：将 `pending_done` 原子持久化至 `<HOME>/pending_done.json`，按原团队、原项目、任务号、执行轮次和成果版本隔离；网络恢复或重启后先对账再重试（区分「请求未到达 Hub」与「Hub 已完成但回执丢失」，同一交付只入账一次，改派或切项目不串扰）；停止/退出保存待同步记录并立即释放并发槽、目录锁、阻塞审批与界面忙碌状态。
- 云端起草失败接手与防重复抢回：在 `paper_work.link_states` 暴露可解释的 `handoff_state`（`local_handoff`、`backoff`、`manual_retry`、`recoverable`）；`start_cloud_draft` 采用指数退避并限制自动重试次数，存在本地租约或已有成功初稿/审核记录时不再重复抢回；新增 `POST /api/papers/sections/<sid>/retry-draft` 支持直接从已有 `draft.md`、就绪建议或通过审核记录恢复。
- 干净 Compose 引导、模型探测与 Windows 下载：修复 `/api/setup` 的 `store.DEFAULT_CFG` 异常并支持从环境变量读取 `SETUP_KEY`/`RELAY_PUBLIC_URL`/`RELAY_SECRET`；支持 `RELAY_INTERNAL_URL` 容器内网通信与 `netguard.urlopen_internal`；分离 Relay 生产启动校验（`validate_production_boot` 与 `RELAY_STRICT_BOOT=1`）与测试夹具，修正默认 Hub 地址为 `http://hub:8024`；增强 `/api/admin/test-llm` 与管理界面持久展示模型连接成功或失败详情；完善 `/download/teamagent/windows` 生成含 UTF-8 启动脚本的便携安装包以支持空格和中文路径。
- A2A 与本地插件基础修复：修复 `hub/a2a.py` 调用 `projects.execution_allowed(g.me["id"])` 缺参错误与 `client/agent_skills.py` 调用 `_scrub_env()` 参数不匹配错误，保留全部既有权限与危险命令拦截。
- 试点交接文档：新增 [试点安装、失败状态说明与恢复回归交接](archive/试点安装与恢复回归说明-2.6.5交接.md)。

## 2.6.4

让研发与科研审核结论明确绑定审阅人所见的交付版本，并补齐正式交付冻结门禁与归档一致性：
- 研发结构化必验项与版本绑定审核：为 `tasks` 新增结构化 `accept_items`（稳定标识 `id`、说明、可选路径）与 `POST /api/tasks/<id>/accept-items` 入口（活动任务自动展示「补充必验项」入口，历史任务保留自由文本 `accept` 可读）；`task_review` 校验必验项全覆盖、无重复标识、当前文件修订版 `rev` 一致及本轮可查 `verification` 检查记录，文件变更后旧证据自动失效。
- 科研修订号绑定与版本冲突提示：送审（`submit`）、退回/通过（`review`）与重开（`reopen`）全程携带并校验章节修订号 `rev`，审阅旧版本时返回 `409` 与 `conflict`/`next_step`，审阅界面提示冲突并提供一键刷新核对最新版本；修复 `section_submit` 中 `direct_done` 调用 `_can_review(p, s)` 的参数错误。
- 三阶段区分、正式快照与归档一致性：明确区分草稿提示（`draft`）、人工章节审核（`section_review`）与正式交付冻结（`formal_freeze`）；AI 使用声明基于可核对的人工确认事件生成，未核改章节如实标出；正式冻结按必备材料、全章节终审定稿、AI 人工确认与人工门禁校验，通过后写入不可变 `paper_snapshots` 快照（`GET /api/papers/<id>/snapshot`）；归档状态在所有论文、章节、文献、AI 建议、批注、工作项与交付包写入入口一致执行，恢复活跃后正常流转。
- 2.7.0 交接文档：新增 [固定快照字段与冻结、修订、重新审核接口约定](archive/快照字段与冻结修订审核接口约定-2.7.0交接.md)。

## 2.6.3

加固任务依赖校验、规划原子写回、「约定复核」保护与负责人改派同步：
- 完整跨图依赖与原子规划写回：初次规划与重排校验完整跨人机依赖图（Agent 任务、人工任务、人工前置门禁与硬依赖），检测到死环时返回明确环路说明并整体回滚；引入项目 `plan_version` 与项目状态守卫，任务、依赖、前提约定与项目配置在同一事务内原子提交，防止管理员暂停项目或修改标题后被较早模型结果覆盖。
- 「约定复核」保护与幂等：为系统生成的「约定复核」建立结构化原任务/上游关联（兼容历史标题格式）；重排时即便模型未列出也保留追踪，按现有权限允许调整排期与负责人但不丢复核需求；重复交付与重试仅生成一条待复核记录，并在交付总览（`/api/overview`、`/api/tasks/<id>`、`/api/orchestration`）展示待复核状态。
- 章节与人员任务改派同步：通过现有章节与人员任务改派入口同步迁移仍可转交的关联任务并清除旧执行租约；隔离旧执行者文件防止误作新负责人交付入账；保留候选成果的原执行者与已有审计；显式复用已有仓库文件或候选附件时记录新文件修订版与复用来源。
- 维护文档：新增 [任务状态、改派规则与重试语义说明](任务状态与改派重试说明.md)。

## 2.6.2

修复全面审查发现的阻断缺陷与安全/布局问题：
- Web 与 Studio UI：修复论文采纳 AI 建议 `ReferenceError`、研发/科研子域首页邀请链接断链、`.gs` 类名冲突、5 处复选框 `width:100%` 畸变、`.surface-panel` CSS Grid 错位与切项目不刷新、`admin.js` `Escape` 踢出设置页、移动端导航栏滚动条裁切与指标断行、Studio 看板空白与切项目工具箱空白、Studio `.button.danger`/`.badge`/`--rule` 样式缺陷。
- 后端安全、计费与门禁：封堵流式断连 0 元计费与个人额度归零绕限额、收紧 A2A/MCP/`/api/deploy` 权限与人机隔离守卫、封号同步吊销成员与中转令牌、修复非 legacy 团队 `/install.bat` 403、禁止论文章节 `direct_done` 绕审与投稿前人工终审被 AI 自动接管、AI 使用声明纳入 Agent 直写初稿。
- 性能、客户端与部署：修复 `mysql_backend.exists()` 每请求直建连接风暴与 `/api/setup` 事务内跨连接读、修复 `agent_studio.py` 全局锁阻塞网络 I/O、补齐 `agent_skills.run_plugin_tool` 危险命令拦截与环境变量脱敏、补齐便携包 `teamagent_pkg/` 与 `setup_local.ps1` 的 `agent_skills.py`、修复 Docker Compose 私有化配置并新增 `.dockerignore`、统一隐私说明与多份滞后文档。

## 2.6.1

修复 MySQL 查询、后台作业状态、审核与成果交付、Studio 项目隔离和分页。整理网页与 Studio 的重复入口，补齐研发版 Git 下载与科研复现 ZIP。

## 2.6

Studio 退出账号前停止团队 Agent，支持执行命令前确认和任务继续。网页新增窄屏区域跳转，网站后台增加访问统计和账号管理。

## 2.3

Studio 支持账号登录及团队切换。科研工作区新增初稿指令、重新调度和初稿包，正式交付记录独立保留。

## 2.1–2.0

扩展人员协同、团队资料库、论文质量检查、科研工作项、前提约定和桌面提醒。Forge 增加真实运行证据与团队复用反馈。详见 [Forge 2.0 设计](archive/历史验收/Forge2-进化流水线-20261029.md)。

## 1.9–1.7

统一网页和 Studio 的工作区、项目选择及品牌。逐步上线多项目隔离、Agent 协同、Forge 策略和跨团队经验网络。详见 [1.9 验收](archive/历史验收/验收记录-20261028-1.9.md) 和 [1.7 验收](archive/历史验收/验收记录-20261028-1.7.md)。

## 1.6–1.5

交付团队与个人工作区、可独立启停的执行器和设计工坊。详见 [团队工作区验收](archive/历史验收/本地团队工作区验收-20261028.md) 和 [设计工坊验收](archive/历史验收/本地Agent设计验收-20261027.md)。
