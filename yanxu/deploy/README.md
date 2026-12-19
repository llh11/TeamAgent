# 研序部署说明（待验收通过后执行，本轮未上传）

> 用户要求：本轮只做本地实现与本地验收，**不推送 GitHub、不上传服务器**。以下是验收通过后的部署清单，供后续执行。

## 目标形态

- 站点：`https://research.teamagents.top`（独立产品「研序」，不跳转 `www.teamagents.top`）。
- 进程：独立服务 `yanxu.service`，监听 `127.0.0.1:18270`；不复用/不覆盖 TeamAgent 的 `teamagent-hub`、`teamagent-relay`。
- 数据：`/www/data/yanxu`（SQLite/上传/研究记录等）与独立 MySQL 库 `yanxu`（如启用 MySQL 模式）；与 TeamAgent 库隔离。
- 静态宣传站：`/www/wwwroot/research.teamagents.top` ← `yanxu/web/dist/`（构建产物已随仓库提交）。

## 步骤（验收后）

1. 在仓库根目录构建并确认产物：
   ```powershell
   cd yanxu/web
   node node_modules/typescript/bin/tsc --noEmit -p tsconfig.app.json
   node node_modules/vite/bin/vite.js build
   node --test tests/curveLab.test.mjs
   cd ../..
   python -m pytest yanxu/tests -q
   ```
2. 上传 `yanxu/` 到服务器 `/www/wwwroot/yanxu/app/yanxu/`；配置独立虚拟环境或复用 `/www/server/teamagent/venv`（依赖：Flask、PyMySQL、jsonschema、tzdata、maxminddb、pypdf、python-docx）。
3. 上传 `yanxu/web/dist/*` 到 `/www/wwwroot/research.teamagents.top/`。
4. 安装 `yanxu/deploy/yanxu.service` 到 `/etc/systemd/system/yanxu.service` 并 `systemctl daemon-reload && systemctl enable --now yanxu`。
5. 将 `yanxu/deploy/research.teamagents.top.conf` 安装为 nginx 站点配置并 `nginx -t && nginx -s reload`。
6. 线上验收：
   - `GET https://research.teamagents.top/` → 200，宣传站完整（含 `/demo /architecture /card /showcase /lab`）。
   - `GET https://research.teamagents.top/research-b` → 200（不再 301 到 www；不再 404）。
   - `GET https://research.teamagents.top/api/research-b/status` → 200，`project` 为研序。
   - `GET https://research.teamagents.top/app` → 200，研序协作空间界面。
   - 从首页点击「进入科研工作台 / 打开完整科研工作台 / 科研工具」→ 打开 `/research-b`；页面内不再出现指向其它站点的业务跳转。
   - 运行 B02/B03/B04/B01/B06 与一页案例卡，核对返回与本地一致。

## 回滚

- 恢复旧的 nginx 配置并 `nginx -s reload`；`systemctl disable --now yanxu`。
- 旧配置备份（服务器上已有）：`/www/server/panel/vhost/nginx/www.teamagents.top.conf.codex-backup-20261219` 与现有 `research.teamagents.top.conf`。
