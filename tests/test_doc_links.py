"""第 17 段：文档内相对链接必须有效；README 保持一屏以内、只写主站入口。"""
from pathlib import Path
import re
import unittest
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r'\]\(([^)\s]+)\)')
SKIP_DIRS = {'node_modules', 'archive', '.git', 'tmp', '__pycache__'}
PENDING = set()   # docs/img/home.png 已由实机 E2E 走查生成


def md_files():
    for p in ROOT.rglob('*.md'):
        if not SKIP_DIRS.intersection(p.relative_to(ROOT).parts):
            yield p


def broken():
    bad = []
    for p in md_files():
        text = re.sub(r'```.*?```', '', p.read_text(encoding='utf-8'), flags=re.S)
        for m in LINK.finditer(text):
            target = m.group(1).split('#')[0]
            if not target or re.match(r'[a-z]+:', target):
                continue
            dest = (p.parent / unquote(target)).resolve()
            rel = dest.relative_to(ROOT).as_posix() if dest.is_relative_to(ROOT) else str(dest)
            if rel in PENDING:
                continue
            if not dest.exists():
                bad.append(f'{p.relative_to(ROOT).as_posix()} → {target}')
    return bad


class DocLinkTests(unittest.TestCase):
    def test_relative_links_exist(self):
        bad = broken()
        self.assertEqual(bad, [], '文档里有失效的相对链接：\n' + '\n'.join(bad))

    def test_readme_fits_one_screen(self):
        s = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertLessEqual(len(s.splitlines()), 30)
        for bad in ('dev.teamagents.top', 'research.teamagents.top', '交接.md'):
            self.assertNotIn(bad, s)


if __name__ == '__main__':
    for b in broken():
        print(b)
