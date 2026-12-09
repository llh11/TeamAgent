"""第 34 步：智能组织指标，用合成数据与手工计算核对。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]

import org_metrics as M  # noqa: E402

DAY = 86400


def _tasks():
    # 8 个已完成：5 个由智能体完成，2 个有返工
    out = []
    for i in range(8):
        out.append({'id': i + 1, 'project': 'default', 'title': f't{i}', 'status': 'done', 'finished_at': 10 * DAY + i,
                    'rework': 1 if i in (0, 1) else 0, 'by_agent': i < 5})
    out.append({'id': 99, 'project': 'default', 'title': 'doing', 'status': 'doing', 'finished_at': None, 'rework': 0, 'by_agent': True})
    return out


def test_hand_calculated():
    acts = [{'agent_id': 1, 'ts': 10 * DAY + 1}, {'agent_id': 2, 'ts': 10 * DAY + 2}, {'agent_id': 1, 'ts': 11 * DAY + 5}]
    m = M.compute(_tasks(), acts, 4.0, None, 0, 20 * DAY)
    assert m['agent_share'] == {'value': 62, 'num': 5, 'den': 8, 'missing': 0, 'items': m['agent_share']['items']}
    assert (m['first_pass']['value'], m['first_pass']['num']) == (75, 6)
    assert (m['rework_rate']['value'], m['rework_rate']['num']) == (25, 2)
    assert m['per_yuan']['value'] == 2.0 and m['per_yuan']['den'] == 4.0
    assert m['daa']['value'] == 1.5 and m['daa']['den'] == 2
    assert m['memory_reuse']['value'] == M.NO_DATA


def test_empty_and_few_samples():
    e = M.compute([], [], 0, None, 0, 1)
    assert all(v['value'] == M.NO_DATA for v in e.values())
    few = M.compute(_tasks()[:3], [], 1.0, [], 0, 20 * DAY)
    assert few['first_pass']['value'] == M.FEW and few['per_yuan']['value'] == M.FEW


def test_memory_refs_counted_when_present():
    m = M.compute([], [], 0, [{'ts': 5}, {'ts': 6}, {'ts': 999}], 0, 10)
    assert m['memory_reuse']['value'] == 2


def test_exports_have_num_den_missing():
    m = M.compute(_tasks(), [], 4.0, None, 0, 20 * DAY)
    md, csv = M.to_markdown(m, 'week', 'real'), M.to_csv(m)
    for text in (md, csv):
        assert '分子' in text and '分母' in text and '缺失' in text
    assert '智能体承担率' in csv and ',5,8,0' in csv
