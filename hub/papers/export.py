"""论文导出与 AI 使用声明：Markdown / LaTeX / BibTeX 导出与声明生成。"""
import difflib
import io
import re
import time

from flask import Response, g, request

import humans
import store
from auth import fail, member_required, ok
from .common import (
    CITE, CITE_KEY, KINDS, MODES, REF_KINDS, SEC_STATUS, SUG_KINDS, bp,
    _get_paper_or_fail, _json, _names, _paper, cite_keys, policy,
)

def _section_ai_confirmation(s, db=None):
    """Check verifiable human confirmation event for a section's current revision."""
    rev = s.get('rev') or 0
    if s.get('ai_confirmed_rev') == rev and s.get('ai_confirmed_by') and rev > 0:
        return {
            'confirmed': True,
            'confirmed_by': s['ai_confirmed_by'],
            'confirmed_rev': rev,
            'confirmed_at': s.get('ai_confirmed_at'),
            'source': 'section_confirm',
        }
    # Fallback to verifiable audit_log paper.submit event (also supports historical sections)
    pid = store.project_id()
    target = f"section:{s['id']}"
    select = (lambda sql, args: [dict(r) for r in db.execute(sql, args).fetchall()]) if db is not None else store.rows
    entries = select(
        "SELECT actor, ts, detail FROM audit_log WHERE project=? AND target=? AND kind='paper.submit' ORDER BY id DESC LIMIT 20",
        (pid, target),
    )
    for e in entries:
        det = _json(e.get('detail'), {})
        if det.get('confirm_ai') is True and det.get('rev') == rev and rev > 0:
            return {
                'confirmed': True,
                'confirmed_by': det.get('confirmed_by') or e.get('actor'),
                'confirmed_rev': rev,
                'confirmed_at': det.get('confirmed_at') or e.get('ts'),
                'source': 'audit_submit',
            }
    return {'confirmed': False, 'confirmed_by': None, 'confirmed_rev': None, 'confirmed_at': None, 'source': ''}


def statement(pid, db=None):
    """按实际记录与可核对的人工确认事件生成 AI 使用声明。"""
    select = (lambda sql, args=(): [dict(r) for r in db.execute(sql, args).fetchall()]) if db is not None else store.rows
    p = (dict(db.execute('SELECT * FROM papers WHERE id=?', (pid,)).fetchone()) if db is not None else _paper(pid))
    names = {m['id']: m['name'] for m in select('SELECT id,name FROM members')} if db is not None else _names()
    secs = select('SELECT * FROM paper_sections WHERE paper_id=? ORDER BY ord, id', (pid,))
    cfg = store.conf()
    model = cfg.get('planner_model') or cfg.get('default_model') or '团队配置的大语言模型'
    lines, rows, unconfirmed = [], [], []
    for s in secs:
        acc = select("SELECT kind, origin, content FROM paper_suggestions WHERE section_id=? AND state='accepted' ORDER BY id", (s['id'],))
        direct_ai = select("SELECT origin, content FROM paper_revisions WHERE section_id=? AND origin IN ('ai','agent') ORDER BY id", (s['id'],))
        rev_rows = select("SELECT COUNT(*) n FROM paper_suggestions WHERE section_id=? AND kind='review' AND state IN ('ready','dismissed')", (s['id'],))
        reviews = rev_rows[0]['n'] if rev_rows else 0
        ai_acc = [a for a in acc if a['origin'] in ('ai', 'agent')]
        kinds = sorted({SUG_KINDS[a['kind']] for a in ai_acc} | ({'Agent 起草'} if direct_ai and not ai_acc else set()))
        keep = None
        drafts = [a for a in ai_acc if a['kind'] in ('draft', 'agent')] or direct_ai
        if drafts and s['content']:
            a, b = drafts[-1]['content'][:20000], s['content'][:20000]
            keep = round(difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() * 100)
        conf = _section_ai_confirmation(s, db=db) if (kinds or drafts) else {'confirmed': True, 'confirmed_by': None, 'confirmed_rev': None, 'confirmed_at': None, 'source': ''}
        needs_confirm = bool(kinds or drafts)
        human_confirmed = bool(conf['confirmed']) if needs_confirm else True
        if needs_confirm and not human_confirmed:
            unconfirmed.append(s['title'])
        confirmer_name = names.get(conf['confirmed_by'], names.get(s['owner'], '负责人')) if conf['confirmed_by'] else ''
        rows.append({
            'section_id': s['id'], 'section': s['title'], 'rev': s['rev'], 'mode': MODES.get(s['mode']),
            'core': bool(s['core']), 'owner': names.get(s['owner'], ''),
            'ai_used': kinds, 'ai_review': reviews, 'draft_similarity': keep,
            'status': SEC_STATUS.get(s['status']),
            'human_confirmed': human_confirmed,
            'unconfirmed_ai': needs_confirm and not human_confirmed,
            'confirmed_by': conf['confirmed_by'],
            'confirmed_by_name': confirmer_name,
            'confirmed_rev': conf['confirmed_rev'],
            'confirmed_at': conf['confirmed_at'],
        })
        if kinds or reviews:
            part = '、'.join(kinds + ([f'AI 审读 {reviews} 次'] if reviews else []))
            extra = f'，现稿与 AI 草稿相似度约 {keep}%' if keep is not None else ''
            if needs_confirm and not human_confirmed:
                verify_txt = f"；尚未完成人工逐句核改确认（当前第 {s['rev']} 版）"
            elif needs_confirm:
                verify_txt = f"；已由 {confirmer_name or names.get(s['owner'], '负责人')} 对第 {conf['confirmed_rev']} 版逐句核改并确认"
            else:
                verify_txt = f"；由 {names.get(s['owner'], '负责人')} 审阅参考"
            lines.append(f"- {s['title']}：{part}{extra}{verify_txt}。" + ('（核心章节）' if s['core'] and drafts else ''))
    if lines:
        if unconfirmed:
            header = (f"本文在写作过程中使用了 {model} 辅助语言表达与结构组织。"
                      f"注意：以下章节仍未完成人工逐句核改确认，不可作为最终核改声明直接投稿：{'、'.join(unconfirmed)}。具体记录如下：\n")
        else:
            header = (f"本文在写作过程中使用了 {model} 辅助语言表达与结构组织。研究问题、研究设计、数据、结果解读与结论由作者完成并负责；"
                      "AI 生成的文字均已按可核对的人工确认记录逐句核改后采用，引用文献均由作者核实。具体如下：\n")
        text = header + '\n'.join(lines)
    else:
        text = '本文写作过程中未采用生成式 AI 撰写或改写的文字。'
    import paper_work
    agent = [l for l in paper_work.link_states(pid) if l['executor'] == 'agent' and not l.get('missing')]
    if agent:
        kinds = sorted({l['type_label'] for l in agent})
        text += (f"\n此外，{'、'.join(kinds)}等 {len(agent)} 项工作由 AI 编码 Agent 在团队成员名下执行，"
                 "代码与运行记录保存在团队仓库，文中实验数值均取自实际运行产生的结果文件，并由作者核对。")
    return {'text': text, 'rows': rows, 'model': model, 'agent_work': len(agent), 'unconfirmed_sections': unconfirmed}


def _esc_tex(s):
    parts = re.split(r'(\$\$.+?\$\$|\$[^$\n]+\$)', s, flags=re.S)
    rep = {'\\': r'\textbackslash{}', '&': r'\&', '%': r'\%', '#': r'\#', '_': r'\_', '{': r'\{', '}': r'\}', '~': r'\textasciitilde{}', '^': r'\^{}'}
    return ''.join(x if i % 2 else ''.join(rep.get(c, c) for c in x) for i, x in enumerate(parts))


def _ref_line(r, n=None):
    tag = REF_KINDS.get(r['kind'], 'J')
    s = f"{r['authors'] or '佚名'}. {r['title']}[{tag}]"
    if r['venue']:
        s += f". {r['venue']}"
    if r['year']:
        s += f", {r['year']}"
    s += '.'
    if r['doi']:
        s += f" DOI: {r['doi']}."
    elif r['url']:
        s += f" {r['url']}."
    return (f'[{n}] ' if n is not None else '') + s


def export(pid, fmt='md', with_statement=True):
    p = _paper(pid)
    secs = store.rows('SELECT * FROM paper_sections WHERE paper_id=? ORDER BY ord, id', (pid,))
    refs = {r['key']: r for r in store.rows('SELECT * FROM paper_refs WHERE paper_id=?', (pid,))}
    order = []
    for s in secs:
        for k in cite_keys(s['content']):
            if k in refs and k not in order:
                order.append(k)
    num = {k: i + 1 for i, k in enumerate(order)}

    def cite(m):
        ks = CITE_KEY.findall(m.group(1))
        if fmt == 'tex':
            return '\\cite{' + ','.join(ks) + '}'
        if p['cite_style'] == 'author-year':
            return '(' + '; '.join((re.split(r'\s+and\s+|[,，]', refs[k]['authors'])[0].strip() or k) + ', ' + (refs[k]['year'] or 'n.d.')
                                   if k in refs else '?' + k for k in ks) + ')'
        return '[' + ','.join(str(num[k]) if k in num else '?' + k for k in ks) + ']'

    st = statement(pid) if with_statement else None
    if fmt == 'bib':
        out = []
        for r in refs.values():
            fields = [('title', r['title']), ('author', r['authors']), ('year', r['year']),
                      ('journal' if r['kind'] == 'article' else 'booktitle', r['venue']), ('doi', r['doi']), ('url', r['url'])]
            out.append(f"@{r['kind'] or 'article'}{{{r['key']},\n" + ',\n'.join(f'  {k} = {{{v}}}' for k, v in fields if v) + '\n}')
        return p['title'][:60] + '.bib', '\n\n'.join(out) + '\n'
    if fmt == 'tex':
        body = ['\\documentclass{ctexart}' if p['lang'] == 'zh' else '\\documentclass{article}', '\\usepackage{amsmath}', '\\usepackage{graphicx}',
                '\\title{' + _esc_tex(p['title']) + '}', '\\author{' + _esc_tex(p['authors']) + '}', '\\begin{document}', '\\maketitle']
        for s in secs:
            body.append('\\section{' + _esc_tex(s['title']) + '}')
            figs = []

            def fig(m, _figs=figs):
                _figs.append((m.group(1), m.group(2)))
                return f'\x00fig{len(_figs) - 1}\x00'
            text = re.sub(r'<!-- 结果来源 [^>]*-->\n?', '', s['content'] or '')
            text = re.sub(r'!\[([^\]]*)\]\(repo:([^)\s]+)\)', fig, text)
            text = re.sub(r'^###\s+(.+)$', lambda m: '\x00sub2' + m.group(1), text, flags=re.M)
            text = re.sub(r'^##?\s+(.+)$', lambda m: '\x00sub1' + m.group(1), text, flags=re.M)
            chunks = CITE.split(text)
            out = []
            for i, c in enumerate(chunks):
                out.append(cite(re.match(r'(.*)', c, re.S)) if i % 2 else _esc_tex(c))
            t = ''.join(out)
            t = re.sub(r'\x00sub1(.+)', lambda m: '\\subsection{' + m.group(1) + '}', t)
            t = re.sub(r'\x00sub2(.+)', lambda m: '\\subsubsection{' + m.group(1) + '}', t)
            t = re.sub(r'\*\*(.+?)\*\*', r'\\textbf{\1}', t)
            t = re.sub(r'(?<!\*)\*([^*\n]+?)\*(?!\*)', r'\\emph{\1}', t)
            t = re.sub(r'`([^`\n]+?)`', r'\\texttt{\1}', t)
            t = re.sub(
                r'\x00fig(\d+)\x00',
                lambda m, _figs=figs: '\\begin{figure}[htbp]\\centering\\includegraphics[width=0.9\\linewidth]{'
                + _figs[int(m.group(1))][1]
                + '}\\caption{' + _esc_tex(_figs[int(m.group(1))][0]) + '}\\end{figure}',
                t,
            )
            body.append(t)
        if st and with_statement:
            body += ['\\section*{' + ('AI 使用声明' if p['lang'] == 'zh' else 'Declaration of Generative AI Use') + '}', _esc_tex(st['text'])]
        if order:
            body.append('\\begin{thebibliography}{99}')
            body += ['\\bibitem{' + k + '} ' + _esc_tex(_ref_line(refs[k])) for k in order]
            body.append('\\end{thebibliography}')
        body.append('\\end{document}')
        return p['title'][:60] + '.tex', '\n\n'.join(body) + '\n'
    md = [f"# {p['title']}"]
    if p['authors']:
        md.append(p['authors'])
    for i, s in enumerate(secs, 1):
        md.append(f"## {s['title']}")
        body = re.sub(r'<!-- 结果来源 [^>]*-->\n?', '', s['content'] or '')
        body = re.sub(r'!\[([^\]]*)\]\(repo:([^)\s]+)\)', r'![\1](\2)', body)
        md.append(CITE.sub(cite, body) or '（本章尚未撰写）')
    if st and with_statement:
        md += ['## AI 使用声明' if p['lang'] == 'zh' else '## Declaration of Generative AI Use', st['text']]
    if order:
        md.append('## 参考文献' if p['lang'] == 'zh' else '## References')
        if p['cite_style'] == 'author-year':
            md.append('\n'.join(_ref_line(refs[k]) for k in sorted(order, key=lambda k: refs[k]['authors'])))
        else:
            md.append('\n'.join(_ref_line(refs[k], num[k]) for k in order))
    return p['title'][:60] + '.md', '\n\n'.join(md) + '\n'


@bp.get('/api/papers/<int:pid>/statement')
@member_required()
def paper_statement(pid):
    p, err = _get_paper_or_fail(pid)
    if err:
        return err
    return ok(**statement(pid))


@bp.route('/api/papers/<int:pid>/export', methods=['GET', 'POST'])
@member_required()
def paper_export(pid):
    p, err = _get_paper_or_fail(pid)
    if err:
        return err
    d = (request.get_json(silent=True) or {}) if request.method == 'POST' else request.args
    fmt = d.get('fmt') if d.get('fmt') in ('md', 'tex', 'bib') else 'md'
    with_st = str(d.get('statement', '1')) not in ('0', 'false', 'False')
    name, text = export(pid, fmt, with_st)
    name = humans._safe_name(name)
    if request.method == 'POST' and d.get('save'):
        a = humans.store_upload(io.BytesIO(text.encode('utf-8')), name, 'project', '论文', 'paper,' + fmt,
                                f"论文「{p['title'][:60]}」导出 · {time.strftime('%m-%d %H:%M')}")
        store.event(g.me['id'], 'paper', f"导出论文「{p['title'][:40]}」到资料库")
        return ok(asset=a, name=name)
    if request.args.get('download') == '1':
        return Response(text.encode('utf-8'), mimetype='text/plain; charset=utf-8',
                        headers={'Content-Disposition': "attachment; filename*=UTF-8''" + __import__('urllib.parse').parse.quote(name)})
    return ok(name=name, text=text)

