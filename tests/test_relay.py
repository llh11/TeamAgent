import asyncio
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx


class RelayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ['CLOUDPIVOT_STORAGE'] = self.tmp.name
        real_open = open

        def boot_open(path, *args, **kwargs):
            if str(path).endswith('relay.json'):
                return io.StringIO('{"hub_url":"http://hub.test","relay_secret":"secret","admin_secret":"admin-secret-test"}')
            return real_open(path, *args, **kwargs)

        spec = importlib.util.spec_from_file_location('relay_under_test', Path(__file__).resolve().parents[1] / 'relay/main.py')
        self.relay = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {'RELAY_HUB_URL': 'http://hub.test', 'RELAY_SECRET': 'secret', 'RELAY_ADMIN_SECRET': 'admin-secret-test', 'RELAY_STRICT_BOOT': '0'}), \
                patch('builtins.open', side_effect=boot_open):
            spec.loader.exec_module(self.relay)
        await self.relay.http.aclose()
        self.reports, self.fail_report, self.stream_usage = [], False, True
        Path(self.relay.UPF).write_text(json.dumps(dict(upstream_url='http://upstream.test/v1', upstream_key='secret', models=['m'], default_model='m')))

        def transport(req):
            if req.url.path == '/internal/payer':
                return httpx.Response(200,json=dict(ok=True,funding='team',account=None))
            if req.url.path == '/internal/authorize':
                return httpx.Response(200,json=dict(ok=True,member_id=1,model='m',started_ts=1792944000,
                    price_snapshot=dict(input=2,output=4,cache_read=1,cache_write=3,enabled=True,cny_per_unit=1)))
            if req.url.path == '/internal/usage':
                if self.fail_report:raise httpx.ConnectError('temporary network error')
                self.reports.append(json.loads(req.content));return httpx.Response(200,json=dict(ok=True))
            if json.loads(req.content).get('stream'):
                events = ['data: '+json.dumps(dict(choices=[dict(delta=dict(content='ok'))]))+'\n\n']
                if self.stream_usage:
                    events.append('data: '+json.dumps(dict(usage=dict(prompt_tokens=100,completion_tokens=10,prompt_tokens_details=dict(cached_tokens=40))))+'\n\n')
                events.append('data: [DONE]\n\n')
                return httpx.Response(200,content=''.join(events),headers={'content-type':'text/event-stream'})
            return httpx.Response(200,json=dict(model='m',usage=dict(prompt_tokens=100,completion_tokens=10,prompt_tokens_details=dict(cached_tokens=40)),choices=[]))

        self.relay.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.relay.app),base_url='http://relay.test')

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.relay.http.aclose()
        self.tmp.cleanup()

    async def test_nonstream_preserves_raw_cache_usage_and_price_snapshot(self):
        r=await self.client.post('/v1/chat/completions',json=dict(model='m',messages=[]),headers={'Authorization':'Bearer rk_test'})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.reports[0]['usage']['prompt_tokens_details']['cached_tokens'],40)
        self.assertEqual(self.reports[0]['price_snapshot']['cache_read'],1)

    async def test_stream_usage_and_missing_usage_are_distinct(self):
        for usage in (True,False):
            self.stream_usage=usage
            r=await self.client.post('/v1/chat/completions',json=dict(model='m',messages=[],stream=True),headers={'Authorization':'Bearer rk_test'})
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.headers['X-TeamAgent-Model'], 'm')
            self.assertEqual(r.headers['X-TeamAgent-Model-Source'], 'team')
            self.assertIn('[DONE]',r.text)
            self.assertEqual(self.reports[-1]['usage'] is not None,usage)

    async def test_outbox_survives_failure_and_replays_same_request(self):
        self.fail_report=True
        r=await self.client.post('/v1/chat/completions',json=dict(model='m',messages=[]),headers={'Authorization':'Bearer rk_test'})
        self.assertEqual(r.status_code,200)
        with self.relay.pending_db() as db:
            rid,payload=db.execute('SELECT id,payload FROM pending').fetchone()
        self.fail_report=False
        await self.relay.deliver(rid,json.loads(payload))
        self.assertEqual(self.reports[0]['request_id'],rid)
        with self.relay.pending_db() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM pending').fetchone()[0],0)

    async def test_team_key_uses_team_upstream_and_reports_team(self):
        team='a'*32
        seen=[]
        inner=self.relay.http._transport.handler
        def spy(req):
            seen.append((str(req.url),req.headers.get('authorization'),json.loads(req.content) if req.content else None))
            return inner(req)
        self.relay.http=httpx.AsyncClient(transport=httpx.MockTransport(spy))
        h={'X-Relay-Admin-Secret':'admin-secret-test'}
        self.assertEqual((await self.client.post('/admin/team-config',json=dict(team=team,upstream_url='http://mine.test/v1'),headers=h)).status_code,400)
        self.assertEqual((await self.client.post('/admin/team-config',json=dict(team=team,upstream_url='http://mine.test/v1',upstream_key='sk-mine',models=['m']),headers=h)).status_code,200)
        self.assertEqual((await self.client.post('/admin/team-config',json=dict(team=team,upstream_url='x',upstream_key='y'))).status_code,403)
        info=(await self.client.get('/admin/team-config?team='+team,headers=h)).json()
        self.assertEqual((info['has_key'],info['key_tail']),(True,'mine'))
        r=await self.client.post('/v1/chat/completions',json=dict(model='m',messages=[]),headers={'Authorization':f'Bearer rk_{team}_'+'b'*32})
        self.assertEqual(r.status_code,200)
        auth=next(x for x in seen if x[0].endswith('/internal/authorize'))
        self.assertEqual((auth[2]['team'],auth[2]['own_upstream']),(team,True))
        up=next(x for x in seen if 'chat/completions' in x[0])
        self.assertEqual((up[0],up[1]),('http://mine.test/v1/chat/completions','Bearer sk-mine'))   # 团队自带上游
        self.assertEqual((self.reports[-1]['team'],self.reports[-1]['own']),(team,True))
        # 其他团队与旧密钥仍用平台上游
        seen.clear()
        await self.client.post('/v1/chat/completions',json=dict(model='m',messages=[]),headers={'Authorization':'Bearer rk_test'})
        self.assertEqual(next(x for x in seen if 'chat/completions' in x[0])[0],'http://upstream.test/v1/chat/completions')
        self.assertFalse(self.reports[-1]['own'])


    async def test_policy_rejects_disallowed_model_without_substitution(self):
        team='c'*32
        h={'X-Relay-Admin-Secret':'admin-secret-test'}
        key={'Authorization':f'Bearer rk_{team}_'+'b'*32}
        self.assertEqual((await self.client.post('/admin/team-policy',json=dict(team=team,allowed=['m2']))).status_code,403)
        self.assertEqual((await self.client.post('/admin/team-policy',json=dict(team=team,allowed=['m2']),headers=h)).status_code,200)
        r=await self.client.post('/v1/chat/completions',json=dict(model='m',messages=[]),headers=key)
        self.assertEqual(r.status_code,403)
        self.assertIn('本团队仅允许使用：m2',r.json()['error']['message'])   # 直接拒绝，不替换成别的模型
        self.assertEqual(self.reports,[])
        self.assertEqual((await self.client.get('/v1/models',headers=key)).json()['data'],[])   # 只列出允许的模型
        other=await self.client.post('/v1/chat/completions',json=dict(model='m',messages=[]),headers={'Authorization':f'Bearer rk_{"d"*32}_'+'b'*32})
        self.assertEqual(other.status_code,200)   # 其他团队不受影响
        self.assertEqual((await self.client.post('/admin/team-policy',json=dict(team=team,allowed=[]),headers=h)).status_code,200)
        self.assertEqual((await self.client.post('/v1/chat/completions',json=dict(model='m',messages=[]),headers=key)).status_code,200)

if __name__=='__main__':unittest.main()
