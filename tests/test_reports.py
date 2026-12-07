"""第 22 步：AI 效能与贡献报告。

样本不足时标注；一次通过率与返工按状态日志计算；普通成员只能导出自己的部分；每次导出都记审计；
组织报告默认只到团队聚合，团队允许后才显示个人；Markdown / Word / PDF 中文可读。
"""
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import reports  # noqa: E402
import store  # noqa: E402

try:
    import pypdf
except ImportError:   # 服务器不需要；本地有则做更严格的检查
    pypdf = None
try:
    import docx
except ImportError:
    docx = None


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        self.owner = self.account('owner22', '所有者')
        r = self.owner.post('/api/accounts/teams', json={'name': '报告团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        self.a_hdr, self.a = self.join('m22a', '成员甲')
        self.b_hdr, self.b = self.join('m22b', '成员乙')

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def join(self, username, name):
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': name}).get_json()['code']
        joined = self.account(username, name).post('/api/accounts/join', json={'code': code}).get_json()
        hdr = {'Authorization': 'Bearer ' + joined['token']}
        return hdr, self.hub.get('/api/overview', headers=hdr).get_json()['me']['id']

    def done_task(self, who, rework=0, model='deepseek-chat', cost=0.5, skill='api'):
        now = time.time()
        with store.team_scope(self.team), store.project_scope('default'):
            tid = store.run("INSERT INTO tasks(title,assignee,status,skill,created_at,finished_at) VALUES(?,?,?,?,?,?)",
                            ('任务', who, 'done', skill, now - 7200, now - 60))
            kinds = ['doing', 'review'] + ['doing', 'review'] * rework + ['done']
            for k in kinds:
                store.run("INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)", (now, who, tid, k, ''))
            store.run("INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path) VALUES(?,?,?,?,?,?,?)",
                      (now - 600, who, model, 10, 10, cost, f'/projects/default/tasks/{tid}/model'))
        return tid

    def test_small_sample_is_marked(self):
        self.done_task(self.a)
        with store.team_scope(self.team):
            rep = reports.team_report()
        self.assertEqual(rep['team_metrics']['first_pass_rate']['value'], reports.FEW)
        self.assertEqual(rep['team_metrics']['first_pass_rate']['samples'], 1)
        a = [m for m in rep['members'] if m['member_id'] == self.a][0]
        self.assertEqual(a['human_edit_ratio']['value'], reports.UNKNOWN)
        self.assertTrue(a['human_edit_ratio']['method'])

    def test_first_pass_and_rework_from_status_log(self):
        for i in range(6):
            self.done_task(self.a, rework=1 if i < 2 else 0)
        with store.team_scope(self.team):
            rep = reports.team_report()
        m = rep['team_metrics']
        self.assertEqual(m['first_pass_rate']['value'], 67)
        self.assertEqual(m['rework_avg']['value'], 0.33)
        self.assertEqual(m['agent_share']['value'], 100)
        self.assertEqual(m['cost_per_accepted']['value'], 0.5)
        self.assertEqual(rep['models'][0]['model'], 'deepseek-chat')
        self.assertEqual(rep['models'][0]['calls'], 6)
        a = [x for x in rep['members'] if x['member_id'] == self.a][0]
        self.assertEqual(a['tasks']['reworks'], 2)
        self.assertEqual(a['acceptance'], {'first_pass': 4, 'after_rework': 2})
        self.assertEqual(len(rep['team_weekly']), reports.WEEKS)
        self.assertIn('cycle_hours', rep['basis'])

    def test_member_exports_only_own_part_and_audit(self):
        self.done_task(self.a)
        self.done_task(self.b)
        r = self.hub.get('/api/reports/team', headers=self.a_hdr).get_json()
        self.assertEqual([m['member_id'] for m in r['report']['members']], [self.a])
        self.assertNotIn('team_metrics', r['report'])
        self.assertEqual(self.hub.get(f'/api/reports/team?member={self.b}', headers=self.a_hdr).status_code, 403)
        full = self.hub.get('/api/reports/team', headers=self.hdr).get_json()['report']
        self.assertGreaterEqual(len(full['members']), 3)
        self.assertEqual(self.hub.get(f'/api/reports/team?member={self.b}', headers=self.hdr).status_code, 200)
        self.assertEqual(self.hub.get('/api/reports/team?format=exe', headers=self.hdr).status_code, 400)
        with store.team_scope(self.team), store.project_scope('default'):
            audit = store.rows("SELECT member_id,scope FROM report_exports ORDER BY id")
        self.assertEqual([x['scope'] for x in audit], ['member', 'team', 'member'], '每次成功导出都记审计')

    def test_formats_render_chinese(self):
        for _ in range(5):
            self.done_task(self.a)
        md = self.hub.get('/api/reports/team?format=md', headers=self.hdr)
        self.assertEqual(md.status_code, 200)
        self.assertIn('一次通过率', md.data.decode('utf-8'))
        dx = self.hub.get('/api/reports/team?format=docx', headers=self.hdr).data
        xml = zipfile.ZipFile(io.BytesIO(dx)).read('word/document.xml').decode('utf-8')
        self.assertIn('成员贡献', xml)
        self.assertIn('w:eastAsia="SimSun"', xml)
        if docx:
            text = '\n'.join(p.text for p in docx.Document(io.BytesIO(dx)).paragraphs)
            self.assertIn('AI 效能与贡献报告', text)
        pdf = self.hub.get('/api/reports/team?format=pdf', headers=self.hdr).data
        self.assertTrue(pdf.startswith(b'%PDF-1.4'))
        self.assertIn(b'STSong-Light', pdf)
        if pypdf:
            text = ''.join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)
            self.assertIn('一次通过率', text)
        usage = self.hub.get('/api/reports/team?format=md&kind=ai_usage', headers=self.hdr).data.decode('utf-8')
        for part in ('使用的工具和模型', '用在哪些环节', '人工如何把关', '证据清单', 'deepseek-chat'):
            self.assertIn(part, usage)

    def test_org_report_individuals_only_when_team_allows(self):
        for _ in range(5):
            self.done_task(self.a)
        oid = self.owner.post('/api/orgs', json={'name': '公司'}).get_json()['org']['id']
        self.owner.post(f'/api/orgs/{oid}/invites', json={'team_id': self.team})
        inv = self.hub.get('/api/team/org', headers=self.hdr).get_json()['invites'][0]
        self.hub.post(f"/api/team/org/invites/{inv['id']}/accept", headers=self.hdr, json={})
        rep = self.owner.get(f'/api/orgs/{oid}/report').get_json()['report']
        self.assertFalse(rep['teams'][0]['individuals_shared'])
        self.assertNotIn('members', rep['teams'][0])
        self.assertEqual(rep['teams'][0]['members_aggregate']['done'], 5)
        self.assertTrue(rep['practices'], '样本足够的任务类型会列出做法')
        self.assertNotIn('成员甲', self.owner.get(f'/api/orgs/{oid}/report?format=md').data.decode('utf-8'))
        self.assertEqual(self.hub.post('/api/reports/settings', headers=self.a_hdr, json={'share_individuals': True}).status_code, 403)
        self.hub.post('/api/reports/settings', headers=self.hdr, json={'share_individuals': True})
        rep = self.owner.get(f'/api/orgs/{oid}/report').get_json()['report']
        self.assertIn('成员甲', [m['name'] for m in rep['teams'][0]['members']])
        self.assertEqual(self.hub.get(f'/api/orgs/{oid}/report', headers=self.hdr).status_code, 401)
        import accounts
        import orgs as org
        with accounts.registry() as c:
            n = org._rows(c, "SELECT COUNT(*) n FROM org_report_exports WHERE org=?", (oid,))[0]['n']
        self.assertEqual(n, 3)


if __name__ == '__main__':
    unittest.main()
