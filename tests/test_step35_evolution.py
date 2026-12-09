"""第 35 步：自我进化闭环（沉淀、调用、引用记录、得分变化、不跨团队）。"""
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]

import evolution as E  # noqa: E402
import memory  # noqa: E402


class FakeStore:
    def __init__(self):
        self.refs, self.health = [], {}

    def run(self, sql, args=()):
        if sql.startswith('INSERT INTO memory_refs'):
            self.refs.append(dict(zip(('memory_id', 'level', 'project', 'task_id', 'kind', 'ts'), args)))
        elif 'memory_health' in sql and 'score=score+1' in sql:
            h = self.health.setdefault(args[0], {'score': 0, 'needs_review': 0, 'reason': ''}); h['score'] += 1
        elif 'memory_health' in sql and 'needs_review=1' in sql:
            h = self.health.setdefault(args[0], {'score': 0, 'needs_review': 0, 'reason': ''}); h['needs_review'] = 1; h['reason'] = args[1]

    def rows(self, sql, args=()):
        if 'needs_review=1' in sql:
            return [{'memory_id': k} for k, v in self.health.items() if v['needs_review']]
        if 'FROM memory_refs' in sql:
            seen = {(r['memory_id'], r['level']) for r in self.refs if (r['project'], r['task_id']) == args}
            return [{'memory_id': m, 'level': l} for m, l in seen]
        return []

    def row(self, sql, args=()):
        return self.health.get(args[0])


MEMS = [{'id': 1, 'level': 'team', 'title': '登录接口先校验令牌', 'body': '退回原因：缺少令牌校验', 'sources': [{'label': '任务 #3'}]},
        {'id': 2, 'level': 'org', 'title': '组织记忆', 'body': 'x', 'sources': []},
        {'id': 3, 'level': 'personal', 'title': '本人笔记', 'body': 'y', 'sources': []}]


def _patched(fs, mems=MEMS):
    return [patch.object(E, '_ensure', lambda: None), patch.object(E.store, 'run', fs.run), patch.object(E.store, 'rows', fs.rows),
            patch.object(E.store, 'row', fs.row), patch.object(memory, 'relevant', lambda *a, **k: [dict(m) for m in mems])]


def _with(ps, fn):
    for p in ps: p.start()
    try:
        return fn()
    finally:
        for p in ps: p.stop()


def test_retrieval_is_team_only_and_records_refs():
    fs = FakeStore()
    text, items = _with(_patched(fs), lambda: E.attach_to_task('p1', {'id': 9, 'title': '登录接口'}, kind='plan', now=1))
    assert {m['level'] for m in items} <= {'team', 'personal'} and 2 not in {m['id'] for m in items}
    assert '来源' in text and '任务 #3' in text
    assert [(r['memory_id'], r['kind'], r['task_id']) for r in fs.refs] == [(1, 'plan', 9), (3, 'plan', 9)]


def test_pass_raises_score_and_rework_flags_review():
    fs = FakeStore()
    made = []
    ps = _patched(fs) + [patch.object(memory, 'candidate', lambda *a, **k: made.append(a[0]) or len(made))]
    def run():
        E.record_refs([MEMS[0]], 'p1', 9, 'plan', 1)
        E.on_task_result('p1', {'id': 9, 'title': 'a', 'rework': 0}, True, now=2, use_model=False)
        E.record_refs([MEMS[0]], 'p1', 10, 'plan', 3)
        E.on_task_result('p1', {'id': 10, 'title': 'b'}, False, note='缺少测试', now=4, use_model=False)
    _with(ps, run)
    assert made == ['practice', 'pitfall']           # 沉淀为候选（由人确认后入库）
    assert fs.health[1]['score'] == 1 and fs.health[1]['needs_review'] == 1 and '缺少测试' in fs.health[1]['reason']


def test_flagged_memory_not_retrieved():
    fs = FakeStore(); fs.health[1] = {'score': 0, 'needs_review': 1, 'reason': ''}
    _, items = _with(_patched(fs), lambda: E.attach_to_task('p1', {'id': 1, 'title': '登录'}, now=1))
    assert 1 not in {m['id'] for m in items}


def test_model_cannot_edit_confirmed_memory():
    src = (ROOT / 'hub/evolution.py').read_text(encoding='utf-8')
    assert 'UPDATE memories' not in src and 'llm' not in src


def test_demo_repeatable_and_improves():
    sys.path.insert(0, str(ROOT / 'deploy'))
    import demo_evolution as D
    a, b = D.run(), D.run()
    assert a == b and a[1][1] > a[0][1]


def test_no_cross_team_memory():
    src = (ROOT / 'hub/evolution.py').read_text(encoding='utf-8')
    assert 'LOCAL_LEVELS = ("team", "personal")' in src and 'org_memories' not in src


def test_score_capped_per_day():
    src = (ROOT / 'hub/evolution.py').read_text(encoding='utf-8')
    assert 'score=score+1*(memory_health.updated<?)' in src


def test_direct_mail_reports_blocked_port():
    import importlib
    mail = importlib.import_module('channels.mail')
    with patch('socket.create_connection', side_effect=OSError('blocked')):
        mail._PORT25.update(ts=0.0, ok=None)
        assert mail.direct_ok(now=1000.0) is False
        mail._PORT25.update(ts=0.0, ok=None)
        with patch.object(mail, 'smtp_conf', return_value={'mode': 'direct'}):
            assert mail.available() is False
    mail._PORT25.update(ts=0.0, ok=None)
