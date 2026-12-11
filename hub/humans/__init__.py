"""人员协同子包：按领域拆分为 common / audit / assets / gates / delegation / tasks / planner。"""
import jobs
import llm
import store

from .common import (
    AGENT_BUNDLE, AGENT_STATES, INLINE_MIME, MAX_CRITERIA, MAX_FILE, OPEN,
    QUOTA_MB, STATUSES, TEXT_EXT, bp,
    _can_review, _criteria, _get, _int, _is_admin, _json, _load, _names,
    _project_active, _review_load, _words, members, suggest,
)
from .audit import _digest, audit, audit_entries, human_audit, verify_chain
from .assets import (
    _asset_dir, _asset_view, _blob, _can_access_asset, _can_manage_asset, _excerpt,
    _is_restricted, _quota_used, _safe_name, _visible, asset_ack, asset_delete,
    asset_distribute, asset_edit, asset_file, asset_inbox, asset_text, assets_list,
    assets_upload, get_asset, store_upload,
)
from .gates import (
    GATE_OPEN, GATE_SCOPES, GATE_TEMPLATES,
    _can_gate, _paper_task_ids, _start_problem, apply_gate, gate_blocking,
    gate_label, gate_waits, gates_cancel, gates_create, gates_list,
)
from .delegation import (
    AGENT_GUIDE, DIGITAL_ACTION, HUMAN_ACTION, _AGENT_PLACEHOLDER_RE,
    _cancel_linked_agent_task, _safe_owns, agent_dir, auto_delegate,
    human_agent, on_agent_done, queue_agent,
)
from .tasks import (
    _agent_pending, _closed, _prereqs, _record_submission, _submission_view,
    _task_view, create_task, gate, human_create, human_detail, human_edit,
    human_precheck, human_review, human_start, human_submit, human_suggest,
    human_tasks, precheck,
)
from .planner import HPLAN_SYS, do_plan, human_plan

from . import web_ai  # noqa: E402,F401  第 08 段：网页 AI 执行
