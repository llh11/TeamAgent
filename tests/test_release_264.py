"""TeamAgent 2.6.4 acceptance and regression tests (isolated MySQL + web entrypoints)."""
import base64
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'hub'))

import app
import dispatch
import humans
import paper_package
import paper_work
import papers
import recovery
import store


class Release264AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [
            (store, 'STORAGE', self.tmp.name),
            (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
            (store, '_ready', False),
            (store, '_tenant_ready', set()),
        ]:
            p = patch.object(obj, key, val)
            p.start()
            self.addCleanup(p.stop)
        for p in (
            patch.dict(app.app.config, TESTING=True),
            patch.object(recovery, 'run_once', return_value={}),
            patch.object(dispatch, 'maybe_auto_balance', return_value=None),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.admin = self.member('lead', 'admin', 'tok_admin')
        self.alice = self.member('alice', 'member', 'tok_alice')
        self.bob = self.member('bob', 'member', 'tok_bob')
        store.set_cfg('project_name', '2.6.4 验收项目')
        self.ping('tok_admin', 'node-admin', 'run-admin')
        self.ping('tok_alice', 'node-alice', 'run-alice')
        self.ping('tok_bob', 'node-bob', 'run-bob')

    def member(self, name, role, token):
        return store.run(
            'INSERT INTO members(name,role,token,created_at) VALUES(?,?,?,?)',
            (name, role, token, time.time()),
        )

    def req(self, path, body=None, token='tok_admin', status=200, node=None, run=None):
        headers = {'Authorization': f'Bearer {token}'}
        if node:
            headers['X-Agent-Node'] = node
        if run:
            headers['X-Task-Run'] = run
        r = self.c.get(path, headers=headers) if body is None else self.c.post(path, json=body, headers=headers)
        self.assertEqual(r.status_code, status, (path, r.status_code, r.get_data(as_text=True)))
        return r.get_json()

    def ping(self, token, node, run):
        self.req('/api/agent/ping', {'mode': 'executor', 'accepting': True, 'node': node}, token=token, node=node, run=run)

    def file_item(self, path, content, base_rev=0):
        return {'path': path, 'content_b64': base64.b64encode(content).decode(), 'base_rev': base_rev}

    def sha256(self, text):
        return hashlib.sha256(text.encode('utf-8')).hexdigest()

    # ---------- 1. Dev structured acceptance items: missing, duplicate, stale evidence, pass ----------

    def test_dev_structured_accept_items_missing_duplicate_stale_and_pass(self):
        # Historical done task with only free-text accept stays readable
        hist_tid = store.run(
            "INSERT INTO tasks(title,detail,assignee,status,owns,accept,created_at) VALUES(?,?,?,?,?,?,?)",
            ('历史任务', 'legacy', self.alice, 'done', '["old/"]', '老版本自由文本标准', time.time()),
        )
        # Active task starts with free-text accept -> needs_structured_accept = True
        tid = store.run(
            "INSERT INTO tasks(title,detail,assignee,status,owns,accept,created_at) VALUES(?,?,?,?,?,?,?)",
            ('交付文档与测试', '编写 README 和测试脚本', self.alice, 'todo', '["README.md","tests/"]', '提供 README 与测试脚本', time.time()),
        )
        ov = self.req('/api/overview')['overview']
        hist_view = next(t for t in ov['tasks'] if t['id'] == hist_tid)
        act_view = next(t for t in ov['tasks'] if t['id'] == tid)
        self.assertEqual(hist_view['accept'], '老版本自由文本标准')
        self.assertFalse(hist_view['needs_structured_accept'])
        self.assertTrue(act_view['needs_structured_accept'])

        # Duplicate ID rejected when setting accept_items
        bad_dup = self.req(f'/api/tasks/{tid}/accept-items', {
            'accept_items': [
                {'id': 'req-readme', 'text': '交付 README.md', 'path': 'README.md'},
                {'id': 'req-readme', 'text': '重复标识', 'path': 'tests/test_app.py'},
            ],
        }, token='tok_alice', status=400)
        self.assertIn('重复', bad_dup['error'])
        self.assertTrue(bad_dup.get('next_step'))

        # Set valid structured accept items (README + test script)
        set_res = self.req(f'/api/tasks/{tid}/accept-items', {
            'accept_items': [
                {'id': 'req-readme', 'text': '交付 README.md 说明运行方式', 'path': 'README.md', 'required': True},
                {'id': 'req-test', 'text': '交付测试脚本并通过检查', 'path': 'tests/test_app.py', 'required': True},
            ],
        }, token='tok_alice')
        self.assertEqual(len(set_res['accept_items']), 2)
        self.assertEqual(set_res['task']['accept'], '提供 README 与测试脚本')
        self.assertFalse(set_res['task']['needs_structured_accept'])

        # Start task and deliver ONLY README.md
        self.req(f'/api/tasks/{tid}/start', {}, token='tok_alice', node='node-alice', run='run-alice')
        p1 = self.req('/api/repo/push', {
            'task_id': tid,
            'files': [self.file_item('README.md', b'# App\nRun with pytest\n')],
        }, token='tok_alice', node='node-alice', run='run-alice')
        readme_rev = p1['accepted'][0]['rev']
        verif1_sha = self.sha256('readme check ok')
        verif1 = [{'check_id': 'chk-readme', 'command': 'python -c "assert True"', 'exit': 0, 'output_sha256': verif1_sha}]

        # Move to review (待验收) is allowed when partial work is ready for inspection
        self.req(f'/api/tasks/{tid}/progress', {'status': 'review', 'progress': 70, 'note': '已提交 README'},
                 token='tok_alice', node='node-alice', run='run-alice')

        # Missing item check (only req-readme, missing req-test) -> verdict rework
        rev_missing = self.req(f'/api/tasks/{tid}/agent-review', {
            'verification': verif1,
            'checks': [{
                'item_id': 'req-readme', 'path': 'README.md', 'rev': readme_rev,
                'check_sha256': verif1_sha, 'verdict': 'pass', 'evidence': 'README 已核对',
            }],
        }, token='tok_alice', node='node-alice', run='run-alice')['result']
        self.assertEqual(rev_missing['verdict'], 'rework')
        self.assertTrue(any('req-test' in p for p in rev_missing['problems']))
        self.assertTrue(rev_missing['next_step'])

        # Trying to mark done fails with 409 and task stays in review (待验收)
        blocked_done = self.req(f'/api/tasks/{tid}/progress', {'status': 'done'},
                                token='tok_alice', node='node-alice', run='run-alice', status=409)
        self.assertTrue(blocked_done.get('next_step'))
        self.assertEqual(store.row('SELECT status FROM tasks WHERE id=?', (tid,))['status'], 'review')

        # Duplicate item check -> verdict rework
        rev_dup = self.req(f'/api/tasks/{tid}/agent-review', {
            'verification': verif1,
            'checks': [
                {'item_id': 'req-readme', 'path': 'README.md', 'rev': readme_rev, 'check_sha256': verif1_sha, 'verdict': 'pass', 'evidence': 'ok1'},
                {'item_id': 'req-readme', 'path': 'README.md', 'rev': readme_rev, 'check_sha256': verif1_sha, 'verdict': 'pass', 'evidence': 'ok2'},
            ],
        }, token='tok_alice', node='node-alice', run='run-alice')['result']
        self.assertEqual(rev_dup['verdict'], 'rework')
        self.assertTrue(any('重复' in p for p in rev_dup['problems']))

        # Now deliver tests/test_app.py and ALSO update README.md to a newer rev
        p2 = self.req('/api/repo/push', {
            'task_id': tid,
            'files': [
                self.file_item('README.md', b'# App v2\nUpdated instructions\n', base_rev=readme_rev),
                self.file_item('tests/test_app.py', b'def test_ok():\n    assert 1 + 1 == 2\n'),
            ],
        }, token='tok_alice', node='node-alice', run='run-alice')
        readme_rev2 = next(a['rev'] for a in p2['accepted'] if a['path'] == 'README.md')
        test_rev = next(a['rev'] for a in p2['accepted'] if a['path'] == 'tests/test_app.py')
        verif2_sha = self.sha256('pytest 1 passed')
        verif2 = [
            {'check_id': 'chk-readme', 'command': 'python -c "assert True"', 'exit': 0, 'output_sha256': verif1_sha},
            {'check_id': 'chk-test', 'command': 'pytest tests/test_app.py', 'exit': 0, 'output_sha256': verif2_sha},
        ]

        # Stale evidence check: referencing old readme_rev fails!
        rev_stale = self.req(f'/api/tasks/{tid}/agent-review', {
            'verification': verif2,
            'checks': [
                {'item_id': 'req-readme', 'path': 'README.md', 'rev': readme_rev, 'check_sha256': verif1_sha, 'verdict': 'pass', 'evidence': 'old rev'},
                {'item_id': 'req-test', 'path': 'tests/test_app.py', 'rev': test_rev, 'check_sha256': verif2_sha, 'verdict': 'pass', 'evidence': 'pytest passed'},
            ],
        }, token='tok_alice', node='node-alice', run='run-alice')['result']
        self.assertEqual(rev_stale['verdict'], 'rework')
        self.assertTrue(any('过期' in p for p in rev_stale['problems']))

        # Fresh evidence with current revisions passes!
        rev_pass = self.req(f'/api/tasks/{tid}/agent-review', {
            'verification': verif2,
            'checks': [
                {'item_id': 'req-readme', 'path': 'README.md', 'rev': readme_rev2, 'check_sha256': verif1_sha, 'verdict': 'pass', 'evidence': 'README v2 verified'},
                {'item_id': 'req-test', 'path': 'tests/test_app.py', 'rev': test_rev, 'check_sha256': verif2_sha, 'verdict': 'pass', 'evidence': 'pytest passed'},
            ],
        }, token='tok_alice', node='node-alice', run='run-alice')['result']
        self.assertEqual(rev_pass['verdict'], 'pass')

        # Now marking done succeeds!
        self.req(f'/api/tasks/{tid}/progress', {'status': 'done', 'note': '全部必验项通过'},
                 token='tok_alice', node='node-alice', run='run-alice')
        self.assertEqual(store.row('SELECT status FROM tasks WHERE id=?', (tid,))['status'], 'done')

    # ---------- 2. Research two-page version conflict, direct_done fix, AI statement, freeze gate, snapshot, archive ----------

    def test_research_version_conflict_direct_done_statement_freeze_snapshot_and_archive(self):
        pid = papers.create_paper({'title': '2.6.4 审阅与快照论文', 'goal': '验证版本绑定与冻结快照', 'template': False}, self.admin)
        # Add verified reference & experiment output file
        self.req(f'/api/papers/{pid}/refs', {'key': 'smith2025', 'title': 'Verified Paper', 'authors': 'Smith', 'year': '2025'})
        store.run(
            'INSERT INTO files(path,rev,sha,size,author,task_id,updated_at,deleted,content) VALUES(?,?,?,?,?,?,?,0,?)',
            (f'paper/p{pid}/exp1/results.json', 1, self.sha256('{"acc":0.95}'), 12, self.alice, None, time.time(), b'{"acc":0.95}'),
        )

        # Section 1 (owner=alice, reviewer=bob, mode=ai)
        sid1 = self.req(f'/api/papers/{pid}/sections', {
            'title': '实验分析', 'mode': 'ai', 'owner': self.alice, 'reviewer': self.bob, 'dispatch': False,
        })['section_id']
        # Simulate AI/Agent draft landing as rev=1 (over 30 words)
        papers.land_draft(
            sid1,
            '这是一段由 AI 起草的实验分析初稿，详细描述了数据集划分、基线模型对比、消融实验设置以及主要评估指标结果，包含足够字数以便送审验证 [@smith2025]。',
            self.alice,
            origin='agent',
        )
        s1_v1 = self.req(f'/api/papers/sections/{sid1}', token='tok_alice')['section']
        self.assertEqual(s1_v1['rev'], 1)

        # Unconfirmed AI statement MUST flag section as unconfirmed (not fabricate human verification)
        st_unconf = self.req(f'/api/papers/{pid}/statement')
        self.assertIn('实验分析', st_unconf['unconfirmed_sections'])
        self.assertIn('尚未完成人工逐句核改确认', st_unconf['text'])

        # Submitting with confirm_ai=False is rejected with 422 + next_step
        unconf_err = self.req(f'/api/papers/sections/{sid1}/submit', {'confirm_ai': False, 'base_rev': 1}, token='tok_alice', status=422)
        self.assertTrue(unconf_err.get('next_step'))

        # Author attempting direct_done=True is rejected with 403 + next_step (no TypeError!)
        dd_err = self.req(f'/api/papers/sections/{sid1}/submit', {'confirm_ai': True, 'base_rev': 1, 'direct_done': True}, token='tok_alice', status=403)
        self.assertTrue(dd_err.get('next_step'))

        # Normal submit by author at rev=1 succeeds
        sub1 = self.req(f'/api/papers/sections/{sid1}/submit', {'confirm_ai': True, 'base_rev': 1}, token='tok_alice')
        self.assertEqual((sub1['rev'], sub1['status']), (1, 'review'))

        # Simulate Two Pages:
        # Page 1 (Reviewer Bob) loads rev=1 (stale_rev = 1)
        page1_rev = self.req(f'/api/papers/sections/{sid1}', token='tok_bob')['section']['rev']
        self.assertEqual(page1_rev, 1)

        # Meanwhile, admin/reviewer reworks or author edits & resubmits rev=2:
        self.req(f'/api/papers/sections/{sid1}/review', {'decision': 'rework', 'rev': 1, 'comment': '补充实验细节'}, token='tok_admin')
        save2 = self.req(f'/api/papers/sections/{sid1}/save', {
            'base_rev': 1,
            'content': '这是作者核改后的第二版实验分析正文，补充了完整实验细节、统计显著性检验、误差分析以及对不同超参数敏感性的讨论，内容详实完整 [@smith2025]。',
        }, token='tok_alice')
        self.assertEqual(save2['rev'], 2)
        sub2 = self.req(f'/api/papers/sections/{sid1}/submit', {'confirm_ai': True, 'base_rev': 2}, token='tok_alice')
        self.assertEqual((sub2['rev'], sub2['status']), (2, 'review'))

        # Page 1 (stale rev=1) attempts to submit review -> 409 version conflict + next_step!
        cf = self.req(f'/api/papers/sections/{sid1}/review', {'decision': 'approve', 'rev': page1_rev}, token='tok_bob', status=409)
        self.assertEqual(cf['conflict']['expected_rev'], 1)
        self.assertEqual(cf['conflict']['current_rev'], 2)
        self.assertTrue(cf.get('next_step'))

        # After refreshing, Reviewer Bob approves rev=2 -> succeeds!
        ok_rev = self.req(f'/api/papers/sections/{sid1}/review', {'decision': 'approve', 'rev': 2, 'comment': '第二版核对通过'}, token='tok_bob')
        self.assertEqual((ok_rev['status'], ok_rev['rev']), ('done', 2))

        # AI statement now reads verifiable human confirmation for rev=2!
        st_conf = self.req(f'/api/papers/{pid}/statement')
        self.assertEqual(st_conf['unconfirmed_sections'], [])
        self.assertIn('已由', st_conf['text'])

        # Section 2: verify authorized admin direct_done=True works (not owner, so _can_review(s) is True)
        sid2 = self.req(f'/api/papers/{pid}/sections', {
            'title': '结论与展望', 'mode': 'human', 'owner': self.alice, 'reviewer': self.admin, 'dispatch': False,
        })['section_id']
        self.req(f'/api/papers/sections/{sid2}/save', {
            'base_rev': 0,
            'content': '本章全面总结了全文的主要方法贡献、实验验证结论、现有局限性以及面向后续工程与学术场景的未来研究方向，内容完整满足定稿要求。',
        }, token='tok_admin')
        dd_ok = self.req(f'/api/papers/sections/{sid2}/submit', {'direct_done': True, 'base_rev': 1}, token='tok_admin')
        self.assertEqual((dd_ok['status'], dd_ok['rev']), ('done', 1))

        # Formal freeze with INCOMPLETE materials -> rejected with 409 + readiness + next_step!
        incomplete_freeze = self.req(f'/api/papers/{pid}/package/settings', {'freeze': True}, token='tok_admin', status=409)
        self.assertFalse(incomplete_freeze['readiness']['ready'])
        self.assertEqual(len(incomplete_freeze['readiness']['missing_items']), 9)
        self.assertTrue(incomplete_freeze.get('next_step'))

        # Submit all 9 required formal delivery materials
        headers = {'Authorization': 'Bearer tok_admin'}
        sample_files = {
            'paper': ('paper.pdf', b'%PDF-1.5\nformal paper'),
            'data': ('data.md', b'# Data source\nPublic dataset'),
            'evidence': ('evidence.json', b'{"acc": 0.95}'),
            'citations': ('citations.csv', b'key,verified\nsmith2025,1\n'),
            'agent_log': ('agent.log', b'run ok\n'),
            'reproduce': ('reproduce.md', b'pytest\n'),
            'division': ('division.md', b'alice: exp, bob: review\n'),
            'slides': ('slides.pdf', b'%PDF-1.5\nslides'),
        }
        for key, (fname, blob) in sample_files.items():
            up = self.c.post('/api/assets', headers=headers, data={'scope': 'project', 'file': (io.BytesIO(blob), fname)})
            self.assertEqual(up.status_code, 200, up.get_data(as_text=True))
            aid = up.get_json()['assets'][0]['id']
            self.req(f'/api/papers/{pid}/package', {'item': key, 'asset_id': aid}, token='tok_admin')
        self.req(f'/api/papers/{pid}/package', {'item': 'code', 'url': 'https://example.com/team/repo'}, token='tok_admin')

        # Now formal freeze succeeds and creates immutable snapshot linking all artifacts!
        frozen = self.req(f'/api/papers/{pid}/package/settings', {'freeze': True}, token='tok_admin')
        self.assertTrue(frozen['frozen'])
        self.assertEqual(frozen['stage'], 'formal_freeze')
        self.assertEqual(frozen['snapshot_version'], 1)
        snap = self.req(f'/api/papers/{pid}/snapshot')['snapshot']
        self.assertIn(snap['schema_version'], ('2.6.4', '2.7.0'))
        self.assertEqual(snap['digest'], frozen['snapshot_digest'])
        self.assertEqual({s['id']: s['rev'] for s in snap['sections']}, {sid1: 2, sid2: 1})
        self.assertEqual([r['key'] for r in snap['refs']], ['smith2025'])
        self.assertEqual([o['path'] for o in snap['outputs']], [f'paper/p{pid}/exp1/results.json'])
        self.assertEqual(len(snap['package_items']), 9)
        self.assertTrue(any(rv['section_id'] == sid1 and rv['rev'] == 2 and rv['kind'] == 'paper.review' for rv in snap['reviews']))
        self.assertEqual(snap['ai_statement']['unconfirmed_sections'], [])

        # Archive consistency: archive paper -> ALL write endpoints consistently return 409!
        self.req(f'/api/papers/{pid}', {'status': 'archived'}, token='tok_admin')
        self.req(f'/api/papers/{pid}', {'title': '归档期尝试改名'}, token='tok_admin', status=409)
        self.req(f'/api/papers/{pid}/sections', {'title': '归档期新建章节'}, token='tok_admin', status=409)
        self.req(f'/api/papers/sections/{sid1}/reopen', {'reason': '尝试重开'}, token='tok_admin', status=409)
        self.req(f'/api/papers/sections/{sid1}/comments', {'text': '归档期批注'}, token='tok_admin', status=409)
        self.req(f'/api/papers/{pid}/refs', {'key': 'new2026', 'title': 'New Ref'}, token='tok_admin', status=409)
        self.req(f'/api/papers/{pid}/package/generate', {}, token='tok_admin', status=409)

        # Restore paper -> normal write flow resumes!
        self.req(f'/api/papers/{pid}', {'status': 'active'}, token='tok_admin')
        self.req(f'/api/papers/sections/{sid1}/reopen', {'reason': '恢复后修订'}, token='tok_admin')
        self.req(f'/api/papers/sections/{sid1}/save', {
            'base_rev': 2,
            'content': '恢复活跃后的第三版正文内容，进一步完善了实验复现说明、结果对比与局限性讨论，验证归档恢复后可继续正常编辑与送审 [@smith2025]。',
        }, token='tok_alice')
        sub3 = self.req(f'/api/papers/sections/{sid1}/submit', {'confirm_ai': True, 'base_rev': 3}, token='tok_alice')
        self.assertEqual((sub3['rev'], sub3['status']), (3, 'review'))

    # ---------- 3. Affected Web Entrypoints Verification ----------

    def test_affected_web_entrypoints_serve_264_review_and_conflict_ui(self):
        for url, markers in [
            ('/app', ['app-core-bundle.js', 'app-features-bundle.js']),
            ('/s/paper-views.js', ['data-review-refresh', 'rev: reviewRev', 'base_rev: ed.rev', '正式冻结前需补齐']),
            ('/s/app-features-bundle.js', ['data-review-refresh', 'rev: reviewRev', '正式冻结前需补齐']),
            ('/s/app-core-bundle.js', ['task-accept-items', '补充必验项', '/accept-items']),
        ]:
            resp = self.c.get(url)
            self.assertEqual(resp.status_code, 200, url)
            text = resp.get_data(as_text=True)
            for m in markers:
                self.assertIn(m, text, (url, m))


if __name__ == '__main__':
    unittest.main()
