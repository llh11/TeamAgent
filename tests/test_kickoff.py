"""开工资料、预设成员、预建团队库、按能力分工、命令行登录与接入。"""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT / 'deploy')]
import accounts  # noqa: E402
import admin  # noqa: E402
import app  # noqa: E402
import materials  # noqa: E402
import planner  # noqa: E402
import recovery  # noqa: E402
import store  # noqa: E402


def docx(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('word/document.xml', '<w:document><w:body>' + ''.join(f'<w:p><w:r><w:t>{t}</w:t></w:r></w:p>' for t in text) + '</w:body></w:document>')
    return buf.getvalue()


def xlsx(rows):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('xl/sharedStrings.xml', '<sst>' + ''.join(f'<si><t>{c}</t></si>' for r in rows for c in r) + '</sst>')
        n, body = 0, ''
        for r in rows:
            body += '<row>'
            for _ in r:
                body += f'<c t="s"><v>{n}</v></c>'
                n += 1
            body += '</row>'
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet><sheetData>{body}</sheetData></worksheet>')
    return buf.getvalue()


class ExtractTests(unittest.TestCase):
    def test_reads_common_formats_and_survives_bad_files(self):
        self.assertEqual(materials.extract('题目.docx', docx(['第一问 &amp; 约束', '第二问'])), '第一问 & 约束\n第二问')
        self.assertIn('车辆\t站点', materials.extract('数据.xlsx', xlsx([['车辆', '站点'], ['A1', 'S9']])))
        self.assertIn('共 3 行', materials.extract('a.csv', 'x,y\n1,2\n3,4'.encode()))
        self.assertEqual(materials.extract('说明.txt', '中文说明'.encode('gb18030')), '中文说明')
        self.assertEqual(materials.extract('坏文件.docx', b'not a zip'), '')
        self.assertEqual(materials.extract('图.png', b'\x89PNG'), '')

    def test_zip_bomb_is_refused(self):
        with patch.object(materials, 'MAX_XML', 100):
            self.assertEqual(materials.extract('大.docx', docx(['x' * 5000])), '')

    def test_pdf_text(self):
        try:
            import pypdf  # noqa: F401
        except ImportError:
            self.skipTest('pypdf not installed')
        body = b'BT /F1 12 Tf 20 100 Td (Problem C data) Tj ET'
        objs = [b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
                b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>',
                b'<</Length %d>>stream\n%s\nendstream' % (len(body), body), b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>']
        pdf, at = b'%PDF-1.4\n', []
        for n, o in enumerate(objs, 1):
            at.append(len(pdf))
            pdf += b'%d 0 obj%s endobj\n' % (n, o)
        start = len(pdf)
        pdf += b'xref\n0 6\n0000000000 65535 f \n' + b''.join(b'%010d 00000 n \n' % x for x in at)
        pdf += b'trailer<</Root 1 0 R/Size 6>>\nstartxref\n%d\n%%%%EOF' % start
        self.assertIn('Problem C data', materials.extract('题.pdf', pdf))


class KickoffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', tmp.name), (store, 'DB_PATH', os.path.join(tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()), (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.c = self.account('kick_owner', '负责人')

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def team(self, **extra):
        r = self.c.post('/api/accounts/teams', json={'name': '建模队', 'kind': 'general', 'brief': '完成调度题', **extra}).get_json()
        self.assertTrue(r['ok'], r)
        self.tid, self.h = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        return r

    ROSTER = [{'name': '编程手', 'skills': 'Python、数据处理'}, {'name': '论文手', 'skills': '论文写作'}]

    def test_requirements_files_and_skills_reach_the_planner(self):
        self.team(my_skills='数学建模', roster=self.ROSTER, instructions='三天内提交', deadline_ts=time.time() + 3 * 86400,
                  kickoff={'scene': 'math', 'fields': [{'label': '赛题原文', 'value': '共享单车调度，站点容量有限'}, {'label': '空的', 'value': ' '}]})
        r = self.c.post('/api/assets', headers=self.h, data={'file': (io.BytesIO(docx(['附件：站点容量 30'])), '附件.docx'), 'folder': '项目资料', 'scope': 'project'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.c.post('/api/assets', headers=self.h, data={'file': (io.BytesIO('密钥 123'.encode()), '内部.txt'), 'folder': '项目资料', 'tags': '机密'})
        with store.team_scope(self.tid):
            ms, msgs = planner.build_prompt()
            text = msgs[1]['content']
            self.assertGreater(store.conf()['deadline_ts'], time.time())
        for word in ('共享单车调度，站点容量有限', '附件：站点容量 30', '三天内提交', '数学建模', 'Python、数据处理'):
            self.assertIn(word, text)
        self.assertNotIn('密钥 123', text, '受限资料不发给模型')
        k = self.c.get('/api/kickoff', headers=self.h).get_json()
        self.assertEqual((k['scene'], [f['name'] for f in k['files']], [p['name'] for p in k['planned']]), ('math', ['附件.docx'], ['编程手', '论文手']))

    def test_materials_stay_inside_their_project(self):
        self.team()
        self.c.post('/api/assets', headers=self.h, data={'file': (io.BytesIO('甲项目'.encode()), 'a.txt'), 'folder': '项目资料', 'scope': 'project'})
        pid = self.c.post('/api/projects', headers=self.h, json={'name': '另一个', 'kind': 'dev', 'kickoff': {'scene': 'web', 'fields': [{'label': '核心功能', 'value': '预约'}]}}).get_json()['project_id']
        k = self.c.get('/api/kickoff', headers={**self.h, 'X-Project-ID': pid}).get_json()
        self.assertEqual((k['scene'], k['files'], k['fields'][0]['value']), ('web', [], '预约'))

    def test_plan_follows_skills_and_unknown_names_fall_back_to_best_match(self):
        self.team(my_skills='数学建模', roster=self.ROSTER)
        with store.team_scope(self.tid):
            store.set_cfg('project_kind', 'dev')
            ms = store.rows("SELECT id,name,skills,ai_experience,ai_endpoint FROM members WHERE role IN ('admin','member')")
            ids = {m['name']: m['id'] for m in ms}
            planner.apply_plan({'tasks': [
                {'key': 'a', 'title': '清洗数据', 'assignee': '编程手', 'owns': ['data/']},
                {'key': 'b', 'title': 'Python 求解脚本', 'assignee': '写错的名字', 'owns': ['solve/']}]}, ms)
            got = {t['title']: t['assignee'] for t in store.rows('SELECT title,assignee FROM tasks')}
            self.assertEqual(got, {'清洗数据': ids['编程手'], 'Python 求解脚本': ids['编程手']})
            store.run('UPDATE tasks SET created_at=created_at-7200')
            recovery.run_once(force=True)
            self.assertEqual({t['assignee'] for t in store.rows('SELECT assignee FROM tasks')}, {ids['编程手']}, '等本人加入，不会被转走')

    def test_personal_invite_takes_over_the_reserved_seat(self):
        self.team(roster=self.ROSTER)
        seat = self.c.get('/api/kickoff', headers=self.h).get_json()['planned'][0]
        with store.team_scope(self.tid):
            before = store.row('SELECT token,relay_key FROM members WHERE id=?', (seat['id'],))
            store.run("INSERT INTO tasks(title,assignee,created_at) VALUES('清洗数据',?,?)", (seat['id'], time.time()))
        code = self.c.post('/api/team/invitations', headers=self.h, json={'member': seat['id']}).get_json()['code']
        friend = self.account('kick_friend', '小周')
        j = friend.post('/api/accounts/join', json={'code': code}).get_json()
        self.assertTrue(j['ok'], j)
        with store.team_scope(self.tid):
            m = store.row('SELECT * FROM members WHERE id=?', (seat['id'],))
            self.assertEqual((m['name'], m['skills'], m['planned'], m['token']), ('小周', 'Python、数据处理', 0, j['token']))
            self.assertNotEqual((m['token'], m['relay_key']), (before['token'], before['relay_key']), '凭证必须换新')
        self.assertEqual(self.c.get('/api/overview', headers={'Authorization': 'Bearer ' + before['token']}).status_code, 401)
        self.assertEqual(self.c.post('/api/team/invitations', headers=self.h, json={'member': seat['id']}).status_code, 409)
        self.assertEqual(friend.post('/api/team/planned', headers={'Authorization': 'Bearer ' + j['token']}, json={'members': [{'name': 'x'}]}).status_code, 403)

    def test_spare_databases_are_used_once_and_invisible(self):
        self.assertEqual(accounts.prepare_spares(2), 2)
        self.assertEqual(accounts.prepare_spares(2), 0)
        with accounts.registry() as c:
            ids = [r['id'] for r in c.execute('SELECT id FROM spare_teams').fetchall()]
        self.assertFalse(any(accounts.team_alive(i) for i in ids))
        a, b, d = self.team()['team_id'], self.team()['team_id'], self.team()['team_id']
        self.assertEqual({a, b}, set(ids))
        self.assertNotIn(d, ids)
        with store.team_scope(b):
            self.assertEqual(store.row('SELECT COUNT(*) n FROM members')['n'], 2)

    def test_owned_teams_join_an_overview_and_can_be_entered(self):
        self.team()
        outsider = self.account('kick_other', '外人')
        r = self.c.post('/api/orgs', json={'name': '竞赛', 'team_ids': [self.tid]}).get_json()
        oid = r['org']['id']
        c = self.c.get(f'/api/orgs/{oid}/cockpit').get_json()
        self.assertEqual((c['enterable'], {p['team'] for p in c['projects']}), ([self.tid], {self.tid}))
        mine = outsider.post('/api/orgs', json={'name': '别人的', 'team_ids': [self.tid]}).get_json()['org']['id']
        self.assertEqual(outsider.get(f'/api/orgs/{mine}/cockpit').get_json()['projects'], [], '不能把别人的团队拉进来')
        self.assertEqual(outsider.post(f'/api/orgs/{oid}/my-teams', json={'team_ids': [self.tid]}).status_code, 403)

    # ---------- 命令行 ----------
    def test_cli_login_needs_browser_confirmation_and_works_once(self):
        self.team()
        cli = app.app.test_client()
        s = cli.post('/api/cli/login/start', json={'host': 'MacBook'}).get_json()
        poll = lambda: cli.post('/api/cli/login/poll', json={'device': s['device']})  # noqa: E731
        self.assertTrue(poll().get_json()['pending'])
        self.assertEqual(cli.post('/api/cli/login/approve', json={'code': s['user_code']}).status_code, 401)
        self.assertEqual(self.c.post('/api/cli/login/info', headers=self.h, json={'code': s['user_code'].lower()}).get_json()['host'], 'MacBook')
        self.assertEqual(self.c.post('/api/cli/login/approve', headers=self.h, json={'code': 'BBBB-BBBB'}).status_code, 404)
        self.assertEqual(self.c.post('/api/cli/login/approve', headers=self.h, json={'code': s['user_code']}).status_code, 200)
        got = poll().get_json()
        self.assertEqual('Bearer ' + got['token'], self.h['Authorization'])
        self.assertEqual(poll().status_code, 410, '凭据只能取一次')
        with accounts.registry() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) n FROM cli_logins').fetchone()['n'], 0)

    def test_guidance_has_one_source(self):
        raw = self.c.get('/manual?raw=1').get_data(as_text=True)
        skill = (ROOT / 'hub/skill/teamctl/SKILL.md').read_text(encoding='utf-8')
        self.assertIn(raw.strip(), skill)
        self.assertEqual(self.c.get('/manual', headers={'Accept': 'text/html'}).headers['Location'], '/connect#rules')
        self.assertEqual(self.c.get('/connect').status_code, 200)
        self.assertIn('铁律', self.c.get('/api/public/skill').get_json()['html'])


class CliPackageTests(unittest.TestCase):
    def test_pyz_is_reproducible_and_runs(self):
        import build_teamctl
        self.assertEqual(build_teamctl.pyz_bytes(), build_teamctl.pyz_bytes())
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'teamctl.pyz'
            out.write_bytes(build_teamctl.pyz_bytes())
            r = subprocess.run([sys.executable, str(out), '--version'], capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(r.stdout.strip(), 'teamctl ' + (ROOT / 'VERSION').read_text().strip(), r.stderr)
            with zipfile.ZipFile(out) as z:
                self.assertEqual(sorted(z.namelist()), ['VERSION', '__main__.py', 'teamctl.py', 'teamctl_agents.py'])

    def setUp(self):
        sys.path.insert(0, str(ROOT / 'client'))
        import teamctl
        import teamctl_agents
        self.tc, self.ag = teamctl, teamctl_agents
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.cfg = {'hub': 'https://hub.example', 'token': 't', 'dir': self.tmp.name}

    def test_setup_keeps_user_content_in_agents_md(self):
        path = Path(self.tmp.name) / 'AGENTS.md'
        path.write_text('# 我自己的规则\n不要动我\n', encoding='utf-8')
        skill = '---\nname: teamctl\n---\n\n第一版\n'
        self.ag.write_doc(self.tmp.name, 'AGENTS.md', skill)
        self.ag.write_doc(self.tmp.name, 'AGENTS.md', skill.replace('第一版', '第二版'))
        text = path.read_text(encoding='utf-8')
        self.assertIn('不要动我', text)
        self.assertIn('第二版', text)
        self.assertNotIn('第一版', text)
        self.assertEqual(text.count(self.ag.BEGIN), 1)
        self.assertEqual(self.ag.write_doc(self.tmp.name, 'AGENTS.md', skill.replace('第一版', '第二版'))[1], 'same')

    def test_task_text_never_reaches_the_command_line(self):
        """任务内容来自团队，不能拼进命令：Windows 的 .cmd 包装器会执行其中的特殊字符。"""
        evil = 'x & calc.exe | del /q "%USERPROFILE%"'
        rel, res = self.ag.task_file(self.cfg, {'id': 7, 'title': evil, 'detail': evil, 'owns': ['a/']}, [])
        self.assertIn(evil, (Path(self.tmp.name) / rel).read_text(encoding='utf-8'))
        with patch.object(self.ag.shutil, 'which', lambda b: '/bin/' + b):
            for name, spec in self.ag.AGENTS.items():
                if spec['run']:
                    cmd = self.ag._command(name, None, rel)
                    self.assertFalse([p for p in cmd if 'calc' in p], name)
                    self.assertNotIn('dangerously', ' '.join(cmd))
            self.assertEqual(self.ag._command(None, 'mytool --file {file}', rel), ['/bin/mytool', '--file', rel])

    def test_run_reports_done_only_with_a_result_file(self):
        calls = []

        def call(path, body=None, **k):
            calls.append((path, body))
            return {'ok': True, 'overview': {}, 'files': [], 'fields': [], 'status': 'done'}
        import argparse
        a = argparse.Namespace(agent=None, command='x', timeout=1)
        task = {'id': 3, 'title': 'T', 'owns': []}

        def agent(cmd, cwd, **k):
            if agent.write:
                (Path(cwd) / '.teamhub/run/task-3.result.json').write_text(json.dumps({'done': True, 'note': '自测通过'}), encoding='utf-8')
            return argparse.Namespace(returncode=0)
        with patch.object(self.tc, 'call', call), patch.object(self.ag, '_command', lambda *x: ['x']), patch.object(self.ag.subprocess, 'run', agent):
            agent.write = True
            self.assertTrue(self.ag.run_task(self.cfg, dict(task), a, say=lambda m: None))
            self.assertEqual(calls[-1][1], {'status': 'done', 'note': '自测通过'})
            agent.write = False
            self.assertFalse(self.ag.run_task(self.cfg, dict(task), a, say=lambda m: None))
            self.assertEqual(calls[-1][1]['status'], 'blocked')


if __name__ == '__main__':
    unittest.main()
