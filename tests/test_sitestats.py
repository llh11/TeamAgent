"""站点统计: 浏览器访问计数、访客按天去重、爬虫不计入、单访客刷新上限，以及账号与团队数量。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent))
import test_accounts_chat as base
import sitestats

BROWSER = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0 Safari/537.36'}


class SiteStats(unittest.TestCase):
    setUp = base.AccountsChatTests.setUp
    member = base.AccountsChatTests.member
    register = base.AccountsChatTests.register
    create = base.AccountsChatTests.create

    def site_admin(self):
        import accounts
        self.register(self.a, 'alice', '甲')
        with accounts.registry(True) as c:
            c.execute("INSERT INTO site_admins SELECT id,0,NULL FROM accounts WHERE username='alice'")

    def stats(self):
        sitestats._cache.update(at=0.0, data=None)
        r = self.a.get('/api/public/stats')
        self.assertEqual(r.status_code, 200)
        return r.json

    def visit(self, path, ua=BROWSER, ip='1.1.1.1'):
        r = self.a.get(path, headers=ua, environ_base={'REMOTE_ADDR': ip})
        r.close()

    def test_counts_views_and_daily_visitors(self):
        self.visit('/'); self.visit('/'); self.visit('/app')
        self.visit('/', ip='1.0.0.1')
        s = self.stats()
        self.assertEqual((s['views'], s['visitors'], s['today_views'], s['today_visitors']), (4, 2, 4, 2))

    def test_bots_and_cli_not_counted(self):
        for ua in ({'User-Agent': 'curl/8.4'}, {'User-Agent': 'python-requests/2.31'}, {}, {'User-Agent': 'Mozilla/5.0 (compatible; Googlebot/2.1)'}):
            self.visit('/', ua)
        self.assertEqual(self.stats()['views'], 0)

    def test_refresh_cap_per_visitor(self):
        for _ in range(sitestats.MAX_HITS + 10):
            self.visit('/')
        s = self.stats()
        self.assertEqual((s['views'], s['visitors']), (sitestats.MAX_HITS, 1))
        self.assertEqual(sitestats.traffic_visits(1, [], 1)['total'], sitestats.MAX_HITS + 10)

    def test_forwarded_ip_trusted_only_from_proxy(self):
        fake = dict(BROWSER, **{'X-Forwarded-For': '198.51.100.1'})
        self.visit('/', fake, ip='1.1.1.1'); self.visit('/', dict(BROWSER, **{'X-Forwarded-For': '198.51.100.2'}), ip='1.1.1.1')
        self.assertEqual(self.stats()['visitors'], 1)   # 外部直连伪造的转发头不采信
        self.visit('/', dict(BROWSER, **{'X-Real-IP': '198.51.100.7'}), ip='127.0.0.1')
        self.visit('/', dict(BROWSER, **{'X-Real-IP': '198.51.100.8'}), ip='127.0.0.1')
        self.assertEqual(self.stats()['visitors'], 3)   # 本机反向代理转发的真实地址分别计数
        self.visit('/', dict(BROWSER, **{'X-Real-IP': '198.51.100.9'}), ip='')
        self.assertEqual(self.stats()['visitors'], 4)   # nginx 经 unix socket 转发时直连地址为空

    def test_accounts_and_teams(self):
        before = self.stats()
        self.register(self.a, 'alice', '甲'); self.create(self.a, '甲队')
        self.register(self.b, 'bobby', '乙')
        s = self.stats()
        self.assertEqual(s['accounts'] - before['accounts'], 2)
        self.assertEqual(s['teams'] - before['teams'], 1)
        self.assertNotIn('salt', s)

    def test_regional_totals_require_site_admin_and_dedupe_ip_independently_of_browser(self):
        self.register(self.a, 'alice', '甲')
        self.create(self.a, '甲队')
        path = '/api/platform/traffic?days=7&group=region'
        self.assertEqual(self.b.get(path).status_code, 401)
        self.assertEqual(self.a.get(path).status_code, 403)
        import accounts
        with accounts.registry(True) as c:
            c.execute("INSERT INTO site_admins SELECT id,0,NULL FROM accounts WHERE username='alice'")
        with patch.object(sitestats.ip_regions, 'region', side_effect=lambda ip: (
                ('CN', 'ZJ', '中国', '浙江') if str(ip)=='223.5.5.5' else ('US', 'CA', '美国', '加利福尼亚'))):
            self.visit('/', ip='223.5.5.5')
            self.visit('/app', {'User-Agent': 'Mozilla/5.0 Firefox/133.0'}, ip='223.5.5.5')
            self.visit('/', ip='8.8.8.8')
        result = self.a.get(path)
        self.assertEqual(result.status_code, 200)
        self.assertIn('no-store', result.headers['Cache-Control'])
        data = result.json
        self.assertEqual([(r['region'], r['views'], r['ips']) for r in data['rows']], [('ZJ', 2, 1), ('CA', 1, 1)])
        self.assertNotIn('223.5.5.5', result.get_data(as_text=True))
        self.assertEqual(self.a.get('/api/platform/traffic?days=90').status_code, 400)

    def test_traffic_drilldown_and_visit_identity(self):
        import accounts
        self.register(self.a, 'alice', '甲')
        with accounts.registry(True) as c:
            c.execute("INSERT INTO site_admins SELECT id,0,NULL FROM accounts WHERE username='alice'")
        self.register(self.b, 'bobby', '乙')
        guest = base.app.app.test_client()
        areas = '/api/platform/traffic/areas'
        visits = '/api/platform/traffic/visits'
        for path in (areas, visits):
            self.assertEqual(self.b.get(path).status_code, 403)
            self.assertEqual(guest.get(path).status_code, 401)
        self.assertEqual(self.a.get(areas + '?city=深圳市').status_code, 400)
        self.assertEqual(self.a.get(visits + '?page=0').status_code, 400)

        def locate(ip):
            return {'country': {'iso_code': 'CN'}, 'subdivisions': [{'names': {'en': 'Guangdong'}}],
                    'city': {'names': {'en': 'Huaqingbei (Futian Qu)' if str(ip) == '1.12.12.12' else 'Shenzhen'}}}

        with patch.object(sitestats.ip_regions, '_locate', side_effect=locate):
            self.visit('/app', ip='1.12.12.12')
            guest.get('/', headers=BROWSER, environ_base={'REMOTE_ADDR': '1.1.1.1'}).close()
            self.b.get('/', headers=BROWSER, environ_base={'REMOTE_ADDR': '1.12.12.12'}).close()
        with sitestats.db(True) as c:
            today = sitestats.datetime.now(sitestats.REGION_TZ).date().isoformat()
            c.execute('UPDATE regional_daily SET views=views+4 WHERE day=?', (today,))
        province = self.a.get(areas, query_string={'country': 'CN'}).json
        self.assertEqual((province['views'], province['detail_views']), (7, 3))
        self.assertEqual(province['rows'], [{'value': 'Guangdong', 'label': '广东省', 'views': 7}])
        region = {'country': 'CN', 'region': 'Guangdong'}
        cities = self.a.get(areas, query_string=region).json
        self.assertEqual(cities['rows'], [{'value': '深圳市', 'label': '深圳市', 'views': 3}])
        city = dict(region, city='深圳市')
        districts = self.a.get(areas, query_string=city).json
        self.assertEqual([(x['value'], x['views']) for x in districts['rows']], [('福田区', 2), ('', 1)])
        signed_in = self.a.get(visits, query_string=dict(city, district='福田区'))
        self.assertIn('no-store', signed_in.headers['Cache-Control'])
        self.assertEqual([x['username'] for x in signed_in.json['rows']], ['bobby', 'alice'])
        self.assertEqual(signed_in.json['rows'][0]['location'], ['中国', '广东省', '深圳市', '福田区'])
        anonymous = self.a.get(visits, query_string=dict(city, district='')).json['rows'][0]
        self.assertEqual(anonymous['ip'], '1.1.1.1')
        self.assertNotIn('username', anonymous)
        self.assertNotIn('1.12.12.12', self.a.get('/api/public/stats').get_data(as_text=True))

    def test_document_and_view_coverage_with_retry_deduplication(self):
        self.site_admin()
        for path in ('/platform', '/manual', '/skill/teamctl/SKILL.md', '/s/index.html'):
            self.visit(path)
        self.visit('/s/platform.css')
        self.visit('/app', dict(BROWSER, **{'Sec-Purpose': 'prefetch'}))
        view = {'page': 'platform:accounts', 'id': '1' * 32}
        endpoint = '/api/public/view'
        self.assertEqual(self.a.post(endpoint, headers=BROWSER, json=view).status_code, 204)
        self.assertEqual(self.a.post(endpoint, headers=BROWSER, json=view).status_code, 204)
        self.assertEqual(self.a.post(endpoint, headers=BROWSER, json=dict(view, page='platform:nope')).status_code, 400)
        self.assertEqual(self.a.post(endpoint, headers={**BROWSER, 'Origin': 'https://example.org'}, json=view).status_code, 403)
        self.assertEqual(self.a.post(endpoint, headers=BROWSER, json=dict(view, id='2' * 32)).status_code, 204)
        data = self.a.get('/api/platform/traffic/visits?days=1&order=asc').json
        self.assertEqual([row['page'] for row in data['rows']],
                         ['platform', 'manual', 'skill', 'app', 'platform:accounts', 'platform:accounts'])
        self.assertEqual(data['rows'][-1]['interface'], '网站管理后台 · 账号管理')
        self.assertEqual(data['rows'][-1]['username'], 'alice')
        self.assertEqual(self.stats()['views'], 1)

    def test_all_dates_and_stable_pagination_after_new_visit(self):
        self.site_admin()
        path = '/api/platform/traffic/visits'
        with sitestats.db(True) as c:
            c.execute('INSERT INTO traffic_visits VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?)',
                      ('2020-01-01', 1577836800, 'landing', '1.2.3.4', 'alice', '', '', '', '', '', ''))
        self.visit('/platform')
        old = self.a.get(path, query_string={'days': 'custom', 'from': '2020-01-01', 'to': '2020-01-01'}).json
        self.assertEqual([row['ip'] for row in old['rows']], ['1.2.3.4'])
        self.assertEqual(self.a.get(path + '?days=custom&from=2020-02-31').status_code, 400)
        self.assertEqual(self.a.get(path + '?days=custom&from=2020-02-02&to=2020-02-01').status_code, 400)
        self.assertEqual(self.a.get(path + '?days=all&order=asc&username=alice').json['rows'][0]['ip'], '1.2.3.4')
        with patch.object(sitestats, 'VISIT_PAGE_SIZE', 1):
            first = self.a.get(path + '?days=all').json
            self.visit('/manual')
            second = self.a.get(path, query_string={'days': 'all', 'page': 2, 'anchor': first['anchor']}).json
        self.assertEqual(first['rows'][0]['page'], 'platform')
        self.assertEqual(second['rows'][0]['ip'], '1.2.3.4')
        data = self.a.get('/api/platform/traffic/areas?days=all&username=alice').json
        self.assertEqual(data['detail_from_day'], '2020-01-01')
        self.assertEqual(data['views'], 3)

    def test_platform_account_search_sessions_and_login_controls(self):
        self.site_admin()
        target = self.register(self.b, 'bobby', '乙').json['account']
        self.create(self.b, '乙队')
        route = '/api/platform/accounts'
        path = f"{route}/{target['id']}"
        self.assertEqual(self.b.get(route).status_code, 403)
        self.assertEqual(self.b.post(path, json={'action': 'block'}).status_code, 403)
        result = self.a.get(route, query_string={'q': '乙'}).json
        self.assertEqual([(r['username'], r['teams'], r['sessions']) for r in result['rows']], [('bobby', 1, 1)])
        self.assertNotIn('password', result['rows'][0])
        self.assertEqual([team['name'] for team in self.a.get(path).json['teams']], ['乙队'])
        self.assertEqual(self.a.post(path, json={'action': 'rename', 'name': '新名字'}).status_code, 200)
        self.assertEqual(self.b.get('/api/accounts/me').json['account']['name'], '新名字')
        self.assertEqual(self.a.post(path, json={'action': 'signout'}).status_code, 200)
        self.assertEqual(self.b.get('/api/accounts/me').status_code, 401)
        login = {'username': 'bobby', 'password': 'test-password-long'}
        self.assertEqual(self.b.post('/api/accounts/login', json=login).status_code, 200)
        self.assertEqual(self.a.post(path, json={'action': 'block'}).status_code, 200)
        self.assertEqual(self.a.post(path, json={'action': 'block'}).status_code, 200)
        self.assertEqual(self.b.get('/api/accounts/me').status_code, 401)
        self.assertEqual(self.b.post('/api/accounts/login', json=login).status_code, 403)
        self.assertEqual(self.a.post('/api/platform/admins', json={'username': 'bobby'}).status_code, 409)
        self.assertEqual([row['username'] for row in self.a.get(route + '?status=blocked').json['rows']], ['bobby'])
        self.assertEqual(self.a.post(path, json={'action': 'unblock'}).status_code, 200)
        self.assertEqual(self.b.post('/api/accounts/login', json=login).status_code, 200)


if __name__ == '__main__':
    unittest.main()
