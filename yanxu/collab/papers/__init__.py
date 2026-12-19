"""科研论文协作子包：按领域拆分为 common / crud / sections / ai_assist / refs / planning / export。"""
import humans
import jobs
import llm
import store

from .common import (
    CITE, CITE_KEY, CORE_WORDS, DEFAULT_POLICY, KINDS, LOCK_SEC, MAX_CONTENT,
    MODES, NUMBER, OPEN_SEC, PLACEHOLDER, REF_KINDS, SEC_STATUS, STALL_SEC,
    SUG_KINDS, bp,
    _active, _can_edit, _can_manage, _check_mode, _get_paper_or_fail,
    _insert_section, _int, _is_admin, _json, _load, _lock_live, _members,
    _names, _numbers, _paper, _paper_view, _pending_proposal, _score,
    _section, _section_view, _stats, cite_keys, default_mode, is_core,
    policy, suggest_owner, words,
)
from .crud import (
    _template, create_paper, manuscript, paper_create, paper_detail,
    paper_edit, papers_list, papers_mine,
)
from .sections import (
    _can_review, _guard_write, _write, comment_add, comment_resolve, gate,
    land_draft, section_create, section_delete, section_detail, section_edit,
    section_lock, section_reopen, section_review, section_revision,
    section_save, section_submit, untouched_by_people,
)
from .ai_assist import (
    AI_RULES, DRAFT_SYS, POLISH_SYS, REVIEW_SYS, REVISE_SYS,
    _context, _finish_cloud_draft, _materials_text, _new_suggestion,
    _new_suggestion_for, _source_numbers, check_text, deep_draft, run_ai,
    section_ai, suggestion_accept, suggestion_add, suggestion_dismiss,
)
from .refs import (
    _auto_key, _bib_fields, add_refs, parse_bibtex, ref_delete, ref_verify,
    refs_add, refs_verify_all,
)
from .planning import (
    CHECK_SYS, FAST_PLAN, PLAN_SYS, REBALANCE_SYS,
    _apply_proposal, _claim_proposal, _member_brief, _members_full,
    do_check, do_plan, do_rebalance, normalize_plan, paper_check, paper_plan,
    paper_rebalance, paper_triage, proposal_apply, rebalance_candidates,
    rule_moves,
)
from .export import (
    _esc_tex, _ref_line, export, paper_export, paper_statement, statement,
)
