"""Publish the current project via CloudPivot, preserving the existing relay bootstrap."""
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "shared"), str(HERE)]
from backup_remote import remote
from cpclient import CP, make_zip
from deploy_all import collect
from deploycheck import prepare_python_package


def main():
    key = os.environ.get("CLOUDPIVOT_KEY") or json.loads((HERE / "config.json").read_text(encoding="utf-8"))["cloudpivot_key"]
    cp = CP(key, timeout=240)
    if not cp.verify():
        raise RuntimeError("云枢令牌校验失败")
    sites = {s["name"]: s for s in cp.sites()}
    for name, sid, port in (("hub",55,8024),("relay",56,8025),("demo",58,8027)):
        s = sites[name]
        if (s["id"], s["port"], s["runtime"]) != (sid,port,"python"):
            raise RuntimeError("线上站点身份改变，已停止: " + name)
    # Bootstrap contains a shared secret: keep in memory and never print it.
    boot = remote("from pathlib import Path;print(Path('/www/wwwroot/199.7.140.33/relay/current/relay.json').read_text())")
    shared = {"shared/" + p.name: p.read_bytes() for p in (ROOT / "shared").glob("*.py")}
    version = time.strftime("%m%d.%H%M%S") + ".billing"
    result = {"version": version,"sites": {}}
    for name in ("hub", "relay"):
        extra = dict(shared) if name == "hub" else {"relay.json": boot}
        if name == "hub":
            extra["client_dist.zip"] = make_zip(collect(str(ROOT / "client")))
        files, _ = prepare_python_package(collect(str(ROOT / name), extra))
        ok, response = cp.deploy_package(name, make_zip(files), version, "python")
        if not ok:
            raise RuntimeError(f"{name} 发布失败: {response.get('message')}")
        result["sites"][name] = response.get("verified_url")
    path = HERE / "backups" / "20261026" / "published.json"
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False))


if __name__ == '__main__':
    main()
