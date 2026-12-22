"""第 15 步：飞书、钉钉、企业微信群机器人。

全部用本地假 Webhook 服务器：三种机器人的请求格式与签名通过校验；重试、停用、限流；
接口返回和日志里没有完整的 Webhook 地址或密钥；内网与非官方域名被拒绝；链接需要登录且能定位到原来的提醒；
普通成员不能添加或查看机器人。
"""
import base64
import hashlib
import hmac
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import channels  # noqa: E402
import member_mcp  # noqa: E402
import netguard  # noqa: E402
import proactive  # noqa: E402
import store  # noqa: E402

SECRET = 'SECtest-bot-secret-9a8b'
HOOKS = {'feishu': 'https://open.feishu.cn/open-apis/bot/v2/hook/0f1e2d3c-feishu-token-7788',
         'dingtalk': 'https://oapi.dingtalk.com/robot/send?access_token=dingtalktoken778899',
         'wecom': 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=wecom-key-445566'}


class FakeWebhook(BaseHTTPRequestHandler):
    """按三家官方文档校验签名与消息格式；fail 次数大于 0 时返回 500。"""
    received, fail = [], [0]

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        url = urlsplit(self.path)
        q = parse_qs(url.query)
        problem = self.check(url.path, q, body)
        FakeWebhook.received.append({'path': url.path, 'query': q, 'body': body, 'problem': problem})
        if FakeWebhook.fail[0] > 0:
            FakeWebhook.fail[0] -= 1
            self.send_response(500); self.end_headers(); return
        ok = {'code': 0} if url.path.startswith('/open-apis') else {'errcode': 0}
        raw = json.dumps(ok if not problem else {'code': 19021, 'errcode': 310000, 'msg': problem}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(raw)

    @staticmethod
    def check(path, q, body):
        if path.startswith('/open-apis/bot/v2/hook/'):
            key = f"{body['timestamp']}\n{SECRET}".encode()
            if body['sign'] != base64.b64encode(hmac.new(key, b'', hashlib.sha256).digest()).decode():
                return 'feishu sign'
            card = body['card']
            btn = card['elements'][-1]['actions'][0]
            if body['msg_type'] != 'interactive' or btn['text']['content'] != '在 TeamAgent 中处理' or not card['header']['title']['content']:
                return 'feishu card'
        elif path == '/robot/send':
            ts, sign = q['timestamp'][0], q['sign'][0]
            raw = hmac.new(SECRET.encode(), f'{ts}\n{SECRET}'.encode(), hashlib.sha256).digest()
            # parse_qs 已经做过一次 URL 解码；再 unquote_plus 会把 Base64 里的 '+' 变成空格，签名含 '+' 时就会误判
            if sign != base64.b64encode(raw).decode() or abs(int(ts) / 1000 - time.time()) > 3600 * 24 * 365 * 10:
                return 'dingtalk sign'
            if body['msgtype'] != 'actionCard' or body['actionCard']['singleTitle'] != '在 TeamAgent 中处理':
                return 'dingtalk card'
        elif path == '/cgi-bin/webhook/send':
            if q.get('key') != ['wecom-key-445566'] or body['msgtype'] != 'markdown' or '在 TeamAgent 中处理' not in body['markdown']['content']:
                return 'wecom markdown'
        else:
            return 'unknown path'
        return ''


class ChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), FakeWebhook)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        FakeWebhook.received.clear()
        FakeWebhook.fail[0] = 0
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        port = self.server.server_address[1]

        def local_open(url, data, headers, timeout=10):
            """把官方地址改写到本地假服务器：路径、查询参数和请求体保持不变。"""
            parts = urlsplit(url)
            req = urllib.request.Request(f'http://127.0.0.1:{port}{parts.path}' + (f'?{parts.query}' if parts.query else ''),
                                         data=data, method='POST', headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                raise e

        real = socket.getaddrinfo

        def public(host, port=443, *a, **k):
            if host in ('127.0.0.1', 'localhost'):
                return real(host, port, *a, **k)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('1.1.1.1', port))]
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {}), (channels, '_open', local_open)]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch('socket.getaddrinfo', public)   # 官方域名解析到公网地址（测试环境不联网）
        p.start()
        self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        owner = self.account('owner15', '所有者')
        r = owner.post('/api/accounts/teams', json={'name': '群机器人团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': '成员'}).get_json()['code']
        joined = self.account('member15', '成员甲').post('/api/accounts/join', json={'code': code}).get_json()
        self.mhdr = {'Authorization': 'Bearer ' + joined['token']}

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def add(self, kind, types=('brief', 'high'), secret=SECRET):
        r = self.hub.post('/api/channels', headers=self.hdr, json={'kind': kind, 'name': f'{kind} 测试群', 'webhook': HOOKS[kind],
                                                                    'secret': secret if kind != 'wecom' else '', 'types': list(types)})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()['item']

    def tick(self, now=None):
        with store.team_scope(self.team):
            return channels.tick(now)

    def enqueue(self, msg, now=None):
        with store.team_scope(self.team):
            return channels.enqueue(msg, now)

    def msg(self, title='任务超时：写接口', severity='high', type_='task_overdue'):
        return {'title': title, 'points': ['已进行 120 分钟'], 'evidence': '任务 #3', 'link': 'https://www.teamagents.top/app#signal-1',
                'severity': severity, 'type': type_}

    def test_three_bots_format_and_signature(self):
        for kind in HOOKS:
            b = self.add(kind)
            r = self.hub.post(f"/api/channels/{b['id']}/test", headers=self.hdr).get_json()
            self.assertTrue(r['sent'], (kind, r))
            self.assertEqual(r['item']['last_status'], 'ok')
        self.assertEqual([x['problem'] for x in FakeWebhook.received], ['', '', ''])
        self.assertEqual(len(FakeWebhook.received), 3)

    def test_routing_by_type_and_content_has_no_secrets(self):
        self.add('feishu', types=['brief'])
        self.add('wecom', types=['high'])
        self.enqueue(self.msg(severity='warn'))
        self.enqueue(self.msg(severity='high'))
        self.tick()
        self.assertEqual([x['path'] for x in FakeWebhook.received], ['/cgi-bin/webhook/send'], '只推所选类型')
        content = json.dumps(FakeWebhook.received[0]['body'], ensure_ascii=False)
        for bad in (SECRET, 'tm_', 'Bearer'):
            self.assertNotIn(bad, content)
        self.assertNotIn('/api/', content, '外部消息不放可以直接执行写操作的链接')

    def test_retry_with_backoff_then_success(self):
        self.add('dingtalk')
        FakeWebhook.fail[0] = 2
        # 钉钉签名带毫秒时间戳，假服务器会校验它接近当前时间，所以这里用真实时间做基准
        t0 = int(time.time())
        self.enqueue(self.msg(), now=t0)
        self.assertEqual([ok for _, ok, _ in self.tick(t0)], [False])
        self.assertEqual(self.tick(t0 + 10), [], '退避期内不重试')
        self.assertEqual([ok for _, ok, _ in self.tick(t0 + 31)], [False], '30 秒后第 1 次重试')
        self.assertEqual([ok for _, ok, _ in self.tick(t0 + 31 + 61)], [True], '60 秒后第 2 次重试成功')
        with store.team_scope(self.team), store.project_scope('default'):
            row = store.row("SELECT state,attempts FROM channel_outbox")
            bot = store.row("SELECT fail_count,last_status FROM channel_bots")
        self.assertEqual((row['state'], row['attempts'], bot['fail_count'], bot['last_status']), ('sent', 3, 0, 'ok'))

    def test_gives_up_after_three_retries_and_disables_after_five_failures(self):
        self.add('feishu')
        FakeWebhook.fail[0] = 100
        self.enqueue(self.msg(), now=1000)
        for t in (1000, 1031, 1092, 1213):
            self.tick(t)
        with store.team_scope(self.team), store.project_scope('default'):
            self.assertEqual(store.row("SELECT state,attempts FROM channel_outbox")['state'], 'failed', '重试 3 次后放弃')
        self.enqueue(self.msg('第二条'), now=2000)
        self.tick(2000)
        with store.team_scope(self.team), store.project_scope('default'):
            bot = store.row("SELECT enabled,fail_count FROM channel_bots")
        self.assertEqual((bot['enabled'], bot['fail_count']), (0, 5), '连续失败 5 次自动停用')
        notes = self.hub.get('/api/notifications', headers=self.hdr).get_json()['items']
        self.assertTrue([n for n in notes if n['type'] == 'channel_disabled'], '站内通知管理员')
        self.assertEqual(self.enqueue(self.msg('第三条'), now=2100), 0, '停用后不再入队')
        b = self.hub.get('/api/channels', headers=self.hdr).get_json()['items'][0]
        self.assertFalse(b['enabled'])
        r = self.hub.post(f"/api/channels/{b['id']}", headers=self.hdr, json={'enabled': True}).get_json()
        self.assertEqual((r['item']['enabled'], r['item']['fail_count']), (True, 0))

    def test_hourly_limit_merges_into_summary(self):
        self.add('wecom', types=['high'])
        for i in range(25):
            self.enqueue(self.msg(f'风险 {i}'), now=1000 + i)
        self.tick(1100)
        self.assertEqual(len(FakeWebhook.received), 20, '每小时最多 20 条')
        self.tick(1000 + 3700)
        self.assertEqual(len(FakeWebhook.received), 21, '超出部分合并成一条汇总')
        self.assertIn('另有 5 条提醒', FakeWebhook.received[-1]['body']['markdown']['content'])

    def test_secrets_never_returned_or_logged(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger('channels').debug('start')
            b = self.add('dingtalk')
            FakeWebhook.fail[0] = 100
            for _ in range(5):
                self.hub.post(f"/api/channels/{b['id']}/test", headers=self.hdr)
        listing = self.hub.get('/api/channels', headers=self.hdr).get_data(as_text=True)
        joined = listing + json.dumps(b) + '\n'.join(logs.output)
        for secret in (HOOKS['dingtalk'], 'dingtalktoken778899', SECRET):
            self.assertNotIn(secret, joined)
        self.assertEqual(b['webhook_tail'], '…8899')
        self.assertEqual(b['secret_tail'], '…9a8b')
        self.assertTrue({'webhook', 'bot_secret'} <= member_mcp.PRIVATE_FIELDS)
        self.assertNotIn('webhook', b)
        self.assertNotIn('secret', b)

    def test_rejects_internal_and_unofficial_hosts(self):
        bad = ['https://evil.example.com/open-apis/bot/v2/hook/x', 'http://open.feishu.cn/open-apis/bot/v2/hook/x',
               'https://open.feishu.cn.evil.com/open-apis/bot/v2/hook/x', 'https://10.0.0.5/open-apis/bot/v2/hook/x',
               'https://open.feishu.cn:8443/open-apis/bot/v2/hook/x', 'https://user:pw@open.feishu.cn/open-apis/bot/v2/hook/x',
               'https://open.feishu.cn/other/path']
        for url in bad:
            r = self.hub.post('/api/channels', headers=self.hdr, json={'kind': 'feishu', 'webhook': url})
            self.assertEqual(r.status_code, 400, url)
        inner = lambda host, port=443, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('10.1.2.3', port))]
        with patch('socket.getaddrinfo', inner):
            r = self.hub.post('/api/channels', headers=self.hdr, json={'kind': 'feishu', 'webhook': HOOKS['feishu']})
        self.assertEqual(r.status_code, 400, '官方域名解析到内网同样拒绝')
        with self.assertRaises(ValueError):
            netguard.check('https://127.0.0.1/robot/send')

    def test_redirects_are_not_followed(self):
        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.send_response(302); self.send_header('Location', 'http://127.0.0.1/admin'); self.end_headers()
        srv = ThreadingHTTPServer(('127.0.0.1', 0), Redirect)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]

        def redirecting_open(url, data, headers, timeout=10):
            req = urllib.request.Request(f'http://127.0.0.1:{port}/', data=data, method='POST', headers=headers)
            with urllib.request.build_opener(netguard._NoRedirect).open(req, timeout=timeout) as r:
                return r.status, r.read()
        b = self.add('wecom')
        with patch.object(channels, '_open', redirecting_open):
            r = self.hub.post(f"/api/channels/{b['id']}/test", headers=self.hdr).get_json()
        self.assertFalse(r['sent'])
        self.assertIn('302', r['detail'])

    def test_link_requires_login_and_locates_the_notice(self):
        with store.team_scope(self.team), store.project_scope('default'):
            owner = store.row("SELECT id FROM members WHERE role='admin' ORDER BY id")['id']
            tid = store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,started_at,created_at) VALUES('写接口',?,'doing',10,'[]',?,?)",
                            (owner, time.time() - 7200, time.time() - 9999))
        self.add('feishu', types=['task_overdue'])
        with patch.dict(proactive.RULES, {'task_overdue': proactive.RULES['task_overdue']}, clear=True):
            proactive.evaluate_team(self.team)
        self.tick()
        link = FakeWebhook.received[-1]['body']['card']['elements'][-1]['actions'][0]['url']
        self.assertRegex(link, r'^https://[^/]+/app#signal-\d+$')
        sid = link.rsplit('-', 1)[1]
        self.assertEqual(self.hub.get(f'/api/signals/{sid}/open').status_code, 401, '未登录拿不到内容（网页会显示登录页）')
        r = self.hub.get(f'/api/signals/{sid}/open', headers=self.hdr).get_json()
        self.assertEqual(r['link'], f'/app?project=default#task-{tid}', '登录后定位到原来的提醒')
        self.assertEqual(self.hub.get(f'/api/signals/{sid}/open', headers=self.mhdr).status_code, 404, '不是接收人看不到')
        page = self.hub.get('/app', headers={'Accept': 'text/html'})
        self.assertEqual(page.status_code, 200)
        self.assertIn('tm_hash_target', (ROOT / 'hub/web/notify.js').read_text(encoding='utf-8'), '未登录时记下目标，登录后定位')

    def test_one_paste_connect_detects_kind_and_saves_only_after_delivery(self):
        """只粘贴链接：平台自动识别，先试发；要签名时提示补密钥，送达后才保存。"""
        ding = 'https://oapi.dingtalk.com/robot/send?access_token=' + 'c' * 32
        for url, kind in ((ding, 'dingtalk'), ('https://open.feishu.cn/open-apis/bot/v2/hook/' + 'd' * 32, 'feishu'),
                          ('https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=' + 'e' * 32, 'wecom')):
            self.assertEqual(channels.detect_kind(url), kind)
        r = self.hub.post('/api/channels', headers=self.hdr, json={'webhook': 'https://example.com/x', 'verify': True})
        self.assertEqual(r.status_code, 400)
        replies = [(200, b'{"errcode": 310000, "errmsg": "sign not match"}'), (200, b'{"errcode": 0}')]
        with patch.object(channels, '_open', lambda *a, **k: replies.pop(0)):
            r = self.hub.post('/api/channels', headers=self.hdr, json={'webhook': ding, 'verify': True})
            self.assertEqual((r.status_code, r.get_json()['need_secret']), (400, True))
            self.assertEqual(self.hub.get('/api/channels', headers=self.hdr).get_json()['items'], [])
            r = self.hub.post('/api/channels', headers=self.hdr, json={'webhook': ding, 'secret': 'SEC' + 'f' * 40, 'verify': True}).get_json()
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['item']['kind'], r['item']['last_status'], r['item']['types']), ('dingtalk', 'ok', ['brief', 'high']))

    def test_members_cannot_add_or_view(self):
        self.add('wecom')
        self.assertEqual(self.hub.get('/api/channels', headers=self.mhdr).status_code, 403)
        r = self.hub.post('/api/channels', headers=self.mhdr, json={'kind': 'wecom', 'webhook': HOOKS['wecom']})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.hub.post('/api/channels/1/test', headers=self.mhdr).status_code, 403)
        self.assertEqual(self.hub.post('/api/channels/1/delete', headers=self.mhdr).status_code, 403)
        self.assertEqual(self.hub.post('/api/channels/1', headers=self.mhdr, json={'enabled': False}).status_code, 403)


if __name__ == '__main__':
    unittest.main()
