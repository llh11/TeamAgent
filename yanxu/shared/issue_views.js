/* 团队问题（issue）：网页与本地 Studio 共用的卡片、提问题表单、列表筛选、处理与详情。
   一个问题一张卡片：提出 → 接收方（成员或成员的 Agent）处理并标记已解决、写明说明 → 提问方确认关闭或退回未解决。
   网络、上传与提示由各端通过 io 注入：
   io.get(path) / io.post(path, body) 使用 hub 接口路径，失败时抛出 Error；io.upload(files, fields) 返回资产数组；
   io.image(id) 返回图片地址；io.download(asset)；io.toast(msg, kind)；io.me() 返回 {id, role}；
   io.message(id) 返回对话里的某条消息；io.changed() 在问题有变化后通知所在端刷新；io.badge(counts)。
   依赖 human_views.js 的 hxEsc / hxTime / hxSize 与对话框样式。动态文本一律经过 hxEsc() 或 chatMarkdown()。 */
const IX_STATE = {open: '待处理', reopened: '退回未解决', resolved: '已解决·待确认', closed: '已关闭'};
const IX_BOX = {in: '我收到的', out: '我提出的', open: '未解决', all: '全部'};
const IX_SCOPE = {'': '不指定', project: '项目', task: 'Agent 任务', human: '人员任务', doc: '文档（PPT、计划书等）', other: '其他'};
const IX_AUDIT = {'issue.create': '提出问题', 'issue.resolve': '标记已解决', 'issue.reopen': '退回未解决', 'issue.close': '确认关闭', 'issue.withdraw': '撤回问题',
  'issue.forward': '转交', 'issue.comment': '补充说明', 'issue.triage': 'Agent 分流'};
const IX_IMG = /^image\/(png|jpeg|gif|webp)$/;
/* 描述里有两条以上编号或列表项，多半是把几个问题放在了一起 */
const ixMulti = text => (String(text).match(/^\s*(?:\d+[.、)）]|[一二三四五六七八九十]+[、.]|[-*•])\s*\S/gm) || []).length;

function installIssueViews(io) {
  const S = {opts: null, optsAt: 0, box: localStorage.getItem('tm_ix_box') || 'in', q: '', counts: null, since: 0, cache: new Map(), listOpen: false, alive: true};
  const me = () => io.me() || {};
  const md = text => typeof chatMarkdown === 'function' ? chatMarkdown(text || '', {members: (S.opts?.members || []).map(m => m.name)}) : `<p>${hxEsc(text)}</p>`;
  const BTN = 'btn button primary', GHOST = 'btn button ghost';
  function dlg() {
    let d = document.querySelector('dialog.hx-dialog:not(.px-dialog)');
    if (!d) { d = document.createElement('dialog'); d.className = 'hx-dialog'; document.body.appendChild(d); d.addEventListener('close', () => { d.innerHTML = ''; }); }
    return d;
  }
  function modal(title, body, wide) {
    const d = dlg(); S.listOpen = false;
    d.classList.toggle('wide', !!wide);
    d.innerHTML = `<div class="hx-dh"><h2>${hxEsc(title)}</h2><button class="${GHOST}" type="button" data-hx-close>关闭</button></div>${body}`;
    d.querySelector('[data-hx-close]').onclick = () => d.close();
    if (!d.open) d.showModal();
    return d;
  }
  async function options(force) {
    if (force || !S.opts || Date.now() - S.optsAt > 30000) { S.opts = await io.get('/api/issues/options'); S.optsAt = Date.now(); }
    return S.opts;
  }
  /* 卡片总用最新版本：轮询拿到的变化会盖过对话快照里的旧状态 */
  function fresh(i) { if (!i) return i; const c = S.cache.get(i.id); if (!c || (i.updated || 0) >= (c.updated || 0)) { S.cache.set(i.id, i); return i; } return c; }

  /* ---------- 卡片 ---------- */
  function actions(i, compact) {
    const c = i.can || {}, b = (op, label, primary) => `<button type="button" class="${primary ? BTN : GHOST}" data-ix="${op}" data-id="${i.id}">${label}</button>`;
    return [c.resolve ? b('resolve', '标记已解决', true) : '', c.close ? b('close', '确认关闭', true) : '', c.reopen ? b('reopen', '退回未解决') : '',
      c.forward ? b('forward', '转交') : '', compact ? b('detail', '详情与记录') : ''].join('');
  }
  function thumbs(i) {
    if (!i.assets?.length) return '';
    return `<div class="ix-files">${i.assets.map(a => IX_IMG.test(a.mime) ? `<button type="button" class="ix-thumb" data-ix="image" data-id="${a.id}" title="${hxEsc(a.name)}"><img alt="${hxEsc(a.name)}" data-ix-img="${a.id}"></button>`
      : `<button type="button" class="hx-link" data-ix="file" data-id="${a.id}" data-name="${hxEsc(a.name)}">${hxEsc(a.name)}</button>`).join('')}</div>`;
  }
  function card(issue, opts = {}) {
    const i = fresh(issue);
    if (!i) return '<div class="ix-card ix-gone">问题已不存在</div>';
    const route = `${hxEsc(i.asker_label)} → ${hxEsc(i.assignee_label)}`;
    const handling = i.handling && ['open', 'reopened'].includes(i.status) ? `<span class="ix-handling">${hxEsc(i.handling)}</span>` : '';
    const res = i.resolution && i.status !== 'open' ? `<div class="ix-res${i.status === 'reopened' ? ' old' : ''}"><small>${i.status === 'reopened' ? '上次处理说明' : '处理说明'} · ${hxEsc(i.resolver_label)} · ${hxTime(i.resolved)}</small>${md(i.resolution)}</div>` : '';
    const body = opts.full ? md(i.body) : md(i.body.length > 360 ? i.body.slice(0, 360) + '…' : i.body);
    return `<div class="ix-card st-${hxEsc(i.status)}" data-ix-card="${i.id}"${opts.full ? ' data-full="1"' : ''}${opts.bare ? ' data-bare="1"' : ''}>
      <div class="ix-top"><button type="button" class="ix-no" data-ix="detail" data-id="${i.id}">问题 #${i.id}</button><span class="ix-state st-${hxEsc(i.status)}">${hxEsc(IX_STATE[i.status] || i.status_label)}</span>${i.rounds ? `<span class="ix-round">第 ${i.rounds + 1} 轮</span>` : ''}${handling}</div>
      <b class="ix-title">${hxEsc(i.title)}</b>
      <div class="ix-route">${route}${i.scope_label ? ` · <span>${hxEsc(i.scope_label)}</span>` : ''}</div>
      ${opts.full || i.body !== i.title ? `<div class="ix-body">${body}</div>` : ''}${thumbs(i)}${res}
      ${opts.bare ? '' : `<div class="ix-acts">${actions(i, !opts.full)}</div>`}</div>`;
  }
  /* 同一张图只取一次：Studio 每次刷新都会重建卡片 */
  const images = new Map();
  async function paintImages(root) {
    for (const img of (root || document).querySelectorAll('img[data-ix-img]:not([src])')) {
      const id = +img.dataset.ixImg; img.src = 'data:,';
      if (!images.has(id)) images.set(id, io.image(id).catch(e => { images.delete(id); throw e; }));
      try { img.src = await images.get(id); } catch (e) { img.closest('.ix-thumb')?.classList.add('broken'); }
    }
  }
  /* 对话里的进度行：谁对哪个问题做了什么 */
  function evLine(m) {
    const i = m.issue ? fresh(m.issue) : null;
    return `<div class="ix-ev"><span class="ix-ev-tag">问题</span>${md(m.text)}${i ? `<button type="button" class="hx-link" data-ix="detail" data-id="${i.id}">#${i.id} ${hxEsc(IX_STATE[i.status] || '')}</button>` : ''}</div>`;
  }
  function patch(list) {
    for (const i of list) {
      fresh(i);
      document.querySelectorAll(`[data-ix-card="${i.id}"]:not([data-bare])`).forEach(el => {
        const t = document.createElement('div'); t.innerHTML = card(i, {full: el.dataset.full === '1'}); el.replaceWith(t.firstElementChild);
      });
    }
    paintImages();
  }

  /* ---------- 提问题 ---------- */
  function targetOptions(o, sel) {
    const mine = me().id, cur = sel || '';
    const people = o.members.filter(m => m.id !== mine).map(m => `<option value="m${m.id}" ${cur === 'm' + m.id ? 'selected' : ''}>${hxEsc(m.name)}</option>`).join('');
    const agents = o.members.map(m => `<option value="a${m.id}" ${cur === 'a' + m.id ? 'selected' : ''}>${m.id === mine ? '我的 Agent' : hxEsc(m.name) + ' 的 Agent'}${m.agent_online ? '' : '（离线）'}</option>`).join('');
    return `<option value="">请选择</option>${people ? `<optgroup label="成员">${people}</optgroup>` : ''}<optgroup label="成员的 Agent">${agents}</optgroup>`;
  }
  function scopeInput(o, kind) {
    if (kind === 'task') return `<select name="task_id" required><option value="">选择 Agent 任务</option>${o.tasks.map(t => `<option value="${t.id}">#${t.id} ${hxEsc(t.title)}</option>`).join('')}</select>`;
    if (kind === 'human') return `<select name="task_id" required><option value="">选择人员任务</option>${o.human_tasks.map(t => `<option value="${t.id}">#${t.id} ${hxEsc(t.title)}</option>`).join('')}</select>`;
    if (kind === 'project') return `<input name="scope" maxlength="120" value="${hxEsc(o.project)}">`;
    if (kind === 'doc') return `<input name="scope" maxlength="120" list="ix-docs" placeholder="例如：路演 PPT 第 3 页、商业计划书 财务部分"><datalist id="ix-docs">${o.docs.map(n => `<option value="${hxEsc(n)}">`).join('')}</datalist>`;
    if (kind === 'other') return `<input name="scope" maxlength="120" placeholder="写明问题涉及的对象">`;
    return '<input disabled placeholder="可选：项目、任务、PPT、计划书等">';
  }
  async function ask(pre = {}) {
    let o;
    try { o = await options(true); } catch (e) { return io.toast(e.message, 'bad'); }
    const sel = pre.to ? (pre.to_agent ? 'a' : 'm') + pre.to : '';
    const d = modal('提问题', `<form class="hx-form ix-form">
      <p class="hx-muted">一个问题提一次，多个问题请分开提，方便各自跟进到解决。当前项目：${hxEsc(o.project || '默认项目')}</p>
      ${pre.source_msg ? `<p class="ix-quote">来自对话消息${pre.source_name ? '（' + hxEsc(pre.source_name) + '）' : ''}</p>` : ''}
      <label class="hx-lb">向谁提（必选）<select name="to" required>${targetOptions(o, sel)}</select></label>
      <p class="hx-muted" data-hint></p>
      <div class="hx-row"><label class="hx-lb">问题范围（可选）<select name="scope_kind">${Object.entries(IX_SCOPE).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label><label class="hx-lb" data-scope>&nbsp;${scopeInput(o, '')}</label></div>
      <label class="hx-lb">问题描述（必填）<textarea name="body" rows="5" required maxlength="4000" placeholder="遇到了什么、期望什么、在哪里能复现。可直接粘贴截图">${hxEsc(pre.body || '')}</textarea></label>
      <div class="hx-lb">截图或附件（可选，最多 6 个）${hxFilePick('files', '选择截图或附件，可拖放到这里，也可在描述框直接粘贴截图')}</div>
      <div class="ix-pending" data-files></div>
      <p class="hx-muted ix-warn" data-multi hidden></p>
      <div class="hx-actions"><button class="${BTN}" type="submit">提交问题</button></div><p class="hx-bad" data-err></p></form>`);
    const form = d.querySelector('form'), files = [], err = form.querySelector('[data-err]');
    let warned = false;
    const showFiles = () => { form.querySelector('[data-files]').innerHTML = files.map((f, n) => `<span class="ix-chip">${hxEsc(f.name)}<small>${hxSize(f.size)}</small><button type="button" data-drop="${n}" aria-label="移除 ${hxEsc(f.name)}">×</button></span>`).join(''); };
    const addFiles = list => { for (const f of list) { if (files.length >= 6) { err.textContent = '最多附 6 个文件'; break; } files.push(f); } showFiles(); };
    const hint = () => {
      const v = form.to.value, m = o.members.find(x => 'a' + x.id === v);
      form.querySelector('[data-hint]').textContent = !m ? '' : m.agent_online ? 'Agent 会先按工作记录处理：能答复的直接答复，需要动手的由本地 Agent 完成，处理不了的转给本人。'
        : 'Agent 当前离线：能按记录答复的会直接答复，其余转给本人处理。';
    };
    form.to.onchange = hint; hint();
    form.scope_kind.onchange = () => { form.querySelector('[data-scope]').innerHTML = '&nbsp;' + scopeInput(o, form.scope_kind.value); };
    /* 统一样式的选择按钮（human_views.js）；选中或拖放的文件进入下方列表，可逐个移除 */
    const pick = form.querySelector('.hx-filepick'), input = pick.querySelector('input');
    input.accept = 'image/*,.pdf,.txt,.md,.log,.csv,.json,.pptx,.docx,.xlsx';
    input.onchange = () => { addFiles(input.files); input.value = ''; };
    pick.addEventListener('dragover', e => { e.preventDefault(); pick.classList.add('drag'); });
    pick.addEventListener('dragleave', () => pick.classList.remove('drag'));
    pick.addEventListener('drop', e => { if (!e.dataTransfer?.files.length) return; e.preventDefault(); e.stopPropagation(); pick.classList.remove('drag'); addFiles(e.dataTransfer.files); });
    form.body.addEventListener('paste', e => { const pics = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith('image/')); if (pics.length) { e.preventDefault(); addFiles(pics.map((f, n) => new File([f], f.name && f.name !== 'image.png' ? f.name : `截图-${new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')}${n ? '-' + n : ''}.png`, {type: f.type}))); } });
    form.body.oninput = () => { warned = false; form.querySelector('[data-multi]').hidden = true; };
    form.querySelector('[data-files]').onclick = e => { const b = e.target.closest('[data-drop]'); if (b) { files.splice(+b.dataset.drop, 1); showFiles(); } };
    form.onsubmit = async e => {
      e.preventDefault(); err.textContent = '';
      const f = form.elements, to = f.to.value, body = f.body.value.trim();
      if (!to) return err.textContent = '请选择向谁提问题';
      if (!body) return err.textContent = '请填写问题描述';
      const n = ixMulti(body);
      if (n >= 2 && !warned) { warned = true; const w = form.querySelector('[data-multi]'); w.hidden = false; w.textContent = `描述里像是有 ${n} 个问题，建议分开提，便于分别跟进。确认是一个问题，再点一次“提交问题”。`; return; }
      const btn = form.querySelector('[type=submit]'); btn.disabled = true;
      try {
        let assets = [];
        if (files.length) { btn.textContent = '上传附件…'; assets = (await io.upload(files, {folder: '问题截图', scope: 'project', note: '问题附件'})).map(a => a.id); }
        btn.textContent = '提交中…';
        const req = {to: +to.slice(1), to_agent: to[0] === 'a', body, scope_kind: f.scope_kind.value, assets, source_msg: pre.source_msg || null};
        if (f.task_id) req.task_id = +f.task_id.value; if (f.scope && !f.scope.disabled) req.scope = f.scope.value;
        const r = await io.post('/api/issues', req);
        dlg().close(); io.toast(r.duplicate ? `相同的问题刚刚已提过（#${r.issue.id}）` : `已向 ${r.issue.assignee_label} 提问题 #${r.issue.id}`, 'ok');
        fresh(r.issue); io.changed(); tick();
      } catch (ex) { err.textContent = ex.message; }
      finally { btn.disabled = false; btn.textContent = '提交问题'; }
    };
    form.body.focus();
  }
  function fromMessage(id) {
    const m = io.message(id); if (!m) return;
    const mine = m.member_id === me().id && m.kind !== 'agent';
    const pre = {body: m.text || '', source_msg: m.id, source_name: m.kind === 'ai' ? '云端AI' : m.kind === 'agent' || m.as_agent ? `${m.member} 的 Agent` : m.member};
    if (!mine && m.member_id && m.kind !== 'ai') Object.assign(pre, {to: m.member_id, to_agent: m.kind === 'agent' || !!m.as_agent});
    if (m.kind === 'ask_agent' && mine && m.target) Object.assign(pre, {to: m.target, to_agent: true});
    ask(pre);
  }

  /* ---------- 处理 ---------- */
  async function act(op, id, back) {
    const i = S.cache.get(id) || (await io.get('/api/issues/' + id)).issue;
    const form = (title, label, required, extra = '') => {
      const d = modal(title, `<form class="hx-form"><div class="ix-mini">${card(i, {full: true, bare: true})}</div>${extra}
        <label class="hx-lb">${label}<textarea name="note" rows="4" maxlength="2000" ${required ? 'required' : ''}></textarea></label>
        <div class="hx-actions"><button class="${BTN}" type="submit">${hxEsc(title)}</button>${back ? `<button class="${GHOST}" type="button" data-back>返回</button>` : ''}</div><p class="hx-bad" data-err></p></form>`);
      paintImages(d);
      const f = d.querySelector('form'); d.querySelector('[data-back]')?.addEventListener('click', back); f.note.focus();
      return f;
    };
    const run = async (f, body) => {
      const btn = f.querySelector('[type=submit]'); btn.disabled = true;
      try { const r = await io.post(`/api/issues/${id}/${op}`, body); fresh(r.issue); patch([r.issue]); io.toast(`问题 #${id}：${IX_STATE[r.issue.status] || '已更新'}`, 'ok'); io.changed(); tick(); back ? back() : dlg().close(); }
      catch (ex) { f.querySelector('[data-err]').textContent = ex.message; } finally { btn.disabled = false; }
    };
    if (op === 'resolve') { const f = form('标记已解决', '处理说明（必填）：做了什么、结果在哪里，会反馈给提问方', true); f.onsubmit = e => { e.preventDefault(); run(f, {note: f.note.value}); }; }
    else if (op === 'reopen') { const f = form('退回未解决', '退回原因（必填）：哪里还没解决', true); f.onsubmit = e => { e.preventDefault(); run(f, {note: f.note.value}); }; }
    else if (op === 'close') { const f = form('确认关闭', '备注（可选）', false); f.onsubmit = e => { e.preventDefault(); run(f, {note: f.note.value}); }; }
    else if (op === 'withdraw') { const f = form('撤回问题', '撤回原因（可选）', false); f.onsubmit = e => { e.preventDefault(); run(f, {note: f.note.value}); }; }
    else if (op === 'forward') {
      const o = await options();
      const opts = o.members.map(m => [`m${m.id}`, m.name]).concat(o.members.map(m => [`a${m.id}`, `${m.name} 的 Agent${m.agent_online ? '' : '（离线）'}`]))
        .filter(([v]) => v !== (i.assignee_agent ? 'a' : 'm') + i.assignee && v !== (i.asker_agent ? 'a' : 'm') + i.asker);
      const f = form('转交', '转交说明（可选）：为什么转给对方', false, `<label class="hx-lb">转给<select name="to" required>${opts.map(([v, n]) => `<option value="${v}">${hxEsc(n)}</option>`).join('')}</select></label>`);
      if (i.assignee_agent) f.to.value = 'm' + i.assignee;
      f.onsubmit = e => { e.preventDefault(); run(f, {to: +f.to.value.slice(1), to_agent: f.to.value[0] === 'a', note: f.note.value}); };
    }
  }

  /* ---------- 列表与详情 ---------- */
  async function list(box) {
    if (box) { S.box = box; localStorage.setItem('tm_ix_box', box); }
    let r;
    try { [r] = await Promise.all([io.get('/api/issues?' + new URLSearchParams({box: S.box, q: S.q})), options()]); } catch (e) { return io.toast(e.message, 'bad'); }
    r.issues.forEach(fresh); S.counts = r.counts; io.badge(r.counts);
    const n = {in: r.counts.inbox, out: r.counts.confirm, open: r.counts.open};
    const d = modal('问题', `<div class="hx-head ix-head"><div class="hx-filters">${Object.entries(IX_BOX).map(([k, v]) => `<button type="button" class="hx-chip ${S.box === k ? 'on' : ''}" data-ix-box="${k}">${v}${n[k] ? ` <b>${n[k]}</b>` : ''}</button>`).join('')}</div>
      <input class="ix-search" type="search" placeholder="搜索标题、描述或范围" value="${hxEsc(S.q)}" aria-label="搜索问题"><button type="button" class="${BTN}" data-ix="ask">提问题</button></div>
      <p class="hx-muted">${S.box === 'in' ? '提给你和你的 Agent 的问题' : S.box === 'out' ? `你和你的 Agent 提出的问题${r.counts.confirm ? `，${r.counts.confirm} 个已解决待你确认` : ''}` : S.box === 'open' ? '当前项目里所有还没解决的问题' : '当前项目的全部问题'}</p>
      <div class="ix-list">${r.issues.map(i => card(i)).join('') || '<div class="hx-empty">没有符合条件的问题</div>'}</div>`, true);
    S.listOpen = true;
    d.querySelectorAll('[data-ix-box]').forEach(b => b.onclick = () => list(b.dataset.ixBox));
    const q = d.querySelector('.ix-search'); let t = 0;
    q.oninput = () => { clearTimeout(t); t = setTimeout(() => { S.q = q.value.trim(); list().then(() => { const n = dlg().querySelector('.ix-search'); n?.focus(); n?.setSelectionRange(n.value.length, n.value.length); }); }, 350); };
    paintImages(d);
  }
  async function detail(id, back) {
    let r;
    try { r = await io.get('/api/issues/' + id); } catch (e) { return io.toast(e.message, 'bad'); }
    fresh(r.issue);
    const log = r.log.map(e => `<li class="ix-log k-${hxEsc(e.kind)}"><time>${hxTime(e.ts)}</time><b>${hxEsc(e.actor_label)}</b><span>${hxEsc(e.label)}${e.to_label ? ' → ' + hxEsc(e.to_label) : ''}</span>${e.note ? `<div class="ix-note">${md(e.note)}</div>` : ''}</li>`).join('');
    const src = r.source ? `<blockquote class="ix-quote">来自 ${hxEsc(r.source.kind === 'ai' ? '云端AI' : r.source.kind === 'agent' ? r.source.member + ' 的 Agent' : r.source.member || '成员')} ${hxTime(r.source.ts)} 的消息：${md(r.source.text.slice(0, 600))}</blockquote>` : '';
    const audit = r.audit.map(e => `<div class="hx-audit-row"><time>${hxTime(e.ts)}</time><b>${hxEsc(IX_AUDIT[e.kind] || e.kind)}</b><span>${hxEsc(e.actor_name)}${e.detail.agent ? ' 的 Agent' : ''}</span><small title="${hxEsc(e.hash)}">${hxEsc(e.hash.slice(0, 10))}</small></div>`).join('');
    const toTask = io.newTask ? `<div class="hx-actions"><button class="${GHOST}" type="button" data-ix="to-task" data-id="${id}" title="需要负责人提交成果并经审核时使用">创建需验收的任务</button></div>` : '';
    const d = modal(`问题 #${id}`, `${card(r.issue, {full: true})}${src}${toTask}
      <h3>处理记录</h3><ol class="ix-timeline">${log}</ol>
      ${r.issue.can?.comment ? `<form class="hx-form ix-comment"><label class="hx-lb">补充说明<textarea name="note" rows="2" maxlength="2000" placeholder="补充信息、追问或进展，会通知对方"></textarea></label><div class="hx-actions"><button class="${GHOST}" type="submit">发送补充</button>${r.issue.can?.withdraw ? `<button class="${GHOST}" type="button" data-ix="withdraw" data-id="${id}">撤回问题</button>` : ''}${back ? `<button class="${GHOST}" type="button" data-back>返回列表</button>` : ''}</div><p class="hx-bad" data-err></p></form>` : ''}
      <details class="hx-audit"><summary>审计记录（${r.audit.length}）</summary><div class="hx-audit-list">${audit || '<p class="hx-muted">暂无</p>'}</div></details>`, true);
    d.querySelector('[data-back]')?.addEventListener('click', back);
    d.querySelector('[data-ix="to-task"]')?.addEventListener('click', e => {
      e.stopPropagation();
      d.close();
      io.newTask({title: r.issue.title, detail: r.issue.body || '', source: `问题 #${id}`, quote: (r.issue.body || r.issue.title || '').slice(0, 600)});
    });
    const f = d.querySelector('.ix-comment');
    if (f) f.onsubmit = async e => {
      e.preventDefault(); const b = f.querySelector('[type=submit]'); b.disabled = true;
      try { await io.post(`/api/issues/${id}/comment`, {note: f.note.value}); io.changed(); detail(id, back); } catch (ex) { f.querySelector('[data-err]').textContent = ex.message; } finally { b.disabled = false; }
    };
    paintImages(d);
  }

  /* ---------- 事件与轮询 ---------- */
  async function onClick(e) {
    const el = e.target.closest?.('[data-ix]'); if (!el) return;
    e.preventDefault();
    const op = el.dataset.ix, id = +el.dataset.id, inList = S.listOpen && el.closest('dialog');
    const back = inList ? () => list() : el.closest('dialog') && op !== 'detail' ? () => detail(id) : null;
    try {
      if (op === 'ask') return ask();
      if (op === 'list') return list(el.dataset.box);
      if (op === 'from-msg') return fromMessage(id);
      if (op === 'detail') return detail(id, inList ? () => list() : null);
      if (op === 'image') { const w = modal('截图', `<img class="ix-full" alt="" data-ix-img="${id}">`, true); return paintImages(w); }
      if (op === 'file') return io.download({id, name: el.dataset.name});
      return act(op, id, back);
    } catch (ex) { io.toast(ex.message, 'bad'); }
  }
  document.addEventListener('click', onClick);
  async function tick() {
    if (!S.alive || !me().id) return;
    try {
      if (!S.since) { const c = (await io.get('/api/issues/summary')).counts; S.since = c.latest || 1; S.counts = c; io.badge(c); return; }
      const r = await io.get('/api/issues?since=' + S.since);
      const c = r.counts, prev = S.counts;
      if (prev && c.inbox > prev.inbox) io.toast(`你收到了 ${c.inbox - prev.inbox} 个新问题`, 'ok');
      if (prev && c.confirm > prev.confirm) io.toast('你提的问题有了处理结果，请确认或退回', 'ok');
      S.counts = c; io.badge(c);
      if (r.issues.length) {
        S.since = Math.max(S.since, ...r.issues.map(i => i.updated || 0));
        patch(r.issues);
      }
    } catch (e) { /* 轮询失败静默，下次重试 */ }
  }
  function reset() { S.counts = null; S.since = 0; S.cache.clear(); S.opts = null; images.clear(); }
  return {card, evLine, ask, list, detail, tick, reset, patch, paintImages, fromMessage, stop() { S.alive = false; document.removeEventListener('click', onClick); }};
}
