"""第 09 步：术语检查。面向成员的界面文案中不出现内部词（relay、Runner、Forge、协进引擎、中转），统一用 docs/术语表.md 中的用户词。

只检查包含中文的字符串字面量与 HTML 文本/提示属性；代码标识符、接口路径、日志不在检查范围内。
确需保留的地方（协议接入说明等）写入 ALLOW，并注明原因。
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
# 第 06 段：产品面向通用团队，界面文案不再出现比赛和版本号用词
FORBIDDEN = [re.compile(p) for p in (r'(?i)\brelay\b', r'\bRunners?\b', r'\bForge\b', r'协进引擎', r'中转',
                                     r'黑客松', r'赛题', r'赛道', r'冲刺', r'限时项目', r'2\.6\.4', r'比赛计时', r'比赛作品',
                                     # 第 12 段：登录、模型来源、经验库等大白话叫法
                                     r'令牌', r'引擎', r'智能体', r'个人接入', r'设计工坊', r'启动 Studio', r'启动团队 Agent',
                                     r'FORGE', r'自带上游', r'上游(?:地址|模型|较慢)')]
CJK = re.compile(r'[\u4e00-\u9fff]')
BUNDLES = {'app-core-bundle.js', 'app-features-bundle.js', 'engine-views.js', 'task-views.js', 'human-views.js', 'paper-views.js',
           'issue-views.js', 'network-views.js', 'chat-markdown.js', 'orchestration-views.js', 'workspace-views.js'}   # 由 shared/ 源文件生成，检查源文件即可
SKIP = {'platform.js', 'platform-admin.js', 'sw.js'}   # 网站管理员页面面向运维，不在成员界面范围
# 白名单：(文件名, 文案片段) —— 片段命中即放行
ALLOW: list[tuple[str, str]] = [
    # 外部工具接入（MCP）面向会配置命令行的人，「令牌」与 Token 是该协议的通用叫法
    ('admin.js', 'TEAMAGENT_MCP_TOKEN'), ('admin.js', '读取令牌状态失败'),
    ('index.html', '读取令牌状态'), ('index.html', '生成 Token'), ('index.html', 'MCP 认证'),
    # README 的发布说明面向维护者，Hub / Relay 是部署脚本里的服务名
    ('README.md', '同步发布 Hub 和 Relay'),
    # 提及（@）识别用的正则源码，不是界面文案
    ('chat_markdown.js', '(?:Agent|智能体)'),
]


def files():
    for d in ('hub/web', 'shared', 'client/studio'):
        for p in sorted((ROOT / d).glob('*')):
            if p.suffix in ('.js', '.html') and p.name not in BUNDLES and p.name not in SKIP and not p.name.startswith(('landing', 'privacy', 'terms', 'platform')):
                yield p
    for name in ('README.md', 'client/README.md'):
        yield ROOT / name


def md_texts(text):
    """Markdown：去掉代码块、行内代码和链接地址；开发者目录表（以 | ` 开头的行）不算文案。"""
    text = re.sub(r'```.*?```', lambda m: re.sub(r'[^\n]', ' ', m.group(0)), text, flags=re.S)
    out = []
    for i, line in enumerate(text.split('\n'), 1):
        if line.lstrip().startswith('| `'):
            continue
        line = re.sub(r'`[^`]*`', ' ', line)
        line = re.sub(r'\]\([^)]*\)', ']', line)
        if CJK.search(line):
            out.append((i, line))
    return out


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
    if path.suffix == '.md':
        return md_texts(text)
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

    def test_markdown_ignores_code_and_link_targets(self):
        md = ROOT / 'README.md'
        self.assertEqual(violations(md, '见[说明](docs/Forge评测.md)，运行 `teamctl engine`。\n| `relay/` | 模型中转 |\n'), [])
        self.assertEqual(len(violations(md, '在 Studio 里点「启动团队 Agent」。\n')), 1)

    def test_glossary_exists_and_is_referenced(self):
        glossary = (ROOT / 'docs/术语表.md').read_text(encoding='utf-8')
        for word in ('电脑端', 'AI 助手', '开始接单', '其他登录方式', '使用自己的 API Key', '托管执行器', '经验库', '外部工具接入', '模型服务'):
            self.assertIn(word, glossary)
        self.assertIn('术语表.md', (ROOT / 'DESIGN.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
