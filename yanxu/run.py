"""研序 · 通用科研工作台 —— 本地一键运行入口（零数据库配置）。

启动后：
  /                  宣传与实演站（首页总览 / demo / architecture / card / showcase / lab）
  /research-b        科研工作台（B01–B04 / B06 / 个人记录 / TokenDance AI 助手）
  /app               协作空间（账号、团队、项目、任务、对话、资料库、论文工作区…）
  /api/research-b/*  科研能力 API

本地默认使用 SQLite（YANXU_SQLITE=1，数据写入 yanxu/.localdata）。
生产环境配置 TEAMAGENT_MYSQL_* 并去掉 YANXU_SQLITE 即可复用同一套代码连接 MySQL。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

if __name__ == "__main__":
    os.environ.setdefault("YANXU_SQLITE", "1")
    os.environ.setdefault("CLOUDPIVOT_STORAGE", str(ROOT / ".localdata"))
    os.environ.setdefault("YANXU_PUBLIC_URL", "http://127.0.0.1:18300")
    for p in (ROOT, ROOT / "collab", ROOT / "shared", ROOT / "research", ROOT / "research" / "plugins"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    # 项目内 vendor 仅作为缺失依赖的兜底（放在系统/虚拟环境包之后，避免跨 Python 版本冲突）
    vendor = str(ROOT / "vendor")
    if vendor not in sys.path:
        sys.path.append(vendor)
    import app as hub_app  # yanxu/collab/app.py

    host = os.environ.get("YANXU_HOST", "127.0.0.1")
    port = int(os.environ.get("YANXU_PORT", "18300"))
    print(f"研序 · 通用科研工作台 本地预览: http://{host}:{port}/  (工作台 /research-b · 协作空间 /app)")
    hub_app.app.run(host=host, port=port, threaded=True, debug=False, use_reloader=False)
