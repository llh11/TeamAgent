"""协作中台 Hub: Flask(WSGI) 入口。部署在云枢上, 状态存 CLOUDPIVOT_STORAGE。"""
import gzip
import os
import re
import secrets
import threading
import time
import zipfile

from flask import Flask, Response, g, request, send_from_directory

import admin
import a2a
import accounts
import budget
import chat
import forge_eval
import forge_releases
import enterprise_access
import enterprise_sso
import git_bridge
import jobs
import member_mcp
import metrics
import planner
import repo
import recovery
import projects
import agent_exchange
import forge
import humans
import issues
import orchestration
import papers
import paper_work
import paper_quality
import paper_package
import paper_repro
import pilot
import platform_admin
import netguard
import runners
import runner_nodes
import sitestats
import commons
import object_blobs
import store
import tasks
import scheduling
import tokendance
import model_account
import legal
import features
import notify
import actions
import radar
import brief
import channels
from channels import mail
import member_rules
import daily
import orgs as org
import goals
import twin
import reports
import memory
import policy
import git_external
from auth import fail, member_required, ok, new_token
from shared.cpclient import current_site_url
from shared.object_store import ObjectUnavailable

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=None)
app.json.ensure_ascii = False
# 请求体总上限: 资料库一次最多 4 个 50 MB 文件; 代码提交单文件 2 MB。超过直接 413, 不读进内存。
app.config["MAX_CONTENT_LENGTH"] = 256 * 1024 * 1024
metrics.install(app)
app.register_blueprint(metrics.bp)
accounts.install(app)
enterprise_sso.install(app)
app.register_blueprint(enterprise_sso.bp)
app.register_blueprint(enterprise_access.bp)
app.register_blueprint(forge_releases.bp)
sitestats.install(app)
projects.install(app)
features.install(app)  # 团队和项目确定之后再按功能开关拦截低频模块的路由
recovery.install(app)
for m in (tasks, repo, budget, planner, jobs, admin, chat, accounts, agent_exchange, projects, forge, forge_eval, commons, humans, issues, orchestration, papers, paper_work, paper_quality, paper_package, paper_repro, pilot, platform_admin, sitestats, scheduling, member_mcp, git_bridge, a2a, runners, runner_nodes, tokendance, model_account, legal, features, notify, actions, radar, brief, channels, mail, member_rules, daily, org, goals, twin, reports, memory, policy, git_external):
    app.register_blueprint(m.bp)


@app.errorhandler(ObjectUnavailable)
def object_unavailable(error):
    app.logger.warning("Object storage operation failed: %s", error)
    return fail("成果对象暂不可用，请检查对象存储与 SHA-256 后重试", 503, reason_code="object_unavailable")


LEGACY_IP_HOSTS = frozenset({"199.7.140.112", "199.7.140.33"})
PRIMARY_DOMAIN = "https://www.teamagents.top"
ALT_DOMAIN = "https://teamworkagent.top"
_LEGACY_REDIRECT_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="3;url={target}">
<title>地址已迁移 · TeamAgent</title>
<style>body{{font-family:system-ui,-apple-system,sans-serif;background:#f4f6f9;color:#18304f;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:20px}}
.card{{background:#fff;border:1px solid #d7e0ec;border-radius:10px;max-width:480px;width:100%;padding:28px;box-sizing:border-box}}
h1{{margin:0 0 10px;font-size:20px}}p{{margin:0 0 18px;line-height:1.6;color:#4a5d75;font-size:14px}}
.links{{display:flex;gap:10px;flex-wrap:wrap}}a{{display:inline-block;padding:10px 16px;border-radius:6px;text-decoration:none;font-size:14px;font-weight:600}}
.pri{{background:#18304f;color:#fff}}.sec{{background:#eef3fa;color:#18304f;border:1px solid #cfd9e8}}</style>
</head><body><div class="card"><h1>旧服务地址已停止维护</h1>
<p>当前访问的旧 IP 地址已退役，3 秒后将自动跳转到 TeamAgent 正式域名。请更新您的书签与本地客户端配置：</p>
<div class="links"><a class="pri" href="{target}">前往 teamagents.top</a><a class="sec" href="{alt}">前往 teamworkagent.top</a></div>
</div></body></html>"""


@app.before_request
def _redirect_legacy_ip_hosts():
    host = (request.host or "").split(":", 1)[0].strip().lower()
    if host not in LEGACY_IP_HOSTS or request.path == "/health":
        return None
    suffix = request.full_path.rstrip("?") if request.query_string else request.path
    target = PRIMARY_DOMAIN + suffix
    alt = ALT_DOMAIN + suffix
    accept = (request.headers.get("Accept") or "").lower()
    if request.path.startswith("/api/") or ("text/html" not in accept and request.path not in ("/", "/app", "/platform")):
        resp, code = fail(
            f"旧地址 ({host}) 已停止维护，请改用 {PRIMARY_DOMAIN} 或 {ALT_DOMAIN}",
            410,
            redirect_urls=[target, alt],
        )
        resp.headers["Location"] = target
        return resp, code
    html = _LEGACY_REDIRECT_HTML.format(target=target, alt=alt)
    return Response(html, status=301, mimetype="text/html; charset=utf-8", headers={"Location": target})


DEV_DOMAIN = "https://dev.teamagents.top"
RESEARCH_DOMAIN = "https://research.teamagents.top"
_SURFACES = {
    "dev": {
        "surface": "dev",
        "brand": "TeamAgent Dev",
        "title": "TeamAgent Dev · 研发协作版",
        "tagline": "多智能体并行开发、外部 Git 记录、站内验收与前提约定",
        "default_project_kind": "dev",
        "focus": ["git_bridge", "worktrees", "contracts", "ci_review", "runners", "mcp_a2a"],
    },
    "research": {
        "surface": "research",
        "brand": "TeamAgent Research",
        "title": "TeamAgent Research · 科研协作版",
        "tagline": "文献检索、引用核验、实验溯源与论文复现材料导出",
        "default_project_kind": "research",
        "focus": ["papers", "citations", "provenance", "repro_bundle", "forge_skills"],
    },
    "unified": {
        "surface": "unified",
        "brand": "TeamAgent",
        "title": "TeamAgent · 多智能体人机协作中台",
        "tagline": "统一底座，覆盖软件研发与科研协作全流程",
        "default_project_kind": "dev",
        "focus": ["dev", "research", "mcp_a2a", "runners", "forge_skills"],
    },
}


def _detect_surface(host=None):
    override = (request.args.get("surface") or "").strip().lower() if host is None else ""
    if override in ("dev", "research", "unified"):
        return override
    h = ((host if host is not None else request.host) or "").split(":", 1)[0].strip().lower()
    if h.startswith("dev."):
        return "dev"
    if h.startswith("research."):
        return "research"
    return "unified"


@app.get("/api/surface")
def api_surface():
    """Direction 5: Product dual-line surface descriptor (www / dev / research)."""
    key = _detect_surface()
    return ok(**_SURFACES[key], domains={"unified": PRIMARY_DOMAIN, "dev": DEV_DOMAIN, "research": RESEARCH_DOMAIN})


@app.get("/health")
def health():
    try:
        store.row('SELECT 1')
    except (store.sqlite3.Error, OSError, KeyError):
        return fail('数据库暂时无法连接', 503)
    return ok(ts=time.time(), database='mysql', database_name=store.mysql_backend.database_name())


@app.get("/")
def landing():
    surface = _detect_surface()
    page = {"dev": "landing-dev.html", "research": "landing-research.html"}.get(surface, "landing.html")
    resp = send_from_directory(os.path.join(HERE, "web"), page)
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/app")
def index():
    resp = send_from_directory(os.path.join(HERE, "web"), "index.html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/skill/teamctl/SKILL.md")
def teamctl_skill():
    """Claude Code 技能: teamctl skill 从这里安装, 网页也可直接下载。内容不含凭据, 无需登录。"""
    return send_from_directory(os.path.join(HERE, "skill", "teamctl"), "SKILL.md", mimetype="text/markdown; charset=utf-8")


@app.get("/skill/teamctl.zip")
def teamctl_skill_zip():
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(HERE, "skill", "teamctl", "SKILL.md"), "teamctl/SKILL.md")
    return Response(buf.getvalue(), mimetype="application/zip", headers={"Content-Disposition": "attachment; filename=teamctl-skill.zip"})


@app.get("/s/<path:p>")
def static_files(p):
    resp = send_from_directory(os.path.join(HERE, "web"), p)
    resp.headers["Cache-Control"] = "no-cache" if p.endswith(".html") else "public, max-age=3600, stale-while-revalidate=86400"
    return resp


_COMPRESS_TYPES = ("text/", "application/json", "application/javascript", "image/svg+xml")


_CSP_POLICY = (
    "default-src 'self'; "
    "img-src 'self' data: blob: https:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "connect-src 'self' https: http:; "
    "font-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'self'"
)


@app.after_request
def _optimize_response(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    proto = (request.headers.get("X-Forwarded-Proto") or "").split(",", 1)[0].strip().lower()
    if request.is_secure or proto == "https":
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if (resp.mimetype or "").lower() == "text/html":
        resp.headers.setdefault("Content-Security-Policy", _CSP_POLICY)
        resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        resp.headers.setdefault("X-TeamAgent-Surface", _detect_surface())
    if (resp.direct_passthrough or resp.status_code < 200 or resp.status_code >= 300
            or "Content-Encoding" in resp.headers or "gzip" not in (request.headers.get("Accept-Encoding") or "").lower()):
        return resp
    ctype = (resp.mimetype or "").lower()
    if not any(ctype.startswith(t) for t in _COMPRESS_TYPES):
        return resp
    data = resp.get_data()
    if len(data) < 1024:
        return resp
    compressed = gzip.compress(data, compresslevel=5)
    if len(compressed) < len(data):
        resp.set_data(compressed)
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Content-Length"] = str(len(compressed))
        vary = resp.headers.get("Vary", "")
        if "Accept-Encoding" not in vary:
            resp.headers["Vary"] = (vary + ", Accept-Encoding").lstrip(", ")
    return resp


@app.get("/manual")
def manual():
    return send_from_directory(HERE, "AGENTS.md", mimetype="text/markdown; charset=utf-8")


@app.get("/client.zip")
def client_zip():
    p = os.path.join(HERE, "client_dist.zip")
    return send_from_directory(HERE, "client_dist.zip") if os.path.exists(p) else fail("未打包客户端", 404)


_WIN_LAUNCHER_BAT = (
    "@echo off\r\n"
    "chcp 65001 >nul\r\n"
    "setlocal\r\n"
    "set PYTHONUTF8=1\r\n"
    "set PYTHONIOENCODING=utf-8\r\n"
    "set \"APP_DIR=%~dp0\"\r\n"
    "where py >nul 2>nul && (py -3 \"%APP_DIR%teamagent.py\" %* & exit /b %errorlevel%)\r\n"
    "where python >nul 2>nul && (python \"%APP_DIR%teamagent.py\" %* & exit /b %errorlevel%)\r\n"
    "echo Python 3.10+ is required to run TeamAgent Studio.\r\n"
    "pause\r\n"
)


_WIN_PORTABLE_README = (
    "TeamAgent Windows Portable Bundle (Lightweight Script Edition)\r\n"
    "==============================================================\r\n"
    "Source: generated from Hub client_dist.zip / client/ directory.\r\n"
    "Requirement: Python 3.10+ installed on Windows (py -3 or python in PATH).\r\n"
    "If you need a self-contained offline package with embedded Python, build it via\r\n"
    "deploy/build_portable_client.py and place TeamAgent-Windows-x64.zip in hub/.\r\n"
)

_WIN_ZIP_LOCK = threading.Lock()


def _atomic_build_windows_zip(cached, writer_fn):
    """Build Windows portable zip via unique atomic temp file + os.replace to prevent concurrent race conditions."""
    import tempfile
    import zipfile
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=os.path.dirname(cached),
            prefix=".TeamAgent-Windows-x64-",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_path = tf.name
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as dst:
            writer_fn(dst)
            dst.writestr("TeamAgent/TeamAgent.bat", _WIN_LAUNCHER_BAT.encode("utf-8"))
            dst.writestr("TeamAgent/启动 TeamAgent.bat", _WIN_LAUNCHER_BAT.encode("utf-8"))
            dst.writestr("TeamAgent/PORTABLE-README.txt", _WIN_PORTABLE_README.encode("utf-8"))
        os.replace(tmp_path, cached)
        tmp_path = None
        return cached
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _ensure_windows_zip():
    """Return (path, source) for TeamAgent-Windows-x64.zip, building atomically if needed."""
    prebuilt = os.path.join(HERE, "TeamAgent-Windows-x64.zip")
    if os.path.isfile(prebuilt):
        return prebuilt, "prebuilt"
    dist = os.path.join(HERE, "client_dist.zip")
    client_dir = os.path.normpath(os.path.join(HERE, "..", "client"))
    cached = os.path.join(store.STORAGE, "TeamAgent-Windows-x64.zip")
    os.makedirs(store.STORAGE, exist_ok=True)
    import zipfile
    with _WIN_ZIP_LOCK:
        if os.path.isfile(dist):
            if os.path.isfile(cached) and os.path.getmtime(cached) >= os.path.getmtime(dist):
                return cached, "client_dist"
            def _from_dist(dst):
                with zipfile.ZipFile(dist, "r") as src:
                    for info in src.infolist():
                        dst.writestr("TeamAgent/" + info.filename.lstrip("/"), src.read(info.filename))
            return _atomic_build_windows_zip(cached, _from_dist), "client_dist"
        if os.path.isdir(client_dir):
            if os.path.isfile(cached) and os.path.getsize(cached) > 0:
                return cached, "client_dir"
            def _from_dir(dst):
                for root_d, dirs, files in os.walk(client_dir):
                    dirs[:] = [d for d in dirs if d not in ("__pycache__", "studio", "vendor", ".git")]
                    for fn in files:
                        if fn.endswith((".pyc", ".pyo")):
                            continue
                        full = os.path.join(root_d, fn)
                        rel = os.path.relpath(full, client_dir).replace("\\", "/")
                        dst.write(full, "TeamAgent/" + rel)
            return _atomic_build_windows_zip(cached, _from_dir), "client_dir"
    return None, None


@app.get("/download/teamagent/windows/info")
def teamagent_windows_info():
    """告诉下载入口会拿到哪种包：自带运行环境的离线包，或需要本机 Python 的轻量包。不触发打包。"""
    if os.path.isfile(os.path.join(HERE, "TeamAgent-Windows-x64.zip")):
        return ok(available=True, source="prebuilt", requires_python=False)
    if os.path.isfile(os.path.join(HERE, "client_dist.zip")) or os.path.isdir(os.path.join(HERE, "..", "client")):
        return ok(available=True, source="script", requires_python=True)
    return ok(available=False, source="", requires_python=False)


@app.get("/download/teamagent/windows")
def teamagent_windows():
    pkg, source = _ensure_windows_zip()
    if not pkg:
        return fail("Windows 客户端包尚未构建，请联系管理员检查部署包（缺少 client_dist.zip 或预构建便携包）", 404)
    resp = send_from_directory(os.path.dirname(pkg), os.path.basename(pkg),
                               as_attachment=True, download_name="TeamAgent-Windows-x64.zip")
    resp.headers["X-TeamAgent-Portable-Source"] = source
    if source != "prebuilt":
        resp.headers["X-TeamAgent-Portable-Requires"] = "python>=3.10"
    return resp


SAFE = re.compile(r"^[A-Za-z0-9:./_-]+$")
PS_TEMPLATE = r"""$ErrorActionPreference = "Stop"
# ASCII only on purpose (Windows PowerShell 5.1 garbles other text)
$Hub = "@HUB@"; $Token = "@TOKEN@"; $RelayKey = "@RK@"; $RelayUrl = "@RELAY@"
$Dir = Join-Path $env:USERPROFILE "teamwork"
$bin = Join-Path $env:USERPROFILE ".teamhub\bin"
New-Item -ItemType Directory -Force $bin, $Dir | Out-Null

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command py -ErrorAction SilentlyContinue }
if (-not $py) {
  # no Python: try to install it silently with winget (Windows 10 1809+/11), then look again
  $wg = Get-Command winget -ErrorAction SilentlyContinue
  if ($wg) {
    Write-Host "Python not found. Installing Python 3.12 with winget (about a minute) ..."
    & winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Null
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
    $py = Get-Command python -ErrorAction SilentlyContinue
    if (-not $py) { $py = Get-Command py -ErrorAction SilentlyContinue }
  }
}
if (-not $py) { throw "Python 3.10+ is required. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run the installer again." }
$pyexe = $py.Source; $pyargs = @()
if ($py.Name -like "py.*") { $pyargs = @("-3") }
& $pyexe @pyargs -m pip install --disable-pip-version-check --user "pywebview==6.2.1"
if ($LASTEXITCODE -ne 0) { throw "Desktop runtime installation failed; rerun this installer." }

# stop an older daemon first so the new teamctl.py is picked up
Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*teamctl.py*daemon*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Remove-Item (Join-Path $env:USERPROFILE ".teamhub\daemon.pid") -ErrorAction SilentlyContinue
Invoke-WebRequest -UseBasicParsing "$Hub/teamctl.py" -OutFile (Join-Path $bin "teamctl.py")
$cmdLine = '@echo off' + "`r`n" + '"' + $pyexe + '" ' + ($pyargs -join ' ') + ' "%~dp0teamctl.py" %*'
Set-Content -Path (Join-Path $bin "teamctl.cmd") -Encoding ASCII -Value $cmdLine
Invoke-WebRequest -UseBasicParsing "$Hub/teamagent.py" -OutFile (Join-Path $bin "teamagent.py")
$agLine = '@echo off' + "`r`n" + '"' + $pyexe + '" ' + ($pyargs -join ' ') + ' "%~dp0teamagent.py" %*'
Set-Content -Path (Join-Path $bin "teamagent.cmd") -Encoding ASCII -Value $agLine
# desktop shortcut: double-click to open the auto-run window (pythonw = no console)
try {
  # pythonw / pyw = same interpreter without a console window (py launcher -> pyw.exe)
  $pyw = $pyexe -replace 'python\.exe$', 'pythonw.exe' -replace 'py\.exe$', 'pyw.exe'
  if (-not (Test-Path $pyw)) { $pyw = $pyexe }
  $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "TeamAgent.lnk"))
  $lnk.TargetPath = $pyw
  $lnk.Arguments = ($pyargs -join ' ') + ' "' + (Join-Path $bin "teamagent.py") + '"'
  $lnk.WorkingDirectory = $Dir
  $lnk.IconLocation = (Join-Path $bin "teamagent.ico") + ",0"
  $lnk.Save()
} catch { Write-Warning "Could not create desktop shortcut; run 'teamagent' in a terminal instead." }

$p = [Environment]::GetEnvironmentVariable("Path", "User")
if ($p -notlike "*$bin*") { [Environment]::SetEnvironmentVariable("Path", "$p;$bin", "User") }
[Environment]::SetEnvironmentVariable("OPENAI_BASE_URL", "$RelayUrl/v1", "User")
[Environment]::SetEnvironmentVariable("OPENAI_API_KEY", $RelayKey, "User")

& $pyexe @pyargs (Join-Path $bin "teamctl.py") login --hub $Hub --token $Token --dir $Dir
if ($LASTEXITCODE -ne 0) { throw "login failed" }
& $pyexe @pyargs (Join-Path $bin "teamctl.py") update
if ($LASTEXITCODE -ne 0) { throw "client design component update failed" }
& $pyexe @pyargs (Join-Path $bin "teamctl.py") design-setup
& $pyexe @pyargs (Join-Path $bin "teamctl.py") skill
# background daemon: heartbeat every 30s so the dashboard can show this machine online
$vbs = Join-Path $bin "daemon.vbs"
$run = '"' + $pyexe + '" ' + ($pyargs -join ' ') + ' "' + (Join-Path $bin "teamctl.py") + '" daemon'
Set-Content -Path $vbs -Encoding ASCII -Value ('CreateObject("Wscript.Shell").Run "' + $run.Replace('"', '""') + '", 0, False')
try {
  $startup = [Environment]::GetFolderPath("Startup")
  Copy-Item $vbs (Join-Path $startup "teamhub-daemon.vbs") -Force
} catch { Write-Warning "Could not add autostart; run 'teamctl daemon' manually after reboot." }
Start-Process wscript.exe -ArgumentList ('"' + $vbs + '"') -WindowStyle Hidden
try {
  Invoke-WebRequest -UseBasicParsing "$Hub/manual" -OutFile (Join-Path $Dir "AGENTS.md")
  Copy-Item (Join-Path $Dir "AGENTS.md") (Join-Path $Dir "CLAUDE.md") -Force
} catch { Write-Warning "Could not download AGENTS.md; open $Hub/manual in a browser." }
Write-Host ""
Write-Host "Done. Open a NEW terminal and cd into: $Dir"
Write-Host "Then double-click the TeamAgent icon on your desktop, enter your model API key once, and click Start."
Write-Host "It claims tasks, writes code, pushes and completes them automatically."
"""


def _client_file(name):
    p = os.path.join(HERE, "client_dist.zip")
    if not os.path.exists(p):
        return None
    with zipfile.ZipFile(p) as z:
        return z.read(name) if name in z.namelist() else None


@app.get("/teamctl.py")
def teamctl_py():
    d = _client_file("teamctl.py")
    return Response(d, mimetype="text/plain; charset=utf-8") if d else fail("未打包客户端", 404)


_TEAMAGENT_PKG_FILES = (
    "teamagent_pkg/__init__.py",
    "teamagent_pkg/config.py",
    "teamagent_pkg/llm_client.py",
    "teamagent_pkg/protocol.py",
    "teamagent_pkg/sandbox.py",
    "teamagent_pkg/sandbox_docker.py",
    "teamagent_pkg/context.py",
    "teamagent_pkg/agent_tools.py",
    "teamagent_pkg/agent_work.py",
    "teamagent_pkg/agent_runtime.py",
)
_MANIFEST_FILES = ("teamagent.ico", "forge_engine.py", "forge_runtime.py", "agent_skills.py", "agent_design.py",
                   "frontend-design.skill.zip", "agent_knowledge.py", "design-library.zip",
                   "agent_memory.py", "agent_local.py", "agent_browser.py", "agent_studio.py",
                   "agent-studio.ui.zip", "THIRD_PARTY_NOTICES.md", "teamctl.py", "teamagent.py",
                   *_TEAMAGENT_PKG_FILES)
_manifest_cache = {"sig": None, "version": None, "files": None}


@app.get("/client/manifest")
def client_manifest():
    """本地端自动更新用: 返回客户端文件的 sha256。无需登录(文件本身也是公开下载的)。"""
    import hashlib
    p = os.path.join(HERE, "client_dist.zip")
    sig = None
    if os.path.exists(p):
        st = os.stat(p)
        sig = (st.st_mtime_ns, st.st_size)
    if _manifest_cache["sig"] == sig and _manifest_cache["files"] is not None:
        ver, files = _manifest_cache["version"], _manifest_cache["files"]
    else:
        files = {}
        if sig is not None:
            with zipfile.ZipFile(p) as z:
                names = set(z.namelist())
                for n in _MANIFEST_FILES:
                    if n in names:
                        d = z.read(n)
                        if d:
                            files[n] = hashlib.sha256(d).hexdigest()
        ver = hashlib.sha256("".join(f"{k}{v}" for k, v in sorted(files.items())).encode()).hexdigest()[:12]
        _manifest_cache.update(sig=sig, version=ver, files=files)
    resp = ok(version=ver, files=files)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/teamagent.py")
def teamagent_py():
    d = _client_file("teamagent.py")
    return Response(d, mimetype="text/plain; charset=utf-8") if d else fail("未打包客户端", 404)


@app.get('/teamagent_pkg/<path:subpath>')
def teamagent_pkg_asset(subpath):
    name = 'teamagent_pkg/' + subpath.strip('/')
    if name not in _TEAMAGENT_PKG_FILES:
        return fail('未找到客户端子模块', 404)
    data = _client_file(name)
    return Response(data, mimetype='text/plain; charset=utf-8') if data else fail('未打包客户端', 404)


@app.get('/teamagent.ico')
@app.get('/agent_knowledge.py')
@app.get('/design-library.zip')
@app.get('/agent_memory.py')
@app.get('/forge_engine.py')
@app.get('/forge_runtime.py')
@app.get('/agent_skills.py')
@app.get('/agent_local.py')
@app.get('/agent_browser.py')
@app.get('/agent_studio.py')
@app.get('/agent-studio.ui.zip')
@app.get('/THIRD_PARTY_NOTICES.md')
@app.get('/agent_design.py')
@app.get('/frontend-design.skill.zip')
def design_client_asset():
    name = request.path.rsplit('/', 1)[-1]
    data = _client_file(name)
    return Response(data, mimetype='image/x-icon' if name.endswith('.ico') else 'application/zip' if name.endswith('.zip') else 'text/plain; charset=utf-8') if data else fail('未打包设计组件', 404)


def _public_hub_url():
    """优先使用服务端配置的公网地址，避免 Host 头注入劫持安装脚本。"""
    configured = (os.environ.get("HUB_PUBLIC_URL") or store.conf().get("hub_url") or "").strip()
    if configured:
        return current_site_url(configured).rstrip("/")
    from urllib.parse import urlsplit
    raw = current_site_url(request.host_url).rstrip("/")
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        return ""
    # 只允许合法主机名/IP 与可选端口
    if not re.fullmatch(r"[A-Za-z0-9.-]+(?::\d{1,5})?", parts.netloc):
        return ""
    return f"{parts.scheme}://{parts.netloc}"


_INSTALL_CODE_TTL = 600


def _issue_install_code(member_token, team):
    now = time.time()
    code = "ic_" + secrets.token_hex(16)
    with store.team_scope("legacy"):
        with store.tx() as db:
            db.execute("DELETE FROM install_codes WHERE expires_at <= ?", (now,))
            db.execute(
                "INSERT INTO install_codes(code, member_token, team, expires_at) VALUES(?,?,?,?)",
                (code, member_token, team, now + _INSTALL_CODE_TTL),
            )
    return code


def _consume_install_code(code):
    now = time.time()
    with store.team_scope("legacy"):
        with store.tx() as db:
            row = db.execute(
                "SELECT member_token, team, expires_at FROM install_codes WHERE code=?",
                (code,),
            ).fetchone()
            if not row:
                return None
            db.execute("DELETE FROM install_codes WHERE code=?", (code,))
            if row["expires_at"] <= now:
                return None
            return {"token": row["member_token"], "team": row["team"], "exp": row["expires_at"]}


@app.post("/api/me/install-code")
@member_required(mcp=False)
def create_install_code():
    """签发 10 分钟有效的一次性安装码，避免长期成员令牌出现在安装脚本 URL 与日志中。"""
    code = _issue_install_code(g.me["token"], store.team_id())
    return ok(code=code, expires_in=_INSTALL_CODE_TTL)


@app.post("/api/install-code/exchange")
def exchange_install_code():
    """使用一次性短时效安装码换取本地受限凭据（仅单次有效，用后即焚）。"""
    d = request.get_json(silent=True) or {}
    code = str(d.get("code") or "").strip()
    if not code:
        return fail("请提供一次性安装码", 400)
    entry = _consume_install_code(code)
    if not entry:
        return fail("一次性安装码无效或已过期，请重新生成安装脚本", 403)
    with store.team_scope(entry["team"]):
        m = store.row("SELECT * FROM members WHERE token=? AND role IN ('admin','member')", (entry["token"],))
        if not m:
            return fail("成员账号无效或已停用", 403)
        relay = store.conf()["relay_url"].rstrip("/")
    resp = ok(
        token=m["token"],
        relay_key=m["relay_key"],
        relay_url=relay,
        name=m["name"],
        role=m["role"],
    )
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def _member_by_installer_auth():
    code = request.args.get("code", "").strip()
    if code:
        entry = _consume_install_code(code)
        if not entry:
            return None, None
        with store.team_scope(entry["team"]):
            m = store.row("SELECT * FROM members WHERE token=? AND role IN ('admin','member')", (entry["token"],))
            return m, entry["team"]
    m = store.row("SELECT * FROM members WHERE token=? AND role IN ('admin','member')", (request.args.get("t", ""),))
    return m, store.team_id()


@app.get("/install.ps1")
def install_ps1():
    """一行命令安装: 推荐使用一次性安装码 ?code=ic_...，向后兼容 ?t=令牌。"""
    m, tid = _member_by_installer_auth()
    if not m:
        return Response('throw "invalid token or expired install code"', status=403, mimetype="text/plain")
    with store.team_scope(tid):
        hub, relay = _public_hub_url(), store.conf()["relay_url"].rstrip("/")
    if not all(SAFE.match(v) for v in (hub, relay, m["token"], m["relay_key"])):
        return Response('throw "hub is not fully configured yet (relay_url missing)"', status=500, mimetype="text/plain")
    s = PS_TEMPLATE.replace("@HUB@", hub).replace("@TOKEN@", m["token"]).replace("@RK@", m["relay_key"]).replace("@RELAY@", relay)
    return Response(s, mimetype="text/plain; charset=utf-8",
                    headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


# ---------- 一键安装包: Windows 下载 .bat 双击即用, macOS/Linux 下载 .sh 运行 ----------
# .bat 只做一件事: 用 PowerShell 取回本人专属的 install.ps1 并执行。令牌写在文件里, 所以文件名固定、内容按人生成。
# 全部 ASCII + CRLF: cmd 对非 ASCII 和 LF 换行都不稳。
BAT_TEMPLATE = """@echo off\r
setlocal\r
title TeamAgent Setup\r
echo ================================================\r
echo  TeamAgent setup for @NAME@\r
echo  Hub: @HUB@\r
echo ================================================\r
echo.\r
where powershell >nul 2>nul\r
if errorlevel 1 (\r
  echo PowerShell was not found. Please use Windows 10 or later.\r
  pause\r
  exit /b 1\r
)\r
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; try { irm '@HUB@/install.ps1?code=@CODE@' | iex } catch { Write-Host ('Setup failed: ' + $_.Exception.Message) -ForegroundColor Red; exit 1 }"\r
if errorlevel 1 (\r
  echo.\r
  echo Setup did not finish. Check your network and try again.\r
  pause\r
  exit /b 1\r
)\r
echo.\r
echo Setup finished. Double-click the TeamAgent icon on your desktop.\r
pause\r
"""

SH_TEMPLATE = r"""#!/usr/bin/env bash
# TeamAgent setup for @NAME@ (macOS / Linux)
set -e
HUB='@HUB@'; CODE='@CODE@'
BIN="$HOME/.teamhub/bin"; DIR="$HOME/teamwork"
mkdir -p "$BIN" "$DIR"
chmod 700 "$HOME/.teamhub" 2>/dev/null || true
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then echo "Python 3.10+ not found. Install it first (macOS: brew install python; Debian/Ubuntu: sudo apt install python3 python3-tk)."; exit 1; fi
fetch() { if command -v curl >/dev/null 2>&1; then curl -fsSL "$1" -o "$2"; else wget -q "$1" -O "$2"; fi; }
fetch "$HUB/teamctl.py" "$BIN/teamctl.py"
fetch "$HUB/teamagent.py" "$BIN/teamagent.py"
cat > "$BIN/teamctl" <<EOF
#!/usr/bin/env bash
exec "$PY" "$BIN/teamctl.py" "\$@"
EOF
cat > "$BIN/teamagent" <<EOF
#!/usr/bin/env bash
exec "$PY" "$BIN/teamagent.py" "\$@"
EOF
chmod +x "$BIN/teamctl" "$BIN/teamagent"
case ":$PATH:" in *":$BIN:"*) ;; *) for rc in "$HOME/.bashrc" "$HOME/.zshrc"; do [ -f "$rc" ] && echo 'export PATH="'"$BIN"':$PATH"' >> "$rc"; done;; esac
"$PY" "$BIN/teamctl.py" login --hub "$HUB" --install-code "$CODE" --dir "$DIR"
"$PY" "$BIN/teamctl.py" update
"$PY" "$BIN/teamctl.py" design-setup
"$PY" "$BIN/teamctl.py" skill || true
fetch "$HUB/manual" "$DIR/AGENTS.md" || true
cp "$DIR/AGENTS.md" "$DIR/CLAUDE.md" 2>/dev/null || true
nohup "$PY" "$BIN/teamctl.py" daemon >/dev/null 2>&1 &
echo
echo "Done. Credentials stored with 0600 permissions in $HOME/.teamhub/config.json"
echo "Start the auto-run window with:  $BIN/teamagent"
"""


def _install_ctx(member):
    hub, relay = _public_hub_url(), store.conf()["relay_url"].rstrip("/")
    name = "".join(ch for ch in member["name"] if ch.isascii() and (ch.isalnum() or ch in " _-")).strip() or "member"
    vals = (hub, relay, member["token"], member["relay_key"])
    if not all(SAFE.match(v) for v in vals):
        return None
    return {"@HUB@": hub, "@RELAY@": relay, "@TOKEN@": member["token"], "@RK@": member["relay_key"], "@NAME@": name}


def _render(tpl, ctx):
    for k, v in ctx.items():
        tpl = tpl.replace(k, v)
    return tpl


def _installer_response(member, os_kind):
    ctx = _install_ctx(member)
    if ctx is None:
        return fail("hub 还没配置完整(缺少 relay_url), 请联系管理员", 500)
    code = _issue_install_code(member["token"], store.team_id())
    if os_kind == "unix":
        unix_ctx = {"@HUB@": ctx["@HUB@"], "@NAME@": ctx["@NAME@"], "@CODE@": code}
        body, fname, mime = _render(SH_TEMPLATE, unix_ctx).replace("\r\n", "\n"), "teamagent-setup.sh", "text/x-shellscript"
    else:
        win_ctx = dict(ctx, **{"@CODE@": code})
        body, fname, mime = _render(BAT_TEMPLATE, win_ctx), "TeamAgent-Setup.bat", "application/octet-stream"
    return Response(body.encode("ascii", "replace"), mimetype=mime,
                    headers={"Content-Disposition": f'attachment; filename="{fname}"', "Cache-Control": "no-store"})


@app.get("/api/me/installer")
@member_required(mcp=False)
def me_installer():
    return _installer_response(g.me, "unix" if request.args.get("os") == "unix" else "win")


def _member_by_token_arg():
    return _member_by_installer_auth()


@app.get("/install.bat")
def install_bat():
    m, tid = _member_by_token_arg()
    if not m:
        return Response("invalid token or expired install code", status=403, mimetype="text/plain")
    with store.team_scope(tid):
        resp = _installer_response(m, "win")
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


@app.get("/install.sh")
def install_sh():
    m, tid = _member_by_token_arg()
    if not m:
        return Response("echo invalid token or expired install code; exit 1\n", status=403, mimetype="text/plain")
    with store.team_scope(tid):
        ctx = _install_ctx(m)
        if ctx is None:
            return Response("echo hub is not fully configured yet; exit 1\n", status=500, mimetype="text/plain")
        code = _issue_install_code(m["token"], tid)
    unix_ctx = {"@HUB@": ctx["@HUB@"], "@NAME@": ctx["@NAME@"], "@CODE@": code}
    return Response(_render(SH_TEMPLATE, unix_ctx).replace("\r\n", "\n"), mimetype="text/plain; charset=utf-8",
                    headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})



SETUP_KEY_MIN_LEN = 16


def _setup_key():
    env_key = (os.environ.get("TEAMAGENT_SETUP_KEY") or os.environ.get("SETUP_KEY") or "").strip()
    if env_key:
        return env_key
    for p in (os.path.join(store.STORAGE, "setup.key"), os.path.join(HERE, "setup.key")):
        if os.path.exists(p):
            val = open(p, encoding="utf-8").read().strip()
            if val:
                return val
    return None


def validate_setup_boot():
    """Fail fast before serving when HUB_STRICT_BOOT=1 and SETUP_KEY is missing or too short."""
    if os.environ.get("HUB_STRICT_BOOT", "").strip() not in ("1", "true", "yes"):
        return
    key = _setup_key()
    if not key or len(key) < SETUP_KEY_MIN_LEN:
        raise RuntimeError(
            f"[TeamAgent Hub] 启动失败：HUB_STRICT_BOOT=1 要求配置至少 {SETUP_KEY_MIN_LEN} 位的 SETUP_KEY "
            f"（或将初始化密钥写入 {os.path.join(store.STORAGE, 'setup.key')}）。"
            "请在 deploy/docker/.env 中设置 SETUP_KEY=$(openssl rand -hex 16) 后重新启动。"
        )


validate_setup_boot()


@app.post("/api/setup")
def setup():
    """首次初始化。只在尚无成员时可用, 且必须提供环境变量 SETUP_KEY（长度 >= 16）或 setup.key。"""
    import json as _json
    d = request.get_json(silent=True) or {}
    env_key = (os.environ.get("TEAMAGENT_SETUP_KEY") or os.environ.get("SETUP_KEY") or "").strip()
    if env_key and len(env_key) < SETUP_KEY_MIN_LEN:
        return fail(f"SETUP_KEY 长度不足 {SETUP_KEY_MIN_LEN} 位，请更新环境变量后重试", 500)
    key = _setup_key()
    if not key:
        return fail("未配置 SETUP_KEY 或 setup.key，请先在环境变量中设置至少 16 位随机 SETUP_KEY", 500)
    if not secrets.compare_digest(key, str(d.get("setup_key", ""))):
        return fail("setup_key 错误", 403)
    names = d.get("members") or [{"name": f"成员{i}"} for i in range(1, 5)]
    out = []
    # Allow clean Compose environment variables to seed relay_url / relay_secret if omitted in body
    seed = dict(d)
    if "relay_url" not in seed and (os.environ.get("RELAY_PUBLIC_URL") or os.environ.get("RELAY_URL")):
        seed["relay_url"] = (os.environ.get("RELAY_PUBLIC_URL") or os.environ.get("RELAY_URL")).strip().rstrip("/")
    if "relay_secret" not in seed and os.environ.get("RELAY_SECRET"):
        seed["relay_secret"] = os.environ.get("RELAY_SECRET").strip()
    with store.tx() as db:
        if db.execute("SELECT 1 x FROM members LIMIT 1").fetchone():
            return fail("已初始化过", 409)
        for k in ("project_name", "brief", "track", "relay_url", "relay_secret", "cp_key", "default_model",
                  "planner_model", "prices", "downgrade", "duration_min", "total_budget", "deploy_site"):
            if k in seed:
                db.execute("INSERT INTO config(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                           (k, _json.dumps(seed[k], ensure_ascii=False)))
        cfg = dict(store.DEFAULTS)
        for row in db.execute("SELECT key,value FROM config"):
            try:
                cfg[row["key"]] = _json.loads(row["value"])
            except Exception:
                pass
        total = cfg["total_budget"]
        pool = total * (1 - cfg["reserve_pct"] / 100.0)
        each, sys_budget = round(pool / max(len(names), 1), 2), round(total * 0.05, 2)
        for i, m in enumerate(names):
            tk, rk = new_token("tm_"), new_token("rk_")
            role = "admin" if i == 0 else "member"
            cur = db.execute("INSERT INTO members(name,role,token,relay_key,skills,budget_cny,created_at) VALUES(?,?,?,?,?,?,?)",
                             (m["name"], role, tk, rk, m.get("skills", ""), each, time.time()))
            out.append({"id": cur.lastrowid, "name": m["name"], "role": role, "token": tk, "relay_key": rk, "budget_cny": each})
        db.execute("INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES(?,?,?,?,?,?)",
                   ("云端AI", "system", new_token("sys_"), new_token("rk_"), sys_budget, time.time()))
    store.event(None, "setup", f"项目初始化: {cfg['project_name']}")
    return ok(members=out, system_budget=sys_budget)


@app.post("/api/admin/config")
@member_required(admin=True)
def config_update():
    import math
    d = request.get_json(silent=True) or {}
    allowed = {"project_name", "brief", "track", "duration_min", "deploy_site", "relay_url", "default_model",
               "planner_model", "architecture", "start_ts"}
    if d.get("relay_url"):  # hub 会主动请求这个地址: 不允许指向本机或内网
        try:
            d["relay_url"] = netguard.check(current_site_url(d["relay_url"])).rstrip("/")
        except ValueError as e:
            return fail(str(e))
    if "deploy_site" in d and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", str(d["deploy_site"])):
        return fail("部署站点名只能使用字母、数字、下划线和连字符，且以字母开头")
    if "duration_min" in d:
        try:
            dm = int(budget._money(d["duration_min"], 1e6))
            if dm < 1:
                return fail("duration_min 必须为正整数")
            d["duration_min"] = dm
        except ValueError as e:
            return fail("duration_min 无效: " + str(e))
    if "start_ts" in d:
        if d["start_ts"] is not None:
            try:
                st = float(d["start_ts"])
                if not math.isfinite(st) or st < 0:
                    return fail("start_ts 必须是非负有限时间戳")
                d["start_ts"] = st
            except (TypeError, ValueError):
                return fail("start_ts 必须是数字或 null")
    for k, v in d.items():
        if k in allowed:
            store.set_cfg(k, v)
    return ok()


@app.post("/api/admin/deadline")
@member_required(admin=True)
def set_deadline():
    """body: {deadline_ts: 秒级时间戳} 设置截止; {clear: true} 取消截止, 回到“开始计时+固定时长”。"""
    d = request.get_json(silent=True) or {}
    if d.get("clear"):
        store.set_cfg("deadline_ts", None)
        store.event(g.me["id"], "clock", "取消了截止时间")
        return ok()
    try:
        ts = float(d.get("deadline_ts"))
    except (TypeError, ValueError):
        return fail("截止时间格式不对")
    now = time.time()
    if ts <= now:
        return fail("截止时间必须晚于现在")
    if ts - now > 30 * 86400:
        return fail("截止时间不能超过 30 天")
    store.set_cfg("deadline_ts", ts)
    if not store.conf()["start_ts"]:
        store.set_cfg("start_ts", now)
    store.event(g.me["id"], "clock", "把截止时间设为 " + time.strftime("%m-%d %H:%M", time.localtime(ts)))
    return ok(deadline_ts=ts)


@app.post("/api/admin/start-clock")
@member_required(admin=True)
def start_clock():
    store.set_cfg("start_ts", time.time())
    store.event(g.me["id"], "clock", "比赛计时开始")
    return ok()


# ---------- 部署: 汇总仓库 -> 云枢站点 ----------

def do_deploy():
    import sys
    sys.path.insert(0, os.path.join(HERE, "shared"))
    from cpclient import BASES, CP, make_zip
    from deploycheck import prepare_python_package
    cfg = store.conf()
    if not cfg["cp_key"]:
        raise RuntimeError("未配置云枢 Key")
    files = {r["path"]: object_blobs.repo_content(r) for r in store.rows("SELECT path, sha, content FROM files WHERE deleted=0")}
    missing = [f for f in ("requirements.txt",) if f not in files]
    if missing:
        if not files:
            raise RuntimeError("队员还没有提交作品代码。此按钮用于发布你们做出的比赛作品，等队员用 teamctl push 提交后再点。")
        raise RuntimeError(f"作品代码还不完整，仓库根目录缺少 {', '.join(missing)}。请让负责集成的队员补上后再部署。")
    jobs.report(stage="检查作品入口与依赖")
    files, notes = prepare_python_package(files)
    version = time.strftime("%m%d.%H%M%S") + "." + secrets.token_hex(2)
    logs = list(notes)
    def deploy_log(message):
        logs.append(message)
        jobs.report(stage=message[:120], text="\n".join(logs))
    cp = CP(cfg["cp_key"], bases=[*BASES, "http://127.0.0.1"])
    okk, resp = cp.deploy_package(cfg["deploy_site"], make_zip(files), version, "python", deploy_log)
    url = cp.site_url(cfg["deploy_site"]) if okk else None
    store.event(None, "deploy", f"部署 {'成功' if okk else '失败'} v{version} {url or ''}")
    if not okk:
        message = str(resp.get("message") or "未知错误")
        if "startup check" in message:
            message = "应用启动失败，请检查入口导出、依赖和数据库初始化。" + message
        raise RuntimeError(message + "\n" + "\n".join(logs) + "\n请求编号: " + str(resp.get("request_id") or "无"))
    return {"version": version, "url": url, "log": logs}


@app.post("/api/deploy")
@member_required(admin=True, mcp=False)
def deploy():
    with store.tx() as db:
        previous = db.execute("SELECT id FROM jobs WHERE kind='deploy' AND state='running' AND created_at>? ORDER BY id DESC LIMIT 1", (time.time() - 1800,)).fetchone()
        if previous:
            return ok(job_id=previous["id"], existing=True)
        jid = db.execute("INSERT INTO jobs(kind,state,created_at) VALUES('deploy','running',?)", (time.time(),)).lastrowid
    return ok(job_id=jobs.run_existing(jid, do_deploy))


if __name__ == "__main__":
    app.run("0.0.0.0", int(os.environ.get("PORT", 8080)), threaded=True)
