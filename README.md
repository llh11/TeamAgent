# TeamAgent 项目协作中台

TeamAgent 支持团队研发和科研协作。网页工作台负责规划、分工、审核和成果管理，成员在 Studio 启动自己的 Agent。Hub 和模型中转使用 MySQL，Studio 的个人项目与本地经验保存在本机。

## 开始使用

1. 打开[团队工作台](https://www.teamagents.top/app)，注册账号后创建团队，或通过邀请加入。也可从[研发版](https://dev.teamagents.top/app)和[科研版](https://research.teamagents.top/app)进入。
2. 选择项目类型并填写目标。开发项目用「云端 AI 规划」拆任务，科研项目在论文工作区规划章节、实验和人工事项。
3. 打开「本地接入」下载 Studio 或获取接入命令。在 Studio 登录并选定团队和项目，随后点「启动团队 Agent」。
4. 在任务、对话和工具箱中查看进度与交付。在「团队与账号」管理成员资料和邀请，在「设置」配置模型、价格和项目目标。

[Studio 使用说明](client/README.md) · [协作手册](hub/AGENTS.md) · [界面设计约定](DESIGN.md) · [版本记录](docs/CHANGELOG.md)

## 研发协作

- 项目独立保存任务、代码、对话和作业，团队共用成员身份和额度。暂停或归档项目会限制继续执行。
- 前提约定允许按已确认的接口先行。依赖真实产出、数据授权或人工确认的事项仍按对应条件阻塞。
- 研发版提供 Git 分支命名建议、外部 Issue 和 PR/MR 状态接收。普通成员可导出当前 Git 快照，团队管理员可导出中台已记录的仓库修订。
- 审核与交付在工作台完成。Forge 按运行证据收集团队策略，成员可检索已审核策略，适用性由实际任务检查确定。

## 科研协作

- 论文工作区支持章节负责人、编辑锁、修订记录、引用核验、批注、AI 润色建议，以及 Markdown、LaTeX 和 BibTeX 导出。
- 科研工作项组织检索、代码、实验、分析、绘图和人工前置事项。按数据来源和执行证据核对成果。
- 科研版「论文复现 ZIP」包含所选论文关联的文件和资料、Dockerfile 及 SHA-256 清单。构建后按论文工作项说明运行实验。
- 「正式交付记录」管理论文 PDF、代码、数据来源、实验证据、文献核验、复现说明和 AI 使用记录等材料。

## 模型与费用

团队可以使用平台模型或自带 OpenAI 兼容接口。团队设置支持按供应商上报的输入、输出、缓存读取和写入 token 计费，并按模型定价。缺少用量或单价的记录进入待核对或待定价状态。平台管理员通过[网站管理后台](https://www.teamagents.top/platform)管理平台模型、团队额度和站点访问数据。

## 本地开发与部署

| 目录 | 用途 |
| --- | --- |
| `hub/` | Flask Hub、网页和项目协作 API |
| `relay/` | FastAPI 模型中转和用量回写 |
| `client/` | Studio、Agent 执行器和 `teamctl` |
| `shared/` | 共用存储适配、计费、Forge 和界面组件 |
| `deploy/` | 构建、部署、迁移与历史验收记录 |
| `tests/` | Python 和前端回归测试 |

本地测试使用专用 MySQL 实例。设置 `TEAMAGENT_MYSQL_HOST`、`TEAMAGENT_MYSQL_PORT`、`TEAMAGENT_MYSQL_DATABASE`、`TEAMAGENT_MYSQL_USER`、`TEAMAGENT_MYSQL_PASSWORD` 和 `TEAMAGENT_MYSQL_ISOLATE_ROOT=1`，用独立的 `CLOUDPIVOT_STORAGE` 目录保存测试文件。

```powershell
python -m pip install -r hub/requirements.txt -r relay/requirements.txt pytest
python -m pytest
node --test tests/test_chat_frontend.cjs tests/test_chat_markdown.cjs tests/test_source_views.cjs
python deploy/update_hub.py --check all
```

按[发布约定](AGENTS.md)用 `python deploy/update_hub.py hub` 发布 Hub 与 Studio，用 `python deploy/update_hub.py all` 同步发布 Hub 和 Relay。数据库连接凭据通过受保护的服务环境配置。工作台的「部署上线」发布团队作品，使用该团队的作品发布配置。

独立部署见 [Docker Compose](deploy/docker/docker-compose.yml)。首次运行前填写 MySQL 管理密码和应用密码，字段见[环境模板](deploy/docker/.env.example)。

## MCP 接入

打开「工具箱 → 本地接入 → MCP 接入」签发个人 MCP Token，在支持 Streamable HTTP 的客户端填写地址和 Bearer Token。通过 `list_teams`、`whoami` 和 `list_projects` 查看身份与项目。调用工具时可指定 `team_id` 和 `project_id`，服务端按成员实时权限处理请求。
