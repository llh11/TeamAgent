# 研序 · 通用科研工作台（独立项目）

研序（Yanxu）是一个**独立部署的科研协作平台**：宣传实演站 + 科研工具工作台 + 团队/个人协作空间。
本仓库中的 `yanxu/` 即研序项目本体；它部署在 `research.teamagents.top`，但**不跳转、不引流到其它站点**。
协作底座与工作空间界面参考并复用了 [TeamAgent](https://github.com/llh11/TeamAgent) 的账号、团队、项目、任务、对话、资料库与论文工作区能力，
并在底部致谢区注明来源；研序拥有独立的运行入口、数据目录与界面品牌。

## 一眼看懂

| 入口 | 路径 | 内容 |
| --- | --- | --- |
| 宣传与实演站 | `/` | 首页总览、`/demo` 实演 DEMO、`/architecture` 端云架构、`/card` 一页案例卡、`/showcase` 插件库（B01–B06）、`/lab` 实验室 |
| 科研工作台 | `/research-b` | 文献与引文 B02、隐私与实验对比 B03、数值核查 B04、科研流程 B01、趣研实验室 B06、我的记录、TokenDance AI 助手 |
| 协作空间 | `/app` | 账号注册登录、团队、科研/研发/通用项目、任务、对话、资料库、论文工作区、经验库等（由 TeamAgent 协作底座适配为研序） |
| 科研接口 | `/api/research-b/*` | 宣传页与工作台使用的全部科研能力 API |

## 本地一键运行（零数据库配置）

```powershell
# 在仓库根目录；建议使用独立虚拟环境
python -m pip install -r hub/requirements.txt pytest pypdf python-docx
python yanxu/run.py
```

打开 <http://127.0.0.1:18300/>。本地默认 `YANXU_SQLITE=1`，数据写入 `yanxu/.localdata/`（已 gitignore），无需 MySQL。
首次注册：在 `/app` 注册账号（本地默认不强制邮箱/图形验证码；`YANXU_SIGNUP_CHECKS=1` 可恢复），或直接调用 `POST /api/accounts/register`。

生产环境将连接信息指向独立部署的 MySQL（`TEAMAGENT_MYSQL_*`），设置 `YANXU_PUBLIC_URL=https://research.teamagents.top`，
参考 `yanxu/deploy/`。**本轮为本地验收，未执行任何上传或部署。**

## 目录结构

```
yanxu/
├─ run.py                       本地一键启动（宣传站 + /research-b + /app + API）
├─ web/                         研序宣传与实演站（React 19 + Vite 6 + TypeScript）
│  ├─ src/                      源码：完整多路由页面、实演 DEMO、插件实验台（B01/B05/B06）
│  ├─ dist/                     构建产物（仓库内保留，便于直接静态托管）
│  └─ tests/curveLab.test.mjs   B05 曲线寻峰算法 Node 测试
├─ research/                    科研能力后端（Flask Blueprint）
│  ├─ research_b_kit.py         B01–B06 / 案例卡 / 插件热插拔 / AStudio 复现包 / 个人记录 API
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
├─ collab/                      协作底座与界面（由 TeamAgent hub 适配：账号/团队/项目/任务/对话/资料库/论文工作区…）
├─ shared/                      协作底座共用模块（含本地 SQLite 验收模式）
├─ deploy/                      research.teamagents.top 的 nginx 模板与 systemd 单元（待验收通过后使用）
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

## 与 TeamAgent 的关系（致谢）

- 研序的协作底座（账号、团队、项目、任务、对话、资料库、论文工作区等）与工作空间界面来自 TeamAgent 项目，并针对研序做了独立站点适配（品牌、入口、Cookie 范围、科研默认项目类型、科研工作台与宣传站路由）。
- 研序与 TeamAgent 的数据、Cookie 与运行目录相互独立；研序页面不在致谢区之外导向其它站点。
- 感谢 TeamAgent、讯飞 AStudio、Spark-X2.6、TokenDance、Crossref、arXiv、OpenAlex 等开源项目与公共服务。
