"""Regression checks for task claims, delivery and revision-based synchronization."""
import argparse
import base64
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from threading import Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT / 'client')]

import app
import dispatch
import humans
import jobs
import orchestration
import planner
import recovery
import scheduling
import store
import tasks
import teamagent
import teamctl


class ExecutionConsistency(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.recover = recovery.run_once
        for p in (
            patch.object(store, 'STORAGE', tmp.name),
            patch.object(store, 'DB_PATH', str(self.root / 'hub.sqlite3')),
            patch.object(store, '_ready', False),
            patch.object(store, '_tenant_ready', set()),
            patch.dict(app.app.config, TESTING=True),
            patch.object(recovery, 'run_once', return_value={}),
            patch.object(dispatch, 'maybe_auto_balance', return_value=None),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.client = app.app.test_client()
        self.owner = store.run("INSERT INTO members(name,role,token) VALUES('owner','admin','owner')")
        self.worker = store.run("INSERT INTO members(name,role,token) VALUES('worker','member','worker')")

    def req(self, path, body=None, *, token='worker', status=200, node='', run=''):
        headers = {'Authorization': f'Bearer {token}'}
        if node:
            headers['X-Agent-Node'] = node
        if run:
            headers['X-Task-Run'] = run
        r = self.client.open(path, method='GET' if body is None else 'POST', json=body, headers=headers)
        self.assertEqual(r.status_code, status, (path, r.get_json(silent=True)))
        return r.get_json()

    def add_task(self, title, owns=None, **values):
        fields = dict(title=title, owns=json.dumps(owns or [f'{title}/']), assignee=self.worker, created_at=time.time())
        fields.update(values)
        return store.run(f"INSERT INTO tasks({','.join(fields)}) VALUES({','.join('?' for _ in fields)})", tuple(fields.values()))

    def ping(self, node, run, *, token='worker'):
        self.req('/api/agent/ping', {'mode': 'executor', 'node': node, 'accepting': True},
                 token=token, node=node, run=run)

    @staticmethod
    def file(path, content, base_rev=0):
        return dict(path=path, content_b64=base64.b64encode(content).decode(), base_rev=base_rev)

    def test_unfinished_dependencies_cooldown_and_cycles_consistent(self):
        up = self.add_task('up')
        down = self.add_task('down', deps=json.dumps([up]))
        blocked = self.add_task('blocked', status='blocked', attempts=1, blocked_at=time.time())
        cycle_a = self.add_task('cycle-a')
        cycle_b = self.add_task('cycle-b', deps=json.dumps([cycle_a]), hard_deps=json.dumps([cycle_a]))
        store.run('UPDATE tasks SET deps=?,hard_deps=? WHERE id=?', (json.dumps([cycle_b]), json.dumps([cycle_b]), cycle_a))
        ids = {t['id'] for t in self.req('/api/tasks/ready')['tasks']}
        self.assertEqual(ids, {up})
        for tid in (down, blocked, cycle_a, cycle_b):
            self.req(f'/api/tasks/{tid}/start', {}, status=409)
        self.assertTrue(any(s['kind'] == 'cycle' for s in orchestration.analyze()['suggestions']))

    def test_device_claim_fences_other_devices_and_restarted_session(self):
        tid = self.add_task('app', owns=['src/'])
        overlap = self.add_task('ui', owns=['SRC/web/'])
        first, second = dict(node='laptop', run='s1'), dict(node='desktop', run='s2')
        self.ping(**first)
        self.ping(**second)
        self.assertEqual(self.req(f'/api/tasks/{tid}/start', {}, **first)['assignee'], self.worker)
        self.req(f'/api/tasks/{tid}/start', {}, status=409, **second)
        self.req(f'/api/tasks/{overlap}/start', {}, status=409, **second)
        body = {'task_id': tid, 'files': [self.file('src/main.py', b'data')]}
        self.req('/api/repo/push', body, status=409, **second)
        self.req(f'/api/tasks/{tid}/progress', {'status': 'blocked'}, status=409, **second)
        self.req('/api/logs', {'task_id': tid, 'text': 'stale device'}, status=409, **second)
        restarted = dict(node='laptop', run='s3')
        self.ping(**restarted)
        self.req(f'/api/tasks/{tid}/start', {}, **restarted)
        self.req('/api/repo/push', body, status=409, **first)
        self.assertEqual(len(self.req('/api/repo/push', body, **restarted)['accepted']), 1)

    def test_online_lease_survives_silent_long_work(self):
        tid = self.add_task('experiment')
        self.ping('laptop', 's1')
        self.ping('other', 's2', token='owner')
        self.req(f'/api/tasks/{tid}/start', {}, node='laptop', run='s1')
        old = time.time() - 181
        store.run('UPDATE tasks SET started_at=?,created_at=? WHERE id=?', (old, old, tid))
        store.run('UPDATE events SET ts=? WHERE task_id=?', (old, tid))
        self.assertEqual(self.recover(force=True)['moves'], [])
        store.run("UPDATE agent_runtime SET seen=? WHERE node='laptop'", (old,))
        self.assertEqual([m['task'] for m in self.recover(force=True)['moves']], [tid])

    def test_expired_slot_still_requires_replanning(self):
        self.ping('laptop', 's1')
        now = time.time()
        tid = self.add_task('slot', planned_start=now - 3600, planned_end=now - 60)
        self.assertEqual(self.recover(force=True)['released'], [])
        self.assertEqual(self.req('/api/tasks/ready', node='laptop', run='s1')['tasks'], [])
        self.req(f'/api/tasks/{tid}/start', {}, node='laptop', run='s1', status=409)

    def test_same_author_stale_write_conflicts_and_rebased_write_succeeds(self):
        tid = self.add_task('sync', owns=['src/'])
        path = 'src/main.py'
        first = self.req('/api/repo/push', {'task_id': tid, 'files': [self.file(path, b'first')]})
        stale = self.req('/api/repo/push', {'task_id': tid, 'files': [self.file(path, b'next')]})
        self.assertEqual(stale['accepted'], [])
        self.assertEqual(stale['conflicts'][0]['server_rev'], first['rev'])
        current = self.req('/api/repo/push', {'task_id': tid, 'files': [self.file(path, b'next', first['rev'])]})
        self.assertEqual(current['accepted'][0]['path'], path)

    def test_deleted_file_can_be_recreated_from_the_downloaded_tombstone(self):
        tid = self.add_task('sync', owns=['src/'])
        path = 'src/main.py'
        added = self.req('/api/repo/push', {'task_id': tid, 'files': [self.file(path, b'old')]})
        deleted = self.req('/api/repo/push', {'task_id': tid, 'files': [
            {'path': path, 'delete': True, 'base_rev': added['rev']}]})
        cfg = {'dir': str(self.root / 'workspace')}
        with patch.object(teamctl, 'call', side_effect=lambda path, **kwargs: self.req(path)):
            self.assertTrue(teamctl.cmd_pull(argparse.Namespace(quiet=True), cfg))
        base = teamctl.push_baseline(teamctl.load_state(cfg), path, teamctl.sha(b'recreated'))
        self.assertEqual(base, deleted['rev'])
        self.assertEqual(len(self.req('/api/repo/push', {
            'task_id': tid, 'files': [self.file(path, b'recreated', base)]})['accepted']), 1)

    def test_whole_revision_and_retry_after_local_write_failure(self):
        tid = self.add_task('sync', owns=['src/'])
        files = [self.file(f'src/{i:03}.txt', str(i).encode()) for i in range(401)]
        r = self.req('/api/repo/push', {'task_id': tid, 'files': files})
        self.assertEqual(len(r['accepted']), 401)
        workspace = self.root / 'workspace'
        block = workspace / 'src' / '001.txt'
        block.mkdir(parents=True)
        cfg = {'dir': str(workspace)}
        teamctl.save_state(cfg, {'rev': r['rev'], 'files': {}})  # Earlier client had skipped a file.

        def call(path, **kwargs):
            return self.req(path)

        with patch.object(teamctl, 'call', side_effect=call):
            self.assertFalse(teamctl.cmd_pull(argparse.Namespace(quiet=True), cfg))
            self.assertEqual(teamctl.load_state(cfg)['rev'], 0)
            block.rmdir()
            self.assertTrue(teamctl.cmd_pull(argparse.Namespace(quiet=True), cfg))
        self.assertEqual(len(list((workspace / 'src').glob('*.txt'))), 401)
        self.assertEqual((workspace / 'src' / '400.txt').read_text(), '400')
        self.assertEqual(teamctl.load_state(cfg)['rev'], r['rev'])

    def test_stub_creates_hard_followup_and_delivery_is_retried(self):
        up = self.add_task('up', status='blocked', attempts=2, blocked_at=time.time())
        down = self.add_task('down', deps=json.dumps([up]))
        self.req(f'/api/tasks/{down}/start', {})
        hid = store.run("INSERT INTO human_tasks(title,agent_task) VALUES('delegated',?)", (down,))
        with patch.object(humans, 'on_agent_done', side_effect=OSError('temporary storage error')):
            result = self.req(f'/api/tasks/{down}/progress', {'status': 'done'})
        self.assertEqual(result['delivery'], 'pending')
        followups = store.rows("SELECT * FROM tasks WHERE title LIKE '[约定复核]%'")
        self.assertEqual([json.loads(t['hard_deps']) for t in followups], [[up]])
        store.run('UPDATE task_deliveries SET claim=0 WHERE task_id=?', (down,))
        with patch.object(humans, 'on_agent_done') as deliver:
            tasks.retry_deliveries()
            tasks.retry_deliveries()
            deliver.assert_called_once_with(down, [])
        self.assertEqual(self.req(f'/api/tasks/{down}')['delivery']['human_pending'], 0)
        self.assertIsNotNone(hid)

    def test_delivery_retry_reads_original_artifact_after_successor_commit(self):
        tid = self.add_task('original', owns=['deliver/'])
        path = 'deliver/result.txt'
        initial = self.req('/api/repo/push', {'task_id': tid, 'files': [self.file(path, b'original')]})
        store.run("INSERT INTO human_tasks(title,agent_task) VALUES('delegated',?)", (tid,))
        with patch.object(humans, 'on_agent_done', side_effect=OSError('temporary')):
            self.assertEqual(self.req(f'/api/tasks/{tid}/progress', {'status': 'done'})['delivery'], 'pending')
        successor = self.add_task('successor', owns=['deliver/'])
        updated = self.req('/api/repo/push', {'task_id': successor, 'files': [self.file(path, b'new', initial['rev'])]})
        self.assertEqual(len(updated['accepted']), 1)
        store.run('UPDATE task_deliveries SET claim=0 WHERE task_id=?', (tid,))
        with patch.object(humans, 'on_agent_done') as deliver:
            tasks.retry_deliveries()
        self.assertEqual(deliver.call_args.args[1][0]['content'], b'original')

    def test_planning_single_claim_and_overlapping_output_rejected(self):
        store.set_cfg('brief', 'fixture')
        store.set_cfg('relay_url', 'https://example.invalid/v1')
        jid = store.run("INSERT INTO jobs(kind,state,created_at,lease_until) VALUES('plan','running',?,?)",
                        (time.time() - 601, time.time() + jobs.LEASE_SECONDS))
        with patch.object(jobs, 'run_existing') as run:
            tasks.maybe_auto_plan()
            self.assertEqual(jobs.start_planning('replan', planner.do_replan), (jid, True))
            run.assert_not_called()
        result = {'tasks': [
            dict(key='a', title='Web', assignee='owner', owns=['web/']),
            dict(key='b', title='UI', assignee='worker', owns=['WEB/src/']),
        ]}
        with self.assertRaisesRegex(ValueError, 'owns 重叠'):
            planner.parse_plan(json.dumps(result))

    def test_cancelled_delegation_is_terminal_and_retains_dependency(self):
        human = self.req('/api/human/tasks', {'title': 'Write a note', 'criteria': ['Draft ready'],
                        'assignee': self.worker}, token='owner')['task_id']
        tid = self.req(f'/api/human/tasks/{human}/agent', {})['agent_task']
        downstream = self.req('/api/human/tasks', {'title': 'Review note', 'criteria': ['Note checked'],
                              'assignee': self.worker, 'wait_tasks': [tid]}, token='owner')['task_id']
        plan = {'tasks': [dict(key='new', title='New development work', assignee='owner', owns=['code/'])]}
        members = store.rows('SELECT id,name FROM members')
        planner.apply_plan(plan, members, replan=True)
        self.assertEqual(store.row('SELECT status FROM tasks WHERE id=?', (tid,))['status'], 'todo')
        self.ping('device', 'run')
        self.req(f'/api/tasks/{tid}/start', {}, node='device', run='run')
        self.req(f'/api/human/tasks/{human}/agent', {'cancel': True})
        self.ping('backup', 'run', token='owner')
        self.assertFalse(any(m['task'] == tid for m in self.recover(force=True)['moves']))
        self.assertFalse(self.req(f'/api/tasks/{tid}', node='device', run='run')['execution_allowed'])
        self.assertEqual(store.row('SELECT status FROM tasks WHERE id=?', (tid,))['status'], 'cancelled')
        self.req(f'/api/human/tasks/{downstream}/start', {}, status=409)

    def test_human_criteria_updates_invalidate_approved_agent_snapshot(self):
        hid = self.req('/api/human/tasks', {'title': 'Write a note', 'criteria': ['Provide draft'],
                       'assignee': self.worker}, token='owner')['task_id']
        tid = self.req(f'/api/human/tasks/{hid}/agent', {'auto_submit': True, 'independent_review': True})['agent_task']
        self.req(f'/api/tasks/{tid}/start', {})
        path = f'deliver/h{hid}/draft.md'
        self.req('/api/repo/push', {'task_id': tid, 'files': [self.file(path, b'Old draft only')]})
        response = {'checks': [{'index': 0, 'criterion': 'Provide draft', 'verdict': 'pass',
                                'path': path, 'evidence': 'Draft attached'}]}
        with patch.object(jobs, 'run_existing', side_effect=lambda jid, fn, *a: fn(*a) and jid), \
             patch.object(jobs, 'model_json', return_value=response):
            self.req(f'/api/tasks/{tid}/agent-review', {})
        self.req(f'/api/human/tasks/{hid}', {'criteria': ['Provide signed approval']}, token='owner')
        self.req(f'/api/tasks/{tid}/progress', {'status': 'done'}, status=409)
        self.assertEqual(self.req(f'/api/human/tasks/{hid}')['submissions'], [])

    def test_other_worker_respects_current_job_lease_and_expiry(self):
        running, release = Event(), Event()

        def work():
            running.set()
            release.wait(5)
            return {'result': True}

        jid = jobs.start('fixture', work)
        try:
            self.assertTrue(running.wait(5))
            with patch.object(jobs, '_is_running', return_value=False):
                self.assertEqual(self.req(f'/api/jobs/{jid}')['job']['state'], 'running')
                expired = store.run("INSERT INTO jobs(kind,state,created_at,lease_until) VALUES('fixture','running',?,?)",
                                    (time.time() - 100, time.time() - 10))
                self.assertEqual(self.req(f'/api/jobs/{expired}')['job']['state'], 'error')
        finally:
            release.set()
            until = time.monotonic() + 5
            while jobs._is_running(jid) and time.monotonic() < until:
                time.sleep(.02)
        self.assertEqual(self.req(f'/api/jobs/{jid}')['job']['state'], 'done')

    def test_progress_clears_recovery_only_after_an_increase(self):
        tid = self.add_task('handoff', recovery_tried='[2]', recovery_note='original')
        self.req(f'/api/tasks/{tid}/start', {})
        self.req(f'/api/tasks/{tid}/progress', {'progress': 0})
        row = lambda: store.row('SELECT recovery_tried,recovery_note FROM tasks WHERE id=?', (tid,))
        self.assertEqual(row(), {'recovery_tried': '[2]', 'recovery_note': 'original'})
        self.req(f'/api/tasks/{tid}/progress', {'progress': 10})
        self.assertEqual(row(), {'recovery_tried': '[]', 'recovery_note': ''})

    def test_paper_archive_defers_draft_and_restoring_retries_delivery(self):
        pid = self.req('/api/papers', {'title': 'Working paper'}, token='owner')['paper_id']
        sid = self.req(f'/api/papers/{pid}/sections', {'title': 'Introduction', 'mode': 'ai',
                       'owner': self.worker}, token='owner')['section_id']
        self.req(f'/api/papers/{pid}/dispatch-writing', {}, token='owner')
        link = store.row("SELECT ref_id,prefix FROM paper_links WHERE paper_id=? AND category='writing'", (pid,))
        tid, path = link['ref_id'], link['prefix'] + 'draft.md'
        self.req(f'/api/tasks/{tid}/start', {'independent_review': True})
        self.req(f'/api/papers/{pid}', {'status': 'archived'}, token='owner')
        self.req('/api/repo/push', {'task_id': tid, 'files': [self.file(path, b'An original introduction.')]}, status=409)
        self.req(f'/api/tasks/{tid}/progress', {'status': 'done'}, status=409)
        self.req(f'/api/papers/{pid}', {'status': 'active'}, token='owner')
        self.req('/api/repo/push', {'task_id': tid, 'files': [self.file(path, b'An original introduction.')]})
        response = {'checks': [{'index': 0, 'criterion': 'Draft exists', 'verdict': 'pass',
                                'path': path, 'evidence': 'Introduction attached'}]}
        with patch.object(jobs, 'run_existing', side_effect=lambda jid, fn, *a: fn(*a) and jid), \
             patch.object(jobs, 'model_json', return_value=response):
            self.req(f'/api/tasks/{tid}/agent-review', {})
        with patch.object(tasks, 'try_delivery', return_value='pending'):
            self.req(f'/api/tasks/{tid}/progress', {'status': 'done'})
        self.req(f'/api/papers/{pid}', {'status': 'archived'}, token='owner')
        self.assertEqual(tasks.try_delivery(tid), 'pending')
        self.req(f'/api/papers/{pid}', {'status': 'active'}, token='owner')
        tasks.retry_deliveries()
        self.assertEqual(self.req(f'/api/tasks/{tid}')['delivery']['paper_pending'], 0)
        self.assertEqual(store.row('SELECT content FROM paper_sections WHERE id=?', (sid,))['content'], 'An original introduction.')

    def test_scheduling_preserves_the_only_eligible_owner(self):
        nodes = [dict(key='flexible', owners=[self.owner, self.worker], seconds=3600, deps=[]),
                 dict(key='fixed', owners=[self.owner], seconds=3600, deps=[])]
        now = time.time()
        result = scheduling.allocate(nodes, {}, now, now + 3600)
        self.assertEqual(result['flexible']['owner'], self.worker)
        self.assertEqual(result['fixed']['issue'], '')

    def test_failed_self_check_survives_a_later_done_attempt(self):
        task = dict(id=1, assignee=self.worker, title='server', owns=['src/'], accept='self-test passes', steal=True)
        agent = teamagent.Agent({'native_tools': False, 'team_experience': False}, lambda _: None)
        replies = [
            {'run': ['fixture-check'], 'say': 'test'},
            {'done': True, 'say': 'premature'},
            {'run': ['fixture-check'], 'done': True, 'say': 'tested'},
        ]

        def call(cfg, path, body=None):
            if path == '/api/tasks/1':
                return {'task': {'status': 'doing', 'assignee': self.owner}, 'execution_allowed': True}
            return {'ok': True, 'assignee': self.owner}

        with (
            patch.object(teamctl, 'HOME', str(self.root)),
            patch.object(agent, 'call', side_effect=call),
            patch.object(agent, 'pull', return_value=True),
            patch.object(agent, 'push', return_value=(1, [], True)),
            patch.object(teamagent, 'llm_chat', side_effect=[(json.dumps(r), 'stop') for r in replies]) as model,
            patch.object(teamagent, 'run_cmd', side_effect=['exit=1\nfailed', 'exit=0\npassed']),
            patch.object(agent, 'report_done', return_value=True) as complete,
        ):
            agent.work({'dir': str(self.root)}, task, '')
        self.assertEqual(model.call_count, 3)
        self.assertIn('请重跑尚未通过的自测', model.call_args.args[1][-1]['content'])
        complete.assert_called_once_with({'dir': str(self.root)}, 1, 'tested')
