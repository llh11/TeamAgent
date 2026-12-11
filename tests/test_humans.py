"""人员协同: 技能分配、提交门槛、审核权限、资料库与审计链，使用真实 SQLite 与 Flask 测试客户端。"""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import app, store, humans, llm


class Humans(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.admin = self.member('lead', 'admin', 'a', '项目管理, 评审')
        self.designer = self.member('designer', 'member', 'b', '设计, 海报, Figma')
        self.ops = self.member('ops', 'member', 'c', '运营, 调研, 访谈')
        store.set_cfg('project_name', 'p')

    def member(self, name, role, token, skills=''):
        return store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', (name, role, token, skills, time.time()))

    def req(self, path, body=None, token='a', status=200, pid='default'):
        r = self.c.open(path, method='GET' if body is None else 'POST', json=body,
                        headers={'Authorization': 'Bearer ' + token, 'X-Project-ID': pid})
        self.assertEqual(r.status_code, status, (path, r.status_code, r.get_json(silent=True)))
        return r.get_json(silent=True)

    def upload(self, data=b'hello world', name='a.txt', token='b', status=200, pid='default', **form):
        r = self.c.post('/api/assets', data=dict(form, file=(io.BytesIO(data), name)), content_type='multipart/form-data',
                        headers={'Authorization': 'Bearer ' + token, 'X-Project-ID': pid})
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    def make(self, **kw):
        body = dict(title='设计活动海报', role='设计', criteria=['尺寸 1080x1920', '包含活动时间与二维码'], need_files=1)
        body.update(kw)
        return self.req('/api/human/tasks', body)['task_id']

    def test_skill_assignment_and_reviewer_is_someone_else(self):
        t = store.row('SELECT * FROM human_tasks WHERE id=?', (self.make(),))
        self.assertEqual(t['assignee'], self.designer)
        self.assertEqual(t['reviewer'], self.admin)
        self.assertIn('设计', t['reason'])
        t2 = store.row('SELECT * FROM human_tasks WHERE id=?', (self.make(title='用户访谈 5 人', role='调研'),))
        self.assertEqual(t2['assignee'], self.ops)
        self.req('/api/human/tasks', {'title': 'x', 'criteria': []}, status=200)   # 第 10 段：只填标题也能建任务
        # 普通成员也能发起协助请求, 但不能指定负责人
        tid = self.req('/api/human/tasks', {'title': '核对报名名单', 'criteria': ['无重复'], 'assignee': self.ops, 'role': '设计'}, token='c')['task_id']
        self.assertEqual(store.row('SELECT assignee FROM human_tasks WHERE id=?', (tid,))['assignee'], self.designer)

    def test_submission_draft_is_private_and_replay_records_only_one_round(self):
        tid = self.make()
        path = f'/api/human/tasks/{tid}/submit'
        draft = self.upload(b'draft', 'private-draft.txt', draft_task=str(tid))['assets'][0]
        aid = draft['id']
        self.assertEqual(draft['state'], 'submission_draft')
        self.assertEqual(self.upload(b'draft', 'private-draft.txt', draft_task=str(tid))['assets'][0]['id'], aid)
        self.upload(b'draft', token='a', status=403, draft_task=str(tid))
        pid = self.req('/api/projects', {'name': '另一个项目'})['project_id']
        other_task = self.req('/api/human/tasks', {'title': '另一个任务', 'role': '设计', 'criteria': ['核对']}, pid=pid)['task_id']
        self.assertEqual(other_task, tid)
        for token in ('a', 'b', 'c'):
            self.assertEqual(self.req('/api/assets?history=1', token=token)['assets'], [])
            self.assertNotIn(draft['name'], self.req('/api/issues/options', token=token)['docs'])
            self.req(f'/api/assets/{aid}/file', token=token, status=404)
        data = {'note': '已经核对海报尺寸和活动二维码', 'checks': [{'done': True}] * 2, 'assets': [aid], 'request_id': str(uuid4())}
        self.req(path, {**data, 'checks': [{'done': True}]}, token='b', status=422)
        self.req(path, {**data, 'checks': [{'done': True}]}, pid=pid, token='b', status=422)
        self.assertFalse(store.rows('SELECT id FROM human_submissions'))
        sid = self.req(path, data, token='b')['submission_id']
        self.assertEqual(self.req(path, data, token='b')['submission_id'], sid)
        self.assertEqual(self.req('/api/assets')['assets'][0]['state'], 'pending')
        self.req(f'/api/human/submissions/{sid}/review', {'decision': 'rework', 'comment': '请调整尺寸'})
        self.assertEqual(self.req(path, data, token='b')['submission_id'], sid)
        self.assertEqual(len(store.rows('SELECT id FROM human_submissions')), 1)

    def test_abandoned_submission_drafts_count_against_quota_until_expiry(self):
        tid = self.make()
        store.set_cfg('asset_quota_mb', 10 / 1048576)
        first = self.upload(b'123456', draft_task=str(tid))['assets'][0]
        self.upload(b'abcdef', 'new.txt', status=413, draft_task=str(tid))
        store.run('UPDATE assets SET created=? WHERE id=?', (time.time() - 8 * 86400, first['id']))
        new = self.upload(b'abcdef', 'new.txt', draft_task=str(tid))['assets'][0]
        self.assertNotEqual(new['id'], first['id'])
        self.assertEqual(self.req('/api/assets')['used'], 6)

    def test_gate_review_permissions_and_asset_lifecycle(self):
        tid = self.make()
        self.req(f'/api/human/tasks/{tid}/start', {}, token='c', status=403)
        self.req(f'/api/human/tasks/{tid}/start', {}, token='b')
        aid = self.upload(b'poster', 'poster.png')['assets'][0]['id']
        bad = self.req(f'/api/human/tasks/{tid}/submit', {'note': '完成了', 'checks': [{'done': True}], 'assets': []}, token='b', status=422)
        self.assertEqual(len(bad['gate']['problems']), 3)
        good = {'note': '海报已完成，见附件 poster.png', 'checks': [{'done': True}, {'done': True, 'evidence': '右下角'}], 'assets': [aid]}
        self.req(f'/api/human/tasks/{tid}/submit', good, token='b')
        self.assertEqual(store.row('SELECT state FROM assets WHERE id=?', (aid,))['state'], 'pending')
        self.req(f'/api/assets/{aid}/distribute', {'all': True}, token='b', status=409)
        sid = store.row('SELECT id FROM human_submissions')['id']
        self.req(f'/api/human/submissions/{sid}/review', {'decision': 'approve', 'items': [{'pass': True}] * 2}, token='b', status=403)
        self.req(f'/api/human/submissions/{sid}/review', {'decision': 'approve', 'items': [{'pass': True}] * 2}, token='c', status=403)
        self.req(f'/api/human/submissions/{sid}/review', {'decision': 'approve', 'items': [{'pass': True}, {'pass': False}]}, status=400)
        self.req(f'/api/human/submissions/{sid}/review', {'decision': 'rework', 'items': []}, status=400)
        self.req(f'/api/human/submissions/{sid}/review', {'decision': 'rework', 'comment': '二维码太小'})
        self.assertEqual(store.row('SELECT status FROM human_tasks WHERE id=?', (tid,))['status'], 'rework')
        self.req(f'/api/assets/{aid}/delete', {}, token='b', status=403)  # 已是审核证据
        self.req(f'/api/human/tasks/{tid}/submit', good, token='b')
        sid2 = store.row('SELECT MAX(id) id FROM human_submissions')['id']
        self.req(f'/api/human/submissions/{sid2}/review', {'decision': 'approve', 'items': [{'pass': True}] * 2, 'share_team': True})
        a = store.row('SELECT * FROM assets WHERE id=?', (aid,))
        self.assertEqual((a['state'], a['project']), ('approved', ''))
        self.req(f'/api/human/submissions/{sid2}/review', {'decision': 'approve', 'items': [{'pass': True}] * 2}, status=409)
        self.assertEqual(self.req(f'/api/assets/{aid}/distribute', {'members': [self.ops]}, token='b')['sent'], 1)
        self.assertEqual(self.req('/api/assets/inbox', token='c')['unread'], 1)
        r = self.c.get(f'/api/assets/{aid}/file', headers={'Authorization': 'Bearer c'})
        self.assertEqual((r.status_code, r.data), (200, b'poster'))
        self.assertIn('attachment', r.headers['Content-Disposition']); r.close()
        self.assertEqual(self.req('/api/assets/inbox', token='c')['unread'], 0)
        detail = self.req(f'/api/human/tasks/{tid}')
        self.assertEqual([s['state'] for s in detail['submissions']], ['approved', 'rework'])
        kinds = [e['kind'] for e in self.req('/api/human/audit')['entries']]
        for k in ('task.create', 'task.start', 'task.submit', 'task.review', 'asset.upload', 'asset.distribute', 'asset.download'):
            self.assertIn(k, kinds)

    def test_audit_chain_detects_tampering(self):
        self.make()
        self.upload()
        chain = self.req('/api/human/audit')['chain']
        self.assertTrue(chain['ok'])
        self.assertGreaterEqual(chain['count'], 2)
        first = store.row('SELECT id FROM audit_log ORDER BY id LIMIT 1')['id']
        store.run("UPDATE audit_log SET detail='{}' WHERE id=?", (first,))
        chain = self.req('/api/human/audit')['chain']
        self.assertEqual((chain['ok'], chain['broken_at']), (False, first))

    def test_assets_dedupe_versions_permissions_and_project_scope(self):
        a1 = self.upload(b'same', 'one.md', folder='docs')['assets'][0]
        a2 = self.upload(b'same', 'two.md', token='c', scope='team')['assets'][0]
        self.assertEqual(a1['sha'], a2['sha'])
        self.assertEqual(len(os.listdir(Path(self.tmp.name) / 'assets' / a1['sha'][:2])), 1)
        self.upload(b'v2', 'one.md', token='c', replace=str(a1['id']), status=403)
        v2 = self.upload(b'v2', 'one.md', replace=str(a1['id']))['assets'][0]
        self.assertEqual((v2['version'], v2['parent'], v2['folder']), (2, a1['id'], 'docs'))
        names = [a['name'] for a in self.req('/api/assets')['assets']]
        self.assertEqual(sorted(names), ['one.md', 'two.md'])
        self.assertEqual(len(self.req('/api/assets?history=1')['assets']), 3)
        self.assertEqual(self.req(f"/api/assets/{v2['id']}/text")['text'], 'v2')
        self.req(f"/api/assets/{a2['id']}/delete", {}, token='b', status=403)
        self.req(f"/api/assets/{a2['id']}/delete", {}, token='a')
        self.assertTrue(os.path.exists(humans._blob(a1['sha'])))  # 仍被历史版本引用
        pid = self.req('/api/projects', {'name': 'second'})['project_id']
        visible = [a['name'] for a in self.req('/api/assets', pid=pid)['assets']]
        self.assertEqual(visible, [])  # 默认项目的项目内文件不进入其他项目
        self.req(f"/api/assets/{v2['id']}", {'scope': 'team'}, token='b')
        self.assertEqual([a['name'] for a in self.req('/api/assets', pid=pid)['assets']], ['one.md'])
        self.assertEqual(self.req('/api/human/tasks', pid=pid)['tasks'], [])

    def test_ai_plan_and_precheck_are_validated(self):
        store.set_cfg('relay_url', 'http://relay')
        plan = {'tasks': [{'title': '拍摄场地照片', 'assignee': 'ops', 'reviewer': 'ops', 'criteria': ['不少于 6 张'], 'need_files': 1, 'reason': '负责现场'},
                          {'title': '设计横幅', 'assignee': '不存在', 'role': '设计', 'criteria': []}]}
        with patch.object(llm, 'chat', return_value=json.dumps(plan, ensure_ascii=False)):
            res = humans.do_plan('活动筹备', self.admin)
        rows = store.rows('SELECT * FROM human_tasks ORDER BY id')
        self.assertEqual(res['tasks'], 2)
        self.assertEqual((rows[0]['assignee'], rows[0]['source']), (self.ops, 'ai'))
        self.assertNotEqual(rows[0]['reviewer'], self.ops)
        self.assertEqual(rows[1]['assignee'], self.designer)
        self.assertTrue(json.loads(rows[1]['criteria']))
        aid = self.upload(b'photo-list', 'list.txt', token='c')['assets'][0]['id']
        reply = json.dumps({'items': [{'index': 0, 'verdict': 'pass', 'reason': '清单列出 6 张'}], 'summary': 'ok', 'suggest': 'approve'})
        with patch.object(humans.jobs, 'start', side_effect=lambda kind, fn, *a: fn(*a) and 0), patch.object(llm, 'chat', return_value=reply) as chat:
            self.req(f"/api/human/tasks/{rows[0]['id']}/submit", {'note': '已拍摄 6 张照片并整理清单', 'checks': [{'done': True}], 'assets': [aid]}, token='c')
        self.assertIn('photo-list', chat.call_args[0][0][1]['content'])
        ai = json.loads(store.row('SELECT ai FROM human_submissions')['ai'])
        self.assertEqual((ai['state'], ai['suggest'], ai['items'][0]['verdict']), ('done', 'approve', 'pass'))

    def test_agent_hands_off_human_work_via_teamctl(self):
        sys.path.insert(0, str(ROOT / 'client'))
        import argparse, contextlib, teamctl
        call = lambda path, body=None, **kw: self.c.open(
            path, method='GET' if body is None else 'POST', json=body, headers={'Authorization': 'Bearer c'}).get_json()
        args = argparse.Namespace(action='request', title='申请微信公众号测试号', detail='', role='运营', deliverable='', accept=['提供 AppID'],
                                  files=0, task=7, all=False)
        out = io.StringIO()
        with patch.object(teamctl, 'call', call), contextlib.redirect_stdout(out):
            teamctl.cmd_human(args)
            teamctl.cmd_human(argparse.Namespace(action='list', all=False))
        t = store.row('SELECT * FROM human_tasks')
        self.assertEqual((t['source'], t['source_task'], t['assignee']), ('agent', 7, self.ops))
        self.assertIn('申请微信公众号测试号', out.getvalue())
    def test_studio_proxy_only_allows_human_and_asset_endpoints(self):
        sys.path.insert(0, str(ROOT / 'client'))
        import agent_studio as S
        studio = S.Studio.__new__(S.Studio)
        with patch.object(S.Studio, 'remote', lambda self, path, body=None: {'ok': True, 'path': path}):
            for path in ('/api/human/tasks', '/api/human/tasks/3', '/api/assets?q=x&history=1', '/api/assets/inbox', '/api/assets/2/text', '/api/jobs/9', '/api/human/audit?limit=200'):
                self.assertEqual(studio.hub(path)['path'], path)
            for path in ('/api/human/tasks/1/submit', '/api/human/submissions/2/review', '/api/assets/4/distribute', '/api/human/plan'):
                self.assertEqual(studio.hub(path, {})['path'], path)
            for path, body in (('/api/admin/config', None), ('/api/me/installer', None), ('/api/assets/1/file', None), ('/api/human/tasks', None),
                               ('/api/admin/config', {}), ('/api/assets', {}), ('/api/human/tasks/../../admin/plan', {})):
                with self.assertRaises(ValueError):
                    studio.hub(path, body) if body is not None else studio.hub(path + '/../x')

if __name__ == '__main__':
    unittest.main()
