"""TokenDance 公共部分与中转侧：PKCE、对账匹配、应用归因、恢复提示。个人授权流程见 test_wallet.py。"""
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
import unittest
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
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
            if req.url.path == '/internal/payer':
                return httpx.Response(200, json=dict(ok=True, funding='team', account=None))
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

        p = patch.object(self.relay, 'check_upstream_url', lambda u: u)   # 上游是模拟的；本机代理会把域名解析到回环地址
        p.start(); self.addCleanup(p.stop)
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
        self.assertEqual(up.headers['X-App-URL'], self.relay.APP_URL)
        self.assertEqual(up.headers['Authorization'], 'Bearer td-key-9999')

    def test_app_url_is_the_assigned_one_on_both_sides(self):
        self.assertEqual(self.relay.APP_URL, 'https://www.teamagents.top/')
        self.assertEqual(tokendance.APP_URL, self.relay.APP_URL)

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
