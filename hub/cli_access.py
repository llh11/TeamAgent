"""命令行接入：浏览器确认登录、teamctl 下载与安装脚本、接入指南页。

登录流程：命令行申请一对代码 → 用户在已登录的网页核对代码并确认 → 命令行取走凭据。
设备代码只有命令行持有，库里只存摘要；凭据取走一次即作废，10 分钟过期。
"""
import hashlib

import os
import re
import secrets
import time

import accounts
import store
from auth import fail, member_required, ok
from flask import Blueprint, Response, g, request, send_from_directory

bp = Blueprint("cli_access", __name__)
HERE = os.path.dirname(os.path.abspath(__file__))
TTL = 600
ALPHABET = "BCDFGHJKLMNPQRSTVWXZ23456789"   # 去掉易混字符
FILES = {"pyz": ("teamctl.pyz", "application/octet-stream"), "windows": ("teamctl.exe", "application/octet-stream")}
_cache = {}


@bp.post("/api/cli/login/start")
def login_start():
    if accounts.limited("cli_login", 30):
        return fail("请求过于频繁，请稍后再试", 429)
    d = request.get_json(silent=True) or {}
    device, raw = secrets.token_urlsafe(32), "".join(secrets.choice(ALPHABET) for _ in range(8))
    now = time.time()
    with accounts.registry(True) as c:
        c.execute("DELETE FROM cli_logins WHERE expires<?", (now,))
        c.execute("INSERT INTO cli_logins(device,user_code,host,expires,team,member) VALUES(?,?,?,?,?,?)",
                  (accounts.digest(device), raw, str(d.get("host") or "未知设备")[:60], now + TTL, None, None))
    from app import _public_hub_url
    code = raw[:4] + "-" + raw[4:]
    return ok(device=device, user_code=code, url=f"{_public_hub_url().rstrip('/')}/app#cli={code}", expires_in=TTL)


def _code(value):
    raw = str(value or "").replace("-", "").strip().upper()
    return raw if re.fullmatch(f"[{ALPHABET}]{{8}}", raw) else ""


@bp.post("/api/cli/login/info")
@member_required(mcp=False)
def login_info():
    if accounts.limited("cli_login_code", 30):
        return fail("尝试次数过多，请稍后再试", 429)
    with accounts.registry() as c:
        r = c.execute("SELECT host,member FROM cli_logins WHERE user_code=? AND expires>?", (_code((request.get_json(silent=True) or {}).get("code")), time.time())).fetchone()
    if not r or r["member"]:
        return fail("登录代码无效或已过期，请在终端重新运行 teamctl login", 404)
    return ok(host=r["host"])


@bp.post("/api/cli/login/approve")
@member_required(mcp=False)
def login_approve():
    if accounts.limited("cli_login_code", 30):
        return fail("尝试次数过多，请稍后再试", 429)
    d = request.get_json(silent=True) or {}
    with accounts.registry(True) as c:
        n = c.execute("UPDATE cli_logins SET team=?,member=? WHERE user_code=? AND expires>? AND member IS NULL",
                      (store.team_id(), g.me["id"], _code(d.get("code")), time.time())).rowcount
        host = c.execute("SELECT host FROM cli_logins WHERE user_code=?", (_code(d.get("code")),)).fetchone() if n == 1 else None
    if n != 1:
        return fail("登录代码无效或已过期，请在终端重新运行 teamctl login", 404)
    store.event(g.me["id"], "member", f"在 {host['host']} 登录了命令行")
    return ok()


@bp.post("/api/cli/login/poll")
def login_poll():
    d = request.get_json(silent=True) or {}
    key = accounts.digest(str(d.get("device") or "")[:200])
    with accounts.registry() as c:
        r = c.execute("SELECT team,member,expires FROM cli_logins WHERE device=?", (key,)).fetchone()
    if not r or r["expires"] < time.time():
        return fail("登录已过期，请重新运行 teamctl login", 410)
    if not r["member"]:
        return ok(pending=True)
    with accounts.registry(True) as c:
        if c.execute("DELETE FROM cli_logins WHERE device=?", (key,)).rowcount != 1:
            return fail("登录凭据已被取走", 410)
    if r["team"] != "legacy" and not accounts.team_alive(r["team"]):
        return fail("团队已不存在", 410)
    with store.team_scope(r["team"]):
        m = store.row("SELECT * FROM members WHERE id=? AND role IN ('admin','member')", (r["member"],))
        if not m:
            return fail("成员账号已停用", 403)
        relay = store.conf()["relay_url"].rstrip("/")
    resp = ok(token=m["token"], relay_key=m["relay_key"], relay_url=relay, name=m["name"], role=m["role"])
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------- 下载 ----------------
def artifact(kind):
    name = FILES[kind][0]
    path = os.path.join(HERE, name)
    if not os.path.isfile(path):
        return None
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size)
    if key not in _cache:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(262144), b""):
                h.update(chunk)
        _cache[key] = h.hexdigest()
    return {"filename": name, "sha256": _cache[key], "size": st.st_size, "url": "/download/teamctl/" + kind}


@bp.get("/download/teamctl/info")
def teamctl_info():
    from app import _build_info
    return ok(version=_build_info().get("version") or "", **{k: artifact(k) for k in FILES if artifact(k)})


@bp.get("/download/teamctl/<kind>")
def teamctl_download(kind):
    if kind not in FILES or not artifact(kind):
        return fail("命令行程序暂未发布，请联系网站管理员", 404)
    resp = send_from_directory(HERE, FILES[kind][0], as_attachment=True, download_name=FILES[kind][0], mimetype=FILES[kind][1])
    resp.headers["Cache-Control"] = "no-cache"
    return resp


SH = r"""#!/bin/sh
# TeamAgent teamctl installer for macOS and Linux. No root needed; everything stays in ~/.teamhub/bin.
set -eu
HUB="@HUB@"
BIN="$HOME/.teamhub/bin"
PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then PY="$(command -v "$c")"; break; fi
done
if [ -z "$PY" ]; then
  echo "需要 Python 3.9 或更新版本。macOS 可运行 xcode-select --install，Linux 请用系统包管理器安装 python3。" >&2
  exit 1
fi
mkdir -p "$BIN"
TMP="$BIN/.teamctl.pyz.tmp"
curl -fsSL "$HUB/download/teamctl/pyz" -o "$TMP"
"$PY" - "$TMP" "@SHA@" <<'PYEOF'
import hashlib, sys
if hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest() != sys.argv[2]:
    sys.exit("下载内容校验失败，请重试")
PYEOF
mv "$TMP" "$BIN/teamctl.pyz"
printf '#!/bin/sh\nexec "%s" "%s/teamctl.pyz" "$@"\n' "$PY" "$BIN" > "$BIN/teamctl"
chmod 755 "$BIN/teamctl" "$BIN/teamctl.pyz"
case ":$PATH:" in
  *":$BIN:"*) ;;
  *)
    LINE='export PATH="$HOME/.teamhub/bin:$PATH"'
    for rc in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.profile"; do
      if [ -f "$rc" ] || { [ "$rc" = "$HOME/.zshrc" ] && [ "$(uname)" = "Darwin" ]; }; then
        grep -qsF '.teamhub/bin' "$rc" || printf '\n# TeamAgent\n%s\n' "$LINE" >> "$rc"
      fi
    done
    echo "已加入 PATH，重新打开终端后可直接输入 teamctl。" ;;
esac
"$BIN/teamctl" --version
echo "安装完成。下一步："
echo "  $BIN/teamctl login    在浏览器里确认登录"
echo "  $BIN/teamctl setup    让本机的编码 Agent 学会协作规范"
"""

# 纯 ASCII：Windows PowerShell 5.1 读取其他文字会乱码
PS = r"""$ErrorActionPreference = "Stop"
$Hub = "@HUB@"
$bin = Join-Path $env:USERPROFILE ".teamhub\bin"
New-Item -ItemType Directory -Force $bin | Out-Null
$tmp = Join-Path $bin "teamctl.new"
Invoke-WebRequest -UseBasicParsing "$Hub/download/teamctl/windows" -OutFile $tmp
if ((Get-FileHash $tmp -Algorithm SHA256).Hash.ToLower() -ne "@SHA@") { Remove-Item $tmp; throw "Checksum mismatch, please retry" }
Move-Item -Force $tmp (Join-Path $bin "teamctl.exe")
$p = [Environment]::GetEnvironmentVariable("Path", "User")
if (($p -split ";") -notcontains $bin) { [Environment]::SetEnvironmentVariable("Path", (@($p, $bin) | Where-Object { $_ }) -join ";", "User") }
if (($env:Path -split ";") -notcontains $bin) { $env:Path += ";$bin" }
teamctl --version
Write-Host "Done. Next: teamctl login, then teamctl setup"
"""


def _script(template, kind):
    from app import SAFE, _public_hub_url
    a, hub = artifact(kind), _public_hub_url().rstrip("/")
    if not a or not SAFE.match(hub):
        return None
    return template.replace("@HUB@", hub).replace("@SHA@", a["sha256"])


@bp.get("/install/teamctl.sh")
def install_sh():
    s = _script(SH, "pyz")
    if not s:
        return Response("echo 'teamctl is not published yet' >&2; exit 1\n", 503, mimetype="text/plain")
    return Response(s, mimetype="text/plain; charset=utf-8", headers={"Cache-Control": "no-cache"})


@bp.get("/install/teamctl.ps1")
def install_ps1():
    s = _script(PS, "windows")
    if not s:
        return Response('throw "teamctl is not published yet"', 503, mimetype="text/plain")
    return Response(s, mimetype="text/plain; charset=utf-8", headers={"Cache-Control": "no-cache"})


@bp.get("/connect")
def connect_page():
    return send_from_directory(os.path.join(HERE, "web"), "connect.html")


def skill_body():
    """SKILL.md 去掉头部信息：这是写给 Agent 的协作规范的唯一来源，AGENTS.md 由它生成。"""
    with open(os.path.join(HERE, "skill", "teamctl", "SKILL.md"), encoding="utf-8") as fh:
        text = fh.read()
    return text.split("---", 2)[2].strip() + "\n" if text.startswith("---") else text
