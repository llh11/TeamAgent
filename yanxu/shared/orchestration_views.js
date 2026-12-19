/* 任务编排：网页与本地 Studio 共用。Agent 任务与人员任务放在同一张依赖图里，按批次展示可并行、按前提约定先行、串行等待与进行中；
   标出关键路径和串行链，管理前提约定（提出、确认、拒绝、撤回、修订）。
   io.get(path) / io.post(path, body) 使用 hub 接口路径，失败抛出 Error；io.toast(msg, kind)；io.isOpen()；io.changed?.()。动态文本一律经过 oxEsc()。 */
const oxEsc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const OX_MODE = {parallel: '可并行', contract: '按约定先行', serial: '串行等待', running: '进行中', done: '已完成'};
const OX_STATE = {proposed: '待确认', agreed: '已生效', fulfilled: '已兑现', rejected: '已拒绝', withdrawn: '已撤回'};
const oxMin = m => m == null ? '—' : m >= 90 ? (m / 60).toFixed(1) + ' 小时' : Math.round(m) + ' 分钟';
const oxTime = ts => ts ? new Date(ts * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false}) : '';

function installOrchViews(root, io) {
  const S = {data: null, me: null, admin: false, sig: '', alive: true};
  let dialog = document.querySelector('dialog.ox-dialog');
  if (!dialog) { dialog = document.createElement('dialog'); dialog.className = 'hx-dialog ox-dialog'; document.body.appendChild(dialog); dialog.addEventListener('close', () => { dialog.innerHTML = ''; }); }
  const node = k => S.data?.nodes.find(n => n.key === k);
  const label = k => { const n = node(k); return n ? (n.kind === 'agent' ? '#' + n.id + ' ' : '人员·') + n.title : k; };
  const chip = n => `<button type="button" data-task-detail="${n.kind}:${n.id}" class="ox-chip m-${oxEsc(n.mode)}${n.critical || n.on_path ? ' crit' : ''}" title="${oxEsc(OX_MODE[n.mode] || n.mode)} · ${oxEsc(n.assignee_name)} · 约 ${oxMin(n.dur)}${n.slack != null ? ' · 富余 ' + oxMin(n.slack) : ''}${n.blocked_by.length ? ' · 等待 ' + n.blocked_by.map(label).join('、') : ''}${n.unlocked_by.length ? ' · 按约定先行 ' + n.unlocked_by.map(label).join('、') : ''}">
    <i class="ox-k">${n.kind === 'agent' ? 'AI' : '人'}</i><b>${n.kind === 'agent' ? '#' + n.id : ''} ${oxEsc(n.title.slice(0, 26))}</b><small>${oxEsc(n.assignee_name)} · ${oxEsc(n.recommended_strategy === 'single_executor' && n.mode === 'parallel' ? '单执行者' : OX_MODE[n.mode] || n.mode)}${n.critical || n.on_path ? ' · 关键' : ''}</small>${n.dispatch_rationale ? `<small>${oxEsc(n.dispatch_rationale)}</small>` : ''}</button>`;
  function canDecide(c) { const up = node(c.upstream); return S.admin || (up && up.assignee === S.me); }
  function contractRow(c) {
    const live = ['proposed', 'agreed'].includes(c.state);
    const acts = [
      live && c.state === 'proposed' && canDecide(c) ? `<button class="btn button primary" data-ox="agree" data-id="${c.id}">确认</button>` : '',
      live && canDecide(c) ? `<button class="btn button ghost" data-ox="reject" data-id="${c.id}">拒绝</button>` : '',
      live && (S.admin || c.created_by === S.me) ? `<button class="btn button ghost" data-ox="withdraw" data-id="${c.id}">撤回</button>` : '',
      live ? `<button class="btn button ghost" data-ox="amend" data-id="${c.id}">修订</button>` : ''].join('');
    return `<article class="ox-contract st-${oxEsc(c.state)}"><div class="ox-line"><b>${oxEsc(c.title)}</b><span class="ox-state st-${oxEsc(c.state)}">${oxEsc(c.state_label)}${c.by_default ? ' · 默认生效' : ''}</span></div>
      <div class="ox-meta"><span>上游 ${oxEsc(label(c.upstream))}</span><span>v${c.version}</span><span>${oxEsc(c.creator)}提出</span>${c.state === 'proposed' && c.default_ts && !c.effective ? `<span>${oxTime(c.default_ts)} 起默认生效</span>` : ''}${c.consumers?.length ? `<span>下游 ${c.consumers.map(label).map(oxEsc).join('、')}</span>` : ''}</div>
      <p class="ox-body">${oxEsc(c.body)}</p>${c.assumptions?.length ? `<ul class="ox-assume">${c.assumptions.map(a => `<li>${oxEsc(a)}</li>`).join('')}</ul>` : ''}${c.note ? `<p class="ox-meta">备注：${oxEsc(c.note)}</p>` : ''}
      ${acts ? `<div class="ox-actions">${acts}</div>` : ''}</article>`;
  }
  function render() {
    const d = S.data; if (!d || !root) return;
    const c = d.counts, live = d.contracts.filter(x => ['proposed', 'agreed'].includes(x.state)), old = d.contracts.filter(x => !['proposed', 'agreed'].includes(x.state));
    const waves = d.waves.map(w => `<section class="ox-wave"><h4>第 ${w.wave} 批 <small>${w.keys.length} 项</small></h4><div class="ox-chips">${w.keys.map(node).filter(Boolean).map(chip).join('')}</div></section>`).join('');
    root.innerHTML = `<div class="ox-head"><div class="ox-stats">
        <span class="m-parallel"><b>${d.parallel_eligible_count ?? c.parallel}</b>符合并行条件</span><span class="m-contract"><b>${c.contract}</b>按约定先行</span><span class="m-serial"><b>${c.serial}</b>串行等待</span><span class="m-running"><b>${c.running}</b>进行中</span>
        <span class="ox-path"><b>${oxMin(d.makespan)}</b>关键路径${d.gain > 0 ? `<small>全串行需 ${oxMin(d.makespan_serial)}，约定已省 ${oxMin(d.gain)}</small>` : ''}</span></div>
        <span class="ox-grow"></span><button class="btn button ghost" data-ox="new">写前提约定</button></div>
      <p class="ox-note">批次按依赖排列。默认按单执行者分派，同批内满足并行条件的任务可同时分派。按约定先行的任务须在上游完成后复核。</p>
      ${d.suggestions.length ? `<section class="ox-sugs"><h3>编排建议</h3>${d.suggestions.map((s, i) => `<div class="ox-sug lv-${oxEsc(s.level)}"><span>${oxEsc(s.text)}</span>${s.kind === 'contract' ? `<button class="btn button ghost" data-ox="suggest" data-i="${i}">为上游写约定</button>` : s.kind === 'confirm' && s.contract ? `<button class="btn button ghost" data-ox="focus" data-id="${s.contract}">查看</button>` : ''}</div>`).join('')}</section>` : ''}
      <section class="ox-waves"><h3>执行批次</h3>${waves || '<p class="ox-note">没有未完成的任务。</p>'}</section>
      ${d.chains.length ? `<section><h3>串行链</h3>${d.chains.map(ch => `<div class="ox-chain"><span>${ch.keys.map(label).map(oxEsc).join(' → ')}</span><small>${ch.length} 项 · 约 ${oxMin(ch.minutes)} · 交接 ${ch.handoffs} 次 · ${ch.members.map(oxEsc).join('、')}</small></div>`).join('')}</section>` : ''}
      <section class="ox-contracts"><h3>前提约定 <small>${live.length} 份生效或待确认</small></h3>${live.map(contractRow).join('') || '<p class="ox-note">还没有前提约定。为被依赖的任务写下接口、文件、字段或数据格式，下游即可先行开工。</p>'}
      ${old.length ? `<details><summary>已兑现、拒绝或撤回的约定 ${old.length}</summary>${old.slice(0, 40).map(contractRow).join('')}</details>` : ''}</section>`;
  }
  function editor(preset) {
    const ups = (S.data?.nodes || []).filter(n => n.mode !== 'done');
    const sel = preset?.upstream || (preset?.target ? (preset.target.kind === 'agent' ? 'a' : 'h') + preset.target.id : '');
    dialog.innerHTML = `<div class="hx-dh"><h2>${preset?.id ? '修订前提约定' : '写前提约定'}</h2><button class="btn button ghost" type="button" data-close>关闭</button></div>
      <form class="hx-form"><p class="hx-muted">写下下游可以直接依赖的内容：接口路径与字段、文件与函数签名、数据格式、默认方案。上游负责人本人或管理员提出的约定立即生效；其他人提出的需要上游负责人确认，到默认生效时间无人拒绝即自动生效。</p>
      <label class="hx-lb">上游任务<select name="up" required>${ups.map(n => `<option value="${n.key}" ${n.key === sel ? 'selected' : ''}>${oxEsc(label(n.key))} · ${oxEsc(n.assignee_name)}</option>`).join('')}</select></label>
      <label class="hx-lb">标题（可选）<input name="title" maxlength="120" value="${oxEsc(preset?.title || '')}"></label>
      <label class="hx-lb">约定内容<textarea name="body" rows="5" required minlength="10" maxlength="4000" placeholder="例如：GET /api/items 返回 [{id:int,name:str}]；下游先用 mock/items.json">${oxEsc(preset?.body || '')}</textarea></label>
      <label class="hx-lb">假设（每行一条，可选）<textarea name="assume" rows="3">${oxEsc((preset?.assumptions || []).join('\n'))}</textarea></label>
      <label class="hx-lb">无人确认时多久后默认生效（小时，0 表示必须确认）<input name="hours" type="number" min="0" max="72" step="0.5" placeholder="Agent 任务 0.5，人员任务 4"></label>
      <div class="hx-actions"><button class="btn button primary">${preset?.id ? '发布新版本' : '发布约定'}</button></div><p class="hx-bad" data-err></p></form>`;
    dialog.querySelector('[data-close]').onclick = () => dialog.close();
    const form = dialog.querySelector('form');
    form.onsubmit = async e => {
      e.preventDefault(); const f = form.elements, k = f.up.value;
      try {
        const r = await io.post('/api/contracts', {kind: k[0] === 'a' ? 'agent' : 'human', task_id: +k.slice(1), title: f.title.value, body: f.body.value,
          assumptions: f.assume.value.split('\n').map(x => x.trim()).filter(Boolean), ...(f.hours.value !== '' ? {default_hours: +f.hours.value} : {})});
        dialog.close(); io.toast(r.contract.effective ? '约定已生效，下游可按约定先行开工' : '约定已提出，等待上游负责人确认', 'ok'); await load(true); io.changed?.();
      } catch (x) { form.querySelector('[data-err]').textContent = x.message; }
    };
    if (!dialog.open) dialog.showModal();
  }
  root?.addEventListener('click', async e => {
    const b = e.target.closest('[data-ox]'); if (!b) return;
    const id = +b.dataset.id, c = S.data?.contracts.find(x => x.id === id);
    try {
      if (b.dataset.ox === 'new') return editor();
      if (b.dataset.ox === 'suggest') return editor(S.data.suggestions[+b.dataset.i]);
      if (b.dataset.ox === 'amend') return editor(c);
      if (b.dataset.ox === 'focus') return root.querySelector(`[data-ox="agree"][data-id="${id}"]`)?.closest('.ox-contract')?.scrollIntoView({block: 'center'});
      let note = '';
      if (b.dataset.ox === 'reject') { note = prompt('拒绝原因（会告诉提出人，便于修订）') || ''; if (!note.trim()) return; }
      if (b.dataset.ox === 'withdraw' && !confirm('撤回这份约定？已按约定开工的任务继续执行。')) return;
      b.disabled = true;
      await io.post(`/api/contracts/${id}/${b.dataset.ox}`, {note});
      io.toast({agree: '已确认，下游可按约定先行', reject: '已拒绝', withdraw: '已撤回'}[b.dataset.ox], 'ok'); await load(true); io.changed?.();
    } catch (x) { io.toast(x.message, 'bad'); b.disabled = false; }
  });
  let pendingLoad;
  async function fetchOrchestration(force) {
    if (!root) return;
    let r;
    try { r = await io.get('/api/orchestration'); } catch (e) { if (force) root.innerHTML = `<p class="hx-bad">${oxEsc(e.message || '暂时无法读取任务编排')}</p>`; return; }
    S.me = r.me; S.admin = r.admin;
    const sig = JSON.stringify([r.orchestration.nodes, r.orchestration.contracts, r.orchestration.suggestions]);
    S.data = r.orchestration;
    if (force || sig !== S.sig) { S.sig = sig; if (!root.contains(document.activeElement)) render(); }
  }
  function load(force) {
    if (!pendingLoad) pendingLoad = fetchOrchestration(force).finally(() => { pendingLoad = null; });
    return pendingLoad;
  }
  async function open(id) {
    await load(true);
    const button = root.querySelector(`[data-ox="agree"][data-id="${id}"]`);
    if (!button) throw Error('该约定已处理或你已没有确认权限');
    button.closest('.ox-contract').scrollIntoView({block: 'center'});
    button.focus({preventScroll: true});
  }
  return {roots: [root], open, load, tick() { if (S.alive && io.isOpen()) load(false); }, stop() { S.alive = false; }, edit: editor};
}
