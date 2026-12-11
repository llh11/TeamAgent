/* 人员协同与团队资料库：网页与本地 Studio 共用的渲染与交互。
   AI 下发并按技能分配人员任务；提交须逐条自检并满足附件要求；AI 预审仅供参考，由审核人终审。
   网络、上传下载、提示与分页状态由各端通过 io 注入：
   io.get(path) / io.post(path, body) 使用 hub 接口路径，失败时抛出 Error；
   io.upload(files, fields) 返回资产数组；io.download(asset)；io.image(id) 返回可显示的图片地址；
   io.waitJob(id)；io.toast(msg, kind)；io.me() 返回 {id, role}；io.isOpen('humans'|'library')；io.badge(id, n)。
   动态文本一律经过 hxEsc()。 */
const hxEsc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const hxTime = ts => ts ? new Date(ts * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false}) : '—';
const hxSize = n => n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
const HX_SOURCE = {ai: '云端AI下发', agent: 'Agent 转交', manual: '手动创建', paper: '论文规划'};
const HX_VERDICT = {pass: '符合', fail: '不符合', unclear: '无法判断'};
const HX_DECISION = {approve: '通过', rework: '退回修改', reject: '驳回'};
const HX_ASSET_STATE = {shared: '已共享', pending: '审核中', approved: '审核通过', superseded: '旧版本'};
const HX_SUB_STATE = {pending: '待审核', approved: '已通过', rework: '退回修改', rejected: '已驳回', superseded: '已由人工成果替换'};
const HX_AUDIT = {'task.create': '创建任务', 'task.plan': 'AI 下发', 'task.edit': '调整任务', 'task.start': '开始执行', 'task.submit': '提交成果', 'task.precheck': 'AI 预审', 'task.review': '审核结论',
  'task.agent': '交给 Agent 代办', 'task.agent_result': 'Agent 成果上传', 'task.agent_cancel': '取消 Agent 代办',
  'contract.propose': '提出前提约定', 'contract.amend': '修订前提约定', 'contract.agree': '确认前提约定', 'contract.reject': '拒绝前提约定', 'contract.withdraw': '撤回前提约定',
  'asset.upload': '上传文件', 'asset.edit': '修改文件', 'asset.delete': '删除文件', 'asset.distribute': '分发文件', 'asset.download': '下载文件', 'asset.ack': '确认签收',
  'issue.create': '提出问题', 'issue.resolve': '问题已解决', 'issue.reopen': '问题退回', 'issue.close': '问题关闭', 'issue.withdraw': '撤回问题', 'issue.forward': '问题转交', 'issue.comment': '问题补充', 'issue.triage': '问题分流'};
const HX_CLOSED = ['approved', 'rejected', 'cancelled'];
const HX_BTN = 'btn button primary', HX_GHOST = 'btn button ghost';
/* 自定义文件选择：按钮 + 已选文件名，支持拖放；原生输入框保留在按钮下方供键盘与读屏使用 */
const hxFilePick = (name, hint) => `<label class="hx-filepick" data-hint="${hxEsc(hint)}"><input type="file" name="${name}" multiple><span class="hx-file-btn"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 11V3M4.5 6.5 8 3l3.5 3.5M3 13h10" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>选择文件</span><span class="hx-file-names">${hxEsc(hint)}</span></label>`;
function hxPickUpdate(input) {
  const box = input.closest('.hx-filepick'), files = [...input.files], names = box.querySelector('.hx-file-names');
  box.classList.toggle('has', files.length > 0);
  names.textContent = files.length ? `已选 ${files.length} 个：` + files.slice(0, 3).map(f => `${f.name}（${hxSize(f.size)}）`).join('、') + (files.length > 3 ? ` 等` : '') : box.dataset.hint;
  names.title = files.map(f => f.name).join('、');
}
function hxPickInstall(root) {
  if (!root || root.__hxPick) return; root.__hxPick = true;
  root.addEventListener('change', e => { if (e.target.matches('.hx-filepick input')) hxPickUpdate(e.target); });
  root.addEventListener('dragover', e => { const b = e.target.closest?.('.hx-filepick'); if (b) { e.preventDefault(); b.classList.add('drag'); } });
  root.addEventListener('dragleave', e => e.target.closest?.('.hx-filepick')?.classList.remove('drag'));
  root.addEventListener('drop', e => { const b = e.target.closest?.('.hx-filepick'); if (!b || !e.dataTransfer?.files.length) return; e.preventDefault(); b.classList.remove('drag'); const input = b.querySelector('input'); input.files = e.dataTransfer.files; hxPickUpdate(input); });
}

async function hxOpenGates(io, modal, {paper, members, refresh}) {
  const path = '/api/human/gates';
  const data = await io.get(path + (paper ? '?paper_id=' + paper : ''));
  const formats = Object.entries(data.templates).map(([k, t]) => `<option value="${k}">${hxEsc(t.title)}</option>`).join('');
  const options = members.map(m => `<option value="${m.id}">${hxEsc(m.name)}</option>`).join('');
  const picks = (kind, label) => `<label class="hx-lb">${label}<select name="${kind}" multiple size="4">${data.candidates[kind].map(t => `<option value="${t.id}">#${t.id} ${hxEsc(t.title)}</option>`).join('')}</select></label>`;
  const tasks = ids => ids.map(id => '#' + id).join('、');
  const rows = data.gates.map(t => `<article class="hx-task"><div class="hx-line"><b>#${t.id} ${hxEsc(t.title)}</b><span class="hx-state">${hxEsc(t.status_label)}</span></div>
    <div class="hx-meta"><span>${hxEsc(t.scope_label)}</span><span>负责人 ${hxEsc(t.assignee_name)}</span>${t.blocks_agent.length ? `<span>Agent 任务 ${tasks(t.blocks_agent)}</span>` : ''}${t.blocks_human.length ? `<span>人员任务 ${tasks(t.blocks_human)}</span>` : ''}</div>
    ${t.open && data.can_create ? `<button type="button" class="${HX_GHOST}" data-gate-cancel="${t.id}">取消前置事项</button>` : ''}</article>`).join('');
  const dlg = modal('人工前置事项', `<div class="hx-form"><p class="hx-muted">在人提交并通过审核前，所选任务保持等待。已开工的任务继续执行。</p>
    ${rows || '<p class="hx-muted">还没有前置事项。</p>'}
    ${data.can_create && data.active ? `<details><summary>新建前置事项</summary><form class="hx-form">
      <label class="hx-lb">模板<select name="template"><option value="">自定义</option>${formats}</select></label>
      <label class="hx-lb">标题<input name="title" required maxlength="120"></label>
      <label class="hx-lb">验收标准（每行一条）<textarea name="criteria" required rows="4"></textarea></label>
      <div class="hx-row"><label class="hx-lb">负责人<select name="assignee"><option value="">自动分配</option>${options}</select></label>
      <label class="hx-lb">审核人<select name="reviewer"><option value="">自动分配</option>${options}</select></label></div>
      <div class="hx-row"><label class="hx-lb">最低附件数量<input name="need_files" type="number" min="0" max="10" value="0"></label>
      <label class="hx-lb">预计工时（分钟）<input name="est_min" type="number" min="0" max="10080" value="60"></label>
      <label class="hx-lb">截止时间<input name="due" type="datetime-local"></label></div>
      <label class="hx-lb">阻塞范围<select name="scope">${Object.entries(data.scopes).map(([k, title]) => `<option value="${k}">${hxEsc(title)}</option>`).join('')}</select></label>
      <div class="hx-row" data-gate-picks hidden>${picks('agent', 'Agent 任务')}${picks('human', '人员任务')}</div>
      <div class="hx-actions"><button type="submit" class="${HX_BTN}">创建前置事项</button></div></form></details>` : ''}
    <p class="hx-bad" data-err role="alert"></p></div>`, true);
  const err = dlg.querySelector('[data-err]');
  const apply = async (btn, action) => {
    btn.disabled = true;
    try { await action(); await refresh(); if (dlg.open) await hxOpenGates(io, modal, {paper, members, refresh}); }
    catch (e) { err.textContent = e.message; }
    finally { btn.disabled = false; }
  };
  for (const btn of dlg.querySelectorAll('[data-gate-cancel]')) btn.onclick = () => {
    if (confirm('取消后，等待这项确认的任务将被放行。继续取消？')) return apply(btn, () => io.post(`${path}/${btn.dataset.gateCancel}/cancel`, {}));
  };
  const form = dlg.querySelector('form');
  if (!form) return;
  const f = form.elements;
  f.template.onchange = () => {
    const t = data.templates[f.template.value];
    f.title.value = t?.title || ''; f.criteria.value = t?.criteria.join('\n') || '';
    f.need_files.value = t?.need_files ?? 0; f.est_min.value = t?.est_min ?? 60;
  };
  const updatePicks = () => { form.querySelector('[data-gate-picks]').hidden = f.scope.value !== 'some'; };
  f.scope.onchange = updatePicks; updatePicks();
  const selected = input => Array.from(input.selectedOptions, o => +o.value);
  form.onsubmit = e => {
    e.preventDefault();
    return apply(form.querySelector('[type=submit]'), () => io.post(path, { ...(paper ? {paper_id: paper} : {}),
      template: f.template.value, title: f.title.value, criteria: f.criteria.value, need_files: +f.need_files.value,
      est_min: +f.est_min.value, due_ts: f.due.value ? new Date(f.due.value).getTime() / 1000 : null,
      assignee: f.assignee.value || null, reviewer: f.reviewer.value || null, scope: f.scope.value,
      blocks: selected(f.agent), blocks_human: selected(f.human)}));
  };
}

function installHumanViews(hxRoot, libRoot, io) {
  const S = {data: null, sig: '', filter: localStorage.getItem('tm_hx_filter') || 'mine', lib: null, inbox: null, audit: null, auditOpen: false, auditAt: 0,
    libQuery: '', libFolder: '', libHistory: false, alive: true};
  let dialog = document.querySelector('dialog.hx-dialog:not(.px-dialog)');
  if (!dialog) { dialog = document.createElement('dialog'); dialog.className = 'hx-dialog'; document.body.appendChild(dialog); dialog.addEventListener('close', () => { if (!dialog.open) dialog.innerHTML = ''; }); }
  const me = () => io.me() || {};
  const editing = root => root?.contains(document.activeElement) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
  async function busy(btn, fn) { btn.disabled = true; try { return await fn(); } finally { btn.disabled = false; } }
  function modal(title, body, wide) {
    dialog.classList.toggle('wide', !!wide);
    dialog.innerHTML = `<div class="hx-dh"><h2>${hxEsc(title)}</h2><button class="${HX_GHOST}" type="button" data-hx-close>关闭</button></div>${body}`;
    dialog.querySelector('[data-hx-close]').onclick = () => dialog.close();
    if (!dialog.open) dialog.showModal();
    return dialog;
  }
  const fileChip = a => `<span class="hx-file"><button class="hx-link" type="button" data-hx-download="${a.id}" data-name="${hxEsc(a.name)}">${hxEsc(a.name)}</button><small>${hxSize(a.size)} · v${a.version} · SHA ${hxEsc(a.sha.slice(0, 10))}</small></span>`;
  const memberOptions = (sel, auto) => `${auto ? `<option value="">${hxEsc(auto)}</option>` : ''}${(S.data?.members || []).map(m => `<option value="${m.id}" ${m.id === sel ? 'selected' : ''}>${hxEsc(m.name)}${m.skills ? ' · ' + hxEsc(m.skills.slice(0, 24)) : ''} · 待办 ${m.open}</option>`).join('')}`;
  const auditRow = e => `<div class="hx-audit-row"><time>${hxTime(e.ts)}</time><b>${HX_AUDIT[e.kind] || hxEsc(e.kind)}</b><span>${hxEsc(e.actor_name)} · ${hxEsc(e.target)}</span><small title="${hxEsc(e.hash)}">${hxEsc(e.hash.slice(0, 10))}</small></div>`;
  async function onDownload(e) {
    const d = e.target.closest('[data-hx-download]'); if (!d) return; e.preventDefault();
    try { await io.download({id: +d.dataset.hxDownload, name: d.dataset.name}); } catch (err) { io.toast(err.message, 'bad'); }
  }

  /* ---------- 人员协同 ---------- */
  function visible(t) {
    if (S.filter === 'mine') return t.assignee === S.data.me && !HX_CLOSED.includes(t.status);
    if (S.filter === 'review') return t.can_review;
    if (S.filter === 'open') return !HX_CLOSED.includes(t.status);
    return true;
  }
  function aiLine(s) {
    const ai = s?.ai || {};
    if (ai.state === 'running') return '<span class="hx-ai">AI 预审进行中</span>';
    if (ai.state === 'done') { const bad = ai.items.filter(i => i.verdict !== 'pass').length; return `<span class="hx-ai ${ai.suggest === 'approve' ? 'good' : 'warn'}">AI 预审：${bad ? bad + ' 项需核对' : '各项符合'} · 仅供参考</span>`; }
    if (ai.state === 'failed') return '<span class="hx-ai warn">AI 预审失败，请人工核对</span>';
    return ai.state === 'off' ? '<span class="hx-ai">未配置模型，人工审核</span>' : '';
  }
  /* 两条并行的提交通道：人工上传，或交给负责人的 Agent 代办（完成后自动上传，可选自动提交审核）。人工成果优先，可替换待审的 Agent 成果。 */
  const agentPending = t => t.status === 'submitted' && t.latest?.origin === 'agent' && t.latest?.state === 'pending';
  const canSubmit = t => ['todo', 'doing', 'rework'].includes(t.status) || agentPending(t);
  function agentLine(t) {
    if (!t.agent_state) return '';
    const files = (t.agent_asset_rows || []).map(a => `<button class="hx-link" type="button" data-hx-download="${a.id}" data-name="${hxEsc(a.name)}">${hxEsc(a.name)}</button>`).join('、');
    const tail = t.agent_state === 'running' ? `（Agent 任务 #${t.agent_task}${t.agent_auto ? '，完成后自动提交审核' : '，完成后作为候选附件'}）；人工上传照常可用`
      : t.agent_state === 'done' ? (files ? '：' + files : '') : t.agent_note ? '：' + hxEsc(t.agent_note) : '';
    return `<div class="hx-meta hx-agent st-${hxEsc(t.agent_state)}"><span>${hxEsc(t.agent_state_label)}${tail}</span></div>`;
  }
  function card(t) {
    const mine = t.assignee === S.data.me, s = t.latest, closed = HX_CLOSED.includes(t.status);
    const gates = t.gate_wait || [], upstream = t.waiting_on || [];
    const waiting = gates.length || upstream.length;
    const manage = (mine || S.data.admin) && !closed && d_active();
    const adopt = mine && t.agent_state === 'done' && (t.agent_asset_rows || []).length && ['todo', 'doing', 'rework'].includes(t.status);
    const actions = [
      mine && d_active() && !waiting && ['todo', 'rework'].includes(t.status) ? `<button class="${HX_GHOST}" data-hx="start" data-id="${t.id}">开始执行</button>` : '',
      adopt && d_active() && !waiting ? `<button class="${HX_BTN}" data-hx="adopt" data-id="${t.id}">采用 Agent 成果提交</button>` : '',
      mine && d_active() && !waiting && canSubmit(t) ? `<button class="${adopt ? HX_GHOST : HX_BTN}" data-hx="submit" data-id="${t.id}">${agentPending(t) ? '人工提交（替换 Agent 成果）' : '人工提交成果'}</button>` : '',
      manage && !waiting && t.agent_state !== 'running' && ['todo', 'rework'].includes(t.status) ? `<button class="${HX_GHOST}" data-hx="web-ai" data-id="${t.id}">AI 在网页里完成</button>` : '',   /* 第 08 段 */
      manage && !t.human_only && !waiting && t.agent_state !== 'running' && ['todo', 'doing', 'rework'].includes(t.status) ? `<button class="${HX_GHOST}" data-hx="agent" data-id="${t.id}">${t.agent_state ? '重新交给 Agent' : '交给 Agent 执行'}</button>` : '',
      manage && t.agent_state === 'running' ? `<button class="${HX_GHOST}" data-hx="agent-cancel" data-id="${t.id}">取消 Agent 代办</button>` : '',
      t.can_review ? `<button class="${HX_BTN}" data-hx="review" data-id="${t.id}">审核成果</button>` : '',
      `<button class="${HX_GHOST}" data-hx="detail" data-id="${t.id}">详情与审计</button>`].join('');
    const due = t.due_ts ? `<span class="${t.due_ts < Date.now() / 1000 && !closed ? 'hx-bad' : ''}">截止 ${hxTime(t.due_ts)}</span>` : '';
    return `<article class="hx-task st-${hxEsc(t.status)}"><div class="hx-line"><b><span class="hx-muted">#${t.id}</span> ${hxEsc(t.title)}</b><span class="hx-state st-${hxEsc(t.status)}">${hxEsc(t.status_label)}</span></div>
      ${t.gate ? '<p class="hx-muted">前置事项 · 人工确认</p>' : ''}${gates.length ? `<p class="hx-muted">等待前置事项 ${gates.map(id => '#' + id).join('、')}</p>` : ''}
      ${upstream.length ? `<p class="hx-muted">等待上游任务：${upstream.map(item => `${item.kind === 'human' ? '人员任务' : 'Agent 任务'} #${hxEsc(item.id)}${item.status === 'cancelled' ? '（已取消）' : item.status === 'missing' ? '（找不到）' : ''}`).join('、')}</p>` : ''}
      <div class="hx-meta"><span>负责人 <b>${hxEsc(t.assignee_name)}</b></span><span>审核人 <b>${hxEsc(t.reviewer_name)}</b></span>${t.role ? `<span>${hxEsc(t.role)}</span>` : ''}${due}<span>${HX_SOURCE[t.source] || ''}${t.source_task ? ' · Agent 任务 #' + t.source_task : ''}</span>${t.rounds ? `<span>第 ${t.rounds} 轮提交</span>` : ''}</div>
      ${t.reason ? `<div class="hx-muted hx-reason">分配依据：${hxEsc(t.reason)}</div>` : ''}
      <details class="hx-crit"><summary>验收标准 ${t.criteria.length} 条${t.need_files ? ` · 至少 ${t.need_files} 个附件` : ''}${t.deliverable ? ' · ' + hxEsc(t.deliverable.slice(0, 40)) : ''}</summary><ol>${t.criteria.map(c => `<li>${hxEsc(c)}</li>`).join('')}</ol>${t.detail ? `<p class="hx-muted">${hxEsc(t.detail)}</p>` : ''}</details>
      ${s && t.status === 'submitted' ? `<div class="hx-meta">${hxTime(s.ts)} ${s.origin === 'agent' ? 'Agent 代办自动提交' : '提交'} · ${s.assets.length} 个附件 ${aiLine(s)}</div>` : ''}${s && t.status === 'rework' ? '<div class="hx-meta hx-bad">审核退回，请按详情中的审核意见修改后重新提交</div>' : ''}
      ${agentLine(t)}<div class="hx-actions">${actions}</div></article>`;
  }
  const d_active = () => S.data?.active !== false;
  function agent(t) {
    const dlg = modal('交给 Agent 执行 · #' + t.id + ' ' + t.title, `<form class="hx-form">
      <p class="hx-muted">由 ${hxEsc(t.assignee_name)} 的本地 Agent 按验收标准完成（PPT、Word、表格会用脚本生成文件；代码会实现并自测），完成后成果自动上传到资料库“成果/#${t.id}/Agent”。期间人工上传照常可用，两边互不影响；人工提交的成果优先，可以替换待审的 Agent 成果。</p>
      <label class="hx-lb">补充说明（可选）<textarea name="note" rows="3" maxlength="1500" placeholder="例如：PPT 12 页以内，沿用资料库里的品牌模板；Word 按公司公文格式"></textarea></label>
      <label class="hx-lb">成果目录（可选，代码任务可填项目目录，每行一个）<textarea name="owns" rows="2" placeholder="默认 deliver/h${t.id}/"></textarea></label>
      <label class="hx-check-line"><input type="checkbox" name="auto" checked> Agent 完成后自动提交并由独立审核 Agent 核验（人工上传仍可随时覆盖）</label>
      <div class="hx-actions"><button class="${HX_BTN}">交给 Agent</button></div><p class="hx-bad" data-err></p></form>`);
    const form = dlg.querySelector('form');
    form.onsubmit = async e => {
      e.preventDefault();
      await busy(form.querySelector('button'), async () => {
        try {
          const owns = form.elements.owns.value.split('\n').map(x => x.trim()).filter(Boolean);
          const auto = form.elements.auto.checked;
          const r = await io.post(`/api/human/tasks/${t.id}/agent`, {note: form.elements.note.value, auto_submit: auto, independent_review: auto, ...(owns.length ? {owns} : {})});
          dialog.close(); io.toast(`已交给 Agent（任务 #${r.agent_task}），人工上传仍可随时提交`, 'ok'); await loadHumans(true);
        } catch (x) { form.querySelector('[data-err]').textContent = x.message; }
      });
    };
  }
  function render() {
    const d = S.data; if (!d || !hxRoot) return;
    const open = d.tasks.filter(t => !HX_CLOSED.includes(t.status)).length;
    const chips = [['mine', `我的任务 ${d.counts.mine}`], ['review', `待我审核 ${d.counts.review}`], ['open', `进行中 ${open}`], ['all', `全部 ${d.tasks.length}`]];
    const chain = S.audit?.chain;
    hxRoot.innerHTML = `<div class="hx-head"><div class="hx-filters" role="group" aria-label="筛选人员任务">${chips.map(([k, v]) => `<button type="button" class="hx-chip ${S.filter === k ? 'on' : ''}" data-hx-filter="${k}" aria-pressed="${S.filter === k}">${v}</button>`).join('')}</div><span class="hx-grow"></span>
      ${d.admin ? `<button class="${HX_BTN}" data-hx="plan" ${d.active ? '' : 'disabled'} title="把一个目标交给 AI 拆成人员任务和 Agent 代办">分派人员任务</button>` : ''}<button class="${HX_GHOST}" data-hx="gates">前置事项</button><button class="${HX_GHOST}" data-hx="create" ${d.active ? '' : 'disabled'}>${d.admin ? '新建任务' : '发起协助请求'}</button></div>
      <p class="hx-muted hx-note">需要由人完成的工作在这里下发、执行和审核。提交前须逐条自检并满足附件要求；AI 预审只作参考，结论以审核人为准，审核人不能审核自己的成果。${d.active ? '' : '<b class="hx-bad">当前项目已暂停或结束，只能查看和完成审核。</b>'}</p>
      <div class="hx-list">${d.tasks.filter(visible).map(card).join('') || `<div class="hx-empty">${S.filter === 'mine' ? '暂时没有分配给你的人员任务' : S.filter === 'review' ? '没有等待你审核的成果' : '还没有人员任务'}</div>`}</div>
      <details class="hx-audit" ${S.auditOpen ? 'open' : ''}><summary>审计记录${chain ? ` · ${chain.count} 条 · 哈希链${chain.ok ? '校验通过' : `在第 ${chain.broken_at} 条异常`}` : ''}</summary>
        <p class="hx-muted">任务、提交、审核和文件操作逐条记录，每条串联上一条的哈希，用于发现记录被改动；这不是第三方签名。</p><div class="hx-audit-list">${(S.audit?.entries || []).slice(0, 80).map(auditRow).join('') || '<p class="hx-muted">展开后加载</p>'}</div></details>`;
  }
  async function loadHumans(force) {
    if (!hxRoot || !me().id) return;
    let r;
    try { r = await io.get('/api/human/tasks'); } catch (e) { if (force) hxRoot.innerHTML = `<p class="hx-bad">${hxEsc(e.message || '暂时无法读取人员任务')}</p>`; return; }
    io.badge('humans', r.counts.mine + r.counts.review);
    const sig = JSON.stringify(r); if (!force && sig === S.sig) return;
    S.sig = sig; S.data = r;
    if (force || (io.isOpen('humans') && !editing(hxRoot))) render();
  }
  async function loadAudit() { S.audit = await io.get('/api/human/audit?limit=200'); S.auditOpen = true; render(); }

  hxRoot?.addEventListener('click', async e => {
    const f = e.target.closest('[data-hx-filter]'); if (f) { S.filter = f.dataset.hxFilter; localStorage.setItem('tm_hx_filter', S.filter); render(); return; }
    if (e.target.closest('[data-hx-download]')) return onDownload(e);
    const b = e.target.closest('[data-hx]'); if (!b) return;
    const t = S.data.tasks.find(t => t.id === +b.dataset.id);
    try {
      if (b.dataset.hx === 'start') { await busy(b, () => io.post(`/api/human/tasks/${t.id}/start`, {})); io.toast('已开始', 'ok'); await loadHumans(true); }
      if (b.dataset.hx === 'submit') await submit(t);
      if (b.dataset.hx === 'adopt') await submit(t, true);
      if (b.dataset.hx === 'web-ai') { await busy(b, () => io.post(`/api/human/tasks/${t.id}/web-ai`, {})); io.toast('AI 正在网页里完成，稍后进入审核', 'ok'); await loadHumans(true); }   // 第 08 段
      if (b.dataset.hx === 'agent') agent(t);
      if (b.dataset.hx === 'agent-cancel') { if (!confirm('取消 Agent 代办？执行器会在下一次校验任务状态时停止，已上传的文件保留。')) return; await busy(b, () => io.post(`/api/human/tasks/${t.id}/agent`, {cancel: true})); io.toast('已取消 Agent 代办', 'ok'); await loadHumans(true); }
      if (b.dataset.hx === 'review') await review(t.id);
      if (b.dataset.hx === 'detail') await detail(t.id);
      if (b.dataset.hx === 'create') create();
      if (b.dataset.hx === 'gates') await busy(b, () => hxOpenGates(io, modal, {members: S.data.members, refresh: () => loadHumans(true)}));
      if (b.dataset.hx === 'plan') plan();
    } catch (err) { io.toast(err.message, 'bad'); }
  });
  hxRoot?.addEventListener('toggle', e => {
    if (!e.target.classList?.contains('hx-audit')) return;
    S.auditOpen = e.target.open;
    if (e.target.open && Date.now() - S.auditAt > 5000) { S.auditAt = Date.now(); loadAudit().catch(err => io.toast(err.message, 'bad')); }
  }, true);
  dialog.onclick = onDownload;
  hxPickInstall(dialog); hxPickInstall(libRoot);

  function plan() {
    const dlg = modal('分派人员任务', `<form class="hx-form"><p class="hx-muted">说清楚你要的成果，AI 会拆成人员任务并分派。AI 优先接手能做的工作，确实缺资料或需要本人参与时才安排人工任务。</p>
      <label class="hx-lb">目标与要求<textarea name="goal" rows="6" maxlength="4000" required placeholder="例如：把已有访谈记录整理成一份两页简报，注明数据出处，缺失的内容留待补充。"></textarea></label>
      <div class="hx-actions"><button class="${HX_BTN}">开始下发</button></div><p class="hx-bad" data-err></p></form>`);
    dlg.querySelector('form').onsubmit = async e => {
      e.preventDefault(); const p = dlg.querySelector('[data-err]');
      await busy(e.target.querySelector('button'), async () => {
        try {
          const r = await io.post('/api/human/plan', {goal: e.target.elements.goal.value});
          p.className = 'hx-muted'; p.textContent = '云端 AI 正在拆解与分配…';
          const j = await io.waitJob(r.job_id);
          if (j.state !== 'done') throw Error((j.result || {}).error || 'AI 下发失败');
          dialog.close(); io.toast(`已安排 ${j.result.tasks} 项工作`, 'ok'); S.filter = 'open'; await loadHumans(true);
        } catch (err) { p.className = 'hx-bad'; p.textContent = err.message; }
      });
    };
  }

  function create(prefill) {
    if (io.newTask) return io.newTask(prefill);
    return openNewTask({io, members: S.data.members, me: {id: S.data.me, role: S.data.admin ? 'admin' : 'member'}, admin: S.data.admin,
      research: true, prefill, done(r) { io.toast(r.task?.agent_task ? 'Agent 已自动接手，并会提交独立审核' : `已分配给 ${r.task?.assignee_name || '负责人'}`, 'ok'); S.filter = 'open'; loadHumans(true); }});
  }

  async function submit(t, adopt) {
    if (!S.lib) await loadLibrary(true).catch(() => {});
    let reworkBanner = '';
    if (t.status === 'rework') {
      try {
        const detail = await io.get(`/api/human/tasks/${t.id}`);
        const subs = detail?.submissions || [];
        const last = subs.find(s => (s.reviews || []).length) || subs[0];
        if (last) {
          const revs = last.reviews || [];
          const rev = revs.slice().reverse().find(r => r.decision === 'rework' || r.decision === 'reject') || revs[revs.length - 1] || null;
          const failed = (rev?.items || []).filter(i => i.pass === false);
          reworkBanner = `<section class="px-warn" aria-label="退回修改意见"><b>上次审核退回意见${rev?.reviewer_name ? `（${hxEsc(rev.reviewer_name)}${rev.ts ? ' · ' + hxTime(rev.ts) : ''}）` : ''}</b>
            ${rev?.comment ? `<p style="margin:4px 0">${hxEsc(rev.comment)}</p>` : ''}
            ${failed.length ? `<ul>${failed.map(i => `<li>${hxEsc(i.item || '')}${i.note ? '：' + hxEsc(i.note) : ''}</li>`).join('')}</ul>` : ''}
            ${last.note ? `<details style="margin-top:4px"><summary>查看上次提交说明（${hxTime(last.ts)}）</summary><p class="hx-text">${hxEsc(last.note)}</p></details>` : ''}</section>`;
        }
      } catch (_) {}
    }
    const draftScope = [S.data?.team_id || '', S.data?.project_id || (typeof PROJECT_ID !== 'undefined' ? PROJECT_ID : '') || 'default'].join(':');
    const draftKey = `ta_human_submit_draft:${draftScope}:${t.id}`;
    let draft = null;
    try { const raw = localStorage.getItem(draftKey); if (raw) draft = JSON.parse(raw); } catch (_) {}
    const initNote = (draft && typeof draft.note === 'string' && draft.note.length) ? draft.note : (adopt ? '采用 Agent 代办成果，已人工核对。' + (t.agent_note || '') : '');
    const agentRows = t.agent_asset_rows || [], agentIds = new Set(agentRows.map(a => a.id));
    const mine = (S.lib?.assets || []).filter(a => a.owner === me().id && ['shared', 'approved'].includes(a.state) && !agentIds.has(a.id)).slice(0, 30);
    const dlg = modal((adopt ? '采用 Agent 成果提交 · #' : '提交成果 · #') + t.id + ' ' + t.title, `<form class="hx-form">
      ${reworkBanner}
      ${draft?.note ? `<p class="hx-muted" data-draft-banner>已自动恢复上次未提交的草稿。<button type="button" class="hx-link" data-clear-draft>清空草稿</button></p>` : ''}
      ${agentPending(t) ? '<p class="hx-muted">当前待审的是 Agent 代办自动提交的成果；人工提交后将替换它进入审核，Agent 成果仍保留在资料库。</p>' : ''}
      <label class="hx-lb">成果说明（做了什么、结果在哪里、如何核对）<textarea name="note" rows="4" required minlength="10" maxlength="6000">${hxEsc(initNote)}</textarea></label>
      ${agentRows.length ? `<h3>Agent 代办成果</h3><div class="hx-pick hx-agent-pick">${agentRows.map(a => `<label><input type="checkbox" data-asset="${a.id}" ${adopt ? 'checked' : ''}> ${hxEsc(a.name)} <small class="hx-muted">v${a.version} · ${hxSize(a.size)}</small></label>`).join('')}<p class="hx-muted">请先下载核对 Agent 成果，再逐条自检；可与人工上传的文件一起提交。</p></div>` : ''}
      <h3>逐条自检</h3><div class="hx-checks">${t.criteria.map((c, i) => {
        const dc = draft?.checks?.[i];
        return `<div class="hx-check"><label><input type="checkbox" data-check="${i}" ${dc?.done ? 'checked' : ''}> ${hxEsc(c)}</label><input data-evidence="${i}" maxlength="500" value="${hxEsc(dc?.evidence || '')}" placeholder="核对依据，例如：见附件第 2 页 / 链接"></div>`;
      }).join('')}</div>
      <h3>附件${t.need_files ? `（至少 ${t.need_files} 个）` : '（可选）'}</h3>
      <div class="hx-lb">上传新文件${hxFilePick('files', '未选择文件，可拖放到这里')}</div>
      ${mine.length ? `<details class="hx-pick"><summary>从资料库选择我上传的文件</summary>${mine.map(a => `<label><input type="checkbox" data-asset="${a.id}"> ${hxEsc(a.name)} <small class="hx-muted">v${a.version} · ${hxSize(a.size)}</small></label>`).join('')}</details>` : ''}
      <p class="hx-muted">文字说明与自检项会自动保存在本机草稿；新上传文件先作为私有草稿，送审成功后进入审核记录和资料库。</p>
      <p class="hx-muted" data-file-status role="status"></p>
      <div class="hx-actions"><button type="submit" class="${HX_BTN}">提交审核</button></div><p class="hx-bad" data-err role="alert"></p></form>`);
    const form = dlg.querySelector('form');
    const saveDraft = () => {
      try {
        const d = {
          note: form.elements.note.value,
          checks: t.criteria.map((_, i) => ({
            done: !!form.querySelector(`[data-check="${i}"]`)?.checked,
            evidence: form.querySelector(`[data-evidence="${i}"]`)?.value || '',
          })),
        };
        if (d.note.trim() || d.checks.some(c => c.done || c.evidence.trim())) localStorage.setItem(draftKey, JSON.stringify(d));
        else localStorage.removeItem(draftKey);
      } catch (_) {}
    };
    form.addEventListener('input', saveDraft);
    form.addEventListener('change', saveDraft);
    form.querySelector('[data-clear-draft]')?.addEventListener('click', () => {
      try { localStorage.removeItem(draftKey); } catch (_) {}
      form.elements.note.value = '';
      form.querySelectorAll('[data-check]').forEach(el => { el.checked = false; });
      form.querySelectorAll('[data-evidence]').forEach(el => { el.value = ''; });
      form.querySelector('[data-draft-banner]')?.remove();
    });
    const button = form.querySelector('[type=submit]'), status = form.querySelector('[data-file-status]');
    const uploaded = new Map(), requestId = workspaceRequestId(), path = `/api/human/tasks/${t.id}/submit`;
    form.onsubmit = async e => {
      e.preventDefault(); const err = form.querySelector('[data-err]'); err.textContent = '';
      if (button.disabled) return;
      const note = form.elements.note.value.trim();
      const checks = t.criteria.map((_, i) => ({done: form.querySelector(`[data-check="${i}"]`).checked, evidence: form.querySelector(`[data-evidence="${i}"]`).value}));
      const files = [...form.elements.files.files];
      const ids = new Set([...form.querySelectorAll('[data-asset]:checked')].map(x => +x.dataset.asset));
      const count = ids.size + files.length;
      if ([...note].length < 10) { err.textContent = '成果说明至少 10 个字'; form.elements.note.focus(); return; }
      const unchecked = checks.findIndex(c => !c.done);
      if (unchecked >= 0) { err.textContent = '请逐条确认全部验收标准'; form.querySelector(`[data-check="${unchecked}"]`).focus(); return; }
      if (count < t.need_files || count > 30) {
        err.textContent = count > 30 ? '一次送审最多 30 个附件' : `请选择至少 ${t.need_files} 个附件，当前 ${count} 个`;
        form.elements.files.focus();
        return;
      }
      const tooLarge = files.find(file => file.size > 50 * 1048576);
      if (tooLarge) { err.textContent = `${tooLarge.name} 超过单个文件 50 MB 的上限`; return; }
      let submitting = false;
      await busy(button, async () => {
        try {
          for (const file of files) {
            if (!uploaded.has(file)) {
              status.textContent = `正在上传「${file.name}」到提交草稿…`;
              const [asset] = await io.upload([file], {draft_task: t.id});
              uploaded.set(file, asset.id);
            }
            ids.add(uploaded.get(file));
          }
          if (ids.size < t.need_files) throw Error(`去重后有 ${ids.size} 个附件，请补足 ${t.need_files} 个`);
          submitting = true;
          status.textContent = '正在确认送审结果…';
          await io.post(path, {note, checks, assets: [...ids], request_id: requestId});
          try { localStorage.removeItem(draftKey); } catch (_) {}
        } catch (x) {
          const saved = files.filter(file => uploaded.has(file));
          const next = !submitting ? '请检查附件后重试。' : x.status >= 400 && x.status < 500 ?
            '送审未通过，请处理下方提示后重试。' : '送审结果尚未确认，请重试确认。';
          status.textContent = (saved.length ? `已上传 ${saved.length} 个草稿文件，重试会复用这些文件。 ` : '') + next;
          err.innerHTML = hxEsc(x.message).replace(/；/g, '<br>');
          return;
        }
        S.lib = null;
        if (form.isConnected) dialog.close();
        io.toast('已提交，等待审核', 'ok');
        loadHumans(true).catch(() => {});
      });
    };
  }

  function submissionBlock(s) {
    const ai = s.ai || {}, aiItems = ai.state === 'done' ? ai.items : [];
    return `<section class="hx-sub"><div class="hx-line"><b>${hxEsc(s.member_name)}${s.origin === 'agent' ? ' 的 Agent 代办' : ''} · ${hxTime(s.ts)} 提交</b><span class="hx-state st-${s.state === 'pending' ? 'submitted' : hxEsc(s.state)}">${HX_SUB_STATE[s.state] || hxEsc(s.state)}</span></div>
      <p class="hx-text">${hxEsc(s.note)}</p>
      <div class="hx-files">${(s.asset_rows || []).map(fileChip).join('') || '<span class="hx-muted">无附件</span>'}</div>
      <div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>验收标准</th><th>负责人自检</th><th>AI 预审（参考）</th></tr></thead><tbody>${s.checks.map((c, i) => `<tr><td>${hxEsc(c.item)}</td><td>${c.done ? '已确认' : '未确认'}${c.evidence ? `<div class="hx-muted">${hxEsc(c.evidence)}</div>` : ''}</td><td>${aiItems[i] ? `<span class="hx-v ${aiItems[i].verdict}">${HX_VERDICT[aiItems[i].verdict]}</span><div class="hx-muted">${hxEsc(aiItems[i].reason)}</div>` : '—'}</td></tr>`).join('')}</tbody></table></div>
      ${ai.state === 'done' ? `<p class="hx-muted">AI 预审结论：${ai.suggest === 'approve' ? '建议通过' : '建议退回或重点核对'}。${hxEsc(ai.summary || '')}${ai.risks?.length ? '<br>风险：' + ai.risks.map(hxEsc).join('；') : ''}</p>` : ai.state === 'running' ? '<p class="hx-muted">AI 预审进行中，可稍后刷新查看。</p>' : ai.state === 'failed' ? `<p class="hx-muted">AI 预审失败：${hxEsc(ai.error || '')}</p>` : '<p class="hx-muted">未进行 AI 预审。</p>'}
      ${(s.reviews || []).map(r => `<div class="hx-review"><b>${hxEsc(r.reviewer_name)} · ${HX_DECISION[r.decision]}</b> <span class="hx-muted">${hxTime(r.ts)}</span>${r.comment ? `<p>${hxEsc(r.comment)}</p>` : ''}${r.items.filter(i => !i.pass).length ? `<div class="hx-muted">未达标：${r.items.filter(i => !i.pass).map(i => hxEsc(i.item) + (i.note ? '（' + hxEsc(i.note) + '）' : '')).join('；')}</div>` : ''}</div>`).join('')}</section>`;
  }

  async function detail(id, data, fromTodo = false) {
    const r = data || await io.get('/api/human/tasks/' + id);
    const t = r.task, closed = HX_CLOSED.includes(t.status);
    const nextHint = {
      todo: '完成任务并提交成果（也可交给网页 AI 起草）',
      doing: '完成后提交成果等待审核',
      rework: '根据退回意见修改后重新提交',
      submitted: `等待 ${t.reviewer_name || '审核人'} 审核`,
      done: '已通过审核',
      cancelled: '已取消',
    }[t.status] || '';
    const canSubmit = t.assignee === me().id && ['todo', 'doing', 'rework'].includes(t.status);
    const canWebAi = (t.assignee === me().id || S.data?.admin) && ['todo', 'rework'].includes(t.status);
    const dlg = modal('#' + t.id + ' ' + t.title, `<div class="hx-meta"><span class="hx-state st-${hxEsc(t.status)}">${hxEsc(t.status_label)}</span><span>负责人 <b>${hxEsc(t.assignee_name)}</b></span><span>审核人 <b>${hxEsc(t.reviewer_name)}</b></span>${nextHint ? `<span>下一步：<b>${hxEsc(nextHint)}</b></span>` : ''}<span>${HX_SOURCE[t.source] || ''}</span><span>创建 ${hxTime(t.created)}</span>${t.due_ts ? `<span>截止 ${hxTime(t.due_ts)}</span>` : ''}</div>
      ${t.detail ? `<p class="hx-text">${hxEsc(t.detail)}</p>` : ''}${t.deliverable ? `<p class="hx-muted">交付物：${hxEsc(t.deliverable)}</p>` : ''}${t.reason ? `<p class="hx-muted">分配依据：${hxEsc(t.reason)}</p>` : ''}
      ${canSubmit || canWebAi ? `<div class="hx-actions">${canSubmit ? `<button type="button" class="${HX_BTN}" data-todo-submit>提交成果</button>` : ''}${canWebAi ? `<button type="button" class="${HX_GHOST}" data-detail-webai>AI 在网页里完成</button>` : ''}</div>` : ''}
      <h3>验收标准</h3><ol class="hx-ol">${t.criteria.map(c => `<li>${hxEsc(c)}</li>`).join('')}</ol>
      ${S.data?.admin && !closed ? `<details class="hx-admin"><summary>调整负责人与审核人</summary><form class="hx-form hx-row" data-edit><label class="hx-lb">负责人<select name="assignee">${memberOptions(t.assignee)}</select></label><label class="hx-lb">审核人<select name="reviewer">${memberOptions(t.reviewer)}</select></label><div class="hx-actions"><button class="${HX_GHOST}">保存</button><button class="${HX_GHOST}" type="button" data-cancel>取消任务</button></div></form></details>` : ''}
      <h3>提交与审核记录</h3>${r.submissions.map(submissionBlock).join('') || '<p class="hx-muted">尚未提交</p>'}
      <h3>审计记录</h3><div class="hx-audit-list">${r.audit.map(auditRow).join('')}</div>`, true);
    dlg.querySelector('[data-todo-submit]')?.addEventListener('click', async () => { await submit(t); });   // 第 10 段：不用先点开始
    dlg.querySelector('[data-detail-webai]')?.addEventListener('click', e => {
      const go = () => busy(e.currentTarget, async () => {
        try {
          await io.post('/api/human/tasks/' + id + '/web-ai', {});
          dialog.close();
          io.toast('已交给网页 AI 执行，完成后会进入审核', 'ok');
          await loadHumans(true);
        } catch (error) { io.toast(error.message || '暂时无法启动网页 AI', 'bad'); }
      });
      if (typeof window.aiGate === 'function') window.aiGate(go); else go();
    });
    dlg.querySelector('[data-todo-start]')?.addEventListener('click', e => busy(e.currentTarget, async () => {
      try {
        await io.post('/api/human/tasks/' + id + '/start', {});
        dialog.close();
        io.toast('已开始执行', 'ok');
        await loadHumans(true);
      } catch (error) { io.toast(error.message, 'bad'); }
    }));
    dlg.querySelector('[data-edit]')?.addEventListener('submit', async e => { e.preventDefault(); try { await io.post('/api/human/tasks/' + id, {assignee: +e.target.assignee.value, reviewer: +e.target.reviewer.value}); io.toast('已调整', 'ok'); await loadHumans(true); await detail(id); } catch (x) { io.toast(x.message, 'bad'); } });
    dlg.querySelector('[data-cancel]')?.addEventListener('click', async () => { if (!confirm('确定取消这个人员任务？')) return; try { await io.post('/api/human/tasks/' + id, {status: 'cancelled'}); dialog.close(); await loadHumans(true); } catch (x) { io.toast(x.message, 'bad'); } });
  }

  async function review(id) {
    const r = await io.get('/api/human/tasks/' + id);
    const t = r.task, s = r.submissions[0];
    if (!s || s.state !== 'pending' || !t.can_review) throw Error('该成果已处理或你已没有审核权限');
    const ai = s.ai?.state === 'done' ? s.ai.items : [];
    const dlg = modal('审核成果 · #' + t.id + ' ' + t.title, `${submissionBlock(s)}
      <form class="hx-form"><h3>逐条审核</h3><p class="hx-muted">请自行核对附件与说明后逐条判断，AI 预审结果不会自动勾选。</p>
      <div class="hx-checks">${t.criteria.map((c, i) => `<div class="hx-check"><label><input type="checkbox" data-pass="${i}"> 达标：${hxEsc(c)}${ai[i] ? ` <small class="hx-v ${ai[i].verdict}">AI：${HX_VERDICT[ai[i].verdict]}</small>` : ''}</label><input data-note="${i}" maxlength="300" placeholder="说明（未达标时写明问题）"></div>`).join('')}</div>
      <label class="hx-lb">审核意见（退回或驳回时必填）<textarea name="comment" rows="3" maxlength="2000"></textarea></label>
      <label class="hx-inline"><input type="checkbox" name="share_team"> 通过后把附件共享到全团队资料库</label>
      <div class="hx-actions">${s.ai?.state && s.ai.state !== 'running' && S.data?.ai_ready ? `<button class="${HX_GHOST}" type="button" data-recheck>重新 AI 预审</button>` : ''}<span class="hx-grow"></span><button class="${HX_GHOST}" type="button" data-decision="reject">驳回</button><button class="${HX_GHOST}" type="button" data-decision="rework">退回修改</button><button class="${HX_BTN}" type="button" data-decision="approve">通过</button></div><p class="hx-bad" data-err></p></form>`, true);
    const form = dlg.querySelector('form');
    form.querySelectorAll('[data-decision]').forEach(b => b.onclick = () => busy(b, async () => {
      const items = t.criteria.map((_, i) => ({pass: form.querySelector(`[data-pass="${i}"]`).checked, note: form.querySelector(`[data-note="${i}"]`).value}));
      try {
        await io.post(`/api/human/submissions/${s.id}/review`, {decision: b.dataset.decision, items, comment: form.elements.comment.value, share_team: form.elements.share_team.checked});
        dialog.close(); io.toast('审核结论已记录', 'ok'); S.lib = null; await loadHumans(true);
      } catch (x) { form.querySelector('[data-err]').textContent = x.message; }
    }));
    form.querySelector('[data-recheck]')?.addEventListener('click', e => busy(e.currentTarget, async () => {
      try { const j = await io.post(`/api/human/submissions/${s.id}/precheck`, {}); await io.waitJob(j.job_id); await review(id); } catch (x) { io.toast(x.message, 'bad'); }
    }));
  }

  /* ---------- 资料库 ---------- */
  async function loadLibrary(quiet) {
    if (!libRoot || !me().id) return;
    const q = new URLSearchParams({q: S.libQuery, folder: S.libFolder, history: S.libHistory ? '1' : '0'});
    const [r, inbox] = await Promise.all([io.get('/api/assets?' + q), io.get('/api/assets/inbox').catch(() => null)]);
    S.lib = r; S.inbox = inbox; io.badge('library', inbox?.unread || 0);
    if (!quiet && !editing(libRoot)) renderLibrary();
  }
  function libRow(a) {
    const manage = a.owner === S.lib.me || S.lib.admin, receipts = a.receipts || [];
    const ops = [`<button class="${HX_GHOST}" data-hx-download="${a.id}" data-name="${hxEsc(a.name)}">下载</button>`,
      a.previewable ? `<button class="${HX_GHOST}" data-lib="preview" data-id="${a.id}">预览</button>` : '',
      ...(manage && a.state !== 'superseded' ? [a.state !== 'pending' ? `<button class="${HX_GHOST}" data-lib="version" data-id="${a.id}">新版本</button>` : '',
        ['shared', 'approved'].includes(a.state) ? `<button class="${HX_GHOST}" data-lib="send" data-id="${a.id}">分发</button>` : '',
        `<button class="${HX_GHOST}" data-lib="edit" data-id="${a.id}">设置</button>`,
        !a.task_id || S.lib.admin ? `<button class="${HX_GHOST}" data-lib="delete" data-id="${a.id}">删除</button>` : ''] : [])].join('');
    return `<tr><td><b class="hx-name">${hxEsc(a.name)}</b>${a.folder ? `<div class="hx-muted">${hxEsc(a.folder)}</div>` : ''}${a.tags ? `<div class="hx-muted">#${hxEsc(a.tags)}</div>` : ''}${a.note ? `<div class="hx-muted">${hxEsc(a.note)}</div>` : ''}</td>
      <td>${a.scope === 'team' ? '全团队' : '本项目'}</td><td>v${a.version}</td><td>${hxSize(a.size)}</td><td>${hxEsc(a.owner_name)}<div class="hx-muted">${hxTime(a.created)}</div></td>
      <td><span class="hx-state as-${hxEsc(a.state)}">${HX_ASSET_STATE[a.state] || hxEsc(a.state)}</span>${receipts.length ? `<div class="hx-muted">已签收 ${receipts.filter(x => x.read).length}/${receipts.length}</div>` : ''}<div class="hx-muted">下载 ${a.downloads}</div></td>
      <td><div class="hx-ops">${ops}</div></td></tr>`;
  }
  function renderLibrary() {
    const r = S.lib, inbox = S.inbox; if (!r || !libRoot) return;
    libRoot.innerHTML = `<form class="hx-upload" data-upload>${hxFilePick('files', '未选择文件，可拖放到这里')}<select name="scope" aria-label="共享范围"><option value="project">本项目可见</option><option value="team">全团队共享</option></select><input name="folder" list="hx-folders" placeholder="目录（可选）" maxlength="80"><datalist id="hx-folders">${r.folders.map(f => `<option value="${hxEsc(f)}">`).join('')}</datalist><input name="tags" placeholder="标签" maxlength="200"><input name="note" placeholder="说明" maxlength="500"><button class="${HX_BTN}">上传</button></form>
      <p class="hx-muted">单个文件不超过 ${r.max_file_mb} MB；相同内容只保存一份。已用 ${hxSize(r.used || 0)} / ${r.quota_mb} MB。审核中的成果附件锁定为证据，通过后才能分发。</p>
      ${inbox?.items?.length ? `<section class="hx-inbox"><h3>分发给我的 ${inbox.unread ? `<span class="hx-bd">${inbox.unread} 未读</span>` : ''}</h3>${inbox.items.slice(0, 12).map(i => `<div class="hx-in ${i.read ? '' : 'unread'}"><b>${hxEsc(i.name)}</b><span class="hx-muted">${hxEsc(i.sender_name || '')} · ${hxTime(i.sent)}${i.note ? ' · ' + hxEsc(i.note) : ''}</span><span class="hx-grow"></span><button class="${HX_GHOST}" data-hx-download="${i.asset_id}" data-name="${hxEsc(i.name)}">下载</button>${i.read ? '<span class="hx-muted">已签收</span>' : `<button class="${HX_GHOST}" data-lib="ack" data-id="${i.asset_id}">确认签收</button>`}</div>`).join('')}</section>` : ''}
      <div class="hx-bar"><input data-q type="search" placeholder="搜索文件名、标签、说明" value="${hxEsc(S.libQuery)}" aria-label="搜索资料"><select data-folder aria-label="目录"><option value="">全部目录</option>${r.folders.map(f => `<option ${f === S.libFolder ? 'selected' : ''}>${hxEsc(f)}</option>`).join('')}</select><label class="hx-inline"><input type="checkbox" data-history ${S.libHistory ? 'checked' : ''}> 显示历史版本</label></div>
      <div class="hx-scroll"><table class="hx-tbl hx-lib"><thead><tr><th>文件</th><th>范围</th><th>版本</th><th>大小</th><th>上传</th><th>状态</th><th>操作</th></tr></thead><tbody>${r.assets.map(libRow).join('') || ((S.libQuery || S.libFolder) ? `<tr><td colspan="7" class="hx-muted">没有符合条件的文件。<button type="button" class="hx-link" data-lib-clear>清空搜索与筛选</button></td></tr>` : '<tr><td colspan="7" class="hx-muted">还没有文件</td></tr>')}</tbody></table></div>
      <input type="file" data-version-file hidden>`;
  }
  libRoot?.addEventListener('submit', async e => {
    if (!e.target.matches('[data-upload]')) return; e.preventDefault(); const f = e.target.elements;
    if (!f.files.files.length) return io.toast('请先选择要上传的文件', 'bad');
    await busy(e.target.querySelector('button'), async () => {
      try { const a = await io.upload(f.files.files, {scope: f.scope.value, folder: f.folder.value, tags: f.tags.value, note: f.note.value}); io.toast(`已上传 ${a.length} 个文件`, 'ok'); await loadLibrary(); }
      catch (x) { io.toast(x.message, 'bad'); }
    });
  });
  let searchTimer = 0;
  libRoot?.addEventListener('input', e => {
    if (!e.target.matches('[data-q]')) return; clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => { S.libQuery = e.target.value; await loadLibrary(true); const pos = e.target.selectionStart; renderLibrary(); const q = libRoot.querySelector('[data-q]'); q.focus(); q.setSelectionRange(pos, pos); }, 300);
  });
  libRoot?.addEventListener('click', async e => {
    if (e.target.closest('[data-lib-clear]')) {
      S.libQuery = ''; S.libFolder = '';
      await loadLibrary();
      return;
    }
  });
  libRoot?.addEventListener('change', async e => {
    try {
      if (e.target.matches('[data-folder]')) { S.libFolder = e.target.value; await loadLibrary(); }
      if (e.target.matches('[data-history]')) { S.libHistory = e.target.checked; await loadLibrary(); }
      if (e.target.matches('[data-version-file]') && e.target.files.length) { await io.upload(e.target.files, {replace: e.target.dataset.id}); io.toast('已上传新版本', 'ok'); await loadLibrary(); }
    } catch (x) { io.toast(x.message, 'bad'); }
  });
  libRoot?.addEventListener('click', async e => {
    if (e.target.closest('[data-hx-download]')) return onDownload(e);
    const b = e.target.closest('[data-lib]'); if (!b) return;
    const id = +b.dataset.id, a = S.lib.assets.find(a => a.id === id);
    try {
      if (b.dataset.lib === 'ack') { await io.post(`/api/assets/${id}/ack`, {}); await loadLibrary(); }
      if (b.dataset.lib === 'version') { const input = libRoot.querySelector('[data-version-file]'); input.dataset.id = id; input.value = ''; input.click(); }
      if (b.dataset.lib === 'delete') { if (!confirm(`删除 ${a.name}？删除记录会保留在审计中。`)) return; await io.post(`/api/assets/${id}/delete`, {}); io.toast('已删除', 'ok'); await loadLibrary(); }
      if (b.dataset.lib === 'preview') await preview(a);
      if (b.dataset.lib === 'edit') editAsset(a);
      if (b.dataset.lib === 'send') await send(a);
    } catch (x) { io.toast(x.message, 'bad'); }
  });
  async function preview(a) {
    if (a.mime.startsWith('image/')) {
      const url = await io.image(a.id);
      modal(a.name, `<img class="hx-preview" src="${hxEsc(url)}" alt="${hxEsc(a.name)}">`, true);
      if (url.startsWith('blob:')) dialog.addEventListener('close', () => URL.revokeObjectURL(url), {once: true});
    } else {
      const r = await io.get(`/api/assets/${a.id}/text`);
      modal(a.name, `<pre class="hx-pre" tabindex="0">${hxEsc(r.text)}</pre>${r.truncated ? '<p class="hx-muted">仅显示前 60 KB，完整内容请下载。</p>' : ''}`, true);
    }
  }
  function editAsset(a) {
    const dlg = modal('文件设置 · ' + a.name, `<form class="hx-form"><label class="hx-lb">共享范围<select name="scope"><option value="project" ${a.scope === 'project' ? 'selected' : ''}>本项目可见</option><option value="team" ${a.scope === 'team' ? 'selected' : ''}>全团队共享</option></select></label><label class="hx-lb">目录<input name="folder" value="${hxEsc(a.folder)}" maxlength="80"></label><label class="hx-lb">标签<input name="tags" value="${hxEsc(a.tags)}" maxlength="200"></label><label class="hx-lb">说明<input name="note" value="${hxEsc(a.note)}" maxlength="500"></label><div class="hx-actions"><button class="${HX_BTN}">保存</button></div><p class="hx-bad" data-err></p></form>`);
    dlg.querySelector('form').onsubmit = async e => { e.preventDefault(); try { await io.post('/api/assets/' + a.id, Object.fromEntries(new FormData(e.target))); dialog.close(); await loadLibrary(); } catch (x) { dlg.querySelector('[data-err]').textContent = x.message; } };
  }
  async function send(a) {
    if (!S.data) await loadHumans(true);
    const others = (S.data?.members || []).filter(m => m.id !== S.data.me), got = Object.fromEntries((a.receipts || []).map(r => [r.member, r.read]));
    const dlg = modal('分发 · ' + a.name, `<form class="hx-form"><p class="hx-muted">接收人会在资料库“分发给我的”看到这份文件，下载或确认后记为已签收。</p><div class="hx-pick">${others.map(m => `<label><input type="checkbox" name="m" value="${m.id}"> ${hxEsc(m.name)} ${m.name in got ? `<small class="hx-muted">${got[m.name] ? '已签收' : '未签收'}</small>` : ''}</label>`).join('')}</div><label class="hx-inline"><input type="checkbox" name="all"> 发给全体成员</label><label class="hx-lb">附言<input name="note" maxlength="300"></label><div class="hx-actions"><button class="${HX_BTN}">分发</button></div><p class="hx-bad" data-err></p></form>`);
    dlg.querySelector('form').onsubmit = async e => {
      e.preventDefault(); const f = e.target;
      try { const r = await io.post(`/api/assets/${a.id}/distribute`, {members: [...f.querySelectorAll('[name=m]:checked')].map(x => +x.value), all: f.elements.all.checked, note: f.elements.note.value}); dialog.close(); io.toast(`已分发给 ${r.sent} 人`, 'ok'); await loadLibrary(); }
      catch (x) { dlg.querySelector('[data-err]').textContent = x.message; }
    };
  }

  /* 后台刷新：只更新计数；分页打开且没有对话框、没有正在输入时同步内容 */
  async function tick() {
    if (!S.alive || dialog.open || document.hidden) return;
    await loadHumans().catch(() => {});
    if (io.isOpen('library')) await loadLibrary(editing(libRoot)).catch(() => {});
    else io.get('/api/assets/inbox').then(r => io.badge('library', r.unread)).catch(() => {});
  }
  async function openTodo(kind, id) {
    if (kind === 'human_review') return review(id);
    const r = await io.get('/api/human/tasks/' + id);
    if (r.task.assignee !== me().id || !canSubmit(r.task)) throw Error('该人员任务已处理或你已没有处理权限');
    if (kind === 'agent_result' || (kind === 'human_task' && r.task.status !== 'todo')) return submit(r.task, kind === 'agent_result');
    return detail(id, r, kind === 'human_task');
  }
  return {loadHumans, loadLibrary, renderHumans: render, renderLibrary, openTodo, create, gates: () => hxOpenGates(io, modal, {members: S.data?.members || [], refresh: () => loadHumans(true)}), detail: id => detail(id), filter(k) { S.filter = k; render(); }, tick, stop() { S.alive = false; }, roots: [hxRoot, libRoot]};
}
