# TeamAgent 版本记录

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

扩展人员协同、团队资料库、论文质量检查、科研工作项、前提约定和桌面提醒。Forge 增加真实运行证据与团队复用反馈。详见 [Forge 2.0 设计](../deploy/Forge2-进化流水线-20261029.md)。

## 1.9–1.7

统一网页和 Studio 的工作区、项目选择及品牌。逐步上线多项目隔离、Agent 协同、Forge 策略和跨团队经验网络。详见 [1.9 验收](../deploy/验收记录-20261028-1.9.md) 和 [1.7 验收](../deploy/验收记录-20261028-1.7.md)。

## 1.6–1.5

交付团队与个人工作区、可独立启停的执行器和设计工坊。详见 [团队工作区验收](../deploy/本地团队工作区验收-20261028.md) 和 [设计工坊验收](../deploy/本地Agent设计验收-20261027.md)。
