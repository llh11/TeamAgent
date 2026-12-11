"""第 25 步：逐条检查覆盖层里的 !important 是否真的需要。

list    ：列出文件里每条带 !important 的声明（编号、选择器、@media 条件、属性、在文本中的位置），写成 JSON，
          供 hub/web/e2e/style_snapshot.spec.ts 的审计模式在真实页面里逐条去掉后比较计算样式。
apply   ：读审计结果，把“所有状态下去掉都不改变任何元素计算样式、且至少匹配过一个元素”的声明去掉 !important。

用法：
  python scripts/css_important_audit.py list hub/web/refresh.css out.json
  python scripts/css_important_audit.py apply hub/web/refresh.css audit-result.json
"""
import json
import re
import sys

KEEP_PSEUDO = re.compile(r':(hover|focus|focus-visible|focus-within|active|checked|disabled|invalid|placeholder-shown|target)\b|::?[a-z-]+\(|::')


def strip_comments(text):
    return re.sub(r'/\*.*?\*/', lambda m: ' ' * len(m.group(0)), text, flags=re.S)


def declarations(text):
    """返回 [{id, selector, media, prop, start, end}]，start/end 是 '!important' 在原文中的位置。"""
    clean = strip_comments(text)
    out, stack, i, prelude_start = [], [], 0, 0
    while i < len(clean):
        ch = clean[i]
        if ch == '{':
            stack.append(clean[prelude_start:i].strip())
            prelude_start = i + 1
        elif ch == '}':
            if stack:
                stack.pop()
            prelude_start = i + 1
        elif ch == ';' and not stack:
            prelude_start = i + 1   # 顶层 @import / @charset
        i += 1
    # 第二遍：在每个样式块内部找声明
    stack, i, prelude_start = [], 0, 0
    while i < len(clean):
        ch = clean[i]
        if ch == '{':
            prelude = clean[prelude_start:i].strip()
            stack.append((prelude, i + 1))
            prelude_start = i + 1
        elif ch == '}':
            prelude, body_start = stack.pop() if stack else ('', i)
            if not prelude.startswith('@'):
                media = ' and '.join(p[len('@media'):].strip() for p, _ in stack if p.startswith('@media'))
                other_at = any(p.startswith('@') and not p.startswith('@media') for p, _ in stack)
                body = clean[body_start:i]
                pos = 0
                for decl in body.split(';'):
                    m = re.search(r'!\s*important', decl)
                    if m and ':' in decl and not other_at:
                        prop = decl.split(':', 1)[0].strip().lower()
                        start = body_start + pos + m.start()
                        out.append({'id': len(out), 'selector': ' '.join(prelude.split()), 'media': media, 'prop': prop,
                                    'decl': ' '.join(decl.split()), 'start': start, 'end': body_start + pos + m.end(),
                                    'conservative': bool(KEEP_PSEUDO.search(prelude))})
                    pos += len(decl) + 1
            prelude_start = i + 1
        i += 1
    return out


def main():
    if len(sys.argv) < 4:
        print('Usage: python scripts/css_important_audit.py <list|apply> <css_file> <json_file>', file=sys.stderr)
        return 2
    mode, css = sys.argv[1], sys.argv[2]
    text = open(css, encoding='utf-8', newline='').read()
    decls = declarations(text)
    if mode == 'list':
        json.dump({'file': css, 'declarations': decls}, open(sys.argv[3], 'w', encoding='utf-8'), ensure_ascii=False)
        print(f'{len(decls)} 条 !important 声明；其中 {sum(d["conservative"] for d in decls)} 条带交互状态或伪元素，保守保留')
        return 0
    result = json.load(open(sys.argv[3], encoding='utf-8'))
    needed, matched = set(result['needed']), set(result['matched'])
    drop = [d for d in decls if not d['conservative'] and d['id'] in matched and d['id'] not in needed]
    for d in sorted(drop, key=lambda d: -d['start']):
        assert re.fullmatch(r'!\s*important', text[d['start']:d['end']]), d
        text = text[:d['start']] + text[d['end']:]
    open(css, 'w', encoding='utf-8', newline='').write(text)
    print(f'去掉 {len(drop)} 条；保留 {len(decls) - len(drop)} 条（必要 {len(needed)}，未匹配 {len(decls) - len(matched)}，保守 {sum(d["conservative"] for d in decls)}）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
