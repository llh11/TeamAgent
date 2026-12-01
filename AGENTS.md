# 项目发布约定

- 本项目的更新默认直接部署到对应的云端站点。完成相关测试和发布预检后继续部署，无需再次向用户确认。用户明确要求仅本地修改或暂缓发布时，按该次要求执行。
- TeamAgent 的 Hub 和模型中转使用 `python deploy/update_hub.py [hub|relay|all]` 发布到 www.teamagents.top；使用 `--check` 打包预检。CloudPivot 的历史 Hub 和 Relay 只用于旧入口兼容或回滚，其他 CloudPivot 项目沿用原流程。
- TeamAgent 生产连接信息保存在当前 Windows 用户的凭据管理器中，条目为 `TeamAgent/production/ssh`。发布时复用该条目中的连接信息，使用已核验的 SSH 主机记录。
- 服务器在宝塔「网站 → 反向代理项目」登记同一组域名。代码发布到 `/www/wwwroot/www.teamagents.top/app/releases`，`app/current` 指向当前版本。站点的公开目录为 `public`，应用数据保存在 `/www/data/teamagent`，Python 环境位于 `/www/server/teamagent`。
- 发布后检查站点健康和本次改动涉及的线上入口，向用户报告实际版本和验证结果。
- 面向用户的设置通过表单、选项和按钮完成。管理员也应能在界面上调整配置，避免要求用户编辑源码、JSON 或其他配置文本。
