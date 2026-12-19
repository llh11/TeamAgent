"""TeamAgent 2.6.1 -> 单文件 EXE 桥接版。

仅由服务端 /client/manifest 下发给 2.6.1 源码版客户端（它只认文件清单）。
导入时：下载并校验 TeamAgent.exe，放到安装目录，启动新 EXE 后退出旧进程；
任何一步失败都回退执行 teamctl.py.bak（2.6.1 原代码），旧客户端照常可用。
~/.teamhub 下的团队与个人配置不动。
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request

_HOME = os.path.join(os.path.expanduser("~"), ".teamhub")
_HERE = os.path.dirname(os.path.abspath(__file__))
_STATE = os.path.join(_HOME, "exe-migrated.json")
_LOG = os.path.join(_HOME, "client-update.log")
_RETRY_AFTER = 3600


def _log(msg):
    try:
        os.makedirs(_HOME, exist_ok=True)
        with open(_LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "[bridge] " + msg + "\n")
    except OSError:
        pass


def _state():
    try:
        with open(_STATE, encoding="utf-8") as fh:
            v = json.load(fh)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(**kw):
    try:
        with open(_STATE, "w", encoding="utf-8") as fh:
            json.dump(dict(_state(), **kw), fh)
    except OSError:
        pass


def _get(url, token, timeout):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "User-Agent": "TeamAgent-bridge"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except OSError:
        # 系统代理不可用时直连重试一次
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as r:
            return r.read()


def _desktop_shortcut(exe):
    if os.name != "nt":
        return
    lnk = os.path.join(os.path.expanduser("~"), "Desktop", "TeamAgent.lnk")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:TA_LNK);"
          "$s.TargetPath=$env:TA_EXE;$s.WorkingDirectory=$env:TA_DIR;$s.Save()")
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=20,
                       env=dict(os.environ, TA_LNK=lnk, TA_EXE=exe, TA_DIR=os.path.dirname(exe)),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        pass


def _migrate():
    """成功时启动新 EXE 并返回其路径；失败抛异常。"""
    if os.name != "nt":
        raise RuntimeError("单文件桌面端仅支持 Windows")
    st = _state()
    if time.time() - float(st.get("failed_at") or 0) < _RETRY_AFTER:
        raise RuntimeError("上次迁移失败，1 小时后再试")
    with open(os.path.join(_HOME, "config.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    hub = str(cfg.get("hub") or "https://www.teamagents.top").rstrip("/")
    if not hub.startswith("https://"):
        hub = "https://www.teamagents.top"   # 已下线的旧 IP 地址统一迁到公网站点
    token = str(cfg.get("token") or "")
    info = json.loads(_get(hub + "/client/release", token, 20))
    want = str(info.get("sha256") or "").lower()
    if not info.get("available") or len(want) != 64:
        raise RuntimeError("服务端暂未发布单文件客户端")
    exe = os.path.join(_HERE, "TeamAgent.exe")
    if st.get("sha256") != want or not os.path.isfile(exe):
        _log("downloading TeamAgent.exe " + str(info.get("display") or info.get("version")))
        data = _get(hub + (info.get("download_url") or "/download/teamagent/windows"), token, 300)
        if len(data) < 65536 or data[:2] != b"MZ":
            raise RuntimeError("下载的可执行文件格式无效")
        if hashlib.sha256(data).hexdigest() != want:
            raise RuntimeError("SHA-256 校验失败")
        tmp = exe + ".new"
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, exe)
        _save_state(sha256=want, path=exe, migrated_at=time.time(), failed_at=0)
        _desktop_shortcut(exe)
    subprocess.Popen([exe], cwd=_HERE, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True, creationflags=0x00000008 | 0x00000200)
    _log("launched " + exe)
    return exe


def _fallback():
    bak = os.path.join(_HERE, "teamctl.py.bak")
    with open(bak, encoding="utf-8-sig") as fh:
        code = compile(fh.read(), os.path.join(_HERE, "teamctl.py"), "exec")
    exec(code, globals())


if os.environ.get("TEAMAGENT_BRIDGE_DISABLE") != "1":
    try:
        _migrate()
        os._exit(0)
    except Exception as _e:  # noqa: BLE001
        _log("migration failed: %s: %s" % (type(_e).__name__, _e))
        _save_state(failed_at=time.time(), error=str(_e)[:300])
        _fallback()
else:
    _fallback()
