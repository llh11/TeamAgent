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
CREATE TABLE IF NOT EXISTS mcp_tokens(member_id INTEGER PRIMARY KEY, digest TEXT NOT NULL UNIQUE, created_at REAL NOT NULL);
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
  task_id INTEGER, kind TEXT, msg TEXT);
CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, rev INTEGER, sha TEXT, size INTEGER,
  author INTEGER, task_id INTEGER, updated_at REAL, deleted INTEGER DEFAULT 0, content BLOB);
CREATE TABLE IF NOT EXISTS file_history(id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT, rev INTEGER,
  sha TEXT, author INTEGER, task_id INTEGER, ts REAL, deleted INTEGER, content BLOB);
CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, member_id INTEGER,
  model TEXT, in_tok INTEGER, out_tok INTEGER, cost REAL, path TEXT);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, state TEXT,
  result TEXT, created_at REAL, finished_at REAL, lease_until REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS git_task_links(provider TEXT, kind TEXT, remote_id TEXT, task_id INTEGER,
  state TEXT, url TEXT, updated REAL, PRIMARY KEY(provider, kind, remote_id));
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
"""

DEFAULTS = {
    "project_name": "未命名项目", "brief": "", "track": "", "duration_min": 500, "start_ts": None, "deadline_ts": None,
    "total_budget": 12000.0, "gift_cny": 50.0, "reserve_pct": 15.0,
    # DeepSeek models automatically fall back to built-in CNY pricing; users can override or add any other models.
    "prices": {},
    "relay_url": "", "deploy_site": "demo", "architecture": "", "planner_model": "deepseek-chat",
    "default_model": "deepseek-chat", "downgrade": {"below_cny": 0, "model": ""},
    "relay_secret": "", "cp_key": "", "repo_rev": 0, "require_owner_confirm": False,
}

_lock = threading.Lock()
_ready = False
_team = contextvars.ContextVar('hub_team', default='legacy')
_project = contextvars.ContextVar('hub_project', default='default')
_tenant_ready = set()
TEAM_KEYS = {'team_name', 'team_brief', 'team_track', 'owner_member', 'total_budget', 'gift_cny', 'reserve_pct',
             'prices', 'relay_url', 'relay_secret', 'cp_key', 'default_model', 'planner_model', 'downgrade', 'own_upstream', 'calendar_vision_model'}
# 账号注册后新建的团队使用平台的模型中转。团队配置里只回退公开的中转地址; 中转密钥由 relay_secret() 在服务端内部读取,
# 平台单价只在授权计费时使用(budget.authorize), 都不进入团队配置, 保持团队之间的数据隔离。
# Identity, device presence and money belong to the team. Work and executor leases
# belong to a project. Qualify shared tables on project connections, including joins
# and transactional writes; never copy identities or balances into project databases.
SHARED_TABLES = {'members', 'usage', 'presence', 'agent_nodes', 'member_calendars', 'calendar_imports', 'mcp_tokens'}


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
                      ("confirmed_by", "INTEGER"), ("confirmed_at", "REAL"),
                      ("owner_guidance", "TEXT DEFAULT ''"), *PLAN_COLUMNS):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE tasks ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError:
                pass
    have = {r[1] for r in c.execute("PRAGMA table_info(members)")}
    for name, ddl in (("ai_experience", "TEXT DEFAULT ''"), ("ai_endpoint", "TEXT DEFAULT ''")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE members ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e):
                    raise
    have = {r[1] for r in c.execute("PRAGMA table_info(usage)")}
    for name, ddl in (("request_id", "TEXT"), ("upstream", "TEXT DEFAULT 'platform'"), ("cache_read_tok", "INTEGER DEFAULT 0"),
                      ("cache_write_tok", "INTEGER DEFAULT 0"), ("ordinary_in_tok", "INTEGER DEFAULT 0"),
                      ("billing_status", "TEXT DEFAULT 'legacy'"), ("price_snapshot", "TEXT"),
                      ("breakdown", "TEXT"), ("raw_usage", "TEXT")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE usage ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e):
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
            if "duplicate column" not in str(e):
                raise
    for table, name, ddl in (("paper_sections", "cite_check", "TEXT DEFAULT ''"), ("paper_links", "provenance", "TEXT DEFAULT ''"),
                             ("paper_links", "input_assets", "TEXT DEFAULT '[]'"),
                             ("paper_links", "block_steps", "TEXT DEFAULT ''"),
                             ("job_stream", "model_calls", "TEXT DEFAULT '[]'"),
                             ("jobs", "lease_until", "REAL DEFAULT 0"),
                             ("paper_suggestions", "job_id", "INTEGER"),
                             ("papers", "plan_job", "INTEGER"), ("papers", "draft_instruction", "TEXT DEFAULT ''"),
                             ("papers", "auto_draft", "INTEGER NOT NULL DEFAULT 0"),
                             ("papers", "proposal_claim", "REAL NOT NULL DEFAULT 0"),
                             ("tasks", "cloud_draft", "INTEGER"),
                             ("assets", "package_locked", "INTEGER NOT NULL DEFAULT 0"),
                             ("papers", "package", "TEXT DEFAULT '{}'")):   # Research Package: 检查点与冻结设置
        if name not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:  # 引用核验结果 / 实验运行溯源
            try:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e):
                    raise
    have = {r[1] for r in c.execute("PRAGMA table_info(paper_refs)")}
    # 文献来源与核实: Agent 检索导入的条目须由人核实后才能引用
    for name, ddl in (("source", "TEXT DEFAULT 'manual'"), ("verified", "INTEGER DEFAULT 1"), ("abstract", "TEXT DEFAULT ''")):
        if name not in have:
            try:
                c.execute(f"ALTER TABLE paper_refs ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e):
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
                if "duplicate column" not in str(e):
                    raise
    have = {r[1] for r in c.execute("PRAGMA table_info(paper_sections)")}
    for name, ddl in PLAN_COLUMNS:
        if name not in have:
            try:
                c.execute(f"ALTER TABLE paper_sections ADD COLUMN {name} {ddl}")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e):
                    raise
    if "origin" not in {r[1] for r in c.execute("PRAGMA table_info(human_submissions)")}:  # human=人工上传, agent=Agent 代办
        try:
            c.execute("ALTER TABLE human_submissions ADD COLUMN origin TEXT DEFAULT 'human'")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e):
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
                if "duplicate column" not in str(e):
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
                _tenant_ready.add(path)
                if team_id() == 'legacy' and project_id() == 'default':
                    _ready = True
    if project_id() != 'default':
        c.shared = mysql_backend.schema_name(database_path(), STORAGE)
    return c


def rows(sql, args=()):
    c = conn()
    try:
        return [dict(r) for r in c.execute(sql, args).fetchall()]
    finally:
        c.close()


def row(sql, args=()):
    r = rows(sql, args)
    return r[0] if r else None


def run(sql, args=()):
    c = conn()
    try:
        return c.execute(sql, args).lastrowid
    finally:
        c.close()


@contextlib.contextmanager
def tx():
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
    """与中转通信的密钥: 团队自己配置的中转用团队密钥, 共用平台中转时用平台密钥。只在服务端使用。"""
    cfg = conf()
    if cfg.get('relay_secret') or team_id() == 'legacy' or not cfg.get('relay_shared'):
        return cfg.get('relay_secret') or ''
    with team_scope('legacy'):
        return conf().get('relay_secret') or ''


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


def event(member_id, kind, msg, task_id=None):
    run("INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)",
        (time.time(), member_id, task_id, kind, (msg or "")[:500]))
