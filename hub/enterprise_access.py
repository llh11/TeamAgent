"""Project role grants and signed, verifiable audit exports."""
import base64
import json
import os
import re
import time
from pathlib import Path

import store
from auth import fail, member_required, ok
from flask import Blueprint, Response, g, request

bp = Blueprint("enterprise_access", __name__)
PROJECT_ROLES = {"project_owner", "reviewer", "member", "auditor"}
REVIEW_ACTION = re.compile(
    r"/api/(?:papers/sections/[1-9][0-9]*/review|human/tasks/[1-9][0-9]*/review|git/tasks/[1-9][0-9]*/signoff)"
)


def role_for(member):
    if member["role"] == "admin":
        return "team_admin"
    grants = store.read_project_setting("enterprise_project_roles", {})
    return grants.get(str(member["id"]), "member") if isinstance(grants, dict) else "member"


def allows_http(member, method, path):
    if method in ("GET", "HEAD", "OPTIONS"):
        return True
    role = role_for(member)
    if role == "reviewer" and _desk_member(member):
        # Native human review checks the designated reviewer and forbids self-review.
        return method == "POST" and (path in (_FEEDBACK, "/api/chat") or bool(
            re.fullmatch(r"/api/human/submissions/[1-9][0-9]*/review", path)))
    if role not in ("auditor", "reviewer"):
        return True
    if method == "POST" and path == "/a2a":
        rpc = request.get_json(silent=True)
        return isinstance(rpc, dict) and rpc.get("method") in ("agent/card", "tasks/get", "GetTask")
    return role == "reviewer" and method == "POST" and bool(REVIEW_ACTION.fullmatch(path))


@bp.get("/api/enterprise/roles")
@member_required()
def project_roles():
    if g.me["role"] == "admin":
        return ok(role="team_admin", grants=store.read_project_setting("enterprise_project_roles", {}))
    return ok(role=role_for(g.me))


@bp.post("/api/enterprise/roles")
@member_required(admin=True, mcp=False)
def change_project_role():
    import humans
    import projects

    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目处于只读状态", 409)
    payload = request.get_json(silent=True) or {}
    member_id, role = payload.get("member_id"), payload.get("role")
    if type(member_id) is not int or not isinstance(role, str) or role not in PROJECT_ROLES:
        return fail("选择当前团队成员与有效项目角色")
    with store.tx() as db:
        if not db.execute("SELECT id FROM members WHERE id=? AND role='member'", (member_id,)).fetchone():
            return fail("当前团队普通成员不存在", 404)
        grants = store.get_cfg_in_tx(db, "enterprise_project_roles", {}, for_update=True)
        if role == "member":
            grants.pop(str(member_id), None)
        else:
            grants[str(member_id)] = role
        store.set_cfg_in_tx(db, "enterprise_project_roles", grants)
    humans.audit("enterprise.role_change", f"member:{member_id}", {"role": role})
    return ok(member_id=member_id, role=role)


@bp.get("/api/enterprise/audit/export")
@member_required(mcp=False)
def audit_export():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from humans.audit import _digest

    role = role_for(g.me)
    if role not in ("team_admin", "auditor"):
        return fail("需要管理员或审计员权限", 403)
    key_path = os.environ.get("TEAMAGENT_AUDIT_SIGNING_KEY")
    if not key_path:
        return fail("审计签名密钥尚未配置", 503)
    key = load_pem_private_key(Path(key_path).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        return fail("审计签名密钥须为 Ed25519", 503)
    pid = store.project_id()
    with store.project_scope("default"):
        records = store.rows("SELECT id,ts,project,actor,kind,target,detail,prev,hash FROM audit_log ORDER BY id")
    previous = ""
    visible = []
    for row in records:
        digest = _digest(previous, row["ts"], row["project"], row["actor"], row["kind"], row["target"], row["detail"])
        if row["prev"] != previous or row["hash"] != digest:
            return fail("审计链校验失败，暂停签名导出", 409, broken_at=row["id"])
        previous = digest
        if role == "team_admin" or row["project"] == pid:
            visible.append(row)
    payload = {
        "format": "teamagent.audit/v1", "team_id": store.team_id(),
        "project_id": "*" if role == "team_admin" else pid,
        "exported_at": time.time(), "chain_head": previous, "entries": visible,
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    artifact = {"payload": payload, "algorithm": "Ed25519", "signature": base64.b64encode(key.sign(canonical)).decode()}
    return Response(json.dumps(artifact, ensure_ascii=False), mimetype="application/json", headers={
        "Content-Disposition": 'attachment; filename="teamagent-audit.json"',
        "Cache-Control": "no-store",
    })


# Review desk for one existing member in the default example project.
_REVIEW_TEAM = "7425441a167d5e9ca6bc8ef0f2392213"
_FEEDBACK = "/api/enterprise/review-desk/frontend"
_KIND = "review.frontend_feedback"
_TARGET = "task:3"


def _desk_member(member):
    return (member["id"] == 3 and store.team_id() == _REVIEW_TEAM
            and store.project_id() == "default")


@bp.route(_FEEDBACK, methods=["GET", "POST"])
@member_required(mcp=False)
def frontend_feedback():
    # Feedback never changes task status, CI evidence or Git signoff.
    if not _desk_member(g.me) or role_for(g.me) != "reviewer":
        return fail("此入口只对当前项目的评审体验员开放", 403)
    task = store.row("SELECT status,assignee FROM tasks WHERE id=3")
    if not task or task["assignee"] == g.me["id"]:
        return fail("请由独立评审人核对交付", 403)
    rev = store.read_project_setting("repo_rev", 0)
    if request.method != "POST":
        row = store.row("SELECT ts,detail FROM audit_log WHERE project=? AND actor=? AND kind=? AND target=? ORDER BY id DESC LIMIT 1",
                        (store.project_id(), g.me["id"], _KIND, _TARGET))
        return ok(revision=rev, latest=dict(ts=row["ts"], **json.loads(row["detail"])) if row else None)
    import humans
    import projects
    if task["status"] != "review" or not projects.execution_allowed(g.me["id"]):
        return fail("任务状态已变化，请刷新后查看", 409)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or type(data.get("revision")) is not int or data["revision"] != rev:
        return fail("工程版本已更新，请重新核对", 409)
    checks, note = data.get("checks"), data.get("note")
    if not isinstance(checks, list) or len(checks) != 3 or any(x not in ("pass", "revise") for x in checks):
        return fail("请逐项填写验收意见")
    if not isinstance(note, str) or len(note) > 400 or ("revise" in checks and not note.strip()):
        return fail("请填写修改建议，限 400 字")
    detail = dict(revision=rev, checks=checks, note=note.strip())
    humans.audit(_KIND, _TARGET, detail)
    return ok(record=detail)

