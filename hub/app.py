"""协作中台 Hub: Flask(WSGI) 入口。部署在云枢上, 状态存 CLOUDPIVOT_STORAGE。"""
import gzip
import json
import os
import re
import secrets
import threading
import time
import zipfile

from flask import Flask, Response, g, jsonify, request, send_file, send_from_directory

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
import agents
import candidates
import org_metrics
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
for m in (tasks, repo, budget, planner, jobs, admin, chat, accounts, agent_exchange, projects, forge, forge_eval, commons, humans, issues, orchestration, papers, paper_work, paper_quality, paper_package, paper_repro, pilot, platform_admin, sitestats, scheduling, member_mcp, git_bridge, a2a, runners, runner_nodes, tokendance, model_account, legal, features, notify, actions, radar, brief, channels, mail, member_rules, daily, org, goals, twin, reports, memory, policy, git_external, agents, candidates, org_metrics):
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
    import html as _html
    host = (request.host or "").split(":", 1)[0].strip().lower()
    if host not in LEGACY_IP_HOSTS or request.path == "/health":
        return None
    suffix = request.full_path.rstrip("?") if request.query_string else request.path
    suffix = suffix.replace("{", "%7B").replace("}", "%7D")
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
    html = _LEGACY_REDIRECT_HTML.format(target=_html.escape(target, quote=True), alt=_html.escape(alt, quote=True))
    return Response(html, status=301, mimetype="text/html; charset=utf-8", headers={"Location": target})


@app.before_request
def _redirect_retired_subdomains():
    """dev.teamagents.top / research.teamagents.top 已收敛至统一主站 www.teamagents.top。"""
    host = (request.host or "").split(":", 1)[0].strip().lower()
    if host.startswith("dev."):
        kind = "dev"
    elif host.startswith("research."):
        kind = "research"
    else:
        return None
    if request.path == "/health" or request.path.startswith("/api/"):
        return None
    suffix = request.full_path.rstrip("?") if request.query_string else request.path
    if request.path == "/app" and "kind=" not in (request.query_string or b"").decode("utf-8", "ignore"):
        sep = "&" if "?" in suffix else "?"
        suffix = f"{suffix}{sep}kind={kind}"
    target = PRIMARY_DOMAIN + suffix
    return Response("", status=301, headers={"Location": target})


_SURFACES = {
    "dev": {
        "surface": "dev",
        "brand": "TeamAgent",
        "title": "TeamAgent · 研发协作工作台",
        "tagline": "多智能体并行开发、外部 Git 记录、站内验收与前提约定",
        "default_project_kind": "dev",
        "focus": ["git_bridge", "worktrees", "contracts", "ci_review", "runners", "mcp_a2a"],
    },
    "research": {
        "surface": "research",
        "brand": "TeamAgent",
        "title": "TeamAgent · 科研协作工作台",
        "tagline": "文献检索、引用核验、实验溯源与论文复现材料导出",
        "default_project_kind": "research",
        "focus": ["papers", "citations", "provenance", "repro_bundle", "forge_skills"],
    },
    "unified": {
        "surface": "unified",
        "brand": "TeamAgent",
        "title": "TeamAgent · 人机协同协作中台",
        "tagline": "统一主站，覆盖软件研发与科研协作全流程",
        "default_project_kind": "dev",
        "focus": ["dev", "research", "mcp_a2a", "runners", "forge_skills"],
    },
}


def _detect_surface(host=None):
    override = (request.args.get("surface") or request.args.get("kind") or "").strip().lower() if host is None else ""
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
    """Unified main-site surface descriptor (www.teamagents.top)."""
    key = _detect_surface()
    return ok(
        **_SURFACES[key],
        domains={
            "unified": PRIMARY_DOMAIN,
            "dev": f"{PRIMARY_DOMAIN}/app?kind=dev",
            "research": f"{PRIMARY_DOMAIN}/app?kind=research",
        },
    )


_BUILD_INFO_FIELDS = ("version", "release", "git_commit", "built_at")


def _build_info():
    """构建信息白名单：只返回版本、发布目录名、短哈希和构建时间，不含路径或密钥。"""
    info = {k: "" for k in _BUILD_INFO_FIELDS}
    try:
        with open(os.path.join(HERE, "build_info.json"), "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            for k in _BUILD_INFO_FIELDS:
                v = raw.get(k)
                if isinstance(v, str):
                    info[k] = v[:64]
    except (OSError, ValueError):
        pass
    if not info["release"]:
        parent = os.path.basename(os.path.dirname(HERE))
        if re.fullmatch(r"\d{8}-\d{6}-[A-Za-z0-9_]+", parent or ""):
            info["release"] = parent
    return info


def _health_payload():
    payload = _build_info()
    try:
        payload["client_exe_sha256"] = _client_exe_info().get("sha256", "")
    except Exception:
        payload["client_exe_sha256"] = ""
    return payload


@app.get("/health")
def health():
    payload = _health_payload()
    try:
        store.row('SELECT 1')
    except (store.sqlite3.Error, OSError, KeyError):
        resp = jsonify(ok=False, database='mysql', ts=time.time(), error='数据库暂时无法连接', **payload)
        resp.headers['Cache-Control'] = 'no-store'
        return resp, 503
    resp = ok(ts=time.time(), database='mysql', database_name=store.mysql_backend.database_name(), **payload)
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@app.get("/")
def landing():
    resp = send_from_directory(os.path.join(HERE, "web"), "landing.html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/app")
def index():
    resp = send_from_directory(os.path.join(HERE, "web"), "index.html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/changelog")
def changelog_page():
    resp = send_from_directory(os.path.join(HERE, "web"), "changelog.html")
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


def _render_manual_markdown(md_text):
    """Lightweight, zero-dependency Markdown -> HTML renderer with TOC for /manual."""
    import html as _html
    lines = md_text.splitlines()
    out, toc = [], []
    in_code = False
    code_buf = []
    in_ul = False
    in_table = False
    table_rows = []
    hid = 0

    def inline_fmt(text):
        s = _html.escape(text)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]*)\)", r'<a href="\2" rel="noopener">\1</a>', s)
        return s

    def flush_ul():
        nonlocal in_ul
        if in_ul:
            out.append("</ul>")
            in_ul = False

    def flush_table():
        nonlocal in_table, table_rows
        if not in_table:
            return
        if table_rows:
            head = table_rows[0]
            body = [r for r in table_rows[1:] if not all(re.fullmatch(r":?-+:?", c.strip()) for c in r)]
            ths = "".join(f"<th>{inline_fmt(c.strip())}</th>" for c in head)
            trs = "".join("<tr>" + "".join(f"<td>{inline_fmt(c.strip())}</td>" for c in r) + "</tr>" for r in body)
            out.append(f'<div class="manual-table-wrap"><table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table></div>')
        in_table = False
        table_rows = []

    for raw in lines:
        if raw.strip().startswith("```"):
            flush_ul(); flush_table()
            if in_code:
                out.append(f'<pre class="manual-code"><code>{_html.escape(chr(10).join(code_buf))}</code></pre>')
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(raw)
            continue
        s = raw.strip()
        if not s:
            flush_ul(); flush_table()
            continue
        if s.startswith("|") and s.endswith("|"):
            flush_ul()
            in_table = True
            table_rows.append([c for c in s.strip("|").split("|")])
            continue
        flush_table()
        m_h = re.match(r"^(#{1,4})\s+(.+)$", s)
        if m_h:
            flush_ul()
            lvl = len(m_h.group(1))
            title = m_h.group(2).strip()
            hid += 1
            anchor = f"sec-{hid}"
            if lvl in (2, 3):
                toc.append((lvl, anchor, title))
            out.append(f'<h{lvl} id="{anchor}">{inline_fmt(title)}</h{lvl}>')
            continue
        m_li = re.match(r"^[-*]\s+(.+)$", s)
        if m_li:
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{inline_fmt(m_li.group(1))}</li>")
            continue
        flush_ul()
        out.append(f"<p>{inline_fmt(s)}</p>")
    flush_ul(); flush_table()
    if in_code and code_buf:
        out.append(f'<pre class="manual-code"><code>{_html.escape(chr(10).join(code_buf))}</code></pre>')
    toc_html = ""
    if toc:
        items = "".join(f'<li class="toc-l{lvl}"><a href="#{aid}">{_html.escape(t)}</a></li>' for lvl, aid, t in toc)
        toc_html = f'<nav class="manual-toc" aria-label="目录"><b>目录</b><ul>{items}</ul></nav>'
    return toc_html, "\n".join(out)


@app.get("/manual")
def manual():
    accept = request.headers.get("Accept", "")
    if "text/html" in accept and request.args.get("raw") != "1":
        with open(os.path.join(HERE, "AGENTS.md"), encoding="utf-8") as fh:
            toc_html, body_html = _render_manual_markdown(fh.read())
        page = (
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>协作手册 · TeamAgent</title>'
            '<link rel="icon" type="image/svg+xml" href="/s/brand.svg">'
            '<link rel="stylesheet" href="/s/legal.css">'
            '<style>'
            '.manual-bar{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;margin:0 0 18px}'
            '.manual-bar a{color:#9db8ff;text-decoration:none;font-size:13.5px}.manual-bar a:hover{text-decoration:underline}'
            '.manual-toc{background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.1);border-radius:10px;padding:14px 18px;margin:0 0 22px}'
            '.manual-toc b{display:block;margin-bottom:8px;font-size:14px}.manual-toc ul{list-style:none;margin:0;padding:0;display:grid;gap:5px}'
            '.manual-toc li.toc-l3{padding-left:16px;font-size:13px}.manual-toc a{color:#9db8ff;text-decoration:none}.manual-toc a:hover{text-decoration:underline}'
            '.manual-body h1,.manual-body h2,.manual-body h3{margin-top:24px;scroll-margin-top:16px}'
            '.manual-body p,.manual-body li{line-height:1.75}.manual-body code{background:rgba(255,255,255,.08);padding:1px 5px;border-radius:4px;font-size:.9em}'
            '.manual-code{white-space:pre-wrap;word-break:break-word;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.1);border-radius:10px;padding:14px 16px;overflow-x:auto;font-size:13px;line-height:1.6}'
            '.manual-table-wrap{overflow-x:auto;margin:14px 0}.manual-body table{border-collapse:collapse;width:100%;font-size:13.5px}'
            '.manual-body th,.manual-body td{border:1px solid rgba(255,255,255,.14);padding:7px 10px;text-align:left}'
            '</style>'
            '</head><body><main class="legal-wrap" style="max-width:900px;margin:0 auto;padding:32px 20px 64px">'
            '<div class="manual-bar"><a href="/">← 返回首页</a>'
            '<div><a href="/app">进入工作台</a> · <a href="/manual?raw=1">查看原始 Markdown</a></div></div>'
            '<h1>TeamAgent 协作手册</h1>'
            f'{toc_html}<article class="manual-body">{body_html}</article></main></body></html>'
        )
        return Response(page, mimetype="text/html")
    return send_from_directory(HERE, "AGENTS.md", mimetype="text/markdown")


_CLIENT_RELEASE_CACHE = {"sig": None, "info": None}
_NO_SOURCE_MSG = "客户端已改为打包可执行程序分发，不再公开源码。请在浏览器打开 团队服务地址/download/teamagent/windows 下载 TeamAgent.exe 并直接运行，原有 ~/.teamhub 配置会自动保留。"


def _client_exe_info():
    """Return release metadata for the compiled standalone TeamAgent.exe if present."""
    import hashlib
    exe_path = os.path.join(HERE, "TeamAgent.exe")
    if not os.path.isfile(exe_path):
        return {"available": False, "filename": "TeamAgent.exe", "version": "", "sha256": "", "size": 0, "download_url": "/download/teamagent/windows", "package_type": "exe"}
    st = os.stat(exe_path)
    sig = (st.st_mtime_ns, st.st_size)
    if _CLIENT_RELEASE_CACHE["sig"] == sig and _CLIENT_RELEASE_CACHE["info"] is not None:
        return dict(_CLIENT_RELEASE_CACHE["info"])
    meta_path = os.path.join(HERE, "client_release.json")
    meta = {}
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as fh:
                meta = json.load(fh)
        except Exception:
            meta = {}
    sha_hex = str(meta.get("sha256") or "")
    if not sha_hex or int(meta.get("size") or 0) != st.st_size:
        h = hashlib.sha256()
        with open(exe_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(262144), b""):
                h.update(chunk)
        sha_hex = h.hexdigest()
    built_at = str(meta.get("built_at") or "").strip() or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(st.st_mtime))
    info = {
        "available": True,
        "filename": "TeamAgent.exe",
        "version": str(meta.get("version") or _build_info().get("version") or sha_hex[:12]),
        "build": str(meta.get("build") or _build_info().get("git_commit") or ""),
        "signed": bool(meta.get("signed", False)),
        "short_sha": sha_hex[:12],
        "sha256": sha_hex,
        "size": st.st_size,
        "built_at": built_at,
        "download_url": "/download/teamagent/windows",
        "package_type": "exe",
    }
    info["display"] = info["version"] + (" · 构建 " + info["build"] if info["build"] else "")
    _CLIENT_RELEASE_CACHE.update(sig=sig, info=info)
    return dict(info)


@app.get("/client/release")
def client_release():
    """本地打包可执行端自动更新元数据（不暴露任何源码文件）。"""
    resp = ok(**_client_exe_info())
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/client.zip")
def client_zip():
    return fail(_NO_SOURCE_MSG, 410)


@app.get("/download/teamagent/windows/info")
def teamagent_windows_info():
    """返回 Windows 打包可执行程序状态；仅分发编译后的安装包/可执行程序，不回退到源码包。"""
    exe = _client_exe_info()
    if exe["available"]:
        return ok(available=True, source="exe", filename=exe["filename"], requires_python=False,
                  version=exe["version"], short_sha=exe.get("short_sha", ""), sha256=exe["sha256"],
                  size=exe["size"], built_at=exe.get("built_at", ""))
    if os.path.isfile(os.path.join(HERE, "TeamAgent-Windows-x64.zip")):
        return ok(available=True, source="prebuilt", filename="TeamAgent-Windows-x64.zip", requires_python=False)
    return ok(available=False, source="", filename="", requires_python=False)


@app.get("/download/teamagent/windows")
def teamagent_windows():
    exe_path = os.path.join(HERE, "TeamAgent.exe")
    if os.path.isfile(exe_path):
        resp = send_from_directory(HERE, "TeamAgent.exe",
                                   as_attachment=True, download_name="TeamAgent.exe",
                                   mimetype="application/octet-stream")
        resp.headers["X-TeamAgent-Portable-Source"] = "exe"
        resp.headers["X-TeamAgent-Package-Type"] = "exe"
        return resp
    prebuilt = os.path.join(HERE, "TeamAgent-Windows-x64.zip")
    if os.path.isfile(prebuilt):
        resp = send_from_directory(HERE, "TeamAgent-Windows-x64.zip",
                                   as_attachment=True, download_name="TeamAgent-Windows-x64.zip")
        resp.headers["X-TeamAgent-Portable-Source"] = "prebuilt"
        return resp
    return fail("Windows 客户端可执行程序尚未构建，请联系管理员检查部署包", 404)


SAFE = re.compile(r"^[A-Za-z0-9:./_-]+$")
PS_TEMPLATE = r"""$ErrorActionPreference = "Stop"
# ASCII only on purpose (Windows PowerShell 5.1 garbles other text)
$Hub = "@HUB@"; $Token = "@TOKEN@"; $RelayKey = "@RK@"; $RelayUrl = "@RELAY@"
$Dir = Join-Path $env:USERPROFILE "teamwork"
$homeDir = Join-Path $env:USERPROFILE ".teamhub"
$bin = Join-Path $homeDir "bin"
New-Item -ItemType Directory -Force $bin, $Dir | Out-Null

# Stop and remove the legacy Python daemon before switching to the exe
$pidFile = Join-Path $homeDir "daemon.pid"
if (Test-Path $pidFile) {
  $oldPid = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
  if ($oldPid -match '^\d+$') { Get-Process -Id ([int]$oldPid) -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -match '^pythonw?$' } | Stop-Process -Force -ErrorAction SilentlyContinue }
  Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}
$startup = Join-Path ([Environment]::GetFolderPath("Startup")) "teamhub-daemon.vbs"
Remove-Item $startup -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $bin -Include *.py, *.cmd, *.vbs -File -Recurse -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

$exe = Join-Path $bin "TeamAgent.exe"
Write-Host "Downloading TeamAgent.exe from $Hub ..."
Invoke-WebRequest -UseBasicParsing "$Hub/download/teamagent/windows" -OutFile $exe

$cfg = @{ hub = $Hub; token = $Token; dir = $Dir; relay_key = $RelayKey; relay_url = $RelayUrl } | ConvertTo-Json
[System.IO.File]::WriteAllText((Join-Path $homeDir "config.json"), $cfg, (New-Object System.Text.UTF8Encoding $false))

$p = [Environment]::GetEnvironmentVariable("Path", "User")
if ($p -notlike "*$bin*") { [Environment]::SetEnvironmentVariable("Path", "$p;$bin", "User") }
[Environment]::SetEnvironmentVariable("OPENAI_BASE_URL", "$RelayUrl/v1", "User")
[Environment]::SetEnvironmentVariable("OPENAI_API_KEY", $RelayKey, "User")

try {
  $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "TeamAgent.lnk"))
  $lnk.TargetPath = $exe
  $lnk.WorkingDirectory = $Dir
  $lnk.IconLocation = "$exe,0"
  $lnk.Save()
} catch { Write-Warning "Could not create desktop shortcut; run $exe directly." }

Write-Host ""
Write-Host "Done. Double-click TeamAgent on your desktop (or run $exe) to start."
"""


def _client_file(name):
    p = os.path.join(HERE, "client_dist.zip")
    if not os.path.exists(p):
        return None
    with zipfile.ZipFile(p) as z:
        return z.read(name) if name in z.namelist() else None


_BRIDGE = os.path.join(HERE, "legacy", "teamctl_bridge.py")
_BRIDGE_MANIFEST = os.path.join(HERE, "legacy", "manifest_261.json")


def _legacy_files():
    """给 2.6.1 源码版的过渡清单：其余文件沿用 2.6.1 原哈希（本地一致即跳过），只替换 teamctl.py 为桥接版。"""
    import hashlib
    try:
        with open(_BRIDGE_MANIFEST, encoding="utf-8") as fh:
            files = dict(json.load(fh)["files"])
        with open(_BRIDGE, "rb") as fh:
            files["teamctl.py"] = hashlib.sha256(fh.read()).hexdigest()
        return files
    except (OSError, ValueError, KeyError):
        return {}


@app.get("/teamctl.py")
def teamctl_py():
    """只下发 2.6.1 -> EXE 的桥接版，不再公开客户端源码。"""
    if not os.path.isfile(_BRIDGE):
        return fail(_NO_SOURCE_MSG, 410)
    resp = send_file(_BRIDGE, mimetype="text/x-python")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/client/manifest")
def client_manifest():
    """兼容旧客户端的更新接口：返回已打包可执行程序信息与迁移指引，不再暴露源码文件清单。"""
    exe = _client_exe_info()
    resp = ok(
        version=exe.get("version") or "",
        package=exe,
        package_type="exe",
        files=_legacy_files() if exe.get("available") else {},
        download_url="/download/teamagent/windows",
        migration_notice="服务端已升级为单文件桌面端 TeamAgent.exe，请前往工作台「个人接入与客户端下载」下载并直接运行 TeamAgent.exe，原有 ~/.teamhub 团队与个人配置会自动保留。",
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/teamagent.py")
def teamagent_py():
    return fail(_NO_SOURCE_MSG, 410)


@app.get('/teamagent_pkg/<path:subpath>')
def teamagent_pkg_asset(subpath):
    return fail(_NO_SOURCE_MSG, 410)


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
    return fail(_NO_SOURCE_MSG, 410)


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


@app.post("/api/admin/members/<int:mid>/login-code")
@member_required(admin=True, mcp=False)
def admin_member_login_code(mid):
    """管理员为成员签发一次性登录码（10 分钟、单次有效），替代把长期令牌拼进登录链接。"""
    m = store.row("SELECT id, role, token FROM members WHERE id=? AND role IN ('admin','member')", (mid,))
    if not m or not m["token"]:
        return fail("成员不存在或已停用", 404)
    if m["role"] == "admin" and m["id"] != g.me["id"] and g.me["id"] != projects.owner_id():
        return fail("仅团队所有者可为其他管理员签发登录码", 403)
    code = _issue_install_code(m["token"], store.team_id())
    resp = ok(code=code, expires_in=_INSTALL_CODE_TTL)
    resp.headers["Cache-Control"] = "no-store"
    return resp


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
    return None, None   # 只接受一次性安装码，长期令牌不能出现在安装 URL 里


@app.get("/install.ps1")
def install_ps1():
    """一行命令安装: 只接受一次性安装码 ?code=…（不再接受 ?t=令牌）。"""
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
echo "TeamAgent 桌面端目前提供 Windows 独立安装包（$HUB/download/teamagent/windows）。"
echo "macOS / Linux 用户可直接使用网页工作台（$HUB/app），或通过 MCP 接入 Claude Code / Codex / Cursor（在网页「团队设置 -> 外部工具接入」签发个人 MCP Token）。"
echo "如需下载协作手册：curl -fsSL '$HUB/manual?raw=1' -o AGENTS.md"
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
    if "relay_admin_secret" not in seed and os.environ.get("RELAY_ADMIN_SECRET"):
        seed["relay_admin_secret"] = os.environ.get("RELAY_ADMIN_SECRET").strip()
    with store.tx() as db:
        if db.execute("SELECT 1 x FROM members LIMIT 1").fetchone():
            return fail("已初始化过", 409)
        for k in ("project_name", "brief", "track", "relay_url", "relay_secret", "relay_admin_secret", "cp_key", "default_model",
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
        except ValueError:
            __import__('logging').getLogger(__name__).exception("Model service url rejected")
            return fail("模型服务地址无效：不能指向本机或内网地址")
    if "deploy_site" in d and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", str(d["deploy_site"])):
        return fail("部署站点名只能使用字母、数字、下划线和连字符，且以字母开头")
    if "duration_min" in d:
        try:
            dm = int(budget._money(d["duration_min"], 1e6))
            if dm < 1:
                return fail("预计时长必须是大于 0 的整数分钟")
            d["duration_min"] = dm
        except ValueError:
            return fail("预计时长必须是大于 0 的整数分钟")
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
    store.event(g.me["id"], "clock", "项目计时开始")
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
            raise RuntimeError("成员还没有提交作品代码。此按钮用于发布项目作品，等成员用 teamctl push 提交后再点。")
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
    app.run("0.0.0.0", int(os.environ.get("PORT", "8080")), threaded=True)
