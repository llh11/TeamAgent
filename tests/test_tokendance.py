"""TokenDance 接入：PKCE 授权、回调换 Key、余额与充值、恢复提示、按实际扣费对账。"""
import asyncio
import base64
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin
import app
import store
import tokendance


class PkceAndMatchTests(unittest.TestCase):
    def test_pkce_pair_matches_s256(self):
        verifier, challenge = tokendance.new_pkce()
        self.assertTrue(43 <= len(verifier) <= 128)
        self.assertRegex(verifier, r'^[A-Za-z0-9\-._~]+$')
        digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        self.assertEqual(challenge, digest)

    def test_match_usage_is_one_to_one_by_tokens_and_time(self):
        rows = [dict(id=1, ts=1000.0, in_tok=100, out_tok=10), dict(id=2, ts=1005.0, in_tok=100, out_tok=10),
                dict(id=3, ts=5000.0, in_tok=7, out_tok=7)]
        items = [dict(id='a', created_ts=1001, input_tokens=100, output_tokens=10, cost=1),
                 dict(id='b', created_ts=1006, input_tokens=100, output_tokens=10, cost=2),
                 dict(id='c', created_ts=9000, input_tokens=7, output_tokens=7, cost=3)]
        pairs = dict((rid, it['id']) for rid, it in tokendance.match_usage(rows, items))
        self.assertEqual(pairs, {1: 'a', 2: 'b'})

    def test_pick_default_prefers_current_then_known_models(self):
        self.assertEqual(tokendance.pick_default(['x', 'glm-5'], 'x'), 'x')
        self.assertEqual(tokendance.pick_default(['x', 'glm-5'], 'deepseek-chat'), 'glm-5')
        self.assertEqual(tokendance.pick_default([], 'deepseek-chat'), 'deepseek-chat')


class HubFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, value in [('STORAGE', self.tmp.name), ('DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                            ('_ready', False), ('_tenant_ready', set())]:
            p = patch.object(store, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        r = self.c.post('/api/accounts/register', json=dict(agree=True, username='owner1', name='负责人', password='test-password-long'))
        self.assertEqual(r.status_code, 200, r.json)
        r = self.c.post('/api/accounts/teams', json=dict(name='演示团队'))
        self.assertEqual(r.status_code, 200, r.json)
        self.team, self.hdr = r.json['team_id'], {'Authorization': 'Bearer ' + r.json['token']}
        self.relay_calls, self.exchanged = [], []
        self.relay_state = {}

        def relay(path, body=None):
            self.relay_calls.append((path, body))
            if path == '/admin/team-config' and body:
                self.relay_state.update({k: v for k, v in body.items() if k != 'team'})
                return {'ok': True}
            if path.startswith('/admin/team-tokendance/usage'):
                return {'connected': True, 'items': self.td_items}
            if path.startswith('/admin/team-tokendance'):
                return {'connected': True, 'key_tail': 'abcd', 'balance': 12.5, 'used': 3.0}
            return {}
        for target, attr, fn in [(admin, 'relay_call', relay),
                                 (tokendance, '_post_json', lambda url, body, timeout=20: self.exchanged.append((url, body)) or {'key': 'td-secret-key-abcd'}),
                                 (tokendance, '_get_json', lambda url, timeout=20: {'data': [
                                     {'id': 'glm-5', 'supported_protocols': ['openai:chat-completions']},
                                     {'id': 'kling-4.0', 'supported_protocols': ['kling:video']}]})]:
            p = patch.object(target, attr, fn)
            p.start()
            self.addCleanup(p.stop)
        self.td_items = []

    def authorize(self, **body):
        r = self.c.post('/api/tokendance/authorize', headers=self.hdr, json=body)
        self.assertEqual(r.status_code, 200, r.json)
        q = parse_qs(urlsplit(r.json['url']).query)
        return r.json['url'], {k: v[0] for k, v in q.items()}

    def test_authorize_builds_pkce_link_without_leaking_verifier(self):
        url, q = self.authorize(limit=20, quota_period='week')
        self.assertTrue(url.startswith('https://tokendance.space/auth?'))
        self.assertEqual((q['code_challenge_method'], q['limit'], q['quota_period']), ('S256', '20.00', 'week'))
        self.assertEqual(q['app_url'], 'https://www.teamagents.top')
        self.assertRegex(q['callback_url'], r'/api/tokendance/callback/%s/[a-f0-9]{32}$' % self.team)
        with store.team_scope(self.team):
            pending = store.read_project_setting(tokendance.PENDING_KEY)
        self.assertNotIn(pending['verifier'], url)
        self.assertNotIn(q['callback_url'].rsplit('/', 1)[1], json.dumps(pending), '回调 nonce 只保存哈希')

    def test_invalid_limit_is_rejected(self):
        r = self.c.post('/api/tokendance/authorize', headers=self.hdr, json={'limit': 0})
        self.assertEqual(r.status_code, 400)

    def test_callback_exchanges_key_and_switches_team_to_tokendance_once(self):
        _, q = self.authorize()
        path = urlsplit(q['callback_url']).path
        r = self.c.get(path + '?code=abc123')
        self.assertEqual(r.status_code, 302)
        self.assertIn('tokendance=connected', r.headers['Location'])
        url, body = self.exchanged[0]
        self.assertEqual(url, tokendance.EXCHANGE_URL)
        self.assertEqual(body['code'], 'abc123')
        digest = base64.urlsafe_b64encode(hashlib.sha256(body['code_verifier'].encode()).digest()).rstrip(b'=').decode()
        self.assertEqual(digest, q['code_challenge'])
        self.assertEqual(self.relay_state['upstream_url'], tokendance.GATEWAY)
        self.assertEqual((self.relay_state['upstream_key'], self.relay_state['provider']), ('td-secret-key-abcd', 'tokendance'))
        self.assertEqual(self.relay_state['models'], ['glm-5'])
        with store.team_scope(self.team):
            cfg = store.conf()
            self.assertTrue(cfg['own_upstream'])
            self.assertEqual(cfg['default_model'], 'glm-5')
            self.assertNotIn('td-secret-key-abcd', json.dumps(store.rows('SELECT * FROM config'), ensure_ascii=False), 'Key 不落在 Hub')
        self.assertEqual(self.c.get(path + '?code=abc123').status_code, 404, '同一个回调只能使用一次')

    def test_denied_and_expired_callbacks_do_not_connect(self):
        _, q = self.authorize()
        r = self.c.get(urlsplit(q['callback_url']).path + '?error=access_denied')
        self.assertIn('tokendance=denied', r.headers['Location'])
        _, q = self.authorize()
        with store.team_scope(self.team):
            pending = store.read_project_setting(tokendance.PENDING_KEY)
            pending['expires'] = time.time() - 1
            store.set_cfg(tokendance.PENDING_KEY, pending)
        r = self.c.get(urlsplit(q['callback_url']).path + '?code=abc')
        self.assertIn('tokendance=expired', r.headers['Location'])
        self.assertEqual(self.exchanged, [])
        self.assertNotIn('provider', self.relay_state)

    def test_member_cannot_authorize_and_status_reports_balance(self):
        token = f'tm_{self.team}_' + 'c' * 32
        with store.team_scope(self.team):
            store.run("INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES('队员','member',?,'rk_x',0,?)", (token, time.time()))
        self.assertEqual(self.c.post('/api/tokendance/authorize', headers={'Authorization': 'Bearer ' + token}, json={}).status_code, 403)
        r = self.c.get('/api/tokendance/status', headers=self.hdr).json
        self.assertTrue(r['connected'])
        self.assertEqual(r['balance'], 12.5)

    def test_reconcile_fills_unpriced_rows_with_actual_tokendance_cost(self):
        with store.team_scope(self.team):
            mid = store.row("SELECT id FROM members WHERE role='admin'")['id']
            now = time.time()
            ids = [store.run("INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path,billing_status,upstream) VALUES(?,?,?,?,?,0,'chat',?,?)",
                             (now - 60, mid, 'glm-5', 1000, 50, status, up)) for status, up in
                   (('unpriced', 'own'), ('actual', 'own'), ('unpriced', 'platform'))]
        created = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now - 58))
        self.td_items = [dict(id='r1', created_at=created, input_tokens=1000, output_tokens=50, cost=12345, trace_id='t1', is_success=True)]
        r = self.c.post('/api/budget/reconcile', headers=self.hdr, json={}).json
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['tokendance_settled'], 1)
        with store.team_scope(self.team):
            rows = {x['id']: x for x in store.rows('SELECT id,cost,billing_status FROM usage')}
            self.assertEqual((rows[ids[0]]['billing_status'], round(rows[ids[0]]['cost'], 6)), ('tokendance', 0.012345))
            self.assertEqual(rows[ids[1]]['billing_status'], 'actual', '已按价格表结算的账目不改写')
            self.assertEqual(rows[ids[2]]['billing_status'], 'unpriced', '平台模型的账目不参与 TokenDance 对账')
            self.assertAlmostEqual(store.row('SELECT spent_cny FROM members WHERE id=?', (mid,))['spent_cny'], 0.012345, places=6)


class RelayTokendanceTests(unittest.IsolatedAsyncioTestCase):
    TEAM = 'a' * 32

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ['CLOUDPIVOT_STORAGE'] = self.tmp.name
        real_open = open

        def boot_open(path, *args, **kwargs):
            if str(path).endswith('relay.json'):
                return io.StringIO('{"hub_url":"http://hub.test","relay_secret":"secret","admin_secret":"admin-secret-test"}')
            return real_open(path, *args, **kwargs)

        spec = importlib.util.spec_from_file_location('relay_td_under_test', ROOT / 'relay/main.py')
        self.relay = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {'RELAY_HUB_URL': 'http://hub.test', 'RELAY_SECRET': 'secret', 'RELAY_ADMIN_SECRET': 'admin-secret-test', 'RELAY_STRICT_BOOT': '0'}), \
                patch('builtins.open', side_effect=boot_open):
            spec.loader.exec_module(self.relay)
        await self.relay.http.aclose()
        Path(self.relay.TEAMF).write_text(json.dumps({self.TEAM: dict(
            upstream_url='https://tokendance.space/gateway/v1', upstream_key='td-key-9999', models=['glm-5'], default_model='glm-5',
            provider='tokendance', key_name='TeamAgent·演示', limit=20, quota_period='month')}), encoding='utf-8')
        self.seen, self.upstream_status, self.recovery = [], 200, ''

        def transport(req):
            self.seen.append(req)
            if req.url.path == '/internal/authorize':
                return httpx.Response(200, json=dict(ok=True, member_id=1, model='glm-5', started_ts=1792944000, price_snapshot=None))
            if req.url.path in ('/internal/usage', '/internal/release'):
                return httpx.Response(200, json=dict(ok=True))
            if req.url.path.endswith('/user/balance'):
                return httpx.Response(200, json={'balance': {'credits': 58000000, 'credits_used': 8000000, 'balance': 50000000}})
            if req.url.path.endswith('/usage'):
                return httpx.Response(200, json={'items': [
                    dict(id='1', key_name='TeamAgent·演示', input_tokens=10, output_tokens=2, cost=100, created_at='2026-12-05T00:00:00Z'),
                    dict(id='2', key_name='别的应用', input_tokens=10, output_tokens=2, cost=100, created_at='2026-12-05T00:00:00Z')]})
            if req.url.path.endswith('/payment/sessions'):
                return httpx.Response(201, json={'session': {'id': 's1', 'amount': 20, 'payment_url': 'https://pay.example/s1'}})
            if self.upstream_status != 200:
                return httpx.Response(self.upstream_status, json={'error': {'message': 'x'}},
                                      headers={'TokenDance-Recovery-Action': self.recovery})
            return httpx.Response(200, json=dict(model='glm-5', usage=dict(prompt_tokens=10, completion_tokens=2), choices=[]))

        self.relay.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.relay.app), base_url='http://relay.test')
        self.rk = f'rk_{self.TEAM}_' + 'b' * 32

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.relay.http.aclose()
        self.tmp.cleanup()

    async def test_chat_sends_app_attribution_header(self):
        r = await self.client.post('/v1/chat/completions', json=dict(model='glm-5', messages=[]), headers={'Authorization': 'Bearer ' + self.rk})
        self.assertEqual(r.status_code, 200)
        up = [q for q in self.seen if q.url.host == 'tokendance.space'][0]
        self.assertEqual(up.headers['X-App-URL'], 'https://www.teamagents.top')
        self.assertEqual(up.headers['Authorization'], 'Bearer td-key-9999')

    async def test_recovery_action_becomes_member_readable_error(self):
        self.upstream_status, self.recovery = 402, 'top_up_balance'
        r = await self.client.post('/v1/chat/completions', json=dict(model='glm-5', messages=[]), headers={'Authorization': 'Bearer ' + self.rk})
        self.assertEqual(r.status_code, 402)
        self.assertEqual(r.headers['X-TeamAgent-Recovery'], 'top_up_balance')
        self.assertIn('充值', r.json()['error']['message'])

    async def test_status_usage_and_topup_require_relay_secret(self):
        adm = {'X-Relay-Admin-Secret': 'admin-secret-test'}
        self.assertEqual((await self.client.get('/admin/team-tokendance?team=' + self.TEAM)).status_code, 403)
        s = (await self.client.get('/admin/team-tokendance?team=' + self.TEAM, headers=adm)).json()
        self.assertEqual((s['connected'], s['balance'], s['used'], s['key_tail']), (True, 50.0, 8.0, '9999'))
        self.assertNotIn('td-key-9999', json.dumps(s))
        u = (await self.client.get('/admin/team-tokendance/usage?team=' + self.TEAM, headers=adm)).json()
        self.assertEqual([x['id'] for x in u['items']], ['1'], '只保留本团队授权 Key 的记录')
        t = (await self.client.post('/admin/team-tokendance/topup', json={'team': self.TEAM, 'amount': 20}, headers=adm)).json()
        self.assertEqual(t['payment_url'], 'https://pay.example/s1')
        bad = await self.client.post('/admin/team-tokendance/topup', json={'team': self.TEAM, 'amount': 0}, headers=adm)
        self.assertEqual(bad.status_code, 400)

    async def test_switching_to_other_upstream_drops_tokendance_metadata(self):
        with patch.object(self.relay, 'check_upstream_url', lambda u: u):
            r = await self.client.post('/admin/team-config', headers={'X-Relay-Admin-Secret': 'admin-secret-test'},
                                       json={'team': self.TEAM, 'upstream_url': 'https://other.example/v1', 'upstream_key': 'k2'})
        self.assertEqual(r.status_code, 200)
        cur = json.loads(Path(self.relay.TEAMF).read_text(encoding='utf-8'))[self.TEAM]
        self.assertNotIn('provider', cur)
        self.assertEqual(cur['upstream_key'], 'k2')


if __name__ == '__main__':
    unittest.main()
