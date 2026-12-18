# TeamAgent 官网和工作台前端

这份前端源码对应 2026 年 12 月 18 日上线的官网、登录页和工作台，独立于主线旧版 Studio 构建。可在 [官网体验](https://www.teamagents.top/#demo) 分工、交付和验收，也可以打开 [新手指南](https://www.teamagents.top/#help) 或 [受邀加入](https://www.teamagents.top/#join)。

## 本地构建

使用 Node.js 22 或更新版本，在仓库根目录运行以下命令。

```sh
cd deploy/web-experience
npm ci
npm run build
npm test
```

产物写入 `dist/`，其中包含 `landing.html`、`index.html` 和 `v4/desk16/` 下的七份带内容哈希的资源。测试会重新构建，校验内容摘要、预加载引用、四个体验场景入口、登录表单和评审配置。构建不会连接生产服务。打包时按两个 HTML 引用选取资源，避免把历史构建的文件一起带入。

## 代码结构

- `src/landing.*`、`src/demo.*`、`src/site-views.js` 实现首页、四种本地协作示例、新手指南、邀请分流和访问统计。示例输入仅保留在当前弹窗中。
- `src/index.html`、`src/entry.js`、`src/core.js` 负责页面骨架、登录、验证码冷却和首次加载。登录码由成员在页面中输入。
- `src/onboarding.*`、`src/features.js`、`src/app.css` 和 `src/features.css` 实现注册分步校验、角色导览、进度恢复和移动端布局。core 和 features 保留了发布时合并的前端模块，便于复现线上资源。
- `src/workspaces.js` 包含工作台模块、工单分流示例和评审导览。示例的复测结果与文件摘要对应特定示例版本。

## 运行边界

默认构建不会将任何团队匹配为专属评审场景。需要复现指定部署时，构建环境可提供 `TEAMAGENT_REVIEW_SCOPE_SHA256`，值应是 64 位小写十六进制摘要。该值会进入可下载的客户端代码，仅用于界面选择。不要在此处填写密码或登录码。认证和访问权限始终由后端控制。

测试环境应把两份 HTML 分别映射到 `/` 和 `/app`，把生成的静态文件映射到 `/s/v4/desk16/`，并保留 Hub 的 `/s/brand.svg`、现有 API 和法律文档路由。使用与上线版本兼容的 Hub 验证注册、团队成员及实际项目流程。独立构建使用外部入口脚本，无需放宽内容安全策略。

这份源码用于独立构建与比对，未替换主线默认的 `deploy/update_hub.py` 发布流程。仓库的后端版本早于本次前端上线版本。不要直接用旧后端覆盖正在运行的服务。
