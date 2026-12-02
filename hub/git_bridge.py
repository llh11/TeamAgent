"""Direction 1: Git native bridge, per-task worktree mapping, and GitHub/GitLab/Gitee webhook sync."""
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time

from flask import Blueprint, Response, g, request

import humans
import netguard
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


@bp.post("/api/git/export-bundle")
@member_required()
def git_export_bundle():
    """Materialize the workspace files table into a cloneable native git bundle."""
    git_bin = shutil.which("git")
    if not git_bin:
        return fail("服务端未安装 git，无法导出 Git Bundle", 503)
    files = store.rows("SELECT path, content FROM files WHERE deleted=0 ORDER BY path")
    if not files:
        return fail("仓库尚无文件可导出", 400)
    cfg = _git_cfg()
    branch = cfg.get("default_branch") or "main"
    with tempfile.TemporaryDirectory(prefix="ta-git-bundle-") as tmp:
        repo_dir = os.path.join(tmp, "repo")
        bundle_path = os.path.join(tmp, "workspace.bundle")
        os.makedirs(repo_dir, exist_ok=True)
        for f in files:
            rel = str(f["path"] or "").replace("\\", "/").lstrip("/")
            if not rel or ".." in rel.split("/") or ":" in rel:
                continue
            target = os.path.join(repo_dir, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as out:
                out.write(f["content"] or b"")
        env = dict(os.environ, GIT_AUTHOR_NAME="TeamAgent", GIT_AUTHOR_EMAIL="bot@teamagents.top",
                   GIT_COMMITTER_NAME="TeamAgent", GIT_COMMITTER_EMAIL="bot@teamagents.top")
        try:
            subprocess.run([git_bin, "init", "-b", branch], cwd=repo_dir, env=env, check=True, capture_output=True, timeout=15)
            subprocess.run([git_bin, "add", "-A"], cwd=repo_dir, env=env, check=True, capture_output=True, timeout=15)
            subprocess.run([git_bin, "commit", "-m", "TeamAgent workspace snapshot"], cwd=repo_dir, env=env, check=True, capture_output=True, timeout=15)
            subprocess.run([git_bin, "bundle", "create", bundle_path, "--all"], cwd=repo_dir, env=env, check=True, capture_output=True, timeout=15)
            data = open(bundle_path, "rb").read()
        except (subprocess.SubprocessError, OSError) as exc:
            return fail(f"生成 Git Bundle 失败: {exc}", 500)
    return Response(
        data,
        mimetype="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="teamagent-workspace.bundle"', "Cache-Control": "no-store"},
    )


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
    m = re.search(r"(?:task/|#)(\d+)", text or "", re.I)
    return int(m.group(1)) if m else None


@bp.post("/api/git/webhook/<provider>")
def git_webhook(provider):
    """Bidirectional Issue <-> Task and PR/MR <-> Review Gate webhook receiver."""
    provider = provider.strip().lower()
    if provider not in PROVIDERS:
        return fail("不支持的 Git 平台", 404)
    cfg = _git_cfg()
    if not cfg.get("enabled") or not cfg.get("webhook_secret"):
        return fail("当前项目尚未启用 Git Webhook 集成", 403)
    raw = request.get_data(cache=True) or b""
    if not _verify_webhook(provider, cfg["webhook_secret"], raw):
        return fail("Webhook 签名或令牌校验失败", 403)
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {}
    except ValueError:
        return fail("Webhook JSON 格式无效", 400)

    now = time.time()
    # 1. Issue sync (GitHub / Gitee / GitLab)
    issue = payload.get("issue") or (payload.get("object_attributes") if payload.get("object_kind") == "issue" else None)
    if issue and cfg.get("sync_issues"):
        action = str(payload.get("action") or issue.get("action") or "").lower()
        number = issue.get("number") or issue.get("iid") or ""
        title = str(issue.get("title") or "").strip()[:120]
        url = str(issue.get("html_url") or issue.get("url") or "")[:300]
        body = str(issue.get("body") or issue.get("description") or "")[:2000]
        tag = f"[{provider}#{number}]"
        existing = store.row("SELECT id, status FROM tasks WHERE title LIKE ? LIMIT 1", (f"{tag}%",))
        if action in ("opened", "open", "reopened", "reopen") and title:
            if not existing:
                tid = store.run(
                    "INSERT INTO tasks(title, detail, status, priority, est_min, deps, owns, accept, created_at) "
                    "VALUES(?, ?, 'todo', 3, 30, '[]', '[]', ?, ?)",
                    (f"{tag} {title}"[:120], f"{body}\n\n来源: {url}".strip(), f"同步自 {provider} Issue #{number}", now),
                )
                store.event(None, "git_sync", f"同步外部 Issue {tag} -> 任务 #{tid}", tid)
                return ok(synced="issue_created", task_id=tid)
            return ok(synced="issue_exists", task_id=existing["id"])
        if action in ("closed", "close") and existing:
            store.run("UPDATE tasks SET status='done', finished_at=COALESCE(finished_at, ?), last_note=? WHERE id=?",
                      (now, f"外部 {tag} 已关闭", existing["id"]))
            store.event(None, "git_sync", f"外部 Issue {tag} 已关闭，任务 #{existing['id']} 标记完成", existing["id"])
            return ok(synced="issue_closed", task_id=existing["id"])

    # 2. PR / MR sync -> Task review gate
    pr = payload.get("pull_request") or (payload.get("object_attributes") if payload.get("object_kind") == "merge_request" else None)
    if pr and cfg.get("sync_prs"):
        action = str(payload.get("action") or pr.get("action") or "").lower()
        merged = bool(pr.get("merged")) or str(pr.get("state") or "").lower() == "merged"
        head_ref = str((pr.get("head") or {}).get("ref") or pr.get("source_branch") or "")
        pr_title = str(pr.get("title") or "")
        pr_url = str(pr.get("html_url") or pr.get("url") or "")[:300]
        tid = _extract_task_id(head_ref) or _extract_task_id(pr_title)
        if tid and store.row("SELECT id FROM tasks WHERE id=?", (tid,)):
            review_obj = {
                "provider": provider,
                "action": "merged" if merged else action,
                "branch": head_ref,
                "url": pr_url,
                "passed": merged,
                "ts": now,
            }
            store.run("UPDATE tasks SET review_result=?, last_note=? WHERE id=?",
                      (json.dumps(review_obj, ensure_ascii=False), f"PR/MR {review_obj['action']}: {pr_url}", tid))
            store.event(None, "git_pr", f"任务 #{tid} 关联 PR/MR ({review_obj['action']}): {pr_url}", tid)
            return ok(synced="pr_updated", task_id=tid, merged=merged)

    return ok(synced="ignored")
