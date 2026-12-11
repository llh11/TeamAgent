"""公开浏览汇总与网站管理员可查询的网站访问明细。"""
import hashlib
import ipaddress
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import Blueprint, request

import store
import ip_regions
import accounts
from shared import mysql_backend
from auth import fail, ok

bp = Blueprint('sitestats', __name__)
SCHEMA = '''
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS daily(day TEXT, page TEXT, views INTEGER DEFAULT 0, visitors INTEGER DEFAULT 0, PRIMARY KEY(day, page));
CREATE TABLE IF NOT EXISTS seen(day TEXT, visitor TEXT, hits INTEGER DEFAULT 0, PRIMARY KEY(day, visitor));
CREATE TABLE IF NOT EXISTS regional_seen(day TEXT, visitor TEXT, PRIMARY KEY(day, visitor));
CREATE TABLE IF NOT EXISTS regional_daily(day TEXT, country TEXT, region TEXT, country_name TEXT,
  region_name TEXT, views INTEGER DEFAULT 0, ips INTEGER DEFAULT 0, PRIMARY KEY(day, country, region));
CREATE TABLE IF NOT EXISTS traffic_visits(
  id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, ts REAL NOT NULL, page TEXT NOT NULL,
  ip TEXT NOT NULL, username TEXT, country TEXT NOT NULL, region TEXT NOT NULL,
  country_name TEXT NOT NULL, region_name TEXT NOT NULL, city TEXT NOT NULL, district TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS traffic_visits_day ON traffic_visits(day,id);
CREATE TABLE IF NOT EXISTS traffic_view_ids(id TEXT PRIMARY KEY);
'''
REGION_TZ = ZoneInfo('Asia/Shanghai')
VISIT_PAGE_SIZE = 25
AREA_FIELDS = ('country', 'region', 'city', 'district')
AREA_NAMES = ('country_name', 'region_name', 'city', 'district')
BOTS = re.compile(r'bot|spider|crawl|slurp|curl|wget|python|httpx|go-http|java/|okhttp|headlesschrome|lighthouse|preview|monitor|uptime', re.I)
MAX_HITS = 60          # 同一访客同一天最多计 60 次浏览, 防止刷新刷量; 访客按天全站去重
DOCUMENTS = {
    'landing': '首页', 'app': '工作台', 'platform': '网站管理后台', 'manual': '操作手册', 'skill': 'TeamAgent 技能说明',
}
SCREENS = {
    'landing': {'manifesto': '介绍', 'flow': '协作流程', 'start': '入门', 'features': '功能', 'research': '科研',
                'forge': '经验库', 'skill': '技能', 'trust': '信任与安全', 'community': '访问概览', 'faq': '常见问题'},
    'app': {'project-tasks': '任务', 'conversation': '对话', 'coordination-page': '成员', 'management-page': '工具箱',
            'delivery': '交付', 'team-settings': '团队设置',
            'activity': '时间轴与动态', 'humans': '人员协同', 'orch': '任务编排', 'library': '资料库',
            'code': '共享代码', 'engine': '经验库', 'team': '团队与账号', 'schedule': '成员日程',
            'usage': '用量与费用', 'connection': '本地接入', 'settings': '设置', 'signin': '登录',
            'signup': '注册', 'token': '令牌接入', 'project': '项目工作区'},
    'platform': {'traffic': '访问统计', 'teams': '团队管理', 'accounts': '账号管理', 'models': '平台模型',
                 'pricing': '模型定价', 'admins': '网站管理员', 'login': '登录', 'claim': '认领管理员', 'denied': '权限提示'},
}
CACHE_SECONDS = 30
_cache = {'at': 0.0, 'data': None}
_lock = threading.Lock()
_initialized_dbs = set()


def _ensure_schema(path, c):
    key = os.path.abspath(path)
    if key in _initialized_dbs:
        return
    with _lock:
        if key in _initialized_dbs:
            return
        c.executescript(SCHEMA)
        _initialized_dbs.add(key)


@contextmanager
def db(write=False):
    path = os.path.join(store.STORAGE, 'site-stats.sqlite3')
    c = store.connect_file(path)
    try:
        c.execute('PRAGMA busy_timeout=30000')
        _ensure_schema(path, c)
        if write:
            c.execute('BEGIN IMMEDIATE')
        yield c
        if write:
            c.execute('COMMIT')
    except BaseException:
        if c.in_transaction:
            c.execute('ROLLBACK')
        raise
    finally:
        c.close()


def has_data():
    """站点已有访问统计数据时返回 True（用于功能开关迁移）。"""
    if not os.path.exists(os.path.join(store.STORAGE, 'site-stats.sqlite3')):
        return False
    with db() as c:
        return bool(c.execute('SELECT 1 FROM daily LIMIT 1').fetchone() or c.execute('SELECT 1 FROM traffic_visits LIMIT 1').fetchone())


def _client_ip():
    """直连地址为空(nginx 经 unix socket 转发)、本机或内网时才采信 X-Real-IP / X-Forwarded-For, 防止外部伪造。"""
    ip = request.remote_addr or ''
    try:
        trusted = not ip or ipaddress.ip_address(ip).is_loopback
    except ValueError:
        trusted = False
    if trusted:
        fwd = request.headers.get('X-Real-IP') or (request.headers.get('X-Forwarded-For') or '').split(',')[0]
        ip = fwd.strip() or ip
    return ip


def _record_region(c, salt, raw_ip, location, date):
    if raw_ip is None:
        return
    day = date.isoformat()
    country, region, country_name, region_name = location[:4]
    fingerprint = hashlib.sha256(f"{salt}|regional|{day}|{raw_ip}".encode()).hexdigest()
    c.execute('DELETE FROM regional_seen WHERE day<?', ((date - timedelta(days=2)).isoformat(),))
    new = c.execute('INSERT OR IGNORE INTO regional_seen VALUES(?,?)', (day, fingerprint)).rowcount == 1
    c.execute('''INSERT INTO regional_daily VALUES(?,?,?,?,?,1,?)
              ON CONFLICT(day,country,region) DO UPDATE SET views=views+1, ips=ips+excluded.ips''',
              (day, country, region, country_name, region_name, int(new)))


def region_snapshot(days, group):
    date = datetime.now(REGION_TZ).date()
    begin = (date - timedelta(days=days-1)).isoformat()
    if group == 'country':
        sql = """SELECT country, MAX(country_name) country_name, SUM(views) views, SUM(ips) ips
                 FROM regional_daily WHERE day>=? AND day<=? GROUP BY country ORDER BY views DESC, country"""
    else:
        sql = """SELECT country, region, MAX(country_name) country_name, MAX(region_name) region_name,
                 SUM(views) views, SUM(ips) ips FROM regional_daily WHERE day>=? AND day<=?
                 GROUP BY country, region ORDER BY views DESC, country, region"""
    with db() as c:
        rows = [dict(row, views=int(row['views']), ips=int(row['ips'])) for row in
                c.execute(sql, (begin, date.isoformat()))]
        first = c.execute('SELECT MIN(day) d FROM regional_daily').fetchone()['d']
    return dict(from_day=begin, to_day=date.isoformat(), first_day=first, group=group, rows=rows)


def traffic_period(days, start='', end=''):
    today = datetime.now(REGION_TZ).date()
    if days == 'custom':
        values = [date.fromisoformat(value) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) else None
                  for value in (start, end)]
        if (start and not values[0]) or (end and not values[1]) or not any(values):
            raise ValueError('请选择有效的起止日期')
        if values[0] and values[0] > (values[1] or today):
            raise ValueError('开始日期不能晚于结束日期')
        return start or None, end or today.isoformat()
    if days == 'all':
        return None, today.isoformat()
    return (today - timedelta(days=int(days) - 1)).isoformat(), today.isoformat()


def _traffic_range(period, scope, username=''):
    start, end = period
    clauses, args = ['day<=?'], [end]
    if start:
        clauses.append('day>=?')
        args.append(start)
    for name in AREA_FIELDS[:len(scope)]:
        clauses.append(f'{name}=?')
    args.extend(scope)
    if username:
        clauses.append('username=?')
        args.append(username)
    return ' AND '.join(clauses), tuple(args)


def _area_label(level, country, label):
    if level == 1:
        return ip_regions.province_label(country, label)
    if level == 0 and country == 'CN':
        return '中国'
    return label


def traffic_areas(days, scope, *, period=None, username=''):
    begin, end = period = period or traffic_period(days)
    where, args = _traffic_range(period, scope, username)
    level = len(scope)
    table = 'regional_daily' if level <= 2 and not username else 'traffic_visits'
    views = 'COALESCE(SUM(views),0)' if table == 'regional_daily' else 'COUNT(*)'
    with db() as c:
        total = c.execute(f'SELECT {views} n FROM {table} WHERE {where}', args).fetchone()['n']
        details = total if table == 'traffic_visits' else c.execute(
            f'SELECT COUNT(*) n FROM traffic_visits WHERE {where}', args).fetchone()['n']
        first = c.execute(f'SELECT MIN(day) d FROM {table} WHERE {where}', args).fetchone()['d'] if not begin else begin
        detail_first = c.execute('SELECT MIN(day) d FROM traffic_visits').fetchone()['d']
        rows = []
        if level < len(AREA_FIELDS) and '' not in scope:
            field, name = AREA_FIELDS[level], AREA_NAMES[level]
            source, count = ('regional_daily', 'SUM(views)') if level < 2 and not username else ('traffic_visits', 'COUNT(*)')
            rows = [dict(row, label=_area_label(level, row['value'] if level == 0 else scope[0], row['label']))
                    for row in c.execute(f'''SELECT {field} value, MAX({name}) label, {count} views
                                             FROM {source} WHERE {where}
                                             GROUP BY {field} ORDER BY views DESC, {field}''', args)]
    return dict(views=total, detail_views=details, from_day=first, to_day=end, detail_from_day=detail_first, rows=rows)


def traffic_visits(days, scope, page, *, period=None, order='desc', anchor=None, username=''):
    period = period or traffic_period(days)
    where, args = _traffic_range(period, scope, username)
    with db() as c:
        if anchor is None:
            anchor = c.execute('SELECT COALESCE(MAX(id),0) n FROM traffic_visits').fetchone()['n']
        where += ' AND id<=?'
        args = (*args, anchor)
        total = c.execute(f'SELECT COUNT(*) n FROM traffic_visits WHERE {where}', args).fetchone()['n']
        pages = max(1, (total + VISIT_PAGE_SIZE - 1) // VISIT_PAGE_SIZE)
        page = min(page, pages)
        rows = []
        direction = 'ASC' if order == 'asc' else 'DESC'
        for visit in c.execute(f'''SELECT ts,page,ip,username,country,country_name,region_name,city,district
                                   FROM traffic_visits WHERE {where} ORDER BY day {direction}, id {direction} LIMIT ? OFFSET ?''',
                               (*args, VISIT_PAGE_SIZE, (page - 1) * VISIT_PAGE_SIZE)):
            country = visit['country']
            labels = (_area_label(0, country, visit['country_name']),
                      _area_label(1, country, visit['region_name']), visit['city'], visit['district'])
            row = {key: visit[key] for key in ('ts', 'page', 'ip')}
            document, _, screen = visit['page'].partition(':')
            row['interface'] = DOCUMENTS.get(document, document)
            if screen in SCREENS.get(document, {}):
                row['interface'] += ' · ' + SCREENS[document][screen]
            row['location'] = list(dict.fromkeys(label for label in labels if label))
            if visit['username']:
                row['username'] = visit['username']
            rows.append(row)
    return dict(rows=rows, total=total, page=page, pages=pages, anchor=anchor, from_day=period[0], to_day=period[1])


def _detail_enabled():
    """访问明细（IP 归属地、逐条访问记录）只在网站管理员开启流量地图后收集。读取失败时按关闭处理。"""
    try:
        import features
        return bool(features.feature_enabled('legacy', 'traffic_map'))
    except Exception:
        return False


def record(page, event=None):
    """记录一次页面浏览。统计失败不影响页面本身。"""
    ua = request.headers.get('User-Agent', '')
    if 'Mozilla' not in ua or BOTS.search(ua):
        return
    if event is None and (request.method != 'GET' or request.headers.get('Sec-Fetch-Dest', '') not in ('', 'document', 'iframe')
                          or 'prefetch' in (request.headers.get('Sec-Purpose') or request.headers.get('Purpose', '')).lower()):
        return
    try:
        now = time.time()
        day = time.strftime('%Y-%m-%d', time.localtime(now))
        ip = _client_ip()
        normalized = ip_regions.address(ip)
        location = ip_regions.region(normalized)
        date = datetime.fromtimestamp(now, REGION_TZ).date()
        account = accounts.current_account()
        with db(True) as c:
            if event is not None and not c.execute('INSERT OR IGNORE INTO traffic_view_ids VALUES(?)', (event,)).rowcount:
                return
            salt = c.execute("SELECT v FROM meta WHERE k='salt'").fetchone()
            if not salt:
                salt = {'v': secrets.token_hex(16)}
                c.execute("INSERT INTO meta VALUES('salt',?)", (salt['v'],))
            if event is None and page in ('landing', 'app'):
                visitor = hashlib.sha256(f"{salt['v']}|{day}|{ip}|{ua}".encode()).hexdigest()[:32]
                c.execute('DELETE FROM seen WHERE day<?', (time.strftime('%Y-%m-%d', time.localtime(now - 2 * 86400)),))
                hits = c.execute('SELECT hits FROM seen WHERE day=? AND visitor=?', (day, visitor)).fetchone()
                if not hits or hits['hits'] < MAX_HITS:
                    c.execute('INSERT INTO seen VALUES(?,?,1) ON CONFLICT(day,visitor) DO UPDATE SET hits=hits+1', (day, visitor))
                    c.execute('''INSERT INTO daily(day,page,views,visitors) VALUES(?,?,1,?)
                                 ON CONFLICT(day,page) DO UPDATE SET views=views+1, visitors=visitors+excluded.visitors''',
                              (day, page, 0 if hits else 1))
            # 第 05 段：流量地图开关关闭时只保留按天的页面计数，不写 IP 归属地和访问明细
            if not _detail_enabled():
                return
            _record_region(c, salt['v'], normalized, location, date)
            if normalized is not None:
                city, district = (location[4:] + ('', ''))[:2]
                c.execute('INSERT INTO traffic_visits VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?)',
                          (date.isoformat(), now, page, str(normalized), account['username'] if account else None,
                           *location[:4], city, district))
    except sqlite3.Error:
        pass


def snapshot():
    with _lock:
        if _cache['data'] and time.time() - _cache['at'] < CACHE_SECONDS:
            return _cache['data']
    day = time.strftime('%Y-%m-%d')
    with db() as c:
        total = c.execute('SELECT COALESCE(SUM(views),0) v, COALESCE(SUM(visitors),0) u FROM daily').fetchone()
        today = c.execute('SELECT COALESCE(SUM(views),0) v, COALESCE(SUM(visitors),0) u FROM daily WHERE day=?', (day,)).fetchone()
    with accounts.registry() as c:
        users = c.execute('SELECT COUNT(*) n FROM accounts').fetchone()['n']
        teams = c.execute('SELECT COUNT(*) n FROM teams').fetchone()['n']
    data = {'views': total['v'], 'visitors': total['u'], 'today_views': today['v'], 'today_visitors': today['u'],
            'accounts': users, 'teams': teams, 'updated': time.time()}
    with _lock:
        _cache.update(at=time.time(), data=data)
    return data


@bp.get('/api/public/stats')
def public_stats():
    return ok(**snapshot())


def install(app):
    endpoint_pages = {'landing': 'landing', 'index': 'app', 'platform_admin.platform_page': 'platform',
                      'manual': 'manual', 'teamctl_skill': 'skill'}
    html_pages = {'landing.html': 'landing', 'index.html': 'app', 'platform.html': 'platform'}

    @app.after_request
    def document_visit(response):
        if response.status_code in (200, 304):
            page = endpoint_pages.get(request.endpoint)
            if request.endpoint == 'static_files':
                page = html_pages.get((request.view_args or {}).get('p'))
            if page:
                record(page)
        return response


@bp.post('/api/public/view')
def visit_view():
    origin = request.headers.get('Origin')
    try:
        other_origin = origin and urlsplit(origin).netloc.lower() != request.host.lower()
    except ValueError:
        other_origin = True
    if request.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site') or other_origin:
        return fail('跨来源请求已被拒绝', 403)
    if request.content_length is None or request.content_length > 256:
        return fail('访问事件无效')
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return fail('访问事件无效')
    page, event = data.get('page'), data.get('id')
    if not isinstance(page, str) or not isinstance(event, str) or not re.fullmatch(r'[a-f0-9]{32}', event):
        return fail('访问事件无效')
    document, _, screen = page.partition(':')
    if page not in DOCUMENTS and screen not in SCREENS.get(document, {}):
        return fail('访问界面无效')
    record(page, event)
    return '', 204
