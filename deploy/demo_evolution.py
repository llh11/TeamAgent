"""第 35 步演示：合成项目跑两轮，第一轮的退回经验在第二轮被自动引用。
纯内存合成数据，不连数据库、不调用模型，可重复运行：python deploy/demo_evolution.py
"""
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]

import evolution as E  # noqa: E402
import memory  # noqa: E402

TASKS = ['登录接口', '注册接口', '找回密码接口', '令牌刷新接口']


def run():
    refs, health, mems, cands = [], {}, [], []

    def st_run(sql, a=()):
        if sql.startswith('INSERT INTO memory_refs'):
            refs.append(a)
        elif 'score=score+1' in sql:
            health.setdefault(a[0], {'score': 0, 'needs_review': 0})['score'] += 1
        elif 'needs_review=1' in sql:
            health.setdefault(a[0], {'score': 0, 'needs_review': 0})['needs_review'] = 1

    def st_rows(sql, a=()):
        if 'needs_review=1' in sql:
            return [{'memory_id': k} for k, v in health.items() if v['needs_review']]
        if 'FROM memory_refs' in sql:
            return [{'memory_id': r[0], 'level': r[1]} for r in {(x[0], x[1]) for x in refs if (x[2], x[3]) == a}]
        return []

    def cand(kind, dedupe, title, body, *a, **k):
        cands.append({'kind': kind, 'title': title, 'body': body})
        return len(cands)

    def relevant(text, **k):
        return [m for m in mems if any(w in text for w in m['keys'])]

    ps = [patch.object(E, '_ensure', lambda: None), patch.object(E.store, 'run', st_run), patch.object(E.store, 'rows', st_rows),
          patch.object(memory, 'candidate', cand), patch.object(memory, 'relevant', relevant)]
    for p in ps:
        p.start()
    try:
        results = []
        for rnd in (1, 2):
            first = 0
            for i, title in enumerate(TASKS):
                tid = rnd * 100 + i
                text, used = E.attach_to_task('demo', {'id': tid, 'title': title}, kind='plan', now=tid)
                # 合成规则：没有“令牌校验”经验时，接口类任务第一次提交会因缺少令牌校验被退回
                ok_first = bool(used) or i % 2 == 1
                if not ok_first:
                    E.on_task_result('demo', {'id': tid, 'title': title}, False, note='缺少令牌校验', now=tid, use_model=False)
                    if not mems:   # 人确认候选后入库
                        mems.append({'id': 1, 'level': 'team', 'title': '接口先校验令牌', 'body': cands[-1]['body'],
                                     'sources': [{'label': f'任务 #{tid}'}], 'keys': ['接口']})
                E.on_task_result('demo', {'id': tid, 'title': title, 'rework': 0 if ok_first else 1}, True, now=tid + 1, use_model=False)
                first += ok_first
            results.append((rnd, first, len(TASKS)))
    finally:
        for p in ps:
            p.stop()
    for rnd, f, n in results:
        print(f'第 {rnd} 轮：一次通过 {f}/{n}（{round(f * 100 / n)}%）')
    print(f'记忆引用记录 {len(refs)} 条；候选记忆 {len(cands)} 条；记忆 #1 得分 {health.get(1, {}).get("score", 0)}')
    return results


if __name__ == '__main__':
    r = run()
    sys.exit(0 if r[1][1] > r[0][1] else 1)
