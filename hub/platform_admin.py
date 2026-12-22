"""网站管理后台: 网站管理员(网站级身份, 与任何团队的管理员无关)统一管理平台模型与试用额度。
- 网站管理员是登录账号, 记录在账号注册表的 site_admins 中。第一位网站管理员用服务器上生成的一次性认领码认领
  (存储目录 site-admin.code, 只能在服务器上生成), 之后由网站管理员在后台增删。
- 团队内部的设置(团队预算、成员额度、团队自带模型)仍由各团队管理员自行设置, 网站管理员不修改。

- 平台模型: 中转的平台上游一份。账号注册后新建的团队默认使用平台模型(平台模式), 按平台单价计费,
  在团队自己的预算之外, 还受网站管理员设定的平台额度约束。
- 自带模型: 团队管理员在设置里填写自己的上游地址和 Key 后, 中转对该团队使用其自带上游, 单价与额度由团队自理,
  不消耗平台额度, 也不影响平台和其他团队。清除后回到平台模式。
- 平台策略与各团队的平台额度、停用状态保存在平台配置中(platform_*), 只有网站管理员可以修改。"""
import json
import logging
import os
import re
import time

from flask import Blueprint, g, request, send_from_directory

import store
from auth import fail, ok

bp = Blueprint('platform_admin', __name__)
HERE = os.path.dirname(os.path.abspath(__file__))
PLATFORM = 'legacy'
DEFAULTS = {'credit_cny': 10.0,   # 新用户赠送额度：跟随账号、不过期、不限用途
            'trial_cny': 50.0, 'auto': True, 'allow_unconnected': False,
            # 第 07 段：体验额度防薅。0 表示不限制
            'trial_daily_cap_cny': 200.0, 'trial_total_cap_cny': 5000.0,
            'teams_per_account_day': 3, 'trial_claims_per_ip_day': 20,   # 同一学校或办公室常共用一个出口 IP
            # 第 14 段：SMTP 未配置的自托管环境可关闭注册邮箱验证
            'email_verify_required': True}
TRIAL_LIMIT_KEYS = ('trial_daily_cap_cny', 'trial_total_cap_cny', 'teams_per_account_day', 'trial_claims_per_ip_day')


def _legacy_conf():
    with store.team_scope(PLATFORM):
        return store.conf()


def policy():
    cfg = _legacy_conf()
    p = dict(DEFAULTS)
    p.update({k: cfg.get('platform_' + k) for k in DEFAULTS if cfg.get('platform_' + k) is not None})
    return p


def team_settings(tid):
    teams = _legacy_conf().get('platform_teams') or {}
    return teams.get(tid) or {}


def team_quota(tid):
    """团队的平台额度: 平台管理员单独设定的优先, 否则为默认试用额度。"""
    t = team_settings(tid)
    return float(t['quota']) if t.get('quota') is not None else float(policy()['trial_cny'])


def platform_disabled(tid):
    """平台模型对该团队是否不可用: 平台管理员停用, 或关闭了“新团队自动接入”且未单独开通。"""
    t = team_settings(tid)
    if t.get('disabled'):
        return True
    return not policy()['auto'] and not t.get('enabled')


def team_spent():
    """当前团队在平台模式下的已用金额(按平台单价结算的用量)。"""
    r = store.row("SELECT COALESCE(SUM(cost),0) s FROM usage WHERE COALESCE(upstream,'platform')='platform'")
    return round(r['s'] if r else 0, 6)


CODE_FILE = 'site-admin.code'


def _site_registry():
    import accounts
    return accounts.registry


def _account():
    """当前登录账号(账号会话 Cookie)。"""
    import accounts
    return accounts.current_account(include_site_admin=True)


def _admin():
    a = _account()
    if not a:
        return fail('请先登录账号', 401)
    if not a['site_admin']:
        return fail('需要网站管理员权限', 403)
    g.account = a
    store._team.set(PLATFORM)   # 平台配置保存在平台配置库, 与请求者属于哪个团队无关
    return None


def _code_path():
    return os.path.join(store.STORAGE, CODE_FILE)


@bp.get('/api/platform/me')
def platform_me():
    a = _account()
    return ok(account={k: a[k] for k in ('id', 'username', 'name')} if a else None, site_admin=bool(a and a['site_admin']),
              can_claim=os.path.exists(_code_path()), traffic_map=bool(a and a['site_admin'] and _traffic_on()))


@bp.get('/api/site/trial')
def site_trial():
    """第 09 段：官网文案用，无需登录。只返回体验额度是否开启、金额和天数，不返回发放统计。"""
    import accounts
    if accounts.limited('site_trial', 120):
        return fail('请求过于频繁，请稍后再试', 429)
    p = policy()
    amount = float(p.get('credit_cny') or 0)
    try:
        capped = bool(trial_stats()['capped'])
    except Exception:
        logging.getLogger(__name__).exception('Site trial stats failed')
        capped = False
    return ok(enabled=amount > 0, amount=amount, days=0, capped=capped)


def _traffic_on():
    import features
    return features.feature_enabled('legacy', 'traffic_map')


@bp.post('/api/platform/claim')
def claim():
    """用服务器上生成的一次性认领码, 把当前登录账号设为网站管理员。认领码用后即删除。"""
    import secrets as _s
    import accounts
    if accounts.limited('platform_claim', 10):
        return fail('尝试过于频繁，请稍后再试', 429)
    a = _account()
    if not a:
        return fail('请先登录账号', 401)
    path = _code_path()
    code = str((request.get_json(silent=True) or {}).get('code') or '').strip()
    with accounts.registry(True) as c:
        if c.execute('SELECT 1 FROM site_admins s JOIN accounts a ON a.id=s.account LIMIT 1').fetchone():
            return fail('已有网站管理员，请由已有网站管理员添加', 409)
        if not os.path.exists(path):
            return fail('没有可用的认领码，请由已有网站管理员添加', 404)
        try:
            with open(path, encoding='utf-8') as fh:
                want = fh.read().strip()
        except OSError:
            return fail('服务器上的认领码文件无法读取（权限不正确），请重新生成认领码', 503)
        if not want or not _s.compare_digest(want, code):
            return fail('认领码不正确', 403)
        c.execute('INSERT OR IGNORE INTO site_admins VALUES(?,?,?)', (a['id'], time.time(), None))
        try:
            os.remove(path)
        except OSError:
            pass   # 已认领成功; 认领码文件删不掉时, 已有管理员后该认领码不会再被采用
    return ok()


@bp.get('/api/platform/admins')
def admins():
    err = _admin()
    if err:
        return err
    import accounts
    with accounts.registry() as c:
        rows = [dict(r) for r in c.execute('SELECT a.id,a.username,a.name,s.created FROM site_admins s JOIN accounts a ON a.id=s.account ORDER BY s.created')]
    return ok(admins=rows, me=g.account['id'])


ACCOUNT_PAGE_SIZE = 25


@bp.get('/api/platform/accounts')
def platform_accounts():
    err = _admin()
    if err:
        return err
    import accounts
    q = request.args.get('q', '').strip().lower()
    page = request.args.get('page', '1')
    status = request.args.get('status', '')
    if len(q) > 80 or not re.fullmatch(r'[1-9]\d{0,8}', page) or status not in ('', 'blocked', 'active'):
        return fail('账号筛选条件无效')
    filters, params = [], []
    if q:
        pattern = '%' + q.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
        filters.append("(LOWER(a.username) LIKE ? ESCAPE '!' OR LOWER(a.name) LIKE ? ESCAPE '!')")
        params.extend((pattern, pattern))
    if status:
        filters.append('b.account IS NULL' if status == 'active' else 'b.account IS NOT NULL')
    where = ' WHERE ' + ' AND '.join(filters) if filters else ''
    source = 'FROM accounts a LEFT JOIN account_signin_blocks b ON b.account=a.id'
    now = time.time()
    with accounts.registry() as c:
        total = c.execute(f'SELECT COUNT(*) n {source}{where}', params).fetchone()['n']
        pages = max(1, (total + ACCOUNT_PAGE_SIZE - 1) // ACCOUNT_PAGE_SIZE)
        current_page = min(int(page), pages)
        rows = [dict(row) for row in c.execute(f'''
            SELECT a.id,a.username,a.name,a.created,b.blocked_at,
                EXISTS(SELECT 1 FROM site_admins s WHERE s.account=a.id) site_admin,
                (SELECT COUNT(*) FROM memberships m JOIN teams t ON t.id=m.team WHERE m.account=a.id AND m.team!='legacy') teams,
                (SELECT COUNT(*) FROM sessions s WHERE s.account=a.id AND s.expires>?) sessions
            {source}{where} ORDER BY a.id DESC LIMIT ? OFFSET ?
        ''', (now, *params, ACCOUNT_PAGE_SIZE, (current_page - 1) * ACCOUNT_PAGE_SIZE))]
    return ok(rows=rows, total=total, page=current_page, pages=pages, me=g.account['id'])


@bp.get('/api/platform/accounts/<int:aid>')
@bp.post('/api/platform/accounts/<int:aid>')
def platform_account(aid):
    err = _admin()
    if err:
        return err
    import accounts
    if request.method == 'GET':
        with accounts.registry() as c:
            row = c.execute('SELECT id,username,name FROM accounts WHERE id=?', (aid,)).fetchone()
        if not row:
            return fail('账号不存在', 404)
        import wallet
        return ok(account=dict(row), teams=accounts.account_teams(aid), credit=wallet.credit(aid), tokenpay=wallet.connected(aid))
    data = accounts.data()
    action = data.get('action')
    if action == 'export':   # 第 15 段：按账号导出个人数据
        with accounts.registry() as c:
            row = c.execute('SELECT id,username,name,created FROM accounts WHERE id=?', (aid,)).fetchone()
            if not row:
                return fail('账号不存在', 404)
            email = c.execute('SELECT email,verified FROM account_emails WHERE account=?', (aid,)).fetchone()
            consents = [dict(r) for r in c.execute('SELECT * FROM legal_consents WHERE account=?', (aid,)).fetchall()]
        return ok(export={'account': dict(row), 'email': dict(email) if email else None, 'teams': accounts.account_teams(aid), 'consents': consents})
    if action == 'purge':   # 第 15 段：立即清理已解散且超过保留期的团队归档
        return ok(purged=accounts.purge_deleted() or [])
    if action == 'credit':   # 单独调整某个账号的赠送额度
        import budget
        try:
            amount = budget._money(data.get('amount'), 1e5)
        except ValueError as e:
            return fail(str(e))
        with accounts.registry(True) as c:
            if not c.execute('SELECT 1 FROM accounts WHERE id=?', (aid,)).fetchone():
                return fail('账号不存在', 404)
            if c.execute('UPDATE trial_claims SET amount=?,expires=0 WHERE account=?', (amount, aid)).rowcount != 1:
                c.execute('INSERT INTO trial_claims(account,team,ip,amount,ts,expires) VALUES(?,?,?,?,?,?)', (aid, None, '', amount, time.time(), 0))
            c.execute('DELETE FROM credit_pending WHERE account=?', (aid,))
        store.event(None, 'platform', f"网站管理员 {g.account['name']} 把账号 #{aid} 的赠送额度调整为 ¥{amount:.2f}")
        import wallet
        return ok(credit=wallet.credit(aid))
    if action not in ('rename', 'signout', 'block', 'unblock'):
        return fail('账号操作无效')
    if action in ('signout', 'block') and aid == g.account['id']:
        return fail('此操作不能用于当前账号', 409)
    with accounts.registry(True) as c:
        row = c.execute('SELECT username FROM accounts WHERE id=?', (aid,)).fetchone()
        if not row:
            return fail('账号不存在', 404)
        if action == 'rename':
            try:
                name = accounts.text(data, 'name', 40)
            except ValueError as e:
                return fail(str(e))
            c.execute('UPDATE accounts SET name=? WHERE id=?', (name, aid))
        if action == 'block':
            if c.execute('SELECT 1 FROM site_admins WHERE account=?', (aid,)).fetchone():
                return fail('请先在网站管理员页面调整该账号的管理员身份', 409)
            c.execute('INSERT OR IGNORE INTO account_signin_blocks VALUES(?,?,?)', (aid, time.time(), g.account['id']))
            c.execute('DELETE FROM account_mcp_tokens WHERE account=?', (aid,))
            teams = [(r['team'], r['member']) for r in c.execute('SELECT team, member FROM memberships WHERE account=?', (aid,)).fetchall()]
        else:
            teams = []
        if action in ('signout', 'block'):
            c.execute('DELETE FROM sessions WHERE account=?', (aid,))
        if action == 'block':
            c.execute('DELETE FROM org_tokens WHERE account=?', (aid,))
        if action == 'unblock':
            c.execute('DELETE FROM account_signin_blocks WHERE account=?', (aid,))
    if action == 'block':
        import auth as _auth
        import logging
        for tid, mid in teams:
            if not accounts.team_alive(tid):
                continue
            try:
                new_tk = accounts.new_token('tm_')
                with store.team_scope(tid), store.tx() as db:
                    db.execute('UPDATE members SET token=?, token_hash=?, relay_key=? WHERE id=?',
                               (new_tk, _auth.token_digest(new_tk), accounts.new_token(f'rk_{tid}_'), mid))
                    db.execute('DELETE FROM mcp_tokens WHERE member_id=?', (mid,))
            except Exception:
                logging.getLogger('teamagent.platform_admin').warning('block account failed to rotate member token team=%s mid=%s', tid, mid, exc_info=True)
    return ok()


@bp.get('/api/platform/traffic')
def traffic():
    err = _admin()
    if err:
        return err
    days = request.args.get('days', '7')
    group = request.args.get('group', 'country')
    if days not in ('1', '7', '30') or group not in ('country', 'region'):
        return fail('访问统计筛选条件无效')
    from sitestats import region_snapshot
    response = ok(**region_snapshot(int(days), group))
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@bp.get('/api/platform/traffic/areas')
@bp.get('/api/platform/traffic/visits')
def traffic_detail():
    err = _admin()
    if err:
        return err
    from sitestats import AREA_FIELDS, traffic_areas, traffic_period, traffic_visits
    days = request.args.get('days', '7')
    scope = [request.args[key] for key in AREA_FIELDS if key in request.args]
    page = request.args.get('page', '1')
    anchor = request.args.get('anchor')
    order = request.args.get('order', 'desc')
    username = request.args.get('username', '').strip().lower()
    if (days not in ('1', '7', '30', 'all', 'custom') or not re.fullmatch(r'[1-9]\d{0,8}', page)
            or (anchor is not None and not re.fullmatch(r'\d{1,18}', anchor)) or order not in ('asc', 'desc')
            or (username and not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}', username))
            or any(len(value) > 100 for value in scope)
            or any(key not in request.args for key in AREA_FIELDS[:len(scope)])):
        return fail('访问统计筛选条件无效')
    try:
        period = traffic_period(days, request.args.get('from', ''), request.args.get('to', ''))
    except ValueError:
        return fail('请选择有效的起止日期，开始日期须早于或等于结束日期')
    if request.path.endswith('/areas'):
        return ok(**traffic_areas(days, scope, period=period, username=username))
    return ok(**traffic_visits(days, scope, int(page), period=period, order=order,
                               anchor=int(anchor) if anchor is not None else None, username=username))


@bp.post('/api/platform/admins')
def admins_set():
    """按账号名添加或移除网站管理员; 不能移除最后一位。"""
    err = _admin()
    if err:
        return err
    import accounts
    d = request.get_json(silent=True) or {}
    username = str(d.get('username') or '').strip().lower()
    with accounts.registry(True) as c:
        a = c.execute('SELECT id FROM accounts WHERE username=?', (username,)).fetchone()
        if not a:
            return fail('账号不存在', 404)
        if d.get('remove'):
            if c.execute('SELECT COUNT(*) FROM site_admins s JOIN accounts a ON a.id=s.account').fetchone()[0] <= 1:
                return fail('至少保留一位网站管理员', 409)
            c.execute('DELETE FROM site_admins WHERE account=?', (a['id'],))
        else:
            if c.execute('SELECT 1 FROM account_signin_blocks WHERE account=?', (a['id'],)).fetchone():
                return fail('请先在账号管理恢复该账号登录', 409)
            c.execute('INSERT OR IGNORE INTO site_admins VALUES(?,?,?)', (a['id'], time.time(), g.account['id']))
    return ok()


_teams_cache = {'ts': 0.0, 'storage': '', 'data': None}


def _invalidate_teams_cache():
    _teams_cache['ts'] = 0.0
    _teams_cache['data'] = None


def _teams():
    now = time.time()
    if _teams_cache['data'] is not None and _teams_cache['storage'] == store.STORAGE and now - _teams_cache['ts'] < 15.0:
        return _teams_cache['data']
    import accounts
    with accounts.registry() as c:
        teams = [dict(r) for r in c.execute('SELECT id, created FROM teams ORDER BY created DESC').fetchall()]
        owners = {}
        for r in c.execute('SELECT m.team, a.username, a.name FROM memberships m JOIN accounts a ON a.id=m.account').fetchall():
            owners.setdefault(r[0], []).append(f'{r[2]}（{r[1]}）')
    out = []
    pol = policy()
    settings = _legacy_conf().get('platform_teams') or {}
    for t in teams:
        tid = t['id']
        if tid == PLATFORM or not re.fullmatch(r'[a-f0-9]{32}', tid) or not store.database_exists(store.database_path(tid)):
            continue
        with store.team_scope(tid):
            cfg = store.conf()
            members = store.row("SELECT COUNT(*) n FROM members WHERE role IN ('admin','member')")['n']
            use = store.row("SELECT COUNT(*) calls, COALESCE(SUM(cost),0) cost, MAX(ts) last FROM usage")
            own = bool(cfg.get('own_upstream'))
            spent = team_spent()
        s = settings.get(tid) or {}
        out.append({'id': tid, 'name': cfg.get('team_name') or cfg.get('project_name'), 'created': t['created'], 'members': members,
                    'accounts': owners.get(tid, [])[:5], 'mode': 'own' if own else 'platform',
                    'quota': float(s['quota']) if s.get('quota') is not None else float(pol['trial_cny']), 'custom_quota': s.get('quota') is not None,
                    'disabled': bool(s.get('disabled')) or (not pol['auto'] and not s.get('enabled')), 'note': s.get('note', ''),
                    'spent': round(spent, 4), 'calls': use['calls'], 'total_cost': round(use['cost'], 4), 'last_used': use['last']})
    _teams_cache.update(ts=now, storage=store.STORAGE, data=out)
    return out


@bp.get('/platform')
def platform_page():
    return send_from_directory(os.path.join(HERE, 'web'), 'platform.html')


@bp.get('/api/platform/overview')
def overview():
    err = _admin()
    if err:
        return err
    import admin
    relay, relay_error = {}, None
    try:
        relay = admin.relay_call('/admin/config')
    except Exception as e:  # noqa: BLE001
        admin.relay_problem('platform overview', e)
        relay_error = '请确认模型服务正在运行且地址正确，稍后刷新；原因已写入服务日志'
    cfg = store.conf()
    teams = _teams()
    from shared.pricing import normalize_prices
    import legal
    import features
    try:
        trial = trial_stats()   # 第 07 段：体验额度发放与消耗
    except Exception:
        logging.exception('Trial stats failed')
        trial = None
    try:
        from channels.mail import available as _mail_ok
        mail_available = bool(_mail_ok())
    except Exception:
        logging.getLogger(__name__).exception('mail availability check failed'); mail_available = False
    return ok(mail_available=mail_available, trial=trial, policy=policy(), legal_version=legal.current_version(), features=features.site_view(), relay=relay, relay_error=relay_error, teams=teams, prices=normalize_prices(cfg['prices']),
              default_model=cfg.get('default_model', ''), planner_model=cfg.get('planner_model', ''),
              totals={'teams': len(teams), 'platform_teams': sum(1 for t in teams if t['mode'] == 'platform'),
                      'own_teams': sum(1 for t in teams if t['mode'] == 'own'), 'platform_spent': round(sum(t['spent'] for t in teams), 4)})


@bp.get('/api/platform/funnel')
def platform_funnel():
    """第 16 段：上手漏斗。since/until 为时间戳，默认最近 30 天。"""
    err = _admin()
    if err:
        return err
    import funnel
    now = time.time()
    try:
        since = float(request.args.get('since') or now - 30 * 86400)
        until = float(request.args.get('until') or now)
    except ValueError:
        return fail('日期范围格式不正确')
    return ok(**funnel.funnel(since, until))


@bp.post('/api/platform/policy')
def set_policy():
    err = _admin()
    if err:
        return err
    d = request.get_json(silent=True) or {}
    import budget
    try:
        if 'credit_cny' in d:
            store.set_cfg('platform_credit_cny', budget._money(d['credit_cny'], 1e4))
        if 'trial_cny' in d:
            store.set_cfg('platform_trial_cny', budget._money(d['trial_cny'], 1e6))
        for k in TRIAL_LIMIT_KEYS:   # 第 07 段
            if k in d:
                store.set_cfg('platform_' + k, budget._money(d[k], 1e7))
    except ValueError as e:
        return fail(str(e))
    if 'features' in d:   # 全站功能开关：开启/关闭覆盖所有团队；null 表示交给团队设置。站点流量地图只在这里开关。
        import features
        try:
            features.set_site_overrides(d['features'])
        except ValueError as e:
            return fail(str(e))
    if 'auto' in d:
        store.set_cfg('platform_auto', bool(d['auto']))
    if 'email_verify_required' in d:   # 第 14 段：SMTP 未配置的自托管环境可关闭注册邮箱验证
        store.set_cfg('platform_email_verify_required', bool(d['email_verify_required']))
    relay_note = None
    if 'legal_version' in d:
        v = str(d.get('legal_version') or '').strip()
        if not 1 <= len(v) <= 40:
            return fail('协议版本号须为 1–40 个字符，例如 2027-01-01')
        store.set_cfg('legal_version', v)
    if 'allow_unconnected' in d:
        store.set_cfg('platform_allow_unconnected', bool(d['allow_unconnected']))
        import model_account
        if not model_account.sync_switch(bool(d['allow_unconnected'])):
            relay_note = '模型服务暂未确认开关状态，Hub 已按新设置执行；模型服务恢复后请再保存一次'
    _invalidate_teams_cache()
    store.event(None, 'platform', f"网站管理员 {g.account['name']} 调整平台策略：新用户赠送额度 ¥{policy()['credit_cny']:.2f}")
    return ok(policy=policy(), relay_note=relay_note)


@bp.post('/api/platform/teams/<tid>')
def set_team(tid):
    err = _admin()
    if err:
        return err
    if not re.fullmatch(r'[a-f0-9]{32}', tid) or not store.database_exists(store.database_path(tid)):
        return fail('团队不存在', 404)
    d = request.get_json(silent=True) or {}
    import budget
    try:
        quota_val = (None if d['quota'] in (None, '') else budget._money(d['quota'], 1e6)) if 'quota' in d else ...
    except ValueError as e:
        return fail(str(e))
    with store.tx() as db:
        row = db.execute("SELECT value FROM config WHERE key='platform_teams'").fetchone()
        teams = dict(json.loads(row[0])) if row and row[0] else {}
        cur = dict(teams.get(tid) or {})
        if quota_val is not ...:
            cur['quota'] = quota_val
        if 'disabled' in d:
            cur['disabled'] = bool(d['disabled'])
            cur['enabled'] = not cur['disabled']
        if 'note' in d:
            cur['note'] = str(d['note'] or '')[:200]
        if cur.get('quota') is None:
            cur.pop('quota', None)
        teams[tid] = cur
        db.execute("INSERT INTO config(key,value) VALUES('platform_teams',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (json.dumps(teams, ensure_ascii=False),))
    _invalidate_teams_cache()
    store.event(None, 'platform', f"网站管理员 {g.account['name']} 调整团队 {tid[:8]} 的平台额度与状态")
    return ok()


@bp.post('/api/platform/model')
def set_model():
    """平台上游模型: 写入模型服务的平台配置; 默认模型、规划模型与平台单价写入平台配置。"""
    err = _admin()
    if err:
        return err
    import admin
    import netguard
    d = request.get_json(silent=True) or {}
    part = {}
    if d.get('upstream_url'):
        try:
            part['upstream_url'] = netguard.check(admin.normalize_upstream(d['upstream_url']))
        except ValueError as e:
            return fail(str(e))
    if d.get('upstream_key'):
        part['upstream_key'] = str(d['upstream_key'])
    if isinstance(d.get('models'), list) and d['models']:
        part['models'] = [str(m)[:120] for m in d['models']][:50]
    for k in ('default_model', 'planner_model'):
        if k in d:
            store.set_cfg(k, str(d[k] or '')[:120])
    if 'prices' in d:
        from shared.pricing import normalize_prices
        try:
            store.set_cfg('prices', normalize_prices(d['prices']))
        except (ValueError, TypeError, KeyError) as e:
            return fail('模型单价格式不正确：每个模型都要填写输入和输出单价（元 / 百万 token）')
    if d.get('default_model'):
        part['default_model'] = str(d['default_model'])[:120]
    if part:
        try:
            admin.relay_call('/admin/config', part)
        except Exception as e:  # noqa: BLE001
            admin.relay_problem('platform config', e)
            return fail('模型服务暂未确认保存，请确认模型服务正在运行后重试；原因已写入服务日志', 502)
    store.event(None, 'platform', f"网站管理员 {g.account['name']} 更新了平台模型配置")
    return ok()


# ---------- 第 07 段：体验额度发放统计与全站上限 ----------
def trial_stats(now=None):
    """已发放、今日发放、已消耗金额，以及是否已触发全站上限。"""
    import accounts, time as _t
    now = now or _t.time()
    day0 = now - now % 86400
    with accounts.registry() as c:
        tot = c.execute('SELECT COUNT(*) n, COALESCE(SUM(amount),0) s FROM trial_claims').fetchone()
        today = c.execute('SELECT COALESCE(SUM(amount),0) s FROM trial_claims WHERE ts>=?', (day0,)).fetchone()
        # 旧版按团队发放、尚未折算到个人账本的部分仍按团队用量统计
        teams = [r['team'] for r in c.execute("SELECT team FROM trial_claims WHERE team IS NOT NULL "
                                              "AND account NOT IN (SELECT account FROM credit_ledger WHERE request_id LIKE 'legacy:%')")]
        spent = float(c.execute("SELECT COALESCE(SUM(amount),0) s FROM credit_ledger WHERE state='settled'").fetchone()['s'] or 0)
    for tid in teams:
        try:
            with store.team_scope(tid):
                spent += team_spent()
        except Exception:
            pass
    p = policy()
    daily, total = float(p['trial_daily_cap_cny'] or 0), float(p['trial_total_cap_cny'] or 0)
    capped = bool((total and tot['s'] >= total) or (daily and today['s'] >= daily))
    return {'claims': tot['n'], 'granted_cny': round(tot['s'], 2), 'granted_today_cny': round(today['s'], 2),
            'spent_cny': round(spent, 2), 'capped': capped}
