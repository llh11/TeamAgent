"""第 25 步：找出永远匹配不到元素的 CSS 规则（死规则）。

做法（保守）：选择器里必需的类名 / ID（:not()/:is()/:where()/:has() 里的不算必需）在全部 HTML / JS / TS / Python
源码里一次都没出现，且去掉最后一个“-”或“_”之后的前缀也没以字符串拼接的形式出现，才算死。逗号分隔的选择器逐个判断，
全部死掉才删除整条规则，部分死掉只删掉死的那几个。

用法：
  python scripts/css_dead_rules.py report [文件...]        # 列出死选择器
  python scripts/css_dead_rules.py report --json out.json   # 写成 JSON
  python scripts/css_dead_rules.py apply [文件...]          # 删除（可用 --skip skip.json 排除复核后认为不能删的选择器）
不给文件时检查样式检查清单里的全部源文件（不含打包产物与镜像）。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILT = {'app-bundle.css', 'features-bundle.css'}
MIRRORS = {'paper-views.css', 'human-views.css', 'issue-views.css', 'orchestration-views.css', 'chat-markdown.css', 'two-surface.css', 'minimal.css'}
SKIP_SRC = {'highlight.min.js', 'app-core-bundle.js', 'app-features-bundle.js'}
SKIP_DIRS = {'node_modules', '.git', 'test-results', 'playwright-report', '__pycache__', 'dist'}


def css_files():
    out = []
    for folder in ('hub/web', 'shared', 'client/studio'):
        for p in sorted((ROOT / folder).glob('*.css')):
            if folder == 'hub/web' and (p.name in BUILT or p.name in MIRRORS):
                continue
            out.append(p)
    return out


APP_JS = ['site-views.js', 'app.js', 'price-editor.js', 'billing.js', 'admin.js', 'monitor.js', 'chat-markdown.js', 'chat.js',
          'accounts.js', 'recovery.js', 'engine-views.js', 'network-views.js', 'engine.js', 'workspace.js', 'schedules.js',
          'projects.js', 'human-views.js', 'humans.js', 'orchestration-views.js', 'orchestration.js', 'paper-views.js', 'papers.js',
          'issue-views.js', 'issues.js', 'onboarding.js', 'closure.js', 'surface.js', 'notify.js', 'index.html']
APP = ['hub/web/' + n for n in APP_JS] + ['shared/*.js', 'hub/web/src/**/*.ts', 'hub/*.py', 'shared/*.py']
STUDIO = ['client/studio/*.js', 'client/studio/*.html', 'client/*.py', 'shared/*.js', 'shared/*.py']
LANDING = ['hub/web/landing*.html', 'hub/web/privacy.html', 'hub/web/terms.html', 'hub/web/landing.js', 'hub/web/site-views.js', 'hub/app.py']
PLATFORM = ['hub/web/platform*.html', 'hub/web/platform*.js', 'hub/web/site-views.js', 'hub/web/price-editor.js', 'hub/web/org.html', 'hub/web/org.js', 'hub/*.py']
# 每个样式表只对照加载它的页面及其脚本（共享样式同时对照网页端与本地工作台）
SCOPES = {
    'hub/web/landing.css': LANDING, 'hub/web/surface-landing.css': LANDING, 'hub/web/legal.css': LANDING,
    'hub/web/platform.css': PLATFORM, 'hub/web/org.css': PLATFORM, 'hub/web/price-editor.css': APP + PLATFORM,
    'client/studio/style.css': STUDIO, 'client/studio/redesign.css': STUDIO, 'client/studio/refresh.css': STUDIO,
}


def scope_for(rel):
    if rel in SCOPES:
        return SCOPES[rel]
    if rel.startswith('shared/'):
        return APP + STUDIO
    return APP


def corpus(globs):
    parts, seen = [], set()
    for g in globs:
        for p in sorted(ROOT.glob(g)):
            if p in seen or not p.is_file() or p.name in SKIP_SRC or set(p.parts) & SKIP_DIRS:
                continue
            seen.add(p)
            parts.append(p.read_text(encoding='utf-8', errors='ignore'))
    return '\n'.join(parts)


def strip_comments(text):
    return re.sub(r'/\*.*?\*/', lambda m: ' ' * len(m.group(0)), text, flags=re.S)


def split_top(sel):
    """按顶层逗号拆分选择器（括号里的逗号不拆）。"""
    out, depth, cur = [], 0, ''
    for ch in sel:
        if ch in '([':
            depth += 1
        elif ch in ')]':
            depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur)
            cur = ''
        else:
            cur += ch
    out.append(cur)
    return out


def required_tokens(sel):
    s = re.sub(r':(not|is|where|has|matches)\(', '\0', sel)
    # 去掉函数伪类的内容（\0 标记到对应右括号）
    out, depth = '', 0
    for ch in s:
        if ch == '\0':
            depth += 1
            continue
        if depth:
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
            continue
        out += ch
    out = re.sub(r'\[[^\]]*\]', '', out)   # 属性选择器里的值不算
    return re.findall(r'[.#](-?[A-Za-z_][\w-]*)', out)


class Checker:
    def __init__(self, globs):
        self.text = corpus(globs)
        self.cache = {}

    def present(self, token):
        if token not in self.cache:
            hit = re.search(r'(?<![\w-])' + re.escape(token) + r'(?![\w-])', self.text) is not None
            if not hit:   # 动态拼接：kind- + x、st_ + x、`${...}`
                m = re.match(r'(.+[-_])[^-_]+$', token)
                while m and not hit:
                    prefix = m.group(1)
                    hit = re.search(re.escape(prefix) + r"""(['"`]\s*\+|\$\{|['"`]\s*\))""", self.text) is not None \
                        or re.search(r"""['"`]""" + re.escape(prefix) + r"""['"`]""", self.text) is not None
                    m = re.match(r'(.+[-_])[^-_]+$', prefix[:-1])
            self.cache[token] = hit
        return self.cache[token]

    def dead(self, sel):
        return any(not self.present(t) for t in required_tokens(sel))


def rules(text):
    """返回样式规则 [(prelude_start, prelude_end, body_end, prelude)]（@media 内的也包括；@keyframes 等跳过）。"""
    clean = strip_comments(text)
    out, stack, start = [], [], 0
    for i, ch in enumerate(clean):
        if ch == '{':
            prelude = clean[start:i]
            stack.append((start, i, prelude.strip()))
            start = i + 1
        elif ch == '}':
            if stack:
                s, e, prelude = stack.pop()
                at_parent = [p for _, _, p in stack]
                if not prelude.startswith('@') and not any(p.startswith(('@keyframes', '@-webkit-keyframes', '@font-face', '@page')) for p in at_parent):
                    out.append((s, e, i + 1, prelude))
            start = i + 1
        elif ch == ';' and not stack:
            start = i + 1
    return out


def analyse(path, chk, skip=()):
    text = path.read_text(encoding='utf-8')
    edits, found = [], []
    for s, e, end, prelude in rules(text):
        parts = split_top(prelude)
        dead = [p for p in parts if chk.dead(p) and ' '.join(p.split()) not in skip]
        if not dead:
            continue
        found += [' '.join(p.split()) for p in dead]
        if len(dead) == len(parts):
            edits.append((s, end, ''))
        else:
            keep = ','.join(p.strip() for p in parts if p not in dead)
            lead = text[s:e][:len(text[s:e]) - len(text[s:e].lstrip())]
            edits.append((s, e, lead + keep))
    return text, edits, found


def main():
    args = sys.argv[1:]
    if not args or args[0] in ('-h', '--help'):
        print('Usage: python scripts/css_dead_rules.py <report|apply> [--json out.json] [--skip skip.json] [css_files...]')
        return 0
    mode = args.pop(0)
    out_json = skip_json = None
    if '--json' in args:
        out_json = args.pop(args.index('--json') + 1)
        args.remove('--json')
    if '--skip' in args:
        skip_json = args.pop(args.index('--skip') + 1)
        args.remove('--skip')
    skip = set(json.load(open(skip_json, encoding='utf-8'))) if skip_json else set()
    files = [ROOT / a for a in args] or css_files()
    checkers = {}
    report, saved = {}, 0
    for p in files:
        rel = str(p.relative_to(ROOT)).replace('\\', '/')
        key = tuple(scope_for(rel))
        chk = checkers.setdefault(key, Checker(key))
        text, edits, found = analyse(p, chk, skip)
        if not found:
            continue
        report[rel] = found
        if mode == 'apply':
            for s, end, rep in sorted(edits, reverse=True):
                text = text[:s] + rep + text[end:]
            text = re.sub(r'\n{3,}', '\n\n', text)
            before = p.stat().st_size
            p.write_text(text, encoding='utf-8', newline='')
            saved += before - p.stat().st_size
    for f, sels in report.items():
        print(f'{f}: {len(sels)} 个死选择器')
    print(f'合计 {sum(map(len, report.values()))} 个' + (f'；删除 {saved} 字节' if mode == 'apply' else ''))
    if out_json:
        json.dump(report, open(out_json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
