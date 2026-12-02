# TeamAgent Studio

从工作台的「本地接入」下载 Windows 版，解压后使用 TeamAgent 桌面入口，也可运行 `python teamagent.py`。Windows 安装 WebView2 时默认打开独立窗口，本机服务监听 127.0.0.1。配置保存在 `%USERPROFILE%\.teamhub`。

## 团队工作区

登录账号或输入成员令牌，选择团队和项目。网页与 Studio 同步任务、对话、资料和代码。点击「启动团队 Agent」后设备才参与派发。断网时可查看本机缓存。

- 在「项目操作」切换项目、重新同步，或启用空闲自动选项目。团队目录与项目目录独立。
- 在「人员协同」处理审核、前置事项和人工交付，在「Agent 协同」查看接单资格、设备和 Agent 消息。
- 切换团队或退出会先停止团队 Agent 并保存本地进度。团队资料和账号操作集中在「团队与账号」。

## 个人工作区

选择团队目录之外的文件夹，添加任务目标和验收标准后点击执行。每项个人任务保留本地快照。命令、浏览器和视觉预览权限在「本地设置 → 执行与设计」调整，个人模型地址和密钥在个人工作区设置并测试。

## 版本更新与辅助命令

Studio 会定期检查更新，也可手动检查。更新校验后在空闲时生效。

- `python teamagent.py --nogui` 运行无界面的团队 Agent。
- `python teamagent.py --check-design` 检查视觉预览组件。
- `python teamagent.py --install-preview` 安装 Playwright 与 Chromium。
- `teamctl projects` 查看项目，`teamctl engine` 查看 Forge 经验和运行证据。

[项目说明](../README.md) · [协作手册](../hub/AGENTS.md) · [版本记录](../docs/CHANGELOG.md) · [第三方组件](THIRD_PARTY_NOTICES.md)
