"""论文参考文献管理：BibTeX 解析、批量录入、人工核实与删除保护。"""
import re
import time

from flask import g, request

import humans
import store
from auth import fail, member_required, ok
from .common import (
    CITE_KEY, REF_KINDS, bp,
    _active, _can_manage, _get_paper_or_fail, _paper, _writable_paper_or_fail, cite_keys,
)

def _bib_fields(body):
    out = {}
    for m in re.finditer(r'(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|"[^"]*"|[^,\s}]+)', body):
        v = m.group(2).strip()
        if v[:1] in '{"':
            v = v[1:-1]
        out[m.group(1).lower()] = re.sub(r'[{}]', '', re.sub(r'\s+', ' ', v)).strip()
    return out


def parse_bibtex(text):
    """容错地解析 BibTeX 条目: 返回 [{key, kind, title, authors, year, venue, doi, url}]。"""
    out = []
    for m in re.finditer(r'@(\w+)\s*\{\s*([^,\s]+)\s*,', text or ''):
        kind = m.group(1).lower()
        if kind in ('comment', 'preamble', 'string'):
            continue
        depth, i = 1, m.end()
        start = text.index('{', m.start())
        i = start + 1
        while i < len(text) and depth:
            depth += {'{': 1, '}': -1}.get(text[i], 0)
            i += 1
        f = _bib_fields(text[m.end():i - 1])
        out.append({'key': m.group(2), 'kind': kind, 'title': f.get('title', ''), 'authors': f.get('author', ''),
                    'year': f.get('year', ''), 'venue': f.get('journal') or f.get('booktitle') or f.get('publisher') or f.get('school', ''),
                    'doi': f.get('doi', ''), 'url': f.get('url', ''), 'abstract': f.get('abstract', '')})
    return out[:300]


def _auto_key(r, taken):
    first = re.split(r'\s+and\s+|[,，;；]', r.get('authors') or '')[0].strip()
    last = (first.split(',')[0] if ',' in first else first.split(' ')[-1]) if first else ''
    base = re.sub(r'[^A-Za-z]', '', last).lower() or 'ref'
    base += re.sub(r'\D', '', str(r.get('year') or ''))[:4]
    key, n = base, 0
    while key in taken:
        n += 1
        key = base + chr(96 + n) if n < 27 else f'{base}_{n}'
    return key


@bp.post('/api/papers/<int:pid>/refs')
@member_required()
def refs_add(pid):
    p, err = _get_paper_or_fail(pid)
    if err:
        return err
    if err := _writable_paper_or_fail(p):
        return err
    d = request.get_json(silent=True) or {}
    items = parse_bibtex(d['bibtex']) if d.get('bibtex') else [d]
    added, skipped = add_refs(pid, [dict(r, source='manual', verified=1) for r in items], g.me['id'], with_skipped=True)
    if not added:
        return fail('没有新增文献' + ('：' + '、'.join(skipped[:8]) + ' 已存在或缺少题目' if skipped else '，请填写题目或粘贴 BibTeX'))
    return ok(added=added, skipped=skipped)


def add_refs(pid, items, actor, with_skipped=False):
    """写入文献库。source: manual(手动) / crossref / arxiv(数据库检索, 成员选中) / agent(Agent 检索产出, 待核实)。
    按 key、DOI 与题目去重。"""
    have = store.rows('SELECT key, doi, title FROM paper_refs WHERE paper_id=?', (pid,))
    taken = {r['key'] for r in have}
    dois = {r['doi'].lower() for r in have if r['doi']}
    titles = {r['title'].strip().lower() for r in have}
    added, skipped = [], []
    for r in items:
        title = str(r.get('title') or '').strip()[:500]
        doi = str(r.get('doi') or '').strip()[:200]
        if not title or title.lower() in titles or (doi and doi.lower() in dois):
            skipped.append(str(r.get('key') or title[:30] or '无题目'))
            continue
        key = re.sub(r'[^A-Za-z0-9_:.\-]', '', str(r.get('key') or ''))[:60] or _auto_key(r, taken)
        if key in taken:
            skipped.append(key)
            continue
        taken.add(key)
        titles.add(title.lower())
        if doi:
            dois.add(doi.lower())
        source = r.get('source') if r.get('source') in ('manual', 'crossref', 'arxiv', 'agent') else 'manual'
        store.run('INSERT INTO paper_refs(paper_id,key,kind,title,authors,year,venue,doi,url,note,added_by,created,source,verified,abstract) '
                  'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (pid, key, str(r.get('kind') or 'article').lower()[:20], title, str(r.get('authors') or '')[:500],
                   str(r.get('year') or '')[:10], str(r.get('venue') or '')[:300], doi,
                   str(r.get('url') or '')[:500] if str(r.get('url') or '').startswith(('http://', 'https://')) else '',
                   str(r.get('note') or '')[:1000], actor, time.time(), source, 1 if r.get('verified') else 0, str(r.get('abstract') or '')[:2000]))
        added.append(key)
    if added:
        humans.audit('paper.refs', f'paper:{pid}', {'added': added[:50], 'skipped': skipped[:20], 'source': sorted({str(r.get('source')) for r in items})}, actor)
    return (added, skipped) if with_skipped else added


@bp.post('/api/papers/<int:pid>/refs/verify-all')
@member_required()
def refs_verify_all(pid):
    """一键批量核实本论文全部待核实文献。"""
    p, err = _get_paper_or_fail(pid)
    if err:
        return err
    if err := _writable_paper_or_fail(p):
        return err
    rows = store.rows('SELECT id, note FROM paper_refs WHERE paper_id=? AND verified=0', (pid,))
    for r in rows:
        store.run('UPDATE paper_refs SET verified=1, note=? WHERE id=?',
                  ((r['note'] + f' · 由 {g.me["name"]} 批量核实').strip(' ·')[:1000], r['id']))
    if rows:
        humans.audit('paper.refs.verify_all', f'paper:{pid}', {'count': len(rows)})
    return ok(verified=len(rows))


@bp.post('/api/papers/refs/<int:rid>/verify')
@member_required()
def ref_verify(rid):
    """人工核实文献: 确认条目真实存在、信息无误且与本文相关。核实前不能在正文中引用。"""
    r = store.row('SELECT * FROM paper_refs WHERE id=?', (rid,))
    if not r:
        return fail('文献不存在', 404)
    if err := _writable_paper_or_fail(_paper(r['paper_id'])):
        return err
    store.run('UPDATE paper_refs SET verified=1, note=? WHERE id=?', ((r['note'] + f' · 由 {g.me["name"]} 核实').strip(' ·')[:1000], rid))
    humans.audit('paper.refs.verify', f"paper:{r['paper_id']}", {'key': r['key']})
    return ok()


@bp.post('/api/papers/refs/<int:rid>/delete')
@member_required()
def ref_delete(rid):
    r = store.row('SELECT * FROM paper_refs WHERE id=?', (rid,))
    if not r:
        return fail('文献不存在', 404)
    p = _paper(r['paper_id'])
    if err := _writable_paper_or_fail(p):
        return err
    if not (r['added_by'] == g.me['id'] or _can_manage(p)):
        return fail('只有添加人或论文发起人可以删除文献', 403)
    users = [s['title'] for s in store.rows('SELECT title, content FROM paper_sections WHERE paper_id=?', (p['id'],)) if r['key'] in cite_keys(s['content'])]
    if users:
        return fail('该文献仍被以下章节引用：' + '、'.join(users[:5]), 409)
    store.run('DELETE FROM paper_refs WHERE id=?', (rid,))
    humans.audit('paper.refs.delete', f"paper:{p['id']}", {'key': r['key']})
    return ok()

