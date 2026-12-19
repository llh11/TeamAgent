"""第 16 段：上手漏斗埋点（自建，不引入第三方统计）。

只记事件名、团队 ID、账号 ID 摘要和时间，不含任何内容。每个 (事件, 对象) 只记一次；
埋点失败只写日志，不影响业务。受隐私政策约束（见 hub/web/privacy.html）。
"""
import hashlib
import logging
import time

log = logging.getLogger(__name__)

# (事件名, 中文名, 对象: account / team)
STEPS = [
    ('register', '注册成功', 'account'),
    ('email_verified', '邮箱验证', 'account'),
    ('team_created', '创建团队', 'team'),
    ('first_task', '创建第一项任务', 'team'),
    ('invite_sent', '发出邀请', 'team'),
    ('invite_accepted', '邀请被接受', 'team'),
    ('first_ai', '第一次使用 AI', 'team'),
    ('first_web_ai_done', '第一次网页 AI 完成', 'team'),
    ('first_submit', '第一次提交成果', 'team'),
    ('first_approve', '第一次审核通过', 'team'),
    ('quota_402', '遇到额度不足', 'team'),
    ('trial_claimed', '领取体验额度', 'team'),
]
NAMES = {k: n for k, n, _ in STEPS}
SCHEMA = ('CREATE TABLE IF NOT EXISTS funnel_events(event TEXT NOT NULL, subject TEXT NOT NULL, team TEXT, '
          'account_hash TEXT, ts REAL NOT NULL, PRIMARY KEY(event, subject))')
_ready = set()


def _digest(account_id):
    return hashlib.sha256(f'acct:{account_id}'.encode()).hexdigest()[:16] if account_id else ''


def _conn(write=False):
    import accounts
    import store
    ctx = accounts.registry(write)
    c = ctx.__enter__()
    if store.STORAGE not in _ready:
        c.execute(SCHEMA)
        _ready.add(store.STORAGE)
    return ctx, c


def record(event, team=None, account=None, now=None):
    """写一条漏斗事件；同一对象重复调用只保留第一次。返回是否新写入。"""
    if event not in NAMES:
        return False
    scope = next(s for k, _, s in STEPS if k == event)
    try:
        if team is None and scope == 'team':
            import store
            team = store.team_id()
        subject = _digest(account) if scope == 'account' else str(team or '')
        if not subject:
            return False
        ctx, c = _conn(True)
        try:
            cur = c.execute('INSERT OR IGNORE INTO funnel_events(event,subject,team,account_hash,ts) VALUES(?,?,?,?,?)',
                            (event, subject, team or '', _digest(account), now or time.time()))
            new = getattr(cur, 'rowcount', 0) == 1
        finally:
            ctx.__exit__(None, None, None)
        return new
    except Exception:
        log.exception('funnel record failed: %s', event)
        return False


def funnel(since=0, until=None):
    until = until or time.time()
    ctx, c = _conn()
    try:
        rows = c.execute('SELECT event, COUNT(*) n FROM funnel_events WHERE ts>=? AND ts<? GROUP BY event',
                         (since, until)).fetchall()
    finally:
        ctx.__exit__(None, None, None)
    counts = {r[0]: r[1] for r in rows}
    steps = [{'event': k, 'name': n, 'count': counts.get(k, 0)} for k, n, _ in STEPS]
    rate = lambda a, b: round(counts.get(a, 0) / counts[b], 4) if counts.get(b) else None
    return {'steps': steps, 'metrics': {
        'first_task_rate': rate('first_task', 'team_created'),
        'invite_accept_rate': rate('invite_accepted', 'invite_sent'),
        'first_delivery_rate': rate('first_approve', 'first_submit'),
    }}
