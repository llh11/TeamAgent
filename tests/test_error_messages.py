"""第 12 段：对外报错不得拼接异常原文。
fail() 里禁止 {e}、repr(、str(e)[..] 和「前缀 + str(e)」；
单独的 fail(str(e)) 只允许出现在捕获具体业务异常（ValueError、PermissionError 等）的 except 之后，
不允许出现在 except Exception 兜底之后。"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
BAD = re.compile(r"fail\([^)]*(\{e\}|repr\(|str\(e\)\[|[\"']\s*\+\s*str\(e\))")
BARE = re.compile(r"fail\(\s*str\(e\)")
EXCEPT = re.compile(r"^\s*except\b(.*):")


def scan():
    bad = []
    for p in sorted((ROOT / 'hub').rglob('*.py')):
        if 'tmp' in p.parts:
            continue
        lines = p.read_text(encoding='utf-8').splitlines()
        for i, line in enumerate(lines):
            where = f'{p.relative_to(ROOT)}:{i + 1}'
            if BAD.search(line):
                bad.append(where + ' 拼接了异常原文')
                continue
            if not BARE.search(line):
                continue
            if 'isinstance(e,ValueError)' in line.replace(' ', ''):
                continue   # commons/forge 的 invalid()：只有 ValueError 才返回原文
            clause = next((m.group(1) for j in range(i, max(-1, i - 12), -1) if (m := EXCEPT.match(lines[j]))), None)
            if clause is None or not clause.strip() or re.search(r'\b(Exception|BaseException)\b', clause):
                bad.append(where + f' 在非业务异常后返回 str(e)（except{clause or ""}）')
    return bad


class ErrorMessageTests(unittest.TestCase):
    def test_no_raw_exception_text(self):
        bad = scan()
        self.assertEqual(bad, [], '对外报错请改成固定中文，异常细节写 logging.exception：\n' + '\n'.join(bad))


if __name__ == '__main__':
    for b in scan():
        print(b)
