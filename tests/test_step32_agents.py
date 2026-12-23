"""第 32 步：智能体身份卡与履历（服务端拦截、负责人停用即暂停、履历与原始记录一致）。"""
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]

import app, agents  # noqa: E402

OWNER = {'id': 7, 'name': '张三', 'role': 'member'}
AGENT = {'id': 1, 'name': '张三的本地 Agent', 'owner': 7, 'kind': 'local', 'status': 'active', 'paused_reason': ''}


class FakeConn:
    def __init__(self): self.sql = []
    def execute(self, sql, args=()): self.sql.append((sql, args)); return self
    def commit(self): pass
    def close(self): pass


def _guard(path, method='POST', agent=AGENT, node='n1'):
    headers = {'X-Agent-Node': node} if node else {}
    conn = FakeConn()
    with app.app.test_request_context(path, method=method, headers=headers), \
            patch.object(agents, 'find', return_value=dict(agent) if agent else None), \
            patch.object(agents, '_db', return_value=conn), patch.object(agents.store, 'project_id', return_value='default'):
        r = agents.guard(OWNER)
    return r, conn


@pytest.mark.parametrize('path', ['/api/human/submissions/3/review', '/api/papers/sections/2/review',
                                  '/api/papers/4/repro/accept', '/api/memory/5/review', '/api/tasks/9/accept-items',
                                  '/api/team/members/2', '/api/admin/members', '/api/enterprise/roles',
                                  '/api/features', '/api/policy', '/api/agents/1'])
def test_agent_cannot_review_accept_or_change_permissions(path):
    r, _ = _guard(path)
    resp, code = r
    assert code == 403 and resp.get_json()['reason_code'] == 'agent_human_only'


def test_human_request_not_affected():
    r, _ = _guard('/api/human/submissions/3/review', node='')
    assert r is None


def test_paused_agent_refused():
    resp, code = _guard('/api/tasks/9/progress', agent=dict(AGENT, status='paused', paused_reason='负责人已离开团队'))[0]
    assert code == 409 and resp.get_json()['reason_code'] == 'agent_paused'


def test_owner_mismatch_refused():
    resp, code = _guard('/api/tasks/9/progress', agent=dict(AGENT, owner=99))[0]
    assert code == 403


def test_write_records_agent_and_owner():
    r, conn = _guard('/api/tasks/9/progress')
    assert r is None
    ins = [a for s, a in conn.sql if s.startswith('INSERT INTO agent_actions')]
    assert ins and ins[0][1:3] == (1, 7) and ins[0][4] == 9


def test_owner_removal_pauses_agents():
    src = (ROOT / 'hub/accounts.py').read_text(encoding='utf-8')
    assert "UPDATE agents SET status='paused',paused_reason='负责人已离开团队' WHERE owner=?" in src
    assert 'agents.pause_for_owner(mid)' in src
    auth = (ROOT / 'hub/auth.py').read_text(encoding='utf-8')
    assert 'agents.guard(m)' in auth


def test_resume_matches_raw_records():
    acts = [{'project': 'default', 'task_id': 1, 'ts': 10.0}, {'project': 'default', 'task_id': 2, 'ts': 30.0},
            {'project': 'default', 'task_id': 1, 'ts': 20.0}]
    tasks = {1: {'status': 'done'}, 2: {'status': 'done'}}
    events = {1: ['doing', 'review', 'done'], 2: ['doing', 'review', 'doing', 'review', 'done']}
    costs = {'/projects/default/tasks/1/model': 0.5, '/projects/default/tasks/2/model': 1.25}

    class C(FakeConn):
        def execute(self, sql, args=()): return [dict(a) for a in acts]

    def row(sql, args=()):
        if 'FROM tasks' in sql: return tasks.get(args[0])
        return {'s': costs.get(args[1], 0)}

    def rows(sql, args=()): return [{'kind': k} for k in events[args[0]]]
    with patch.object(agents, '_db', return_value=C()), patch.object(agents.store, 'row', side_effect=row), \
            patch.object(agents.store, 'rows', side_effect=rows):
        r = agents.resume(AGENT)
    assert r == {'claimed': 2, 'done': 2, 'rework': 1, 'first_pass_rate': 50, 'cost_cny': 1.75, 'last_active': 30.0}


def test_shared_tables_and_blueprint():
    import store
    assert {'agents', 'agent_actions'} <= store.SHARED_TABLES
    assert any(r.rule == '/api/agents/cards' for r in app.app.url_map.iter_rules())
