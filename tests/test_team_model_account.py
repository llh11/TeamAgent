"""第 03 步：建团队即连接 TokenDance。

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
import platform_admin  # noqa: E402
import store  # noqa: E402
import tokendance  # noqa: E402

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
        self.relay_seen = []

        def transport(req):
            self.relay_seen.append(req.url.path)
            if req.url.host == 'hub.test':
                r = self.hub.post(req.url.path, json=json.loads(req.content or b'{}'), headers={'X-Relay-Secret': SECRET})
                return httpx.Response(r.status_code, json=r.get_json())
            return httpx.Response(200, json={'model': 'glm-5', 'usage': {'prompt_tokens': 3, 'completion_tokens': 1}, 'choices': []})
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
        self.assertEqual(r.get_json()['model_account'], 'pending')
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

    def _switch(self, on):
        with store.team_scope('legacy'):
            store.set_cfg('platform_allow_unconnected', bool(on))
        model_account.sync_switch(on)

    def _authorize(self, **body):
        r = self.hub.post('/api/tokendance/authorize', headers=self.hdr, json=body)
        self.assertEqual(r.status_code, 200, r.get_json())
        q = {k: v[0] for k, v in parse_qs(urlsplit(r.get_json()['url']).query).items()}
        return urlsplit(q['callback_url']).path

    def _relay_chat(self, team_rk):
        return self.relay_client.post('/v1/chat/completions', json={'model': 'glm-5', 'messages': [{'role': 'user', 'content': 'hi'}]},
                                      headers={'Authorization': 'Bearer ' + team_rk})

    def _rk(self, role='admin'):
        with store.team_scope(self.team):
            return store.row('SELECT relay_key FROM members WHERE role=? ORDER BY id LIMIT 1', (role,))['relay_key']

    def _platform_upstream(self):
        Path(self.relay.UPF).write_text(json.dumps({'upstream_url': 'https://platform.example/v1', 'upstream_key': 'pk',
                                                    'models': ['glm-5'], 'default_model': 'glm-5'}), encoding='utf-8')

    # --- 验收：新团队完成授权后直接进入工作台，Relay 中该团队的上游为 TokenDance ---
    def test_new_team_connects_through_onboarding_and_relay_uses_tokendance(self):
        path = self._authorize(limit=30, quota_period='month', return_to='onboarding')
        r = self.hub.get(path + '?code=good-code')
        self.assertEqual(r.status_code, 302)
        loc = r.headers['Location']
        self.assertIn('tokendance=connected', loc)
        self.assertIn('return_to=onboarding', loc)
        self.assertTrue(loc.endswith('#team-setup'))
        self.assertTrue(FakeTokenDance.exchanged[0]['code_verifier'])
        cfg = self.relay_client.get('/admin/team-config?team=' + self.team, headers={'X-Relay-Admin-Secret': ADMIN_SECRET}).json()
        self.assertEqual((cfg['upstream_url'], cfg['provider'], cfg['key_tail']), (tokendance.GATEWAY, 'tokendance', TD_KEY[-4:]))
        st = self.hub.get('/api/model-account', headers=self.hdr).get_json()
        self.assertEqual((st['state'], st['connected'], st['blocked'], st['banner']), ('connected', True, False, ''))
        with store.team_scope(self.team):
            self.assertNotIn(TD_KEY, json.dumps(store.rows('SELECT * FROM config'), ensure_ascii=False), 'Key 不落在 Hub')
        self.assertEqual(self._relay_chat(self._rk()).status_code, 200, '连接后成员可以通过 TokenDance 调用模型')

    def test_settings_connect_still_returns_to_settings(self):
        r = self.hub.get(self._authorize() + '?code=good-code')
        self.assertTrue(r.headers['Location'].endswith('#team-settings/model'))
        self.assertNotIn('return_to', r.headers['Location'])

    # --- 验收：取消授权后回到第二步，可以重试 ---
    def test_cancel_returns_to_step_two_and_retry_works(self):
        r = self.hub.get(self._authorize(return_to='onboarding') + '?error=access_denied')
        self.assertIn('tokendance=denied', r.headers['Location'])
        self.assertIn('return_to=onboarding', r.headers['Location'])
        bad = self.hub.get(self._authorize(return_to='onboarding') + '?code=bad')
        self.assertIn('tokendance=failed', bad.headers['Location'])
        self.assertTrue(self.hub.get('/api/model-account', headers=self.hdr).get_json()['blocked'])
        ok = self.hub.get(self._authorize(return_to='onboarding') + '?code=good-code')
        self.assertIn('tokendance=connected', ok.headers['Location'])
        self.assertFalse(self.hub.get('/api/model-account', headers=self.hdr).get_json()['blocked'])

    def test_studio_return_shows_go_back_page(self):
        r = self.hub.get(self._authorize(return_to='studio') + '?code=good-code')
        self.assertEqual(r.status_code, 200)
        self.assertIn('桌面端', r.get_data(as_text=True))
        self.assertEqual(self.hub.post('/api/tokendance/authorize', headers=self.hdr, json={'return_to': 'elsewhere'}).status_code, 400)

    # --- 验收：未连接的团队调用 AI 规划被服务端拒绝；建任务仍然可用；Hub 与 Relay 两侧都拒绝 ---
    def test_unconnected_team_refuses_model_work_on_both_sides(self):
        plan = self.hub.post('/api/admin/plan', headers=self.hdr, json={'goal': '做一个小工具', 'request_id': '0' * 8 + '-0000-0000-0000-' + '0' * 12})
        self.assertEqual(plan.status_code, 403)
        self.assertEqual(plan.get_json()['error'], model_account.MESSAGE)
        self.assertEqual(plan.get_json()['reason_code'], 'model_account_missing')
        self.assertIn('connect_url', plan.get_json())
        ask = self.hub.post('/api/chat', headers=self.hdr, json={'text': '帮我拆一下任务', 'ask_ai': True})
        self.assertEqual(ask.status_code, 403)
        self.assertEqual(self.hub.post('/api/chat', headers=self.hdr, json={'text': '大家好'}).status_code, 200)
        task = self.hub.post('/api/tasks', headers=self.hdr, json={'title': '手工任务', 'detail': '不需要模型', 'accept': '页面能打开'})
        self.assertIn(task.status_code, (200, 201), task.get_json())
        with store.team_scope(self.team), self.assertRaises(model_account.ModelAccountMissing):
            import llm
            llm.chat([{'role': 'user', 'content': 'hi'}])
        # Hub 侧：Relay 来做额度校验时同样拒绝
        auth = self.hub.post('/internal/authorize', headers={'X-Relay-Secret': SECRET},
                             json={'relay_key': self._rk(), 'team': self.team, 'model': 'glm-5'})
        self.assertEqual((auth.status_code, auth.get_json()['error']), (403, model_account.MESSAGE))
        # Relay 侧：没有上游的团队直接返回同样的提示，不再去 Hub 校验
        self._platform_upstream()
        self.relay_seen.clear()
        r = self._relay_chat(self._rk())
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()['error']['message'], model_account.MESSAGE)
        self.assertNotIn('/internal/authorize', self.relay_seen)

    # --- 验收：普通成员看不到连接按钮，直接调用 authorize 返回 403；邀请加入不经过连接步骤 ---
    def test_invited_member_skips_setup_and_cannot_authorize(self):
        invite = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': '队员'}).get_json()
        member = self._account('member3', '队员')
        joined = member.post('/api/accounts/join', json={'code': invite['code']}).get_json()
        self.assertTrue(joined['ok'])
        self.assertNotIn('model_account', joined, '邀请加入的成员不进入连接步骤')
        mhdr = {'Authorization': 'Bearer ' + joined['token']}
        st = self.hub.get('/api/model-account', headers=mhdr).get_json()
        self.assertEqual((st['can_connect'], st['banner'], st['message']), (False, 'wait', model_account.MEMBER_WAIT))
        self.assertEqual(self.hub.post('/api/tokendance/authorize', headers=mhdr, json={}).status_code, 403)
        self.assertEqual(self.hub.post('/api/model-account/platform-trial', headers=mhdr, json={}).status_code, 403)
        owner = self.hub.get('/api/model-account', headers=self.hdr).get_json()
        self.assertEqual((owner['can_connect'], owner['banner']), (True, 'connect'))

    # --- 验收：兜底开关关闭时看不到试用入口，直接请求也被拒绝；开启后可以使用 ---
    def test_platform_trial_needs_site_switch(self):
        st = self.hub.get('/api/model-account', headers=self.hdr).get_json()
        self.assertFalse(st['trial_available'])
        r = self.hub.post('/api/model-account/platform-trial', headers=self.hdr, json={})
        self.assertEqual((r.status_code, r.get_json()['reason_code']), (403, 'platform_trial_closed'))
        self._switch(True)
        self.assertTrue(self.hub.get('/api/model-account', headers=self.hdr).get_json()['trial_available'])
        self.assertEqual(self.hub.post('/api/model-account/platform-trial', headers=self.hdr, json={}).status_code, 200)
        self._platform_upstream()
        self.assertEqual(self._relay_chat(self._rk()).status_code, 200, '开关开启时试用团队可以用平台模型')
        self._switch(False)
        self.assertEqual(self._relay_chat(self._rk()).status_code, 403, '开关关闭后试用团队按未连接处理')
        self.assertTrue(self.hub.get('/api/model-account', headers=self.hdr).get_json()['blocked'])

    def test_switching_back_to_platform_needs_site_switch(self):
        self.hub.get(self._authorize() + '?code=good-code')
        r = self.hub.post('/api/admin/settings', headers=self.hdr, json={'clear_upstream': True}).get_json()
        self.assertIn('网站暂未开放平台模型', r.get('relay_error') or '')
        with store.team_scope(self.team):
            self.assertTrue(store.conf()['own_upstream'])

    # --- 验收：存量平台模型团队在宽限期内可以调用，过期后被拒绝；迁移重复执行不出错 ---
    def test_existing_platform_team_gets_grace_period_and_migration_repeats(self):
        with store.team_scope(self.team):
            for k in ('model_account', 'model_account_grace_until', 'model_account_synced'):
                store.run('DELETE FROM config WHERE key=?', (k,))
        now = time.time()
        first = model_account.migrate_all(now)
        second = model_account.migrate_all(now + 3600)
        self.assertEqual((first[self.team], second[self.team]), ('legacy', 'legacy'))
        with store.team_scope(self.team):
            cfg = store.conf()
            self.assertAlmostEqual(cfg['model_account_grace_until'], now + 14 * 86400, delta=1, msg='重复迁移不延长宽限期')
            self.assertFalse(model_account.blocked(now=now + 13 * 86400))
            self.assertTrue(model_account.blocked(now=now + 15 * 86400))
        st = self.hub.get('/api/model-account', headers=self.hdr).get_json()
        self.assertEqual((st['banner'], st['blocked']), ('grace', False), '宽限期内只显示提示条，不拒绝调用')
        self._platform_upstream()
        self.assertEqual(self._relay_chat(self._rk()).status_code, 200)
        access = json.loads(Path(self.relay.ACCESSF).read_text(encoding='utf-8'))
        self.assertEqual(access['teams'][self.team]['state'], 'legacy')
        with patch.object(self.relay.time, 'time', return_value=now + 15 * 86400):
            self.assertEqual(self._relay_chat(self._rk()).status_code, 403, 'Relay 侧到期后同样拒绝')
        self._switch(True)
        with store.team_scope(self.team):
            self.assertFalse(model_account.blocked(now=now + 15 * 86400), '开关开启时老团队不受宽限期限制')

    def test_migration_marks_own_upstream_team_connected_and_resyncs_relay(self):
        with store.team_scope(self.team):
            store.run("DELETE FROM config WHERE key='model_account'")
            store.set_cfg('own_upstream', True)
        self.assertEqual(model_account.migrate_all()[self.team], 'connected')
        with store.team_scope(self.team):
            store.set_cfg('model_account_synced', False)
        model_account.migrate_all()
        with store.team_scope(self.team):
            self.assertTrue(store.conf()['model_account_synced'])

    # --- 验收：定时对账同一天只执行一次；可以关闭 ---
    def test_daily_reconcile_runs_once_per_day_even_with_parallel_workers(self):
        self.hub.get(self._authorize() + '?code=good-code')
        calls = []
        day1 = time.mktime((2026, 12, 6, 10, 0, 0, 0, 0, -1))
        with patch.object(tokendance, 'reconcile', side_effect=lambda: calls.append(1) or (0, 0.0)):
            results = []

            def worker():
                with store.team_scope(self.team):
                    results.append(model_account.daily_reconcile(day1))
            threads = [threading.Thread(target=worker) for _ in range(4)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            self.assertEqual((sorted(results), len(calls)), ([False, False, False, True], 1))
            with store.team_scope(self.team):
                self.assertFalse(model_account.daily_reconcile(day1 + 3600))
                self.assertTrue(model_account.daily_reconcile(day1 + 86400))
            self.assertEqual(len(calls), 2)
            self.hub.post('/api/model-account/settings', headers=self.hdr, json={'auto_reconcile': False})
            with store.team_scope(self.team):
                self.assertFalse(model_account.daily_reconcile(day1 + 2 * 86400))
        self.assertEqual(len(calls), 2)

    def test_daily_reconcile_failure_only_records_event(self):
        self.hub.get(self._authorize() + '?code=good-code')
        with patch.object(tokendance, 'reconcile', side_effect=RuntimeError('TokenDance 调用记录读取失败')), store.team_scope(self.team):
            self.assertTrue(model_account.daily_reconcile())
            self.assertTrue(store.row("SELECT id FROM events WHERE msg LIKE '自动对账未完成%'"))

    def test_platform_policy_switch_is_admin_setting_and_syncs_relay(self):
        self.assertFalse(platform_admin.policy()['allow_unconnected'], '默认关闭')
        self._switch(True)
        self.assertTrue(json.loads(Path(self.relay.ACCESSF).read_text(encoding='utf-8'))['platform_trial'])
        self.assertEqual(self.hub.post('/api/platform/policy', headers=self.hdr, json={'allow_unconnected': True}).status_code // 100, 4,
                         '团队管理员不能改网站开关')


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
        self.assertIn('连接团队的模型账户（TokenDance）', ui)
        self.assertIn('TeamAgent 不经手资金', ui)
        src = (ROOT / 'client/agent_studio.py').read_text(encoding='utf-8')
        self.assertIn("'kind': kind", src)


if __name__ == '__main__':
    unittest.main()
