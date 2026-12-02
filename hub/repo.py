"""汇总代码库: 版本化文件存储 + 所有权守卫 + 冲突检测 + 打包下载。"""
import base64
import hashlib
import io
import json
import posixpath
import time
import zipfile

from flask import Blueprint, Response, g, request

import store
from auth import fail, member_required, ok

bp = Blueprint("repo", __name__)
MAX_FILE = 2 * 1024 * 1024
BAD_PARTS = {".git", ".venv", "venv", "__pycache__", "node_modules", ".idea"}


def clean_path(p):
    p = posixpath.normpath(str(p).replace("\\", "/")).lstrip("/")
    if p in ("", ".") or p.startswith("..") or ":" in p.split("/")[0]:
        return None
    if BAD_PARTS & set(p.split("/")):
        return None
    return p


def owns_ok(path, owns):
    if not owns:
        return True
    return any(path == o.rstrip("/") or path.startswith(o.rstrip("/") + "/") for o in owns)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def tree():
    return store.rows("SELECT path,rev,sha,size,author,task_id,updated_at FROM files WHERE deleted=0 ORDER BY path")


def _file_json(r, with_content=True):
    out = {k: r[k] for k in ("path", "rev", "sha", "size", "deleted")}
    if with_content and not r["deleted"]:
        out["content_b64"] = base64.b64encode(r["content"] or b"").decode()
    return out


@bp.get("/api/repo/tree")
@member_required()
def tree_get():
    return ok(rev=store.conf()["repo_rev"], files=tree())


@bp.get("/api/repo/changes")
@member_required()
def changes():
    try:
        since = int(request.args.get("since", 0))
    except ValueError:
        return fail("since 参数无效")
    # Clients advance by revision. Keep every file of the last revision on the same page.
    rs = store.rows(
        "SELECT * FROM files WHERE rev>? AND rev<=COALESCE("
        "(SELECT MAX(rev) FROM (SELECT rev FROM files WHERE rev>? ORDER BY rev LIMIT 400) AS page),?) "
        "ORDER BY rev,path", (since, since, since))
    # Do not advance to a newer head if a push committed after the SELECT.
    return ok(rev=rs[-1]["rev"] if rs else since, files=[_file_json(r) for r in rs])


@bp.get("/api/repo/file")
@member_required()
def file_get():
    r = store.row("SELECT * FROM files WHERE path=? AND deleted=0", (clean_path(request.args.get("path", "")) or "",))
    if not r:
        return fail("文件不存在", 404)
    return ok(file=_file_json(r))


@bp.post("/api/repo/push")
@member_required()
def push():
    """body: {task_id, message, files:[{path, content_b64|delete:true, base_rev}]}
    规则: 路径必须在任务 owns 内(管理员不限); base_rev 落后且内容不同 => 冲突, 返回当前内容供合并。"""
    d = request.get_json(silent=True) or {}
    me = g.me
    try:
        task_id = int(d.get('task_id') or 0)
    except (TypeError, ValueError):
        return fail('task_id 无效')
    if not isinstance(d.get('files') or [], list):
        return fail('files 格式错误')
    admin = me['role'] == 'admin'
    accepted, conflicts, rejected, unchanged = [], [], [], []
    with store.tx() as db:
        row = db.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
        task = dict(row) if row else None
        owns = json.loads(task['owns']) if task else []
        if (task and task['assignee'] != me['id']) or (not task and not admin):
            return fail('任务已改派或 task_id 无效，请停止执行', 403)
        if task:
            from tasks import _task, cloud_drafting, execution_matches, paper_execution_problem, running_conflict
            if task['status'] == 'cancelled':
                return fail('任务已取消', 409)
            if cloud_drafting(task):
                return fail('云端 AI 正在起草本章', 409)
            now = time.time()
            if problem := paper_execution_problem(task, db, now):
                return fail(problem, 409)
            if not execution_matches(db, task, now):
                return fail('任务执行租约已失效，请停止执行', 409)
            running = [_task(dict(t)) for t in db.execute("SELECT * FROM tasks WHERE status='doing' AND id!=? ORDER BY id", (task_id,))]
            if clash := running_conflict(dict(task, owns=owns), running, db, now):
                return fail(f'任务 #{clash} 正在写入重叠目录', 409)
        if task and task.get('review_required') and task['status'] in ('review','done'):
            return fail('已通过审核的成果已锁定，请在新的任务中提交修订',409)
        cur = json.loads(db.execute("SELECT value FROM config WHERE key='repo_rev'").fetchone()[0]) \
            if db.execute("SELECT 1 FROM config WHERE key='repo_rev'").fetchone() else 0
        new_rev = cur + 1
        now = time.time()
        for f in d.get("files") or []:
            path = clean_path(f.get("path", ""))
            if not path:
                rejected.append({"path": f.get("path"), "reason": "非法路径"})
                continue
            if not admin and not owns_ok(path, owns):
                rejected.append({"path": path, "reason": f"不在任务 owns 范围内 {owns}"})
                continue
            old = db.execute("SELECT * FROM files WHERE path=?", (path,)).fetchone()
            deleted = bool(f.get("delete"))
            try:
                data = b"" if deleted else base64.b64decode(f.get("content_b64") or "", validate=True)
            except (ValueError, TypeError):
                rejected.append({"path": path, "reason": "内容不是有效的 base64"})
                continue
            if len(data) > MAX_FILE:
                rejected.append({"path": path, "reason": "文件超过2MB"})
                continue
            digest = sha(data)
            if old and bool(old["deleted"]) == deleted and old["sha"] == digest:
                unchanged.append({"path": path, "rev": old["rev"], "sha": digest, "deleted": deleted})
                continue
            try:
                base_rev = int(f.get("base_rev") or 0)
            except (TypeError, ValueError):
                base_rev = 0
            if old and (old["rev"] or 0) != base_rev:
                conflicts.append({"path": path, "server_rev": old["rev"] or 0, "server_deleted": bool(old["deleted"]),
                                  "server_content_b64": base64.b64encode(old["content"] or b"").decode()})
                continue
            db.execute("INSERT INTO files(path,rev,sha,size,author,task_id,updated_at,deleted,content) "
                       "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET rev=excluded.rev,"
                       "sha=excluded.sha,size=excluded.size,author=excluded.author,task_id=excluded.task_id,"
                       "updated_at=excluded.updated_at,deleted=excluded.deleted,content=excluded.content",
                       (path, new_rev, digest, len(data), me["id"], task["id"] if task else None, now,
                        int(deleted), data))
            db.execute("INSERT INTO file_history(path,rev,sha,author,task_id,ts,deleted,content) VALUES(?,?,?,?,?,?,?,?)",
                       (path, new_rev, digest, me["id"], task["id"] if task else None, now, int(deleted), data))
            accepted.append({"path": path, "rev": new_rev, "sha": digest, "deleted": deleted})
        if accepted and task:
            db.execute("UPDATE tasks SET recovery_tried='[]',recovery_note='' WHERE id=?", (task['id'],))
        if accepted:
            db.execute("INSERT INTO config(key,value) VALUES('repo_rev',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (json.dumps(new_rev),))
    if accepted:
        store.event(me["id"], "push", f"{d.get('message') or '提交'}: {len(accepted)} 个文件",
                    task["id"] if task else None)
    if (accepted or unchanged) and not (task and task.get('review_required')):
        # 论文章节写作任务推送的 draft.md 写入对应章节(未被人改写时直接成为正文, 否则作为建议)
        # 即使文件内容未变(重推恢复)，若该章节尚未落稿(无匹配正文或建议)，仍补执行幂等落稿
        import papers
        for item, is_unchanged in [(a, False) for a in accepted] + [(u, True) for u in unchanged]:
            m = DRAFT_PATH.fullmatch(item["path"])
            if not m or item["deleted"]:
                continue
            sec = store.row("SELECT id, content FROM paper_sections WHERE id=? AND paper_id=?", (int(m[2]), int(m[1])))
            row = store.row("SELECT content FROM files WHERE path=?", (item["path"],))
            if not (sec and row):
                continue
            text = (row["content"] or b"").decode("utf-8", "replace")
            if is_unchanged:
                stripped = text.strip()[:papers.MAX_CONTENT]
                if not stripped:
                    continue
                if (sec["content"] or "").strip() == stripped:
                    continue
                if store.row("SELECT 1 FROM paper_suggestions WHERE section_id=? AND content=? AND state IN ('ready','accepted') LIMIT 1",
                             (sec["id"], stripped)):
                    continue
            item["paper"] = papers.land_draft(sec["id"], text, me["id"],
                                              "agent", "Agent 起草（任务 #%s）" % (task["id"] if task else "-"), task["id"] if task else None)[0]
    return ok(accepted=accepted, conflicts=conflicts, rejected=rejected, unchanged=unchanged,
              rev=store.conf()["repo_rev"])


DRAFT_PATH = __import__("re").compile(r"paper/p(\d+)/sections/s(\d+)/draft\.md")


def delivery_files(manifest):
    """Resolve the exact file versions saved at task completion."""
    from contextlib import closing
    files = []
    with closing(store.conn()) as db:
        for entry in manifest:
            keys = entry['path'], entry['rev'], entry['sha']
            file = db.execute('SELECT content FROM file_history WHERE path=? AND rev IS ? AND sha IS ? '
                              'AND deleted=0 ORDER BY id DESC LIMIT 1', keys).fetchone()
            if file is None:
                file = db.execute('SELECT content FROM files WHERE path=? AND rev IS ? AND sha IS ? AND deleted=0',
                                  keys).fetchone()
            if file is None:
                raise LookupError(f"Delivery snapshot missing revision {entry['rev']} for {entry['path']}")
            files.append(dict(entry, content=file['content']))
    return files


def build_zip(include_meta=True):
    files = {}
    for r in store.rows("SELECT path, content FROM files WHERE deleted=0"):
        files[r["path"]] = r["content"] or b""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p, c in sorted(files.items()):
            z.writestr(p, c)
    return buf.getvalue(), files


@bp.get("/api/repo/archive.zip")
@member_required()
def archive():
    data, _ = build_zip()
    return Response(data, mimetype="application/zip",
                    headers={"Content-Disposition": "attachment; filename=project.zip"})
