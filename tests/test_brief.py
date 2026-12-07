"""第 14 步：每日与每周简报。

模型可用 → 模型版本；模型不可用 → 模板版本；模型输出数字错误 → 模板版本。
简报数字与数据库一致；模型调用带“简报”用量标记；定时生成多进程不重复；普通成员收不到也打不开；关闭后不再生成。
"""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import brief  # noqa: E402
import budget  # noqa: E402
import llm  # noqa: E402
import store  # noqa: E402

SH = ZoneInfo('Asia/Shanghai')


def at(h, m=0, day=6):
    return dt.datetime(2026, 12, day, h, m, tzinfo=SH).timestamp()   # 2026-12-06 是周日


def good_model(messages, **kw):
    """忠实引用结构化数据里的数字。"""
    assert llm.USAGE_TAG.get() == 'brief', '简报调用必须带用量标记'
    d = json.loads(messages[-1]['content'])
    assert 'messages' not in d and 'code' not in d
    return f"今天团队完成了 {d['done']['count']} 个任务，本期花费 {d['cost']['spent']} 元。成员都在稳步推进。"


class BriefTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch('notify.deliver_time', lambda now, prefs: now)
        p.start()
        self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        owner = self.account('owner14', '所有者')
        r = owner.post('/api/accounts/teams', json={'name': '简报团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': '成员'}).get_json()['code']
        joined = self.account('member14', '成员甲').post('/api/accounts/join', json={'code': code}).get_json()
        self.mhdr = {'Authorization': 'Bearer ' + joined['token']}
        self.mid = self.hub.get('/api/overview', headers=self.mhdr).get_json()['me']['id']
        self.now = at(21, 5)
        with store.team_scope(self.team), store.project_scope('default'):
            for i, t in enumerate((self.now - 3600, self.now - 7200, self.now - 2 * 86400)):
                store.run("INSERT INTO tasks(title,assignee,status,deps,created_at,finished_at) VALUES(?,?,'done','[]',?,?)",
                          (f'交付{i}', self.mid, t - 99, t))
            store.run("INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path) VALUES(?,?,?,?,?,?,?)", (self.now - 60, self.mid, 'm', 1, 1, 1.25, ''))
            store.run("INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path) VALUES(?,?,?,?,?,?,?)", (self.now - 30, self.mid, 'm', 1, 1, 0.5, ''))
            store.run("INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path) VALUES(?,?,?,?,?,?,?)", (self.now - 3 * 86400, self.mid, 'm', 1, 1, 9.0, ''))

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def gen(self, chat, kind='daily', manual=False):
        with store.team_scope(self.team), patch.object(llm, 'chat', chat):
            return brief.generate(kind, now=self.now, manual=manual)

    def row(self, bid):
        with store.team_scope(self.team), store.project_scope('default'):
            r = store.row("SELECT * FROM briefs WHERE id=?", (bid,))
        r['data'] = json.loads(r['data'])
        return r

    def test_model_version(self):
        r = self.row(self.gen(good_model))
        self.assertEqual(r['source'], 'model')
        self.assertIn('完成了 2 个任务', r['text'])

    def test_model_unavailable_falls_back_to_template(self):
        def down(*a, **k):
            raise RuntimeError('模型服务未配置')
        r = self.row(self.gen(down))
        self.assertEqual(r['source'], 'template')
        self.assertTrue(r['text'].strip(), '不能发送空简报')
        self.assertIn('本期完成 2 个任务', r['text'])

    def test_wrong_numbers_fall_back_to_template(self):
        for wrong in (lambda m, **k: '今天团队完成了 7 个任务，花费 1.75 元。',
                      lambda m, **k: '今天一切顺利。', lambda m, **k: ''):
            with store.team_scope(self.team), store.project_scope('default'):
                store.run("DELETE FROM briefs")
            r = self.row(self.gen(wrong))
            self.assertEqual(r['source'], 'template')

    def test_numbers_match_database(self):
        d = self.row(self.gen(good_model))['data']
        self.assertEqual(d['done']['count'], 2, '只统计今天完成的任务')
        self.assertEqual(d['cost']['spent'], 1.75, '只统计今天的花费')
        self.assertEqual([m['done'] for m in d['members'] if m['id'] == self.mid], [2])
        with store.team_scope(self.team):
            week = brief.build_data('weekly', self.now)
        self.assertEqual((week['done']['count'], week['cost']['spent']), (3, 10.75), '每周从周一 0 点统计')
        self.assertTrue(brief.check_numbers('完成 2 个任务，花费 1.75 元', d))
        self.assertFalse(brief.check_numbers('完成 2 个任务，花费 1.8 元', d), '改写数字视为错误')

    def test_usage_tag_marks_brief(self):
        with store.team_scope(self.team), store.project_scope('default'):
            rk = store.row("SELECT relay_key FROM members WHERE role='system'")['relay_key']
        with store.project_scope('default'):
            store.set_cfg('relay_secret', 'brief-secret')
        r = self.hub.post('/internal/authorize', json={'relay_key': rk, 'model': 'm', 'team': self.team, 'usage_tag': 'brief'},
                          headers={'X-Relay-Secret': 'brief-secret'}).get_json()
        if r.get('ok'):
            self.assertEqual(r['task_usage_path'], '/brief', '用量记为简报')
        self.assertEqual(budget.USAGE_TAGS['brief'], '/brief')
        seen = []
        def capture(req, *a, **k):
            seen.append(req.headers.get('X-teamagent-usage'))
            raise OSError('offline')
        token = llm.USAGE_TAG.set('brief')
        try:
            with store.team_scope(self.team), patch('netguard.urlopen_internal', capture), patch.dict(os.environ, {'RELAY_INTERNAL_URL': 'http://127.0.0.1:9'}):
                with self.assertRaises(Exception):
                    llm._chat_once([{'role': 'user', 'content': 'x'}], 'm', 10, 0, 5, 5, None, None)
        finally:
            llm.USAGE_TAG.reset(token)
        self.assertEqual(seen, ['brief'], '请求头带上简报标记，由模型服务转给用量记录')

    def test_scheduled_generation_runs_once_across_processes(self):
        calls = []
        def slow(messages, **kw):
            calls.append(1)
            time.sleep(0.05)
            return good_model(messages)
        barrier, made = threading.Barrier(2), []
        def worker():
            barrier.wait()
            with store.team_scope(self.team), patch.object(llm, 'chat', slow):
                made.append(brief.tick(now=self.now))
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with store.team_scope(self.team), store.project_scope('default'):
            rows = store.rows("SELECT kind,period FROM briefs ORDER BY id")
        self.assertEqual(sorted(r['kind'] for r in rows), ['daily', 'weekly'], '周日 21:05：每日与每周各一份，不重复')
        with store.team_scope(self.team), patch.object(llm, 'chat', slow):
            self.assertEqual(brief.tick(now=self.now + 60), [], '同一期不再生成')
        with patch.object(brief.time, 'time', lambda: self.now + 120):   # 手动生成按当前时间计次；固定到测试日期
            r = self.hub.post('/api/briefs/generate', headers=self.hdr, json={'kind': 'daily'})
        self.assertEqual((r.status_code, r.get_json().get('reason_code')), (429, 'brief_daily_cap'), '每天最多 2 次')

    def test_not_due_before_time(self):
        with store.team_scope(self.team), patch.object(llm, 'chat', good_model):
            self.assertEqual(brief.tick(now=at(19, 0)), [], '每日 21:00、每周日 20:00 之前不生成')
            made = brief.tick(now=at(21, 5, day=5))
        self.assertEqual([self.row(b)['kind'] for b in made], ['daily'], '周六只有每日简报')

    def test_members_cannot_receive_or_open(self):
        bid = self.gen(good_model)
        owner_items = self.hub.get('/api/notifications', headers=self.hdr).get_json()['items']
        self.assertEqual([n['type'] for n in owner_items if n['type'] == 'brief'], ['brief'])
        self.assertEqual(owner_items[0]['link'], f'/app#brief-{bid}')
        member_items = self.hub.get('/api/notifications', headers=self.mhdr).get_json()['items']
        self.assertFalse([n for n in member_items if n['type'] == 'brief'], '普通成员收不到简报')
        self.assertEqual(self.hub.get(f'/api/briefs/{bid}', headers=self.mhdr).status_code, 403)
        self.assertEqual(self.hub.get('/api/briefs', headers=self.mhdr).status_code, 403)
        self.assertEqual(self.hub.post('/api/briefs/generate', headers=self.mhdr, json={}).status_code, 403)
        b = self.hub.get(f'/api/briefs/{bid}', headers=self.hdr).get_json()['brief']
        self.assertEqual(b['source'], 'model')

    def test_brief_not_counted_in_daily_limit(self):
        self.hub.post('/api/notify/team-prefs', headers=self.hdr, json={'daily_limit': 0})
        self.gen(good_model)
        items = self.hub.get('/api/notifications', headers=self.hdr).get_json()['items']
        self.assertEqual([n['type'] for n in items], ['brief'], '简报不计入每日上限')

    def test_disabled_stops_generation(self):
        r = self.hub.post('/api/briefs/settings', headers=self.hdr, json={'daily': {'on': False}, 'weekly': {'on': False}})
        self.assertEqual(r.status_code, 200, r.get_json())
        with store.team_scope(self.team), patch.object(llm, 'chat', good_model):
            self.assertEqual(brief.tick(now=self.now), [])
        self.assertEqual(self.hub.post('/api/briefs/settings', headers=self.hdr, json={'daily': {'at': '25:00'}}).status_code, 400)
        self.assertEqual(self.hub.post('/api/briefs/settings', headers=self.mhdr, json={'daily': {'on': True}}).status_code, 403)



if __name__ == '__main__':
    unittest.main()
