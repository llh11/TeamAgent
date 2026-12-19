# 研序 · 通用科研工作台（独立项目）

> 把文献整理、隐私保护、数据核查与团队协作，放进同一条可复核的科研工作流。

研序（Yanxu）是一个**独立部署的科研协作平台**：宣传实演站 + 科研工具工作台 + 团队/个人协作空间。
它部署在 `research.teamagents.top`，但**不跳转、不引流到其它站点**。
协作底座与工作空间界面参考并复用了 [TeamAgent](https://github.com/llh11/TeamAgent) 的账号、团队、项目、任务、对话、资料库与论文工作区能力，
并在底部致谢区注明来源；研序拥有独立的运行入口、数据目录与界面品牌。

完整项目介绍见 [docs/项目介绍.md](docs/项目介绍.md)。

## 一眼看懂

| 入口 | 路径 | 内容 |
| --- | --- | --- |
| 宣传与实演站 | `/` | 首页总览、`/demo` 实演 DEMO、`/architecture` 端云架构、`/card` 一页案例卡、`/showcase` 插件库（B01–B06）、`/lab` 实验室 |
| 科研工作台 | `/research-b` | 文献与引文 B02、隐私与实验对比 B03、数值核查 B04、科研流程 B01、趣研实验室 B06、曲线寻峰 B05（Canvas 取点/CSV/点列）、团队协同面板（真实 SQLite 成员/任务/论文 + 任务回写）、个人/团队空间切换、我的记录、AI 助手（TokenDance OAuth + 服务端适配器透明回退） |
| 协作空间 | `/app` | 账号注册登录、团队、科研/研发/通用项目、任务、对话、资料库、论文工作区、经验库等（由 TeamAgent 协作底座适配为研序） |
| 科研接口 | `/api/research-b/*` | 宣传页与工作台使用的全部科研能力 API；`/mcp` 由协作底座原生 MCP 托管，统一暴露 28 个协作工具 + 8 个科研工具（B01–B06 / 案例卡 / 团队协同） |

## 本地一键运行（零数据库配置）

```powershell
# 在仓库根目录；建议使用独立虚拟环境
python -m pip install -r hub/requirements.txt pytest pypdf python-docx
python yanxu/run.py
```

打开 <http://127.0.0.1:18300/>。本地默认 `YANXU_SQLITE=1`，数据写入 `yanxu/.localdata/`（已 gitignore），无需 MySQL。
首次注册：在 `/app` 注册账号（本地默认不强制邮箱/图形验证码；`YANXU_SIGNUP_CHECKS=1` 可恢复），或直接调用 `POST /api/accounts/register`。

生产环境将连接信息指向独立部署的 MySQL（`TEAMAGENT_MYSQL_*`，内部变量名保持不变以兼容既有部署），设置 `YANXU_PUBLIC_URL=https://research.teamagents.top`，
参考 `yanxu/deploy/`。

本地验收演示数据只保存在开发机的 `yanxu/.localdata/`（不会进入仓库）：包含 5 名真人成员的「研序科研协作组」、6 个不同状态任务与 1 篇论文的 5 个章节。
演示账号与个人 MCP Token 请在本机通过 `/app` 获取，不在公开 README 中记录密码。
当前机器未配置云端模型密钥、本地 4B 推理服务不可达；服务端会如实披露并回退到确定性规则/建议，不会伪造模型调用。

## 核心能力

| 模块 | 说明 |
| --- | --- |
| B01 科研流程 | Cronbach α、分维度 CITC、三线表、异构记录转 CSV、SHA-256 输入清单 |
| B02 文献对比 | `doc_anchor_lib` 段落锚点、定量指标横向对比、Crossref/arXiv 核验、零幻觉 BibTeX |
| B03 隐私护栏 | 可逆脱敏、泄露审计、Run A/B 单变量隔离、端侧 4B 探活与正则回退 |
| B04 数值排雷 | 样本量合计、百分比闭合、GRIM、p 值区间、表文一致、中性措辞门禁 |
| B05 曲线寻峰 | Canvas 取点 / CSV / 点列 → 峰值谷值、线性拟合 R²、积分面积、核对案例卡 |
| B06 趣研实验室 | 临界点分割、置换检验、幽默短论文与一页总结卡 |
| 一页案例卡 | 深空/印刷双模、离线零 CDN、锚点与审计轨迹可展开 |
| 协作底座 | 账号、团队、项目、任务、对话、资料库、论文工作区；`/research-b` 团队面板读取真实 `hub.sqlite3` 并支持任务回写 |
| 统一 MCP | `/mcp` 共 36 个工具：28 个协作工具 + 8 个科研工具；个人 MCP Token 在 `/app`「工具箱 → 个人接入」生成 |

## 目录结构

```text
yanxu/
├─ run.py                       本地一键启动（宣传站 + /research-b + /app + API）
├─ web/                         研序宣传与实演站（React 19 + Vite 6 + TypeScript）
│  ├─ src/                      源码：完整多路由页面、实演 DEMO、插件实验台（B01/B05/B06）
│  ├─ dist/                     构建产物（仓库内保留，便于直接静态托管）
│  └─ tests/curveLab.test.mjs   B05 曲线寻峰算法 Node 测试
├─ research/                    科研能力后端（Flask Blueprint）
│  ├─ research_b_kit.py         B01–B06 / 案例卡 / 插件热插拔 / 研序 /init 复现包 / 个人记录 / 团队协同 / AI 适配 API
│  ├─ plugins/                  确定性科研插件与算法库（无第三方运行时依赖为主）
│  │  ├─ doc_anchor_lib/        B02 文档解析与段落锚点
│  │  ├─ cite_verify_lib/       B02 Crossref/OpenAlex/arXiv 零幻觉引文核验
│  │  ├─ privacy_vault_lib/     B03 可逆脱敏、泄露审计与隔离改参对比
│  │  ├─ numeric_audit_lib/     B04 5 类统计复算与中性措辞门禁
│  │  ├─ report_card_lib/       一页案例卡（深空展示 + @media print 学术三线表）
│  │  ├─ research_workflow_lib/ B01 Cronbach α / 三线表 / 异构记录转 CSV / SHA-256
│  │  ├─ ignobel_lab/           B06 临界点检测、置换检验、幽默短论文
│  │  ├─ synthetic_bench_gen/   合成盲测样例生成器
│  │  └─ billing_retry_client/  TokenPay 计量客户端
│  ├─ web/                      科研工作台页面（research-b.html / research-b.js）
│  └─ data 默认落在 .localdata/（运行时生成）
├─ collab/                      协作底座与界面（由 TeamAgent hub 适配 + 统一 /mcp 与科研工具注册）
├─ shared/                      协作底座共用模块（含本地 SQLite 验收模式）
├─ deploy/                      research.teamagents.top 的 nginx 模板与 systemd 单元
├─ docs/项目介绍.md              项目定位、功能亮点、About 文案与验收摘要
├─ docs/宣传页功能实现对照表.md   宣传页每一条承诺 → 代码位置 → 验证方式
└─ tests/                       pytest 用例（科研接口 + 独立应用集成）
```

## 验证

```powershell
# 科研工作台接口 + 确定性算法 + 独立应用集成（本地 SQLite）
python -m pytest yanxu/tests -q

# 宣传站类型检查 / 构建 / B05 算法测试
cd yanxu/web
node node_modules/typescript/bin/tsc --noEmit -p tsconfig.app.json
node node_modules/vite/bin/vite.js build
node --test tests/curveLab.test.mjs
```

当前结果：`pytest` 26 项通过，B05 前端算法测试 3 项通过，`POST /api/research-b/run/repro` 9 项检查通过（约 1.4 秒），宣传站构建成功。

## 宣传页打不开问题（本地已定位并修复）

- 生产站点曾出现 HTML 可返回、但 `/assets/index-*.js` 被旧 SPA 回退 HTML 接管导致白屏；本地 `run.py` 的静态资源路由已用 `os.path.commonpath` 严格校验并返回真实 JS/CSS（`/` 及 `/assets/*` 均 200）。
- 协作工作台曾因打包 JS 中请求头名被替换成非 ISO-8859-1 字符（`X-研序-Entry`）而卡在“正在等待工作台资源”；已改为 `X-Yanxu-Entry`，后端兼容新旧请求头，静态资源加 `no-store` 并对脚本 URL 加版本查询串，避免旧缓存。
- 生产环境需按 `deploy/` 更新静态构建产物与反向代理规则，确保 SPA fallback 只作用于前端路由，不拦截 `/assets/*`。

## 透明披露

- 未配置 `YANXU_CLOUD_API_KEY` 时，云端模型增强与 `/api/research-b/ai/chat` 返回 `mode=deterministic_fallback`、`configured=false`，不会伪装成模型生成；配置后自动切换真实模型并在响应中披露模型名。
- 本地 4B 推理服务不可达时，B03 在 0.9 秒内探活失败并回退正则护栏，结果与 `privacy_audit.jsonl` 标记 `local_4b_probe.attempted=true`、`reachable=false`、`fallback=regex_guard`。
- 外部学术接口（Crossref / arXiv / OpenAlex）不可达或超时时，相应引文标记 `UNVERIFIED` 且不写入 BibTeX。

## 与 TeamAgent 的关系（致谢）

- 研序的协作底座（账号、团队、项目、任务、对话、资料库、论文工作区等）与工作空间界面来自 TeamAgent 项目，并针对研序做了独立站点适配（品牌、入口、Cookie 范围、科研默认项目类型、科研工作台与宣传站路由）。
- 研序与 TeamAgent 的数据、Cookie 与运行目录相互独立；研序页面不在致谢区之外导向其它站点。
- 感谢 TeamAgent、讯飞 AStudio、Spark-X2.6、TokenDance、Crossref、arXiv、OpenAlex 等开源项目与公共服务。