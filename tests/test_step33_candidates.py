"""第 33 步：合成团队（3 人 + 4 个智能体）的候选池打分。"""
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]

import candidates as C  # noqa: E402

W = dict(C.DEFAULT_WEIGHTS)
H = lambda i, label, skills, load=0, online=True: {'id': f'm{i}', 'type': 'human', 'member_id': i, 'label': label, 'skills': skills, 'online': online, 'offline_long': not online, 'load': load}
A = lambda i, owner, label, tags, **kw: {'id': f'a{i}', 'type': 'agent', 'member_id': owner, 'label': label, 'tags': tags,
                                         'status': kw.get('status', 'active'), 'online': kw.get('online', True), 'load': kw.get('load', 0),
                                         'quota_cny': kw.get('quota', 0), 'quota_left': kw.get('left', 0), 'est_cost': 0.5}
POOL = [H(1, '张三', '前端 React', 120), H(2, '李四', 'Python 后端', 60), H(3, '王五', '产品 沟通', 30),
        A(1, 1, '前端智能体', ['React', '前端']), A(2, 2, '后端智能体', ['Python', '后端'], load=400),
        A(3, 2, '离线智能体', ['Python'], online=False), A(4, 3, '没钱智能体', ['React'], quota=5, left=0.1)]


def test_skill_match_picks_agent_with_reason():
    r = C.recommend({'id': 1, 'title': 'React 前端页面', 'owns': ['web/']}, POOL, W)
    assert r['recommended']['id'] == 'a1'
    assert '能力匹配' in r['reason'] and 'React' in r['reason']
    assert r['alternates']


def test_load_considered():
    r = C.recommend({'id': 2, 'title': 'Python 后端接口'}, POOL, W)
    assert r['recommended']['id'] == 'm2'   # 后端智能体负载 400 分钟，人更合适


def test_human_only_never_to_agent():
    for title in ('验收登录功能', '客户沟通需求', '审核章节', '仅人工：签合同'):
        r = C.recommend({'id': 3, 'title': title}, POOL, W)
        assert r['recommended']['type'] == 'human', title
        assert all(s['reason'] == '需要人工判断，不派给智能体' for s in r['skipped'] if s['id'].startswith('a'))
    assert C.recommend({'id': 4, 'title': 'React 页面', 'human_only': True}, POOL, W)['recommended']['type'] == 'human'


def test_offline_and_no_quota_skipped_with_reason():
    r = C.recommend({'id': 5, 'title': 'Python React'}, POOL, W)
    why = {s['id']: s['reason'] for s in r['skipped']}
    assert why['a3'] == '智能体离线' and why['a4'] == '智能体额度不足'


def test_weights_from_settings_and_no_model_dependency():
    with patch.object(C.store, 'read_project_setting', return_value={'skill': 1, 'cost': 0, 'load': 0, 'online': 0}):
        w = C.weights()
    assert w['skill'] == 1.0
    src = (ROOT / 'hub/candidates.py').read_text(encoding='utf-8')
    assert 'llm' not in src
