# TeamAgent 3.2.2 MySQL 与成果文件一致备份恢复手册

本文档交付 TeamAgent 3.2.2 的 MySQL 8.0 + `CLOUDPIVOT_STORAGE` 一致性全量备份、隔离库恢复验证流程与实测记录，替代仅针对历史 SQLite 的旧备份脚本。

## 1. 设计目标与 RPO / RTO 约定

- **备份范围**：
  1. MySQL 8.0 单库全部表、存储过程与触发器（`mysqldump --single-transaction --routines --triggers --hex-blob --default-character-set=utf8mb4 --set-gtid-purged=OFF`）。
  2. `CLOUDPIVOT_STORAGE` 目录下的成果文件与二进制资产（自动排除 `.tmp` 与历史 `.sqlite3*` 运行时文件）。
  3. 根目录 `manifest.json`：记录 `schema`、TeamAgent 版本号（`3.2.2`）、UTC 时间戳、数据库名、备份参数、RPO/RTO 元数据及全量文件 SHA-256 校验表。
- **凭据安全**：数据库密码通过 `MYSQL_PWD` 环境变量传递，绝不出现在进程命令行参数中。
- **目标 RPO / RTO**：
  - 建议定时策略：每小时增量 / 每日全量（目标 RPO ≤ 1 小时；单次全量快照保证 InnoDB 事务级一致性）。
  - 目标 RTO：≤ 15 分钟（隔离恢复脚本自动化校验并导入）。

## 2. 标准操作命令

### 2.1 执行一致全量备份

```bash
export TEAMAGENT_MYSQL_HOST=127.0.0.1
export TEAMAGENT_MYSQL_PORT=3306
export TEAMAGENT_MYSQL_USER=TeamAgent
export TEAMAGENT_MYSQL_PASSWORD='<YOUR_MYSQL_PASSWORD>'
export TEAMAGENT_MYSQL_DATABASE=teamagent
export CLOUDPIVOT_STORAGE=/www/data/teamagent

python deploy/backup_mysql_full.py \
  --output /var/backups/teamagent/teamagent-$(date -u +%Y%m%d-%H%M%S).zip
```

### 2.2 仅校验备份包完整性（不写入目标库）

```bash
python deploy/restore_mysql_full.py \
  --backup /var/backups/teamagent/teamagent-20261204-000000.zip \
  --target-db teamagent_restore_drill \
  --target-storage /tmp/teamagent_restore_storage \
  --verify-only
```

### 2.3 隔离库恢复演练

```bash
python deploy/restore_mysql_full.py \
  --backup /var/backups/teamagent/teamagent-20261204-000000.zip \
  --target-db teamagent_restore_drill \
  --target-storage /tmp/teamagent_restore_storage
```

恢复前 `restore_mysql_full.py` 会先逐项校验 `manifest.json` 中 `mysql/dump.sql` 与所有 `storage/*` 文件的 SHA-256；任一文件被篡改或缺失将直接中止且不触碰目标数据库。

## 3. 隔离环境实测恢复记录（2026-12-04）

- **测试环境**：Windows + Python 3.12.10 + 隔离 MySQL 8.0.45（`127.0.0.1:13306`）
- **演练流程**：初始化源库 `teamagent_drill_src`（创建管理员并上传成果文件 `drill.txt`，47 bytes）→ 执行 `deploy/backup_mysql_full.py` → 执行 `deploy/restore_mysql_full.py` 恢复至全新隔离库 `teamagent_drill_rst` 与独立目录 `dst_storage` → 切换 Hub 至恢复库校验登录与成果下载。

| 阶段 | 实测指标与结果 |
| --- | --- |
| **一致全量备份** | 耗时 **0.313 s**；SQL 转储 `84,268 bytes`（`dump_sha256 = 3b637946c225...6438b6d496`）；成果文件 `1` 个（`47 bytes`）；压缩包 `9,832 bytes` |
| **隔离库与文件恢复** | 耗时 **1.303 s**；恢复数据表 **52 张**；恢复成果文件 **1 个**（SHA-256 逐文件复核通过） |
| **恢复后登录校验** | `GET /api/overview`（原管理员 Bearer Token）返回 `200 OK`，`me.name == "运维管理员"` |
| **恢复后成果下载校验** | `GET /api/assets/1/file` 返回 `200 OK`，下载字节 SHA-256 为 `c424df6fc36d54ea015d7f971ab981fa90b8a20ef8e186620f807ee2ed83808a`，与备份前完全一致 |
| **篡改拦截校验** | `tests/test_release_322.py::test_06_mysql_backup_manifest_tamper_detection` 验证修改备份内任一字节即触发 `ValueError` 拒绝恢复 |

## 4. 目标生产环境待实机验收项

- [ ] **待实机验收**：在生产服务器（或私有部署 Docker Compose 宿主机）配置定时全量备份任务，并按季度执行一次异机/隔离库恢复演练。
- [ ] **待实机验收**：核对生产体量数据库下的实际备份/恢复 RTO 是否满足 15 分钟目标，并确认备份目录权限为 `0700` 且已排除在 Web 公开目录之外。
