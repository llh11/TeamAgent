"""Start the real Hub against an isolated MySQL namespace for Playwright."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from werkzeug.serving import run_simple


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "hub"), str(root)]
    if os.environ.get("TEAMAGENT_MYSQL_HOST") not in ("127.0.0.1", "localhost"):
        raise SystemExit("Playwright requires a local test MySQL server")
    with TemporaryDirectory(prefix="teamagent-e2e-") as folder:
        os.environ["CLOUDPIVOT_STORAGE"] = folder
        os.environ["TEAMAGENT_MYSQL_ISOLATE_ROOT"] = "1"
        os.environ.setdefault("TEAMAGENT_SIGNUP_CHECKS", "0")
        os.environ["TEAMAGENT_OBJECT_BACKEND"] = "fs"
        os.environ["TEAMAGENT_OBJECT_DIRECTORY"] = str(Path(folder) / "objects")
        from app import app
        import accounts
        import features
        # 所有用例从同一地址注册：放开赠送额度的每日与同网络发放上限，保证每个新账号都有额度。
        import platform_admin
        platform_admin.DEFAULTS.update(trial_daily_cap_cny=0, trial_total_cap_cny=0, trial_claims_per_ip_day=0)
        # 所有用例都从 127.0.0.1 注册/登录，生产限额（注册 12 次/15 分钟）会让整套用例后半段 429。
        # 只在本测试启动器里放宽倍数，限流逻辑本身仍然生效；生产代码与限额不变。
        production_limited = accounts.limited
        accounts.limited = lambda action, maximum=30: production_limited(action, maximum * 50)
        # 第 05 步起低频模块默认关闭。端到端用例覆盖 A2A 交接和试点测量，用全站覆盖开启这些模块（等同网站管理员在平台策略中开启）。
        features.set_site_overrides({key: True for key in ("forge", "network", "a2a", "pilot", "runners")})

        run_simple("127.0.0.1", 38240, app, threaded=True)


if __name__ == "__main__":
    main()
