"""在你的 Windows 上运行: 打包 hub / relay 并通过云枢 API 部署, 完成首次初始化。
只需要云枢 Key。模型地址、模型 Key、项目说明、成员姓名等上线后在 hub 网页的"设置"里填写。
用法: python deploy_all.py [config.json]"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "shared"))
from cpclient import CP, make_zip  # noqa: E402

SKIP_FILES = ("setup.key", "client_dist.zip", "relay.json")


def collect(folder, extra=None):
    files = {}
    for d, dirs, fs in os.walk(folder):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", "data", ".venv", "node_modules",
                                                "playwright-report", "test-results")]
        for f in fs:
            if f.endswith((".pyc", ".sqlite3")) or f in SKIP_FILES:
                continue
            full = os.path.join(d, f)
            files[os.path.relpath(full, folder).replace("\\", "/")] = open(full, "rb").read()
    files.update(extra or {})
    return files


def http_json(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read() or b"{}")


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "config.json")
    cfg = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    key = cfg.get("cloudpivot_key", "")
    if "ak_" not in key:
        key = input("请输入云枢 Key (ak_xxx.sk_xxx): ").strip()
    cp = CP(key)
    if not cp.verify():
        sys.exit("云枢 Key 校验失败")
    print("云枢 Key 有效")
    names = cfg.get("members") or ["成员1", "成员2", "成员3", "成员4"]
    members = [m if isinstance(m, dict) else {"name": m} for m in names]

    setup_key, relay_secret = secrets.token_hex(12), secrets.token_hex(24)
    admin_secret=[REDACTED_PASSWORD] = secrets.token_hex(24)   # relay /admin 独立管理密钥，与通信密钥不同
    hub_files = collect(os.path.join(ROOT, "hub"), {
        "setup.key": setup_key.encode(),
        **{"shared/" + f: open(os.path.join(ROOT, "shared", f), "rb").read()
           for f in ("cpclient.py", "pricing.py", "deploycheck.py", "forge_engine.py", "mysql_backend.py")},
        "client_dist.zip": make_zip(collect(os.path.join(ROOT, "client"))),
    })
    ok, _ = cp.deploy_package("hub", make_zip(hub_files), "1.0.0", "python")
    hub_url = cp.site_url("hub")
    if not ok or not hub_url:
        sys.exit("hub 部署失败, 见上面日志")
    print("hub:", hub_url)

    relay_files = collect(os.path.join(ROOT, "relay"), {"relay.json": json.dumps(
        {"hub_url": hub_url, "relay_secret": relay_secret, "admin_secret": admin_secret}).encode()})
    ok, _ = cp.deploy_package("relay", make_zip(relay_files), "1.0.0", "python")
    relay_url = cp.site_url("relay")
    if not ok or not relay_url:
        sys.exit("relay 部署失败")
    print("relay:", relay_url)

    r = http_json(hub_url + "/api/setup", {
        "setup_key": setup_key, "relay_url": relay_url, "relay_secret": relay_secret, "relay_admin_secret": admin_secret, "cp_key": key,
        "project_name": "1024切磋大会作品", "duration_min": 500, "total_budget": 12000,
        "prices": {}, "members": members})
    if not r.get("ok"):
        sys.exit("初始化失败: " + str(r))
    out = os.path.join(HERE, "team_credentials.json")
    json.dump({"hub": hub_url, "relay": relay_url, "relay_secret": relay_secret, "members": r["members"]},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    admin = r["members"][0]
    print("\n部署完成。下一步:")
    print(f"  1. 浏览器打开 {hub_url}")
    print(f"  2. 用管理员令牌登录: {admin['token']}")
    print("  3. 在页面的【设置】里填写上游模型地址、Key、模型名、项目说明和成员姓名,保存后点【测试模型连接】")
    print("  4. 在设置的成员表里复制每个人的安装命令发给本人")
    print(f"\n全部令牌已保存到 {out}(含密钥, 只发给本人)")


if __name__ == "__main__":
    main()
