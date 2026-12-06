"""第 09 步：术语检查。面向成员的界面文案中不出现内部词（relay、Runner、Forge、协进引擎、中转），统一用 docs/术语表.md 中的用户词。

只检查包含中文的字符串字面量与 HTML 文本/提示属性；代码标识符、接口路径、日志不在检查范围内。
确需保留的地方（协议接入说明等）写入 ALLOW，并注明原因。
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = [re.compile(p) for p in (r'(?i)\brelay\b', r'\bRunners?\b', r'\bForge\b', r'协进引擎', r'中转')]
CJK = re.compile(r'[\u4e00-\u9fff]')
BUNDLES = {'app-core-bundle.js', 'app-features-bundle.js', 'engine-views.js', 'task-views.js', 'human-views.js', 'paper-views.js',
           'issue-views.js', 'network-views.js', 'chat-markdown.js', 'orchestration-views.js', 'workspace-views.js'}   # 由 shared/ 源文件生成，检查源文件即可
SKIP = {'platform.js', 'platform-admin.js', 'sw.js'}   # 网站管理员页面面向运维，不在成员界面范围
# 白名单：(文件名, 文案片段) —— 片段命中即放行
ALLOW: list[tuple[str, str]] = []   # 目前没有需要保留内部词的界面文案


def files():
    for d in ('hub/web', 'shared', 'client/studio'):
        for p in sorted((ROOT / d).glob('*')):
            if p.suffix in ('.js', '.html') and p.name not in BUNDLES and p.name not in SKIP and not p.name.startswith(('landing', 'privacy', 'terms', 'platform')):
                yield p


def strip_templates(s):
    """去掉模板字符串里的 ${…} 表达式，返回 (文本, 表达式源码)；表达式里的字符串另行检查。"""
    out, expr, depth, i = [], [], 0, 0
    while i < len(s):
        if s.startswith('${', i):
            depth += 1
            i += 2
            if depth == 1:
                expr.append('\n')
            continue
        if depth and s[i] == '{':
            depth += 1
        elif depth and s[i] == '}':
            depth -= 1
            i += 1
            continue
        (expr if depth else out).append(s[i])
        i += 1
    return ''.join(out), ''.join(expr)


JS_STRING = re.compile(r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`", re.S)
JS_COMMENT = re.compile(r'/\*.*?\*/|(?<![:\'"\\])//[^\n]*', re.S)
HTML_TEXT = re.compile(r'>([^<]+)<')
HTML_ATTR = re.compile(r'\b(?:title|placeholder|aria-label|data-tip)="([^"]*)"')
TAG = re.compile(r'<[^>]+>')


def user_texts(path, text):
    """返回 (行号, 文案) 列表。"""
    found = []
    def add(pos, value):
        if CJK.search(value):
            found.append((text.count('\n', 0, pos) + 1, value))
    if path.suffix == '.html':
        body = re.sub(r'<(script|style)\b.*?</\1>', lambda m: ' ' * len(m.group(0)), text, flags=re.S)
        body = re.sub(r'<!--.*?-->', lambda m: ' ' * len(m.group(0)), body, flags=re.S)
        for m in HTML_TEXT.finditer(body):
            add(m.start(1), m.group(1))
        for m in HTML_ATTR.finditer(body):
            add(m.start(1), m.group(1))
        for m in re.finditer(r'<script\b[^>]*>(.*?)</script>', text, re.S):
            for line, value in js_texts(m.group(1)):
                found.append((text.count('\n', 0, m.start(1)) + line, value))
        return found
    return js_texts(text)


def js_texts(text):
    code = JS_COMMENT.sub(lambda m: re.sub(r'[^\n]', ' ', m.group(0)), text)
    out = []
    for m in JS_STRING.finditer(code):
        raw = m.group(0)
        value, inner = strip_templates(raw[1:-1]) if raw[0] == '`' else (raw[1:-1], '')
        line = code.count('\n', 0, m.start()) + 1
        if inner:
            out.extend((line, v) for _, v in js_texts(inner))
        value = TAG.sub(' ', value)
        value = re.sub(r'(?:data-|class|id|href|for|aria-[a-z]+)=\\?["\'][^"\']*\\?["\']', ' ', value)   # 标记里的属性名与选择器不是文案
        if CJK.search(value):
            out.append((line, value))
    return out


def violations(path, text):
    bad = []
    for line, value in user_texts(path, text):
        if any(path.name == f and frag in value for f, frag in ALLOW):
            continue
        for rx in FORBIDDEN:
            if rx.search(value):
                bad.append(f'{path.relative_to(ROOT)}:{line}: {rx.pattern} → {value.strip()[:80]}')
                break
    return bad


class TerminologyTests(unittest.TestCase):
    def test_user_facing_copy_uses_glossary_terms(self):
        bad = [v for p in files() for v in violations(p, p.read_text(encoding='utf-8'))]
        self.assertEqual(bad, [], '面向成员的文案出现内部词，请按 docs/术语表.md 改成用户词：\n' + '\n'.join(bad))

    def test_check_catches_a_deliberate_violation(self):
        js = ROOT / 'hub/web/sample.js'
        sample = "toast('relay 连接异常：无法读取团队中转配置');\nconst forge = showForge();\nel.title = `打开 Forge ${x.id}`;\n"
        bad = violations(js, sample)
        self.assertEqual(len(bad), 2, bad)
        html = ROOT / 'hub/web/sample.html'
        self.assertEqual(len(violations(html, '<p title="协进引擎设置">托管 Runner 列表</p><script>let runner=1</script>')), 2)
        self.assertEqual(violations(html, '<div id="forge-eval" data-relay="1">经验库</div>'), [], '标识符与属性名不算文案')

    def test_glossary_exists_and_is_referenced(self):
        glossary = (ROOT / 'docs/术语表.md').read_text(encoding='utf-8')
        for word in ('本地助手', 'TeamAgent 桌面端', '托管执行器', '经验库', '外部工具接入', '模型服务'):
            self.assertIn(word, glossary)
        self.assertIn('术语表.md', (ROOT / 'DESIGN.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
