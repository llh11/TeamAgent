# TeamAgent 项目协作中台

把团队的事拆成任务，人和 AI 一起完成，成果在一个地方审核和交付。

![TeamAgent 首页](docs/img/home.png)

## 三步上手

1. **注册并建团队**：打开 [www.teamagents.top](https://www.teamagents.top/app)，注册账号后新建团队。
2. **添加任务**：自己点「添加任务」，或者写下目标后点「AI 帮我拆任务」。
3. **邀请成员**：在「团队设置 → 成员与邀请」里复制邀请链接发给同伴。

## 常见问题

- **AI 怎么收费？** 新团队可以领取体验额度，用完后在「AI 模型与费用」里连接自己的模型账户，或使用自己的 API Key，按实际用量计费。
- **什么时候需要电脑端？** 只用网页就能管理任务、对话和成果。想让 AI 在你电脑上写代码、跑命令时，再到「下载电脑端」安装，详见[电脑端使用说明](client/README.md)。
- **数据存在哪？** 团队内容存在网站服务器上，只有团队成员能看到；电脑端的个人项目只保存在你自己的电脑上。详见[隐私政策](https://www.teamagents.top/privacy)。
- **怎么删除？** 团队所有者可以在「团队设置」里注销团队，7 天后数据彻底清除；也可以在「成员与邀请」最底部注销自己的账号。

## 科研工作台 · 研序（独立子项目 `yanxu/`）

[研序](yanxu/README.md) 是仓库内的独立科研协作项目：完整的宣传实演站（`/demo`、`/architecture`、`/card`、`/showcase`、`/lab`）、科研工作台（`/research-b`，B01–B06、曲线寻峰 B05、一页案例卡、插件热插拔、个人研究记录、真实团队协同面板）以及由 TeamAgent 协作底座适配而来的团队/个人协作空间（`/app`，`/mcp` 统一托管 36 个协作与科研工具）。它独立部署在 `research.teamagents.top`，不跳转本主站。

- 项目介绍与 About 文案：[研序项目介绍](yanxu/docs/项目介绍.md)
- 本地一键启动（零数据库配置）：`python yanxu/run.py`，打开 <http://127.0.0.1:18300/>。
- 宣传页每一条承诺的实现位置与验证方式见[宣传页功能实现对照表](yanxu/docs/宣传页功能实现对照表.md)。
- 本地测试：`python -m pytest yanxu/tests -q` · `node --test yanxu/web/tests/curveLab.test.mjs`。
- 部署模板（验收通过后使用）：[yanxu/deploy/README.md](yanxu/deploy/README.md)。

开发与部署说明见 [docs/dev/README.md](docs/dev/README.md) · [版本记录](docs/CHANGELOG.md)
