"""TeamAgent 2.6.3 acceptance and regression tests (isolated MySQL)."""
import base64
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'hub'))

import app
import dispatch
import humans
import jobs
import orchestration
import paper_work
import papers
import planner
import projects
import recovery
import repo
import store
import task_review
import tasks


class Release263AcceptanceTests(unittest.TestCase):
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
        store.set_cfg('project_name', '初始项目')
        store.set_cfg('brief', '2.6.3 验收测试项目')
        store.set_cfg('architecture', 'Initial Architecture v1')
        self.ping('tok_admin', 'node-admin', 'run-admin')
        self.ping('tok_alice', 'node-alice', 'run-alice')
        self.ping('tok_bob', 'node-bob', 'run-bob')

    def member(self, name, role, token):
        return store.run(
            'INSERT INTO members(name,role,token,created_at) VALUES(?,?,?,?)',
            (name, role, token, time.time()),
        )

    def req(self, path, body=None, token='tok_admin', status=200, node=None, run=None, project_id=None):
        headers = {'Authorization': f'Bearer {token}'}
        if node:
            headers['X-Agent-Node'] = node
        if run:
            headers['X-Task-Run'] = run
        if project_id:
            headers['X-Project-ID'] = project_id
        r = self.c.get(path, headers=headers) if body is None else self.c.post(path, json=body, headers=headers)
        self.assertEqual(r.status_code, status, (path, r.status_code, r.get_data(as_text=True)))
        return r.get_json()

    def ping(self, token, node, run):
        self.req('/api/agent/ping', {'mode': 'executor', 'accepting': True, 'node': node}, token=token, node=node, run=run)

    def add_task(self, title, assignee, **kw):
        cols = {
            'title': title, 'detail': kw.pop('detail', title), 'assignee': assignee,
            'status': kw.pop('status', 'todo'), 'priority': kw.pop('priority', 5),
            'est_min': kw.pop('est_min', 30), 'deps': json.dumps(kw.pop('deps', [])),
            'owns': json.dumps(kw.pop('owns', [f'{title}/'])), 'accept': kw.pop('accept', 'ok'),
            'created_at': time.time(),
        }
        cols.update(kw)
        ks = ','.join(cols)
        qs = ','.join('?' * len(cols))
        return store.run(f'INSERT INTO tasks({ks}) VALUES({qs})', list(cols.values()))

    def file_item(self, path, content, base_rev=0, **extra):
        item = {'path': path, 'content_b64': base64.b64encode(content).decode(), 'base_rev': base_rev}
        item.update(extra)
        return item

    def wait_job(self, jid, token='tok_admin', timeout=30.0):   # 全量并发时规划任务可能超过 5 秒
        deadline = time.time() + timeout
        while time.time() < deadline:
            j = self.req(f'/api/jobs/{jid}', token=token)['job']
            if j['state'] != 'running':
                return j
            time.sleep(0.05)
        self.fail(f'Job {jid} did not finish in time')

    # ---------- Scenario 1: Cross-graph human-AI dependency chain & cycle rejection ----------

    def test_scenario1_cross_human_ai_cycle_rejected_and_legal_replan_succeeds(self):
        # Chain: 采集 (A1) -> 准备 (A2) -> 人工确认 (H1) -> 分析 (A3)
        t_collect = self.add_task('采集', self.alice, owns=['collect/'])
        t_prepare = self.add_task('准备', self.bob, deps=[t_collect], owns=['prepare/'])
        h_confirm = self.req('/api/human/tasks', {
            'title': '人工确认',
            'criteria': ['确认数据合规'],
            'assignee': self.alice,
            'reviewer': self.admin,
            'wait_tasks': [t_prepare],
        })['task_id']
        t_analyze = self.add_task(
            '分析', self.bob, owns=['analyze/'],
            wait_human=json.dumps([h_confirm]),
            hard_deps=json.dumps([f'h{h_confirm}']),
        )
        ver_before = int(store.conf()['plan_version'])
        arch_before = store.conf()['architecture']

        # Replan attempts to add dependency from 采集 back to 分析 -> deadlock cycle across human+AI!
        cyclic_plan = {
            'architecture': 'Corrupted Architecture Should Rollback',
            'tasks': [
                {'key': f't{t_collect}', 'title': '采集', 'assignee': 'alice', 'owns': ['collect/'], 'deps': [f't{t_analyze}']},
                {'key': f't{t_prepare}', 'title': '准备', 'assignee': 'bob', 'owns': ['prepare/'], 'deps': [f't{t_collect}']},
                {'key': f't{t_analyze}', 'title': '分析', 'assignee': 'bob', 'owns': ['analyze/'], 'deps': [], 'hard_deps': [f'h{h_confirm}']},
            ],
        }
        with patch.object(planner, 'request_plan', return_value=cyclic_plan):
            jid = self.req('/api/admin/replan', {'note': '尝试新增回到采集的依赖'})['job_id']
            job = self.wait_job(jid)

        self.assertEqual(job['state'], 'failed')
        err = (job.get('result') or {}).get('error', '')
        self.assertIn('死环', err)
        for label in ('采集', '准备', '人工确认', '分析'):
            self.assertIn(label, err)

        # Original plan, dependencies, and config are fully preserved and usable
        self.assertEqual(json.loads(store.row('SELECT deps FROM tasks WHERE id=?', (t_collect,))['deps']), [])
        self.assertEqual(json.loads(store.row('SELECT hard_deps FROM tasks WHERE id=?', (t_analyze,))['hard_deps']), [f'h{h_confirm}'])
        self.assertEqual(store.conf()['architecture'], arch_before)
        self.assertEqual(int(store.conf()['plan_version']), ver_before)

        # Legal replan (adding a parallel docs task & adjusting priority) still succeeds
        legal_plan = {
            'architecture': 'Updated Architecture v2',
            'tasks': [
                {'key': f't{t_collect}', 'title': '采集', 'assignee': 'alice', 'owns': ['collect/'], 'deps': [], 'priority': 2},
                {'key': f't{t_prepare}', 'title': '准备', 'assignee': 'bob', 'owns': ['prepare/'], 'deps': [f't{t_collect}']},
                {'key': f't{t_analyze}', 'title': '分析', 'assignee': 'bob', 'owns': ['analyze/'], 'deps': []},
                {'key': 'n1', 'title': '文档', 'assignee': 'alice', 'owns': ['docs/'], 'deps': []},
            ],
        }
        with patch.object(planner, 'request_plan', return_value=legal_plan):
            jid2 = self.req('/api/admin/replan', {'note': '合法重排'})['job_id']
            job2 = self.wait_job(jid2)

        self.assertEqual(job2['state'], 'done')
        self.assertEqual(store.conf()['architecture'], 'Updated Architecture v2')
        self.assertEqual(int(store.conf()['plan_version']), ver_before + 1)
        # Human hard_dep on 分析 is preserved even when model omitted h<id>
        self.assertEqual(json.loads(store.row('SELECT hard_deps FROM tasks WHERE id=?', (t_analyze,))['hard_deps']), [f'h{h_confirm}'])
        self.assertIsNotNone(store.row("SELECT id FROM tasks WHERE title='文档'"))

    # ---------- Scenario 2: Recheck protection, idempotency, and delivery overview visibility ----------

    def test_scenario2_recheck_protected_across_replan_deduped_and_visible_in_overview(self):
        up = self.add_task('接口服务', self.alice, owns=['api/'])
        down = self.add_task('前端联调', self.bob, deps=[up], owns=['web/'])

        # Upstream publishes contract -> downstream proceeds ahead of upstream
        c = self.req('/api/contracts', {'task_id': up, 'body': 'GET /api/data 返回 {items:[]}'}, token='tok_alice')['contract']
        self.assertEqual(c['state'], 'agreed')
        self.req(f'/api/tasks/{down}/start', {}, token='tok_bob', node='node-bob', run='run-bob')
        self.req(f'/api/tasks/{down}/progress', {'status': 'done', 'note': '按约定完成'}, token='tok_bob', node='node-bob', run='run-bob')

        rechecks = store.rows("SELECT * FROM tasks WHERE title LIKE '[约定复核]%'")
        self.assertEqual(len(rechecks), 1)
        rc = rechecks[0]
        self.assertEqual(rc['recheck_source'], down)
        self.assertEqual(rc['recheck_upstream'], f'agent:{up}')
        self.assertEqual(json.loads(rc['hard_deps']), [up])

        # Repeated delivery / retry calling on_done & queue_completion must NOT create duplicate pending rechecks
        with store.tx() as db:
            orchestration.on_done(down, db)
            tasks.queue_completion(db, down, land_paper=False)
        self.assertEqual(len(store.rows("SELECT id FROM tasks WHERE title LIKE '[约定复核]%' AND status!='cancelled'")), 1)

        # Delivery overview exposes pending recheck status
        ov = self.req('/api/overview')['overview']
        self.assertEqual(ov['pending_rechecks'], 1)
        self.assertEqual(ov['delivery_overview']['pending_recheck_count'], 1)
        self.assertEqual(ov['delivery_overview']['pending_rechecks'][0]['id'], rc['id'])
        self.assertEqual(ov['delivery_overview']['pending_rechecks'][0]['source_task'], down)
        down_view = next(t for t in ov['tasks'] if t['id'] == down)
        self.assertTrue(down_view['recheck_pending'])
        self.assertEqual(down_view['pending_rechecks'], [rc['id']])

        # Replan where model completely OMITS the recheck task -> still preserved and trackable!
        ms = store.rows("SELECT id,name FROM members WHERE role IN ('admin','member')")
        planner.apply_plan({
            'tasks': [
                {'key': f't{up}', 'title': '接口服务', 'assignee': 'alice', 'owns': ['api/']},
                {'key': 'n_extra', 'title': '补充测试', 'assignee': 'bob', 'owns': ['tests/']},
            ],
        }, ms, replan=True)
        rc_after = store.row('SELECT * FROM tasks WHERE id=?', (rc['id'],))
        self.assertIsNotNone(rc_after)
        self.assertEqual(rc_after['recheck_source'], down)
        self.assertEqual(json.loads(rc_after['hard_deps']), [up])

        # Replan that lists the recheck task CAN adjust assignee & priority under existing permissions,
        # while keeping the recheck title, linkage, and upstream hard dependency intact!
        planner.apply_plan({
            'tasks': [
                {'key': f't{up}', 'title': '接口服务', 'assignee': 'alice', 'owns': ['api/']},
                {'key': f't{rc["id"]}', 'title': '试图改名删复核', 'assignee': 'alice', 'priority': 1, 'est_min': 20, 'owns': ['other/'], 'deps': []},
            ],
        }, ms, replan=True)
        rc_mod = store.row('SELECT * FROM tasks WHERE id=?', (rc['id'],))
        self.assertEqual(rc_mod['assignee'], self.alice)
        self.assertEqual(rc_mod['priority'], 1)
        self.assertTrue(rc_mod['title'].startswith('[约定复核]'))
        self.assertEqual(rc_mod['recheck_source'], down)
        self.assertEqual(json.loads(rc_mod['deps']), [up])
        self.assertEqual(json.loads(rc_mod['hard_deps']), [up])
        self.assertEqual(json.loads(rc_mod['owns']), ['web/'])

        # Historical compatibility: a legacy recheck row without recheck_source/recheck_upstream columns
        legacy_id = store.run(
            "INSERT INTO tasks(title,detail,assignee,priority,est_min,deps,owns,accept,created_at,hard_deps) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (f'[约定复核] #{down} 对照#{up}「历史复核」真实产出', 'legacy', self.bob, 5, 10,
             json.dumps([up]), json.dumps(['legacy/']), 'ok', time.time(), json.dumps([up])),
        )
        planner.apply_plan({'tasks': [{'key': f't{up}', 'title': '接口服务', 'assignee': 'alice', 'owns': ['api/']}]}, ms, replan=True)
        self.assertIsNotNone(store.row('SELECT id FROM tasks WHERE id=?', (legacy_id,)))
        ov2 = self.req('/api/overview')['overview']
        self.assertEqual(ov2['delivery_overview']['pending_recheck_count'], 2)

    # ---------- Scenario 3: Stale planning result fenced by pause / title change ----------

    def test_scenario3_admin_pause_and_title_change_fence_stale_plan_results(self):
        # Part A: Admin renames project while planning waits for model
        started_evt = threading.Event()
        release_evt = threading.Event()

        def slow_model(_msgs):
            started_evt.set()
            release_evt.wait(timeout=5)
            return {
                'project_name': '模型旧标题',
                'architecture': 'Stale Arch',
                'tasks': [
                    {'key': 'k1', 'title': '旧规划任务', 'assignee': 'alice', 'owns': ['stale/']},
                ],
            }

        with patch.object(planner, 'request_plan', side_effect=slow_model):
            jid1 = self.req('/api/admin/plan', {})['job_id']
            self.assertTrue(started_evt.wait(timeout=15))   # 测试库表很多时建表检查较慢
            # Admin modifies project title while model is running
            self.req('/api/projects/default', {'name': '管理员新标题'})
            release_evt.set()
            job1 = self.wait_job(jid1)

        self.assertEqual(job1['state'], 'failed')
        self.assertIn('版本', (job1.get('result') or {}).get('error', ''))
        self.assertEqual(store.conf()['project_name'], '管理员新标题')
        self.assertEqual(store.rows('SELECT id FROM tasks'), [])

        # Part B: Admin pauses project while planning waits for model
        started_evt2 = threading.Event()
        release_evt2 = threading.Event()

        def slow_model2(_msgs):
            started_evt2.set()
            release_evt2.wait(timeout=5)
            return {
                'project_name': '暂停期间旧标题',
                'architecture': 'Paused Stale Arch',
                'tasks': [
                    {'key': 'k1', 'title': '暂停期间任务', 'assignee': 'alice', 'owns': ['paused/']},
                ],
            }

        with patch.object(planner, 'request_plan', side_effect=slow_model2):
            jid2 = self.req('/api/admin/plan', {})['job_id']
            self.assertTrue(started_evt2.wait(timeout=3))
            # Admin pauses project
            self.req('/api/projects/default', {'state': 'paused'})
            release_evt2.set()
            job2 = self.wait_job(jid2)

        self.assertEqual(job2['state'], 'failed')
        self.assertEqual(projects.current()['state'], 'paused')
        self.assertEqual(store.conf()['project_name'], '管理员新标题')
        self.assertEqual(store.rows('SELECT id FROM tasks'), [])
        # While paused, new planning requests are rejected with 409
        self.req('/api/admin/plan', {}, status=409)

        # Part C: Admin resumes project -> fresh planning result commits cleanly and keeps admin title
        self.req('/api/projects/default', {'state': 'active'})
        fresh_plan = {
            'project_name': '模型建议标题不应覆盖管理员标题',
            'architecture': 'Fresh Active Arch',
            'tasks': [
                {'key': 'k1', 'title': '活跃项目新鲜任务', 'assignee': 'alice', 'owns': ['fresh/']},
            ],
        }
        with patch.object(planner, 'request_plan', return_value=fresh_plan):
            jid3 = self.req('/api/admin/plan', {})['job_id']
            job3 = self.wait_job(jid3)

        self.assertEqual(job3['state'], 'done')
        self.assertEqual(store.conf()['project_name'], '管理员新标题')
        self.assertEqual(store.conf()['architecture'], 'Fresh Active Arch')
        self.assertEqual(len(store.rows("SELECT id FROM tasks WHERE title='活跃项目新鲜任务'")), 1)

    # ---------- Scenario 4: Section & human task reassignment, author isolation, explicit reuse ----------

    def test_scenario4_section_reassignment_isolates_old_execution_and_tracks_explicit_reuse(self):
        # Create a paper & AI-draft section assigned to Alice (甲)
        pid = papers.create_paper({'title': '2.6.3 协同论文', 'goal': '验证章节改派', 'template': 'none'}, self.admin)
        sid = self.req(f'/api/papers/{pid}/sections', {
            'title': '实验方法',
            'mode': 'ai',
            'owner': self.alice,
            'reviewer': self.admin,
            'dispatch': True,
        })['section_id']
        link = paper_work.writing_link(pid, sid)
        self.assertIsNotNone(link)
        tid = link['ref_id']
        # Require independent review so draft lands via task completion pipeline
        store.run('UPDATE tasks SET review_required=1 WHERE id=?', (tid,))
        draft_path = link['prefix'] + 'draft.md'

        # Alice starts the task with her executor lease and pushes her draft (rev=1)
        self.req(f'/api/tasks/{tid}/start', {}, token='tok_alice', node='node-alice', run='run-alice')
        push1 = self.req('/api/repo/push', {
            'task_id': tid,
            'message': '甲初稿',
            'files': [self.file_item(draft_path, b'# Method Draft by Alice\nValid content over 30 chars for paper section.')],
        }, token='tok_alice', node='node-alice', run='run-alice')
        self.assertEqual(len(push1['accepted']), 1)
        alice_rev = push1['accepted'][0]['rev']

        # Reassign section from Alice (甲) to Bob (乙)
        reassign = self.req(f'/api/papers/sections/{sid}', {'owner': self.bob}, token='tok_admin')
        self.assertIn(tid, reassign['migrated_tasks'])
        # Task migrated to Bob, status reset to todo, Alice's lease deleted
        t_after = store.row('SELECT * FROM tasks WHERE id=?', (tid,))
        self.assertEqual((t_after['assignee'], t_after['status']), (self.bob, 'todo'))
        self.assertIsNone(store.row('SELECT * FROM task_leases WHERE task_id=?', (tid,)))

        # Alice's old executor can NO LONGER push, progress, or review
        self.req('/api/repo/push', {
            'task_id': tid,
            'files': [self.file_item(draft_path, b'Alice sneaky update', base_rev=alice_rev)],
        }, token='tok_alice', node='node-alice', run='run-alice', status=403)
        self.req(f'/api/tasks/{tid}/progress', {'status': 'doing', 'progress': 80},
                 token='tok_alice', node='node-alice', run='run-alice', status=403)

        # Bob CAN claim and start the writing task
        ready_bob = {t['id'] for t in self.req('/api/tasks/ready', token='tok_bob', node='node-bob', run='run-bob')['tasks']}
        self.assertIn(tid, ready_bob)
        self.req(f'/api/tasks/{tid}/start', {}, token='tok_bob', node='node-bob', run='run-bob')

        # Alice's old draft MUST NOT appear in Bob's review manifest or delivery!
        with store.tx() as db:
            _, bob_manifest_rows = task_review.manifest(db, dict(db.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()))
        self.assertEqual(bob_manifest_rows, [])

        # If Bob explicitly reuses Alice's draft.md -> creates a NEW rev owned by Bob with reuse_source & audit
        reuse_push = self.req('/api/repo/push', {
            'task_id': tid,
            'message': '乙显式复用甲初稿',
            'files': [{'path': draft_path, 'reuse': True, 'base_rev': alice_rev}],
        }, token='tok_bob', node='node-bob', run='run-bob')
        self.assertEqual(len(reuse_push['accepted']), 1)
        bob_rev = reuse_push['accepted'][0]['rev']
        self.assertGreater(bob_rev, alice_rev)
        self.assertEqual(reuse_push['accepted'][0]['reuse_source']['rev'], alice_rev)
        self.assertEqual(reuse_push['accepted'][0]['reuse_source']['author'], self.alice)

        # Verify file_history preserves Alice's original record AND Bob's reused record with provenance
        hist = store.rows('SELECT rev,author,task_id,reuse_source FROM file_history WHERE path=? ORDER BY rev', (draft_path,))
        self.assertEqual(len(hist), 2)
        self.assertEqual((hist[0]['rev'], hist[0]['author']), (alice_rev, self.alice))
        self.assertEqual((hist[1]['rev'], hist[1]['author']), (bob_rev, self.bob))
        self.assertEqual(json.loads(hist[1]['reuse_source'])['rev'], alice_rev)
        self.assertEqual(json.loads(hist[1]['reuse_source'])['author'], self.alice)

        # Audit log records repo.reuse and section.edit with migrated_tasks, and historical records stay queryable
        reuse_audits = humans.audit_entries(f'file:{draft_path}', 20)
        self.assertTrue(any(a['kind'] == 'repo.reuse' and a['detail']['source_rev'] == alice_rev for a in reuse_audits))
        sec_audits = humans.audit_entries(f'section:{sid}', 20)
        self.assertTrue(any(a['kind'] == 'paper.section.edit' and tid in a['detail'].get('migrated_tasks', []) for a in sec_audits))

    def test_human_task_reassignment_syncs_running_agent_and_preserves_candidate_executor(self):
        # Case 1: Reassigning a human task with a running Agent delegation migrates the Agent task & revokes lease
        hid1 = self.req('/api/human/tasks', {
            'title': '整理实验数据表', 'criteria': ['输出汇总表'], 'assignee': self.alice, 'reviewer': self.admin,
        })['task_id']
        aid1 = self.req(f'/api/human/tasks/{hid1}/agent', {}, token='tok_alice')['agent_task']
        self.req(f'/api/tasks/{aid1}/start', {}, token='tok_alice', node='node-alice', run='run-alice')
        res = self.req(f'/api/human/tasks/{hid1}', {'assignee': self.bob}, token='tok_admin')
        self.assertIn(aid1, res['migrated_tasks'])
        t1 = store.row('SELECT assignee,status FROM tasks WHERE id=?', (aid1,))
        self.assertEqual((t1['assignee'], t1['status']), (self.bob, 'todo'))
        self.assertIsNone(store.row('SELECT * FROM task_leases WHERE task_id=?', (aid1,)))
        self.req(f'/api/tasks/{aid1}/progress', {'status': 'doing', 'progress': 50},
                 token='tok_alice', node='node-alice', run='run-alice', status=403)
        self.req(f'/api/tasks/{aid1}/start', {}, token='tok_bob', node='node-bob', run='run-bob')

        # Case 2: Candidate artifact produced by Alice preserves Alice as original executor after reassignment;
        # when Bob explicitly submits it, audit records reused_assets while keeping asset.owner == Alice.
        hid2 = self.req('/api/human/tasks', {
            'title': '整理会议纪要', 'criteria': ['列出行动项'], 'assignee': self.alice, 'reviewer': self.admin,
        })['task_id']
        aid2 = self.req(f'/api/human/tasks/{hid2}/agent', {'auto_submit': False}, token='tok_alice')['agent_task']
        self.req(f'/api/tasks/{aid2}/start', {}, token='tok_alice', node='node-alice', run='run-alice')
        self.req('/api/repo/push', {
            'task_id': aid2,
            'files': [self.file_item(f'deliver/h{hid2}/notes.md', b'Meeting notes drafted by Alice.')],
        }, token='tok_alice', node='node-alice', run='run-alice')
        self.req(f'/api/tasks/{aid2}/progress', {'status': 'done', 'note': '完成初稿'},
                 token='tok_alice', node='node-alice', run='run-alice')

        # Reassign hid2 from Alice to Bob after candidate is already produced
        res2 = self.req(f'/api/human/tasks/{hid2}', {'assignee': self.bob}, token='tok_admin')
        self.assertEqual(res2['migrated_tasks'], [])
        detail = self.req(f'/api/human/tasks/{hid2}', token='tok_bob')
        asset_ids = detail['task']['agent_assets']
        self.assertEqual(len(asset_ids), 1)
        asset_row = humans.get_asset(asset_ids[0])
        self.assertEqual(asset_row['owner'], self.alice)

        # Bob explicitly adopts Alice's candidate asset when submitting
        self.req(f'/api/human/tasks/{hid2}/submit', {
            'note': '乙核对并显式复用甲的候选纪要提交审核',
            'checks': [{'done': True}],
            'assets': asset_ids,
        }, token='tok_bob')
        # Asset owner stays Alice; audit records reused_assets
        self.assertEqual(humans.get_asset(asset_ids[0])['owner'], self.alice)
        audits = humans.audit_entries(f'task:{hid2}', 30)
        submit_audit = next(a for a in audits if a['kind'] == 'task.submit')
        self.assertEqual(submit_audit['detail']['reused_assets'][0]['asset_id'], asset_ids[0])
        self.assertEqual(submit_audit['detail']['reused_assets'][0]['source_owner'], self.alice)


if __name__ == '__main__':
    unittest.main()
