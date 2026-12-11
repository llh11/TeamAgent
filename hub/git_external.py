"""以 Git 为主（第 26 步）：代码进入团队绑定的真实仓库（GitHub / Gitee / GitLab，含自建 GitLab）。

模式开关：项目的 Git 设置里开启「外部仓库为主」（external_mode）并填好仓库地址与访问令牌后生效；
没有开启的项目继续只用内置仓库，行为不变，两种模式并存。
- 每个任务对应一个分支 task/<编号>-<标题>：成员和本地助手的提交进入中台后，由中台推到对应分支
  （成员也可以用自己的凭据直接推到这个分支，回链按分支名识别任务）；
- 任务验收通过后，中台创建 PR / MR；PR 链接、CI 状态、合并状态回写到任务，合并后任务标记为已合并；
- 状态优先由 Webhook 推送（复用 git_bridge 的验签与 git_webhook_deliveries 去重），收不到时每 2 分钟轮询兜底；
- 已有团队可以把内置仓库的历史一次性推到外部仓库（可重复执行：提交内容和时间固定，重复推送不产生新提交）。
安全：访问令牌按密钥处理，只写不读，界面只显示末四位；令牌不出现在命令行参数、日志和接口返回里
（git 通过环境变量里的 http.extraHeader 认证，错误输出先脱敏）；仓库与接口地址一律经过出站校验，拒绝内网地址。
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from flask import Blueprint, g, request

import netguard
import store
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
bp = Blueprint("git_external", __name__)
POLL_SECONDS = 120
API_BASE = {"github": "https://api.github.com", "gitee": "https://gitee.com/api/v5"}
GIT_USER = {"github": "x-access-token", "gitlab": "oauth2", "gitee": "oauth2"}


# ---------------- 配置与安全 ----------------
def cfg():
    import git_bridge
    return git_bridge._git_cfg()


def active(c=None):
    c = c or cfg()
    return bool(c.get("enabled") and c.get("external_mode") and c.get("repo_url") and c.get("external_token"))


def _check_url(url):
    """出站校验：只允许公网 https 地址（测试中替换为本地假服务器）。"""
    if not str(url).startswith("https://"):
        raise ValueError("外部仓库和接口地址必须使用 https://")
    return netguard.check(url)


def _open(req, timeout):
    return netguard.urlopen(req, timeout=timeout)


def scrub(text, c=None):
    """去掉错误信息里可能带出的令牌。"""
    tok = str((c or cfg()).get("external_token") or "")
    out = str(text or "")
    if tok:
        out = out.replace(tok, "****")
        out = out.replace(base64.b64encode(f"{GIT_USER.get((c or cfg()).get('provider'), 'oauth2')}:{tok}".encode()).decode(), "****")
    return out[:300]


def repo_path(c):
    """仓库地址 → owner/repo（GitLab 可能有多级分组）。"""
    p = urllib.parse.urlsplit(c["repo_url"]).path.strip("/")
    return p[:-4] if p.endswith(".git") else p


def api_base(c):
    if c.get("external_api_base"):
        return c["external_api_base"].rstrip("/")
    if c["provider"] == "gitlab":   # 自建 GitLab：从仓库地址推出接口地址，同样经过出站校验
        u = urllib.parse.urlsplit(c["repo_url"])
        return f"{u.scheme}://{u.netloc}/api/v4"
    return API_BASE[c["provider"]]


def api(c, method, path, body=None, timeout=15):
    url = api_base(c) + path
    headers = {"Accept": "application/json", "User-Agent": "TeamAgent", "Content-Type": "application/json"}
    tok = c["external_token"]
    if c["provider"] == "github":
        headers["Authorization"] = f"Bearer {tok}"
        headers["Accept"] = "application/vnd.github+json"
    elif c["provider"] == "gitlab":
        headers["PRIVATE-TOKEN"] = tok
    else:   # Gitee 用 access_token 参数
        if method == "GET":
            url += ("&" if "?" in url else "?") + "access_token=" + urllib.parse.quote(tok)
        else:
            body = dict(body or {}, access_token=tok)
    url = _check_url(url)
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), headers=headers, method=method)
    try:
        with _open(req, timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read() or b"{}")
        except ValueError:
            data = {}
        return e.code, data


def _git_env(c, tmpdir):
    """认证头放在环境变量里（不进命令行参数），并关闭交互式凭据询问。"""
    auth = base64.b64encode(f"{c.get('external_username') or GIT_USER[c['provider']]}:{c['external_token']}".encode()).decode()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", HOME=tmpdir, GIT_CONFIG_COUNT="2",
               GIT_CONFIG_KEY_0="http.extraHeader", GIT_CONFIG_VALUE_0=f"Authorization: Basic {auth}",
               GIT_CONFIG_KEY_1="http.followRedirects", GIT_CONFIG_VALUE_1="false",
               GIT_AUTHOR_NAME="TeamAgent", GIT_AUTHOR_EMAIL="bot@teamagents.top",
               GIT_COMMITTER_NAME="TeamAgent", GIT_COMMITTER_EMAIL="bot@teamagents.top")
    return env


def _git(c, cwd, *args, stdin=None, env_extra=None, timeout=120):
    git_bin = shutil.which("git")
    if not git_bin:
        raise RuntimeError("服务端未安装 git，无法推送到外部仓库")
    with tempfile.TemporaryDirectory(prefix="ta-git-home-") as home:
        env = _git_env(c, home)
        env.update(env_extra or {})
        r = subprocess.run([git_bin, *args], cwd=cwd, input=stdin, env=env, capture_output=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError("git " + args[0] + " 失败：" + scrub(r.stderr.decode("utf-8", "replace"), c))
    return r.stdout


def _cache(c):
    """每个项目一个本地裸仓库缓存，用来拼提交再推送。"""
    path = os.path.join(store.STORAGE, "git-external", store.team_id(), store.project_id() + ".git")
    if not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
        _git(c, path, "init", "--bare", "-q")
    return path


def _remote(c):
    return _check_url(c["repo_url"])


def _fetch_base(c, cache):
    branch = c.get("default_branch") or "main"
    try:
        _git(c, cache, "fetch", "--no-tags", "-q", _remote(c), f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
        return _git(c, cache, "rev-parse", f"refs/remotes/origin/{branch}").decode().strip()
    except RuntimeError as e:
        if "couldn't find remote ref" in str(e) or "not found" in str(e).lower():
            return ""   # 空仓库
        raise


# ---------------- 任务分支 ----------------
def task_files(tid):
    """任务贡献的文件：每个路径取这个任务最后一次写入的版本。"""
    rows = store.rows("SELECT id,path,rev,deleted,ts FROM file_history WHERE task_id=? ORDER BY id", (tid,))
    latest = {}
    for r in rows:
        latest[r["path"]] = r
    return list(latest.values())


def push_task(tid, c=None):
    """把任务的改动推到 task/<编号> 分支（基于外部仓库默认分支重建一个提交，强制更新任务分支）。"""
    import git_bridge
    import object_blobs
    import repo
    c = c or cfg()
    t = store.row("SELECT id,title,assignee FROM tasks WHERE id=?", (tid,))
    files = task_files(tid)
    if not t or not files:
        return None
    mark = max(f["id"] for f in files)
    done = store.row("SELECT mark,head_sha,branch FROM git_external_pushes WHERE task_id=?", (tid,))
    if done and int(done["mark"] or 0) >= mark:
        return done["head_sha"]
    branch = git_bridge.task_branch_name(tid, t["title"])
    cache = _cache(c)
    base = _fetch_base(c, cache)
    with tempfile.TemporaryDirectory(prefix="ta-git-idx-") as tmp:
        idx = {"GIT_INDEX_FILE": os.path.join(tmp, "index"), "GIT_WORK_TREE": tmp}   # 临时索引，不检出文件
        if base:
            _git(c, cache, "read-tree", base, env_extra=idx)
        for f in files:
            if repo.clean_path(f["path"]) != f["path"]:
                raise ValueError("任务含有无法导出的路径")
            if f["deleted"]:
                _git(c, cache, "update-index", "--force-remove", "--", f["path"], env_extra=idx)
                continue
            row = store.row("SELECT sha,content FROM file_history WHERE id=?", (f["id"],))
            blob = _git(c, cache, "hash-object", "-w", "--stdin", stdin=object_blobs.repo_content(row)).decode().strip()
            _git(c, cache, "update-index", "--add", "--cacheinfo", f"100644,{blob},{f['path']}", env_extra=idx)
        tree = _git(c, cache, "write-tree", env_extra=idx).decode().strip()
    who = store.row("SELECT name FROM members WHERE id=?", (t["assignee"],)) if t["assignee"] else None
    stamp = f"{int(max(float(f['ts'] or 0) for f in files))} +0000"
    msg = f"任务 #{tid}：{t['title']}\n\nTeamAgent 任务分支（负责人：{who['name'] if who else '未分配'}）".encode("utf-8")
    args = ["commit-tree", tree] + (["-p", base] if base else [])
    sha = _git(c, cache, *args, stdin=msg, env_extra={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}).decode().strip()
    _git(c, cache, "push", "-q", "--force", _remote(c), f"{sha}:refs/heads/{branch}")
    now = time.time()
    store.run("DELETE FROM git_external_pushes WHERE task_id=?", (tid,))
    store.run("INSERT INTO git_external_pushes(task_id,branch,head_sha,mark,pushed_at,error) VALUES(?,?,?,?,?,'')", (tid, branch, sha, mark, now))
    store.event(None, "git_push", f"已推送到外部仓库分支 {branch} @ {sha[:8]}", tid)
    return sha


# ---------------- PR / MR ----------------
def _pr_view(c, data):
    """统一三个平台的 PR / MR 字段。"""
    if c["provider"] == "gitlab":
        return {"number": str(data.get("iid") or ""), "url": data.get("web_url") or "", "merged": data.get("state") == "merged",
                "state": data.get("state") or "", "sha": data.get("sha") or "", "ci": ((data.get("head_pipeline") or {}).get("status") or "")}
    merged = bool(data.get("merged")) or data.get("state") == "merged" or bool(data.get("merged_at"))
    return {"number": str(data.get("number") or ""), "url": data.get("html_url") or "", "merged": merged,
            "state": "merged" if merged else (data.get("state") or ""), "sha": ((data.get("head") or {}).get("sha") or ""), "ci": ""}


def create_pr(tid, c=None):
    c = c or cfg()
    p = store.row("SELECT branch,head_sha FROM git_external_pushes WHERE task_id=?", (tid,))
    t = store.row("SELECT id,title,accept FROM tasks WHERE id=?", (tid,))
    if not p or not t:
        return None
    base = c.get("default_branch") or "main"
    body = f"TeamAgent 任务 #{tid} 已通过验收。\n\n验收条件：\n{t['accept'] or '（无）'}"
    path = repo_path(c)
    if c["provider"] == "gitlab":
        code, data = api(c, "POST", f"/projects/{urllib.parse.quote(path, safe='')}/merge_requests",
                         {"source_branch": p["branch"], "target_branch": base, "title": f"任务 #{tid}：{t['title']}", "description": body})
    else:
        code, data = api(c, "POST", f"/repos/{path}/pulls", {"title": f"任务 #{tid}：{t['title']}", "head": p["branch"], "base": base, "body": body})
    if code not in (200, 201):
        raise RuntimeError(f"创建 PR/MR 失败（HTTP {code}）：" + scrub(str(data.get("message") or data.get("error") or ""), c))
    v = _pr_view(c, data)
    record(c, tid, v, p["branch"])
    return v


def record(c, tid, v, branch, now=None):
    """PR / MR 状态写回任务：链接、CI、合并状态；合并后任务标记为已合并。"""
    import git_bridge
    now = float(now if now is not None else time.time())
    source = git_bridge._repo_identity(c["repo_url"])
    remote_id = hashlib.sha256(f"{source}#{v['number'] or v['url']}".encode()).hexdigest()
    with store.tx() as db:
        old = db.execute("SELECT state,meta FROM git_task_links WHERE provider=? AND kind='pr' AND remote_id=?", (c["provider"], remote_id)).fetchone()
        meta = {"number": v["number"], "merged": v["merged"], "ci": v["ci"], "via": "teamagent"}
        git_bridge._upsert_link(db, provider=c["provider"], kind="pr", remote_id=remote_id, task_id=tid, state=v["state"] or "open",
                                url=v["url"], now=now, external_key=f"{c['provider']}:{source}!{v['number']}", repo_identity=source,
                                head_sha=v["sha"], branch=branch, event_ts=now, meta=meta)
        if not old or old["state"] != (v["state"] or "open"):
            db.execute("INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)",
                       (now, tid, "git_pr", f"外部 PR/MR {v['state'] or 'open'}：{v['url']}" + (f"（CI：{v['ci']}）" if v["ci"] else "")))
        if v["merged"]:
            mark_merged(db, tid, v["url"], now)


def mark_merged(db, tid, url, now):
    if db.execute("SELECT merged_at FROM tasks WHERE id=?", (tid,)).fetchone()["merged_at"]:
        return
    db.execute("UPDATE tasks SET merged_at=? WHERE id=?", (now, tid))
    db.execute("INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)", (now, tid, "git_merged", f"任务已合并：{url}"))


def poll(c, now):
    """Webhook 收不到时的兜底：查询未结束的 PR / MR。"""
    rows = store.rows("SELECT task_id,state,meta,branch,updated FROM git_task_links WHERE provider=? AND kind='pr' AND state NOT IN ('merged','closed')",
                      (c["provider"],))
    path, n = repo_path(c), 0
    for r in rows:
        if now - float(r["updated"] or 0) < POLL_SECONDS:
            continue
        num = (json.loads(r["meta"] or "{}") or {}).get("number")
        if not num:
            continue
        code, data = api(c, "GET", f"/projects/{urllib.parse.quote(path, safe='')}/merge_requests/{num}" if c["provider"] == "gitlab"
                         else f"/repos/{path}/pulls/{num}")
        if code == 200:
            v = _pr_view(c, data)
            if c["provider"] == "github" and v["sha"]:
                sc, st = api(c, "GET", f"/repos/{path}/commits/{v['sha']}/status")
                v["ci"] = st.get("state", "") if sc == 200 else ""
            record(c, r["task_id"], v, r["branch"], now)
            n += 1
    return n


_last: dict = {}


def tick(now=None):
    """每个项目作用域内调用（恢复巡检里每个活跃项目一次，60 秒节流）：推送任务分支、为通过验收的任务创建 PR、轮询兜底。"""
    now = float(now if now is not None else time.time())
    c = cfg()
    if not active(c):
        return {}
    key = (store.team_id(), store.project_id())
    if now - _last.get(key, 0) < 60:
        return {}
    _last[key] = now
    out = {"pushed": 0, "prs": 0, "polled": 0, "errors": 0}
    tids = [r["task_id"] for r in store.rows("SELECT DISTINCT task_id FROM file_history WHERE task_id IS NOT NULL")]
    for tid in tids:
        try:
            before = store.row("SELECT head_sha FROM git_external_pushes WHERE task_id=?", (tid,))
            sha = push_task(tid, c)
            out["pushed"] += 1 if sha and (not before or before["head_sha"] != sha) else 0
        except Exception as e:  # noqa: BLE001 单个任务失败不影响其他任务
            out["errors"] += 1
            store.run("UPDATE git_external_pushes SET error=? WHERE task_id=?", (scrub(e, c), tid))
            log.warning("External push failed for task %s: %s", tid, scrub(e, c))
    done = store.rows("SELECT t.id FROM tasks t JOIN git_external_pushes p ON p.task_id=t.id WHERE t.status='done' AND t.merged_at IS NULL")
    for t in done:
        if store.row("SELECT 1 FROM git_task_links WHERE kind='pr' AND task_id=? AND provider=?", (t["id"], c["provider"])):
            continue
        try:
            create_pr(t["id"], c)
            out["prs"] += 1
        except Exception as e:  # noqa: BLE001
            out["errors"] += 1
            log.warning("Create PR failed for task %s: %s", t["id"], scrub(e, c))
    try:
        out["polled"] = poll(c, now)
    except Exception as e:  # noqa: BLE001
        log.warning("PR poll failed: %s", scrub(e, c))
    return out


# ---------------- 历史迁移 ----------------
def migrate(c=None):
    """把内置仓库的历史推到外部仓库：远端默认分支为空时推到默认分支，否则推到 teamagent/history。可以重复执行。"""
    import git_bridge
    c = c or cfg()
    versions = git_bridge._git_versions(True)
    if not versions:
        raise ValueError("内置仓库还没有文件，不需要迁移")
    cache = _cache(c)
    base = _fetch_base(c, cache)
    target = "teamagent/history" if base else (c.get("default_branch") or "main")
    with tempfile.TemporaryDirectory(prefix="ta-git-migrate-") as stage, tempfile.TemporaryFile() as stream:
        _git(c, stage, "init", "--bare", "-q")
        git_bridge._git_import_stream(stream, "history", versions, True)
        stream.seek(0)
        _git(c, stage, "fast-import", "--quiet", stdin=stream.read())
        head = _git(c, stage, "rev-parse", "refs/heads/history").decode().strip()
        _git(c, stage, "push", "-q", "--force", _remote(c), f"refs/heads/history:refs/heads/{target}")
    return {"branch": target, "head_sha": head, "revisions": len({v["rev"] for v in versions})}


# ---------------- 接口 ----------------
@bp.get("/api/git/external")
@member_required()
def external_status():
    c = cfg()
    tok = str(c.get("external_token") or "")
    pushes = store.rows("SELECT task_id,branch,head_sha,pushed_at,error FROM git_external_pushes ORDER BY pushed_at DESC LIMIT 50")
    prs = store.rows("SELECT task_id,state,url,head_sha,branch,updated FROM git_task_links WHERE kind='pr' ORDER BY updated DESC LIMIT 50")
    return ok(active=active(c), provider=c.get("provider"), repo_url=c.get("repo_url"), external_mode=bool(c.get("external_mode")),
              token_tail=tok[-4:] if tok else "", has_token=bool(tok), pushes=pushes, prs=prs)


@bp.post("/api/git/external/sync")
@member_required(admin=True, mcp=False)
def external_sync():
    if not active():
        return fail("请先在 Git 设置中填写仓库地址和访问令牌，并开启「外部仓库为主」", 409)
    _last.pop((store.team_id(), store.project_id()), None)
    return ok(**tick())


@bp.post("/api/git/external/migrate")
@member_required(admin=True, mcp=False)
def external_migrate():
    c = cfg()
    if not active(c):
        return fail("请先在 Git 设置中填写仓库地址和访问令牌，并开启「外部仓库为主」", 409)
    try:
        res = migrate(c)
    except ValueError as e:
        return fail(str(e), 409)
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        return fail("迁移失败：" + scrub(e, c) + "。请检查令牌权限和仓库地址后重试。", 502)
    import humans
    humans.audit("git.external_migrate", f"git:{res['branch']}", {"head_sha": res["head_sha"], "revisions": res["revisions"]})
    return ok(**res)


def task_evidence(tid):
    """验收、审核和报告引用的外部证据：任务分支提交与 PR / MR。"""
    p = store.row("SELECT branch,head_sha,pushed_at FROM git_external_pushes WHERE task_id=?", (tid,))
    prs = store.rows("SELECT url,state,head_sha FROM git_task_links WHERE kind='pr' AND task_id=? ORDER BY updated DESC", (tid,))
    return {"branch": p["branch"] if p else "", "commit": p["head_sha"] if p else "", "prs": prs}
