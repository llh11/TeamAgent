"""研序（yanxu）测试公共环境：本地 SQLite 验收模式 + 独立临时数据目录。"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TMP = tempfile.mkdtemp(prefix="yanxu-tests-")
os.environ.setdefault("YANXU_SQLITE", "1")
os.environ.setdefault("CLOUDPIVOT_STORAGE", _TMP)
os.environ.setdefault("YANXU_DATA_DIR", os.path.join(_TMP, "research"))
os.environ.setdefault("YANXU_LANDING_DIST", str(ROOT / "web" / "dist"))
os.environ.setdefault("YANXU_PUBLIC_URL", "https://research.teamagents.top")
os.environ.setdefault("TEAMAGENT_SIGNUP_CHECKS", "0")

for p in (ROOT, ROOT / "collab", ROOT / "shared", ROOT / "research", ROOT / "research" / "plugins"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
