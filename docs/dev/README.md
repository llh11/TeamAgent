# 开发者说明

用户版说明见 [README.md](../../README.md)。术语遵守[术语表](../术语表.md)。

## 目录

| 目录 | 用途 |
| --- | --- |
| `hub/` | 网页工作台后端（Flask）与网页前端 |
| `relay/` | 模型服务（FastAPI）：转发模型调用并回写用量 |
| `client/` | 电脑端、本地执行器和 `teamctl` |
| `shared/` | 共用存储适配、计费、经验库和界面组件 |
| `deploy/` | 构建、部署、迁移、备份恢复脚本 |
| `tests/` | Python 和前端回归测试 |

## 本地测试

本地测试使用专用 MySQL 实例。设置 `TEAMAGENT_MYSQL_HOST`、`TEAMAGENT_MYSQL_PORT`、`TEAMAGENT_MYSQL_DATABASE`、`TEAMAGENT_MYSQL_USER`、`TEAMAGENT_MYSQL_PASSWORD` 和 `TEAMAGENT_MYSQL_ISOLATE_ROOT=1`，并用独立的 `CLOUDPIVOT_STORAGE` 目录保存测试文件。

```powershell
python -m pip install -r hub/requirements.txt -r relay/requirements.txt -r deploy/private/requirements.txt pytest
python -m pytest tests
npm --prefix hub/web ci
npm --prefix hub/web run typecheck
npm --prefix hub/web run lint
npm --prefix hub/web test        # 包含 tests/*.cjs 前端单测，见 hub/web/package.json
npm --prefix hub/web run build
python deploy/build_studio_ui.py
npm --prefix hub/web exec -- playwright install chromium
npm --prefix hub/web run e2e
python deploy/update_hub.py all --check
```

## 发布

按[发布约定](../../AGENTS.md)用 `python deploy/update_hub.py hub` 发布网页工作台与电脑端界面，用 `python deploy/update_hub.py all` 同时发布模型服务。数据库凭据通过受保护的服务环境配置。上线前逐项执行[上线检查清单](../上线检查清单.md)。

## 源码分发

只用 `python deploy/make_source_archive.py` 打包，禁止整目录压缩（工作目录里有 `deploy/config.json`、`deploy/team_credentials.json` 等本机凭据）。检查来历不明的归档：`python deploy/make_source_archive.py --check 某个归档.zip`。

单机安装使用 [Docker Compose](../../deploy/docker/docker-compose.yml) 和[环境模板](../../deploy/docker/.env.example)。

## 外部工具接入（MCP）

在「下载电脑端 → 外部工具接入」签发个人 MCP Token，在支持 Streamable HTTP 的客户端填写地址和 Token。用 `list_teams`、`whoami`、`list_projects` 查看身份与项目，调用时可指定 `team_id` 和 `project_id`。详见[外部工具接入说明](../外部工具接入说明.md)。

## 电脑端

见[电脑端开发说明](电脑端开发说明.md)；开发者安装脚本为 [setup_local.ps1](setup_local.ps1)。

## 文档索引

在用：[写给 Agent 的协作规范](../../hub/skill/teamctl/SKILL.md)（唯一来源，`/manual`、`AGENTS.md` 和技能包都由它生成） · [自动执行器协作约定](自动执行器协作约定.md) · [界面设计约定](../../DESIGN.md) · [任务状态与改派重试说明](../任务状态与改派重试说明.md) · [TokenDance 实测清单](../TokenDance实测清单.md) · [审查遗留核验](../审查遗留核验-2026-12.md) · [项目介绍](../项目介绍-TeamAgent.md) · [版本记录](../CHANGELOG.md)

归档（只读，带版本号的历史交接）：

- [私有化运维交付手册 4.0.0](../archive/私有化运维交付手册-4.0.0.md)
- [MySQL 与成果文件备份恢复手册 3.2.2](../archive/MySQL与成果文件备份恢复手册-3.2.2交接.md)
- [外部客户端实机联调验收清单 4.0.0](../archive/外部客户端实机联调验收清单-4.0.0交接.md) · [3.3.0](../archive/外部客户端实机联调验收清单-3.3.0交接.md)
- [受管执行交付与运维交接 3.2.0](../archive/受管执行交付与运维交接-3.2.0交接.md)
- [经验库配对评测与准入建议 3.1.0](../archive/Forge配对评测与准入建议-3.1.0交接.md) · [实测报告](../archive/Forge配对评测实测报告-3.1.0样例输出.md)
- [外部客户端兼容矩阵 3.0.0](../archive/外部客户端兼容矩阵与联调说明-3.0.0交接.md)
- [本地隔离执行器验证与准入 2.9.0](../archive/本地隔离Runner验证与试点准入条件-2.9.0交接.md)
- [试点流程对照表 2.8.0](../archive/试点流程对照表与合成演练记录-2.8.0交接.md)
- [研发试点操作手册 2.7.1](../archive/研发试点操作手册与端到端样例-2.7.1交接.md)
- [快照字段与审核接口约定 2.7.0](../archive/快照字段与冻结修订审核接口约定-2.7.0交接.md) · [科研 CPU 复现记录 2.7.0](../archive/科研CPU实验复现样例与试点验证记录-2.7.0交接.md)
- [试点安装与恢复回归 2.6.5](../archive/试点安装与恢复回归说明-2.6.5交接.md)
- [历史验收记录（19 份）](../archive/历史验收/)
