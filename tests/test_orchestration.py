"""任务编排: 串行/并行区分、关键路径、前提约定(先行开工、默认生效、复核任务)、人员任务进入统一编排、我的待办汇总。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import app, dispatch, orchestration, planner, recovery, store  # noqa: E402


class GraphTests(unittest.TestCase):
    def test_serial_chain_parallel_and_contract_gain(self):
        nodes = {k: {'dur': d} for k, d in (('a1', 30), ('a2', 20), ('a3', 10), ('a4', 15))}
        edges = [('a1', 'a2', 'wait'), ('a2', 'a3', 'wait')]
        r = orchestration.analyze_graph(nodes, edges)
        self.assertEqual([r['nodes'][k]['mode'] for k in ('a1', 'a2', 'a3', 'a4')], ['parallel', 'serial', 'serial', 'parallel'])
        self.assertEqual(r['chains'], [['a1', 'a2', 'a3']])
        self.assertEqual(r['critical'], ['a1', 'a2', 'a3'])
        self.assertEqual(r['makespan'], 60)
        self.assertTrue(r['nodes']['a1']['critical'])
        self.assertFalse(r['nodes']['a4']['critical'])
        self.assertEqual(r['nodes']['a4']['slack'], 45)
        self.assertEqual([w['wave'] for w in r['waves']], [1, 2, 3])
        # 为 a1 写约定后 a2 改为开始-开始: 与 a1 同批开工, 整体缩短
        r2 = orchestration.analyze_graph(nodes, [('a1', 'a2', 'contract'), ('a2', 'a3', 'wait')])
        self.assertEqual(r2['nodes']['a2']['mode'], 'contract')
        self.assertEqual(r2['nodes']['a2']['wave'], 1)
        self.assertEqual(r2['makespan'], 30)
        self.assertEqual(r2['makespan_serial'], 60)

    def test_done_nodes_and_cycles(self):
        nodes = {'a1': {'dur': 10, 'done': True}, 'a2': {'dur': 5}, 'h1': {'dur': 5}, 'a3': {'dur': 5}}
        r = orchestration.analyze_graph(nodes, [('a1', 'a2', 'wait'), ('h1', 'a3', 'wait'), ('a3', 'h1', 'wait')])
        self.assertEqual(r['nodes']['a1']['mode'], 'done')
        self.assertEqual(r['nodes']['a2']['mode'], 'parallel')   # 上游已完成, 不再等待
        self.assertEqual(len(r['cycles']), 1)
        self.assertEqual(len(r['order']), 3)


class ReminderFilterTests(unittest.TestCase):
    def test_dismiss_snooze_and_hide(self):
        sys.path.insert(0, str(ROOT / 'client'))
        from agent_studio import visible_reminders
        items = [{'key': 'p:human_task:1', 'urgency': 2, 'updated': 100}, {'key': 'p:issue:2', 'urgency': 3, 'updated': 50}]
        self.assertEqual(len(visible_reminders(items, {})), 2)
        # “知道了”之后没有更新就不再显示, 有更新会再次提醒
        self.assertEqual([x['key'] for x in visible_reminders(items, {'dismissed': {'p:human_task:1': 100}})], ['p:issue:2'])
        self.assertEqual(len(visible_reminders([dict(items[0], updated=101)], {'dismissed': {'p:human_task:1': 100}})), 1)
        # 暂停期间只放行新出现的紧急事项
        snoozed = {'snooze_until': time.time() + 600, 'seen': ['p:issue:2']}
        self.assertEqual(visible_reminders(items, snoozed), [])
        self.assertEqual(len(visible_reminders(items + [{'key': 'p:contract:9', 'urgency': 3}], snoozed)), 1)
        # 隐藏后, 只有出现新事项才重新显示
        self.assertEqual(visible_reminders(items, {'hidden': ['p:human_task:1', 'p:issue:2']}), [])
        self.assertEqual(len(visible_reminders(items + [{'key': 'p:x:3', 'urgency': 1}], {'hidden': ['p:human_task:1', 'p:issue:2']})), 3)


class OrchestrationApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        for p in (patch.dict(app.app.config, TESTING=True), patch.object(recovery, 'run_once', return_value={}),
                  patch.object(dispatch, 'maybe_auto_balance', return_value=None)):
            p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.admin = self.member('lead', 'admin', 'a')
        self.wang = self.member('wang', 'member', 'b')
        self.li = self.member('li', 'member', 'c')

    def member(self, name, role, token):
        return store.run('INSERT INTO members(name,role,token,created_at) VALUES(?,?,?,?)', (name, role, token, time.time()))

    def req(self, path, body=None, token='a', status=200):
        r = self.c.open(path, method='GET' if body is None else 'POST', json=body, headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(r.status_code, status, (path, r.status_code, r.get_json(silent=True)))
        return r.get_json(silent=True)

    def task(self, title, owner, deps=(), est=30, status='todo', **kw):
        cols = dict(title=title, assignee=owner, status=status, est_min=est, deps=json.dumps(list(deps)), owns=json.dumps([f'{title}/']),
                    created_at=time.time(), **kw)
        return store.run(f"INSERT INTO tasks({','.join(cols)}) VALUES({','.join('?' * len(cols))})", list(cols.values()))

    def ready(self, token):
        return {t['id']: t for t in self.req('/api/tasks/ready', token=token)['tasks']}

    def done(self, tid, token):
        self.req(f'/api/tasks/{tid}/start', {}, token=token)
        self.req(f'/api/tasks/{tid}/progress', {'status': 'done', 'note': 'ok'}, token=token)

    def test_todo_confirmation_preview_is_personal_and_atomic(self):
        first = self.task('第一项', self.wang, confirm_state='pending')
        other = self.task('他人的任务', self.li, confirm_state='pending')
        feed = self.req('/api/me/todo', token='b')
        self.assertEqual([item['id'] for item in feed['items'] if item['kind'] == 'task_confirm'], [first])
        target = f'/api/me/todo?target=task_confirm:{first}'
        self.assertEqual(self.req(target, token='b')['item']['member_id'], self.wang)
        self.req(target, token='c', status=404)
        late = self.task('预览后增加', self.wang, confirm_state='pending')
        batch = '/api/tasks/confirm-mine'
        self.req(batch, {'task_ids': [first, other]}, token='b', status=409)
        self.assertEqual(self.req(target, token='b')['item']['id'], first)
        self.assertEqual(self.req(batch, {'task_ids': [first]}, token='b')['task_ids'], [first])
        self.req(batch, {'task_ids': [first, late]}, token='b', status=409)
        self.req(target, token='b', status=404)
        self.assertEqual(self.req(batch, {}, token='b')['task_ids'], [late])

    def test_contract_unlocks_serial_dependency_and_creates_recheck(self):
        up = self.task('api', self.wang, est=60)
        down = self.task('ui', self.li, deps=[up])
        self.assertNotIn(down, self.ready('c'))
        flow = {t['id']: t['flow'] for t in self.req('/api/overview')['overview']['tasks']}
        self.assertEqual((flow[up]['mode'], flow[down]['mode']), ('parallel', 'serial'))
        # 上游负责人本人写下约定: 立即生效, 下游按约定先行
        c = self.req('/api/contracts', {'task_id': up, 'body': 'GET /api/items 返回 [{id,name}]，下游先用桩数据', 'assumptions': ['分页默认 20']}, token='b')['contract']
        self.assertEqual(c['state'], 'agreed')
        r = self.ready('c')
        self.assertIn(down, r)
        self.assertEqual(r[down]['contract_deps'][0]['task'], up)
        self.assertEqual(r[down]['stub_deps'], [])
        self.assertEqual({t['id']: t['flow'] for t in self.req('/api/overview')['overview']['tasks']}[down]['mode'], 'contract')
        started = self.req(f'/api/tasks/{down}/start', {}, token='c')
        self.assertEqual(started['contract_used'][0]['version'], 1)
        self.req(f'/api/tasks/{down}/progress', {'status': 'done', 'note': '按约定完成'}, token='c')
        # 下游先于上游完成: 自动生成依赖上游真实产出的复核任务, 同一负责人, 上游完成前不能开工
        recheck = store.row("SELECT * FROM tasks WHERE title LIKE '[约定复核]%'")
        self.assertEqual((recheck['assignee'], json.loads(recheck['deps']), json.loads(recheck['hard_deps'])), (self.li, [up], [up]))
        self.assertNotIn(recheck['id'], self.ready('c'))
        self.done(up, 'b')
        self.assertEqual(store.row('SELECT state FROM contracts')['state'], 'fulfilled')
        self.assertIn(recheck['id'], self.ready('c'))

    def test_hard_dependency_is_not_unlocked_by_contract(self):
        up = self.task('api', self.wang)
        down = self.task('deploy', self.li, deps=[up], hard_deps=json.dumps([up]))
        self.req('/api/contracts', {'task_id': up, 'body': '接口约定：POST /api/run 返回 {ok}'}, token='a')
        self.assertNotIn(down, self.ready('c'))
        store.run("UPDATE tasks SET status='review' WHERE id=?", (up,))
        self.assertNotIn(down, self.ready('c'))
        self.req(f'/api/tasks/{down}/start', {}, token='c', status=409)

    def test_project_gate_applies_to_new_tasks_and_releases_after_cancel(self):
        running = self.task('running', self.wang, accept='核验 running/report.json')
        self.req(f'/api/tasks/{running}/start', {}, token='b')
        gid = self.req('/api/human/gates', {'template': 'schedule', 'assignee': self.li})['task_id']
        agent = self.task('new', self.wang, accept='核验 new/summary.json')
        human = self.req('/api/human/tasks', {'title': '访谈', 'criteria': ['准备问卷'], 'assignee': self.wang})['task_id']
        self.assertIn(running, self.ready('b'))
        self.assertNotIn(agent, self.ready('b'))
        todo = self.req('/api/me/todo', token='b')['items']
        self.assertFalse(any(i['kind'] == 'human_task' and i['id'] == human for i in todo))
        self.req(f'/api/human/gates/{gid}/cancel', {})
        self.assertIn(agent, self.ready('b'))
        self.req(f'/api/human/tasks/{human}/start', {}, token='b')

    def test_agent_proposal_waits_for_owner_then_defaults(self):
        up = self.task('model', self.wang)
        down = self.task('report', self.li, deps=[up])
        c = self.req('/api/contracts', {'task_id': up, 'body': 'results.json 含 accuracy 与 f1 字段', 'agent': True, 'default_hours': 1}, token='c')['contract']
        self.assertEqual((c['state'], c['effective']), ('proposed', False))
        self.assertNotIn(down, self.ready('c'))
        self.req(f"/api/contracts/{c['id']}/agree", {}, token='c', status=403)            # 下游成员不能替上游确认
        self.req(f"/api/contracts/{c['id']}/reject", {'agent': True, 'note': 'reject'}, token='b', status=403)  # Agent 不能代拒绝
        todo = self.req('/api/me/todo', token='b')
        self.assertIn('contract', [x['kind'] for x in todo['items']])
        store.run('UPDATE contracts SET default_ts=?', (time.time() - 1,))                    # 到期无人拒绝: 默认生效
        self.assertIn(down, self.ready('c'))
        self.req(f"/api/contracts/{c['id']}/reject", {}, token='b', status=409)               # 拒绝须写原因
        self.req(f"/api/contracts/{c['id']}/reject", {'note': '字段名改为 macro_f1'}, token='b')
        self.assertNotIn(down, self.ready('c'))
        c2 = self.req('/api/contracts', {'task_id': up, 'body': 'results.json 含 accuracy 与 macro_f1 字段'}, token='b')['contract']
        self.assertEqual((c2['state'], c2['version']), ('agreed', 1))
        self.assertIn(down, self.ready('c'))

    def test_human_task_contract_unlocks_waiting_agent_and_feeds_todo(self):
        hid = self.req('/api/human/tasks', {'title': '采集现场数据', 'criteria': ['提交 CSV'], 'assignee': self.li, 'reviewer': self.admin,
                                            'est_min': 240}, token='a')['task_id']
        agent = self.task('analysis', self.wang, wait_human=json.dumps([hid]))
        self.assertNotIn(agent, self.ready('b'))
        todo = self.req('/api/me/todo', token='c')
        item = next(x for x in todo['items'] if x['kind'] == 'human_task')
        self.assertEqual((item['id'], item['blocking'], item['urgency']), (hid, 1, 3))
        c = self.req('/api/contracts', {'kind': 'human', 'task_id': hid, 'body': 'data.csv 列为 time,count,site，先用合成数据', 'agent': True}, token='b')['contract']
        self.assertEqual(c['state'], 'proposed')
        self.req(f"/api/contracts/{c['id']}/agree", {}, token='c')
        r = self.ready('b')
        self.assertEqual(r[agent]['contract_deps'][0]['kind'], 'human')
        # 我的待办里不再把它算作“阻塞 Agent”
        item = next(x for x in self.req('/api/me/todo', token='c')['items'] if x['kind'] == 'human_task')
        self.assertEqual(item['blocking'], 0)
        view = self.req('/api/orchestration')['orchestration']
        node = next(n for n in view['nodes'] if n['key'] == f'a{agent}')
        self.assertEqual(node['mode'], 'contract')
        self.assertEqual(next(n for n in view['nodes'] if n['key'] == f'h{hid}')['dur'], 240)

    def test_human_prerequisites_upcoming_and_review_items(self):
        build = self.task('build', self.wang, status='doing', progress=70)
        hid = self.req('/api/human/tasks', {'title': '人工验收演示', 'criteria': ['录屏'], 'assignee': self.li, 'reviewer': self.admin,
                                            'wait_tasks': [build]}, token='a')['task_id']
        items = self.req('/api/me/todo', token='c')['items']
        self.assertEqual([x['kind'] for x in items], ['upcoming'])
        view = self.req('/api/orchestration')['orchestration']
        self.assertIn(('a%d' % build, 'h%d' % hid, 'required'), [(e['from'], e['to'], e['type']) for e in view['edges']])
        store.run("UPDATE tasks SET status='done' WHERE id=?", (build,))
        self.req(f'/api/human/tasks/{hid}/submit', {'note': '已完成人工验收录屏，文件在资料库演示目录', 'checks': [{'done': True}]}, token='c')
        todo = self.req('/api/me/todo', token='a')
        self.assertEqual([x['kind'] for x in todo['items']], ['human_review'])
        self.assertEqual(todo['counts']['total'], 1)

    def test_critical_path_runs_first_and_suggestions(self):
        side = self.task('side', self.wang, est=10, priority=1)
        head = self.task('core', self.wang, est=20, priority=5)
        self.task('tail', self.li, deps=[head], est=120)
        order = [t['id'] for t in self.req('/api/tasks/ready', token='b')['tasks']]
        self.assertEqual(order[:2], [head, side])
        view = self.req('/api/orchestration')['orchestration']
        self.assertEqual(view['suggestions'][0]['kind'], 'contract')
        self.assertEqual(view['suggestions'][0]['target'], {'kind': 'agent', 'id': head})
        self.assertGreater(view['makespan'], 0)

    def agent_run(self, hid, files, token='c'):
        """模拟负责人的 Agent 执行代办任务: 推送成果文件后完成。"""
        aid = store.row('SELECT agent_task FROM human_tasks WHERE id=?', (hid,))['agent_task']
        for path, data in files.items():
            store.run('INSERT INTO files(path,rev,sha,size,author,task_id,updated_at,deleted,content) VALUES(?,?,?,?,?,?,?,0,?)',
                      (path, 1, 'x', len(data), self.li, aid, time.time(), data))
        self.done(aid, token)
        return aid

    def test_agent_delegation_auto_submits_and_manual_upload_replaces_it(self):
        hid = self.req('/api/human/tasks', {'title': '整理路演 PPT', 'criteria': ['不超过 12 页', '含项目时间线'], 'assignee': self.li,
                                            'reviewer': self.admin, 'need_files': 1}, token='a')['task_id']
        self.req(f'/api/human/tasks/{hid}/agent', {'auto_submit': True}, token='b', status=403)     # 非负责人不能代为安排
        r = self.req(f'/api/human/tasks/{hid}/agent', {'auto_submit': True, 'note': '沿用品牌模板'}, token='c')
        t = store.row('SELECT * FROM tasks WHERE id=?', (r['agent_task'],))
        self.assertEqual((t['assignee'], json.loads(t['owns'])), (self.li, [f'deliver/h{hid}/']))
        self.assertIn(r['agent_task'], self.ready('c'))
        self.req(f'/api/human/tasks/{hid}/agent', {}, token='c', status=409)                         # 同一时间只有一个代办
        self.agent_run(hid, {f'deliver/h{hid}/路演.pptx': b'PK\x03\x04pptx', f'deliver/h{hid}/README.md': '生成命令 python make.py'.encode()})
        h = self.req(f'/api/human/tasks/{hid}', token='c')
        self.assertEqual((h['task']['status'], h['task']['agent_state']), ('submitted', 'done'))
        self.assertEqual(sorted(a['name'] for a in h['task']['agent_asset_rows']), ['README.md', '路演.pptx'])
        self.assertEqual((h['submissions'][0]['origin'], len(h['submissions'][0]['assets'])), ('agent', 2))
        # 人工通道并行可用: 负责人提交自己的成果, 替换待审的 Agent 成果
        own = h['task']['agent_assets'][:1]
        self.req(f'/api/human/tasks/{hid}/submit', {'note': '人工调整了第 3 页后提交，文件见附件', 'checks': [{'done': True}, {'done': True}], 'assets': own}, token='c')
        subs = self.req(f'/api/human/tasks/{hid}', token='c')['submissions']
        self.assertEqual([(s['origin'], s['state']) for s in subs], [('human', 'pending'), ('agent', 'superseded')])

    def test_agent_result_is_candidate_without_auto_submit(self):
        hid = self.req('/api/human/tasks', {'title': '整理会议纪要 Word', 'criteria': ['列出决议与负责人'], 'assignee': self.li,
                                            'reviewer': self.admin}, token='a')['task_id']
        self.req(f'/api/human/tasks/{hid}/agent', {}, token='c')
        self.assertIn('Agent 代办中', [x['label'] for x in self.req('/api/me/todo', token='c')['items']][0])
        self.agent_run(hid, {f'deliver/h{hid}/纪要.docx': b'PK\x03\x04docx'})
        h = self.req(f'/api/human/tasks/{hid}', token='c')['task']
        self.assertEqual((h['status'], h['agent_state']), ('todo', 'done'))
        self.assertEqual([x['kind'] for x in self.req('/api/me/todo', token='c')['items']], ['agent_result'])
        self.req(f'/api/human/tasks/{hid}/submit', {'note': '采用 Agent 代办成果，已人工核对', 'checks': [{'done': True}], 'assets': h['agent_assets']}, token='c')
        self.assertEqual(self.req(f'/api/human/tasks/{hid}', token='c')['submissions'][0]['origin'], 'human')

    def test_agent_delegation_without_output_and_cancel(self):
        hid = self.req('/api/human/tasks', {'title': '核对报名名单', 'criteria': ['名单去重'], 'assignee': self.li, 'reviewer': self.admin}, token='a')['task_id']
        aid = self.req(f'/api/human/tasks/{hid}/agent', {}, token='a')['agent_task']                 # 管理员也可安排
        self.req(f'/api/human/tasks/{hid}/agent', {'cancel': True}, token='c')
        self.assertEqual(store.row('SELECT status FROM tasks WHERE id=?', (aid,))['status'], 'cancelled')
        self.assertNotIn(aid, self.ready('c'))
        self.req(f'/api/human/tasks/{hid}/agent', {}, token='c')
        self.agent_run(hid, {})
        self.assertEqual(self.req(f'/api/human/tasks/{hid}', token='c')['task']['agent_state'], 'failed')

    def test_human_dependencies_report_wait_and_reject_cycles(self):
        first = self.req('/api/human/tasks', {'title': '准备材料', 'assignee': self.li, 'criteria': ['准备完成']})['task_id']
        agent = self.task('prepare', self.wang)
        second = self.req('/api/human/tasks', {'title': '核对材料', 'assignee': self.li, 'criteria': ['核对完成'],
                                              'deps': [first], 'wait_tasks': [agent]})['task_id']
        self.req(f'/api/human/tasks/{first}', {'deps': [second]}, status=409)
        self.req('/api/contracts', {'task_id': agent, 'body': '先约定临时接口与文件格式，测试用'}, token='b')
        state = next(t for t in self.req('/api/human/tasks', token='c')['tasks'] if t['id'] == second)
        self.assertEqual([(x['kind'], x['id']) for x in state['waiting_on']], [('human', first), ('agent', agent)])
        node = next(n for n in self.req('/api/orchestration')['orchestration']['nodes'] if n['key'] == f'h{second}')
        self.assertEqual(node['mode'], 'serial')
        self.req(f'/api/human/tasks/{second}/start', {}, token='c', status=409)

    def test_agent_publishes_contract_for_own_task_immediately(self):
        up = self.task('api', self.wang)
        down = self.task('ui', self.li, deps=[up])
        c = self.req('/api/contracts', {'task_id': up, 'body': '接口 /api/items 返回 id,name', 'agent': True}, token='b')['contract']
        self.assertEqual(c['state'], 'agreed')
        self.assertIn(down, self.ready('c'))

    def test_plan_writes_contracts_and_hard_deps(self):
        plan = {'tasks': [{'key': 'k1', 'title': '接口骨架', 'assignee': 'wang', 'owns': ['api/'], 'contract': 'GET /health 返回 {ok:true}；/api/items 字段 id,name'},
                          {'key': 'k2', 'title': '前端', 'assignee': 'li', 'owns': ['web/'], 'deps': ['k1']},
                          {'key': 'k3', 'title': '部署', 'assignee': 'li', 'owns': ['deploy/'], 'deps': ['k1', 'k2'], 'hard_deps': ['k2']}]}
        planner.apply_plan(planner.parse_plan(json.dumps(plan, ensure_ascii=False)), store.rows('SELECT id,name FROM members'))
        ids = {t['title']: t for t in store.rows('SELECT * FROM tasks')}
        self.assertEqual(json.loads(ids['部署']['hard_deps']), [ids['前端']['id']])
        c = store.row('SELECT * FROM contracts')
        self.assertEqual((c['task_id'], c['state'], c['created_by']), (ids['接口骨架']['id'], 'agreed', None))
        # 重排原样带回约定时不升版本
        planner.apply_plan({'tasks': [dict(plan['tasks'][0], key=f"t{ids['接口骨架']['id']}")]}, store.rows('SELECT id,name FROM members'), replan=True)
        self.assertEqual(store.row('SELECT version FROM contracts')['version'], 1)


if __name__ == '__main__':
    unittest.main()
