"""费用跟人走：谁发起 AI 就用谁的赠送额度或 TokenPay。

用本地假的 TokenDance 服务器（换 Key、模型目录）、进程内真实的 Relay 应用和 Hub 测试客户端串起完整流程，
不访问真实 TokenDance 账户。
"""
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import urllib.request

import httpx
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import model_account  # noqa: E402
import netguard  # noqa: E402
import accounts  # noqa: E402
import store  # noqa: E402
import tokendance  # noqa: E402
import wallet  # noqa: E402

SECRET = 'relay-secret-for-tests'
ADMIN_SECRET = 'admin-secret-for-tests-0123'
TD_KEY = 'td-local-key-7788'


class FakeTokenDance(BaseHTTPRequestHandler):
    """本地假 TokenDance：只实现授权码换 Key 与模型目录。"""
    exchanged = []

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        if self.path == '/portal/api/v1/auth/keys':
            type(self).exchanged.append(body)
            if body.get('code') == 'bad' or not body.get('code_verifier'):
                return self._send(400, {'error': 'invalid_grant'})
            return self._send(200, {'key': TD_KEY})
        self._send(404, {})

    def do_GET(self):
        if self.path == '/gateway/v1/models':
            return self._send(200, {'data': [{'id': 'glm-5', 'supported_protocols': ['openai:chat-completions']}]})
        self._send(404, {})


def load_relay(storage):
    real_open = open

    def boot_open(path, *args, **kwargs):
        if str(path).endswith('relay.json'):
            return io.StringIO(json.dumps({'hub_url': 'http://hub.test', 'relay_secret': SECRET, 'admin_secret': ADMIN_SECRET}))
        return real_open(path, *args, **kwargs)

    spec = importlib.util.spec_from_file_location('relay_step03_under_test', ROOT / 'relay/main.py')
    relay = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {'RELAY_HUB_URL': 'http://hub.test', 'RELAY_SECRET': SECRET, 'RELAY_ADMIN_SECRET': ADMIN_SECRET, 'RELAY_STRICT_BOOT': '0',
                                 'CLOUDPIVOT_STORAGE': storage}), patch('builtins.open', side_effect=boot_open):
        spec.loader.exec_module(relay)
    return relay


class TeamModelAccountTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, value in [('STORAGE', self.tmp.name), ('DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                            ('_ready', False), ('_tenant_ready', set())]:
            self._patch(store, name, value)
        with store.team_scope('legacy'):
            store.set_cfg('relay_secret', SECRET)
            store.set_cfg('relay_admin_secret', ADMIN_SECRET)
            store.set_cfg('relay_url', 'http://relay.test')
        # 本地假 TokenDance 服务器
        FakeTokenDance.exchanged = []
        self.td = ThreadingHTTPServer(('127.0.0.1', 0), FakeTokenDance)
        threading.Thread(target=self.td.serve_forever, daemon=True).start()
        self.addCleanup(self.td.server_close)
        self.addCleanup(self.td.shutdown)
        base = f'http://127.0.0.1:{self.td.server_address[1]}'
        self._patch(tokendance, 'EXCHANGE_URL', base + '/portal/api/v1/auth/keys')
        self._patch(tokendance, 'MODELS_URL', base + '/gateway/v1/models')
        self._patch(netguard, 'urlopen', urllib.request.urlopen)   # 只放行测试里的本机假服务器
        # 进程内真实 Relay；Relay 调 Hub 的 /internal/* 走 Hub 测试客户端
        self.relay = load_relay(os.path.join(self.tmp.name, 'relay'))
        self._patch(self.relay, 'check_upstream_url', lambda u: u)
        self.hub = app.app.test_client()
        self.relay_seen, self.upstream, self.upstream_reply = [], [], None
        self.usage_tokens = (3, 1)

        def transport(req):
            self.relay_seen.append(req.url.path)
            if req.url.host == 'hub.test':
                r = self.hub.post(req.url.path, json=json.loads(req.content or b'{}'), headers={'X-Relay-Secret': SECRET})
                return httpx.Response(r.status_code, json=r.get_json())
            if req.url.path.startswith('/portal/'):
                return self._portal(req)
            self.upstream.append(req)
            if self.upstream_reply is not None:
                return self.upstream_reply
            return httpx.Response(200, json={'model': 'glm-5', 'usage': {'prompt_tokens': self.usage_tokens[0], 'completion_tokens': self.usage_tokens[1]},
                                             'choices': [{'message': {'content': 'ok'}, 'finish_reason': 'stop'}]})
        self.relay.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.relay_client = TestClient(self.relay.app)
        self.addCleanup(self.relay_client.close)

        def relay_call(path, body=None):
            hdr = {'X-Relay-Admin-Secret': ADMIN_SECRET}
            r = self.relay_client.get(path, headers=hdr) if body is None else self.relay_client.post(path, json=body, headers=hdr)
            if r.status_code >= 400:
                raise RuntimeError(f'relay HTTP {r.status_code}')
            return r.json()
        self._patch(admin, 'relay_call', relay_call)
        self.owner = self._account('owner3', '负责人')
        r = self.owner.post('/api/accounts/teams', json={'name': '新团队', 'kind': 'dev'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.team, self.token = r.get_json()['team_id'], r.get_json()['token']
        self.assertEqual(r.get_json()['model_account'], 'trial', '有赠送额度，建完团队直接可用')
        self.hdr = {'Authorization': 'Bearer ' + self.token}

    def _patch(self, target, name, value):
        p = patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    def _account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'agree': True, 'username': username, 'name': name, 'password': 'test-password-long'})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    PRICES = {'glm-5': {'input': 2, 'output': 4, 'enabled': True}}

    def _portal(self, req):
        if req.url.path.endswith('/user/balance'):
            return httpx.Response(200, json={'balance': {'balance': 12500000, 'credits_used': 3000000}})
        if req.url.path.endswith('/usage'):
            return httpx.Response(200, json={'items': self.td_items})
        return httpx.Response(201, json={'session': {'id': 's1', 'payment_url': 'https://pay.example/s1'}})

    def _platform_upstream(self):
        with store.team_scope('legacy'):
            store.set_cfg('prices', self.PRICES)
        Path(self.relay.UPF).write_text(json.dumps({'upstream_url': 'https://platform.example/v1', 'upstream_key': 'pk',
                                                    'models': ['glm-5'], 'default_model': 'glm-5'}), encoding='utf-8')

    def _join(self, username, name):
        invite = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': name}).get_json()
        c = self._account(username, name)
        r = c.post('/api/accounts/join', json={'code': invite['code']}).get_json()
        self.assertTrue(r['ok'], r)
        return c, {'Authorization': 'Bearer ' + r['token']}

    def _aid(self, username):
        with accounts.registry() as c:
            return c.execute('SELECT id FROM accounts WHERE username=?', (username,)).fetchone()['id']

    def _mid(self, username):
        return wallet.member_of(self.team, self._aid(username))

    def _rk(self, username=None):
        with store.team_scope(self.team):
            if username is None:
                return store.row("SELECT relay_key FROM members WHERE role='system'")['relay_key']
            return store.row('SELECT relay_key FROM members WHERE id=?', (self._mid(username),))['relay_key']

    def _chat(self, rk, **headers):
        return self.relay_client.post('/v1/chat/completions', json={'model': 'glm-5', 'max_tokens': 16, 'messages': [{'role': 'user', 'content': 'hi'}]},
                                      headers={'Authorization': 'Bearer ' + rk, **headers})

    def _authorize(self, client=None, hdr=None, **body):
        r = (client or self.owner).post('/api/tokenpay/authorize', headers=hdr or self.hdr, json=body)
        self.assertEqual(r.status_code, 200, r.get_json())
        q = {k: v[0] for k, v in parse_qs(urlsplit(r.get_json()['url']).query).items()}
        return urlsplit(q['callback_url']).path, q, r.get_json()['url']

    def _connect(self, client=None, hdr=None):
        path, _, _ = self._authorize(client, hdr)
        r = (client or self.owner).get(path + '?code=good-code')
        self.assertIn('tokenpay=connected', r.headers.get('Location', ''), r.get_data(as_text=True))

    def _spend_all(self, username):
        with accounts.registry(True) as c:
            c.execute("INSERT INTO credit_ledger(request_id,account,team,amount,state,created,expires) VALUES(?,?,?,10,'settled',?,0)",
                      ('spent-' + username, self._aid(username), self.team, time.time()))

    # ---------------- 赠送额度 ----------------
    def test_new_account_gets_ten_yuan_usable_without_any_setup(self):
        self._platform_upstream()
        st = self.hub.get('/api/model-account', headers=self.hdr).get_json()
        self.assertEqual((st['payer'], st['trial_limit'], st['trial_remaining'], st['blocked'], st['banner']), ('credit', 10.0, 10.0, False, ''))
        with store.team_scope(self.team):   # 团队预算、成员额度和月度预算都不限制个人赠送额度
            store.set_cfg('total_budget', 0.0001)
            store.run('UPDATE members SET budget_cny=0.0001')
            store.set_cfg('model_policy', {'monthly_budget': 0.0001, 'on_full': 'pause'})
        self.usage_tokens = (1_000_000, 500_000)   # 2 + 2 = 4 元
        self.assertEqual(self._chat(self._rk('owner3')).status_code, 200)
        self.assertEqual(self._chat(self._rk('owner3')).status_code, 200)
        self.assertAlmostEqual(wallet.credit(self._aid('owner3'))['left'], 2.0)
        self.assertEqual(self._chat(self._rk('owner3')).status_code, 200, '最后一点额度也能用完')
        r = self._chat(self._rk('owner3'))
        self.assertEqual((r.status_code, r.json()['error']['code'], r.json()['error']['connect_url']), (402, 'wallet_empty', '/app#tokenpay'))
        self.assertIn('TokenPay', r.json()['error']['message'])
        with store.team_scope(self.team):
            self.assertEqual({x['payer'] for x in store.rows('SELECT payer FROM usage')}, {f"credit:{self._aid('owner3')}"})
            import budget
            s = budget.summary()
            self.assertEqual((s['spent'], s['personal_spent']), (0, 12.0), '个人付款不占团队预算')

    def test_credit_follows_account_across_teams_and_is_granted_once(self):
        self._platform_upstream()
        self.usage_tokens = (1_000_000, 0)
        self._chat(self._rk('owner3'))
        r = self.owner.post('/api/accounts/teams', json={'name': '第二个团队'}).get_json()
        st = self.hub.get('/api/model-account', headers={'Authorization': 'Bearer ' + r['token']}).get_json()
        self.assertEqual((st['trial_limit'], st['trial_remaining']), (10.0, 8.0), '换团队不会再送一份')
        again = self.hub.post('/api/model-account/platform-trial', headers=self.hdr, json={})
        self.assertEqual((again.status_code, again.get_json()['reason_code']), (409, 'trial_claimed'))

    def test_capped_signup_is_granted_automatically_later(self):
        with store.team_scope('legacy'):
            store.set_cfg('platform_trial_daily_cap_cny', 10)
        self._account('late1', '晚到')
        aid = self._aid('late1')
        self.assertEqual(wallet.credit(aid)['left'], 0)
        with store.team_scope('legacy'):
            store.set_cfg('platform_trial_daily_cap_cny', 200)
        self.assertEqual(wallet.credit(aid)['left'], 10, '上限恢复后自动补发，不用再领取')

    def test_old_team_trial_is_carried_over_and_old_accounts_can_claim(self):
        aid = self._aid('owner3')
        with store.team_scope(self.team):
            store.run("INSERT INTO usage(ts,member_id,model,cost,upstream) VALUES(?,1,'x',7,'platform')", (time.time(),))
        with accounts.registry(True) as c:
            c.execute('UPDATE trial_claims SET team=?,amount=50 WHERE account=?', (self.team, aid))
        self.assertEqual((wallet.credit(aid)['left'], wallet.credit(aid)['left']), (43.0, 43.0), '旧团队额度扣掉已用部分，只折算一次')
        with accounts.registry(True) as c:
            c.execute('DELETE FROM trial_claims')
            c.execute('DELETE FROM credit_ledger')
        st = self.hub.get('/api/model-account', headers=self.hdr).get_json()
        self.assertEqual((st['trial_available'], st['blocked']), (True, True))
        self.assertEqual(self.hub.post('/api/model-account/platform-trial', headers=self.hdr, json={}).get_json()['trial_remaining'], 10.0)

    def test_parallel_calls_cannot_overspend(self):
        aid, results = self._aid('owner3'), []
        threads = [threading.Thread(target=lambda i=i: results.append(wallet.reserve(aid, self.team, f'r{i}', 4)[1])) for i in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((results.count(None), results.count('credit_busy')), (3, 3))
        self.assertEqual(wallet.credit(aid)['reserved'], 10.0)
        wallet.release('r-none')
        for i in range(6):
            wallet.settle(f'r{i}', aid, self.team, 1)
            wallet.settle(f'r{i}', aid, self.team, 1)   # 中转重试上报不重复扣
        self.assertEqual(wallet.credit(aid)['left'], 4.0)

    # ---------------- 谁发起，费用归谁 ----------------
    def test_each_member_pays_for_what_they_start(self):
        self._platform_upstream()
        self._join('member3', '队员')
        self.usage_tokens = (1_000_000, 0)
        self.assertEqual(self._chat(self._rk('member3')).status_code, 200)
        self.assertEqual((wallet.credit(self._aid('owner3'))['left'], wallet.credit(self._aid('member3'))['left']), (10.0, 8.0))
        self._spend_all('member3')
        self.assertEqual(self._chat(self._rk('member3')).status_code, 402)
        self.assertEqual(self._chat(self._rk('owner3')).status_code, 200, '队友额度用完不影响其他人')

    def test_member_cannot_charge_someone_else(self):
        self._platform_upstream()
        self._join('member3', '队员')
        self.usage_tokens = (1_000_000, 0)
        self._chat(self._rk('member3'), **{'X-TeamAgent-Payer': f"a{self._aid('owner3')}"})
        self.assertEqual((wallet.credit(self._aid('owner3'))['left'], wallet.credit(self._aid('member3'))['left']), (10.0, 8.0))

    def test_cloud_ai_charges_the_person_who_started_the_job(self):
        import jobs
        self._platform_upstream()
        _, mhdr = self._join('member3', '队员')
        self.usage_tokens = (1_000_000, 0)
        seen = []

        def call():
            seen.append(self._chat(self._rk(), **{'X-TeamAgent-Payer': wallet.header()}).status_code)
            return {}

        def ran(jid):
            for _ in range(100):
                with store.team_scope(self.team):
                    if store.row('SELECT state FROM jobs WHERE id=?', (jid,))['state'] != 'running':
                        return
                time.sleep(0.05)
        with store.team_scope(self.team):
            with wallet.acting(self._mid('member3')):   # 成员提交的后台作业
                jid = jobs.start('t', call)
            ran(jid)
            self.assertEqual(wallet.credit(self._aid('member3'))['left'], 8.0)
            jid = jobs.start('t', call)                 # 没有操作人的定时任务：归团队所有者
            ran(jid)
        self.assertEqual(seen, [200, 200])
        self.assertEqual((wallet.credit(self._aid('owner3'))['left'], wallet.credit(self._aid('member3'))['left']), (8.0, 8.0))
        with store.team_scope(self.team):
            self.assertEqual([x['member_id'] for x in store.rows('SELECT member_id FROM usage ORDER BY id')], [self._mid('member3'), self._mid('owner3')])
            with app.app.test_request_context(), patch.object(jobs, 'backend', return_value='queue'):
                from flask import g
                g.me, g.me_team = {'id': self._mid('member3')}, self.team
                self.assertEqual(json.loads(jobs.build_payload(1, admin._test, ()))['payer'], ['m', self.team, self._mid('member3')], '队列作业带上提交人')

    def test_web_request_carries_the_logged_in_member(self):
        _, mhdr = self._join('member3', '队员')
        got = []
        with patch('jobs.start', side_effect=lambda *a: got.append(wallet.identify(wallet.capture())) or 1):
            self.assertEqual(self.hub.post('/api/chat', headers=mhdr, json={'text': '帮我看看', 'ask_ai': True}).status_code, 200)
        self.assertEqual(got, [(self._mid('member3'), self._aid('member3'))])

    def test_blocked_member_is_refused_before_work_starts(self):
        self._spend_all('owner3')
        ask = self.hub.post('/api/chat', headers=self.hdr, json={'text': '拆一下任务', 'ask_ai': True})
        self.assertEqual((ask.status_code, ask.get_json()['reason_code']), (402, 'wallet_empty'))
        self.assertEqual(self.hub.post('/api/chat', headers=self.hdr, json={'text': '大家好'}).status_code, 200)
        with store.team_scope(self.team), self.assertRaises(model_account.ModelAccountMissing):
            import llm
            llm.chat([{'role': 'user', 'content': 'hi'}])

    # ---------------- TokenPay ----------------
    def test_authorize_link_uses_assigned_app_url_and_keeps_verifier_private(self):
        path, q, url = self._authorize(limit=20, quota_period='week')
        self.assertTrue(url.startswith('https://tokendance.space/auth?'))
        self.assertIn('app_url=https%3A%2F%2Ftokendance.space%2Fapps%2F01MAEPB1TKVD0SVZE0C3K73PMS', url)
        self.assertEqual((q['code_challenge_method'], q['limit'], q['quota_period'], q['key_name']), ('S256', '20.00', 'week', 'TeamAgent·owner3'))
        with accounts.registry() as c:
            row = c.execute('SELECT * FROM tokenpay_pending').fetchone()
        self.assertNotIn(json.loads(row['data'])['verifier'], url)
        self.assertNotIn(path.rsplit('/', 1)[1], json.dumps(list(row)), '回调 nonce 只保存哈希')
        self.assertEqual(self.owner.post('/api/tokenpay/authorize', headers=self.hdr, json={'limit': 0}).status_code, 400)

    def test_credit_first_then_own_tokenpay_with_attribution(self):
        self._platform_upstream()
        mc, mhdr = self._join('member3', '队员')
        self._connect(mc, mhdr)   # 普通成员不需要管理员权限
        rk = self._rk('member3')
        self._chat(rk)
        self.assertEqual(self.upstream[-1].url.host, 'platform.example', '先用赠送额度')
        self._spend_all('member3')
        self.assertEqual(self._chat(rk).status_code, 200)
        up = self.upstream[-1]
        self.assertEqual((up.url.host, up.headers['Authorization'], up.headers['X-App-URL']),
                         ('tokendance.space', 'Bearer ' + TD_KEY, 'https://tokendance.space/apps/01MAEPB1TKVD0SVZE0C3K73PMS'))
        self.assertFalse([h for h in up.headers if 'pric' in h.lower()], '应用定价未开通，不发送定价请求头')
        self._spend_all('owner3')
        self.assertEqual(self._chat(self._rk('owner3')).status_code, 402, '别人的 TokenPay 不能用')
        with accounts.registry() as c:
            self.assertNotIn(TD_KEY, json.dumps([list(r) for r in c.execute('SELECT * FROM tokenpay_accounts')]), 'Key 不落在 Hub')
        s = self.hub.get('/api/tokenpay/status', headers=mhdr).get_json()
        self.assertEqual((s['connected'], s['balance'], s['key_tail']), (True, 12.5, TD_KEY[-4:]))
        self.assertNotIn(TD_KEY, json.dumps(s))
        self.assertEqual(self.hub.post('/api/tokenpay/topup', headers=mhdr, json={'amount': 20}).get_json()['payment_url'], 'https://pay.example/s1')

    def test_recovery_actions_point_to_the_right_person(self):
        self._platform_upstream()
        self.upstream_reply = httpx.Response(402, json={'error': {}}, headers={'TokenDance-Recovery-Action': 'top_up_balance'})
        r = self._chat(self._rk('owner3'))
        self.assertEqual(r.status_code, 503)
        self.assertIn('网站管理员', r.json()['error']['message'])
        self.assertEqual(wallet.credit(self._aid('owner3'))['reserved'], 0.0, '失败的调用释放预占')
        self._connect()
        self._spend_all('owner3')
        for action, status, word in (('top_up_balance', 402, '充值'), ('reauthorize_api_key', 401, '重新连接'), ('api_key_quota', 429, '重置')):
            self.upstream_reply = httpx.Response(402, json={'error': {}}, headers={'TokenDance-Recovery-Action': action})
            r = self._chat(self._rk('owner3'))
            self.assertEqual((r.status_code, r.headers['X-TeamAgent-Recovery'], r.json()['error']['connect_url']), (status, action, '/app#tokenpay'))
            self.assertIn(word, r.json()['error']['message'])

    def test_callback_is_single_use_and_reports_denied_expired_failed(self):
        path, _, _ = self._authorize()
        self.assertIn('tokenpay=denied', self.owner.get(path + '?error=access_denied').headers['Location'])
        self.assertEqual(self.owner.get(path + '?code=good-code').status_code, 404)
        path, _, _ = self._authorize()
        self.assertIn('tokenpay=failed', self.owner.get(path + '?code=bad').headers['Location'])
        path, _, _ = self._authorize()
        with accounts.registry(True) as c:
            c.execute('UPDATE tokenpay_pending SET expires=1')
        self.assertIn('tokenpay=expired', self.owner.get(path + '?code=good-code').headers['Location'])
        self.assertFalse(wallet.connected(self._aid('owner3')))

    def test_other_browser_must_confirm_whose_account_gets_the_balance(self):
        path, _, _ = self._authorize(return_to='studio')
        stranger = app.app.test_client()
        page = stranger.get(path + '?code=good-code')
        self.assertIn('owner3', page.get_data(as_text=True))
        self.assertFalse(wallet.connected(self._aid('owner3')), '确认前不兑换授权码')
        done = stranger.post(path, data={'code': 'good-code'})
        self.assertIn('桌面端', done.get_data(as_text=True))
        self.assertTrue(wallet.connected(self._aid('owner3')))

    def test_old_desktop_client_paths_connect_personal_tokenpay(self):
        r = self.hub.post('/api/tokendance/authorize', headers=self.hdr, json={'return_to': 'studio', 'quota_period': 'month', 'limit': None})
        self.assertIn('/api/tokenpay/callback/', parse_qs(urlsplit(r.get_json()['url']).query)['callback_url'][0])
        self.assertFalse(self.hub.get('/api/tokendance/status', headers=self.hdr).get_json()['connected'])

    def test_disconnect_and_account_deletion_remove_the_key(self):
        self._connect()
        aid = str(self._aid('owner3'))
        self.assertIn(aid, self.relay.account_upstreams())
        self.assertEqual(self.hub.post('/api/tokenpay/disconnect', headers=self.hdr, json={}).status_code, 200)
        self.assertNotIn(aid, self.relay.account_upstreams())
        self._connect()
        r = self.owner.post('/api/accounts/delete', json={'confirm': 'owner3', 'password': 'test-password-long'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertNotIn(aid, self.relay.account_upstreams())

    def test_unpriced_tokenpay_calls_are_settled_with_real_charges_once_a_day(self):
        import tokenpay
        self._connect()
        self._spend_all('owner3')
        aid = self._aid('owner3')
        self._chat(self._rk('owner3'))   # 平台没有配置 glm-5 单价：先记为待定价
        with store.team_scope(self.team):
            row = store.row('SELECT * FROM usage')
        self.assertEqual((row['payer'], row['billing_status']), (f'personal:{aid}', 'unpriced'))
        self.td_items = [dict(id='r1', key_name='TeamAgent·owner3', input_tokens=3, output_tokens=1, cost=12345,
                              created_at=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(row['ts'])))]
        tokenpay.daily(self.team)
        with store.team_scope(self.team):
            row = store.row('SELECT * FROM usage')
        self.assertEqual((row['billing_status'], row['cost']), ('tokendance', 0.012345))
        with patch.object(tokenpay, 'reconcile_account') as again:
            tokenpay.daily(self.team)
        again.assert_not_called()

    # ---------------- 团队级例外 ----------------
    def test_team_with_its_own_endpoint_keeps_using_it(self):
        """团队自填接口常是私有部署：成员的内容不能被悄悄改发到别处。"""
        self.relay_client.post('/admin/team-config', headers={'X-Relay-Admin-Secret': ADMIN_SECRET},
                               json={'team': self.team, 'upstream_url': 'https://private.example/v1', 'upstream_key': 'k', 'models': ['glm-5']})
        with store.team_scope(self.team):
            store.set_cfg('own_upstream', True)
            model_account.migrate_team()
            self.assertEqual(store.conf()['team_provider'], 'custom')
        self.assertEqual(self._chat(self._rk('owner3')).status_code, 200)
        self.assertEqual(self.upstream[-1].url.host, 'private.example')
        self.assertEqual(wallet.credit(self._aid('owner3'))['left'], 10.0)

    def test_old_team_tokendance_key_is_no_longer_charged(self):
        self._platform_upstream()
        self.relay_client.post('/admin/team-config', headers={'X-Relay-Admin-Secret': ADMIN_SECRET},
                               json={'team': self.team, 'upstream_url': tokendance.GATEWAY, 'upstream_key': 'old-team-key', 'provider': 'tokendance', 'models': ['glm-5']})
        with store.team_scope(self.team):
            store.set_cfg('own_upstream', True)
            model_account.migrate_team()
        self._chat(self._rk('owner3'))
        self._spend_all('owner3')
        self.assertEqual(self._chat(self._rk('owner3')).status_code, 402)
        self.assertNotIn('Bearer old-team-key', [r.headers['Authorization'] for r in self.upstream])
        self.assertTrue(self.hub.get('/api/model-account', headers=self.hdr).get_json()['blocked'])

    def test_member_without_account_keeps_old_team_rules(self):
        self._platform_upstream()
        token = f'tm_{self.team}_' + 'c' * 32
        with store.team_scope(self.team):
            store.run("INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES('外部','member',?,?,0,?)",
                      (token, f'rk_{self.team}_' + 'd' * 32, time.time()))
        hdr = {'Authorization': 'Bearer ' + token}
        st = self.hub.get('/api/model-account', headers=hdr).get_json()
        self.assertEqual((st['need_account'], st['can_connect'], st['banner']), (True, False, 'wait'))
        self.assertEqual(self.hub.post('/api/tokenpay/authorize', headers=hdr, json={}).get_json()['reason_code'], 'need_account')
        self.assertEqual(self._chat(f'rk_{self.team}_' + 'd' * 32).status_code, 403)


class StudioCreateTeamTests(unittest.TestCase):
    """Studio 建团队与网页一致：带项目类型；第二步在系统浏览器打开授权页。"""

    def setUp(self):
        sys.path.insert(0, str(ROOT / 'client'))
        import agent_studio
        self.mod = agent_studio
        self.studio = object.__new__(agent_studio.Studio) if hasattr(agent_studio, 'Studio') else None
        if self.studio is None:
            self.skipTest('Studio 类不可用')

    def test_connect_opens_browser_with_studio_return(self):
        sent = []
        self.studio.remote = lambda path, body=None, **kw: sent.append((path, body)) or {'ok': True, 'url': 'https://tokendance.space/auth?x=1', 'expires_in': 600}
        with patch('webbrowser.open') as opened:
            r = self.studio.action('team/tokendance/connect', {'limit': '', 'quota_period': 'week'})
        self.assertTrue(r['opened'])
        self.assertEqual(sent[0], ('/api/tokendance/authorize', {'quota_period': 'week', 'return_to': 'studio', 'limit': None}))
        opened.assert_called_once_with('https://tokendance.space/auth?x=1')

    def test_studio_ui_has_two_step_create(self):
        ui = (ROOT / 'client/studio/team.js').read_text(encoding='utf-8')
        self.assertIn('name="kind"', ui)
        self.assertIn('用自己的 TokenPay 支付 AI 费用', ui)
        self.assertIn('TeamAgent 不经手资金', ui)
        src = (ROOT / 'client/agent_studio.py').read_text(encoding='utf-8')
        self.assertIn("'kind': kind", src)


if __name__ == '__main__':
    unittest.main()
