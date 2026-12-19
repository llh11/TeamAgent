"""Workspace storage. Permanently backed by the fixed single MySQL database (teamagent) with table-prefix isolation."""
import contextlib
import contextvars
import json
import os
import re
import sqlite3
import threading
import time
from shared import mysql_backend

STORAGE = os.environ.get("CLOUDPIVOT_STORAGE") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(STORAGE, exist_ok=True)
DB_PATH = os.path.join(STORAGE, "hub.sqlite3")

SCHEMA = """
CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS install_codes(code TEXT PRIMARY KEY, member_token TEXT NOT NULL, team TEXT NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS runner_nodes(id TEXT PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'cloud', label TEXT NOT NULL DEFAULT '',
  capabilities TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'ready', max_slots INTEGER NOT NULL DEFAULT 2,
  active_slots INTEGER NOT NULL DEFAULT 0, last_seen REAL NOT NULL DEFAULT 0, meta TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS mcp_tokens(member_id INTEGER PRIMARY KEY, digest TEXT NOT NULL UNIQUE, created_at REAL NOT NULL, scopes TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS protocol_idempotency(scope TEXT NOT NULL, idempotency_key TEXT NOT NULL,
  actor_id INTEGER NOT NULL, project_id TEXT NOT NULL DEFAULT 'default',
  team_id TEXT NOT NULL DEFAULT 'legacy', request_hash TEXT NOT NULL DEFAULT '',
  response_json TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY(scope, idempotency_key));
CREATE TABLE IF NOT EXISTS forge_eval_batches(id TEXT PRIMARY KEY, strategy_id TEXT NOT NULL,
  strategy_version TEXT NOT NULL, sample_version TEXT NOT NULL, model_version TEXT NOT NULL,
  env_id TEXT NOT NULL, budget_cny REAL NOT NULL DEFAULT 10.0, order_mode TEXT NOT NULL DEFAULT 'alternating',
  seed INTEGER NOT NULL DEFAULT 42, rules_json TEXT NOT NULL DEFAULT '{}', verdict TEXT NOT NULL DEFAULT 'pending',
  summary_json TEXT NOT NULL DEFAULT '{}', governance_state TEXT NOT NULL DEFAULT 'candidate',
  approved_team TEXT DEFAULT '', reviewed_by INTEGER, reviewed_at REAL, created_by INTEGER, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS forge_eval_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT NOT NULL,
  task_id TEXT NOT NULL, split TEXT NOT NULL, category TEXT NOT NULL, mode TEXT NOT NULL,
  run_order INTEGER NOT NULL, strategy_id TEXT NOT NULL, strategy_version TEXT NOT NULL,
  sample_version TEXT NOT NULL, executor TEXT NOT NULL, model_version TEXT NOT NULL, env_id TEXT NOT NULL,
  budget_cny REAL NOT NULL, exit_code INTEGER NOT NULL, artifact_sha256 TEXT NOT NULL DEFAULT '',
  duration_sec REAL NOT NULL DEFAULT 0, review_sec REAL NOT NULL DEFAULT 0, rework_count INTEGER NOT NULL DEFAULT 0,
  cost_cny REAL NOT NULL DEFAULT 0, severe_error INTEGER NOT NULL DEFAULT 0,
  check_detail TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS forge_strategy_governance(strategy_id TEXT PRIMARY KEY, state TEXT NOT NULL DEFAULT 'candidate',
  prev_state TEXT NOT NULL DEFAULT 'candidate', last_batch_id TEXT DEFAULT '', approved_team TEXT DEFAULT '',
  share_authorized INTEGER NOT NULL DEFAULT 0, share_applicability TEXT NOT NULL DEFAULT '',
  updated_by INTEGER, updated_at REAL NOT NULL, history_json TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS member_calendars(member_id INTEGER PRIMARY KEY, calendar TEXT NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS calendar_imports(member_id INTEGER PRIMARY KEY, request_id TEXT NOT NULL,
  actor INTEGER NOT NULL, started REAL NOT NULL, state TEXT NOT NULL, result TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS members(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE,
  role TEXT DEFAULT 'member', token TEXT UNIQUE, relay_key TEXT UNIQUE, skills TEXT DEFAULT '',
  budget_cny REAL DEFAULT 0, spent_cny REAL DEFAULT 0, last_seen REAL DEFAULT 0,
  activity TEXT DEFAULT '', created_at REAL);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT,
  detail TEXT DEFAULT '', assignee INTEGER, status TEXT DEFAULT 'todo', priority INTEGER DEFAULT 5,
  est_min INTEGER DEFAULT 30, deps TEXT DEFAULT '[]', owns TEXT DEFAULT '[]', accept TEXT DEFAULT '',
  skill TEXT DEFAULT '', progress INTEGER DEFAULT 0, created_at REAL, started_at REAL, finished_at REAL,
  attempts INTEGER DEFAULT 0, blocked_at REAL, last_note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS task_leases(task_id INTEGER PRIMARY KEY, member_id INTEGER NOT NULL,
 node TEXT NOT NULL, run TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS executor_sessions(member_id INTEGER NOT NULL, node TEXT NOT NULL, run TEXT NOT NULL,
 PRIMARY KEY(member_id,node));
CREATE TABLE IF NOT EXISTS task_deliveries(task_id INTEGER PRIMARY KEY, paper_pending INTEGER NOT NULL,
 human_pending INTEGER NOT NULL, files TEXT NOT NULL, claim REAL NOT NULL, error TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, member_id INTEGER,
  task_id INTEGER, kind TEXT, msg TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, rev INTEGER, sha TEXT, size INTEGER,
  author INTEGER, task_id INTEGER, updated_at REAL, deleted INTEGER DEFAULT 0, content BLOB);
CREATE TABLE IF NOT EXISTS file_history(id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT, rev INTEGER,
  sha TEXT, author INTEGER, task_id INTEGER, ts REAL, deleted INTEGER, content BLOB);
CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, member_id INTEGER,
  model TEXT, in_tok INTEGER, out_tok INTEGER, cost REAL, path TEXT);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, state TEXT,
  result TEXT, created_at REAL, finished_at REAL, lease_until REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS git_task_links(provider TEXT, kind TEXT, remote_id TEXT, task_id INTEGER,
  state TEXT, url TEXT, updated REAL, external_key TEXT DEFAULT '', repo_identity TEXT DEFAULT '',
  head_sha TEXT DEFAULT '', branch TEXT DEFAULT '', event_ts REAL DEFAULT 0, meta TEXT DEFAULT '{}',
  PRIMARY KEY(provider, kind, remote_id));
-- 第 27 步：外部 AI 编程工具提交成果时的 AI 使用自述（报告里标注“自述”）
CREATE TABLE IF NOT EXISTS ai_self_reports(id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER, task_id INTEGER,
  client TEXT DEFAULT '', tool TEXT DEFAULT '', model TEXT DEFAULT '', stage TEXT DEFAULT '', no_ai INTEGER DEFAULT 0, ts REAL);
CREATE TABLE IF NOT EXISTS git_external_pushes(task_id INTEGER PRIMARY KEY, branch TEXT, head_sha TEXT, mark INTEGER DEFAULT 0,
  pushed_at REAL, error TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS git_webhook_deliveries(delivery_id TEXT PRIMARY KEY, provider TEXT NOT NULL,
  event_type TEXT DEFAULT '', status TEXT DEFAULT 'processed', task_id INTEGER, external_key TEXT DEFAULT '',
  event_ts REAL DEFAULT 0, payload TEXT DEFAULT '', error TEXT DEFAULT '', attempts INTEGER DEFAULT 1,
  created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS git_delivery_records(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL,
  project_id TEXT NOT NULL, external_issue_key TEXT DEFAULT '', external_issue_url TEXT DEFAULT '',
  pr_key TEXT DEFAULT '', pr_url TEXT DEFAULT '', branch TEXT DEFAULT '', head_sha TEXT DEFAULT '',
  ci_status TEXT DEFAULT '', ci_checks TEXT DEFAULT '[]', review_digest TEXT DEFAULT '',
  signoff_by INTEGER, signoff_at REAL, backlink_url TEXT DEFAULT '', backlink_status TEXT DEFAULT 'recorded_local',
  delivery_seq INTEGER DEFAULT 1, record_json TEXT NOT NULL, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_gdel_task ON git_delivery_records(task_id, id);
CREATE TABLE IF NOT EXISTS pilot_records(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL,
  team_label TEXT NOT NULL, track TEXT NOT NULL, arm TEXT NOT NULL, task_type TEXT DEFAULT '',
  difficulty TEXT DEFAULT 'medium', task_ref TEXT DEFAULT '', source TEXT DEFAULT 'real_pilot',
  dedup_key TEXT DEFAULT '', week_key TEXT DEFAULT '', confirmed_at REAL, approved_at REAL,
  delivered_at REAL, qualified INTEGER DEFAULT 0, first_pass INTEGER, rework_within_14d INTEGER,
  rework_count INTEGER DEFAULT 0, repro_passed INTEGER, independent_reuse INTEGER DEFAULT 0,
  failure_reason TEXT DEFAULT '', model_cost_cny REAL, compute_cost_cny REAL,
  human_review_min REAL, wait_min REAL, rollback_min REAL, existing_ai_tools TEXT DEFAULT '',
  authorized INTEGER DEFAULT 1, note TEXT DEFAULT '', created_by INTEGER, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_pilot_proj ON pilot_records(project_id, source, id);
CREATE TABLE IF NOT EXISTS runner_jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, runner_id TEXT NOT NULL,
  project_id TEXT NOT NULL, task_id INTEGER NOT NULL, claim_token TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'isolated', image TEXT NOT NULL DEFAULT 'python:3.12-slim',
  state TEXT NOT NULL DEFAULT 'claimed', command TEXT NOT NULL, workspace_snapshot TEXT DEFAULT '{}',
  inputs TEXT DEFAULT '[]', outputs TEXT DEFAULT '[]', data_scope TEXT DEFAULT '{}',
  limits TEXT DEFAULT '{}', exit_code INTEGER, artifact_digests TEXT DEFAULT '{}',
  output_dir TEXT DEFAULT '', error TEXT DEFAULT '', next_step TEXT DEFAULT '',
  delivery_id TEXT DEFAULT '', attempts INTEGER DEFAULT 1, claimed_by INTEGER,
  started_at REAL, finished_at REAL, updated_at REAL NOT NULL, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_rjobs_task ON runner_jobs(project_id, task_id, id);
CREATE TABLE IF NOT EXISTS runner_node_keys(runner_id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE, prefix TEXT NOT NULL DEFAULT '',
  version INTEGER NOT NULL DEFAULT 1, created_by INTEGER, created_at REAL NOT NULL, rotated_at REAL, revoked_at REAL, last_used REAL);
CREATE TABLE IF NOT EXISTS runner_heartbeats(id INTEGER PRIMARY KEY AUTOINCREMENT, runner_id TEXT NOT NULL, ts REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'ready', active_slots INTEGER NOT NULL DEFAULT 0, docker_ok INTEGER NOT NULL DEFAULT 1,
  agent_version TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_rhb_runner ON runner_heartbeats(runner_id, ts);
CREATE TABLE IF NOT EXISTS runner_directives(id INTEGER PRIMARY KEY AUTOINCREMENT, runner_id TEXT NOT NULL, team_id TEXT NOT NULL DEFAULT 'legacy',
  project_id TEXT NOT NULL DEFAULT 'default', job_id INTEGER NOT NULL, kind TEXT NOT NULL, created_at REAL NOT NULL, acked_at REAL);
CREATE INDEX IF NOT EXISTS ix_rdir_runner ON runner_directives(runner_id, acked_at, id);
CREATE TABLE IF NOT EXISTS job_stream(job_id INTEGER PRIMARY KEY, stage TEXT, stages TEXT DEFAULT '[]',
  text TEXT DEFAULT '', chars INTEGER DEFAULT 0, think_chars INTEGER DEFAULT 0, updated REAL);
CREATE TABLE IF NOT EXISTS presence(member_id INTEGER PRIMARY KEY, seen REAL, host TEXT, ver TEXT,
  workdir TEXT, mode TEXT, cpu_note TEXT);
CREATE TABLE IF NOT EXISTS agent_runtime(member_id INTEGER,node TEXT,seen REAL,accepting INTEGER,state TEXT,
  PRIMARY KEY(member_id,node));
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, member_id INTEGER,
  kind TEXT, text TEXT, task_id INTEGER);
CREATE INDEX IF NOT EXISTS ix_msg_kind ON messages(kind, id);
CREATE INDEX IF NOT EXISTS ix_usage_m ON usage(member_id);
CREATE INDEX IF NOT EXISTS ix_files_rev ON files(rev);
CREATE INDEX IF NOT EXISTS ix_file_history_rev ON file_history(rev);
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT,state TEXT,priority INTEGER,instructions TEXT,created REAL);
CREATE TABLE IF NOT EXISTS executor_controls(member_id INTEGER,node TEXT,paused INTEGER,note TEXT,
 actor INTEGER,updated REAL,PRIMARY KEY(member_id,node));
CREATE TABLE IF NOT EXISTS human_tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, detail TEXT DEFAULT '',
  role TEXT DEFAULT '', assignee INTEGER, reviewer INTEGER, status TEXT DEFAULT 'todo', priority INTEGER DEFAULT 5,
  due_ts REAL, deliverable TEXT DEFAULT '', criteria TEXT DEFAULT '[]', need_files INTEGER DEFAULT 0,
  source TEXT DEFAULT 'manual', source_task INTEGER, reason TEXT DEFAULT '', created_by INTEGER, created REAL,
  updated REAL, started REAL, finished REAL, rounds INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS human_submissions(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, member_id INTEGER,
  ts REAL, note TEXT, assets TEXT DEFAULT '[]', checks TEXT DEFAULT '[]', gate TEXT DEFAULT '{}', ai TEXT DEFAULT '{}',
  state TEXT DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS human_reviews(id INTEGER PRIMARY KEY AUTOINCREMENT, submission_id INTEGER, task_id INTEGER,
  reviewer INTEGER, ts REAL, decision TEXT, comment TEXT, items TEXT DEFAULT '[]');
CREATE INDEX IF NOT EXISTS ix_hsub_task ON human_submissions(task_id, id);
CREATE TABLE IF NOT EXISTS assets(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, sha TEXT, size INTEGER, mime TEXT,
  project TEXT DEFAULT '', folder TEXT DEFAULT '', tags TEXT DEFAULT '', note TEXT DEFAULT '', owner INTEGER,
  task_id INTEGER, state TEXT DEFAULT 'shared', version INTEGER DEFAULT 1, parent INTEGER, created REAL,
  deleted INTEGER DEFAULT 0, downloads INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS asset_receipts(asset_id INTEGER, member_id INTEGER, sender INTEGER, sent REAL, read REAL,
  note TEXT DEFAULT '', PRIMARY KEY(asset_id, member_id));
CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, project TEXT, actor INTEGER,
  kind TEXT, target TEXT, detail TEXT, prev TEXT, hash TEXT);
CREATE INDEX IF NOT EXISTS ix_audit_target ON audit_log(project, target, id);
CREATE TABLE IF NOT EXISTS issues(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, body TEXT, scope_kind TEXT DEFAULT '',
  scope TEXT DEFAULT '', task_id INTEGER, asker INTEGER, asker_agent INTEGER DEFAULT 0, assignee INTEGER,
  assignee_agent INTEGER DEFAULT 0, status TEXT DEFAULT 'open', resolution TEXT DEFAULT '', resolver INTEGER,
  resolver_agent INTEGER DEFAULT 0, assets TEXT DEFAULT '[]', source_msg INTEGER, rounds INTEGER DEFAULT 0,
  agent_state TEXT DEFAULT '', created REAL, updated REAL, resolved REAL, closed REAL);
CREATE INDEX IF NOT EXISTS ix_issues_assignee ON issues(assignee, status);
CREATE INDEX IF NOT EXISTS ix_issues_updated ON issues(updated);
CREATE TABLE IF NOT EXISTS issue_log(id INTEGER PRIMARY KEY AUTOINCREMENT, issue_id INTEGER, ts REAL, actor INTEGER,
  actor_agent INTEGER DEFAULT 0, kind TEXT, note TEXT DEFAULT '', detail TEXT DEFAULT '{}');
CREATE INDEX IF NOT EXISTS ix_issue_log ON issue_log(issue_id, id);
CREATE TABLE IF NOT EXISTS papers(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, kind TEXT DEFAULT 'paper', venue TEXT DEFAULT '',
  authors TEXT DEFAULT '', goal TEXT DEFAULT '', lang TEXT DEFAULT 'zh', cite_style TEXT DEFAULT 'numeric', deadline_ts REAL,
  ai_policy TEXT DEFAULT '{}', status TEXT DEFAULT 'active', proposal TEXT DEFAULT '', review TEXT DEFAULT '',
  created_by INTEGER, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS paper_sections(id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, ord REAL, title TEXT,
  brief TEXT DEFAULT '', mode TEXT DEFAULT 'human', core INTEGER DEFAULT 0, owner INTEGER, reviewer INTEGER,
  status TEXT DEFAULT 'todo', content TEXT DEFAULT '', rev INTEGER DEFAULT 0, words INTEGER DEFAULT 0,
  target_words INTEGER DEFAULT 0, deps TEXT DEFAULT '[]', materials TEXT DEFAULT '[]', due_ts REAL, lock_by INTEGER,
  lock_until REAL DEFAULT 0, reason TEXT DEFAULT '', created REAL, updated REAL, updated_by INTEGER, finished REAL);
CREATE INDEX IF NOT EXISTS ix_psec_paper ON paper_sections(paper_id, ord);
CREATE TABLE IF NOT EXISTS paper_revisions(id INTEGER PRIMARY KEY AUTOINCREMENT, section_id INTEGER, rev INTEGER, content TEXT,
  author INTEGER, origin TEXT DEFAULT 'human', suggestion_id INTEGER, note TEXT DEFAULT '', ts REAL, words INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_prev_section ON paper_revisions(section_id, rev);
CREATE TABLE IF NOT EXISTS paper_suggestions(id INTEGER PRIMARY KEY AUTOINCREMENT, section_id INTEGER, kind TEXT,
  state TEXT DEFAULT 'running', content TEXT DEFAULT '', detail TEXT DEFAULT '{}', base_rev INTEGER, origin TEXT DEFAULT 'ai',
  instruction TEXT DEFAULT '', requested_by INTEGER, decided_by INTEGER, created REAL, decided REAL);
CREATE INDEX IF NOT EXISTS ix_psug_section ON paper_suggestions(section_id, id);
CREATE TABLE IF NOT EXISTS paper_comments(id INTEGER PRIMARY KEY AUTOINCREMENT, section_id INTEGER, member_id INTEGER,
  quote TEXT DEFAULT '', text TEXT, resolved INTEGER DEFAULT 0, resolved_by INTEGER, created REAL, resolved_at REAL);
CREATE INDEX IF NOT EXISTS ix_pcom_section ON paper_comments(section_id, id);
CREATE TABLE IF NOT EXISTS paper_refs(id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, key TEXT, kind TEXT DEFAULT 'article',
  title TEXT DEFAULT '', authors TEXT DEFAULT '', year TEXT DEFAULT '', venue TEXT DEFAULT '', doi TEXT DEFAULT '',
  url TEXT DEFAULT '', note TEXT DEFAULT '', added_by INTEGER, created REAL, UNIQUE(paper_id, key));
CREATE TABLE IF NOT EXISTS paper_links(id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, kind TEXT, ref_id INTEGER,
  key TEXT DEFAULT '', category TEXT DEFAULT '', sections TEXT DEFAULT '[]', prefix TEXT DEFAULT '', est_hours REAL DEFAULT 0,
  due_ts REAL, reason TEXT DEFAULT '', deps TEXT DEFAULT '[]', created_by INTEGER, created REAL);
CREATE INDEX IF NOT EXISTS ix_plink_paper ON paper_links(paper_id, id);
CREATE INDEX IF NOT EXISTS ix_plink_task ON paper_links(kind, ref_id);
CREATE TABLE IF NOT EXISTS paper_search(id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, section_id INTEGER,
  queries TEXT DEFAULT '[]', results TEXT DEFAULT '[]', state TEXT DEFAULT 'running', error TEXT DEFAULT '',
  requested_by INTEGER, created REAL);
CREATE TABLE IF NOT EXISTS contracts(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT DEFAULT 'agent', task_id INTEGER,
  title TEXT DEFAULT '', body TEXT DEFAULT '', assumptions TEXT DEFAULT '[]', state TEXT DEFAULT 'proposed',
  version INTEGER DEFAULT 1, default_ts REAL, created_by INTEGER, created_agent INTEGER DEFAULT 0, agreed_by INTEGER,
  agreed_ts REAL, note TEXT DEFAULT '', created REAL, updated REAL);
CREATE INDEX IF NOT EXISTS ix_contracts_task ON contracts(kind, task_id, id);
CREATE TABLE IF NOT EXISTS paper_package(id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, item TEXT, version INTEGER,
  origin TEXT DEFAULT 'upload', asset_id INTEGER, url TEXT DEFAULT '', name TEXT DEFAULT '', sha TEXT DEFAULT '', size INTEGER DEFAULT 0,
  note TEXT DEFAULT '', checks TEXT DEFAULT '{}', member_id INTEGER, created REAL);
CREATE UNIQUE INDEX IF NOT EXISTS ix_ppkg_version ON paper_package(paper_id, item, version);
CREATE TABLE IF NOT EXISTS paper_snapshots(id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER NOT NULL,
  version INTEGER NOT NULL, created_by INTEGER, created_at REAL NOT NULL, digest TEXT NOT NULL, snapshot TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS ix_psnap_ver ON paper_snapshots(paper_id, version);
CREATE TABLE IF NOT EXISTS paper_repro_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER NOT NULL,
  snapshot_version INTEGER DEFAULT 0, snapshot_digest TEXT DEFAULT '', kind TEXT NOT NULL,
  runner_id INTEGER, runner_name TEXT DEFAULT '', status TEXT NOT NULL, reason_code TEXT DEFAULT '',
  error TEXT DEFAULT '', next_step TEXT DEFAULT '', env_info TEXT DEFAULT '{}', metrics TEXT DEFAULT '{}',
  evidence TEXT DEFAULT '{}', credentials TEXT DEFAULT '', created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_prepro_paper ON paper_repro_runs(paper_id, id);
CREATE TABLE IF NOT EXISTS signals(id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, project TEXT NOT NULL,
  subject_kind TEXT DEFAULT '', subject_id TEXT DEFAULT '', severity TEXT NOT NULL, audience TEXT DEFAULT '[]',
  evidence TEXT DEFAULT '{}', dedupe_key TEXT NOT NULL, actions TEXT DEFAULT '[]', state TEXT DEFAULT 'open',
  created_at REAL NOT NULL, updated_at REAL, resolved_at REAL, seen_count INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS signal_evals(slot TEXT PRIMARY KEY, ts REAL NOT NULL, owner TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, project TEXT DEFAULT '',
  signal_id INTEGER, type TEXT NOT NULL, severity TEXT DEFAULT 'info', title TEXT DEFAULT '', body TEXT DEFAULT '', link TEXT DEFAULT '',
  items TEXT DEFAULT '[]', n_items INTEGER DEFAULT 1, created_at REAL NOT NULL, deliver_at REAL NOT NULL, is_read INTEGER DEFAULT 0,
  dismissed INTEGER DEFAULT 0, snoozed_until REAL DEFAULT 0, acted_at REAL, channel_status TEXT DEFAULT '{}', digest INTEGER DEFAULT 0,
  day TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_notify_member ON notifications(member_id, deliver_at);
CREATE TABLE IF NOT EXISTS channel_bots(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, name TEXT DEFAULT '',
  webhook TEXT NOT NULL, secret TEXT DEFAULT '', types TEXT DEFAULT '[]', enabled INTEGER DEFAULT 1, fail_count INTEGER DEFAULT 0,
  last_status TEXT DEFAULT '', last_detail TEXT DEFAULT '', last_at REAL, disabled_reason TEXT DEFAULT '', created_by INTEGER, created_at REAL);
CREATE TABLE IF NOT EXISTS channel_outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER NOT NULL, message TEXT NOT NULL,
  state TEXT NOT NULL, attempts INTEGER DEFAULT 0, next_at REAL, owner TEXT, sent_at REAL, detail TEXT DEFAULT '', created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_outbox_state ON channel_outbox(state, next_at);
CREATE TABLE IF NOT EXISTS mail_outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, type TEXT NOT NULL,
  subject TEXT NOT NULL, text TEXT NOT NULL, html TEXT DEFAULT '', state TEXT NOT NULL, attempts INTEGER DEFAULT 0, next_at REAL,
  owner TEXT, sent_at REAL, detail TEXT DEFAULT '', day TEXT DEFAULT '', created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS mail_unsub_used(nonce TEXT PRIMARY KEY, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY AUTOINCREMENT, level TEXT NOT NULL, owner INTEGER, state TEXT NOT NULL,
  kind TEXT, title TEXT, body TEXT, tags TEXT DEFAULT '[]', sources TEXT DEFAULT '[]', source TEXT, flag TEXT DEFAULT '',
  refs INTEGER DEFAULT 0, last_ref REAL, last_useful REAL, review_notified REAL, reviewed_by INTEGER, created REAL, updated REAL,
  dedupe TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS memory_digests(member_id INTEGER PRIMARY KEY, text TEXT, items TEXT, created REAL);
CREATE TABLE IF NOT EXISTS report_exports(id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER, scope TEXT, target TEXT,
  format TEXT, kind TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS twin_prefs(member_id INTEGER PRIMARY KEY, prefs TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS twin_calls(id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, day TEXT NOT NULL, kind TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS twin_preps(project TEXT NOT NULL, task_id INTEGER NOT NULL, member_id INTEGER NOT NULL, data TEXT, text TEXT,
  source TEXT, created REAL, PRIMARY KEY(project, task_id, member_id));
CREATE TABLE IF NOT EXISTS twin_suggestions(id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL, task_id INTEGER NOT NULL,
  member_id INTEGER NOT NULL, day TEXT, reason TEXT, state TEXT, created REAL, dedupe TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS twin_prechecks(id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, task_id INTEGER, member_id INTEGER,
  items TEXT, source TEXT, created REAL);
CREATE TABLE IF NOT EXISTS twin_handovers(id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, project TEXT, data TEXT,
  text TEXT, state TEXT, to_member INTEGER, sent_at REAL, created REAL);
CREATE TABLE IF NOT EXISTS daily_prefs(member_id INTEGER PRIMARY KEY, prefs TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS daily_plans(member_id INTEGER NOT NULL, day TEXT NOT NULL, items TEXT, owner TEXT, created_at REAL,
  PRIMARY KEY(member_id, day));
CREATE TABLE IF NOT EXISTS daily_reports(id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER NOT NULL, day TEXT NOT NULL,
  slot TEXT NOT NULL UNIQUE, state TEXT NOT NULL, source TEXT DEFAULT '', data TEXT DEFAULT '{}', text TEXT DEFAULT '', owner TEXT,
  sent_at REAL, sent_project TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS contract_versions(contract_id INTEGER NOT NULL, version INTEGER NOT NULL, title TEXT, body TEXT,
  assumptions TEXT, ts REAL, PRIMARY KEY(contract_id, version));
CREATE TABLE IF NOT EXISTS rework_advice(task_id INTEGER NOT NULL, round TEXT NOT NULL, state TEXT NOT NULL, owner TEXT NOT NULL,
  text TEXT DEFAULT '', created_at REAL, PRIMARY KEY(task_id, round));
CREATE TABLE IF NOT EXISTS briefs(id INTEGER PRIMARY KEY AUTOINCREMENT, period TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'generating', owner TEXT NOT NULL, source TEXT DEFAULT '', data TEXT DEFAULT '{}', text TEXT DEFAULT '',
  created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS notify_prefs(member_id INTEGER PRIMARY KEY, prefs TEXT DEFAULT '{}', updated_at REAL);
CREATE TABLE IF NOT EXISTS notify_actions(notification_id INTEGER PRIMARY KEY, member_id INTEGER NOT NULL, action TEXT NOT NULL,
  params TEXT DEFAULT '{}', owner TEXT NOT NULL, result TEXT, created_at REAL NOT NULL);
"""

DEFAULTS = {
    "project_name": "未命名项目", "brief": "", "track": "", "duration_min": 500, "start_ts": None, "deadline_ts": None,
    "total_budget": 12000.0, "gift_cny": 50.0, "reserve_pct": 15.0,
    # DeepSeek models automatically fall back to built-in CNY pricing; users can override or add any other models.
    "prices": {},
    "relay_url": "", "deploy_site": "demo", "architecture": "", "planner_model": "deepseek-chat",
    "default_model": "deepseek-chat", "downgrade": {"below_cny": 0, "model": ""},
    "relay_secret": "", "cp_key": "", "repo_rev": 0, "require_owner_confirm": False, "timed": False,
    "plan_version": 0,
}

_lock = threading.Lock()
_ready = False
_team = contextvars.ContextVar('hub_team', default='legacy')
_project = contextvars.ContextVar('hub_project', default='default')
_tenant_ready = set()
TEAM_KEYS = {'team_name', 'team_brief', 'team_track', 'owner_member', 'total_budget', 'gift_cny', 'reserve_pct',
             'prices', 'relay_url', 'relay_secret', 'cp_key', 'default_model', 'planner_model', 'downgrade', 'own_upstream', 'calendar_vision_model',
             'model_account', 'model_account_grace_until', 'model_account_synced', 'tokendance_auto_reconcile',
             'tokendance_reconcile_day', 'features', 'features_migrated', 'notify_defaults', 'proactive', 'tokendance_health', 'brief_schedule'}
# 账号注册后新建的团队使用平台的模型中转。团队配置里只回退公开的中转地址; 中转密钥由 relay_secret() 在服务端内部读取,
# 平台单价只在授权计费时使用(budget.authorize), 都不进入团队配置, 保持团队之间的数据隔离。
# Identity, device presence and money belong to the team. Work and executor leases
# belong to a project. Qualify shared tables on project connections, including joins
# and transactional writes; never copy identities or balances into project databases.
SHARED_TABLES = {'members', 'usage', 'presence', 'agent_nodes', 'runner_nodes', 'runner_node_keys', 'runner_heartbeats', 'runner_directives', 'member_calendars', 'calendar_imports', 'mcp_tokens', 'agents', 'agent_actions'}


def project_id():
    return _project.get()


@contextlib.contextmanager
def project_scope(pid):
    mark = _project.set(pid)
    try:
        yield
    finally:
        _project.reset(mark)


def team_id():
    return _team.get()


EXECUTOR_TTL = 60


def shared_table(db, table):
    if not getattr(db, 'shared', False):
        return table
    return mysql_backend.quote(mysql_backend.physical_table(db.shared, table))


def executor_live(db, member, node, now, run=''):
    row = db.execute(
        "SELECT COALESCE(s.run,'') AS run FROM agent_runtime r LEFT JOIN executor_sessions s "
        "ON s.member_id=r.member_id AND s.node=r.node WHERE r.member_id=? AND r.node=? AND (r.accepting=1 OR r.state='draining') AND r.seen>? "
        "AND NOT EXISTS (SELECT 1 FROM executor_controls c WHERE c.member_id=r.member_id "
        "AND c.node IN (r.node,'') AND c.paused=1)", (member, node, now - EXECUTOR_TTL)).fetchone()
    return bool(row and row['run'] == run)


def executor_status(db=None, now=None):
    """A device/CLI heartbeat never grants executor availability. Any live executor can accept."""
    own = db is None
    db = db or conn()
    try:
        now = time.time() if now is None else now
        out = {}
        for r in db.execute('SELECT * FROM agent_runtime ORDER BY seen'):
            mid = r['member_id']
            current = out.setdefault(mid, dict(online=False, seen=0, state='offline', node=''))
            paused = db.execute("SELECT 1 FROM executor_controls WHERE member_id=? AND node IN (?, '') AND paused=1",(mid,r['node'])).fetchone()
            live = now-r['seen'] < EXECUTOR_TTL and bool(r['accepting']) and r['state'] != 'draining' and not paused
            if live or not current['online']:
                current.update(online=live, seen=r['seen'], node=r['node'] or '', state=r['state'] if now-r['seen'] < EXECUTOR_TTL else 'offline')
                if paused:current['state']='paused'
        return out
    finally:
        if own: db.close()


def database_path(tid=None):
    tid = tid or team_id()
    return DB_PATH if tid == 'legacy' else os.path.join(STORAGE, 'teams', tid, 'hub.sqlite3')


def project_path(pid=None):
    pid = pid or project_id()
    return database_path() if pid == 'default' else os.path.join(os.path.dirname(database_path()), 'projects', pid, 'hub.sqlite3')


_SHARED_SYNC_TABLES = ('members', 'mcp_tokens', 'presence', 'agent_nodes', 'runner_nodes', 'runner_node_keys',
                       'runner_heartbeats', 'runner_directives', 'member_calendars', 'calendar_imports')


def _sync_shared_tables_sqlite(project_db_path):
    """本地 SQLite 验收模式：项目库初始建立时，从团队库同步 members 等共享表快照。"""
    team_db = database_path()
    if os.path.abspath(team_db) == os.path.abspath(project_db_path) or not os.path.isfile(team_db):
        return
    try:
        raw = sqlite3.connect(project_db_path, timeout=30)
        try:
            raw.execute("ATTACH DATABASE ? AS teamdb", (team_db,))
            for table in _SHARED_SYNC_TABLES:
                try:
                    cols = [r[1] for r in raw.execute(f"PRAGMA main.table_info({table})")]
                    tcols = [r[1] for r in raw.execute(f"PRAGMA teamdb.table_info({table})")]
                    common = [c for c in cols if c in tcols]
                    if not common:
                        continue
                    collist = ", ".join(common)
                    raw.execute(f"INSERT OR REPLACE INTO main.{table} ({collist}) SELECT {collist} FROM teamdb.{table}")
                except sqlite3.Error:
                    continue
            raw.commit()
            raw.execute("DETACH DATABASE teamdb")
        finally:
            raw.close()
    except sqlite3.Error:
        pass


def connect_file(path, *, project=False):
    return mysql_backend.Connection(path, STORAGE)


def database_exists(path):
    return os.path.isdir(os.path.dirname(path)) and mysql_backend.exists(path, STORAGE)


@contextlib.contextmanager
def team_scope(tid):
    mark = _team.set(tid)
    project_mark = _project.set('default')
    try:
        yield
    finally:
        _project.reset(project_mark)
        _team.reset(mark)


PLAN_COLUMNS = (("planned_start", "REAL"), ("planned_end", "REAL"), ("schedule_issue", "TEXT DEFAULT ''"))


def _migrate(c):
    """旧库补列(线上数据保留)。多个 worker 同时迁移时, 后到的会撞上 duplicate column, 忽略即可。"""
    have = {r[1] for r in c.execute("PRAGMA table_info(tasks)")}
    for name, ddl in (("attempts", "INTEGER DEFAULT 0"), ("blocked_at", "REAL"), ("last_note", "TEXT DEFAULT ''"),
                      ("assignment_locked", "INTEGER DEFAULT 0"), ("recovery_at", "REAL DEFAULT 0"),
                      ("recovery_note", "TEXT DEFAULT ''"), ("recovery_tried", "TEXT DEFAULT '[]'"),
                      ("wait_human", "TEXT DEFAULT '[]'"),
                      # 编排: hard_deps=必须等真实产出的依赖(不能按前提约定先行); contract_used=按约定开工时记录的上游版本
                      ("hard_deps", "TEXT DEFAULT '[]'"), ("contract_used", "TEXT DEFAULT '[]'"),
                      ("review_required", "INTEGER DEFAULT 0"), ("review_result", "TEXT DEFAULT ''"),
                      # 人机融合分工与负责人确认: assign_reason=分工依据, confirm_state=auto/pending/confirmed/adjusted, owner_guidance=负责人经验指导
                      ("assign_reason", "TEXT DEFAULT ''"), ("confirm_state", "TEXT DEFAULT 'auto'"),
                      # 第 26 步：外部仓库的 PR / MR 合并时间
                      ("merged_at", "REAL"),
                      ("confirmed_by", "INTEGER"), ("confirmed_at", "REAL"),
                      ("owner_guidance", "TEXT DEFAULT ''"),
                      # 2.6.3 约定复核结构化关联: 原任务、上游键(agent:<id>|human:<id>)与约定编号
                      ("recheck_source", "INTEGER"), ("recheck_upstream", "TEXT DEFAULT ''"),
                      ("recheck_contract", "INTEGER"),
                      # 2.6.4 研发结构化必验项（稳定 ID + 描述 + 可选路径）
                      ("accept_items", "TEXT DEFAULT '[]'"), *PLAN_COLUMNS):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE tasks ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError:
                pass
    # 3.4.0 受管执行: 取消响应耗时与真实资源计量
    have = {r[1] for r in c.execute("PRAGMA table_info(runner_jobs)")}
    for name, ddl in (("cancel_requested_at", "REAL"), ("cancel_confirmed_at", "REAL"), ("cpu_seconds", "REAL"),
                      ("peak_memory_mb", "REAL"), ("wall_ms", "REAL"), ("container_name", "TEXT DEFAULT ''"),
                      ("node_version", "INTEGER DEFAULT 0")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE runner_jobs ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e).lower():
                    raise
    have = {r[1] for r in c.execute("PRAGMA table_info(git_task_links)")}
    for name, ddl in (("external_key", "TEXT DEFAULT ''"), ("repo_identity", "TEXT DEFAULT ''"),
                      ("head_sha", "TEXT DEFAULT ''"), ("branch", "TEXT DEFAULT ''"),
                      ("event_ts", "REAL DEFAULT 0"), ("meta", "TEXT DEFAULT '{}'")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE git_task_links ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError:
                pass
    have = {r[1] for r in c.execute("PRAGMA table_info(members)")}
    for name, ddl in (("ai_experience", "TEXT DEFAULT ''"), ("ai_endpoint", "TEXT DEFAULT ''")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE members ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e).lower():
                    raise
    have = {r[1] for r in c.execute("PRAGMA table_info(members)")}
    if "token_hash" not in have:   # 成员令牌摘要（SHA-256），鉴权只按摘要匹配
        try:
            c.execute("ALTER TABLE members ADD COLUMN token_hash TEXT")
        except sqlite3.OperationalError:
            pass
    try:
        c.execute("CREATE INDEX IF NOT EXISTS ix_members_token_hash ON members(token_hash)")
    except sqlite3.OperationalError:
        pass
    have = {r[1] for r in c.execute("PRAGMA table_info(mcp_tokens)")}
    if "scopes" not in have:
        try:
            c.execute("ALTER TABLE mcp_tokens ADD COLUMN scopes TEXT NOT NULL DEFAULT ''")
        except sqlite3.OperationalError:
            pass
    have = {r[1] for r in c.execute("PRAGMA table_info(protocol_idempotency)")}
    for name, ddl in (("team_id", "TEXT NOT NULL DEFAULT 'legacy'"), ("request_hash", "TEXT NOT NULL DEFAULT ''")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE protocol_idempotency ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError:
                pass
    have = {r[1] for r in c.execute("PRAGMA table_info(usage)")}
    for name, ddl in (("request_id", "TEXT"), ("upstream", "TEXT DEFAULT 'platform'"), ("cache_read_tok", "INTEGER DEFAULT 0"),
                      ("cache_write_tok", "INTEGER DEFAULT 0"), ("ordinary_in_tok", "INTEGER DEFAULT 0"),
                      ("billing_status", "TEXT DEFAULT 'legacy'"), ("price_snapshot", "TEXT"),
                      ("breakdown", "TEXT"), ("raw_usage", "TEXT")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE usage ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e).lower():
                    raise
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_usage_request ON usage(request_id) WHERE request_id IS NOT NULL")
    for idx_sql in (
        "CREATE INDEX IF NOT EXISTS ix_tasks_assignee ON tasks(assignee)",
        "CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts)",
        "CREATE INDEX IF NOT EXISTS ix_usage_ts ON usage(ts)",
    ):
        try:
            c.execute(idx_sql)
        except sqlite3.OperationalError:
            pass
    have = {r[1] for r in c.execute("PRAGMA table_info(projects)")}
    if "kind" not in have:  # 项目性质: dev 开发项目 / research 科研论文项目
        try:
            c.execute("ALTER TABLE projects ADD COLUMN kind TEXT DEFAULT 'dev'")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e).lower():
                raise
    for table, name, ddl in (("paper_sections", "cite_check", "TEXT DEFAULT ''"), ("paper_links", "provenance", "TEXT DEFAULT ''"),
                             ("paper_links", "input_assets", "TEXT DEFAULT '[]'"),
                             ("paper_links", "block_steps", "TEXT DEFAULT ''"),
                             ("job_stream", "model_calls", "TEXT DEFAULT '[]'"),
                             ("events", "payload", "TEXT"),
                             ("jobs", "lease_until", "REAL DEFAULT 0"),
                             ("paper_suggestions", "job_id", "INTEGER"),
                             ("papers", "plan_job", "INTEGER"), ("papers", "draft_instruction", "TEXT DEFAULT ''"),
                             ("papers", "auto_draft", "INTEGER NOT NULL DEFAULT 0"),
                             ("papers", "proposal_claim", "REAL NOT NULL DEFAULT 0"),
                             ("tasks", "cloud_draft", "INTEGER"),
                             ("assets", "package_locked", "INTEGER NOT NULL DEFAULT 0"),
                             ("papers", "package", "TEXT DEFAULT '{}'"),   # Research Package: 检查点与冻结设置
                             ("files", "reuse_source", "TEXT DEFAULT ''"),
                             ("file_history", "reuse_source", "TEXT DEFAULT ''")):
        if name not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:  # 引用核验结果 / 实验运行溯源
            try:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e).lower():
                    raise
    have = {r[1] for r in c.execute("PRAGMA table_info(paper_refs)")}
    # 文献来源与核实: Agent 检索导入的条目须由人核实后才能引用
    for name, ddl in (("source", "TEXT DEFAULT 'manual'"), ("verified", "INTEGER DEFAULT 1"), ("abstract", "TEXT DEFAULT ''")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE paper_refs ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e).lower():
                    raise
    have = {r[1] for r in c.execute("PRAGMA table_info(human_tasks)")}
    # 人员任务进入统一编排: deps=前置人员任务, wait_tasks=前置 Agent 任务, est_min=预计人工分钟
    # Agent 代办(与人工上传并行的第二条提交通道): agent_task=代办的 Agent 任务, agent_auto=完成后自动提交审核,
    # agent_state=running/done/failed/cancelled, agent_assets=自动上传到资料库的成果
    # 前置事项(先决条件): gate=模板键(budget/schedule/…/custom), 非空表示这是人工先决步骤;
    # gate_scope=all 阻塞项目未开工任务, paper 限当前论文, some 只阻塞指定任务
    for name, ddl in (("deps", "TEXT DEFAULT '[]'"), ("wait_tasks", "TEXT DEFAULT '[]'"), ("est_min", "INTEGER DEFAULT 0"),
                      ("agent_task", "INTEGER"), ("agent_auto", "INTEGER DEFAULT 0"), ("agent_state", "TEXT DEFAULT ''"),
                      ("agent_assets", "TEXT DEFAULT '[]'"), ("agent_note", "TEXT DEFAULT ''"),
                      ("gate", "TEXT DEFAULT ''"), ("gate_scope", "TEXT DEFAULT ''"), ("execution_mode", "TEXT DEFAULT 'auto'"), *PLAN_COLUMNS):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE human_tasks ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e).lower():
                    raise
    have = {r[1] for r in c.execute("PRAGMA table_info(paper_sections)")}
    for name, ddl in (
        ("review_rev", "INTEGER"), ("approved_rev", "INTEGER"),
        ("ai_confirmed_rev", "INTEGER"), ("ai_confirmed_by", "INTEGER"), ("ai_confirmed_at", "REAL"),
        *PLAN_COLUMNS,
    ):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE paper_sections ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e).lower():
                    raise
    if "origin" not in {r[1] for r in c.execute("PRAGMA table_info(human_submissions)")}:  # human=人工上传, agent=Agent 代办
        try:
            c.execute("ALTER TABLE human_submissions ADD COLUMN origin TEXT DEFAULT 'human'")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e).lower():
                raise
    c.execute("UPDATE tasks SET status='cancelled',blocked_at=NULL,finished_at=COALESCE(finished_at,?) "
              "WHERE status NOT IN ('done','cancelled') AND ("
              "(status='blocked' AND attempts=99 AND last_note IN ('关联人员代办已取消','关联人员任务已结束')) "
              "OR id IN (SELECT agent_task FROM human_tasks WHERE agent_state='cancelled'))", (time.time(),))
    c.execute("DELETE FROM task_leases WHERE task_id IN (SELECT id FROM tasks WHERE status='cancelled')")
    have = {r[1] for r in c.execute("PRAGMA table_info(messages)")}
    # target: 问成员 Agent / 提问题时的对象; issue_id: 问题卡片与进度; as_agent: 由成员的 Agent 发出
    for name, ddl in (("target", "INTEGER"), ("issue_id", "INTEGER"), ("as_agent", "INTEGER DEFAULT 0")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE messages ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e).lower():
                    raise


def conn():
    global _ready
    path = project_path()
    c = connect_file(path, project=True)
    c.execute("PRAGMA busy_timeout=30000")
    c.execute("PRAGMA synchronous=NORMAL")
    c.execute("PRAGMA cache_size=-8000")
    c.execute("PRAGMA temp_store=MEMORY")
    def ready():
        if path not in _tenant_ready:
            return False
        return _ready if team_id() == 'legacy' and project_id() == 'default' else True
    if not ready():
        with _lock:
            if not ready():
                c.executescript(SCHEMA)
                _migrate(c)
                if mysql_backend.sqlite_mode() and project_id() != 'default':
                    _sync_shared_tables_sqlite(path)
                _tenant_ready.add(path)
                if team_id() == 'legacy' and project_id() == 'default':
                    _ready = True
    if project_id() != 'default':
        c.shared = mysql_backend.schema_name(database_path(), STORAGE)
    return c


def sync_sqlite_shared_table(table):
    """本地 SQLite 验收模式：把团队库里的共享表（如 agent_nodes）结构+数据同步到当前项目库。"""
    if not mysql_backend.sqlite_mode() or project_id() == 'default':
        return
    path = project_path()
    team_db = database_path()
    if os.path.abspath(team_db) == os.path.abspath(path) or not os.path.isfile(team_db) or not os.path.isfile(path):
        return
    try:
        raw = sqlite3.connect(path, timeout=30)
        try:
            raw.execute("ATTACH DATABASE ? AS teamdb", (team_db,))
            row = raw.execute("SELECT sql FROM teamdb.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
            if row and row[0]:
                ddl = row[0].replace("CREATE TABLE IF NOT EXISTS", "CREATE TABLE IF NOT EXISTS")
                if "IF NOT EXISTS" not in ddl.upper():
                    ddl = ddl.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS", 1)
                raw.execute(ddl)
                cols = [r[1] for r in raw.execute(f"PRAGMA main.table_info({table})")]
                tcols = [r[1] for r in raw.execute(f"PRAGMA teamdb.table_info({table})")]
                common = [c for c in cols if c in tcols]
                if common:
                    collist = ", ".join(common)
                    raw.execute(f"INSERT OR REPLACE INTO main.{table} ({collist}) SELECT {collist} FROM teamdb.{table}")
                raw.commit()
            raw.execute("DETACH DATABASE teamdb")
        finally:
            raw.close()
    except sqlite3.Error:
        pass


_tx_state = threading.local()


def _active_sqlite_tx():
    if not mysql_backend.sqlite_mode():
        return None
    txc = getattr(_tx_state, 'conn', None)
    if txc is not None and getattr(txc, 'path', None) == project_path():
        return txc
    return None


def rows(sql, args=()):
    txc = _active_sqlite_tx()
    if txc is not None:
        return [dict(r) for r in txc.execute(sql, args).fetchall()]
    c = conn()
    try:
        return [dict(r) for r in c.execute(sql, args).fetchall()]
    finally:
        c.close()


def row(sql, args=()):
    r = rows(sql, args)
    return r[0] if r else None


def run(sql, args=()):
    txc = _active_sqlite_tx()
    if txc is not None:
        return txc.execute(sql, args).lastrowid
    c = conn()
    try:
        return c.execute(sql, args).lastrowid
    finally:
        c.close()


@contextlib.contextmanager
def tx():
    if mysql_backend.sqlite_mode():
        # 本地 SQLite 验收模式：同一线程同一库复用同一个事务连接，避免单写者锁冲突
        cur = getattr(_tx_state, 'conn', None)
        if cur is not None and getattr(cur, 'path', None) == project_path():
            _tx_state.depth = getattr(_tx_state, 'depth', 0) + 1
            try:
                yield cur
            finally:
                _tx_state.depth -= 1
            return
        c = conn()
        c.execute("BEGIN IMMEDIATE")
        _tx_state.conn = c
        _tx_state.depth = 1
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            try:
                c.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            _tx_state.conn = None
            _tx_state.depth = 0
            c.close()
        return
    c = conn()
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.execute("COMMIT")
    except BaseException:
        try:
            c.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        c.close()


def read_project_setting(key, default=None):
    value = row("SELECT value FROM config WHERE key=?", (key,))
    return json.loads(value["value"]) if value else default


def conf():
    out = dict(DEFAULTS)
    for r in rows("SELECT key, value FROM config"):
        out[r["key"]] = json.loads(r["value"])
    from shared.cpclient import current_site_url
    out['relay_url'] = current_site_url(out['relay_url'])
    if project_id() != 'default':
        with project_scope('default'):
            base = conf()
        out.update({k: base[k] for k in TEAM_KEYS | {'relay_shared', 'platform_mode'} if k in base})
    elif team_id() != 'legacy':
        if not out.get('relay_url'):
            with team_scope('legacy'):
                out['relay_url'] = conf()['relay_url']
            out['relay_shared'] = True
        out['platform_mode'] = not out.get('own_upstream')
    return out


def relay_secret():
    """与模型服务通信的密钥: 团队自己配置的模型服务用团队密钥, 共用平台模型服务时用平台密钥。只在服务端使用。"""
    cfg = conf()
    if cfg.get('relay_secret') or team_id() == 'legacy' or not cfg.get('relay_shared'):
        return cfg.get('relay_secret') or ''
    with team_scope('legacy'):
        return conf().get('relay_secret') or ''


def relay_admin_secret():
    """调用中转 /admin 接口的独立管理密钥；共用平台中转时取平台配置。只在服务端使用。"""
    cfg = conf()
    if cfg.get('relay_admin_secret'):
        return cfg['relay_admin_secret']
    if team_id() != 'legacy' and cfg.get('relay_shared'):
        with team_scope('legacy'):
            got = conf().get('relay_admin_secret') or ''
        if got:
            return got
    env = (os.environ.get('RELAY_ADMIN_SECRET') or '').strip()
    if env:
        return env
    for path in (os.path.join(STORAGE, 'relay_admin.secret'),
                 os.path.join(os.path.dirname(os.path.abspath(STORAGE)), 'relay_admin.secret')):
        try:   # 发布脚本在服务器上生成的管理密钥（权限 600）
            with open(path, encoding='utf-8') as fh:
                val = fh.read().strip()
                if val:
                    return val
        except OSError:
            continue
    return ''


def platform_conf():
    with team_scope('legacy'):
        return conf()


def set_cfg(key, val):
    if key == 'relay_url':
        from shared.cpclient import current_site_url
        val = current_site_url(val)
    if project_id() != 'default' and key in TEAM_KEYS:
        with project_scope('default'):
            return set_cfg(key, val)
    run("INSERT INTO config(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(val, ensure_ascii=False)))


def get_cfg_in_tx(db, key, default=None, *, for_update=False):
    fallback = DEFAULTS.get(key, default)
    if for_update:
        db.execute("INSERT OR IGNORE INTO config(key,value) VALUES(?,?)",
                   (key, json.dumps(fallback, ensure_ascii=False)))
    sql = "SELECT value FROM config WHERE key=?" + (" FOR UPDATE" if for_update else "")
    r = db.execute(sql, (key,)).fetchone()
    if r is None:
        return fallback
    try:
        return json.loads(r[0])
    except (TypeError, ValueError):
        return fallback


def set_cfg_in_tx(db, key, val):
    db.execute("INSERT INTO config(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, json.dumps(val, ensure_ascii=False)))


def bump_plan_version(db=None):
    """Increment the current project's planning version to fence stale plan writebacks."""
    if db is not None:
        cur = int(get_cfg_in_tx(db, 'plan_version', 0) or 0)
        nxt = cur + 1
        set_cfg_in_tx(db, 'plan_version', nxt)
        return nxt
    with tx() as c:
        return bump_plan_version(c)


def event(member_id, kind, msg, task_id=None):
    run("INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)",
        (time.time(), member_id, task_id, kind, (msg or "")[:500]))
