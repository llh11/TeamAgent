"""Direction 1: Git native bridge, per-task worktree mapping, and GitHub/GitLab/Gitee webhook sync."""
import contextlib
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

from flask import Blueprint, g, request, send_file

import humans
import netguard
import repo
import store
from auth import fail, member_required, ok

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
    "worktree_enabled": True,
}
_SAFE_SLUG = re.compile(r"[^a-z0-9]+")


def _git_cfg():
    raw = store.conf().get("git_bridge")
    cfg = dict(DEFAULT_GIT_CONFIG)
    if isinstance(raw, dict):
        cfg.update(raw)
    return cfg


def _public_cfg(cfg):
    out = dict(cfg)
    secret = out.pop("webhook_secret", "")
    out["has_webhook_secret"] = bool(secret)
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
@member_required(admin=True)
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
                return fail(f"仓库地址无效: {e}")
        cfg["repo_url"] = url
    if "default_branch" in d:
        branch = str(d["default_branch"] or "main").strip()
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", branch) or ".." in branch:
            return fail("默认分支名格式无效")
        cfg["default_branch"] = branch
    for flag in ("enabled", "sync_issues", "sync_prs", "worktree_enabled"):
        if flag in d:
            cfg[flag] = bool(d[flag])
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
    return ok(worktrees=items, default_branch=cfg["default_branch"], repo_url=cfg["repo_url"])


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
                    row = db.execute('SELECT content FROM file_history WHERE id=?', (file['id'],)).fetchone()
                else:
                    row = db.execute(
                        'SELECT content FROM files WHERE path=? AND sha IS ? AND deleted=0',
                        (file['path'], file['sha']),
                    ).fetchone()
                if row is None:
                    raise LookupError('导出期间仓库文件已变更，请重试')
                data = row['content'] or b''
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

    now = time.time()
    repo = payload.get('repository') or payload.get('project') or {}
    source = _repo_identity(repo.get('html_url') or repo.get('web_url') or repo.get('git_http_url')) if isinstance(repo, dict) else ''
    expected = _repo_identity(cfg['repo_url'])
    issue = payload.get("issue") or (payload.get("object_attributes") if payload.get("object_kind") == "issue" else None)
    if isinstance(issue, dict) and not issue.get('pull_request') and cfg.get('sync_issues'):
        action = str(payload.get("action") or issue.get("action") or "").lower()
        number = str(issue.get('number') or issue.get('iid') or '')
        title = str(issue.get("title") or "").strip()[:120]
        url = str(issue.get("html_url") or issue.get("url") or "")[:300]
        source = source or _repo_identity(url)
        if expected and source != expected:
            return fail('Webhook 仓库与项目设置不符', 403)
        if not number.isascii() or not number.isdecimal() or len(number) > 18:
            return ok(synced='ignored')
        if action not in ('opened', 'open', 'reopened', 'reopen', 'closed', 'close'):
            return ok(synced='ignored')
        body = str(issue.get("body") or issue.get("description") or "")[:2000]
        tag = f"[{provider}#{number}]"
        state = 'closed' if action in ('closed', 'close') else 'open'
        remote_id = hashlib.sha256(f'{source}#{number}'.encode()).hexdigest()
        with store.tx() as db:
            link = db.execute("SELECT * FROM git_task_links WHERE provider=? AND kind='issue' AND remote_id=?",
                              (provider, remote_id)).fetchone()
            old_task = db.execute('SELECT id FROM tasks WHERE id=?', (link['task_id'],)).fetchone() if link else None
            if not old_task and url:
                old_task = next((t for t in db.execute('SELECT id,detail FROM tasks WHERE title LIKE ?', (f'{tag} %',))
                                 if (t['detail'] or '').splitlines()[-1:] == [f'来源: {url}']), None)
            if not old_task and (state == 'closed' or not title):
                return ok(synced='ignored')
            if not old_task:
                default_owns = json.dumps([f"issues/{provider}-{number}/"], ensure_ascii=False)
                tid = db.execute(
                    "INSERT INTO tasks(title, detail, status, priority, est_min, deps, owns, accept, created_at) "
                    "VALUES(?, ?, 'todo', 3, 30, '[]', ?, ?, ?)",
                    (f"{tag} {title}"[:120], f"{body}\n\n来源: {url}".strip(), default_owns, f"同步自 {provider} Issue #{number}", now),
                ).lastrowid
            else:
                tid = old_task['id']
            if not link or link['state'] != state or link['task_id'] != tid:
                db.execute("INSERT INTO git_task_links VALUES(?,'issue',?,?,?,?,?) ON CONFLICT(provider,kind,remote_id) DO UPDATE SET "
                           'task_id=excluded.task_id,state=excluded.state,url=excluded.url,updated=excluded.updated',
                           (provider, remote_id, tid, state, url, now))
                db.execute('INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)',
                           (now, tid, 'git_sync', f"外部 Issue {tag} {'已关闭' if state == 'closed' else '已打开'}"))
        return ok(synced='issue_closed' if state == 'closed' else 'issue_exists' if old_task else 'issue_created', task_id=tid)

    # 2. PR / MR sync -> Task review gate
    pr = payload.get("pull_request") or (payload.get("object_attributes") if payload.get("object_kind") == "merge_request" else None)
    if isinstance(pr, dict) and cfg.get('sync_prs'):
        action = str(payload.get("action") or pr.get("action") or "").lower()
        merged = bool(pr.get("merged")) or str(pr.get("state") or "").lower() == "merged"
        head = pr.get('head')
        head_ref = str((head.get('ref') if isinstance(head, dict) else '') or pr.get('source_branch') or '')
        pr_url = str(pr.get("html_url") or pr.get("url") or "")[:300]
        source = source or _repo_identity(pr_url)
        if expected and source != expected:
            return fail('Webhook 仓库与项目设置不符', 403)
        tid = _extract_task_id(head_ref)
        remote_id = hashlib.sha256(f"{source}#{pr.get('number') or pr.get('iid') or pr_url or head_ref}".encode()).hexdigest()
        if tid and action:
            state = 'merged' if merged else action[:40]
            with store.tx() as db:
                if not db.execute("SELECT id FROM tasks WHERE id=? AND status!='cancelled'", (tid,)).fetchone():
                    return ok(synced='ignored')
                link = db.execute("SELECT task_id,state FROM git_task_links WHERE provider=? AND kind='pr' AND remote_id=?",
                                  (provider, remote_id)).fetchone()
                if not link or link['state'] != state or link['task_id'] != tid:
                    db.execute("INSERT INTO git_task_links VALUES(?,'pr',?,?,?,?,?) ON CONFLICT(provider,kind,remote_id) DO UPDATE SET "
                               'task_id=excluded.task_id,state=excluded.state,url=excluded.url,updated=excluded.updated',
                               (provider, remote_id, tid, state, pr_url, now))
                    db.execute('INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)',
                               (now, tid, 'git_pr', f'外部 PR/MR ({state}): {pr_url}'))
            return ok(synced='pr_updated', task_id=tid, merged=merged)

    return ok(synced="ignored")
