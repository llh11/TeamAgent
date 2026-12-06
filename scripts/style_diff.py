"""第 25 步：比较两次计算样式快照（hub/web/e2e/style_snapshot.spec.ts 生成），列出变化的元素和属性。

用法：python scripts/style_diff.py before.json after.json [--limit 40]
没有差异时退出码为 0，有差异时为 1。
"""
import argparse
import collections
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('before')
    ap.add_argument('after')
    ap.add_argument('--limit', type=int, default=40)
    a = ap.parse_args()
    before, after = (json.load(open(p, encoding='utf-8')) for p in (a.before, a.after))
    changes, by_prop = [], collections.Counter()
    for state in sorted(set(before) | set(after)):
        b, f = before.get(state), after.get(state)
        if b is None or f is None:
            changes.append((state, '(状态缺失)', '', '', ''))
            continue
        for el in sorted(set(b) | set(f)):
            if el not in b or el not in f:
                continue   # 结构差异（动态编号等）不算样式差异
            for prop, v in b[el].items():
                if f[el].get(prop) != v:
                    changes.append((state, el, prop, v, f[el].get(prop)))
                    by_prop[prop] += 1
    for c in changes[:a.limit]:
        print(' | '.join(map(str, c)))
    print(f'共 {len(changes)} 处差异；按属性：{dict(by_prop.most_common(10))}')
    return 1 if changes else 0


if __name__ == '__main__':
    sys.exit(main())
