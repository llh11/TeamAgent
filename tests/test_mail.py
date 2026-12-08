"""第 16 步：邮件渠道（本地假 SMTP 服务器，STARTTLS + 自签证书）。

收到的邮件内容、标题、退订链接正确；退订后不再收到该类邮件；退订令牌不能登录或调用其他接口；
未验证的邮箱收不到提醒；验证码限流；日志与接口中没有 SMTP 密码；未配置 SMTP 时说明原因。
"""
import base64
import datetime as dt
from email import message_from_bytes, policy
import logging
import os
from pathlib import Path
import re
import socketserver
import ssl
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
from channels import mail  # noqa: E402
import proactive  # noqa: E402
import store  # noqa: E402

PASSWORD = 'smtp-pass-Zx81!'


def make_cert(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), critical=False)
            # Python 3.13+ 默认启用 VERIFY_X509_STRICT：自签证书作为信任锚须带 BasicConstraints/KeyUsage/SKI/AKI
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                         key_encipherment=False, data_encipherment=False, key_agreement=False,
                                         encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    cp, kp = os.path.join(folder, 'c.pem'), os.path.join(folder, 'k.pem')
    Path(cp).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    Path(kp).write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return cp, kp


class FakeSMTP(socketserver.StreamRequestHandler):
    """最小 SMTP：EHLO / STARTTLS / AUTH PLAIN|LOGIN / MAIL / RCPT / DATA / QUIT。未 STARTTLS 时拒绝 AUTH 与 MAIL。"""
    inbox, ctx = [], None

    def send(self, line):
        self.wfile.write((line + '\r\n').encode())
        self.wfile.flush()

    def handle(self):
        self.tls, self.rcpt, self.authed = False, [], False
        self.send('220 localhost fake')
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode().strip()
            cmd = line.split(' ')[0].upper()
            if cmd in ('EHLO', 'HELO'):
                self.wfile.write(b'250-localhost\r\n' + (b'' if self.tls else b'250-STARTTLS\r\n') + b'250 AUTH PLAIN LOGIN\r\n')
                self.wfile.flush()   # STARTTLS 之后 wfile 是带缓冲的 makefile，不 flush 客户端会一直等 EHLO 应答
            elif cmd == 'STARTTLS':
                self.send('220 go ahead')
                self.connection = FakeSMTP.ctx.wrap_socket(self.connection, server_side=True)
                self.rfile, self.wfile = self.connection.makefile('rb'), self.connection.makefile('wb')
                self.tls = True
            elif cmd == 'AUTH':
                if not self.tls:
                    self.send('530 must issue STARTTLS'); continue
                parts = line.split(' ')
                if parts[1].upper() == 'PLAIN':
                    blob = parts[2] if len(parts) > 2 else (self.send('334 ') or self.rfile.readline().decode().strip())
                    user, pw = base64.b64decode(blob).split(b'\0')[1:]
                else:
                    self.send('334 VXNlcm5hbWU6'); user = base64.b64decode(self.rfile.readline().strip())
                    self.send('334 UGFzc3dvcmQ6'); pw = base64.b64decode(self.rfile.readline().strip())
                self.authed = pw.decode() == PASSWORD
                self.send('235 ok' if self.authed else '535 bad')
            elif cmd == 'MAIL':
                self.send('250 ok' if self.tls and self.authed else '530 auth required')
            elif cmd == 'RCPT':
                self.rcpt.append(re.search(r'<(.+)>', line).group(1)); self.send('250 ok')
            elif cmd == 'DATA':
                self.send('354 end with .')
                data = b''
                while True:
                    chunk = self.rfile.readline()
                    if chunk in (b'.\r\n', b'.\n'):
                        break
                    data += chunk[1:] if chunk.startswith(b'..') else chunk
                FakeSMTP.inbox.append({'to': self.rcpt, 'msg': message_from_bytes(data, policy=policy.default)})
                self.rcpt = []
                self.send('250 queued')
            elif cmd == 'RSET' or cmd == 'NOOP':
                self.send('250 ok')
            elif cmd == 'QUIT':
                self.send('221 bye'); return
            else:
                self.send('502 unknown')


class MailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.certdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.cert, key = make_cert(cls.certdir.name)
        FakeSMTP.ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        FakeSMTP.ctx.load_cert_chain(cls.cert, key)
        cls.server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), FakeSMTP)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.certdir.cleanup()

    def setUp(self):
        FakeSMTP.inbox.clear()
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        trust = lambda: ssl.create_default_context(cafile=self.cert)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {}), (mail, 'ssl_context', trust),
                                    (mail, '_check_host', lambda h, p: None)]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch('notify.deliver_time', lambda now, prefs: now)
        p.start()
        self.addCleanup(p.stop)
        p = patch.dict(proactive.RULES, {k: proactive.RULES[k] for k in ('task_overdue', 'upstream_delivered')}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        owner = self.account('owner16', '所有者')
        r = owner.post('/api/accounts/teams', json={'name': '邮件团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': '成员'}).get_json()['code']
        self.member_client = self.account('member16', '成员甲')
        joined = self.member_client.post('/api/accounts/join', json={'code': code}).get_json()
        self.mhdr = {'Authorization': 'Bearer ' + joined['token']}
        self.mid = self.hub.get('/api/overview', headers=self.mhdr).get_json()['me']['id']
        self.site = self.account('siteadmin16', '站长')

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def configure_smtp(self):
        import accounts
        with accounts.registry(write=True) as c:
            aid = c.execute("SELECT id FROM accounts WHERE username='siteadmin16'").fetchone()[0]
            c.execute("INSERT OR IGNORE INTO site_admins(account,created,added_by) VALUES(?,?,?)", (aid, time.time(), aid))
        r = self.site.post('/api/platform/smtp', json={'host': 'localhost', 'port': self.server.server_address[1], 'security': 'starttls',
                                                       'username': 'bot@example.com', 'password': PASSWORD, 'sender': 'TeamAgent <bot@example.com>'})
        self.assertEqual(r.status_code, 200, r.get_json())

    def verify_email(self, hdr=None, email='member16@example.com'):
        hdr = hdr or self.mhdr
        self.assertEqual(self.hub.post('/api/me/email', headers=hdr, json={'email': email}).status_code, 200)
        code = re.search(r'验证码是 (\d{6})', FakeSMTP.inbox[-1]['msg'].get_body(('plain',)).get_content()).group(1)
        r = self.hub.post('/api/me/email/verify', headers=hdr, json={'code': code})
        self.assertEqual(r.status_code, 200, r.get_json())

    def overdue(self):
        with store.team_scope(self.team), store.project_scope('default'):
            store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,started_at,created_at) VALUES('写接口',?,'doing',10,'[]',?,?)",
                      (self.mid, time.time() - 7200, time.time() - 9999))
        proactive.evaluate_team(self.team)

    def flush(self):
        with store.team_scope(self.team):
            return mail.tick()

    def test_unconfigured_smtp_explains(self):
        r = self.hub.get('/api/me/email', headers=self.mhdr).get_json()
        self.assertFalse(r['available'])
        self.assertIn('还没有配置发信邮箱', r['reason'])
        r = self.hub.post('/api/me/email', headers=self.mhdr, json={'email': 'a@example.com'})
        self.assertEqual((r.status_code, r.get_json()['reason_code']), (409, 'smtp_unavailable'))
        self.assertIn('r.reason', (ROOT / 'hub/web/notify.js').read_text(encoding='utf-8'), '界面显示原因')

    def test_mail_content_subject_and_unsubscribe(self):
        self.configure_smtp()
        self.verify_email()
        self.hub.post('/api/notify/prefs', headers=self.mhdr, json={'email_types': {'task_overdue': True}})
        self.overdue()
        self.flush()
        msg = FakeSMTP.inbox[-1]
        self.assertEqual(msg['to'], ['member16@example.com'])
        self.assertTrue(msg['msg']['Subject'].startswith('[TeamAgent] 任务超时：写接口'))
        body = msg['msg'].get_body(('plain',)).get_content()
        self.assertIn('/app?project=default#task-', body)
        unsub = re.search(r'退订此类邮件：(\S+)', body).group(1)
        self.assertIn('管理提醒设置：', body)
        self.assertIn('/mail/unsubscribe?t=u1.', unsub)
        token = unsub.split('t=', 1)[1]
        # 退订令牌不能登录，也不能调用其他接口
        for path in ('/api/overview', '/api/notifications', '/api/me/email'):
            self.assertEqual(self.hub.get(path, headers={'Authorization': 'Bearer ' + token}).status_code, 401, path)
        page = self.hub.get('/mail/unsubscribe', query_string={'t': token})
        self.assertEqual(page.status_code, 200)
        self.assertIn('确认退订', page.get_data(as_text=True))
        with store.team_scope(self.team), store.project_scope('default'):
            self.assertIsNone(store.row("SELECT 1 FROM mail_unsub_used"), '打开确认页不会退订')
        self.assertEqual(self.hub.post('/mail/unsubscribe', data={'t': token}).status_code, 200)
        self.assertEqual(self.hub.post('/mail/unsubscribe', data={'t': token}).status_code, 400, '一次性令牌')
        self.assertEqual(self.hub.post('/mail/unsubscribe', data={'t': token[:-3] + 'abc'}).status_code, 400, '篡改的令牌无效')
        # 退订后不再收到该类邮件
        before = len(FakeSMTP.inbox)
        with store.team_scope(self.team), store.project_scope('default'):
            store.run("UPDATE signals SET state='resolved'")
            store.run("DELETE FROM signals")
        self.overdue()
        self.flush()
        self.assertEqual(len(FakeSMTP.inbox), before)

    def test_brief_html_and_text(self):
        self.configure_smtp()
        import accounts
        with accounts.registry(write=True) as c:   # 所有者在另一个团队已验证过邮箱：直接复用
            aid = c.execute("SELECT id FROM accounts WHERE username='owner16'").fetchone()[0]
            c.execute("INSERT INTO account_emails(account,email,verified) VALUES(?,?,?)", (aid, 'owner16@example.com', time.time()))
        self.assertTrue(self.hub.get('/api/me/email', headers=self.hdr).get_json()['verified'], '账号已有已验证邮箱时直接复用')
        self.hub.post('/api/notify/prefs', headers=self.hdr, json={'email_types': {'brief': True}})
        import brief
        import llm
        with store.team_scope(self.team), patch.object(llm, 'chat', side_effect=RuntimeError('off')):
            brief.generate('daily', manual=True)
        self.flush()
        msg = FakeSMTP.inbox[-1]['msg']
        self.assertTrue(msg['Subject'].startswith('[TeamAgent] 每日简报'))
        self.assertIn('退订此类邮件', msg.get_body(('html',)).get_content())
        self.assertIn('本期完成', msg.get_body(('plain',)).get_content())

    def test_unverified_email_gets_nothing(self):
        self.configure_smtp()
        self.hub.post('/api/me/email', headers=self.mhdr, json={'email': 'member16@example.com'})
        self.hub.post('/api/notify/prefs', headers=self.mhdr, json={'email_types': {'task_overdue': True}})
        n = len(FakeSMTP.inbox)
        self.overdue()
        self.flush()
        self.assertEqual(len(FakeSMTP.inbox), n, '未验证的邮箱收不到提醒')
        self.assertEqual(self.hub.post('/api/me/email/verify', headers=self.mhdr, json={'code': '000000'}).status_code, 400)

    def test_code_rate_limit_and_expiry(self):
        self.configure_smtp()
        for _ in range(5):
            self.assertEqual(self.hub.post('/api/me/email', headers=self.mhdr, json={'email': 'x16@example.com'}).status_code, 200)
        r = self.hub.post('/api/me/email', headers=self.mhdr, json={'email': 'x16@example.com'})
        self.assertEqual((r.status_code, r.get_json()['reason_code']), (429, 'email_code_rate'))
        code = re.search(r'验证码是 (\d{6})', FakeSMTP.inbox[-1]['msg'].get_body(('plain',)).get_content()).group(1)
        with patch('time.time', return_value=time.time() + 601):
            self.assertEqual(self.hub.post('/api/me/email/verify', headers=self.mhdr, json={'code': code}).status_code, 400, '10 分钟过期')

    def test_daily_limit_excludes_brief(self):
        self.configure_smtp()
        self.verify_email()
        self.hub.post('/api/notify/prefs', headers=self.mhdr, json={'email_types': {'task_overdue': True, 'brief': True}})
        with store.team_scope(self.team), store.project_scope('default'):
            sent = [mail.enqueue(self.mid, 'task_overdue', f'超时 {i}', '已进行', '/app') for i in range(7)]
            extra = mail.enqueue(self.mid, 'brief', '每日简报', '本期完成 1 个任务', '/app#brief-1')
        self.assertEqual(sent, [True] * 5 + [False] * 2, '每人每天最多 5 封')
        self.assertTrue(extra, '简报不计入')

    def test_password_never_returned_or_logged(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger('mail').debug('start')
            self.configure_smtp()
            self.verify_email()
            self.site.post('/api/platform/smtp', json={'password': 'wrong-pass-0000'})
            with self.assertRaises(RuntimeError) as err:
                mail.send_mail('a@example.com', '测试', '正文')
            self.assertNotIn('wrong-pass-0000', str(err.exception))
            self.site.post('/api/platform/smtp', json={'password': PASSWORD})
        r = self.site.get('/api/platform/smtp').get_json()
        self.assertEqual(r['smtp']['password_tail'], '…x81!')   # 与其它密钥一致：只显示末四位
        joined = str(r) + '\n'.join(logs.output)
        self.assertNotIn(PASSWORD, joined)
        self.assertIn(self.hub.get('/api/platform/smtp', headers=self.hdr).status_code, (401, 403), '团队成员不能读取平台设置')

    def _make_site_admin(self):
        import accounts
        with accounts.registry(write=True) as c:
            aid = c.execute("SELECT id FROM accounts WHERE username='siteadmin16'").fetchone()[0]
            c.execute("INSERT OR IGNORE INTO site_admins(account,created,added_by) VALUES(?,?,?)", (aid, time.time(), aid))

    def test_direct_mode_no_smtp_config_required(self):
        self._make_site_admin()
        r = self.site.post('/api/platform/smtp', json={'mode': 'direct'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(r.get_json()['available'])
        self.assertEqual(r.get_json()['mode'], 'direct')

        captured = []

        class FakeDirectSMTP:
            def __init__(self, host, port, local_hostname=None, timeout=None):
                captured.append(('connect', host, port, local_hostname))

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def ehlo(self, name=''):
                captured.append(('ehlo', name))

            def has_extn(self, ext):
                return False

            def send_message(self, msg, from_addr=None, to_addrs=None):
                captured.append(('send', from_addr, to_addrs, msg['Subject']))

        with patch.object(mail.shutil, 'which', return_value=None), \
             patch.object(mail, 'resolve_mx', return_value=['mx.example.com']), \
             patch.object(mail.smtplib, 'SMTP', FakeDirectSMTP):
            tr = self.site.post('/api/platform/smtp/test', json={'to': 'alice@example.com'})
        self.assertEqual(tr.status_code, 200, tr.get_json())
        self.assertEqual(captured[0][:3], ('connect', 'mx.example.com', 25))
        self.assertEqual(captured[-1][2], ['alice@example.com'])

    def test_resend_https_mode_no_smtp_required(self):
        self._make_site_admin()
        r = self.site.post('/api/platform/smtp', json={'mode': 'resend', 'api_key': 're_secret_9988', 'sender': 'TeamAgent <noreply@teamagents.top>'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(r.get_json()['available'])
        g_res = self.site.get('/api/platform/smtp').get_json()
        self.assertEqual(g_res['smtp']['api_key_tail'], '…9988')
        self.assertNotIn('re_secret_9988', str(g_res))

        reqs = []

        class FakeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=None, context=None):
            reqs.append((req.full_url, req.get_header('Authorization'), req.data.decode('utf-8')))
            return FakeResp()

        with patch.object(mail, '_check_url', lambda u: None), patch.object(mail.urllib.request, 'urlopen', fake_urlopen):
            tr = self.site.post('/api/platform/smtp/test', json={'to': 'bob@example.com'})
        self.assertEqual(tr.status_code, 200, tr.get_json())
        self.assertEqual(reqs[0][0], mail.DEFAULT_RESEND_URL)
        self.assertIn('bob@example.com', reqs[0][2])


if __name__ == '__main__':
    unittest.main()
