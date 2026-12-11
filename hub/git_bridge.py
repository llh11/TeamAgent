"""Direction 1: Git native bridge, per-task worktree mapping, and GitHub/GitLab/Gitee webhook sync."""
import contextlib
from datetime import datetime, timezone
import hashlib
import hmac
import itertools
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time

from flask import Blueprint, Response, g, request, send_file

import humans
import netguard
import repo
import object_blobs
import store
from auth import fail, member_required, ok
from shared.cpclient import current_site_url

bp = Blueprint("git_bridge", __name__)

PROVIDERS = ("github", "gitlab", "gitee")
DEFAULT_GIT_CONFIG = {
    "enabled": False,
    "provider": "github",
    "repo_url": "",
    "default_branch": "main",
    "webhook_secret": "",
    "sync_issues": True,
    "sync_prs": True,
    "sync_ci": True,
    "worktree_enabled": True,
    "allow_external_write": False,
    "connected_at": None,
    "disconnected_at": None,
    "external_mode": False,      # 第 26 步：外部仓库为主（任务分支、PR/MR、回链）
    "external_username": "",     # 通过 HTTPS 推送时的用户名（Gitee 等需要；GitHub/GitLab 可留空）
}
_SAFE_SLUG = re.compile(r"[^a-z0-9]+")


def _parse_event_ts(val, fallback=0.0):
    if val is None or val == "":
        return float(fallback or 0.0)
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    try:
        return float(s)
    except ValueError:
        pass
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s).astimezone(timezone.utc).timestamp()
    except ValueError:
        return float(fallback or 0.0)


def _json_obj(raw, default):
    if isinstance(raw, (dict, list)):
        return raw
    try:
        v = json.loads(raw or "")
        return v if isinstance(v, type(default)) else default
    except (TypeError, ValueError):
        return default


def _git_cfg():
    raw = store.conf().get("git_bridge")
    cfg = dict(DEFAULT_GIT_CONFIG)
    if isinstance(raw, dict):
        cfg.update(raw)
    return cfg


def _public_cfg(cfg):
    out = dict(cfg)
    secret = out.pop("webhook_secret", "")
    ext_tok = out.pop("external_token", "")
    out["has_webhook_secret"] = bool(secret)
    out["has_external_token"] = bool(ext_tok)
    out["external_token_tail"] = ext_tok[-4:] if ext_tok else ""   # 令牌只写不读，只显示末四位
    out['webhook_path'] = f"/api/git/webhook/{out['provider']}/{store.team_id()}/{store.project_id()}"
    return out


def task_branch_name(task_id, title=""):
    """Deterministic feature branch name for a task's isolated git worktree."""
    ascii_part = _SAFE_SLUG.sub("-", (title or "").lower()).strip("-")[:32]
    return f"task/{int(task_id)}-{ascii_part}" if ascii_part else f"task/{int(task_id)}"


@bp.get("/api/git/config")
@member_required()
def git_config_get():
    cfg = _git_cfg()
    return ok(config=_public_cfg(cfg), providers=list(PROVIDERS))


@bp.post("/api/git/config")
@member_required(admin=True, mcp=False)
def git_config_set():
    d = request.get_json(silent=True) or {}
    cfg = _git_cfg()
    if "provider" in d:
        prov = str(d["provider"] or "").strip().lower()
        if prov not in PROVIDERS:
            return fail(f"不支持的 Git 平台，可选: {', '.join(PROVIDERS)}")
        cfg["provider"] = prov
    if "repo_url" in d:
        url = str(d["repo_url"] or "").strip()
        if url:
            try:
                url = netguard.check(url)
            except ValueError as e:
                return fail("仓库地址无效：请填写可以从公网访问的 https 仓库地址")
        cfg["repo_url"] = url
    if "default_branch" in d:
        branch = str(d["default_branch"] or "main").strip()
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", branch) or ".." in branch:
            return fail("默认分支名格式无效")
        cfg["default_branch"] = branch
    if "external_username" in d:
        name = str(d["external_username"] or "").strip()
        if name and not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", name):
            return fail("推送用户名格式无效")
        cfg["external_username"] = name
    for flag in ("enabled", "sync_issues", "sync_prs", "sync_ci", "worktree_enabled", "allow_external_write", "external_mode"):
        if flag in d:
            if flag == "allow_external_write" and not isinstance(d[flag], bool):
                return fail("「允许回写到代码平台」的取值无效，请刷新页面后重试")
            cfg[flag] = bool(d[flag])
    if "external_token" in d and d["external_token"] is not None:
        cfg["external_token"] = str(d["external_token"]).strip()[:256]
    if "external_api_base" in d and d["external_api_base"] is not None:
        api_base = str(d["external_api_base"]).strip().rstrip("/")[:300]
        if api_base:
            try:
                api_base = netguard.check(api_base)
            except ValueError as e:
                return fail("代码平台接口地址无效：请填写可以从公网访问的 https 地址")
        cfg["external_api_base"] = api_base
    if cfg.get("enabled") and not cfg.get("connected_at"):
        cfg["connected_at"] = time.time()
        cfg["disconnected_at"] = None
    if d.get("rotate_secret"):
        cfg["webhook_secret"] = "whsec_" + secrets.token_hex(24)
    elif "webhook_secret" in d and str(d["webhook_secret"] or "").strip():
        cfg["webhook_secret"] = str(d["webhook_secret"]).strip()[:200]
    store.set_cfg("git_bridge", cfg)
    humans.audit("git.config", "git_bridge", _public_cfg(cfg))
    resp = _public_cfg(cfg)
    if d.get("rotate_secret"):
        resp["webhook_secret"] = cfg["webhook_secret"]
    return ok(config=resp)


@bp.post("/api/git/disconnect")
@member_required(admin=True)
def git_disconnect():
    """解除当前项目的 Git 接入，保留所有历史关联、投递日志与交付记录供只读查询。"""
    cfg = _git_cfg()
    now = time.time()
    cfg["enabled"] = False
    cfg["webhook_secret"] = ""
    cfg["disconnected_at"] = now
    store.set_cfg("git_bridge", cfg)
    humans.audit("git.disconnect", "git_bridge", {"provider": cfg["provider"], "repo_url": cfg["repo_url"], "disconnected_at": now})
    store.event(g.me["id"], "git_sync", "管理员已解除 Git 仓库接入（历史关联与交付记录保留可读）")
    return ok(config=_public_cfg(cfg), disconnected=True)


@bp.get("/api/git/worktrees")
@member_required()
def git_worktrees():
    """Return per-task isolated git branch & worktree allocation map."""
    cfg = _git_cfg()
    rows = store.rows(
        "SELECT id, title, status, assignee, owns, review_required, review_result FROM tasks ORDER BY id DESC LIMIT 200"
    )
    items = []
    for r in rows:
        try:
            owns = json.loads(r["owns"] or "[]")
        except ValueError:
            owns = []
        branch = task_branch_name(r["id"], r["title"])
        items.append({
            "task_id": r["id"],
            "title": r["title"],
            "status": r["status"],
            "assignee": r["assignee"],
            "branch": branch,
            "base_branch": cfg["default_branch"],
            "worktree_path": f".worktrees/task-{r['id']}",
            "owns": owns,
            "review_required": bool(r["review_required"]),
        })
    assignees = store.rows("SELECT id,name FROM members WHERE role IN ('admin','member') ORDER BY name") if g.me["role"] == "admin" else []
    return ok(worktrees=items, default_branch=cfg["default_branch"], repo_url=cfg["repo_url"], assignees=assignees)


def _git_versions(history):
    with store.tx() as db:
        files = [dict(row) for row in db.execute(
            'SELECT path,rev,sha,deleted,updated_at AS ts FROM files ORDER BY path'
        )]
        if not history:
            return [dict(file, rev=0) for file in files if not file['deleted']]
        changes = [dict(row) for row in db.execute(
            'SELECT id,path,rev,sha,deleted,ts FROM file_history ORDER BY rev,id'
        )]
    latest = {file['path']: file for file in changes}
    for file in files:
        previous = latest.get(file['path'])
        if not previous or any(previous[k] != file[k] for k in ('rev', 'sha', 'deleted')):
            changes.append(file)
    return sorted(changes, key=lambda file: file['rev'] or 0)


def _git_path(path):
    raw = path.encode('utf-8')
    quoted = bytearray(b'"')
    for byte in raw:
        if byte == 34 or byte == 92:
            quoted.append(92)
            quoted.append(byte)
        elif byte < 32 or byte >= 127:
            quoted.extend(f'\\{byte:03o}'.encode('ascii'))
        else:
            quoted.append(byte)
    quoted.append(34)
    return quoted


def _git_import_stream(stream, branch, versions, history):
    stream.write(b'feature done\n')
    with contextlib.closing(store.conn()) as db:
        for rev, rows in itertools.groupby(versions, key=lambda file: file['rev'] or 0):
            entries = {file['path']: file for file in rows}
            if any(repo.clean_path(path) != path or any(p.casefold() == '.git' for p in path.split('/'))
                   for path in entries):
                raise ValueError('仓库含有无法导出的 Git 路径')
            stamp = max(int(file['ts'] or 0) for file in entries.values())
            message = (f'TeamAgent revision {rev}' if history else 'TeamAgent workspace snapshot').encode()
            st = f'commit refs/heads/{branch}\ncommitter TeamAgent <bot@teamagents.top> {stamp} +0000\n'
            stream.write(st.encode())
            stream.write(f'data {len(message)}\n'.encode() + message + b'\n')
            for file in sorted(entries.values(), key=lambda file: not file['deleted']):
                path = _git_path(file['path'])
                if file['deleted']:
                    stream.write(b'D ' + path + b'\n')
                    continue
                if 'id' in file:
                    row = db.execute('SELECT sha,content FROM file_history WHERE id=?', (file['id'],)).fetchone()
                else:
                    row = db.execute(
                        'SELECT sha,content FROM files WHERE path=? AND sha IS ? AND deleted=0',
                        (file['path'], file['sha']),
                    ).fetchone()
                if row is None:
                    raise LookupError('导出期间仓库文件已变更，请重试')
                data = object_blobs.repo_content(row)
                stream.write(b'M 100644 inline ' + path + b'\n')
                stream.write(f'data {len(data)}\n'.encode() + data + b'\n')
            stream.write(b'\n')
    stream.write(b'done\n')
    stream.seek(0)


@bp.post("/api/git/export-bundle")
@member_required()
def git_export_bundle():
    """Export current files or the recorded project revisions as a native Git bundle."""
    history = request.args.get('history') == '1'
    if history and g.me['role'] != 'admin':
        return fail('只有团队管理员可以导出包含已删除文件的历史修订', 403)
    git_bin = shutil.which('git')
    if not git_bin:
        return fail('服务端未安装 git，无法导出 Git Bundle', 503)
    versions = _git_versions(history)
    if not versions:
        return fail('仓库尚无文件可导出')
    branch = _git_cfg().get('default_branch') or 'main'
    output = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    try:
        with tempfile.TemporaryDirectory(prefix='ta-git-bundle-') as directory, tempfile.TemporaryFile() as stream:
            bundle_path = os.path.join(directory, 'workspace.bundle')
            repo_dir = os.path.join(directory, 'repo')
            os.mkdir(repo_dir)
            subprocess.run([git_bin, 'init', '-b', branch], cwd=repo_dir, check=True,
                           capture_output=True, timeout=15)
            _git_import_stream(stream, branch, versions, history)
            subprocess.run([git_bin, 'fast-import', '--quiet'], cwd=repo_dir, stdin=stream,
                           check=True, capture_output=True, timeout=60)
            subprocess.run([git_bin, 'bundle', 'create', bundle_path, '--all'], cwd=repo_dir,
                           check=True, capture_output=True, timeout=60)
            with open(bundle_path, 'rb') as source:
                shutil.copyfileobj(source, output, length=1024 * 1024)
        size = output.tell()
        output.seek(0)
        response = send_file(output, mimetype='application/octet-stream', as_attachment=True,
                             download_name='teamagent-history.bundle' if history else 'teamagent-workspace.bundle')
        response.content_length = size
        response.headers['Cache-Control'] = 'no-store'
        return response
    except (LookupError, ValueError) as exc:
        output.close()
        return fail(str(exc), 409)
    except (subprocess.SubprocessError, OSError):
        output.close()
        return fail('Git Bundle 生成失败，请检查当前项目的仓库和分支配置', 500)


@bp.post("/api/git/mirror-bare")
@member_required(admin=True, mcp=False)
def git_mirror_bare():
    import projects
    from pathlib import Path

    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目处于只读状态", 409)
    mirror_root = os.environ.get("TEAMAGENT_GIT_MIRROR_DIRECTORY")
    if not mirror_root:
        return fail("原生 Git 镜像目录未配置", 503)
    git_bin = shutil.which("git")
    if not git_bin:
        return fail("服务端未安装 git", 503)
    versions = _git_versions(history=True)
    if not versions:
        return fail("仓库尚无文件可同步")
    branch = _git_cfg().get("default_branch") or "main"
    root = Path(mirror_root).resolve()
    target = root / store.team_id() / (store.project_id() + ".git")
    if not target.resolve().is_relative_to(root):
        return fail("镜像目录超出配置的存储根", 409)

    def run(directory, *args, stdin=None):
        return subprocess.run(
            [git_bin, *args], cwd=directory, stdin=stdin, check=True, capture_output=True, timeout=90,
        ).stdout

    try:
        with tempfile.TemporaryDirectory(prefix="ta-git-mirror-") as stage, tempfile.TemporaryFile() as stream:
            run(stage, "init", "--bare", "-b", branch)
            _git_import_stream(stream, branch, versions, True)
            run(stage, "fast-import", "--quiet", stdin=stream)
            ref = f"refs/heads/{branch}"
            head = run(stage, "rev-parse", ref).decode().strip()
            target.mkdir(parents=True, exist_ok=True)
            run(target, "init", "--bare", "-b", branch)
            if run(target, "rev-parse", "--is-bare-repository").strip() != b"true":
                return fail("目标目录不是 Git 裸仓库", 409)
            # Git updates its destination ref under lock and rejects non-fast-forward writes.
            run(target, "fetch", "--no-tags", "--no-write-fetch-head", stage, f"{ref}:{ref}")
    except (LookupError, ValueError) as error:
        return fail(str(error), 409)
    except subprocess.CalledProcessError:
        return fail("Git 镜像同步失败，请检查分支及是否可以快进", 409)
    except (subprocess.TimeoutExpired, OSError):
        return fail("Git 镜像存储不可用", 503)
    import humans

    humans.audit("git.bare_mirror", f"git:{branch}", {"head_sha": head, "revision": versions[-1]["rev"]})
    return ok(head_sha=head, branch=branch, repository=f"{store.team_id()}/{store.project_id()}.git")


def _verify_webhook(provider, secret, raw_body):
    if not secret:
        return False
    if provider == "github":
        sig = (request.headers.get("X-Hub-Signature-256") or "").strip()
        expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return bool(sig) and hmac.compare_digest(sig, expected)
    if provider == "gitlab":
        token = (request.headers.get("X-Gitlab-Token") or "").strip()
        return bool(token) and hmac.compare_digest(token, secret)
    if provider == "gitee":
        token = (request.headers.get("X-Gitee-Token") or "").strip()
        return bool(token) and hmac.compare_digest(token, secret)
    return False


def _extract_task_id(text):
    m = re.fullmatch(r'task/([1-9]\d*)(?:-[A-Za-z0-9._-]+)?', text or '')
    return int(m.group(1)) if m else None


def _repo_identity(url):
    from urllib.parse import urlsplit
    if not url:
        return ''
    try:
        parsed = urlsplit(str(url))
        path = re.split(r'/(?:-/)?(?:issues|pull|pulls|merge_requests)/', parsed.path, maxsplit=1)[0]
        return f"{parsed.netloc.lower()}/{path.strip('/').removesuffix('.git').lower()}" if parsed.netloc and path.strip('/') else ''
    except ValueError:
        return ''


@bp.post('/api/git/webhook/<provider>')
@bp.post('/api/git/webhook/<provider>/<team>/<project>')
def git_webhook(provider, team='legacy', project='default'):
    """Verify the selected project's provider and signing secret before synchronizing."""
    provider = provider.strip().lower()
    if provider not in PROVIDERS:
        return fail("不支持的 Git 平台", 404)
    if team != 'legacy':
        from accounts import team_alive
        if not re.fullmatch(r'[a-f0-9]{32}', team) or not team_alive(team):
            return fail('未找到 Webhook 配置', 404)
    with store.team_scope(team):
        if project != 'default' and (not re.fullmatch(r'[a-f0-9]{32}', project) or
                                     not store.row('SELECT id FROM projects WHERE id=?', (project,))):
            return fail('未找到 Webhook 配置', 404)
        with store.project_scope(project):
            return _sync_webhook(provider)


def _upsert_link(db, *, provider, kind, remote_id, task_id, state, url, now,
                 external_key="", repo_identity="", head_sha="", branch="", event_ts=0.0, meta=None):
    db.execute(
        "INSERT INTO git_task_links(provider,kind,remote_id,task_id,state,url,updated,external_key,repo_identity,head_sha,branch,event_ts,meta) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(provider,kind,remote_id) DO UPDATE SET "
        "task_id=excluded.task_id,state=excluded.state,url=excluded.url,updated=excluded.updated,"
        "external_key=excluded.external_key,repo_identity=excluded.repo_identity,head_sha=excluded.head_sha,"
        "branch=excluded.branch,event_ts=excluded.event_ts,meta=excluded.meta",
        (provider, kind, remote_id, task_id, state, url, now, external_key, repo_identity,
         head_sha, branch, float(event_ts or 0.0), json.dumps(meta or {}, ensure_ascii=False)),
    )


def _process_payload(provider, payload, cfg, delivery_id="", now=None):
    now = now or time.time()
    repo_obj = payload.get('repository') or payload.get('project') or {}
    source = _repo_identity(repo_obj.get('html_url') or repo_obj.get('web_url') or repo_obj.get('git_http_url')) if isinstance(repo_obj, dict) else ''
    expected = _repo_identity(cfg['repo_url'])

    # 1. Issue sync -> Task
    issue = payload.get("issue") or (payload.get("object_attributes") if payload.get("object_kind") == "issue" else None)
    if isinstance(issue, dict) and not issue.get('pull_request') and cfg.get('sync_issues'):
        action = str(payload.get("action") or issue.get("action") or "").lower()
        number = str(issue.get('number') or issue.get('iid') or '')
        title = str(issue.get("title") or "").strip()[:120]
        url = str(issue.get("html_url") or issue.get("url") or "")[:300]
        if provider == 'gitee' and (match := re.search(r"/issues/([A-Za-z0-9_-]+)/?$", url)):
            number = match[1]
        source = source or _repo_identity(url)
        if expected and source != expected:
            return None, ('Webhook 仓库与项目设置不符', 403)
        pattern = r"[A-Za-z0-9_-]{1,32}" if provider == 'gitee' else r"[0-9]{1,18}"
        if not re.fullmatch(pattern, number):
            return {'synced': 'ignored', 'event_type': 'issue'}, None
        if action not in ('opened', 'open', 'reopened', 'reopen', 'closed', 'close'):
            return {'synced': 'ignored', 'event_type': 'issue'}, None
        body = str(issue.get("body") or issue.get("description") or "")[:2000]
        tag = f"[{provider}#{number}]"
        state = 'closed' if action in ('closed', 'close') else 'open'
        ext_key = f"{provider}:{source or 'repo'}#{number}"
        remote_id = hashlib.sha256(f'{source}#{number}'.encode()).hexdigest()
        ev_ts = _parse_event_ts(payload.get("event_ts") or issue.get("updated_at") or issue.get("closed_at") or issue.get("created_at"), 0.0)
        with store.tx() as db:
            link = db.execute("SELECT * FROM git_task_links WHERE provider=? AND kind='issue' AND remote_id=?",
                              (provider, remote_id)).fetchone()
            if link and ev_ts > 0 and float(link['event_ts'] or 0) > ev_ts:
                return {'synced': 'stale_ignored', 'stale': True, 'task_id': link['task_id'], 'external_key': ext_key, 'event_type': 'issue', 'event_ts': ev_ts}, None
            old_task = db.execute('SELECT id FROM tasks WHERE id=?', (link['task_id'],)).fetchone() if link else None
            if not old_task and url:
                old_task = next((t for t in db.execute('SELECT id,detail FROM tasks WHERE title LIKE ?', (f'{tag} %',))
                                 if (t['detail'] or '').splitlines()[-1:] == [f'来源: {url}']), None)
            if not old_task and (state == 'closed' or not title):
                return {'synced': 'ignored', 'event_type': 'issue'}, None
            if not old_task:
                default_owns = json.dumps([f"issues/{provider}-{number}/"], ensure_ascii=False)
                tid = db.execute(
                    "INSERT INTO tasks(title, detail, status, priority, est_min, deps, owns, accept, created_at) "
                    "VALUES(?, ?, 'todo', 3, 30, '[]', ?, ?, ?)",
                    (f"{tag} {title}"[:120], f"{body}\n\n来源: {url}".strip(), default_owns, f"同步自 {provider} Issue #{number}", now),
                ).lastrowid
            else:
                tid = old_task['id']
            if not link or link['state'] != state or link['task_id'] != tid or (ev_ts > float(link['event_ts'] or 0)):
                _upsert_link(db, provider=provider, kind='issue', remote_id=remote_id, task_id=tid, state=state,
                             url=url, now=now, external_key=ext_key, repo_identity=source, event_ts=ev_ts,
                             meta={'number': number, 'title': title, 'delivery_id': delivery_id})
                db.execute('INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)',
                           (now, tid, 'git_sync', f"外部 Issue {ext_key} {'已关闭' if state == 'closed' else '已打开'}"))
        return {'synced': 'issue_closed' if state == 'closed' else 'issue_exists' if old_task else 'issue_created',
                'task_id': tid, 'external_key': ext_key, 'event_type': 'issue', 'event_ts': ev_ts}, None

    # 2. PR / MR sync -> External evidence bound to commit SHA (never overrides 2.6.4 acceptance gate)
    pr = payload.get("pull_request") or (payload.get("object_attributes") if payload.get("object_kind") == "merge_request" else None)
    if isinstance(pr, dict) and cfg.get('sync_prs'):
        action = str(payload.get("action") or pr.get("action") or "").lower()
        merged = bool(pr.get("merged")) or str(pr.get("state") or "").lower() == "merged"
        head = pr.get('head')
        head_ref = str((head.get('ref') if isinstance(head, dict) else '') or pr.get('source_branch') or '')
        head_sha = str((head.get('sha') if isinstance(head, dict) else '') or (pr.get('last_commit') or {}).get('id') or pr.get('head_sha') or '')[:64]
        pr_num = str(pr.get('number') or pr.get('iid') or '')
        pr_url = str(pr.get("html_url") or pr.get("url") or "")[:300]
        source = source or _repo_identity(pr_url)
        if expected and source != expected:
            return None, ('Webhook 仓库与项目设置不符', 403)
        tid = _extract_task_id(head_ref)
        remote_id = hashlib.sha256(f"{source}#{pr_num or pr_url or head_ref}".encode()).hexdigest()
        ext_key = f"{provider}:{source or 'repo'}!{pr_num or head_ref}"
        ev_ts = _parse_event_ts(payload.get("event_ts") or pr.get("updated_at") or pr.get("merged_at") or pr.get("closed_at") or pr.get("created_at"), 0.0)
        if tid and action:
            state = 'merged' if merged else action[:40]
            with store.tx() as db:
                if not db.execute("SELECT id FROM tasks WHERE id=? AND status!='cancelled'", (tid,)).fetchone():
                    return {'synced': 'ignored', 'event_type': 'pr'}, None
                link = db.execute("SELECT * FROM git_task_links WHERE provider=? AND kind='pr' AND remote_id=?",
                                  (provider, remote_id)).fetchone()
                if link and ev_ts > 0 and float(link['event_ts'] or 0) > ev_ts:
                    return {'synced': 'stale_ignored', 'stale': True, 'task_id': tid, 'external_key': ext_key, 'event_type': 'pr', 'event_ts': ev_ts}, None
                if not link or link['state'] != state or link['task_id'] != tid or (head_sha and link['head_sha'] != head_sha) or (ev_ts > float(link['event_ts'] or 0)):
                    _upsert_link(db, provider=provider, kind='pr', remote_id=remote_id, task_id=tid, state=state,
                                 url=pr_url, now=now, external_key=ext_key, repo_identity=source,
                                 head_sha=head_sha or (link['head_sha'] if link else ''), branch=head_ref, event_ts=ev_ts,
                                 meta={'number': pr_num, 'title': str(pr.get('title') or '')[:160], 'merged': merged, 'delivery_id': delivery_id})
                    db.execute('INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)',
                               (now, tid, 'git_pr', f"外部 PR/MR {ext_key} ({state} @ {(head_sha or '')[:8]}): {pr_url}"))
                if merged:   # 第 26 步：合并后任务标记为已合并
                    import git_external
                    git_external.mark_merged(db, tid, pr_url, now)
            return {'synced': 'pr_updated', 'task_id': tid, 'merged': merged, 'head_sha': head_sha,
                    'external_key': ext_key, 'event_type': 'pr', 'event_ts': ev_ts}, None

    # 3. CI Check / Status / Workflow / Pipeline sync -> Bound strictly to commit SHA
    check_run = payload.get("check_run")
    workflow_run = payload.get("workflow_run")
    if provider == 'gitlab' and payload.get('object_kind') == 'pipeline':
        pipeline = payload.get('object_attributes') or {}
        mr = payload.get('merge_request') or {}
        if isinstance(pipeline, dict) and pipeline.get('sha'):
            workflow_run = {
                'head_sha': pipeline['sha'],
                'head_branch': mr.get('source_branch') or pipeline.get('ref') if isinstance(mr, dict) else pipeline.get('ref'),
                'name': pipeline.get('name') or 'GitLab pipeline',
                'status': pipeline.get('status'),
                'html_url': pipeline.get('url'),
                'updated_at': pipeline.get('finished_at') or pipeline.get('updated_at'),
                'created_at': pipeline.get('created_at'),
            }
    is_status = isinstance(payload.get("sha"), str) and "state" in payload and "context" in payload
    if cfg.get('sync_ci', True) and (isinstance(check_run, dict) or isinstance(workflow_run, dict) or is_status):
        if isinstance(check_run, dict):
            head_sha = str(check_run.get("head_sha") or "")[:64]
            check_name = str(check_run.get("name") or "ci-check")[:80]
            ci_state = str(check_run.get("conclusion") or check_run.get("status") or "pending").lower()[:40]
            ci_url = str(check_run.get("html_url") or check_run.get("details_url") or "")[:300]
            head_ref = str((check_run.get("check_suite") or {}).get("head_branch") or "")
            ev_ts = _parse_event_ts(payload.get("event_ts") or check_run.get("completed_at") or check_run.get("started_at"), 0.0)
        elif isinstance(workflow_run, dict):
            head_sha = str(workflow_run.get("head_sha") or "")[:64]
            check_name = str(workflow_run.get("name") or "workflow")[:80]
            ci_state = str(workflow_run.get("conclusion") or workflow_run.get("status") or "pending").lower()[:40]
            ci_url = str(workflow_run.get("html_url") or "")[:300]
            head_ref = str(workflow_run.get("head_branch") or "")
            ev_ts = _parse_event_ts(payload.get("event_ts") or workflow_run.get("updated_at") or workflow_run.get("created_at"), 0.0)
        else:
            head_sha = str(payload.get("sha") or "")[:64]
            check_name = str(payload.get("context") or "ci")[:80]
            ci_state = str(payload.get("state") or "pending").lower()[:40]
            ci_url = str(payload.get("target_url") or "")[:300]
            branches = payload.get("branches") or []
            head_ref = str((branches[0].get("name") if branches and isinstance(branches[0], dict) else "") or "")
            ev_ts = _parse_event_ts(payload.get("event_ts") or payload.get("updated_at") or payload.get("created_at"), 0.0)
        source = source or _repo_identity(ci_url)
        if expected and source and source != expected:
            return None, ('Webhook 仓库与项目设置不符', 403)
        tid = _extract_task_id(head_ref)
        with store.tx() as db:
            if not tid and head_sha:
                pr_match = db.execute("SELECT task_id, branch FROM git_task_links WHERE provider=? AND kind='pr' AND head_sha=? ORDER BY updated DESC LIMIT 1",
                                      (provider, head_sha)).fetchone()
                if pr_match:
                    tid = pr_match['task_id']
                    head_ref = head_ref or pr_match['branch']
            if not tid or not db.execute("SELECT id FROM tasks WHERE id=? AND status!='cancelled'", (tid,)).fetchone():
                return {'synced': 'ignored', 'event_type': 'ci'}, None
            remote_id = hashlib.sha256(f"{source}:ci:{check_name}:{head_sha}".encode()).hexdigest()
            ext_key = f"{provider}:{source or 'repo'}:ci:{check_name}@{head_sha[:12]}"
            link = db.execute("SELECT * FROM git_task_links WHERE provider=? AND kind='ci' AND remote_id=?",
                              (provider, remote_id)).fetchone()
            if link and ev_ts > 0 and float(link['event_ts'] or 0) > ev_ts:
                return {'synced': 'stale_ignored', 'stale': True, 'task_id': tid, 'external_key': ext_key, 'event_type': 'ci', 'event_ts': ev_ts}, None
            _upsert_link(db, provider=provider, kind='ci', remote_id=remote_id, task_id=tid, state=ci_state,
                         url=ci_url, now=now, external_key=ext_key, repo_identity=source,
                         head_sha=head_sha, branch=head_ref, event_ts=ev_ts,
                         meta={'name': check_name, 'conclusion': ci_state, 'delivery_id': delivery_id})
            db.execute('INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)',
                       (now, tid, 'git_ci', f"外部 CI {check_name} @ {head_sha[:8]}: {ci_state}"))
        return {'synced': 'ci_updated', 'task_id': tid, 'head_sha': head_sha, 'ci_state': ci_state,
                'external_key': ext_key, 'event_type': 'ci', 'event_ts': ev_ts}, None

    return {'synced': 'ignored', 'event_type': 'unknown'}, None


def _sync_webhook(provider):
    cfg = _git_cfg()
    if not cfg.get('enabled') or cfg.get('provider') != provider or not cfg.get('webhook_secret'):
        return fail("当前项目尚未启用 Git Webhook 集成", 403)
    raw = request.get_data(cache=True) or b""
    if not _verify_webhook(provider, cfg["webhook_secret"], raw):
        return fail("Webhook 签名或令牌校验失败", 403)
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {}
        if not isinstance(payload, dict):
            raise ValueError('object required')
    except (ValueError, UnicodeError):
        return fail("Webhook JSON 格式无效", 400)

    hdr_did = (request.headers.get("X-GitHub-Delivery") or request.headers.get("X-Gitlab-Event-UUID")
               or request.headers.get("X-Gitee-Event-UUID") or "").strip()[:120]
    delivery_id = hdr_did or ("sha:" + hashlib.sha256(raw).hexdigest())
    now = time.time()

    # 幂等去重与并发投递保护：同一 delivery_id 只产生一次有效变更
    with store.tx() as db:
        existing = db.execute("SELECT delivery_id, status, task_id, external_key FROM git_webhook_deliveries WHERE delivery_id=?",
                              (delivery_id,)).fetchone()
        if existing and existing['status'] == 'processed':
            return ok(synced='duplicate', duplicate=True, delivery_id=delivery_id,
                      task_id=existing['task_id'], external_key=existing['external_key'])
        if not existing:
            db.execute(
                "INSERT INTO git_webhook_deliveries(delivery_id,provider,status,payload,attempts,created_at,updated_at) "
                "VALUES(?,?,'processing',?,1,?,?)",
                (delivery_id, provider, raw.decode('utf-8', 'replace')[:60000], now, now),
            )
        else:
            db.execute("UPDATE git_webhook_deliveries SET attempts=attempts+1, status='processing', updated_at=? WHERE delivery_id=?",
                       (now, delivery_id))

    result, err = _process_payload(provider, payload, cfg, delivery_id=delivery_id, now=now)
    if err:
        msg, code = err
        store.run("UPDATE git_webhook_deliveries SET status='failed', error=?, updated_at=? WHERE delivery_id=?",
                  (msg[:300], time.time(), delivery_id))
        return fail(msg, code)
    store.run(
        "UPDATE git_webhook_deliveries SET status='processed', event_type=?, task_id=?, external_key=?, event_ts=?, error='', updated_at=? WHERE delivery_id=?",
        (result.get('event_type', ''), result.get('task_id'), result.get('external_key', ''),
         float(result.get('event_ts') or 0.0), time.time(), delivery_id),
    )
    return ok(delivery_id=delivery_id, **result)


@bp.get("/api/git/links")
@member_required()
def git_links_list():
    """查询外部关联状态（支持按 task_id、稳定外部 ID external_key、kind 检索；解绑后仍可读历史）。"""
    tid = request.args.get("task_id", type=int)
    kind = (request.args.get("kind") or "").strip().lower()
    q = (request.args.get("q") or "").strip().lower()
    rows = store.rows("SELECT * FROM git_task_links ORDER BY updated DESC LIMIT 300")
    out = []
    for r in rows:
        if tid is not None and r["task_id"] != tid:
            continue
        if kind and r["kind"] != kind:
            continue
        hay = f"{r.get('external_key', '')} {r.get('url', '')} {r.get('branch', '')} {r.get('head_sha', '')}".lower()
        if q and q not in hay:
            continue
        item = dict(r)
        item["meta"] = _json_obj(r.get("meta"), {})
        out.append(item)
    return ok(links=out, config=_public_cfg(_git_cfg()))


@bp.post("/api/git/links/override")
@member_required(admin=True)
def git_link_override():
    """管理员手动纠正或绑定外部 Issue / PR / CI 关联链接。"""
    d = request.get_json(silent=True) or {}
    cfg = _git_cfg()
    provider = str(d.get("provider") or cfg.get("provider") or "github").strip().lower()
    kind = str(d.get("kind") or "").strip().lower()
    if provider not in PROVIDERS or kind not in ("issue", "pr", "ci"):
        return fail("provider 或 kind 参数无效")
    tid = d.get("task_id")
    if not isinstance(tid, int) or not store.row("SELECT id FROM tasks WHERE id=?", (tid,)):
        return fail("目标站内任务不存在", 404)
    ext_key = str(d.get("external_key") or "").strip()[:200]
    url = str(d.get("url") or "").strip()[:300]
    remote_id = str(d.get("remote_id") or "").strip()[:120]
    if not remote_id:
        if not ext_key and not url:
            return fail("请提供 remote_id、external_key 或 url")
        remote_id = hashlib.sha256((ext_key or url).encode("utf-8")).hexdigest()
    state = str(d.get("state") or "open").strip()[:40]
    branch = str(d.get("branch") or "").strip()[:120]
    head_sha = str(d.get("head_sha") or "").strip()[:64]
    now = time.time()
    with store.tx() as db:
        _upsert_link(
            db, provider=provider, kind=kind, remote_id=remote_id, task_id=tid, state=state,
            url=url, now=now, external_key=ext_key or f"{provider}:{kind}:{remote_id[:12]}",
            repo_identity=_repo_identity(url or cfg.get("repo_url", "")),
            head_sha=head_sha, branch=branch, event_ts=now,
            meta={"manual_override": True, "actor": g.me["id"], "note": str(d.get("note") or "")[:300]},
        )
    humans.audit("git.link.override", f"task:{tid}", {"provider": provider, "kind": kind, "remote_id": remote_id, "external_key": ext_key, "url": url})
    return ok(task_id=tid, remote_id=remote_id, external_key=ext_key)


@bp.get("/api/git/deliveries")
@member_required(admin=True)
def git_deliveries_list():
    rows = store.rows("SELECT delivery_id,provider,event_type,status,task_id,external_key,event_ts,error,attempts,created_at,updated_at FROM git_webhook_deliveries ORDER BY updated_at DESC LIMIT 100")
    return ok(deliveries=rows)


@bp.post("/api/git/deliveries/<delivery_id>/retry")
@member_required(admin=True)
def git_delivery_retry(delivery_id):
    """管理员重试失败或待处理的 Webhook 投递记录。"""
    row = store.row("SELECT * FROM git_webhook_deliveries WHERE delivery_id=?", (delivery_id,))
    if not row:
        return fail("投递记录不存在", 404)
    cfg = _git_cfg()
    if not cfg.get("enabled"):
        return fail("当前项目已解除 Git 接入，无法重试投递", 409)
    try:
        payload = json.loads(row["payload"] or "{}")
    except ValueError:
        return fail("原始投递载荷无法解析", 400)
    now = time.time()
    result, err = _process_payload(row["provider"], payload, cfg, delivery_id=delivery_id, now=now)
    if err:
        msg, code = err
        store.run("UPDATE git_webhook_deliveries SET status='failed', error=?, attempts=attempts+1, updated_at=? WHERE delivery_id=?",
                  (msg[:300], now, delivery_id))
        return fail(msg, code)
    store.run(
        "UPDATE git_webhook_deliveries SET status='processed', event_type=?, task_id=?, external_key=?, event_ts=?, error='', attempts=attempts+1, updated_at=? WHERE delivery_id=?",
        (result.get("event_type", ""), result.get("task_id"), result.get("external_key", ""),
         float(result.get("event_ts") or 0.0), now, delivery_id),
    )
    humans.audit("git.delivery.retry", f"delivery:{delivery_id}", {"task_id": result.get("task_id"), "synced": result.get("synced")})
    return ok(retried=True, delivery_id=delivery_id, **result)


def _external_comment_endpoint(provider, target_url, api_base=""):
    """Derive minimal comment API URL + headers spec for GitHub / GitLab / Gitee Issue or PR/MR."""
    import urllib.parse
    p = urllib.parse.urlsplit(str(target_url or "").strip())
    if p.scheme not in ("http", "https") or not p.netloc:
        return None, None
    segs = [s for s in p.path.split("/") if s]
    prov = str(provider or "github").strip().lower()
    if prov == "github" and len(segs) == 4 and segs[2] in ("issues", "pull") and segs[3].isdigit():
        base = (api_base or "https://api.github.com").rstrip("/")
        return f"{base}/repos/{segs[0]}/{segs[1]}/issues/{segs[3]}/comments", "github"
    if prov == "gitlab" and len(segs) >= 4 and segs[-1].isdigit() and segs[-2] in ("issues", "merge_requests"):
        proj_segs = [s for s in segs[:-2] if s != "-"]
        enc_proj = urllib.parse.quote("/".join(proj_segs), safe="")
        base = (api_base or f"{p.scheme}://{p.netloc}").rstrip("/")
        if not base.endswith("/api/v4"):
            base += "/api/v4"
        return f"{base}/projects/{enc_proj}/{segs[-2]}/{segs[-1]}/notes", "gitlab"
    if prov == "gitee" and len(segs) == 4 and segs[2] in ("issues", "pulls") and re.fullmatch(r"[A-Za-z0-9_-]+", segs[3]):
        base = (api_base or "https://gitee.com/api/v5").rstrip("/")
        kind = "issues" if segs[2] == "issues" else "pulls"
        return f"{base}/repos/{segs[0]}/{segs[1]}/{kind}/{segs[3]}/comments", "gitee"
    return None, None


def _post_external_comment(cfg, target_url, markdown):
    """Write structured acceptance summary back to GitHub/GitLab/Gitee when explicitly enabled."""
    import urllib.error
    import urllib.request
    token = str(cfg.get("external_token") or "").strip()
    if not cfg.get("enabled") or cfg.get("allow_external_write") is not True or not token or not target_url:
        return "recorded_local", ""
    if _repo_identity(target_url) != _repo_identity(cfg.get("repo_url")):
        return "write_failed", "回写目标与当前配置的仓库不匹配"
    api_url, prov = _external_comment_endpoint(cfg.get("provider", "github"), target_url, cfg.get("external_api_base", ""))
    if not api_url:
        return "write_failed", "无法从回链地址解析外部评论接口"
    try:
        safe_url = netguard.check(api_url)
    except ValueError as e:
        return "write_failed", f"外部回写地址未通过安全校验: {e}"
    headers = {"Content-Type": "application/json", "User-Agent": "TeamAgent/3.3.0"}
    if prov == "gitlab":
        headers["PRIVATE-TOKEN"] = token
    elif prov == "github":
        headers["Authorization"] = f"Bearer {token}"
        headers["Accept"] = "application/vnd.github+json"
    if not safe_url.startswith("https://"):
        return "write_failed", "外部回写需要 HTTPS"
    payload = {"body": markdown}
    if prov == "gitee":
        payload["access_token"] = token
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(safe_url, data=body, headers=headers, method="POST")
    try:
        with netguard.urlopen(req, timeout=12) as resp:
            if 200 <= resp.status < 300:
                return "written_external", ""
            return "write_failed", f"外部平台返回 HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        return "write_failed", f"外部平台拒绝回写 (HTTP {e.code})"
    except (urllib.error.URLError, OSError, ValueError):
        return "write_failed", "外部回写网络异常，请在平台核对评论后重试"


def _update_writeback(rec_id, cfg, body):
    import projects
    backlink = body["backlink"]
    targets = backlink.setdefault("targets", [{"url": backlink.get("url") or ""}])
    for target in targets:
        if target.get("status") == "written_external":
            continue
        # Honor a disconnect or settings change before sending the next comment.
        current_cfg = _git_cfg()
        if (current_cfg != cfg or not projects.execution_allowed(g.me["id"])
                or _delivery_evidence(body["task_id"])[2] != body["pull_request"]["head_sha"]):
            target.update(status="write_failed", error="项目状态、Git 接入设置或当前修订已变更，请重新核对")
            continue
        target["status"], target["error"] = _post_external_comment(cfg, target["url"], backlink["markdown"])
        target["attempts"] = int(target.get("attempts") or 0) + 1
        target["last_attempt_at"] = time.time()
        store.run("UPDATE git_delivery_records SET record_json=? WHERE id=?",
                  (json.dumps(body, ensure_ascii=False), rec_id))
    states = {target.get("status", "recorded_local") for target in targets}
    backlink["status"] = ("write_failed" if "write_failed" in states else
                          "written_external" if states == {"written_external"} else "recorded_local")
    backlink["error"] = "；".join(target["error"] for target in targets if target.get("error"))
    backlink.pop("started_at", None)
    store.run("UPDATE git_delivery_records SET backlink_status=?, record_json=? WHERE id=?",
              (backlink["status"], json.dumps(body, ensure_ascii=False), rec_id))
    return backlink


def _task_cost_breakdown(tid, pid, override=None):
    """Aggregate per-task full cost breakdown (model + compute + human review + wait + rework)."""
    import pilot
    ov = override or {}
    model_map = pilot._task_usage_cost_map()
    comp_map = pilot._task_compute_cost_map(pid)
    model_c = model_map.get(int(tid), pilot._opt_float(ov.get("model_cost_cny")))
    comp_c = comp_map.get(int(tid), pilot._opt_float(ov.get("compute_cost_cny")))
    rev_m = pilot._opt_float(ov.get("human_review_min"))
    wait_m = pilot._opt_float(ov.get("wait_min"))
    rb_m = pilot._opt_float(ov.get("rollback_min"))
    hourly = float(pilot._targets().get("hourly_rate_cny") or 120.0)
    human_min = (rev_m or 0.0) + (wait_m or 0.0) + (rb_m or 0.0)
    human_c = round(human_min / 60.0 * hourly, 4) if any(x is not None for x in (rev_m, wait_m, rb_m)) else None
    parts = [x for x in (model_c, comp_c, human_c) if x is not None]
    total_c = round(sum(parts), 4) if parts else None
    return {
        "model_cost_cny": model_c,
        "compute_cost_cny": comp_c,
        "human_review_min": rev_m,
        "wait_min": wait_m,
        "rollback_min": rb_m,
        "human_cost_cny": human_c,
        "total_cost_cny": total_c,
        "missing_fields": [name for name, amount in (
            ("model_cost_cny", model_c), ("compute_cost_cny", comp_c), ("human_review_min", rev_m),
            ("wait_min", wait_m), ("rollback_min", rb_m),
        ) if amount is None],
        "hourly_rate_cny": hourly,
        "unit": "CNY",
    }


@bp.post("/api/git/issues/bind-task")
@member_required()
def git_issue_bind_task():
    """从外部 GitHub/GitLab/Gitee Issue 绑定创建带结构化 accept_items 的研发任务。"""
    import projects
    import task_review
    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目未处于活动状态，无法创建绑定任务", 403)
    d = request.get_json(silent=True) or {}
    cfg = _git_cfg()
    provider = str(d.get("provider") or cfg.get("provider") or "github").strip().lower()
    if provider not in PROVIDERS:
        return fail("provider 仅支持 github / gitlab / gitee")
    issue_key = str(d.get("issue_key") or d.get("external_key") or "").strip()[:120]
    issue_url = str(d.get("issue_url") or d.get("url") or "").strip()[:500]
    title = str(d.get("title") or "").strip()[:120]
    if not issue_key or not title or not issue_url:
        return fail("请提供外部 Issue 链接、编号和任务标题")
    if (not cfg.get("enabled") or not cfg.get("repo_url") or provider != cfg.get("provider")
            or _repo_identity(issue_url) != _repo_identity(cfg["repo_url"])
            or not re.search(r"/issues/[A-Za-z0-9_-]+/?$", issue_url)):
        return fail("Issue 链接须属于此项目配置的 Git 仓库")
    if not _external_comment_endpoint(provider, issue_url)[0]:
        return fail("外部 Issue 地址格式与所选平台不符")
    try:
        items = task_review.normalize_accept_items(d.get("accept_items") or [])
    except ValueError as e:
        return fail(str(e))
    if not any(item.get("required") for item in items):
        return fail("请填写至少一条必验项")
    raw_owns = d.get("owns") or []
    if not isinstance(raw_owns, list):
        return fail("owns 必须是项目路径数组")
    owns = [repo.clean_path(str(path).strip()) for path in raw_owns]
    if not all(owns):
        return fail("owns 包含无效路径")
    if g.me["role"] != "admin":   # 非管理员只能声明本人已分配任务覆盖的目录
        granted = []
        for r in store.rows("SELECT owns FROM tasks WHERE assignee=? AND status NOT IN ('done','cancelled')", (g.me["id"],)):
            granted += [o for o in _json_obj(r["owns"], []) if isinstance(o, str)]
        if any(not granted or not repo.owns_ok(o, granted) for o in owns):
            return fail("owns 超出本人有权限的目录", 403)
    assignee = d.get("assignee")
    if assignee is not None:
        try:
            assignee = int(assignee)
        except (ValueError, TypeError):
            return fail("assignee 必须为成员 ID")
    else:
        assignee = g.me["id"]
    if assignee != g.me["id"] and g.me["role"] != "admin":
        return fail("只有管理员可以指派其他成员", 403)
    try:
        priority = max(1, min(10, int(d.get("priority") or 5)))
    except (ValueError, TypeError):
        return fail("priority 必须为整数")
    now = time.time()
    number = issue_url.rstrip("/").rsplit("/", 1)[-1]
    identity = _repo_identity(issue_url)
    remote_id = hashlib.sha256(f'{identity}#{number}'.encode()).hexdigest()
    with store.tx() as db:
        if not db.execute("SELECT id FROM members WHERE id=? AND role IN ('member','admin')", (assignee,)).fetchone():
            return fail("负责人不在当前团队", 404)
        current = db.execute(
            "SELECT l.task_id,l.state AS issue_state,t.status,t.assignee,t.accept,t.accept_items "
            "FROM git_task_links l JOIN tasks t ON t.id=l.task_id "
            "WHERE l.provider=? AND l.kind='issue' AND (l.remote_id=? OR l.url=?) ORDER BY l.updated DESC LIMIT 1",
            (provider, remote_id, issue_url),
        ).fetchone()
        webhook_draft = bool(current and current["status"] == "todo" and current["assignee"] is None
                             and (current["accept"] or "").startswith("同步自 ")
                             and not _json_obj(current["accept_items"], []))
        if current and not webhook_draft:
            return fail("该 Issue 已绑定任务", 409, task_id=current["task_id"])
        confirm = "pending" if store.get_cfg_in_tx(db, "require_owner_confirm", False) else "auto"
        data = (title, str(d.get("detail") or "")[:4000], assignee, priority, json.dumps(owns, ensure_ascii=False),
                str(d.get("accept") or "")[:1000], json.dumps(items, ensure_ascii=False), confirm)
        if webhook_draft:
            tid = current["task_id"]
            db.execute("UPDATE tasks SET title=?,detail=COALESCE(NULLIF(?,''),detail),assignee=?,priority=?,owns=?,"
                       "accept=?,accept_items=?,confirm_state=?,review_required=1 WHERE id=?", (*data, tid))
        else:
            tid = db.execute(
                "INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,accept_items,"
                "confirm_state,created_at,review_required) VALUES(?,?,?,'todo',?,30,'[]',?,?,?,?,?,1)",
                (*data, now),
            ).lastrowid
        db.execute(
            "INSERT INTO git_task_links(provider,kind,remote_id,task_id,state,url,updated,external_key,repo_identity,event_ts,meta) "
            "VALUES(?, 'issue', ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(provider,kind,remote_id) DO UPDATE SET task_id=excluded.task_id,url=excluded.url,updated=excluded.updated,external_key=excluded.external_key",
            (provider, remote_id, tid, current["issue_state"] if current else "open",
             issue_url, now, issue_key, identity, 0,
             json.dumps({"title": title, "number": number}, ensure_ascii=False)),
        )
        db.execute("INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)",
                   (now, g.me["id"], tid, "git_issue_bind", f"外部 Issue {issue_key} 绑定创建研发任务 #{tid}: {title}"[:500]))
    humans.audit("git.issue.bind", f"task:{tid}", {"provider": provider, "issue_key": issue_key, "accept_items": len(items)})
    return ok(task_id=tid, issue_key=issue_key, issue_url=issue_url, accept_items=items, branch=task_branch_name(tid, title))


def _delivery_evidence(tid, db=None):
    sql = "SELECT * FROM git_task_links WHERE task_id=? ORDER BY updated DESC, remote_id DESC"
    rows = db.execute(sql, (tid,)).fetchall() if db else store.rows(sql, (tid,))
    links = [dict(r, meta=_json_obj(r["meta"], {})) for r in rows]
    issue = next((link for link in links if link["kind"] == "issue"), None)
    pr = next((link for link in links if link["kind"] == "pr"), None)
    head_sha = (pr or {}).get("head_sha") or ""
    checks = [
        link for link in links if link["kind"] == "ci" and head_sha and link["head_sha"] == head_sha
        and link["provider"] == pr["provider"]
        and (not link["repo_identity"] or not pr["repo_identity"] or link["repo_identity"] == pr["repo_identity"])
    ]
    states = {link["state"] for link in checks}
    status = "none"
    if states & {"failure", "failed", "error", "timed_out"}:
        status = "failure"
    elif "success" in states and states <= {"success", "neutral", "skipped"}:
        status = "success"
    elif states:
        status = "pending"
    return issue, pr, head_sha, checks, status


@bp.post("/api/git/tasks/<int:tid>/signoff")
@member_required(mcp=False)
def git_task_signoff(tid):
    """人工终审签核：基于 2.6.4 验收结果、PR/CI 证据与全成本明细生成不可变交付记录，并在开启外部回写时回写原 Issue/PR。"""
    import projects
    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目未处于活动状态，无法签核", 409)
    t = store.row("SELECT * FROM tasks WHERE id=?", (tid,))
    if not t:
        return fail("任务不存在", 404)
    if t["assignee"] == g.me["id"]:
        return fail("需由独立审核人进行人工终审签核", 403)
    import enterprise_access
    signer_role = enterprise_access.role_for(g.me)
    if signer_role not in ("team_admin", "project_owner", "reviewer"):
        return fail("只有审核人、项目负责人或团队管理员可以终审签核", 403)
    if signer_role != "team_admin" and t["assignee"] and store.row(   # 对方签过我的任务，我就不能再签对方的任务
            "SELECT r.id FROM git_delivery_records r JOIN tasks x ON x.id=r.task_id "
            "WHERE r.signoff_by=? AND x.assignee=? LIMIT 1", (t["assignee"], g.me["id"])):
        return fail("不能与对方互相签核任务，请由第三位审核人或管理员签核", 403)
    review = _json_obj(t.get("review_result"), {})
    if t["status"] not in ("done", "review") or (t["status"] == "review" and review.get("verdict") != "pass"):
        return fail(
            "任务还没有通过验收（请先完成必验项检查并验收通过）",
            409,
            next_step="请先提交全部必验项对应的最新文件修订版与本轮检查记录并通过验收",
        )
    d = request.get_json(silent=True) or {}
    import pilot
    costs = d.get("costs", d)
    if not isinstance(costs, dict) or any(
        (amount := pilot._opt_float(costs[key])) is None or amount < 0
        for key in ("model_cost_cny", "compute_cost_cny", "human_review_min", "wait_min", "rollback_min")
        if costs.get(key) is not None
    ):
        return fail("成本和工时须填写非负数")
    evidence = _delivery_evidence(tid)
    issue_link, pr_link, head_sha, ci_links, ci_status = evidence
    if "head_sha" in d and d["head_sha"] != head_sha:
        return fail("签核修订与当前 PR/MR 的 head_sha 不一致", 409)
    branch = str(d.get("branch") or (pr_link or {}).get("branch") or task_branch_name(tid, t["title"]))
    if d.get("require_ci_pass") and ci_status != "success":
        return fail("当前提交的 CI 检查尚未全部通过，无法签核交付", 409, ci_status=ci_status, next_step="请等待当前提交的 CI 全部通过后重新签核")

    now = time.time()
    cfg = _git_cfg()
    pid = store.project_id()
    prev_count = store.row("SELECT COUNT(*) n FROM git_delivery_records WHERE project_id=?", (pid,))["n"]
    delivery_seq = int(prev_count or 0) + 1
    connected_at = cfg.get("connected_at")
    elapsed_sec = round(now - float(connected_at), 2) if connected_at else None
    backlink_url = (issue_link or {}).get("url") or (pr_link or {}).get("url") or ""
    hub_url = current_site_url(request.host_url).rstrip("/") + f"/app?team={store.team_id()}&project={pid}&ledger={tid}"
    cost_summary = _task_cost_breakdown(tid, pid, override=costs)
    def amount(field):
        return cost_summary[field] if cost_summary[field] is not None else "待采集"
    cost_line = (
        f"模型 {amount('model_cost_cny')} 元 · 算力 {amount('compute_cost_cny')} 元 · "
        f"人工复核 {amount('human_review_min')} 分钟 · 等待 {amount('wait_min')} 分钟 · "
        f"返工 {amount('rollback_min')} 分钟 · 已采集合计 {amount('total_cost_cny')} 元"
    )
    backlink_md = (
        f"TeamAgent 人工终审签核通过（交付序号 #{delivery_seq}）\n"
        f"- 站内任务：#{tid} {t['title']}\n"
        f"- 分支与提交：`{branch}` @ `{head_sha or 'N/A'}`\n"
        f"- CI 状态：`{ci_status}`（{len(ci_links)} 项检查）\n"
        f"- 审阅人：{g.me['name']}\n"
        f"- 全成本摘要：{cost_line}\n"
        f"- 验收摘要：{review.get('summary') or '审阅人已完成站内签核'}\n"
        f"- [中台交付核对单]({hub_url})\n"
    )
    target_urls = list(dict.fromkeys(link["url"] for link in (issue_link, pr_link) if link and link.get("url")))
    write_enabled = cfg.get("enabled") and cfg.get("allow_external_write") is True and cfg.get("external_token")
    if write_enabled and target_urls and not head_sha:
        return fail("收到 PR/MR 的代码修订后才可签核并外部回写", 409)
    if write_enabled and target_urls and (review.get("verdict") != "pass" or not review.get("digest")):
        return fail("外部回写须绑定已通过站内验收的修订", 409)
    bl_status = "writing" if write_enabled and target_urls else "recorded_local"
    record_body = {
        "schema_version": "3.3.0",
        "project_id": pid,
        "task_id": tid,
        "task_title": t["title"],
        "task_status": t["status"],
        "delivery_seq": delivery_seq,
        "elapsed_from_connect_sec": elapsed_sec,
        "external_issue": {"key": (issue_link or {}).get("external_key", ""), "url": (issue_link or {}).get("url", ""), "state": (issue_link or {}).get("state", "")},
        "pull_request": {"key": (pr_link or {}).get("external_key", ""), "url": (pr_link or {}).get("url", ""), "state": (pr_link or {}).get("state", ""), "branch": branch, "head_sha": head_sha},
        "ci_status": ci_status,
        "ci_checks": [{"key": c["external_key"], "name": c["meta"].get("name", ""), "state": c["state"], "head_sha": c["head_sha"], "url": c["url"]} for c in ci_links],
        "review": {"verdict": review.get("verdict", ""), "digest": review.get("digest", ""), "summary": review.get("summary", ""), "accept_items": _json_obj(t.get("accept_items"), [])},
        "cost_summary": cost_summary,
        "signoff": {"by": g.me["id"], "by_name": g.me["name"], "at": now, "note": str(d.get("note") or "")[:300]},
        "backlink": {"url": backlink_url, "hub_url": hub_url, "status": bl_status, "error": "", "started_at": now,
                     "markdown": backlink_md, "targets": [{"url": url} for url in target_urls]},
    }
    import task_review
    import tasks
    with store.tx() as db:
        locked = db.execute("SELECT * FROM tasks WHERE id=? FOR UPDATE", (tid,)).fetchone()
        if not locked or locked["status"] != t["status"] or locked["review_result"] != t["review_result"]:
            return fail("验收证据已变更，请重新打开核对单", 409)
        locked = dict(locked)
        executor = db.execute(
            "SELECT member_id FROM events WHERE task_id=? AND kind IN ('a2a_handoff','mcp_submit') ORDER BY id DESC LIMIT 1",
            (tid,),
        ).fetchone()
        if locked["assignee"] == g.me["id"] or (executor and executor["member_id"] == g.me["id"]):
            return fail("需由独立审核人进行人工终审签核", 403)
        if _delivery_evidence(tid, db) != evidence:
            return fail("外部修订或 CI 证据已变更，请重新打开核对单", 409)
        if db.execute("SELECT id FROM git_delivery_records WHERE task_id=? AND head_sha=? AND review_digest=?",
                      (tid, head_sha, review.get("digest", ""))).fetchone():
            return fail("当前修订已签核，可在交付核对单查看或重试回写", 409)
        if locked.get("review_required") or _json_obj(locked.get("accept_items"), []):
            approved, error, next_step, problems = task_review.approved_detail(db, locked)
            if not approved:
                return fail(error, 409, next_step=next_step, problems=problems)
        if locked["status"] == "review":
            db.execute("UPDATE tasks SET status='done',progress=100,finished_at=? WHERE id=?", (now, tid))
            tasks.queue_completion(db, tid, land_paper=True)
            record_body["task_status"] = "done"
        rec_id = db.execute(
        "INSERT INTO git_delivery_records(task_id,project_id,external_issue_key,external_issue_url,pr_key,pr_url,"
        "branch,head_sha,ci_status,ci_checks,review_digest,signoff_by,signoff_at,backlink_url,backlink_status,"
        "delivery_seq,record_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, pid, record_body["external_issue"]["key"], record_body["external_issue"]["url"],
         record_body["pull_request"]["key"], record_body["pull_request"]["url"], branch, head_sha, ci_status,
         json.dumps(record_body["ci_checks"], ensure_ascii=False), review.get("digest", ""), g.me["id"], now,
         backlink_url, bl_status, delivery_seq, json.dumps(record_body, ensure_ascii=False), now),
        ).lastrowid
        db.execute("INSERT INTO events(ts,member_id,task_id,kind,msg,payload) VALUES(?,?,?,?,?,?)",
                   (now, g.me["id"], tid, "human_approved", "独立人工终审签核",
                    json.dumps({"record_id": rec_id, "head_sha": head_sha, "human_approved": True})))
    if bl_status == "writing":
        bl_status = _update_writeback(rec_id, cfg, record_body)["status"]
    if t["status"] == "review":
        tasks.try_delivery(tid)
    humans.audit("pilot.git_delivery", f"task:{tid}", {"record_id": rec_id, "delivery_seq": delivery_seq, "head_sha": head_sha, "ci_status": ci_status, "backlink_status": bl_status, "elapsed_from_connect_sec": elapsed_sec})
    store.event(g.me["id"], "git_delivery", f"任务 #{tid} 完成人工终审签核并生成第 {delivery_seq} 份 Git 交付记录（#{rec_id}，回写={bl_status}）", tid)
    return ok(record_id=rec_id, delivery_seq=delivery_seq, backlink_status=bl_status, record=record_body)


@bp.post("/api/git/deliveries/<int:rec_id>/retry-writeback")
@member_required(admin=True, mcp=False)
def git_delivery_retry_writeback(rec_id):
    """重试失败的外部 Issue/PR 验收摘要回写。"""
    row = store.row("SELECT * FROM git_delivery_records WHERE id=?", (rec_id,))
    if not row:
        return fail("交付记录不存在", 404)
    import projects
    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目未处于活动状态，无法回写", 409)
    cfg = _git_cfg()
    if not cfg.get("enabled") or cfg.get("allow_external_write") is not True or not cfg.get("external_token"):
        return fail("请先启用外部回写并配置仓库评论令牌", 409)
    body = _json_obj(row.get("record_json"), {})
    bl = body.get("backlink") or {}
    target_url = bl.get("url") or row.get("backlink_url") or ""
    markdown = bl.get("markdown") or ""
    if not target_url or not markdown or not body.get("signoff"):
        return fail("该交付记录缺少回链地址或摘要正文", 400)
    if (body.get("review") or {}).get("verdict") != "pass" or not row.get("review_digest"):
        return fail("该记录缺少站内验收凭据，请重新核对后签核", 409)
    with store.tx() as db:
        if not row.get("head_sha") or _delivery_evidence(row["task_id"], db)[2] != row["head_sha"]:
            return fail("当前 PR/MR 修订与已签核修订不符，请重新核对", 409)
        task = db.execute("SELECT review_result FROM tasks WHERE id=?", (row["task_id"],)).fetchone()
        if not task or _json_obj(task["review_result"], {}).get("digest") != row["review_digest"]:
            return fail("当前站内验收凭据已变更，请重新核对", 409)
        current = db.execute("SELECT backlink_status,record_json,created_at FROM git_delivery_records "
                             "WHERE id=? FOR UPDATE", (rec_id,)).fetchone()
        body = _json_obj(current["record_json"], {})
        bl = body["backlink"]
        state = current["backlink_status"]
        stale = state == "writing" and time.time() - (bl.get("started_at") or current["created_at"]) > 300
        if state not in ("write_failed", "recorded_local") and not stale:
            return fail("此交付已回写或正在回写，请刷新核对单", 409)
        bl.update(status="writing", started_at=time.time())
        db.execute("UPDATE git_delivery_records SET backlink_status='writing',record_json=? WHERE id=?",
                   (json.dumps(body, ensure_ascii=False), rec_id))
    bl = _update_writeback(rec_id, cfg, body)
    bl_status, bl_err = bl["status"], bl["error"]
    humans.audit("git.delivery.retry_writeback", f"delivery_record:{rec_id}", {"status": bl_status, "error": bl_err})
    return ok(record_id=rec_id, backlink_status=bl_status, error=bl_err)


@bp.get("/api/git/tasks/<int:tid>/ledger")
@member_required()
def git_task_ledger(tid):
    """单任务交付核对单（Delivery Ledger）：一屏对齐原始 Issue、代码修订、CI 证据、人审签核与全成本明细。"""
    t = store.row("SELECT * FROM tasks WHERE id=?", (tid,))
    if not t:
        return fail("任务不存在", 404)
    pid = store.project_id()
    issue_link, pr_link, head_sha, ci_links, ci_status = _delivery_evidence(tid)
    files = [
        {"path": f["path"], "rev": f["rev"], "sha": f["sha"], "size": f["size"], "updated_at": f["updated_at"]}
        for f in store.rows("SELECT path,rev,sha,size,updated_at FROM files WHERE task_id=? AND deleted=0 ORDER BY path", (tid,))
    ]
    latest_del = store.row("SELECT * FROM git_delivery_records WHERE task_id=? ORDER BY id DESC LIMIT 1", (tid,))
    latest_rec = _json_obj(latest_del.get("record_json"), {}) if latest_del else {}
    review = _json_obj(t.get("review_result"), {})
    revision_changed = bool(latest_del and latest_del["head_sha"] != head_sha)
    review_changed = bool(latest_del and (latest_del["review_digest"] or "") != (review.get("digest") or ""))
    current_signoff = bool(latest_del and not (revision_changed or review_changed))
    cost = (latest_rec.get("cost_summary") if current_signoff else None) or _task_cost_breakdown(tid, pid)
    return ok(ledger={
        "task": {
            "id": t["id"],
            "title": t["title"],
            "status": t["status"],
            "assignee": t["assignee"],
            "owns": _json_obj(t.get("owns"), []),
            "accept": t.get("accept") or "",
            "accept_items": _json_obj(t.get("accept_items"), []),
        },
        "issue": {
            "key": (issue_link or {}).get("external_key", ""),
            "url": (issue_link or {}).get("url", ""),
            "state": (issue_link or {}).get("state", ""),
        },
        "revision": {
            "pr_key": (pr_link or {}).get("external_key", ""),
            "pr_url": (pr_link or {}).get("url", ""),
            "branch": (pr_link or {}).get("branch") or task_branch_name(tid, t["title"]),
            "head_sha": head_sha,
            "files": files,
        },
        "ci_evidence": {
            "status": ci_status,
            "checks": [{"key": c["external_key"], "name": c["meta"].get("name", ""), "state": c["state"], "head_sha": c["head_sha"], "url": c["url"]} for c in ci_links],
            "verification": review.get("verification") or [],
        },
        "human_signoff": {
            "review_verdict": review.get("verdict", ""),
            "review_summary": review.get("summary", ""),
            "signed_off": current_signoff,
            "record_id": latest_del["id"] if latest_del else None,
            "signed_head_sha": latest_del["head_sha"] if latest_del else None,
            "revision_changed": revision_changed,
            "review_changed": review_changed,
            "writeback_retryable": bool(current_signoff and latest_del["review_digest"] and head_sha and (
                latest_del["backlink_status"] in ("write_failed", "recorded_local")
                or (latest_del["backlink_status"] == "writing" and time.time() -
                    ((latest_rec.get("backlink") or {}).get("started_at") or latest_del["created_at"]) > 300))),
            "signoff": latest_rec.get("signoff"),
            "backlink": latest_rec.get("backlink"),
        },
        "cost_breakdown": cost,
    })


@bp.get("/api/git/tasks/<int:tid>/delivery")
@member_required()
def git_task_delivery_get(tid):
    rows = store.rows("SELECT * FROM git_delivery_records WHERE task_id=? ORDER BY id DESC LIMIT 20", (tid,))
    records = [dict(r, record=_json_obj(r.get("record_json"), {})) for r in rows]
    return ok(task_id=tid, records=records)


@bp.get("/api/git/deliveries/export")
@member_required()
def git_deliveries_export():
    """导出项目或指定任务的完整可追溯交付记录（解绑后仍可读可导出）。"""
    tid = request.args.get("task_id", type=int)
    fmt = (request.args.get("fmt") or "json").strip().lower()
    if tid is not None:
        rows = store.rows("SELECT * FROM git_delivery_records WHERE task_id=? ORDER BY id ASC", (tid,))
    else:
        rows = store.rows("SELECT * FROM git_delivery_records ORDER BY id ASC LIMIT 200")
    records = [_json_obj(r.get("record_json"), {}) for r in rows]
    if fmt == "md":
        lines = ["# TeamAgent Git 交付记录导出", ""]
        for rec in records:
            lines += [
                f"## 交付 #{rec.get('delivery_seq')} · 任务 #{rec.get('task_id')} {rec.get('task_title')}",
                f"- 外部 Issue：{rec.get('external_issue', {}).get('key') or '—'} ({rec.get('external_issue', {}).get('url') or '—'})",
                f"- PR/MR：{rec.get('pull_request', {}).get('key') or '—'} @ `{rec.get('pull_request', {}).get('head_sha') or '—'}`",
                f"- CI 状态：`{rec.get('ci_status')}`",
                f"- 签核人：{rec.get('signoff', {}).get('by_name')} · 摘要：{rec.get('review', {}).get('summary')}",
                f"- 原入口回链：{rec.get('backlink', {}).get('url') or '—'}",
                "",
            ]
        return Response("\n".join(lines), mimetype="text/markdown; charset=utf-8")
    return ok(project_id=store.project_id(), count=len(records), records=records)
