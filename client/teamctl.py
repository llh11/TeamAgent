"""teamctl: 队员本地命令行，Windows / macOS / Linux 通用。供人和本地 AI（Claude Code、Codex、Cursor 等）共同使用。仅标准库。
所有输出为简洁文本/JSON, 方便AI读取。配置保存在 %USERPROFILE%\\.teamhub\\config.json。"""
import argparse
import base64
import fnmatch
import hashlib
import itertools
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import zipfile
import io

def read_version():
    """产品版本唯一来源：仓库根目录 VERSION 文件（EXE 内为解包目录）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [getattr(sys, "_MEIPASS", ""), os.path.dirname(here), here]
    for d in cands:
        if not d:
            continue
        f = os.path.join(d, "VERSION")
        try:
            with open(f, encoding="utf-8") as fh:
                v = fh.read().strip()
            if v:
                return v
        except OSError:
            continue
    try:   # teamctl.pyz：版本号在压缩包内
        import pkgutil
        return (pkgutil.get_data("teamctl_agents", "VERSION") or b"").decode().strip() or "0.0.0"
    except Exception:  # noqa: BLE001
        return "0.0.0"


VERSION = read_version()


def read_build():
    """构建短哈希：EXE 内 BUILD 文件；源码运行时返回空串。"""
    d = getattr(sys, "_MEIPASS", "")
    if not d:
        return ""
    try:
        with open(os.path.join(d, "BUILD"), encoding="utf-8") as fh:
            return fh.read().strip()[:32]
    except OSError:
        return ""


BUILD = read_build()


def version_display():
    return VERSION + (" · 构建 " + BUILD if BUILD else "")
HOME = os.path.join(os.path.expanduser("~"), ".teamhub")
CFG = os.path.join(HOME, "config.json")
PUBLIC_HUB = "https://www.teamagents.top"
LEGACY_SERVERS = ("199.7.140.112", "199.7.140.33")
IGNORE = [".git", ".venv", "venv", "__pycache__", "node_modules", ".idea", ".teamhub", "*.pyc", ".env", "*.log",
          ".pytest_cache", ".cache", ".mypy_cache",
          "AGENTS.md", "CLAUDE.md", "GEMINI.md", "QWEN.md", "materials", ".claude", "*.theirs"]  # 手册、设计技能和冲突副本是本地文件


def current_server_url(url):
    """Migrate retired legacy IP endpoints (199.7.140.112 / 199.7.140.33) to www.teamagents.top."""
    if isinstance(url, str) and any(host in url for host in LEGACY_SERVERS):
        try:
            parts = urlsplit(url)
            if (parts.scheme in ('http','https') and parts.hostname in LEGACY_SERVERS
                    and not parts.username and not parts.password):
                path = ('/relay' if parts.port == 8025 else '') + parts.path
                return urlsplit(PUBLIC_HUB)._replace(path=path, query=parts.query, fragment=parts.fragment).geturl()
        except ValueError:
            pass
    return url


def workspace_origins(url):
    current = current_server_url(url)
    if current == PUBLIC_HUB:
        return tuple('http://'+host+':8024' for host in LEGACY_SERVERS) + (current, url)
    return (current, url)


def migrate_legacy_config(c):
    """把旧 IP 地址改写为 HTTPS 域名；返回是否有改动。用户自定义的其他地址保持不变。"""
    if not isinstance(c, dict):
        return False
    changed = False
    for key in ("hub", "relay", "relay_url"):
        v = c.get(key)
        if isinstance(v, str) and v:
            nv = current_server_url(v)
            if nv != v:
                c[key] = nv
                changed = True
    return changed


def load():
    if not os.path.exists(CFG):
        die("尚未登录。请先运行 teamctl login，会打开浏览器让你确认")
    with open(CFG, encoding="utf-8") as fh:
        c = json.load(fh)
    if migrate_legacy_config(c):
        notice = not c.get("legacy_ip_migrated")
        c["legacy_ip_migrated"] = True
        try:
            save(c)
        except OSError:
            pass
        if notice:
            print(f"提示：旧服务地址已停用，已自动改为 {PUBLIC_HUB}（HTTPS）。", file=sys.stderr)
    return c


def save(c):
    os.makedirs(HOME, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(HOME, 0o700)
        except OSError:
            pass
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=os.path.dirname(CFG), delete=False) as fh:
            name = fh.name
            json.dump(c, fh, ensure_ascii=False, indent=1)
        if os.name != "nt":
            try:
                os.chmod(name, 0o600)
            except OSError:
                pass
        os.replace(name, CFG)
        if os.name != "nt":
            try:
                os.chmod(CFG, 0o600)
            except OSError:
                pass
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def paths_overlap(a, b):
    """Return True if resolved paths a and b are equal or nested inside each other."""
    if not a or not b:
        return False
    from pathlib import Path
    try:
        pa = Path(a).expanduser().resolve()
        pb = Path(b).expanduser().resolve()
    except (OSError, ValueError):
        return False
    return pa == pb or pa.is_relative_to(pb) or pb.is_relative_to(pa)


def registered_personal_roots(home=None):
    """Read registered personal project directories from projects.sqlite3 if present."""
    import sqlite3
    db_path = os.path.join(home or HOME, 'projects.sqlite3')
    if not os.path.isfile(db_path):
        return []
    try:
        c = sqlite3.connect(db_path, timeout=5)
        try:
            return [r[0] for r in c.execute('SELECT root FROM projects').fetchall() if r and r[0]]
        finally:
            c.close()
    except (OSError, sqlite3.Error):
        return []


def project_config(cfg, pid):
    import re
    if pid!='default' and not re.fullmatch('[a-f0-9]{32}',str(pid)):
        raise ValueError('项目标识无效')
    out=dict(cfg)
    root=out.get('team_root') or out.get('dir')
    if not root:
        raise ValueError('团队没有可用的本地工作目录，请在 TeamAgent 重新连接团队')
    if not out.get('hub') or not out.get('token'):
        raise ValueError('请先连接团队，再切换项目')
    out['team_root']=root;out['project_id']=pid
    out['dir'] = root
    if pid != 'default':
        candidates = []
        for origin in workspace_origins(out['hub']):
            identity = hashlib.sha256((origin+'|'+out['token']).encode()).hexdigest()[:16]
            candidates.append(os.path.join(root+'.projects',identity,pid))
        out['dir'] = next((path for path in candidates if os.path.isdir(path)), candidates[0])
    for personal_root in registered_personal_roots():
        if paths_overlap(out['dir'], personal_root) or paths_overlap(root, personal_root):
            raise ValueError('团队目录不能与个人项目重叠')
    os.makedirs(out['dir'],exist_ok=True)
    return out


def cmd_projects(a):
    cfg=load()
    if a.select:
        available=call('/api/projects',cfg=cfg)
        if a.select not in [p['id'] for p in available.get('projects',[])]:die('项目不属于当前团队')
        cfg=project_config(cfg,a.select);cfg['project_auto']=bool(a.auto);save(cfg)
    elif a.auto:
        cfg['project_auto']=True;save(cfg)
    print(json.dumps(call('/api/projects',cfg=cfg),ensure_ascii=False,indent=2))


def cmd_engine(a):
    """Inspect/retrieve/export the active project registry without a model call."""
    from urllib.parse import urlencode
    if a.review:
        result=call('/api/engine/strategies/'+a.review+'/review',{'state':a.state})
    elif a.export:
        result=call('/api/engine/strategies/'+a.export+'/bundle')
    elif a.search:
        result=call('/api/engine/search?'+urlencode({'q':a.search,'platform':__import__('platform').system()}))
    else:result=call('/api/engine')
    print(json.dumps(result,ensure_ascii=False,indent=2))


def die(msg, code=1):
    print("错误: " + msg, file=sys.stderr)
    sys.exit(code)


GATEWAY_CODES = (502, 503, 504)                  # 网关偶发的空响应状态码
LONG_PATHS = ("/api/repo/push", "/api/repo/changes", "/api/repo/archive.zip")   # 体积大, 超时放宽
NO_REPLAY_PATHS = ("/api/chat", "/api/deploy", "/api/agents/experiences", "/api/human/tasks", "/api/issues")   # POST 重放会重复发消息/重复部署
BACKOFF = (0.6, 1.5, 3.0)                        # 第 1/2/3 次失败后的等待秒数(外加抖动)
DEFAULT_TRIES = 4


def _timeout_for(path):
    return 90 if path.split("?", 1)[0] in LONG_PATHS else 30


def _not_reached(e):
    """错误是否说明请求根本没到应用(拒绝连接/域名解析失败): 此时连 POST 也可以安全重试。"""
    r = getattr(e, "reason", e)
    return isinstance(r, (ConnectionRefusedError, socket.gaierror))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "拒绝携带凭据跟随重定向", headers, fp)


_no_redirect_opener = urllib.request.build_opener(_NoRedirect)
_orig_urlopen = urllib.request.urlopen


def _safe_urlopen(req, timeout=30):
    if urllib.request.urlopen is not _orig_urlopen:
        return urllib.request.urlopen(req, timeout=timeout)
    return _no_redirect_opener.open(req, timeout=timeout)


def call(path, body=None, cfg=None, raw=False, quiet=False, timeout=None, tries=None, retry_budget=None, with_status=False):
    """调 hub。对连接错误/超时/502-504/空或非JSON响应自动退避重试。
    quiet=True: 失败返回 None。raw=True: 返回原始字节。retry_budget 限制重试等待与后续请求的超时。
    with_status=True: 同时返回 HTTP 状态，用于区分未登录与连接失败。"""
    cfg = cfg or load()
    if not cfg.get('hub') or not cfg.get('token'):
        if quiet:
            return (None, None) if with_status else None
        die('尚未连接团队，请先登录')
    timeout = timeout or _timeout_for(path)
    tries = tries or DEFAULT_TRIES
    deadline = time.monotonic() + retry_budget if retry_budget is not None else None
    base_path = path.split("?", 1)[0]
    replay_ok = not (body is not None and base_path in NO_REPLAY_PATHS)   # 非幂等请求只在“肯定没到达”时重试
    payload = None if body is None else json.dumps(body).encode()
    last, made = "未知错误", 0
    for attempt in range(tries):
        if attempt:
            delay = BACKOFF[min(attempt - 1, len(BACKOFF) - 1)] + random.uniform(0, 0.4)
            if deadline is not None and time.monotonic() + delay >= deadline:
                break
            time.sleep(delay)
        remaining = deadline - time.monotonic() if deadline is not None else timeout
        if remaining <= 0:
            break
        made += 1
        req = urllib.request.Request(current_server_url(cfg["hub"]).rstrip("/") + path, data=payload, method="GET" if body is None else "POST")
        req.add_header("Authorization", "Bearer " + cfg["token"])
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept-Encoding", "gzip")
        req.add_header('X-Project-ID',cfg.get('project_id') or 'default')
        if cfg.get('_node'):
            req.add_header('X-Agent-Node', cfg['_node'])
        if cfg.get('_run'):
            req.add_header('X-Task-Run', cfg['_run'])
        code, data = 200, b""
        try:
            with _safe_urlopen(req, timeout=min(timeout, remaining)) as r:
                data = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip" and data:
                    import gzip
                    data = gzip.decompress(data)
        except urllib.error.HTTPError as e:
            code = e.code
            try:
                data = e.read()
            except Exception:  # noqa: BLE001
                data = b""
            if code in GATEWAY_CODES:
                last = f"HTTP {code}" + ("(空响应)" if not data.strip() else "")
                continue                       # 网关错误: 请求大概率没进应用, 全部可重试
        except Exception as e:  # noqa: BLE001 连接错误/超时/中途断开
            last = f"{type(e).__name__}: {e}"
            if replay_ok or _not_reached(e):
                continue
            break                              # 非幂等且可能已到达: 不重放
        if raw:
            if data or code >= 400 or not replay_ok:
                return (data, code) if with_status else data
            last = "空响应"
            continue
        try:
            result = json.loads(data.decode("utf-8-sig"))
            return (result, code) if with_status else result
        except ValueError:
            if with_status and 400 <= code < 500:
                return None, code
            last = f"HTTP {code} " + ("空响应" if not data.strip() else "非JSON响应: " + data[:80].decode("utf-8", "replace"))
            if replay_ok and (code < 400 or code >= 500):
                continue
            break
    msg = f"已重试{made}次: {last}" if made > 1 else last
    if quiet:
        return (None, None) if with_status else None
    die(f"连不上 hub ({msg})")


def ignored(rel):
    parts = rel.replace("\\", "/").split("/")
    return any(fnmatch.fnmatch(p, pat) for p in parts for pat in IGNORE)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def local_files(root, max_bytes=2 * 1024 * 1024):
    out = {}
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if not ignored(x)]
        for f in fs:
            full = os.path.join(d, f)
            rel = os.path.relpath(full, root).replace("\\", "/")
            try:
                if not ignored(rel) and (max_bytes is None or os.path.getsize(full) <= max_bytes):
                    out[rel] = full
            except OSError:
                continue
    return out


def state_path(cfg):
    return os.path.join(cfg["dir"], ".teamhub", "state.json")


def load_state(cfg):
    p = state_path(cfg)
    try:
        with open(p, encoding="utf-8") as fh:
            st = json.load(fh)
        st.setdefault("rev", 0)
        st.setdefault("files", {})
        return st
    except (OSError, ValueError):
        return {"rev": 0, "files": {}}


def save_state(cfg, st):
    p = state_path(cfg)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh)
    os.replace(tmp, p)


def record_pushed(st, r, sent):
    """Record the bytes the server accepted, even if a local editor has since changed them."""
    payload = {f["path"]: f for f in sent}
    for x in list(r.get("accepted") or []) + list(r.get("unchanged") or []):
        rel = x["path"]
        st.get("conflicts", {}).pop(rel, None)
        if rel not in payload:
            continue
        fallback = payload[rel]
        if x.get("deleted", fallback.get("delete", False)):
            st["files"][rel] = {"rev": x["rev"], "sha": None, "deleted": True}
        else:
            digest = x.get("sha")
            if digest is None:
                digest = sha(base64.b64decode(fallback.get("content_b64") or ""))
            st["files"][rel] = {"sha": digest, "rev": x["rev"]}
    for x in r.get("conflicts", []):
        rel = x["path"]
        f = payload.get(rel)
        if f is None:
            continue
        local_sha = None if f.get("delete") else sha(base64.b64decode(f["content_b64"]))
        st.setdefault("conflicts", {})[rel] = {"rev": x["server_rev"], "local_sha": local_sha}


def push_baseline(st, rel, local_sha, resolve=False):
    conflict = st.get("conflicts", {}).get(rel)
    if conflict:
        return None if not resolve and conflict["local_sha"] == local_sha else conflict["rev"]
    return st["files"].get(rel, {}).get("rev", 0)


def atomic_write(path, data):
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=parent, delete=False) as fh:
            tmp = fh.name
            fh.write(data)
        os.replace(tmp, path)
    finally:
        if tmp is not None and os.path.exists(tmp):
            os.unlink(tmp)


# ---------------- 命令 ----------------

def browser_login(hub, wait=600):
    """在浏览器里确认登录：命令行不接触密码，也不用复制登录码。返回凭据。"""
    def post(path, body):
        req = urllib.request.Request(hub + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
        try:
            with _safe_urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read().decode("utf-8"))
            except ValueError:
                return {"ok": False, "error": f"HTTP {e.code}"}
        except (OSError, ValueError) as e:
            return {"ok": False, "error": str(e), "retry": True}
    s = post("/api/cli/login/start", {"host": socket.gethostname()})
    if not s.get("ok"):
        die("无法发起登录: " + str(s.get("error") or "请检查网络"))
    print(f"请在浏览器确认登录，核对代码：{s['user_code']}\n{s['url']}", flush=True)
    try:
        import webbrowser
        webbrowser.open(s["url"])
    except Exception:  # noqa: BLE001 - 没有图形界面时手动打开链接
        pass
    deadline = time.time() + min(wait, s.get("expires_in", wait))
    while time.time() < deadline:
        time.sleep(3)
        r = post("/api/cli/login/poll", {"device": s["device"]})
        if r.get("ok") and r.get("token"):
            return r
        if not r.get("ok") and not r.get("retry"):
            die(r.get("error") or "登录没有完成")
    die("等待确认超时，请重新运行 teamctl login")


def cmd_login(a):
    hub = current_server_url(a.hub).rstrip("/")
    token = getattr(a, "token", "") or ""
    install_code = getattr(a, "install_code", "") or ""
    relay_url = ""
    relay_key = ""
    if not token and not install_code:
        got = browser_login(hub)
        token, relay_url, relay_key = got["token"], current_server_url(got.get("relay_url") or ""), got.get("relay_key") or ""
    if install_code:
        req = urllib.request.Request(
            hub + "/api/install-code/exchange",
            data=json.dumps({"code": install_code}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                ex = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                ex = json.loads(e.read().decode("utf-8"))
            except Exception:
                ex = {}
            die(ex.get("error") or f"安装码换取凭据失败 (HTTP {e.code})")
        except Exception as e:
            die(f"安装码换取凭据失败: {e}")
        if not ex.get("ok") or not ex.get("token"):
            die(ex.get("error") or "安装码无效或已过期")
        token = ex["token"]
        relay_url = current_server_url(ex.get("relay_url") or "")
        relay_key = ex.get("relay_key") or ""
    if not re.match(r"^https?://[^\s/]+", hub or ""):
        die("团队地址格式无效，请填写以 http:// 或 https:// 开头的完整地址")
    cfg = {"hub": hub, "token": token, "dir": os.path.abspath(a.dir)}
    if relay_url:
        cfg["relay_url"] = relay_url
    if relay_key:
        cfg["relay_key"] = relay_key
    os.makedirs(cfg["dir"], exist_ok=True)
    r = call("/api/overview", cfg=cfg)
    if not r.get("ok"):
        die("令牌无效")
    save(cfg)
    print(f"登录成功: {r['me']['name']} ({r['me']['role']}); 工作目录 {cfg['dir']}")
    cmd_pull(a)
    if token and sys.stdout:
        print("下一步：teamctl setup 让本机的编码 Agent 学会协作规范，或 teamctl doctor 检查环境")


def inside_dir(root, rel):
    """仓库相对路径 -> 工作目录内的绝对路径; 绝对路径、盘符、NTFS 数据流、..、经符号链接逃出目录时返回 None。"""
    rel = str(rel or "").replace("\\", "/")
    if not rel or rel.startswith("/") or ":" in rel or any(p in ("", ".", "..") for p in rel.split("/")):
        return None
    base = os.path.realpath(root)
    full = os.path.realpath(os.path.join(base, *rel.split("/")))
    try:
        return full if os.path.commonpath([full, base]) == base and full != base else None
    except ValueError:  # Windows 上不同盘符
        return None


def cmd_pull(a, cfg=None):
    """Advance the cursor only after every file in a revision has been processed."""
    quiet = getattr(a, "quiet", False)
    cfg = cfg or load()
    st = load_state(cfg)
    if st.get("sync_format") != 2:
        # Earlier clients could skip part of a revision. Replay without discarding local baselines.
        st.update(sync_format=2, rev=0)
    n = 0

    def failed(message):
        save_state(cfg, st)
        if quiet:
            return False
        die(message)

    while True:
        r = call(f"/api/repo/changes?since={st['rev']}", cfg=cfg, quiet=quiet)
        if not r or not r.get("ok"):
            return failed((r or {}).get("error", "拉取失败"))
        if not r["files"]:
            st["rev"] = max(st["rev"], r["rev"])
            break
        for revision, files in itertools.groupby(r["files"], key=lambda f: f["rev"]):
            for f in files:
                rel = f["path"]
                full = inside_dir(cfg["dir"], rel)
                if not full:
                    return failed(f"无法同步路径 {rel}，请检查工作目录")
                known = st["files"].get(rel, {})
                if known.get("rev", 0) > revision:
                    continue
                try:
                    loc = None
                    if os.path.exists(full):
                        with open(full, "rb") as fh:
                            loc = sha(fh.read())
                    remote = None if f["deleted"] else f["sha"]
                    if loc is not None and loc != known.get("sha") and loc != remote:
                        if f["deleted"]:
                            if not quiet:
                                print(f"冲突: 云端已删除 {rel}，已保留本地文件")
                        else:
                            theirs = inside_dir(cfg["dir"], rel + ".theirs")
                            if not theirs:
                                return failed(f"无法保存 {rel} 的冲突副本")
                            atomic_write(theirs, base64.b64decode(f["content_b64"]))
                            if not quiet:
                                print(f"冲突: {rel} 本地已修改，云端版本另存为 {rel}.theirs")
                        st.setdefault("conflicts", {})[rel] = {"rev": revision, "local_sha": loc}
                        if f["deleted"]:
                            st["files"][rel] = {"rev": revision, "sha": None, "deleted": True}
                    else:
                        st.get("conflicts", {}).pop(rel, None)
                        if f["deleted"]:
                            if loc is not None:
                                os.unlink(full)
                            st["files"][rel] = {"rev": revision, "sha": None, "deleted": True}
                        else:
                            if loc != remote:
                                atomic_write(full, base64.b64decode(f["content_b64"]))
                                n += 1
                            st["files"][rel] = {"sha": remote, "rev": revision}
                except OSError as e:
                    return failed(f"同步 {rel} 失败，下次将重试该版本: {e}")
            st["rev"] = revision
    save_state(cfg, st)
    if not quiet:
        print(f"已同步到云端版本 r{st['rev']} (更新 {n} 个文件)")
    return True


def cmd_next(a):
    r = call("/api/tasks/next")
    t = r.get("task")
    if not t:
        print(json.dumps({"task": None, "waiting_on": r.get("waiting_on")}, ensure_ascii=False))
        return
    if not r.get("resumed"):
        call(f"/api/tasks/{t['id']}/start", {})
    arch = call("/api/overview")["overview"]["architecture"]
    t["architecture"] = arch
    print(json.dumps({"task": t}, ensure_ascii=False, indent=1))


def cmd_progress(a):
    body = {"progress": a.percent, "note": a.note or ""}
    if a.status:
        body["status"] = a.status
    r = call(f"/api/tasks/{a.task}/progress", body)
    print("已汇报" if r.get("ok") else "失败: " + r.get("error", ""))


def cmd_done(a):
    r = call(f"/api/tasks/{a.task}/progress", {"status": "done", "note": a.note or "完成"})
    if r.get("ok"):
        print("已提交，等待独立人工终审" if r.get("status") == "review" else "任务已标记完成")
    else:
        print("失败: " + r.get("error", ""))


def cmd_push(a, cfg=None):
    cfg = cfg or load()
    st = load_state(cfg)
    files = local_files(cfg["dir"])
    changed, held = [], []
    resolve = set(getattr(a, "resolve", ()) or ())
    for rel, full in files.items():
        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        known = st["files"].get(rel)
        local_sha = sha(data)
        if not known or known["sha"] != local_sha or rel in st.get("conflicts", {}):
            base = push_baseline(st, rel, local_sha, rel in resolve)
            if base is None:
                held.append(rel)
            else:
                changed.append({"path": rel, "content_b64": base64.b64encode(data).decode(), "base_rev": base})
    conflicts = st.get("conflicts", {})
    tracked = {rel for rel, state in st["files"].items() if not state.get("deleted")}
    for rel in (tracked | conflicts.keys()) - files.keys():
        full_path = inside_dir(cfg["dir"], rel)
        if not full_path or os.path.exists(full_path):  # Oversized files may be missing from the scan.
            continue
        base = push_baseline(st, rel, None, rel in resolve)
        if base is None:
            held.append(rel)
        else:
            changed.append({"path": rel, "delete": True, "base_rev": base})
    if a.only:
        def selected(rel):
            return any(rel == p or rel.startswith(p.rstrip("/") + "/") for p in a.only)
        changed = [c for c in changed if selected(c["path"])]
        held = [rel for rel in held if selected(rel)]
    for rel in held:
        print(f"冲突: {rel} 等待合并云端版本后重新提交")
    if not changed:
        if held:
            sys.exit(2)
        print("没有需要提交的改动")
        return
    r = call("/api/repo/push", {"task_id": a.task, "message": a.message or "提交", "files": changed}, cfg=cfg)
    if not r.get("ok"):
        die(r.get("error", "提交失败"))
    record_pushed(st, r, changed)
    # 注意: 不能把 st["rev"] 推到云端最新, 否则队友在此期间的改动会被 pull 永久跳过
    save_state(cfg, st)
    print(f"已提交 {len(r['accepted'])} 个文件" + (f"(另有 {len(r['unchanged'])} 个内容未变)" if r.get("unchanged") else "") + f", 云端 r{r['rev']}")
    if r["accepted"]:  # 自动写一条本地动态, 网页的“本地动态”里能立刻看到
        shown = ", ".join(x["path"] for x in r["accepted"][:6]) + (" 等" if len(r["accepted"]) > 6 else "")
        call("/api/logs", {"text": f"提交: {a.message or '无说明'}（{shown}）", "task_id": a.task}, cfg=cfg)
    for x in r.get("rejected", []):
        print(f"拒绝: {x['path']} -> {x['reason']}")
    for x in r.get("conflicts", []):
        p = x.get("path", "")
        theirs = inside_dir(cfg["dir"], p + ".theirs") if p else None
        if not theirs:
            print(f"跳过非法冲突路径: {p}")
            continue
        if x.get("server_deleted"):
            print(f"冲突: 云端已删除 {p}，请处理本地版本后重新提交")
        else:
            atomic_write(theirs, base64.b64decode(x.get("server_content_b64") or ""))
            print(f"冲突: {p} 云端已有更新版本，已存为 {p}.theirs，请合并后重新提交")
    if held or r.get("conflicts") or r.get("rejected"):
        sys.exit(2)


def cmd_whoami(a):
    cfg = load()
    r = call("/api/overview", cfg=cfg)
    if not r.get("ok"):
        die(r.get("error", "登录已失效，请重新运行 teamctl login"))
    out = {"name": r["me"]["name"], "role": r["me"]["role"], "project": r["overview"]["project"], "hub": cfg["hub"], "dir": cfg["dir"]}
    print(json.dumps(out, ensure_ascii=False, indent=1) if a.json else f"{out['name']}（{out['role']}） · {out['project']}\n{out['hub']}\n{out['dir']}")


def cmd_tasks(a):
    r = call("/api/overview")
    o, me = r["overview"], r["me"]["id"]
    rows = [t for t in o["tasks"] if (a.all or t["assignee"] == me) and (not a.status or t["status"] == a.status)]
    if a.id:
        rows = [t for t in o["tasks"] if t["id"] == a.id]
        if not rows:
            die("任务不存在")
    if a.json or a.id:
        print(json.dumps(rows[0] if a.id else rows, ensure_ascii=False, indent=1))
        return
    names = {m["id"]: m["name"] for m in o["members"]}
    for t in rows:
        print(f"#{t['id']:<4}[{t['status']}] {t['progress']:>3}%  {names.get(t['assignee'], '未分配')}  {t['title']}")
    if not rows:
        print("没有分给你的任务，加 --all 查看全部")


def cmd_open(a):
    import webbrowser
    url = load()["hub"].rstrip("/") + "/app"
    webbrowser.open(url)
    print(url)


def cmd_status(a):
    o = call("/api/overview")["overview"]
    if getattr(a, "json", False):
        print(json.dumps({k: o.get(k) for k in ("project", "percent", "remaining_min", "repo_rev", "tasks", "members")}, ensure_ascii=False, indent=1))
        return
    print(f"{o['project']} | 进度 {o['percent']}% | 剩余 {o['remaining_min']} 分钟 | 云端 r{o['repo_rev']}")
    for t in o["tasks"]:
        who = next((m["name"] for m in o["members"] if m["id"] == t["assignee"]), "未分配")
        print(f"  #{t['id']:<3} [{t['status']:<7}] {t['progress']:>3}% {who:<6} {t['title']}")
    b = call("/api/budget")["budget"]
    print(f"额度: 已用 ¥{b['spent']} / ¥{b['total']}")
    for m in b["members"]:
        print(f"  {m['name']}: 剩余 ¥{m['remaining']}")


def cmd_deploy(a):
    r = call("/api/deploy", {})
    if not r.get("ok"):
        die(r.get("error", "部署失败"))
    while True:
        j = call(f"/api/jobs/{r['job_id']}")["job"]
        if j["state"] != "running":
            break
        time.sleep(2)
    print(json.dumps(j["result"], ensure_ascii=False, indent=1))
    sys.exit(0 if j["state"] == "done" else 3)


def cmd_log(a):
    """本地AI用它汇报正在做什么/遇到什么, 网页“本地动态”实时显示。"""
    r = call("/api/logs", {"text": a.text, "task_id": a.task})
    print("已记录" if r.get("ok") else "失败: " + r.get("error", ""))


def cmd_say(a):
    r = call("/api/chat", {"text": a.text, "ask_ai": a.ask})
    print("已发送" if r.get("ok") else "失败: " + r.get("error", ""))


def cmd_human(a):
    """人员协同: 查看人员任务; Agent 遇到必须由人完成的步骤时用 request 转交, 系统按技能分配负责人与审核人。"""
    if a.action == "request":
        if not a.title or not a.accept:
            die('用法: teamctl human request "标题" --accept "验收标准" [--accept ...] [--detail ...] [--role ...] [--task N]')
        r = call("/api/human/tasks", {"title": a.title, "detail": a.detail or "", "role": a.role or "", "criteria": a.accept,
                                      "deliverable": a.deliverable or "", "need_files": a.files, "source": "agent", "source_task": a.task})
        if not r.get("ok"):
            die(r.get("error", "提交失败"))
        t = r["task"]
        print(f"已转交人员任务 #{t['id']}: 负责人 {t['assignee_name']}, 审核人 {t['reviewer_name']} ({t['reason']})")
        return
    if a.action == "agent":   # 把分配给我的人员任务交给我的 Agent 代办; 人工上传照常可用
        if not (a.title or "").isdigit():
            die("用法: teamctl human agent 人员任务编号 [--auto] [--detail 补充说明]")
        r = call(f"/api/human/tasks/{a.title}/agent", {"auto_submit": a.auto, "note": a.detail or ""})
        if not r.get("ok"):
            die(r.get("error", "提交失败"))
        print(f"已交给 Agent 代办（Agent 任务 #{r['agent_task']}，目录 {'、'.join(r['owns'])}）" + ("，完成后自动提交审核" if a.auto else "，完成后作为候选附件"))
        return
    d = call("/api/human/tasks")
    rows = [t for t in d["tasks"] if a.all or t["status"] not in ("approved", "rejected", "cancelled")]
    for t in rows:
        print(f"  #{t['id']:<3} [{t['status_label']}] {t['assignee_name']:<6} 审核 {t['reviewer_name']:<6} {t['title']}")
    if not rows:
        print("没有进行中的人员任务")


def cmd_todo(a):
    """需要我本人处理的事项(所有进行中项目): 人员任务、待审核成果、问题、待确认的前提约定、停止重试的 Agent 任务。"""
    d = call("/api/me/todo")
    if not d.get("ok"):
        die(d.get("error", "读取失败"))
    mark = {3: "!!", 2: "! ", 1: "  "}
    for x in d["items"]:
        due = time.strftime(" 截止 %m-%d %H:%M", time.localtime(x["due_ts"])) if x.get("due_ts") else ""
        block = f" · 阻塞 {x['blocking']} 个 Agent 任务" if x.get("blocking") else ""
        print(f"{mark.get(x['urgency'], '  ')} [{x['project']}] {x['label']}：{x['title']}（{x['action']}{due}{block}）")
    if not d["items"]:
        print("没有需要你本人处理的事项")


def cmd_contract(a):
    """前提约定: 上游先写下下游可依赖的接口/数据约定, 串行任务的下游不必等上游完成即可先行开工。"""
    if a.action == "list":
        d = call("/api/contracts?live=1" if not a.all else "/api/contracts")
        for c in d.get("contracts") or []:
            print(f"  #{c['id']:<3} [{c['state_label']}{'·默认生效' if c.get('by_default') else ''}] {c['kind_label']} #{c['task_id']} v{c['version']} {c['title']}")
        if not d.get("contracts"):
            print("没有生效中或待确认的前提约定")
        return
    if a.action == "propose":
        if not a.task or not a.body:
            die('用法: teamctl contract propose --task N [--human] --body "接口/文件/字段/数据格式" [--assume "假设"] [--title ...] [--as-agent]')
        r = call("/api/contracts", {"kind": "human" if a.human else "agent", "task_id": a.task, "title": a.title or "", "body": a.body,
                                    "assumptions": a.assume or [], "agent": a.as_agent,
                                    **({"default_hours": a.default_hours} if a.default_hours is not None else {})})
        if not r.get("ok"):
            die(r.get("error", "提交失败"))
        c = r["contract"]
        print(f"约定 #{c['id']} v{c['version']}：{c['state_label']}" + ("，下游可按约定先行开工" if c.get("effective") else "，等待上游负责人确认"))
        return
    if not a.id:
        die(f"用法: teamctl contract {a.action} 约定编号" + (' "原因"' if a.action == "reject" else ""))
    r = call(f"/api/contracts/{a.id}/{a.action}", {"note": a.text or "", "agent": a.as_agent})
    if not r.get("ok"):
        die(r.get("error", "操作失败"))
    print(f"约定 #{a.id}：{r['contract']['state_label']}")


def cmd_paper(a):
    """协同科研写作: 查看我负责的论文章节、拉取正文与写作要点、以本人 Agent 身份提交草稿或润色稿。
    Agent 稿件只作为建议, 由章节负责人在网页或工作台核对后采纳; 人工撰写的章节不接收 Agent 稿件。"""
    if a.action in ("show", "pull", "draft") and not (a.id and str(a.id).isdigit()):
        die(f"用法: teamctl paper {a.action} 章节编号" + (" 文件.md [--polish] [--note 说明]" if a.action == "draft" else ""))
    if a.action == "draft":
        if not a.file or not os.path.isfile(a.file):
            die("请给出草稿文件路径: teamctl paper draft 章节编号 文件.md")
        with open(a.file, encoding="utf-8") as fh:
            text = fh.read()
        r = call(f"/api/papers/sections/{a.id}/suggestions", {"content": text, "agent": True, "polish": a.polish, "note": a.note or ""})
        if not r.get("ok"):
            die(r.get("error", "提交失败"))
        print(f"已提交{'润色稿' if a.polish else '草稿'}建议 #{r['suggestion_id']}，等待负责人核对采纳")
        for w in r.get("warnings") or []:
            print("  请核对: " + w)
        return
    if a.action in ("show", "pull"):
        d = call(f"/api/papers/sections/{a.id}")
        if not d.get("ok"):
            die(d.get("error", "读取失败"))
        s, p = d["section"], d["paper"]
        if a.action == "pull":
            path = a.file or os.path.join("paper", f"{s['id']}-{re.sub(r'[^0-9A-Za-z一-鿿_-]+', '_', s['title'])[:40]}.md")
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(s["content"] or "")
            print(f"已写入 {path}（第 {s['rev']} 版，{s['words']} 字）")
            return
        print(f"论文: {p['title']} · {p['kind_label']}{' · ' + p['venue'] if p['venue'] else ''}")
        print(f"章节 #{s['id']} {s['title']} · {s['mode_label']} · {s['status_label']} · 负责人 {s['owner_name']} · 第 {s['rev']} 版 {s['words']} 字")
        if s["brief"]:
            print("写作要点: " + s["brief"])
        if d["deps"]:
            print("依赖章节: " + "、".join(f"{x['title']}({x['status_label']})" for x in d["deps"]))
        if s["missing_refs"]:
            print("文献库中没有: " + "、".join(s["missing_refs"]))
        refs = d.get("refs") or []
        if refs:
            print("文献库（只能引用已核实的 key，格式 [@key]）:")
            for r in refs:
                print(f"  [{'已核实' if r['verified'] else '待核实·不可引用'}] {r['key']}: {r['authors'][:60]}. {r['title'][:90]}. {r['venue']} {r['year']}")
        outs = [o["path"] for o in d.get("outputs") or [] if o.get("kind") != "other"]
        if outs:
            print("实验与分析结果（数值只能取自这些文件，先 teamctl pull）:")
            for o in outs[:40]:
                print("  " + o)
        for w in d.get("work") or []:
            if w.get("category") != "writing":
                print(f"支撑本章的工作: {w['title']} · {w['status_label']}")
        print("-" * 40)
        print(s["content"] or "（尚无正文）")
        return
    d = call("/api/papers/mine")
    if not d.get("ok"):
        die(d.get("error", "读取失败"))
    for s in d["sections"]:
        due = time.strftime(" 截止 %m-%d %H:%M", time.localtime(s["due_ts"])) if s.get("due_ts") else ""
        print(f"  #{s['id']:<4} [{s['status_label']}] {s['mode_label']:<10} {s['paper_title'][:20]} / {s['title']} · {s['words']} 字{due}")
    if not d["sections"]:
        print("没有分配给你、尚未定稿的论文章节")


def _member_id(name):
    """成员姓名或编号 -> 编号。"""
    if str(name).isdigit():
        return int(name)
    ms = (call("/api/issues/options") or {}).get("members", [])
    hit = [m for m in ms if m["name"] == name] or [m for m in ms if name in m["name"]]
    if len(hit) != 1:
        die(f"找不到唯一的成员「{name}」，可用编号代替：" + "、".join(f"{m['id']} {m['name']}" for m in ms))
    return hit[0]["id"]


def cmd_issue(a):
    """团队问题: 向成员或成员的 Agent 提问题, 处理提给自己的问题, 确认或退回自己提出的问题。
    --as-agent 表示以本人 Agent 的身份操作(本地 Agent 自动执行时使用)。"""
    agent = bool(a.as_agent)
    if a.action == "ask":
        a.text = a.text or a.id
        if not a.to or not a.text:
            die('用法: teamctl issue ask --to 张三 [--agent] "问题描述" [--task N] [--scope "PPT 第3页"]')
        body = {"to": _member_id(a.to), "to_agent": a.agent, "body": a.text, "agent": agent}
        if a.task:
            body.update(scope_kind="task", task_id=a.task)
        elif a.scope:
            body.update(scope_kind="other", scope=a.scope)
        r = call("/api/issues", body)
        if not r.get("ok"):
            die(r.get("error", "提交失败"))
        i = r["issue"]
        print(f"已向 {i['assignee_label']} 提问题 #{i['id']}" + ("（相同问题刚刚已提过）" if r.get("duplicate") else ""))
        return
    if a.id and a.action != "ask" and not str(a.id).isdigit():
        die("问题编号应为数字")
    if a.action in ("resolve", "reopen", "close", "withdraw", "forward", "comment", "handoff"):
        if not a.id:
            die(f"用法: teamctl issue {a.action} 问题编号 [说明]")
        body = {"note": a.text or "", "agent": agent}
        if a.action == "forward":
            if not a.to:
                die("用法: teamctl issue forward 问题编号 --to 成员 [--agent] [说明]")
            body.update(to=_member_id(a.to), to_agent=a.agent)
        r = call(f"/api/issues/{a.id}/{a.action}", body)
        if not r.get("ok"):
            die(r.get("error", "操作失败"))
        print(f"问题 #{a.id}: {r['issue']['status_label']} · 接收方 {r['issue']['assignee_label']}")
        return
    if a.action == "show":
        if not a.id:
            die("用法: teamctl issue show 问题编号")
        d = call(f"/api/issues/{a.id}")
        if not d.get("ok"):
            die(d.get("error", "读取失败"))
        i = d["issue"]
        print(f"#{i['id']} [{i['status_label']}] {i['asker_label']} -> {i['assignee_label']}" + (f" · {i['scope_label']}" if i["scope_label"] else ""))
        print(i["body"])
        if i["resolution"]:
            print(f"\n处理说明（{i['resolver_label']}）：{i['resolution']}")
        for e in d["log"]:
            print(f"  {time.strftime('%m-%d %H:%M', time.localtime(e['ts']))} {e['actor_label']} {e['label']}" + (f"：{e['note']}" if e["note"] else ""))
        return
    d = call("/api/issues?box=" + {"list": "in", "in": "in", "out": "out", "open": "open", "all": "all"}[a.action])
    for i in d.get("issues", []):
        print(f"  #{i['id']:<4} [{i['status_label']}] {i['asker_label']} -> {i['assignee_label']}  {i['title']}")
    if not d.get("issues"):
        print("没有符合条件的问题")


def cmd_heartbeat(a):
    call("/api/me/activity", {"activity": a.text})


def ping(cfg, mode="cli", activity="", ver=None, accepting=None, node=None, state=None):
    """向 hub 报告本地端在线。失败静默(断网时不应拖垮命令), 返回是否成功。ver 默认报 teamctl 版本。"""
    try:
        payload = {"host": socket.gethostname(), "ver": ver or VERSION, "workdir": cfg["dir"],
                   "mode": mode, "activity": activity, 'accepting': accepting, 'node': node}
        if state is not None:
            payload['state'] = state
        r = call("/api/agent/ping", payload, cfg=cfg, quiet=True, tries=1, timeout=10)
        return bool(r and r.get("ok"))
    except Exception:  # noqa: BLE001
        return False


# ---------------- 自动更新 ----------------

TEAMAGENT_PKG_FILES = (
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
CLIENT_FILES = (
    "teamagent.ico", "forge_engine.py", "forge_runtime.py", "agent_design.py",
    "frontend-design.skill.zip", "agent_knowledge.py", "design-library.zip",
    "agent_memory.py", "agent_local.py", "agent_browser.py", "agent_skills.py",
    "agent_studio.py", "agent-studio.ui.zip", "THIRD_PARTY_NOTICES.md",
    "teamctl.py", "teamagent.py", *TEAMAGENT_PKG_FILES,
)
UPDATE_EVERY = 600   # 秒
LAST_UPDATE_ERROR = ""
NEEDS_EXE_MIGRATION = False
SWAP_PENDING = False
_EXE_SHA_CACHE = {}
SWAP_MAX_WAIT = 60


def _say(log, msg):
    """日志输出: 有 log 回调就用它; 否则尽力打印(pythonw 下 stdout 为 None, 不能抛异常)。"""
    try:
        if log:
            log(msg)
        elif sys.stdout:
            print(msg, flush=True)
    except Exception:  # noqa: BLE001
        pass


def is_frozen():
    """Return True when running from a compiled standalone executable (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def bundle_dir():
    """Return directory containing bundled read-only client assets (works in source & frozen EXE)."""
    from pathlib import Path
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def executable_sha256():
    """Return SHA-256 of the running standalone executable (cached by mtime/size), or "" if not frozen."""
    if not is_frozen():
        return ""
    path = sys.executable
    try:
        st = os.stat(path)
        key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
        cached = _EXE_SHA_CACHE.get(key)
        if cached:
            return cached
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(262144), b""):
                h.update(chunk)
        digest = h.hexdigest()
        _EXE_SHA_CACHE.clear()
        _EXE_SHA_CACHE[key] = digest
        return digest
    except OSError:
        return ""


def _parse_version(value):
    """'2.6.5' / 'v2.6.5-rc1' -> (2, 6, 5, 0); unparseable -> None."""
    import re
    m = re.match(r"^\s*[vV]?(\d+(?:\.\d+){0,3})", str(value or ""))
    if not m:
        return None
    parts = [int(x) for x in m.group(1).split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def _version_newer(remote, local):
    """True/False when both versions parse, None when the comparison is impossible."""
    r, l = _parse_version(remote), _parse_version(local)
    if r is None or l is None:
        return None
    return r > l


def local_client_version():
    try:
        from teamagent_pkg.config import AGENT_VERSION
        return str(AGENT_VERSION)
    except Exception:  # noqa: BLE001
        return VERSION


def _flag(value):
    return value is True or str(value).strip().lower() in ("1", "true", "yes", "on")


def release_needs_update(info, force=False):
    """Only update to a strictly newer server version; sha difference is the fallback; force skips the version gate."""
    if not isinstance(info, dict) or not info.get("available") or not info.get("sha256"):
        return False
    if executable_sha256().lower() == str(info["sha256"]).lower():
        return False
    if force or _flag(info.get("force")):
        return True
    newer = _version_newer(info.get("version"), local_client_version())
    return True if newer is None else newer


def exe_migration_message(cfg=None, notice=None):
    global NEEDS_EXE_MIGRATION
    NEEDS_EXE_MIGRATION = True
    hub = str((cfg or {}).get("hub") or "").rstrip("/")
    where = (hub + "/download/teamagent/windows") if hub else "工作台「个人接入与客户端下载」页面"
    msg = ("服务端已切换为单文件桌面端 TeamAgent.exe，源码版客户端不再自动更新。"
           "下一步：请打开 " + where + " 下载 TeamAgent.exe，下载后直接双击运行（原 ~/.teamhub 配置会自动保留）。")
    if notice and str(notice).strip() not in msg:
        msg = str(notice).strip() + "\n" + msg
    return msg


def install_dir_permission_message(path):
    return ("没有写入权限：" + str(path) + "。下一步：请把 TeamAgent 放到可写目录"
            "（例如 桌面 或 %LOCALAPPDATA%\\TeamAgent）后重新运行，或右键“以管理员身份运行”。")


def update_log_path():
    home = os.path.join(os.path.expanduser("~"), ".teamhub")
    try:
        os.makedirs(home, exist_ok=True)
    except OSError:
        home = tempfile.gettempdir()
    return os.path.join(home, "client-update.log")


def build_swap_script(max_wait=None):
    """Pure-ASCII cmd script; every path comes from env vars (TA_SRC/TA_DST/TA_PID/TA_LOG/TA_ARGS)
    so Chinese or space-containing paths never pass through the OEM code page.
    ping is used instead of timeout because timeout fails without a console / with redirected stdin."""
    tries = int(max_wait or SWAP_MAX_WAIT)
    lines = [
        "@echo off",
        "setlocal EnableExtensions",
        ":wait",
        'tasklist /FI "PID eq %TA_PID%" 2>nul | find "%TA_PID%" >nul',
        "if not errorlevel 1 (ping -n 2 127.0.0.1 >nul & goto wait)",
        "set /a TA_TRY=0",
        ":move",
        'move /Y "%TA_SRC%" "%TA_DST%" >nul 2>&1',
        "if not errorlevel 1 goto launch",
        "set /a TA_TRY+=1",
        "if %TA_TRY% GEQ " + str(tries) + " goto fail",
        "ping -n 2 127.0.0.1 >nul",
        "goto move",
        ":fail",
        '>>"%TA_LOG%" echo %DATE% %TIME% TeamAgent swap failed after %TA_TRY% tries, old exe kept',
        'del /F /Q "%TA_SRC%" >nul 2>&1',
        ":launch",
        'if defined TA_ARGS (start "" "%TA_DST%" %TA_ARGS%) else (start "" "%TA_DST%")',
        'del "%~f0" >nul 2>&1',
    ]
    return "\r\n".join(lines) + "\r\n"


def selfupdate_binary(cfg, log=None, force=False):
    """Download and verify a newer TeamAgent.exe from Hub and stage a swap-and-relaunch."""
    global LAST_UPDATE_ERROR, SWAP_PENDING
    LAST_UPDATE_ERROR = ""
    if not is_frozen() or os.name != "nt" or cli_artifact()[0]:
        return []
    info = call("/client/release", cfg=cfg, quiet=True, tries=2)
    if not isinstance(info, dict) or not info.get("available") or not info.get("sha256"):
        LAST_UPDATE_ERROR = "服务端暂未发布新版可执行程序"
        return []
    if not release_needs_update(info, force=force):
        return []
    want_sha = str(info["sha256"]).lower()
    exe_path = os.path.abspath(sys.executable)
    exe_dir = os.path.dirname(exe_path)
    dl_path = info.get("download_url") or "/download/teamagent/windows"
    tmp_exe = os.path.join(exe_dir, f".TeamAgent-update-{os.getpid()}.exe.new")
    try:
        _say(log, "正在下载新版 TeamAgent 客户端…")
        data = call(dl_path, cfg=cfg, raw=True, quiet=True, tries=2, timeout=180)
        if not data or len(data) < 65536 or data[:2] != b"MZ":
            raise ValueError("下载的客户端可执行文件格式无效")
        if hashlib.sha256(data).hexdigest().lower() != want_sha:
            raise ValueError("客户端安装包 SHA-256 校验失败，已放弃更新")
        try:
            with open(tmp_exe, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
        except PermissionError:
            raise ValueError(install_dir_permission_message(exe_dir)) from None
        updater_bat = os.path.join(tempfile.gettempdir(), f"teamagent-swap-{os.getpid()}.cmd")
        with open(updater_bat, "w", encoding="ascii", newline="") as fh:
            fh.write(build_swap_script())
        env = dict(os.environ, TA_SRC=tmp_exe, TA_DST=exe_path, TA_PID=str(os.getpid()), TA_LOG=update_log_path())
        args = subprocess.list2cmdline(sys.argv[1:])
        if args:
            env["TA_ARGS"] = args
        else:
            env.pop("TA_ARGS", None)
        subprocess.Popen(
            ["cmd.exe", "/c", updater_bat], env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=0x00000008 | 0x00000200 | getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        SWAP_PENDING = True
        _say(log, "新版客户端校验通过，退出后将自动替换并重启")
        return [os.path.basename(exe_path)]
    except Exception as e:  # noqa: BLE001
        with_suppress_remove(tmp_exe)
        LAST_UPDATE_ERROR = f"TeamAgent.exe: {e}" if isinstance(e, ValueError) else f"TeamAgent.exe: {type(e).__name__}: {e}"
        _say(log, "自动更新失败: " + LAST_UPDATE_ERROR)
        return []

def selfupdate(cfg, restart=False, log=None):
    global LAST_UPDATE_ERROR
    if is_frozen():
        return selfupdate_binary(cfg, log=log)
    lock = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.client-update.lock')
    try:
        if os.path.exists(lock) and time.time()-os.path.getmtime(lock)>900:
            os.remove(lock)
        fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        os.close(fd)
    except FileExistsError:
        LAST_UPDATE_ERROR='另一个客户端正在更新，请稍后重试'
        return []
    except PermissionError:
        LAST_UPDATE_ERROR=install_dir_permission_message(os.path.dirname(lock))
        _say(log, '自动更新失败: '+LAST_UPDATE_ERROR)
        return []
    try:
        return _selfupdate(cfg,restart,log)
    finally:
        with_suppress_remove(lock)


def ensure_shortcut_icon(shortcut=None):
    """Repair only the existing TeamAgent shortcut's icon, preserving launch arguments."""
    if os.name!='nt':return False
    icon=str(bundle_dir() / 'teamagent.ico')
    if not os.path.isfile(icon):return False
    script="""$ErrorActionPreference='Stop'
$linkPath=$env:TEAMAGENT_ICON_LINK
if (-not $linkPath) {$linkPath=Join-Path ([Environment]::GetFolderPath('Desktop')) 'TeamAgent.lnk'}
if (-not (Test-Path -LiteralPath $linkPath)) {exit 0}
$shell=New-Object -ComObject WScript.Shell
$link=$shell.CreateShortcut($linkPath)
$wanted=$env:TEAMAGENT_ICON_FILE+',0'
if ($link.IconLocation -ne $wanted) {$link.IconLocation=$wanted;$link.Save()}
"""
    env=dict(os.environ,TEAMAGENT_ICON_FILE=icon,TEAMAGENT_ICON_LINK=str(shortcut or ''))
    try:
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(script.encode('utf-16-le')).decode('ascii')],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        return result.returncode==0
    except (OSError,subprocess.SubprocessError):return False


def validate_asset(name,data):
    if name=='teamagent.ico':
        import struct
        if len(data)<22 or data[:4]!=b'\x00\x00\x01\x00':raise ValueError('图标格式无效')
        count=struct.unpack_from('<H',data,4)[0]
        if not 1<=count<=16 or len(data)>1024*1024 or len(data)<6+16*count:raise ValueError('图标目录无效')
        for i in range(count):
            size,offset=struct.unpack_from('<II',data,6+16*i+8)
            if not size or offset<6+16*count or offset+size>len(data):raise ValueError('图标数据范围无效')
        return
    if name.endswith('.py'):
        compile(data.decode('utf-8-sig'),name,'exec')
        return
    if name.endswith('.md'):
        data.decode('utf-8');return
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.namelist())!=len(set(z.namelist())) or sum(x.file_size for x in z.infolist())>6*1024*1024:
            raise ValueError('组件包过大或有重复文件')
        source=json.loads(z.read('SOURCE.json'))
        if name=='frontend-design.skill.zip':
            expected=source.get('sha256',{})
        elif name=='design-library.zip':
            expected={n:h for item in source['sources'] for n,h in item['sha256'].items()}
        elif name=='agent-studio.ui.zip':
            expected=source.get('sha256',{})
            base={'index.html','app.js','style.css'}
            if not base<=set(expected)<=base|{'theme-init.js'}:raise ValueError('工作台资源清单不符')
        else:raise ValueError('未知组件包')
        if set(z.namelist())!=set(expected)|{'SOURCE.json'}:raise ValueError('组件包文件清单不符')
        for item,want in expected.items():
            if item.startswith(('/',chr(92))) or '..' in item.replace(chr(92),'/').split('/') or ':' in item or sha(z.read(item))!=want:
                raise ValueError('组件来源校验失败')


def _selfupdate(cfg, restart=False, log=None):
    """对照 hub 的 /client/manifest 更新执行端及设计组件，也安装缺失的新文件。
    校验 sha256 + 能编译才替换(临时文件 + os.replace, 旧文件留 .bak)。返回已更新的文件名列表,
    任何错误都保留旧文件并返回 []。restart=True 且 teamctl.py 自身被更新时, 重启当前进程。"""
    global LAST_UPDATE_ERROR
    LAST_UPDATE_ERROR = ""
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        m = call("/client/manifest", cfg=cfg, quiet=True, tries=2)
        if not isinstance(m, dict):
            LAST_UPDATE_ERROR = "取不到更新清单"
            return []
        files = m.get("files")
        pkg = m.get("package")
        if (m.get("package_type") == "exe" or (isinstance(pkg, dict) and pkg.get("package_type") == "exe")
                or (isinstance(files, dict) and not files)):
            LAST_UPDATE_ERROR = exe_migration_message(cfg, m.get("migration_notice"))
            _say(log, LAST_UPDATE_ERROR)
            return []
        if not isinstance(files, dict):
            LAST_UPDATE_ERROR = "取不到更新清单"
            return []
        if set(CLIENT_FILES)-set(files):
            raise ValueError('更新清单缺少客户端组件，未修改本地文件')
        staged = []
        for name in CLIENT_FILES:
            want = files.get(name)
            path = os.path.join(here, name)
            if not want:
                continue
            try:
                if os.path.isfile(path):
                    with open(path,'rb') as fh:
                        if sha(fh.read()) == want:
                            continue
                data = call("/" + name, cfg=cfg, raw=True, quiet=True, tries=3)
                if not data or sha(data) != want:
                    raise ValueError(f"{name} 下载内容的校验值与清单不符, 整批更新已放弃")
                validate_asset(name,data)
                staged.append((name,path,data))
            except Exception as e:
                LAST_UPDATE_ERROR = f"{name}: {type(e).__name__}: {e}"
                _say(log, "自动更新失败: " + LAST_UPDATE_ERROR)
                return []
        # Fetch and validate the whole dependency set before replacing any files.
        updated, previous = [], {}
        try:
            for name,path,data in staged:
                previous[path] = None
                if os.path.isfile(path):
                    with open(path,'rb') as fh:
                        previous[path] = fh.read()
                parent = os.path.dirname(path) or here
                os.makedirs(parent, exist_ok=True)
                fd, tmp = tempfile.mkstemp(prefix=os.path.basename(name) + ".", suffix=".new", dir=parent)
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(data)
                        fh.flush()
                        os.fsync(fh.fileno())
                    if os.path.isfile(path):
                        shutil.copy2(path, path + ".bak")
                    os.replace(tmp, path)
                except BaseException:
                    with_suppress_remove(tmp)
                    raise
                updated.append(name)
                _say(log, f"自动更新: {name} 已更新")
        except Exception:
            for path,data in previous.items():
                if data is None:
                    with_suppress_remove(path)
                else:
                    fd,tmp=tempfile.mkstemp(suffix='.rollback',dir=here)
                    with os.fdopen(fd,'wb') as fh:
                        fh.write(data)
                    os.replace(tmp,path)
            raise
        if restart and "teamctl.py" in updated:
            respawn()
            sys.exit(0)
        return updated
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        LAST_UPDATE_ERROR = f"{type(e).__name__}: {e}"
        _say(log, "自动更新失败: " + LAST_UPDATE_ERROR)
        return []


def with_suppress_remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def respawn(release=None):
    """用相同参数拉起一个独立的新进程(脱离当前控制台), 调用方随后自行退出。release: 先释放锁文件等资源。"""
    if release:
        try:
            release()
        except Exception:  # noqa: BLE001
            pass
    args = [sys.executable, os.path.abspath(sys.argv[0])] + sys.argv[1:]
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen(args, **kw)


def cli_dir():
    return os.path.join(HOME, "bin")


def install_cli():
    """桌面端启动时把自带的 teamctl.exe 放到 ~/.teamhub/bin 并加入用户 PATH，双击打开一次就能在终端使用。
    只改当前用户的 PATH，保留原有内容和类型。返回说明文字。"""
    src = os.path.join(str(bundle_dir()), "teamctl.exe")
    if os.name != "nt" or not is_frozen() or not os.path.isfile(src):
        return ""
    dst = os.path.join(cli_dir(), "teamctl.exe")
    os.makedirs(cli_dir(), exist_ok=True)
    with open(src, "rb") as fh:
        data = fh.read()
    same = False
    if os.path.isfile(dst):
        with open(dst, "rb") as fh:
            same = sha(fh.read()) == sha(data)
    if not same:
        with open(dst + ".new", "wb") as fh:
            fh.write(data)
        if os.path.exists(dst):
            try:
                os.replace(dst, dst + ".old")   # 正在运行的程序不能覆盖，但可以改名
            except OSError:
                pass
        os.replace(dst + ".new", dst)
    return "teamctl 已可用" if add_user_path(cli_dir()) else "teamctl 已可用，重新打开终端后生效"


def add_user_path(folder):
    """已在 PATH 中返回 True；新加入返回 False。"""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            value, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            value, kind = "", winreg.REG_EXPAND_SZ
        parts = [p for p in str(value).split(";") if p.strip()]
        if any(os.path.normcase(os.path.expandvars(p)).rstrip("\\") == os.path.normcase(folder).rstrip("\\") for p in parts):
            return True
        winreg.SetValueEx(key, "Path", 0, kind, ";".join(parts + [folder]))
    try:   # 通知系统刷新环境变量，新开的终端立即可用
        import ctypes
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 3000, None)
    except Exception:  # noqa: BLE001
        pass
    return False


def cli_artifact():
    """当前命令行的文件与下载地址；从源码运行时返回 (None, None)。桌面端 TeamAgent.exe 走自己的更新流程。"""
    if is_frozen():
        return (sys.executable, "windows") if os.path.basename(sys.executable).lower().startswith("teamctl") else (None, None)
    path = os.path.dirname(os.path.abspath(__file__))
    return (path, "pyz") if path.endswith(".pyz") else (None, None)


def update_cli(cfg, path, kind):
    info = call("/download/teamctl/info", cfg=cfg, quiet=True) or {}
    want = (info.get(kind) or {}).get("sha256")
    if not want:
        die("服务端暂未发布命令行更新")
    with open(path, "rb") as fh:
        if sha(fh.read()) == want:
            print(f"已是最新版 (teamctl {VERSION})")
            return
    data = call("/download/teamctl/" + kind, cfg=cfg, raw=True, timeout=180)
    if not data or sha(data) != want:
        die("下载内容校验失败，已保留当前版本")
    new, old = path + ".new", path + ".old"
    with open(new, "wb") as fh:
        fh.write(data)
    if os.path.exists(old):
        try:
            os.unlink(old)
        except OSError:
            pass
    os.replace(path, old)   # Windows 不能覆盖正在运行的程序，但可以改名
    os.replace(new, path)
    if os.name != "nt":
        os.chmod(path, 0o755)
    print(f"已更新到 {info.get('version') or '最新版'}，下次运行生效")


def cmd_update(a):
    cfg = load()
    path, kind = cli_artifact()
    if path:
        return update_cli(cfg, path, kind)
    up = selfupdate(cfg)
    if up:
        print("已更新: " + ", ".join(up) + "（下次运行生效）")
    elif LAST_UPDATE_ERROR:
        print("更新失败: " + LAST_UPDATE_ERROR)
        sys.exit(1)
    else:
        print(f"已是最新版 (teamctl {VERSION})")


def cmd_design_setup(a):
    """Install the reviewed official skill for manual Claude Code sessions."""
    try:
        from agent_design import install_manual_skill
        print('设计技能已接入：' + install_manual_skill(load()['dir']))
    except (ImportError, OSError, ValueError) as e:
        die('设计技能未安装，请先 teamctl update：'+str(e))


SKILL_MARK = "name: teamctl"


def cmd_skill(a):
    """把 teamctl 协作规范装成 Claude Code 技能: 默认装进工作目录, --global 装到 ~/.claude/skills 供所有目录使用。"""
    cfg = load()
    data = call("/skill/teamctl/SKILL.md", cfg=cfg, raw=True)
    if not data or SKILL_MARK.encode() not in data[:200]:
        die("中台没有返回技能文件, 请确认中台已更新")
    root = os.path.expanduser("~") if a.glob else cfg.get("team_root") or cfg["dir"]
    dest = os.path.join(root, ".claude", "skills", "teamctl", "SKILL.md")
    if os.path.exists(dest):
        old = open(dest, "rb").read()
        if old == data:
            print("技能已是最新: " + dest)
            return
        if SKILL_MARK.encode() not in old[:200] and not a.force:
            die("保留已有的同名自定义技能: " + dest + " (加 --force 覆盖)")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as fh:
        fh.write(data)
    print("技能已安装: " + dest + "\n在 Claude Code 里输入 /teamctl, 或直接说「领任务开工」即可使用。")


def cmd_daemon(a):
    """常驻后台: 每 30 秒心跳, 每分钟拉取一次云端代码, 每 10 分钟检查客户端更新。进程存在 = 本地端在线。"""
    cfg = load()
    lock = os.path.join(HOME, "daemon.pid")
    if os.path.exists(lock):  # 已有守护在跑就不重复启动
        try:
            old = int(open(lock).read().strip())
            if _alive(old) and old != os.getpid():
                print(f"守护进程已在运行 (pid {old})")
                return
        except ValueError:
            pass
    os.makedirs(HOME, exist_ok=True)
    open(lock, "w").write(str(os.getpid()))

    def release():
        try:
            if os.path.exists(lock) and open(lock).read().strip() == str(os.getpid()):
                os.remove(lock)
        except OSError:
            pass
    if sys.stdout:
        print(f"守护进程启动 pid={os.getpid()}，每 {a.interval} 秒心跳。Ctrl+C 退出。")
    n, last_check = 0, 0.0
    try:
        while True:
            try:
                cfg = load()
            except SystemExit:
                cfg = {}
            if not cfg.get("hub") or not cfg.get("token"):
                time.sleep(a.interval)
                continue
            studio_active = False
            try:
                lease=json.load(open(os.path.join(HOME,'studio-running.json'),encoding='utf-8'))
                studio_active=time.time()-lease['ts']<75 and _alive(lease['pid'])
            except (OSError,ValueError,KeyError):pass
            if not studio_active and time.time() - last_check >= UPDATE_EVERY:
                last_check = time.time()
                if "teamctl.py" in selfupdate(cfg, log=lambda m: None):
                    respawn(release)      # 先放锁再拉起新进程, 否则新进程会以为已有守护而退出
                    return
            ping(cfg, "daemon")
            n += 1
            if n % 2 == 0 and not studio_active:  # 每两次心跳顺带同步一次代码
                try:
                    cmd_pull(argparse.Namespace(quiet=True), cfg)
                except SystemExit:
                    pass
            time.sleep(a.interval)
    finally:
        release()


def _alive(pid):
    if os.name == "nt":
        import subprocess
        # 读字节再宽松解码: tasklist 按系统代码页(中文系统为 GBK)输出, Python 3.15 默认 UTF-8 模式下 text=True 会解码失败
        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or b""
        except (OSError, subprocess.SubprocessError):
            return False
        return str(pid).encode("ascii") in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def cmd_watch(a):
    """旧命令，等价于 daemon。"""
    a.interval = max(a.interval, 15)
    cmd_daemon(a)


def main():
    for stream in (sys.stdout, sys.stderr):  # Windows 默认 GBK, 统一成 UTF-8 防乱码和编码异常
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(prog="teamctl", description="TeamAgent 团队协作命令行", epilog="第一次使用：teamctl login → teamctl setup → teamctl run（或在你的 Agent 里说「领任务开工」）")
    p.add_argument("--version", action="version", version="teamctl " + version_display())
    sub = p.add_subparsers(dest="cmd", required=True)
    import teamctl_agents
    teamctl_agents.register(sub)
    s = sub.add_parser("login", help="在浏览器里确认登录"); s.add_argument("--hub", default=PUBLIC_HUB)
    s.add_argument("--token", default=""); s.add_argument("--install-code", default="")
    s.add_argument("--dir", default=os.path.join(os.path.expanduser("~"), "teamwork"), help="团队文件存放目录，默认 ~/teamwork"); s.set_defaults(f=cmd_login)
    sub.add_parser("pull").set_defaults(f=cmd_pull)
    sub.add_parser("update").set_defaults(f=cmd_update)
    sub.add_parser("design-setup").set_defaults(f=cmd_design_setup)
    s = sub.add_parser("skill", help="安装 Claude Code 技能"); s.add_argument("--global", dest="glob", action="store_true")
    s.add_argument("--force", action="store_true"); s.set_defaults(f=cmd_skill)
    sub.add_parser("next", help="领取下一项任务（JSON）").set_defaults(f=cmd_next)
    s = sub.add_parser("status", help="全队进度"); s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_status)
    s = sub.add_parser("tasks", help="我的任务；加编号看详情"); s.add_argument("id", nargs="?", type=int); s.add_argument("--all", action="store_true")
    s.add_argument("--status", choices=["todo", "doing", "review", "blocked", "done"]); s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_tasks)
    s = sub.add_parser("whoami", help="当前身份与工作目录"); s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_whoami)
    sub.add_parser("open", help="在浏览器打开工作台").set_defaults(f=cmd_open)
    s=sub.add_parser('projects');s.add_argument('--select');s.add_argument('--auto',action='store_true');s.set_defaults(f=cmd_projects)
    s=sub.add_parser('engine');g=s.add_mutually_exclusive_group();g.add_argument('--search');g.add_argument('--export');g.add_argument('--review');s.add_argument('--state',choices=['active','candidate','quarantined'],default='active');s.set_defaults(f=cmd_engine)
    sub.add_parser("deploy").set_defaults(f=cmd_deploy)
    s = sub.add_parser("progress"); s.add_argument("task", type=int); s.add_argument("percent", type=int)
    s.add_argument("--note"); s.add_argument("--status", choices=["todo", "doing", "review", "blocked"])
    s.set_defaults(f=cmd_progress)
    s = sub.add_parser("done"); s.add_argument("task", type=int); s.add_argument("--note"); s.set_defaults(f=cmd_done)
    s = sub.add_parser("push"); s.add_argument("--task", type=int, required=True); s.add_argument("-m", "--message")
    s.add_argument("--resolve", action="append", metavar="PATH", help="确认已核对冲突，按当前本地内容提交该路径")
    s.add_argument("--only", nargs="*"); s.set_defaults(f=cmd_push)
    s = sub.add_parser("log"); s.add_argument("text"); s.add_argument("--task", type=int); s.set_defaults(f=cmd_log)
    s = sub.add_parser("say"); s.add_argument("text"); s.add_argument("--ask", action="store_true"); s.set_defaults(f=cmd_say)
    s = sub.add_parser("human"); s.add_argument("action", nargs="?", choices=["list", "request", "agent"], default="list"); s.add_argument("title", nargs="?")
    s.add_argument("--auto", action="store_true", help="agent: Agent 完成后自动提交审核")
    s.add_argument("--detail"); s.add_argument("--role"); s.add_argument("--deliverable"); s.add_argument("--accept", action="append")
    s.add_argument("--files", type=int, default=0); s.add_argument("--task", type=int); s.add_argument("--all", action="store_true"); s.set_defaults(f=cmd_human)
    s = sub.add_parser("todo", help="需要我本人处理的事项"); s.set_defaults(f=cmd_todo)
    s = sub.add_parser("contract", help="前提约定: 让串行任务的下游按约定先行")
    s.add_argument("action", nargs="?", default="list", choices=["list", "propose", "agree", "reject", "withdraw"])
    s.add_argument("id", nargs="?"); s.add_argument("text", nargs="?"); s.add_argument("--task", type=int); s.add_argument("--human", action="store_true", help="上游是人员任务")
    s.add_argument("--title"); s.add_argument("--body"); s.add_argument("--assume", action="append"); s.add_argument("--default-hours", type=float)
    s.add_argument("--as-agent", action="store_true", help="以本人 Agent 的身份操作"); s.add_argument("--all", action="store_true"); s.set_defaults(f=cmd_contract)
    s = sub.add_parser("issue"); s.add_argument("action", nargs="?", default="list", choices=["list", "in", "out", "open", "all", "show", "ask", "resolve", "reopen", "close", "withdraw", "forward", "comment", "handoff"])
    s.add_argument("id", nargs="?"); s.add_argument("text", nargs="?"); s.add_argument("--to"); s.add_argument("--agent", action="store_true", help="提给/转给该成员的 Agent")
    s.add_argument("--as-agent", action="store_true", help="以本人 Agent 的身份操作"); s.add_argument("--task", type=int); s.add_argument("--scope"); s.set_defaults(f=cmd_issue)
    s = sub.add_parser("paper", help="协同科研写作: 我的章节、拉取正文、提交 Agent 草稿建议"); s.add_argument("action", nargs="?", default="list", choices=["list", "show", "pull", "draft"])
    s.add_argument("id", nargs="?"); s.add_argument("file", nargs="?"); s.add_argument("--polish", action="store_true", help="基于现有正文的润色稿")
    s.add_argument("--note"); s.set_defaults(f=cmd_paper)
    s = sub.add_parser("heartbeat"); s.add_argument("text"); s.set_defaults(f=cmd_heartbeat)
    s = sub.add_parser("daemon"); s.add_argument("--interval", type=int, default=30); s.set_defaults(f=cmd_daemon)
    s = sub.add_parser("watch"); s.add_argument("--interval", type=int, default=20); s.add_argument("--text", default="")
    s.set_defaults(f=cmd_watch)
    a = p.parse_args()
    if a.cmd not in ("login", "daemon", "watch", "update", "run", "doctor") and os.path.exists(CFG):
        try:  # 任何 teamctl 命令都顺带报一次到：AI 在用，就说明本地端活着
            ping(load(), "cli")
        except SystemExit:
            pass
    a.f(a)


if __name__ == "__main__":
    main()
