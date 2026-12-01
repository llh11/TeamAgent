/* 团队对话 Markdown：网页与本地 Studio 共用。先整体转义，再只生成固定的标签；链接只允许 http/https。
   支持：标题、粗体/斜体/删除线、行内代码、代码块（highlight.js 识别的语言才高亮）、多级列表与任务清单、引用、表格、分隔线、
   链接与网址、@成员 与 #任务编号 高亮。opt.members 为成员姓名数组。 */
const mdEsc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const MD_FENCE = /^\s*(`{3,}|~{3,})\s*([\w+#.-]*)\s*$/;
const MD_LIST = /^(\s*)([-*+•]|\d{1,3}[.)、])\s+(.*)$/;
const MD_TABLE_SEP = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

function mdInline(raw, opt) {
  const keep = [], put = html => `\u0000${keep.push(html) - 1}\u0000`;
  let s = mdEsc(raw);
  s = s.replace(/`([^`\n]+)`/g, (_, c) => put(`<code class="md-ic">${c}</code>`));
  const link = (label, url) => put(`<a class="md-link" href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`);
  s = s.replace(/\[([^\]\n]{1,200})\]\((https?:\/\/[^\s)]+)\)/g, (_, t, u) => link(t, u));
  s = s.replace(/(^|[\s(（：:，,])(https?:\/\/[^\s<（）()，。]+)/g, (_, p, u) => p + link(u, u));
  s = s.replace(/\*\*([^*\n]+?)\*\*|__([^_\n]+?)__/g, (_, a, b) => `<b>${a || b}</b>`);
  s = s.replace(/(^|[^*\w])\*([^*\s][^*\n]*?)\*(?!\*)/g, '$1<i>$2</i>');
  s = s.replace(/~~([^~\n]+?)~~/g, '<s>$1</s>');
  const names = [...new Set(['云端AI', ...(opt.members || [])])].filter(Boolean).sort((a, b) => b.length - a.length);
  if (names.length) {
    const alt = names.map(n => mdEsc(n).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
    s = s.replace(new RegExp(`[@＠](${alt})((?:\\s*的)?\\s*(?:Agent|智能体))?`, 'gi'), m => put(`<span class="md-at">${m}</span>`));
  }
  s = s.replace(/(^|[^&\w#])#(\d{1,6})(?![\w;])/g, '$1<span class="md-ref">#$2</span>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => keep[+i]);
}

function mdCode(body, lang) {
  let html = mdEsc(body), known = false;
  try {
    if (lang && window.hljs?.getLanguage(lang)) { html = window.hljs.highlight(body, {language: lang, ignoreIllegals: true}).value; known = true; }
  } catch (e) { html = mdEsc(body); }
  return `<div class="md-code"><div class="md-code-head"><span>${mdEsc(known ? lang : lang || '文本')}</span><button type="button" class="md-copy">复制</button></div><pre><code class="hljs">${html}</code></pre></div>`;
}

function mdTable(lines, opt) {
  const cells = l => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
  const align = cells(lines[1]).map(c => c.startsWith(':') && c.endsWith(':') ? 'center' : c.endsWith(':') ? 'right' : '');
  const row = (l, tag) => `<tr>${cells(l).map((c, i) => `<${tag}${align[i] ? ` class="md-al-${align[i][0]}"` : ''}>${mdInline(c, opt)}</${tag}>`).join('')}</tr>`;
  return `<div class="md-table"><table><thead>${row(lines[0], 'th')}</thead><tbody>${lines.slice(2).map(l => row(l, 'td')).join('')}</tbody></table></div>`;
}

function mdList(items, opt) {
  /* items: [{indent, ordered, text}]；按缩进嵌套，最多 4 层 */
  let html = '', stack = [];
  const open = it => { stack.push(it); html += it.ordered ? `<ol${it.start > 1 ? ` start="${it.start}"` : ''}>` : '<ul>'; };
  const close = () => { const it = stack.pop(); html += '</li>' + (it.ordered ? '</ol>' : '</ul>'); };
  for (const it of items) {
    const level = Math.min(3, Math.floor(it.indent / 2));
    if (!stack.length || level > stack[stack.length - 1].level) open({level, ordered: it.ordered, start: it.start});
    else {
      while (stack.length > 1 && level < stack[stack.length - 1].level) close();
      if (stack[stack.length - 1].ordered !== it.ordered) { close(); open({level, ordered: it.ordered, start: it.start}); } else html += '</li>';
    }
    const task = /^\[([ xX])\]\s+(.*)$/.exec(it.text);
    html += task ? `<li class="md-task"><input type="checkbox" disabled ${task[1] === ' ' ? '' : 'checked'}> ${mdInline(task[2], opt)}` : `<li>${mdInline(it.text, opt)}`;
  }
  while (stack.length) close();
  return html.replace(/^<\/li>/, '');
}

function chatMarkdown(text, opt = {}) {
  const lines = String(text ?? '').slice(0, 40000).split(/\r?\n/), out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    let m = MD_FENCE.exec(line);
    if (m) {
      const body = [], fence = m[1];
      for (i++; i < lines.length && !lines[i].trim().startsWith(fence); i++) body.push(lines[i]);
      i++; out.push(mdCode(body.join('\n'), m[2].toLowerCase())); continue;
    }
    if (!line.trim()) { i++; continue; }
    if ((m = /^\s*(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line))) { out.push(`<div class="md-h md-h${Math.min(3, m[1].length)}">${mdInline(m[2], opt)}</div>`); i++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { out.push('<hr class="md-hr">'); i++; continue; }
    if (/^\s*>/.test(line)) {
      const body = []; for (; i < lines.length && /^\s*>/.test(lines[i]); i++) body.push(lines[i].replace(/^\s*>\s?/, ''));
      out.push(`<blockquote class="md-quote">${chatMarkdown(body.join('\n'), opt)}</blockquote>`); continue;
    }
    if (line.includes('|') && i + 1 < lines.length && MD_TABLE_SEP.test(lines[i + 1]) && lines[i + 1].includes('-')) {
      const rows = [line, lines[i + 1]]; for (i += 2; i < lines.length && lines[i].includes('|') && lines[i].trim(); i++) rows.push(lines[i]);
      out.push(mdTable(rows, opt)); continue;
    }
    if (MD_LIST.test(line)) {
      const items = [];
      for (; i < lines.length; i++) {
        const l = MD_LIST.exec(lines[i]);
        if (l) { const n = /^\d/.test(l[2]); items.push({indent: l[1].replace(/\t/g, '  ').length, ordered: n, start: n ? parseInt(l[2], 10) : 1, text: l[3]}); continue; }
        if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && items.length) { items[items.length - 1].text += ' ' + lines[i].trim(); continue; }
        break;
      }
      out.push(mdList(items, opt)); continue;
    }
    const para = [];
    for (; i < lines.length && lines[i].trim() && !MD_FENCE.test(lines[i]) && !MD_LIST.test(lines[i]) && !/^\s*(#{1,6}\s|>)/.test(lines[i]) &&
      !(lines[i].includes('|') && i + 1 < lines.length && MD_TABLE_SEP.test(lines[i + 1]) && lines[i + 1].includes('-')); i++) para.push(mdInline(lines[i], opt));
    if (!para.length) { para.push(mdInline(lines[i], opt)); i++; }
    out.push(`<p class="md-p">${para.join('<br>')}</p>`);
  }
  return `<div class="md">${out.join('')}</div>`;
}

/* 代码块“复制”按钮：两端都可用；剪贴板接口不可用时退回选中文本复制 */
if (!window.__mdCopy) {
  window.__mdCopy = true;
  document.addEventListener('click', async e => {
    const b = e.target.closest?.('.md-copy'); if (!b) return;
    const code = b.closest('.md-code').querySelector('code').textContent;
    try { await navigator.clipboard.writeText(code); }
    catch (err) { const t = document.createElement('textarea'); t.value = code; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove(); }
    b.textContent = '已复制'; setTimeout(() => { b.textContent = '复制'; }, 1500);
  });
}
