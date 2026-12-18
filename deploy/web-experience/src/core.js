function workspaceRequestId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const hex = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('');
  return hex.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5');
}

function taskForecastStatus(overview) {
  const tasks = overview.tasks.filter(task => task.status !== 'cancelled');
  const pending = tasks.filter(task => task.status !== 'done');
  const execution = pending.filter(task => task.status !== 'review');
  if (!execution.length) {
    if (pending.length || overview.human_pending_review) return {label: '等待人工审核'};
    if (tasks.length) return {label: '全部完成', done: true};
    return {label: overview.tasks.length ? '无待执行任务' : '待规划'};
  }
  const blocked = execution.filter(task => task.execution_wait);
  const explicit = blocked.find(task => task.execution_wait === '等待有人打开电脑端来执行');
  if (explicit || (!overview.members.some(member => member.online) && execution.every(task => task.status === 'todo') &&
      !blocked.length)) return {label: '等待有人打开电脑端来执行', condition: '团队里有人打开电脑端并开始接单后才会执行'};
  if (blocked.length) {
    const label = blocked.every(task => task.execution_wait === blocked[0].execution_wait) ?
      blocked[0].execution_wait : `${blocked.length} 项任务等待处理`;
    return {label, condition: '等待事项处理后方可按估算执行'};
  }
  return null;
}

function openProjectGoalForm(host, trigger, buttonClass, submit, started) {
  host.hidden = false;
  const existing = host.querySelector('textarea');
  if (existing) { existing.focus(); return; }
  host.innerHTML = `<form class="hx-form">
    <label class="hx-lb">项目目标<textarea name="goal" rows="3" required maxlength="10000"
      placeholder="例如：做一个校园二手交易小程序，支持发布、搜索和联系卖家。"></textarea></label>
    <div class="hx-actions"><button type="submit" class="${buttonClass}">保存目标并规划</button>
      <button type="button" class="${buttonClass.split(' ')[0]} ghost" data-goal-cancel>取消</button></div>
    <p class="hx-bad" role="alert" data-goal-error></p>
  </form>`;
  const form = host.querySelector('form'), goal = form.elements.goal, btn = form.querySelector('[type=submit]');
  const close = () => { host.hidden = true; host.replaceChildren(); trigger()?.focus({preventScroll: true}); };
  const cancel = form.querySelector('[data-goal-cancel]');
  const requestId = workspaceRequestId();
  cancel.onclick = close;
  form.onsubmit = async e => {
    e.preventDefault();
    if (btn.disabled) return;
    const value = goal.value.trim(), error = form.querySelector('[data-goal-error]');
    if (!value) { error.textContent = '请输入项目目标'; goal.focus(); return; }
    btn.disabled = cancel.disabled = goal.readOnly = true;
    error.textContent = '';
    try {
      const response = await submit({goal: value, request_id: requestId});
      close();
      started(response, value);
    } catch (err) {
      error.textContent = err.message || '未能确认目标保存，请重试';
      goal.focus();
    } finally {
      btn.disabled = cancel.disabled = goal.readOnly = false;
    }
  };
  goal.focus();
}

function keepTaskFocus(root, render, fallback) {
  const selector = '[data-task-focus][data-task-action]:not(:disabled)';
  const old = document.activeElement;
  const candidates = root && root.contains(old) ? [...root.querySelectorAll(selector)] : [];
  const index = candidates.indexOf(old);
  const result = render();
  if (index < 0 || old.isConnected || (document.activeElement && document.activeElement !== document.body)) return result;
  const currentRoot = document.getElementById(root.id);
  const controls = [...(currentRoot?.querySelectorAll(selector) || [])].filter(el => el.getClientRects().length);
  const sameTask = controls.filter(el => el.dataset.taskFocus === old.dataset.taskFocus);
  const nearby = candidates.slice(index + 1).concat(candidates.slice(0, index).reverse());
  const next = sameTask.find(el => el.dataset.taskAction === old.dataset.taskAction) || sameTask[0] ||
    nearby.map(candidate => controls.find(el => el.dataset.taskFocus === candidate.dataset.taskFocus &&
      el.dataset.taskAction === candidate.dataset.taskAction)).find(Boolean) || controls[Math.min(index, controls.length - 1)] || fallback();
  next?.focus({preventScroll: true});
  return result;
}

/* ---------- Shared task entry points (web and Studio) ----------
   One task detail, one single-task form and one plan-adjust dialog. Each shell injects
   requests (io), the current overview and the existing flows it already owns. */
const tvEsc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const TV_STATUS = {todo: '待开始', doing: '执行中', review: '待验收', done: '已完成', blocked: '受阻', cancelled: '已取消'};
const tvTime = ts => ts ? new Date(ts * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false}) : '';

function taskDialog(title, html, wide) {
  let dlg = document.querySelector('dialog.task-dialog');
  if (!dlg) {
    dlg = document.createElement('dialog');
    dlg.className = 'hx-dialog task-dialog';
    dlg.setAttribute('aria-labelledby', 'task-dialog-title');
    document.body.appendChild(dlg);
    dlg.addEventListener('close', () => {
      const back = dlg.__trigger;
      dlg.__trigger = null;
      dlg.replaceChildren();
      dlg.onclick = null;
      if (back?.isConnected) back.focus({preventScroll: true});
    });
  }
  const trigger = dlg.open ? dlg.__trigger : document.activeElement;
  dlg.classList.toggle('wide', !!wide);
  dlg.onclick = null;
  dlg.innerHTML = `<div class="hx-dh"><h2 id="task-dialog-title">${tvEsc(title)}</h2><button type="button" class="btn button ghost" data-tv-close>关闭</button></div>${html}`;
  dlg.querySelector('[data-tv-close]').onclick = () => dlg.close();
  dlg.__trigger = trigger;
  if (!dlg.open) dlg.showModal();
  return dlg;
}

function taskBlockers(task, ctx) {
  const ref = key => ({kind: key[0] === 'a' ? 'agent' : 'human', id: +key.slice(1)});
  const name = r => r.kind === 'agent' ? `#${r.id} ${ctx.tasks.find(t => t.id === r.id)?.title || ''}` : `人员任务 ${r.id}`;
  const flow = task.flow || {};
  const upstream = (flow.blocked_by || []).map(ref);
  const out = [];
  if (upstream.length) out.push({kind: 'upstream', text: '等上游任务完成：' + upstream.map(name).join('、'), refs: upstream});
  if (flow.mode === 'contract') out.push({kind: 'contract', text: '已按约定先行，上游完成后须复核：' + (flow.unlocked_by || []).map(ref).map(name).join('、')});
  if (task.schedule_issue) out.push({kind: 'schedule', text: '排期冲突：' + task.schedule_issue});
  if (task.execution_wait && !upstream.length) out.push({kind: 'wait', text: task.execution_wait});
  if (task.status === 'blocked' && task.last_note) out.push({kind: 'blocked', text: '执行受阻：' + task.last_note});
  return out;
}

function openTaskDetail(task, ctx) {
  const owner = ctx.members.find(m => m.id === task.assignee);
  const mine = task.assignee === ctx.me?.id, admin = !!ctx.admin, open = !['done', 'cancelled'].includes(task.status);
  const blockers = open ? taskBlockers(task, ctx) : [];
  const hard = new Set((task.hard_deps || []).map(String));
  const upstream = blockers.find(b => b.kind === 'upstream');
  const acts = [];
  if (open && task.confirm_state === 'pending' && (mine || admin) && task.status !== 'review') acts.push(['confirm', '确认分工']);
  if (upstream) {
    acts.push(['upstream', upstream.refs[0].kind === 'agent' ? '等上游任务完成' : '查看人员前置任务']);
    if (ctx.actions.contract && upstream.refs.some(r => r.kind === 'human' || !hard.has(String(r.id)))) acts.push(['contract', '按约定先行']);
  }
  /* 第 08 段：没有在线电脑端时，给出下载入口，并允许改为由人完成 */
  if (open && task.execution_wait === '等待有人打开电脑端来执行') {
    acts.push(['download', '下载电脑端']);
    if (mine || admin) acts.push(['tohuman', '改为由人完成']);
  }
  if (open && ctx.actions.gates && (upstream || task.execution_wait)) acts.push(['gates', '等人工审批或材料']);
  if (open && task.schedule_issue && admin && ctx.actions.adjust) acts.push(['adjust', '重新安排']);
  if (open && task.status !== 'review' && (mine || admin) && task.confirm_state !== 'pending') acts.push(['confirm', '经验指导']);
  if (open && (mine || admin) && ctx.actions.accept && (task.needs_structured_accept || (task.accept_items || []).length)) acts.push(['accept', (task.accept_items || []).length ? `必验项 (${task.accept_items.length})` : '补充必验项']);
  if (open && admin && task.status !== 'review' && ctx.actions.reassign) acts.push(['reassign', '换人']);
  const deps = (task.deps || []).map(id => {
    const up = ctx.tasks.find(t => t.id === id);
    return `<li><button type="button" class="btn button ghost" data-tv="open" data-id="${id}">#${id} ${tvEsc(up?.title || '已移除的任务')}</button>
      <span class="hx-muted">${up ? TV_STATUS[up.status] || up.status : ''}${hard.has(String(id)) ? ' · 硬依赖，须等真实产出' : ''}</span></li>`;
  }).join('');
  const rows = [
    ['负责人', owner ? owner.name + (owner.ai_endpoint ? ' · ' + owner.ai_endpoint : '') : '未分配'],
    ['执行方式', 'Agent 执行：负责人的本地 Agent 领取后在负责范围内完成，交付后按验收标准审核'],
    ['状态', [TV_STATUS[task.status] || task.status, task.progress != null ? task.progress + '%' : '', task.execution_wait || ''].filter(Boolean).join(' · ')],
    ['计划时段', task.planned_start ? tvTime(task.planned_start) + ' – ' + tvTime(task.planned_end) : ''],
    ['验收标准', task.accept || '未填写'],
    ['必验项', (task.accept_items || []).map(i => (i.required === false ? '（可选）' : '') + (i.text || i.title || '')).join('\n')],
    ['负责范围', (task.owns || []).join('\n')],
    ['说明', task.detail || ''],
    ['分工依据', task.assign_reason || ''],
    ['负责人经验指导', task.owner_guidance || ''],
    ['最新进度', task.last_note || ''],
    ['调度记录', task.recovery_note || ''],
  ].filter(([, v]) => v);
  const html = `<p class="hx-muted">${tvEsc(owner?.name || '未分配')} · ${tvEsc(TV_STATUS[task.status] || task.status)}</p>
    ${blockers.length ? `<section class="tv-block" aria-label="阻塞原因"><h3>为什么还没开始</h3><ul>${blockers.map(b => `<li>${tvEsc(b.text)}</li>`).join('')}</ul></section>` : ''}
    ${acts.length ? `<div class="hx-actions">${acts.map(([k, label], i) => `<button type="button" class="btn button ${i ? 'ghost' : 'primary'}" data-tv="${k}">${tvEsc(label)}</button>`).join('')}</div>` : ''}
    <dl class="tv-fields">${rows.map(([k, v]) => `<dt>${tvEsc(k)}</dt><dd>${tvEsc(v)}</dd>`).join('')}<dt data-tv-exec hidden>执行者</dt><dd data-tv-exec hidden></dd></dl>
    ${deps ? `<h3 class="tv-sub">依赖</h3><ul class="tv-deps">${deps}</ul>` : ''}`;
  const dlg = taskDialog(`#${task.id} ${task.title}`, html);
  dlg.dataset.taskId = task.id;
  /* 第 32 步：执行者显示为“智能体名 · 负责人”；没有智能体动作或读取失败时不显示 */
  ctx.io?.get?.(`/api/tasks/${Number(task.id)}/executor`).then(r => {
    const label = r && r.ok !== false ? String(r.label || '') : '';
    if (!label || dlg.dataset.taskId !== String(task.id)) return;
    const [dt, dd] = dlg.querySelectorAll('[data-tv-exec]');
    if (dt && dd) { dd.textContent = label; dt.hidden = dd.hidden = false; }
  }).catch(() => {});
  dlg.onclick = async e => {
    const b = e.target.closest('[data-tv]');
    if (!b) return;
    const act = b.dataset.tv;
    try {
      if (act === 'open') { const t = ctx.tasks.find(x => x.id === +b.dataset.id); if (t) openTaskDetail(t, ctx); return; }
      if (act === 'upstream') {
        const r = upstream.refs[0], t = r.kind === 'agent' && ctx.tasks.find(x => x.id === r.id);
        if (t) return openTaskDetail(t, ctx);
        dlg.close();
        return ctx.actions.humans?.(r.id);
      }
      if (act === 'download') { window.open('/download/teamagent/windows', '_blank', 'noopener'); return; }
      if (act === 'tohuman') {
        if (!confirm('改为由人完成后，这项 AI 任务会被取消，并新建一项同名的人员任务。继续吗？')) return;
        const r = ctx.io?.post ? await ctx.io.post(`/api/tasks/${Number(task.id)}/to-human`, {})
          : await fetch(`/api/tasks/${Number(task.id)}/to-human`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).then(x => x.json());
        if (!r || r.ok === false) { ctx.toast?.(r?.error || '暂时无法改为由人完成，请稍后重试', 'bad'); return; }
        dlg.close();
        ctx.toast?.('已改为由人完成', 'ok');
        return ctx.actions.refresh?.();
      }
      dlg.close();
      if (act === 'confirm') return ctx.actions.confirm(task);
      if (act === 'accept') return ctx.actions.accept(task);
      if (act === 'reassign') return ctx.actions.reassign(task);
      if (act === 'contract') {
        const r = upstream.refs.find(x => x.kind === 'human' || !hard.has(String(x.id)));
        return ctx.actions.contract({upstream: (r.kind === 'agent' ? 'a' : 'h') + r.id, title: `#${task.id} 先行所需的约定`});
      }
      if (act === 'gates') return ctx.actions.gates();
      if (act === 'adjust') return ctx.actions.adjust('schedule');
    } catch (err) { ctx.toast?.(err.message || '暂时无法打开', 'bad'); }
  };
  return dlg;
}

/* Single-task creation. Agent tasks go to the task list; "auto" and "human" create one people task
   through the existing service. A retry from the same dialog reuses one request id. */
function openNewTask(ctx) {
  const research = !!ctx.research, admin = !!ctx.admin, modelReady = ctx.modelReady !== false;
  const modes = [
    ['human', '由人完成', '负责人做完后提交成果，由审核人核对。'],
    ['web_ai', 'AI 在网页里完成', modelReady ? '适合方案、报告、总结、文案等文档任务，由网页 AI 直接生成 Markdown 成果并进入审核。' : '需要团队先开启体验额度或连接模型账户，才能由网页 AI 生成成果。'],
    ...(research ? [] : [['agent', 'AI 在电脑上完成', modelReady ? '由负责人的电脑端 AI 领取执行，适合写代码、跑测试和数据处理。' : '需要团队先开启体验额度或连接模型账户，并打开电脑端执行。']]),
    ['auto', '自动判断（AI 能做的先交给 AI）', modelReady ? '保存后，系统判断 AI 能完成的部分会交给 AI 协助，成果仍须人工审核。' : '当前未连接模型账户，保存后将由负责人人工完成。'],
  ];
  const initial = ctx.mode && modes.some(m => m[0] === ctx.mode) ? ctx.mode : 'human';
  const members = ctx.members.map(m => `<option value="${m.id}">${tvEsc(m.name)}</option>`).join('');
  const openTasks = (ctx.tasks || []).filter(t => !['done', 'cancelled'].includes(t.status));
  const pre = ctx.prefill || {};
  const html = `<form class="hx-form tv-new" novalidate>
    ${pre.source ? `<blockquote class="tv-source"><span class="hx-muted">来自 ${tvEsc(pre.source)}</span><br>${tvEsc(pre.quote || '')}</blockquote>` : ''}
    <label class="hx-lb">要做什么<input name="title" required maxlength="120" value="${tvEsc(pre.title || '')}" placeholder="例如：核对报价单里的单价和合计"></label>
    <input type="hidden" name="criteria" value="${tvEsc(pre.criteria || '')}">
    <p class="hx-muted" role="status" data-tv-suggest></p>
    ${research && ctx.openPaperWork ? '<p class="hx-muted">要支撑论文章节或实验？<button type="button" class="btn button ghost" data-tv-paper>在论文中添加工作项</button></p>' : ''}
    <details class="tv-more"><summary>更多设置（负责人、截止时间、说明、谁来做）</summary>
      <label class="hx-lb">负责人<select name="assignee"></select></label>
      <p class="hx-muted" data-tv-owner-note></p>
      <label class="hx-lb">截止时间<input name="due" type="datetime-local"></label>
      <label class="hx-lb">说明<textarea name="detail" rows="3" maxlength="4000" placeholder="背景、材料在哪里、成果放在哪里">${tvEsc(pre.detail || '')}</textarea></label>
      <fieldset class="tv-modes"><legend>谁来做</legend>${modes.map(([k, label, hint]) => `<label class="tv-mode"><input type="radio" name="mode" value="${k}" ${k === initial ? 'checked' : ''} ${(k === 'agent' || k === 'web_ai') && !modelReady ? 'disabled aria-describedby="tv-model-hint"' : ''}><span><b>${label}</b><small>${hint}</small></span></label>`).join('')}${!research && !modelReady ? `<p class="hx-muted" id="tv-model-hint">AI 执行需要团队先开启体验额度或连接模型账户。${admin ? '<button type="button" class="hx-link" data-tv-connect>去连接模型账户</button>' : '请联系管理员在团队设置中连接。'}</p>` : ''}</fieldset>
      <div data-for="agent">
        <label class="hx-lb">负责路径（每行一个目录或文件，避免与其他任务冲突）<textarea name="owns" rows="2" placeholder="src/report/"></textarea></label>
        ${openTasks.length ? `<fieldset class="tv-deps-pick"><legend>依赖（这些任务完成后才开始）</legend>${openTasks.slice(0, 40).map(t => `<label><input type="checkbox" name="deps" value="${t.id}"> #${t.id} ${tvEsc(t.title)}</label>`).join('')}
          <label class="tv-hard"><input type="checkbox" name="hard"> 硬依赖：必须等真实产出，不能按协作约定先行</label></fieldset>` : ''}
        <label class="hx-lb">预计工时（分钟）<input name="est_min" type="number" min="5" max="10080" value="30"></label>
      </div>
      <div data-for="people">
        <label class="hx-lb">交付物<input name="deliverable" maxlength="500" placeholder="例如：核对后的报价单 1 份"></label>
        <label class="hx-lb">需要的角色或技能<input name="role" maxlength="120"></label>
        <label class="hx-lb">至少附件数<input name="need_files" type="number" min="0" max="10" value="0"></label>
        ${admin ? `<label class="hx-lb">审核人<select name="reviewer"><option value="">自动选择（不会是负责人本人）</option>${members}</select></label>` : ''}
      </div>
      <label class="hx-lb">优先级（1 最高）<input name="priority" type="number" min="1" max="9" value="5"></label>
    </details>
    <div class="hx-actions"><button type="submit" class="btn button primary">添加</button></div>
    <p class="hx-bad" role="alert" data-tv-err></p></form>`;
  const dlg = taskDialog(admin ? '新建任务' : '发起协助请求', html);
  const form = dlg.querySelector('form'), f = form.elements, err = form.querySelector('[data-tv-err]');
  const requestId = workspaceRequestId();
  let suggestTimer = 0, suggestSeq = 0;
  const mode = () => form.querySelector('[name=mode]:checked').value;
  function sync() {
    const agent = mode() === 'agent', current = f.assignee.value;
    form.querySelector('[data-for=agent]').hidden = !agent;
    form.querySelector('[data-for=people]').hidden = agent;
    f.assignee.innerHTML = admin ? (agent ? members : '<option value="">按技能和负载自动分配</option>' + members)
      : `<option value="${agent ? ctx.me.id : ''}">${agent ? tvEsc(ctx.members.find(x => x.id === ctx.me.id)?.name || '我') : '系统自动分配'}</option>`;
    if ([...f.assignee.options].some(o => o.value === current)) f.assignee.value = current;
    else if (agent) f.assignee.value = String(ctx.me.id);
    f.assignee.disabled = !admin;
    form.querySelector('[data-tv-owner-note]').textContent = admin ? '' : agent ? '成员新建的 AI 任务由本人负责。' : '提交后，系统按技能和负载分配负责人与审核人。';
    suggest();
  }
  function suggest() {
    clearTimeout(suggestTimer);
    const box = form.querySelector('[data-tv-suggest]'), seq = ++suggestSeq;
    if (mode() === 'agent' || f.assignee.value || !f.title.value.trim()) {
      box.textContent = mode() === 'auto' && f.assignee.value ? '保存后，AI 能完成的部分可能立即派给 AI 协助执行。' : '';
      return;
    }
    suggestTimer = setTimeout(async () => {
      try {
        const r = await ctx.io.get('/api/human/suggest?' + new URLSearchParams({title: f.title.value, detail: f.detail.value, role: f.role.value}));
        if (seq !== suggestSeq || !dlg.contains(box)) return;
        const n = id => ctx.members.find(m => m.id === id)?.name || '暂无';
        box.textContent = `建议负责人 ${n(r.assignee)}，审核人 ${n(r.reviewer)}。${r.reason || ''}` +
          (mode() === 'auto' ? ' 保存后，AI 能完成的部分可能立即派给 AI 协助执行。' : '');
      } catch (_) { if (seq === suggestSeq) box.textContent = ''; }
    }, 400);
  }
  form.querySelector('[data-tv-connect]')?.addEventListener('click', () => { dlg.close?.(); if (ctx.openModelSettings) ctx.openModelSettings(); else if (typeof location !== 'undefined') location.hash = 'settings'; });
  form.addEventListener('change', e => { if (e.target.name === 'mode' || e.target.name === 'assignee') sync(); });
  f.title.addEventListener('input', suggest);
  form.querySelector('[data-tv-paper]')?.addEventListener('click', () => { dlg.close(); ctx.openPaperWork(); });
  sync();
  form.onsubmit = async e => {
    e.preventDefault();
    const btn = form.querySelector('[type=submit]');
    if (btn.disabled) return;
    const lines = s => s.split('\n').map(x => x.trim()).filter(Boolean);
    const criteria = lines(f.criteria.value);
    err.textContent = '';
    if (!f.title.value.trim()) { err.textContent = '请填写任务目标'; f.title.focus(); return; }
    const m = mode();
    const body = m === 'agent'
      ? {request_id: requestId, title: f.title.value.trim(), detail: f.detail.value, accept: criteria.join('\n') || `完成「${f.title.value.trim()}」并提交成果`, assignee: +f.assignee.value || ctx.me.id,
        owns: lines(f.owns.value), deps: [...form.querySelectorAll('[name=deps]:checked')].map(x => +x.value), hard_deps: !!f.hard?.checked,
        est_min: +f.est_min.value || 30, priority: +f.priority.value || 5}
      : {request_id: requestId, execution_mode: m === 'web_ai' ? 'human' : m, title: f.title.value.trim(), detail: f.detail.value, criteria: criteria.join('\n'),
        deliverable: f.deliverable.value, role: f.role.value, need_files: +f.need_files.value || 0, priority: +f.priority.value || 5,
        due_ts: f.due.value ? new Date(f.due.value).getTime() / 1000 : null,
        ...(admin ? {assignee: f.assignee.value ? +f.assignee.value : null, reviewer: f.reviewer.value ? +f.reviewer.value : null} : {})};
    btn.disabled = true;
    btn.textContent = '正在创建…';
    try {
      const r = await ctx.io.post(m === 'agent' ? '/api/tasks' : '/api/human/tasks', body);
      if (m === 'web_ai' && r?.task?.id) {
        try { await ctx.io.post(`/api/human/tasks/${r.task.id}/web-ai`, {}); } catch (_) {}
      }
      dlg.close();
      ctx.done?.(r, m);
    } catch (x) {
      err.textContent = (x.message || '创建失败') + '。表单已保留，重试不会重复创建。';
    } finally { btn.disabled = false; btn.textContent = '添加'; }
  };
  f.title.focus();
  return dlg;
}

/* Plan adjustment. Each option states what changes, whether a model is called and what happens to
   started work. The calendar option previews first (dry_run) and applies only on confirmation. */
const PLAN_OPTIONS = [
  {key: 'schedule', title: '只调整时段（按成员日程排期）', model: '不调用模型', changes: '未开始任务的负责人、起止时段和冲突标记', started: '已开始、待验收和受阻的任务不改'},
  {key: 'recover', title: '接手卡住的任务', model: '不调用模型', changes: '把离线或长时间没有进展的任务改派给在线成员（改负责人）', started: '只处理异常任务，依赖、顺序和时段不变'},
  {key: 'dispatch', title: '平衡成员负载（AI 调度）', model: '调用模型，会产生费用', changes: '只改未开始任务的负责人，不新建或删除任务，不改依赖', started: '进行中和受阻任务保留原负责人'},
  {key: 'replan', title: '重排范围、顺序或依赖', model: '调用模型，会产生费用', changes: '未开始任务可能被拆分、合并或新增，负责人、顺序和依赖都可能改变', started: '进行中、待验收和受阻任务保留负责人与负责路径，只可能补充说明'},
];

function openPlanAdjust(ctx, preset) {
  if (ctx.research) {
    const dlg = taskDialog('重新安排', `<p>科研项目的排期跟随论文工作项和章节截止时间。在论文工作区可以按成员日程或截止时间排期；AI 调度会先生成提案，确认后才生效。</p>
      <div class="hx-actions"><button type="button" class="btn button primary" data-tv-paper>前往论文排期</button></div>`);
    dlg.querySelector('[data-tv-paper]').onclick = () => { dlg.close(); ctx.paperSchedule?.(); };
    return dlg;
  }
  const chosen = PLAN_OPTIONS.some(o => o.key === preset) ? preset : 'schedule';
  const html = `<p class="hx-muted">先选择要改什么。确认前会说明影响范围；单个任务换人请在任务详情里操作。</p>
    <div class="tv-plan" role="radiogroup" aria-label="调整方式">${PLAN_OPTIONS.map(o => `<label class="tv-mode"><input type="radio" name="plan" value="${o.key}" ${o.key === chosen ? 'checked' : ''}>
      <span><b>${o.title}</b><small>会改变：${o.changes}</small><small>${o.model} · ${o.started}</small></span></label>`).join('')}</div>
    <div data-plan-step></div>`;
  const dlg = taskDialog('重新安排', html, true);
  const step = dlg.querySelector('[data-plan-step]');
  let seq = 0;
  const name = id => ctx.members.find(m => m.id === id)?.name || '未分配';
  const selected = () => dlg.querySelector('[name=plan]:checked').value;
  async function show() {
    const key = selected(), cursor = ++seq;
    if (key === 'schedule') {
      step.innerHTML = '<p role="status" class="hx-muted">正在计算预览，不会写入任何任务…</p>';
      try {
        const r = await ctx.io.post('/api/schedules/apply', {dry_run: true});
        if (cursor !== seq) return;
        if (!r.uses_calendar) {
          step.innerHTML = `<p>团队还没有已保存的成员日程。应用后，${r.cleared || 0} 项未开始任务会清除原有排期，恢复按原规则领取。</p>
            <div class="hx-actions"><button type="button" class="btn button primary" data-plan-apply>应用</button></div><p role="alert" class="hx-bad"></p>`;
          return;
        }
        const rows = r.preview.map(p => {
          const owner = p.owner !== p.from_owner ? `${tvEsc(name(p.from_owner))} → <b>${tvEsc(name(p.owner))}</b>` : tvEsc(name(p.owner));
          const when = p.start ? tvTime(p.start) + ' – ' + tvTime(p.end) : '';
          const before = p.from_start ? tvTime(p.from_start) + ' – ' + tvTime(p.from_end) : '未排期';
          return `<tr><td>#${p.id} ${tvEsc(p.title)}</td><td>${owner}</td><td>${p.issue ? `<span class="hx-bad">${tvEsc(p.issue)}</span>` : before === when ? tvEsc(when) : `${tvEsc(before)} → <b>${tvEsc(when)}</b>`}</td></tr>`;
        }).join('');
        step.innerHTML = `<p>本次范围：${r.preview_total} 项未开始任务。可排入 ${r.scheduled} 项，${r.conflict_count} 项有冲突。${r.started_kept ? `已开始的 ${r.started_kept} 项保持不变。` : ''}</p>
          ${r.preview_total > r.preview.length ? `<p class="hx-muted" data-plan-truncated>仅显示前 ${r.preview.length} 项，共 ${r.preview_total} 项；应用时处理全部。</p>` : ''}
          ${rows ? `<div class="tv-preview" role="region" tabindex="0" aria-label="排期预览"><table><thead><tr><th scope="col">任务</th><th scope="col">负责人</th><th scope="col">时段或冲突</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="hx-muted">没有需要排期的未开始任务。</p>'}
          <div class="hx-actions"><button type="button" class="btn button primary" data-plan-apply ${rows ? '' : 'disabled'}>应用排期</button></div><p role="alert" class="hx-bad"></p>`;
      } catch (x) {
        if (cursor === seq) step.innerHTML = `<p role="alert" class="hx-bad">${tvEsc(x.message || '预览失败')}</p><button type="button" class="btn button ghost" data-plan-retry>重试</button>`;
      }
      return;
    }
    const o = PLAN_OPTIONS.find(x => x.key === key);
    let preview = '';
    step.innerHTML = '';
    if (key === 'dispatch') {
      try {
        const r = await ctx.io.post('/api/admin/dispatch', {dry_run: true});
        if (cursor !== seq) return;
        preview = r.moves?.length ? `<p class="hx-muted">规则估算会先移动：${r.moves.map(m => `#${m.task} ${tvEsc(m.from || '')} → ${tvEsc(m.to || '')}`).join('；')}。AI 可能给出不同结果。</p>`
          : '<p class="hx-muted">规则估算暂无需要移动的任务，AI 仍可能按技能调整。</p>';
      } catch (_) { preview = ''; }
    }
    if (cursor !== seq) return;
    step.innerHTML = `${preview}${key === 'replan' ? '<label class="hx-lb">补充说明（可选）<textarea name="note" rows="2" maxlength="2000" placeholder="例如：演示前只保留登录和下单流程"></textarea></label>' : ''}
      <div class="hx-actions"><button type="button" class="btn button primary" data-plan-apply>${{recover: '立即检查并接手', dispatch: '开始 AI 调度', replan: '开始重排'}[key]}</button></div>
      <p class="hx-muted">${o.model}。</p><p role="alert" class="hx-bad"></p>`;
  }
  async function apply(btn) {
    const key = selected(), alert = step.querySelector('[role=alert]');
    btn.disabled = true; alert.textContent = '';
    try {
      if (key === 'schedule') {
        const r = await ctx.io.post('/api/schedules/apply', {});
        dlg.close();
        ctx.toast(r.uses_calendar ? `已排期 ${r.scheduled} 项，${r.conflict_count} 项需要调整` : '已清除日程排期，恢复按原规则领取', 'ok');
      } else if (key === 'recover') {
        const r = await ctx.io.post('/api/admin/recover', {});
        dlg.close();
        ctx.toast(r.moves?.length ? `已为 ${r.moves.length} 个任务换人` : r.waiting?.length ? `${r.waiting.length} 个异常任务暂无合适接手人` : '检查完成，暂无卡住的任务', r.moves?.length ? 'ok' : '');
      } else {
        const r = await ctx.io.post('/api/admin/' + key, key === 'replan' ? {note: step.querySelector('[name=note]').value} : {});
        if (!r.job_id) throw Error(r.error || '未能开始');
        dlg.close();
        ctx.toast(key === 'replan' ? '重排已开始，完成后任务清单会更新' : 'AI 调度已开始，完成后任务清单会更新');
        const j = await ctx.io.waitJob(r.job_id, key);
        ctx.toast(j?.state === 'done' ? (key === 'replan' ? '已重新安排' : '已重新安排') : '未完成：' + ((j?.result || {}).error || 'AI 暂时没有回应，请稍后重试'), j?.state === 'done' ? 'ok' : 'bad');
      }
      await ctx.refresh?.();
    } catch (x) {
      if (dlg.open && step.contains(alert)) { alert.textContent = (x.message || '操作失败') + '。本次调整没有写入。'; btn.disabled = false; }
      else ctx.toast(x.message || '操作失败', 'bad');
    }
  }
  dlg.querySelector('.tv-plan').addEventListener('change', show);
  step.addEventListener('click', e => {
    if (e.target.closest('[data-plan-retry]')) return show();
    const btn = e.target.closest('[data-plan-apply]');
    if (btn && !btn.disabled) apply(btn);
  });
  show();
  dlg.querySelector('[name=plan]:checked').focus();
  return dlg;
}

/* 消息操作菜单：弹层改为固定定位，避免被滚动的对话区裁掉；下方空间不足时向上展开，滚动时收起。 */
if (typeof document !== 'undefined' && document.addEventListener) {
  document.addEventListener('toggle', e => {
    const menu = e.target;
    if (!menu.classList?.contains('msg-menu') || !menu.open) return;
    const items = menu.querySelector('.msg-menu-items'), at = menu.querySelector('summary').getBoundingClientRect();
    items.style.position = 'fixed';
    items.style.right = 'auto';
    const h = items.offsetHeight, w = items.offsetWidth;
    items.style.top = (at.bottom + 4 + h <= innerHeight ? at.bottom + 4 : Math.max(4, at.top - 4 - h)) + 'px';
    items.style.left = Math.max(4, Math.min(innerWidth - w - 4, at.right - w)) + 'px';
  }, true);
  document.addEventListener('scroll', e => {
    document.querySelectorAll('.msg-menu[open]').forEach(m => { if (!m.contains(e.target)) m.open = false; });
  }, true);
}
;
function focusWorkspaceSection(section) {
  const heading = [...section.querySelectorAll('h1,h2,h3')].find(el => el.getClientRects().length) || section;
  heading.tabIndex = -1;
  heading.dataset.workspaceFocus = section.id;
  heading.focus({preventScroll: true});
}

function workspaceSection(id, focus = true) {
  const section = document.getElementById(id);
  if (!section?.getClientRects().length) return false;
  if (focus) focusWorkspaceSection(section);
  section.scrollIntoView({block: 'start', behavior: 'instant'});
  return true;
}

function installWorkspaceNavigation(header, allowed) {
  const resize = () => document.documentElement.style.setProperty('--workspace-offset', Math.ceil(header.offsetHeight + 10) + 'px');
  new ResizeObserver(resize).observe(header);
  resize();
  function jump() {
    const id = location.hash.slice(1);
    if (allowed.includes(id)) {
      resize();
      workspaceSection(id, false);
    }
  }
  addEventListener('hashchange', jump);
  header.addEventListener('click', e => {
    const link = e.target.closest('[data-workspace-section]');
    if (!link || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const id = link.hash.slice(1);
    resize();
    if (allowed.includes(id) && workspaceSection(id)) {
      e.preventDefault();
      if (location.hash !== link.hash) {
        history.pushState(null, '', link.hash);
        dispatchEvent(new HashChangeEvent('hashchange'));
      }
    }
  });
  return jump;
}

const workspaceTodoKinds = new Set(['task_confirm', 'human_task', 'human_review', 'agent_result', 'upcoming',
  'issue', 'issue_confirm', 'paper_review', 'contract', 'agent_stuck']);

/* 待办计数：actionable 与首屏「需要我处理」（hub/tasks.py _my_todo_count）同口径，不含 upcoming */
function workspaceTodoCounts(items) {
  const list = (items || []).filter(item => workspaceTodoKinds.has(item.kind));
  const upcoming = list.filter(item => item.kind === 'upcoming').length;
  return {actionable: list.length - upcoming, upcoming, total: list.length};
}

/* 今天建议先做 → 待办：先按 key（项目:类型:编号）精确匹配，再按同项目同标题，最后才模糊匹配 */
function workspacePlanMatch(p, items) {
  if (!p) return null;
  const list = items || [];
  return (p.key && list.find(it => it.key === p.key)) ||
    list.find(it => it.title === p.title && (!p.project || it.project === p.project)) ||
    list.find(it => it.title && p.title && it.title.includes(p.title)) || null;
}

async function resolveWorkspaceTodo(item, scope, read) {
  if (!scope || item.team_id !== scope.team || item.member_id !== scope.member || item.project_id !== scope.project ||
      !workspaceTodoKinds.has(item.kind) || !Number.isSafeInteger(item.id) || item.id <= 0) {
    throw Error('当前账号或项目与这项待办不匹配');
  }
  const fresh = await read('/api/me/todo?target=' + encodeURIComponent(item.kind + ':' + item.id));
  if (fresh.team_id !== scope.team || fresh.me?.id !== scope.member || fresh.project_id !== scope.project ||
      fresh.item?.kind !== item.kind || fresh.item?.id !== item.id || fresh.item?.project_id !== scope.project ||
      fresh.item?.team_id !== scope.team || fresh.item?.member_id !== scope.member) {
    throw Error('当前账号或项目与这项待办不匹配');
  }
  return fresh.item;
}

function installWorkspaceTodo({scope, read, open, batch, notice, esc}) {
  const dialog = document.createElement('dialog');
  dialog.className = 'workspace-todo';
  dialog.setAttribute('aria-labelledby', 'workspace-todo-title');
  dialog.innerHTML = '<div class="workspace-todo-head"><h2 id="workspace-todo-title">我的待办</h2><button type="button" class="btn button ghost" data-todo-close>关闭</button></div><div data-todo-body></div>';
  document.body.appendChild(dialog);
  const body = dialog.querySelector('[data-todo-body]');
  let serial = 0, trigger;
  dialog.querySelector('[data-todo-close]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    if (!dialog.open) { serial++; trigger?.focus({preventScroll: true}); }
  });

  async function load() {
    const cursor = ++serial, context = scope();
    body.innerHTML = '<p role="status">正在读取我的待办…</p>';
    try {
      const data = await read('/api/me/todo');
      const current = scope();
      if (!dialog.open || cursor !== serial) return;
      if (!context || current?.team !== context.team || current.member !== context.member || current.project !== context.project ||
          data.team_id !== context.team || data.me?.id !== context.member || data.project_id !== context.project) {
        throw Error('工作区已切换，请重新打开我的待办');
      }
      const allItems = data.items.filter(item => workspaceTodoKinds.has(item.kind) &&
        item.team_id === context.team && item.member_id === context.member);
      const curItems = allItems.filter(item => item.project_id === context.project);
      /* 计数口径与首屏「需要我处理」一致：不含「即将到期」，后者单独标注 */
      const scopeLabel = list => { const c = workspaceTodoCounts(list); return c.actionable + (c.upcoming ? ` · 即将到期 ${c.upcoming}` : ''); };
      let scopeMode = 'current';
      let queryText = '', kindFilter = '', groupDupes = true, isComposing = false;

      const openOne = async item => {
        dialog.close();
        try { await open(item); }
        catch (error) { notice(error.message || '暂时无法打开待办'); }
      };

      const confirmations = curItems.filter(item => item.kind === 'task_confirm');
      const count = data.counts.total + data.counts.upcoming;
      const plan = data.plan?.items?.length ? `<section class="todo-plan" aria-label="今天建议先做"><h3>今天建议先做</h3><ol>${data.plan.items.map((x, idx) =>
        `<li><button type="button" class="btn button ghost" data-plan-idx="${idx}"><strong>${esc(x.title)}</strong><span>${esc([x.project, x.reason].filter(Boolean).join(' · '))}</span></button></li>`).join('')}</ol></section>` : '';
      const preps = data.twin?.preps?.length ? `<section class="todo-plan" aria-label="开工准备包"><h3>开工准备包</h3><ol>${data.twin.preps.map(x =>
        `<li><button type="button" class="btn button ghost" data-prep="${esc(x.project)}:${Number(x.task_id)}">任务 #${Number(x.task_id)} 的准备包</button></li>`).join('')}</ol></section>` : '';
      const kindNames = {task_confirm: '分工确认', human_task: '人员任务', human_review: '待审核', agent_result: 'Agent成果', issue: rdActive?'协作问题 · 只读':'待答复问题', issue_confirm: rdActive?'已答复 · 只读':'问题确认', paper_review: '论文审核', contract: '前提约定', agent_stuck: '卡住任务', upcoming: '即将到期'};
      const allKinds = [...new Set(allItems.map(i => i.kind))];

      body.innerHTML = `<div class="hx-filters" role="tablist" aria-label="待办范围" style="margin-bottom:8px">
          <button type="button" role="tab" class="hx-chip on" aria-selected="true" data-todo-scope="current">当前项目（${scopeLabel(curItems)}）</button>
          <button type="button" role="tab" class="hx-chip" aria-selected="false" data-todo-scope="all">全团队（${scopeLabel(allItems)}）</button>
        </div>
        ${plan}${preps}${data.errors?.length ? '<p role="status">部分项目待办暂不可用。</p>' : ''}
        ${count > allItems.length ? `<p class="sub quiet">显示前 ${allItems.length} 项，共 ${count} 项。</p>` : ''}
        <div class="hx-bar" style="margin:8px 0">
          <input type="search" data-todo-q placeholder="按标题、项目或任务号搜索" value="" aria-label="搜索待办">
          ${allKinds.length > 1 ? `<select data-todo-kind aria-label="按类型筛选"><option value="">全部类型</option>${allKinds.map(k => `<option value="${esc(k)}">${esc(kindNames[k] || k)}</option>`).join('')}</select>` : ''}
          <label class="hx-inline"><input type="checkbox" data-todo-group checked> 合并同任务问题</label>
        </div>
        ${confirmations.length > 1 ? `<button type="button" class="btn button ghost" data-todo-batch>批量确认当前项目（${confirmations.length} 项）</button>` : ''}
        <div data-todo-list-host></div>`;

      const listHost = body.querySelector('[data-todo-list-host]');
      const updateScopeTabs = () => {
        body.querySelectorAll('[data-todo-scope]').forEach(btn => {
          const active = btn.dataset.todoScope === scopeMode;
          btn.classList.toggle('on', active);
          btn.setAttribute('aria-selected', String(active));
        });
      };

      const renderList = () => {
        updateScopeTabs();
        const base = scopeMode === 'current' ? curItems : allItems;
        const q = queryText.trim().toLowerCase();
        const filtered = base.filter(item => {
          if (kindFilter && item.kind !== kindFilter) return false;
          if (q && !`${item.title || ''} ${item.project || ''} ${item.label || ''} ${item.action || ''} #${item.id || ''}`.toLowerCase().includes(q)) return false;
          return true;
        });

        // Group repeated issues referencing the same task (#123) when groupDupes is on
        const renderEntries = [];
        const issueGroups = new Map();
        filtered.forEach(item => {
          const m = groupDupes && (item.kind === 'issue' || item.kind === 'issue_confirm') && String(item.title || '').match(/#(\d+)/);
          if (m) {
            const gkey = `${item.project_id}:${m[1]}`;
            if (!issueGroups.has(gkey)) {
              const grp = {isGroup: true, taskNo: m[1], project: item.project, items: []};
              issueGroups.set(gkey, grp);
              renderEntries.push(grp);
            }
            issueGroups.get(gkey).items.push(item);
          } else {
            renderEntries.push({isGroup: false, item});
          }
        });

        listHost.innerHTML = renderEntries.length ? '<ul class="workspace-todo-list">' + renderEntries.map(entry => {
          if (entry.isGroup && entry.items.length > 1) {
            return `<li><details class="todo-plan"><summary><strong>任务 #${esc(entry.taskNo)} 相关问题（${entry.items.length} 条）</strong> <span class="sub quiet">${esc(entry.project || '')}</span></summary><ul class="workspace-todo-list">${entry.items.map(it => {
              const idx = allItems.indexOf(it);
              return `<li><button type="button" class="btn button ghost" data-todo-item="${idx}"><strong>${esc(it.title)}</strong><span>${esc([it.label, it.overdue ? '已逾期' : ''].filter(Boolean).join(' · '))}</span><span>${esc(it.action)}</span></button></li>`;
            }).join('')}</ul></details></li>`;
          }
          const it = entry.isGroup ? entry.items[0] : entry.item;
          const idx = allItems.indexOf(it);
          return `<li><button type="button" class="btn button ghost" data-todo-item="${idx}"><strong>${esc(it.title)}</strong><span>${esc([it.project, it.label, it.overdue ? '已逾期' : ''].filter(Boolean).join(' · '))}</span><span>${esc(it.action)}</span></button></li>`;
        }).join('') + '</ul>' : (base.length ? '<p class="sub quiet">没有符合筛选条件的待办。</p>' : (scopeMode === 'current' && allItems.length ? `<p class="sub quiet">当前项目暂无待办，团队内其他项目共有 ${allItems.length} 项待办。<button type="button" class="hx-link" data-todo-scope-jump="all">查看全团队待办</button></p>` : '<p>暂无待办。</p>'));

        listHost.querySelector('[data-todo-scope-jump]')?.addEventListener('click', () => { scopeMode = 'all'; renderList(); });
        listHost.querySelectorAll('[data-todo-item]').forEach(button => button.onclick = () => openOne(allItems[Number(button.dataset.todoItem)]));
      };

      body.querySelectorAll('[data-todo-scope]').forEach(btn => btn.onclick = () => { scopeMode = btn.dataset.todoScope; renderList(); });
      const qInput = body.querySelector('[data-todo-q]');
      if (qInput) {
        qInput.addEventListener('compositionstart', () => { isComposing = true; });
        qInput.addEventListener('compositionend', () => { isComposing = false; queryText = qInput.value; renderList(); });
        qInput.addEventListener('input', e => { if (isComposing || e.isComposing) return; queryText = qInput.value; renderList(); });
      }
      body.querySelector('[data-todo-kind]')?.addEventListener('change', e => { kindFilter = e.target.value; renderList(); });
      body.querySelector('[data-todo-group]')?.addEventListener('change', e => { groupDupes = e.target.checked; renderList(); });
      body.querySelectorAll('[data-plan-idx]').forEach(btn => btn.onclick = async () => {
        const p = data.plan?.items?.[Number(btn.dataset.planIdx)];
        if (!p) return;
        const matched = workspacePlanMatch(p, allItems);
        if (matched) return openOne(matched);
        if (p.link && typeof location !== 'undefined' && /^\/app\?/.test(p.link) && location.pathname === '/app') { dialog.close(); location.assign(p.link); return; }
        notice('未在当前待办中找到对应项，请在下方列表查看');
      });
      body.querySelector('[data-todo-batch]')?.addEventListener('click', () => {
        body.innerHTML = `<form><h3>确认放行 ${confirmations.length} 项分工</h3>
          <p>项目 ${esc(confirmations[0].project)}。确认后，对应任务可按项目规则开始执行。</p>
          <ol class="workspace-todo-list">${confirmations.map(item => `<li>#${item.id} ${esc(item.title)}</li>`).join('')}</ol>
          <div class="workspace-todo-actions"><button type="submit" class="btn button primary">确认放行</button><button type="button" class="btn button ghost" data-back>返回待办</button></div>
          <p role="alert"></p></form>`;
        body.querySelector('[data-back]').onclick = load;
        body.querySelector('form').onsubmit = async e => {
          e.preventDefault();
          const button = e.target.querySelector('[type=submit]');
          if (button.disabled) return;
          button.disabled = true;
          try {
            const now = scope();
            if (now?.team !== context.team || now.member !== context.member || now.project !== context.project) throw Error('工作区已切换，请重新确认清单');
            const result = await batch(confirmations.map(item => item.id));
            notice(`已确认 ${result.confirmed} 项分工`, 'ok');
            if (dialog.open) await load();
          } catch (error) { e.target.querySelector('[role=alert]').textContent = error.message; }
          finally { button.disabled = false; }
        };
        body.querySelector('[data-back]').focus();
      });
      renderList();
    } catch (error) {
      if (!dialog.open || cursor !== serial) return;
      body.innerHTML = `<p role="alert">${esc(error.message || '暂时无法读取待办')}</p><button type="button" class="btn button ghost">重试</button>`;
      body.querySelector('button').onclick = load;
    }
  }
  document.addEventListener('click', e => {
    const button = e.target.closest('[data-workspace-todo]');
    if (!button || button.disabled || dialog.open) return;
    trigger = button;
    dialog.showModal();
    load();
  });
}

/* 第 08 步：与网页一致，按「任务视图 / 交付 / 团队设置」三组显示；原分页编号与深链接不变。 */
const TOOL_GROUPS = [['任务视图', ['activity', 'humans', 'orch', 'schedule']], ['交付', ['library', 'code', 'project-tools', 'engine', 'forge', 'memory']],
  ['团队设置', ['team', 'usage', 'connection', 'design', 'settings']]];
function toolGroupOf(id) { return (TOOL_GROUPS.find(([, ids]) => ids.includes(id)) || ['其他'])[0]; }
function toolGroupsHtml(tabs, tabHtml) {
  const groups = [...TOOL_GROUPS.map(([label]) => label), '其他'].map(label => [label, tabs.filter(t => toolGroupOf(t[0]) === label)]).filter(([, list]) => list.length);
  return groups.map(([label, list]) => `<div class="tool-group" role="presentation" data-tool-group="${label}"><span class="tool-group-label" aria-hidden="true">${label}</span>${list.map(tabHtml).join('')}</div>`).join('');
}
;
/*!
  Highlight.js v11.11.1 (git: 08cb242e7d)
  (c) 2006-2024 Josh Goebel <hello@joshgoebel.com> and other contributors
  License: BSD-3-Clause
 */
var hljs=function(){"use strict";function e(n){
return n instanceof Map?n.clear=n.delete=n.set=()=>{
throw Error("map is read-only")}:n instanceof Set&&(n.add=n.clear=n.delete=()=>{
throw Error("set is read-only")
}),Object.freeze(n),Object.getOwnPropertyNames(n).forEach((t=>{
const a=n[t],i=typeof a;"object"!==i&&"function"!==i||Object.isFrozen(a)||e(a)
})),n}class n{constructor(e){
void 0===e.data&&(e.data={}),this.data=e.data,this.isMatchIgnored=!1}
ignoreMatch(){this.isMatchIgnored=!0}}function t(e){
return e.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#x27;")
}function a(e,...n){const t=Object.create(null);for(const n in e)t[n]=e[n]
;return n.forEach((e=>{for(const n in e)t[n]=e[n]})),t}const i=e=>!!e.scope
;class r{constructor(e,n){
this.buffer="",this.classPrefix=n.classPrefix,e.walk(this)}addText(e){
this.buffer+=t(e)}openNode(e){if(!i(e))return;const n=((e,{prefix:n})=>{
if(e.startsWith("language:"))return e.replace("language:","language-")
;if(e.includes(".")){const t=e.split(".")
;return[`${n}${t.shift()}`,...t.map(((e,n)=>`${e}${"_".repeat(n+1)}`))].join(" ")
}return`${n}${e}`})(e.scope,{prefix:this.classPrefix});this.span(n)}
closeNode(e){i(e)&&(this.buffer+="</span>")}value(){return this.buffer}span(e){
this.buffer+=`<span class="${e}">`}}const s=(e={})=>{const n={children:[]}
;return Object.assign(n,e),n};class o{constructor(){
this.rootNode=s(),this.stack=[this.rootNode]}get top(){
return this.stack[this.stack.length-1]}get root(){return this.rootNode}add(e){
this.top.children.push(e)}openNode(e){const n=s({scope:e})
;this.add(n),this.stack.push(n)}closeNode(){
if(this.stack.length>1)return this.stack.pop()}closeAllNodes(){
for(;this.closeNode(););}toJSON(){return JSON.stringify(this.rootNode,null,4)}
walk(e){return this.constructor._walk(e,this.rootNode)}static _walk(e,n){
return"string"==typeof n?e.addText(n):n.children&&(e.openNode(n),
n.children.forEach((n=>this._walk(e,n))),e.closeNode(n)),e}static _collapse(e){
"string"!=typeof e&&e.children&&(e.children.every((e=>"string"==typeof e))?e.children=[e.children.join("")]:e.children.forEach((e=>{
o._collapse(e)})))}}class l extends o{constructor(e){super(),this.options=e}
addText(e){""!==e&&this.add(e)}startScope(e){this.openNode(e)}endScope(){
this.closeNode()}__addSublanguage(e,n){const t=e.root
;n&&(t.scope="language:"+n),this.add(t)}toHTML(){
return new r(this,this.options).value()}finalize(){
return this.closeAllNodes(),!0}}function c(e){
return e?"string"==typeof e?e:e.source:null}function d(e){return b("(?=",e,")")}
function g(e){return b("(?:",e,")*")}function u(e){return b("(?:",e,")?")}
function b(...e){return e.map((e=>c(e))).join("")}function m(...e){const n=(e=>{
const n=e[e.length-1]
;return"object"==typeof n&&n.constructor===Object?(e.splice(e.length-1,1),n):{}
})(e);return"("+(n.capture?"":"?:")+e.map((e=>c(e))).join("|")+")"}
function p(e){return RegExp(e.toString()+"|").exec("").length-1}
const _=/\[(?:[^\\\]]|\\.)*\]|\(\??|\\([1-9][0-9]*)|\\./
;function h(e,{joinWith:n}){let t=0;return e.map((e=>{t+=1;const n=t
;let a=c(e),i="";for(;a.length>0;){const e=_.exec(a);if(!e){i+=a;break}
i+=a.substring(0,e.index),
a=a.substring(e.index+e[0].length),"\\"===e[0][0]&&e[1]?i+="\\"+(Number(e[1])+n):(i+=e[0],
"("===e[0]&&t++)}return i})).map((e=>`(${e})`)).join(n)}
const f="[a-zA-Z]\\w*",E="[a-zA-Z_]\\w*",y="\\b\\d+(\\.\\d+)?",w="(-?)(\\b0[xX][a-fA-F0-9]+|(\\b\\d+(\\.\\d*)?|\\.\\d+)([eE][-+]?\\d+)?)",v="\\b(0b[01]+)",N={
begin:"\\\\[\\s\\S]",relevance:0},k={scope:"string",begin:"'",end:"'",
illegal:"\\n",contains:[N]},x={scope:"string",begin:'"',end:'"',illegal:"\\n",
contains:[N]},O=(e,n,t={})=>{const i=a({scope:"comment",begin:e,end:n,
contains:[]},t);i.contains.push({scope:"doctag",
begin:"[ ]*(?=(TODO|FIXME|NOTE|BUG|OPTIMIZE|HACK|XXX):)",
end:/(TODO|FIXME|NOTE|BUG|OPTIMIZE|HACK|XXX):/,excludeBegin:!0,relevance:0})
;const r=m("I","a","is","so","us","to","at","if","in","it","on",/[A-Za-z]+['](d|ve|re|ll|t|s|n)/,/[A-Za-z]+[-][a-z]+/,/[A-Za-z][a-z]{2,}/)
;return i.contains.push({begin:b(/[ ]+/,"(",r,/[.]?[:]?([.][ ]|[ ])/,"){3}")}),i
},M=O("//","$"),A=O("/\\*","\\*/"),S=O("#","$");var C=Object.freeze({
__proto__:null,APOS_STRING_MODE:k,BACKSLASH_ESCAPE:N,BINARY_NUMBER_MODE:{
scope:"number",begin:v,relevance:0},BINARY_NUMBER_RE:v,COMMENT:O,
C_BLOCK_COMMENT_MODE:A,C_LINE_COMMENT_MODE:M,C_NUMBER_MODE:{scope:"number",
begin:w,relevance:0},C_NUMBER_RE:w,END_SAME_AS_BEGIN:e=>Object.assign(e,{
"on:begin":(e,n)=>{n.data._beginMatch=e[1]},"on:end":(e,n)=>{
n.data._beginMatch!==e[1]&&n.ignoreMatch()}}),HASH_COMMENT_MODE:S,IDENT_RE:f,
MATCH_NOTHING_RE:/\b\B/,METHOD_GUARD:{begin:"\\.\\s*"+E,relevance:0},
NUMBER_MODE:{scope:"number",begin:y,relevance:0},NUMBER_RE:y,
PHRASAL_WORDS_MODE:{
begin:/\b(a|an|the|are|I'm|isn't|don't|doesn't|won't|but|just|should|pretty|simply|enough|gonna|going|wtf|so|such|will|you|your|they|like|more)\b/
},QUOTE_STRING_MODE:x,REGEXP_MODE:{scope:"regexp",begin:/\/(?=[^/\n]*\/)/,
end:/\/[gimuy]*/,contains:[N,{begin:/\[/,end:/\]/,relevance:0,contains:[N]}]},
RE_STARTERS_RE:"!|!=|!==|%|%=|&|&&|&=|\\*|\\*=|\\+|\\+=|,|-|-=|/=|/|:|;|<<|<<=|<=|<|===|==|=|>>>=|>>=|>=|>>>|>>|>|\\?|\\[|\\{|\\(|\\^|\\^=|\\||\\|=|\\|\\||~",
SHEBANG:(e={})=>{const n=/^#![ ]*\//
;return e.binary&&(e.begin=b(n,/.*\b/,e.binary,/\b.*/)),a({scope:"meta",begin:n,
end:/$/,relevance:0,"on:begin":(e,n)=>{0!==e.index&&n.ignoreMatch()}},e)},
TITLE_MODE:{scope:"title",begin:f,relevance:0},UNDERSCORE_IDENT_RE:E,
UNDERSCORE_TITLE_MODE:{scope:"title",begin:E,relevance:0}});function T(e,n){
"."===e.input[e.index-1]&&n.ignoreMatch()}function R(e,n){
void 0!==e.className&&(e.scope=e.className,delete e.className)}function D(e,n){
n&&e.beginKeywords&&(e.begin="\\b("+e.beginKeywords.split(" ").join("|")+")(?!\\.)(?=\\b|\\s)",
e.__beforeBegin=T,e.keywords=e.keywords||e.beginKeywords,delete e.beginKeywords,
void 0===e.relevance&&(e.relevance=0))}function I(e,n){
Array.isArray(e.illegal)&&(e.illegal=m(...e.illegal))}function L(e,n){
if(e.match){
if(e.begin||e.end)throw Error("begin & end are not supported with match")
;e.begin=e.match,delete e.match}}function B(e,n){
void 0===e.relevance&&(e.relevance=1)}const $=(e,n)=>{if(!e.beforeMatch)return
;if(e.starts)throw Error("beforeMatch cannot be used with starts")
;const t=Object.assign({},e);Object.keys(e).forEach((n=>{delete e[n]
})),e.keywords=t.keywords,e.begin=b(t.beforeMatch,d(t.begin)),e.starts={
relevance:0,contains:[Object.assign(t,{endsParent:!0})]
},e.relevance=0,delete t.beforeMatch
},F=["of","and","for","in","not","or","if","then","parent","list","value"]
;function z(e,n,t="keyword"){const a=Object.create(null)
;return"string"==typeof e?i(t,e.split(" ")):Array.isArray(e)?i(t,e):Object.keys(e).forEach((t=>{
Object.assign(a,z(e[t],n,t))})),a;function i(e,t){
n&&(t=t.map((e=>e.toLowerCase()))),t.forEach((n=>{const t=n.split("|")
;a[t[0]]=[e,j(t[0],t[1])]}))}}function j(e,n){
return n?Number(n):(e=>F.includes(e.toLowerCase()))(e)?0:1}const U={},P=e=>{
console.error(e)},K=(e,...n)=>{console.log("WARN: "+e,...n)},q=(e,n)=>{
U[`${e}/${n}`]||(console.log(`Deprecated as of ${e}. ${n}`),U[`${e}/${n}`]=!0)
},H=Error();function G(e,n,{key:t}){let a=0;const i=e[t],r={},s={}
;for(let e=1;e<=n.length;e++)s[e+a]=i[e],r[e+a]=!0,a+=p(n[e-1])
;e[t]=s,e[t]._emit=r,e[t]._multi=!0}function Z(e){(e=>{
e.scope&&"object"==typeof e.scope&&null!==e.scope&&(e.beginScope=e.scope,
delete e.scope)})(e),"string"==typeof e.beginScope&&(e.beginScope={
_wrap:e.beginScope}),"string"==typeof e.endScope&&(e.endScope={_wrap:e.endScope
}),(e=>{if(Array.isArray(e.begin)){
if(e.skip||e.excludeBegin||e.returnBegin)throw P("skip, excludeBegin, returnBegin not compatible with beginScope: {}"),
H
;if("object"!=typeof e.beginScope||null===e.beginScope)throw P("beginScope must be object"),
H;G(e,e.begin,{key:"beginScope"}),e.begin=h(e.begin,{joinWith:""})}})(e),(e=>{
if(Array.isArray(e.end)){
if(e.skip||e.excludeEnd||e.returnEnd)throw P("skip, excludeEnd, returnEnd not compatible with endScope: {}"),
H
;if("object"!=typeof e.endScope||null===e.endScope)throw P("endScope must be object"),
H;G(e,e.end,{key:"endScope"}),e.end=h(e.end,{joinWith:""})}})(e)}function W(e){
function n(n,t){
return RegExp(c(n),"m"+(e.case_insensitive?"i":"")+(e.unicodeRegex?"u":"")+(t?"g":""))
}class t{constructor(){
this.matchIndexes={},this.regexes=[],this.matchAt=1,this.position=0}
addRule(e,n){
n.position=this.position++,this.matchIndexes[this.matchAt]=n,this.regexes.push([n,e]),
this.matchAt+=p(e)+1}compile(){0===this.regexes.length&&(this.exec=()=>null)
;const e=this.regexes.map((e=>e[1]));this.matcherRe=n(h(e,{joinWith:"|"
}),!0),this.lastIndex=0}exec(e){this.matcherRe.lastIndex=this.lastIndex
;const n=this.matcherRe.exec(e);if(!n)return null
;const t=n.findIndex(((e,n)=>n>0&&void 0!==e)),a=this.matchIndexes[t]
;return n.splice(0,t),Object.assign(n,a)}}class i{constructor(){
this.rules=[],this.multiRegexes=[],
this.count=0,this.lastIndex=0,this.regexIndex=0}getMatcher(e){
if(this.multiRegexes[e])return this.multiRegexes[e];const n=new t
;return this.rules.slice(e).forEach((([e,t])=>n.addRule(e,t))),
n.compile(),this.multiRegexes[e]=n,n}resumingScanAtSamePosition(){
return 0!==this.regexIndex}considerAll(){this.regexIndex=0}addRule(e,n){
this.rules.push([e,n]),"begin"===n.type&&this.count++}exec(e){
const n=this.getMatcher(this.regexIndex);n.lastIndex=this.lastIndex
;let t=n.exec(e)
;if(this.resumingScanAtSamePosition())if(t&&t.index===this.lastIndex);else{
const n=this.getMatcher(0);n.lastIndex=this.lastIndex+1,t=n.exec(e)}
return t&&(this.regexIndex+=t.position+1,
this.regexIndex===this.count&&this.considerAll()),t}}
if(e.compilerExtensions||(e.compilerExtensions=[]),
e.contains&&e.contains.includes("self"))throw Error("ERR: contains `self` is not supported at the top-level of a language.  See documentation.")
;return e.classNameAliases=a(e.classNameAliases||{}),function t(r,s){const o=r
;if(r.isCompiled)return o
;[R,L,Z,$].forEach((e=>e(r,s))),e.compilerExtensions.forEach((e=>e(r,s))),
r.__beforeBegin=null,[D,I,B].forEach((e=>e(r,s))),r.isCompiled=!0;let l=null
;return"object"==typeof r.keywords&&r.keywords.$pattern&&(r.keywords=Object.assign({},r.keywords),
l=r.keywords.$pattern,
delete r.keywords.$pattern),l=l||/\w+/,r.keywords&&(r.keywords=z(r.keywords,e.case_insensitive)),
o.keywordPatternRe=n(l,!0),
s&&(r.begin||(r.begin=/\B|\b/),o.beginRe=n(o.begin),r.end||r.endsWithParent||(r.end=/\B|\b/),
r.end&&(o.endRe=n(o.end)),
o.terminatorEnd=c(o.end)||"",r.endsWithParent&&s.terminatorEnd&&(o.terminatorEnd+=(r.end?"|":"")+s.terminatorEnd)),
r.illegal&&(o.illegalRe=n(r.illegal)),
r.contains||(r.contains=[]),r.contains=[].concat(...r.contains.map((e=>(e=>(e.variants&&!e.cachedVariants&&(e.cachedVariants=e.variants.map((n=>a(e,{
variants:null},n)))),e.cachedVariants?e.cachedVariants:Q(e)?a(e,{
starts:e.starts?a(e.starts):null
}):Object.isFrozen(e)?a(e):e))("self"===e?r:e)))),r.contains.forEach((e=>{t(e,o)
})),r.starts&&t(r.starts,s),o.matcher=(e=>{const n=new i
;return e.contains.forEach((e=>n.addRule(e.begin,{rule:e,type:"begin"
}))),e.terminatorEnd&&n.addRule(e.terminatorEnd,{type:"end"
}),e.illegal&&n.addRule(e.illegal,{type:"illegal"}),n})(o),o}(e)}function Q(e){
return!!e&&(e.endsWithParent||Q(e.starts))}class X extends Error{
constructor(e,n){super(e),this.name="HTMLInjectionError",this.html=n}}
const V=t,J=a,Y=Symbol("nomatch"),ee=t=>{
const a=Object.create(null),i=Object.create(null),r=[];let s=!0
;const o="Could not find the language '{}', did you forget to load/include a language module?",c={
disableAutodetect:!0,name:"Plain text",contains:[]};let p={
ignoreUnescapedHTML:!1,throwUnescapedHTML:!1,noHighlightRe:/^(no-?highlight)$/i,
languageDetectRe:/\blang(?:uage)?-([\w-]+)\b/i,classPrefix:"hljs-",
cssSelector:"pre code",languages:null,__emitter:l};function _(e){
return p.noHighlightRe.test(e)}function h(e,n,t){let a="",i=""
;"object"==typeof n?(a=e,
t=n.ignoreIllegals,i=n.language):(q("10.7.0","highlight(lang, code, ...args) has been deprecated."),
q("10.7.0","Please use highlight(code, options) instead.\nhttps://github.com/highlightjs/highlight.js/issues/2277"),
i=e,a=n),void 0===t&&(t=!0);const r={code:a,language:i};O("before:highlight",r)
;const s=r.result?r.result:f(r.language,r.code,t)
;return s.code=r.code,O("after:highlight",s),s}function f(e,t,i,r){
const l=Object.create(null);function c(){if(!O.keywords)return void A.addText(S)
;let e=0;O.keywordPatternRe.lastIndex=0;let n=O.keywordPatternRe.exec(S),t=""
;for(;n;){t+=S.substring(e,n.index)
;const i=v.case_insensitive?n[0].toLowerCase():n[0],r=(a=i,O.keywords[a]);if(r){
const[e,a]=r
;if(A.addText(t),t="",l[i]=(l[i]||0)+1,l[i]<=7&&(C+=a),e.startsWith("_"))t+=n[0];else{
const t=v.classNameAliases[e]||e;g(n[0],t)}}else t+=n[0]
;e=O.keywordPatternRe.lastIndex,n=O.keywordPatternRe.exec(S)}var a
;t+=S.substring(e),A.addText(t)}function d(){null!=O.subLanguage?(()=>{
if(""===S)return;let e=null;if("string"==typeof O.subLanguage){
if(!a[O.subLanguage])return void A.addText(S)
;e=f(O.subLanguage,S,!0,M[O.subLanguage]),M[O.subLanguage]=e._top
}else e=E(S,O.subLanguage.length?O.subLanguage:null)
;O.relevance>0&&(C+=e.relevance),A.__addSublanguage(e._emitter,e.language)
})():c(),S=""}function g(e,n){
""!==e&&(A.startScope(n),A.addText(e),A.endScope())}function u(e,n){let t=1
;const a=n.length-1;for(;t<=a;){if(!e._emit[t]){t++;continue}
const a=v.classNameAliases[e[t]]||e[t],i=n[t];a?g(i,a):(S=i,c(),S=""),t++}}
function b(e,n){
return e.scope&&"string"==typeof e.scope&&A.openNode(v.classNameAliases[e.scope]||e.scope),
e.beginScope&&(e.beginScope._wrap?(g(S,v.classNameAliases[e.beginScope._wrap]||e.beginScope._wrap),
S=""):e.beginScope._multi&&(u(e.beginScope,n),S="")),O=Object.create(e,{parent:{
value:O}}),O}function m(e,t,a){let i=((e,n)=>{const t=e&&e.exec(n)
;return t&&0===t.index})(e.endRe,a);if(i){if(e["on:end"]){const a=new n(e)
;e["on:end"](t,a),a.isMatchIgnored&&(i=!1)}if(i){
for(;e.endsParent&&e.parent;)e=e.parent;return e}}
if(e.endsWithParent)return m(e.parent,t,a)}function _(e){
return 0===O.matcher.regexIndex?(S+=e[0],1):(D=!0,0)}function h(e){
const n=e[0],a=t.substring(e.index),i=m(O,e,a);if(!i)return Y;const r=O
;O.endScope&&O.endScope._wrap?(d(),
g(n,O.endScope._wrap)):O.endScope&&O.endScope._multi?(d(),
u(O.endScope,e)):r.skip?S+=n:(r.returnEnd||r.excludeEnd||(S+=n),
d(),r.excludeEnd&&(S=n));do{
O.scope&&A.closeNode(),O.skip||O.subLanguage||(C+=O.relevance),O=O.parent
}while(O!==i.parent);return i.starts&&b(i.starts,e),r.returnEnd?0:n.length}
let y={};function w(a,r){const o=r&&r[0];if(S+=a,null==o)return d(),0
;if("begin"===y.type&&"end"===r.type&&y.index===r.index&&""===o){
if(S+=t.slice(r.index,r.index+1),!s){const n=Error(`0 width match regex (${e})`)
;throw n.languageName=e,n.badRule=y.rule,n}return 1}
if(y=r,"begin"===r.type)return(e=>{
const t=e[0],a=e.rule,i=new n(a),r=[a.__beforeBegin,a["on:begin"]]
;for(const n of r)if(n&&(n(e,i),i.isMatchIgnored))return _(t)
;return a.skip?S+=t:(a.excludeBegin&&(S+=t),
d(),a.returnBegin||a.excludeBegin||(S=t)),b(a,e),a.returnBegin?0:t.length})(r)
;if("illegal"===r.type&&!i){
const e=Error('Illegal lexeme "'+o+'" for mode "'+(O.scope||"<unnamed>")+'"')
;throw e.mode=O,e}if("end"===r.type){const e=h(r);if(e!==Y)return e}
if("illegal"===r.type&&""===o)return S+="\n",1
;if(R>1e5&&R>3*r.index)throw Error("potential infinite loop, way more iterations than matches")
;return S+=o,o.length}const v=N(e)
;if(!v)throw P(o.replace("{}",e)),Error('Unknown language: "'+e+'"')
;const k=W(v);let x="",O=r||k;const M={},A=new p.__emitter(p);(()=>{const e=[]
;for(let n=O;n!==v;n=n.parent)n.scope&&e.unshift(n.scope)
;e.forEach((e=>A.openNode(e)))})();let S="",C=0,T=0,R=0,D=!1;try{
if(v.__emitTokens)v.__emitTokens(t,A);else{for(O.matcher.considerAll();;){
R++,D?D=!1:O.matcher.considerAll(),O.matcher.lastIndex=T
;const e=O.matcher.exec(t);if(!e)break;const n=w(t.substring(T,e.index),e)
;T=e.index+n}w(t.substring(T))}return A.finalize(),x=A.toHTML(),{language:e,
value:x,relevance:C,illegal:!1,_emitter:A,_top:O}}catch(n){
if(n.message&&n.message.includes("Illegal"))return{language:e,value:V(t),
illegal:!0,relevance:0,_illegalBy:{message:n.message,index:T,
context:t.slice(T-100,T+100),mode:n.mode,resultSoFar:x},_emitter:A};if(s)return{
language:e,value:V(t),illegal:!1,relevance:0,errorRaised:n,_emitter:A,_top:O}
;throw n}}function E(e,n){n=n||p.languages||Object.keys(a);const t=(e=>{
const n={value:V(e),illegal:!1,relevance:0,_top:c,_emitter:new p.__emitter(p)}
;return n._emitter.addText(e),n})(e),i=n.filter(N).filter(x).map((n=>f(n,e,!1)))
;i.unshift(t);const r=i.sort(((e,n)=>{
if(e.relevance!==n.relevance)return n.relevance-e.relevance
;if(e.language&&n.language){if(N(e.language).supersetOf===n.language)return 1
;if(N(n.language).supersetOf===e.language)return-1}return 0})),[s,o]=r,l=s
;return l.secondBest=o,l}function y(e){let n=null;const t=(e=>{
let n=e.className+" ";n+=e.parentNode?e.parentNode.className:""
;const t=p.languageDetectRe.exec(n);if(t){const n=N(t[1])
;return n||(K(o.replace("{}",t[1])),
K("Falling back to no-highlight mode for this block.",e)),n?t[1]:"no-highlight"}
return n.split(/\s+/).find((e=>_(e)||N(e)))})(e);if(_(t))return
;if(O("before:highlightElement",{el:e,language:t
}),e.dataset.highlighted)return void console.log("Element previously highlighted. To highlight again, first unset `dataset.highlighted`.",e)
;if(e.children.length>0&&(p.ignoreUnescapedHTML||(console.warn("One of your code blocks includes unescaped HTML. This is a potentially serious security risk."),
console.warn("https://github.com/highlightjs/highlight.js/wiki/security"),
console.warn("The element with unescaped HTML:"),
console.warn(e)),p.throwUnescapedHTML))throw new X("One of your code blocks includes unescaped HTML.",e.innerHTML)
;n=e;const a=n.textContent,r=t?h(a,{language:t,ignoreIllegals:!0}):E(a)
;e.innerHTML=r.value,e.dataset.highlighted="yes",((e,n,t)=>{const a=n&&i[n]||t
;e.classList.add("hljs"),e.classList.add("language-"+a)
})(e,t,r.language),e.result={language:r.language,re:r.relevance,
relevance:r.relevance},r.secondBest&&(e.secondBest={
language:r.secondBest.language,relevance:r.secondBest.relevance
}),O("after:highlightElement",{el:e,result:r,text:a})}let w=!1;function v(){
if("loading"===document.readyState)return w||window.addEventListener("DOMContentLoaded",(()=>{
v()}),!1),void(w=!0);document.querySelectorAll(p.cssSelector).forEach(y)}
function N(e){return e=(e||"").toLowerCase(),a[e]||a[i[e]]}
function k(e,{languageName:n}){"string"==typeof e&&(e=[e]),e.forEach((e=>{
i[e.toLowerCase()]=n}))}function x(e){const n=N(e)
;return n&&!n.disableAutodetect}function O(e,n){const t=e;r.forEach((e=>{
e[t]&&e[t](n)}))}Object.assign(t,{highlight:h,highlightAuto:E,highlightAll:v,
highlightElement:y,
highlightBlock:e=>(q("10.7.0","highlightBlock will be removed entirely in v12.0"),
q("10.7.0","Please use highlightElement now."),y(e)),configure:e=>{p=J(p,e)},
initHighlighting:()=>{
v(),q("10.6.0","initHighlighting() deprecated.  Use highlightAll() now.")},
initHighlightingOnLoad:()=>{
v(),q("10.6.0","initHighlightingOnLoad() deprecated.  Use highlightAll() now.")
},registerLanguage:(e,n)=>{let i=null;try{i=n(t)}catch(n){
if(P("Language definition for '{}' could not be registered.".replace("{}",e)),
!s)throw n;P(n),i=c}
i.name||(i.name=e),a[e]=i,i.rawDefinition=n.bind(null,t),i.aliases&&k(i.aliases,{
languageName:e})},unregisterLanguage:e=>{delete a[e]
;for(const n of Object.keys(i))i[n]===e&&delete i[n]},
listLanguages:()=>Object.keys(a),getLanguage:N,registerAliases:k,
autoDetection:x,inherit:J,addPlugin:e=>{(e=>{
e["before:highlightBlock"]&&!e["before:highlightElement"]&&(e["before:highlightElement"]=n=>{
e["before:highlightBlock"](Object.assign({block:n.el},n))
}),e["after:highlightBlock"]&&!e["after:highlightElement"]&&(e["after:highlightElement"]=n=>{
e["after:highlightBlock"](Object.assign({block:n.el},n))})})(e),r.push(e)},
removePlugin:e=>{const n=r.indexOf(e);-1!==n&&r.splice(n,1)}}),t.debugMode=()=>{
s=!1},t.safeMode=()=>{s=!0},t.versionString="11.11.1",t.regex={concat:b,
lookahead:d,either:m,optional:u,anyNumberOfTimes:g}
;for(const n in C)"object"==typeof C[n]&&e(C[n]);return Object.assign(t,C),t
},ne=ee({});ne.newInstance=()=>ee({});const te=e=>({IMPORTANT:{scope:"meta",
begin:"!important"},BLOCK_COMMENT:e.C_BLOCK_COMMENT_MODE,HEXCOLOR:{
scope:"number",begin:/#(([0-9a-fA-F]{3,4})|(([0-9a-fA-F]{2}){3,4}))\b/},
FUNCTION_DISPATCH:{className:"built_in",begin:/[\w-]+(?=\()/},
ATTRIBUTE_SELECTOR_MODE:{scope:"selector-attr",begin:/\[/,end:/\]/,illegal:"$",
contains:[e.APOS_STRING_MODE,e.QUOTE_STRING_MODE]},CSS_NUMBER_MODE:{
scope:"number",
begin:e.NUMBER_RE+"(%|em|ex|ch|rem|vw|vh|vmin|vmax|cm|mm|in|pt|pc|px|deg|grad|rad|turn|s|ms|Hz|kHz|dpi|dpcm|dppx)?",
relevance:0},CSS_VARIABLE:{className:"attr",begin:/--[A-Za-z_][A-Za-z0-9_-]*/}
}),ae=["a","abbr","address","article","aside","audio","b","blockquote","body","button","canvas","caption","cite","code","dd","del","details","dfn","div","dl","dt","em","fieldset","figcaption","figure","footer","form","h1","h2","h3","h4","h5","h6","header","hgroup","html","i","iframe","img","input","ins","kbd","label","legend","li","main","mark","menu","nav","object","ol","optgroup","option","p","picture","q","quote","samp","section","select","source","span","strong","summary","sup","table","tbody","td","textarea","tfoot","th","thead","time","tr","ul","var","video","defs","g","marker","mask","pattern","svg","switch","symbol","feBlend","feColorMatrix","feComponentTransfer","feComposite","feConvolveMatrix","feDiffuseLighting","feDisplacementMap","feFlood","feGaussianBlur","feImage","feMerge","feMorphology","feOffset","feSpecularLighting","feTile","feTurbulence","linearGradient","radialGradient","stop","circle","ellipse","image","line","path","polygon","polyline","rect","text","use","textPath","tspan","foreignObject","clipPath"],ie=["any-hover","any-pointer","aspect-ratio","color","color-gamut","color-index","device-aspect-ratio","device-height","device-width","display-mode","forced-colors","grid","height","hover","inverted-colors","monochrome","orientation","overflow-block","overflow-inline","pointer","prefers-color-scheme","prefers-contrast","prefers-reduced-motion","prefers-reduced-transparency","resolution","scan","scripting","update","width","min-width","max-width","min-height","max-height"].sort().reverse(),re=["active","any-link","blank","checked","current","default","defined","dir","disabled","drop","empty","enabled","first","first-child","first-of-type","fullscreen","future","focus","focus-visible","focus-within","has","host","host-context","hover","indeterminate","in-range","invalid","is","lang","last-child","last-of-type","left","link","local-link","not","nth-child","nth-col","nth-last-child","nth-last-col","nth-last-of-type","nth-of-type","only-child","only-of-type","optional","out-of-range","past","placeholder-shown","read-only","read-write","required","right","root","scope","target","target-within","user-invalid","valid","visited","where"].sort().reverse(),se=["after","backdrop","before","cue","cue-region","first-letter","first-line","grammar-error","marker","part","placeholder","selection","slotted","spelling-error"].sort().reverse(),oe=["accent-color","align-content","align-items","align-self","alignment-baseline","all","anchor-name","animation","animation-composition","animation-delay","animation-direction","animation-duration","animation-fill-mode","animation-iteration-count","animation-name","animation-play-state","animation-range","animation-range-end","animation-range-start","animation-timeline","animation-timing-function","appearance","aspect-ratio","backdrop-filter","backface-visibility","background","background-attachment","background-blend-mode","background-clip","background-color","background-image","background-origin","background-position","background-position-x","background-position-y","background-repeat","background-size","baseline-shift","block-size","border","border-block","border-block-color","border-block-end","border-block-end-color","border-block-end-style","border-block-end-width","border-block-start","border-block-start-color","border-block-start-style","border-block-start-width","border-block-style","border-block-width","border-bottom","border-bottom-color","border-bottom-left-radius","border-bottom-right-radius","border-bottom-style","border-bottom-width","border-collapse","border-color","border-end-end-radius","border-end-start-radius","border-image","border-image-outset","border-image-repeat","border-image-slice","border-image-source","border-image-width","border-inline","border-inline-color","border-inline-end","border-inline-end-color","border-inline-end-style","border-inline-end-width","border-inline-start","border-inline-start-color","border-inline-start-style","border-inline-start-width","border-inline-style","border-inline-width","border-left","border-left-color","border-left-style","border-left-width","border-radius","border-right","border-right-color","border-right-style","border-right-width","border-spacing","border-start-end-radius","border-start-start-radius","border-style","border-top","border-top-color","border-top-left-radius","border-top-right-radius","border-top-style","border-top-width","border-width","bottom","box-align","box-decoration-break","box-direction","box-flex","box-flex-group","box-lines","box-ordinal-group","box-orient","box-pack","box-shadow","box-sizing","break-after","break-before","break-inside","caption-side","caret-color","clear","clip","clip-path","clip-rule","color","color-interpolation","color-interpolation-filters","color-profile","color-rendering","color-scheme","column-count","column-fill","column-gap","column-rule","column-rule-color","column-rule-style","column-rule-width","column-span","column-width","columns","contain","contain-intrinsic-block-size","contain-intrinsic-height","contain-intrinsic-inline-size","contain-intrinsic-size","contain-intrinsic-width","container","container-name","container-type","content","content-visibility","counter-increment","counter-reset","counter-set","cue","cue-after","cue-before","cursor","cx","cy","direction","display","dominant-baseline","empty-cells","enable-background","field-sizing","fill","fill-opacity","fill-rule","filter","flex","flex-basis","flex-direction","flex-flow","flex-grow","flex-shrink","flex-wrap","float","flood-color","flood-opacity","flow","font","font-display","font-family","font-feature-settings","font-kerning","font-language-override","font-optical-sizing","font-palette","font-size","font-size-adjust","font-smooth","font-smoothing","font-stretch","font-style","font-synthesis","font-synthesis-position","font-synthesis-small-caps","font-synthesis-style","font-synthesis-weight","font-variant","font-variant-alternates","font-variant-caps","font-variant-east-asian","font-variant-emoji","font-variant-ligatures","font-variant-numeric","font-variant-position","font-variation-settings","font-weight","forced-color-adjust","gap","glyph-orientation-horizontal","glyph-orientation-vertical","grid","grid-area","grid-auto-columns","grid-auto-flow","grid-auto-rows","grid-column","grid-column-end","grid-column-start","grid-gap","grid-row","grid-row-end","grid-row-start","grid-template","grid-template-areas","grid-template-columns","grid-template-rows","hanging-punctuation","height","hyphenate-character","hyphenate-limit-chars","hyphens","icon","image-orientation","image-rendering","image-resolution","ime-mode","initial-letter","initial-letter-align","inline-size","inset","inset-area","inset-block","inset-block-end","inset-block-start","inset-inline","inset-inline-end","inset-inline-start","isolation","justify-content","justify-items","justify-self","kerning","left","letter-spacing","lighting-color","line-break","line-height","line-height-step","list-style","list-style-image","list-style-position","list-style-type","margin","margin-block","margin-block-end","margin-block-start","margin-bottom","margin-inline","margin-inline-end","margin-inline-start","margin-left","margin-right","margin-top","margin-trim","marker","marker-end","marker-mid","marker-start","marks","mask","mask-border","mask-border-mode","mask-border-outset","mask-border-repeat","mask-border-slice","mask-border-source","mask-border-width","mask-clip","mask-composite","mask-image","mask-mode","mask-origin","mask-position","mask-repeat","mask-size","mask-type","masonry-auto-flow","math-depth","math-shift","math-style","max-block-size","max-height","max-inline-size","max-width","min-block-size","min-height","min-inline-size","min-width","mix-blend-mode","nav-down","nav-index","nav-left","nav-right","nav-up","none","normal","object-fit","object-position","offset","offset-anchor","offset-distance","offset-path","offset-position","offset-rotate","opacity","order","orphans","outline","outline-color","outline-offset","outline-style","outline-width","overflow","overflow-anchor","overflow-block","overflow-clip-margin","overflow-inline","overflow-wrap","overflow-x","overflow-y","overlay","overscroll-behavior","overscroll-behavior-block","overscroll-behavior-inline","overscroll-behavior-x","overscroll-behavior-y","padding","padding-block","padding-block-end","padding-block-start","padding-bottom","padding-inline","padding-inline-end","padding-inline-start","padding-left","padding-right","padding-top","page","page-break-after","page-break-before","page-break-inside","paint-order","pause","pause-after","pause-before","perspective","perspective-origin","place-content","place-items","place-self","pointer-events","position","position-anchor","position-visibility","print-color-adjust","quotes","r","resize","rest","rest-after","rest-before","right","rotate","row-gap","ruby-align","ruby-position","scale","scroll-behavior","scroll-margin","scroll-margin-block","scroll-margin-block-end","scroll-margin-block-start","scroll-margin-bottom","scroll-margin-inline","scroll-margin-inline-end","scroll-margin-inline-start","scroll-margin-left","scroll-margin-right","scroll-margin-top","scroll-padding","scroll-padding-block","scroll-padding-block-end","scroll-padding-block-start","scroll-padding-bottom","scroll-padding-inline","scroll-padding-inline-end","scroll-padding-inline-start","scroll-padding-left","scroll-padding-right","scroll-padding-top","scroll-snap-align","scroll-snap-stop","scroll-snap-type","scroll-timeline","scroll-timeline-axis","scroll-timeline-name","scrollbar-color","scrollbar-gutter","scrollbar-width","shape-image-threshold","shape-margin","shape-outside","shape-rendering","speak","speak-as","src","stop-color","stop-opacity","stroke","stroke-dasharray","stroke-dashoffset","stroke-linecap","stroke-linejoin","stroke-miterlimit","stroke-opacity","stroke-width","tab-size","table-layout","text-align","text-align-all","text-align-last","text-anchor","text-combine-upright","text-decoration","text-decoration-color","text-decoration-line","text-decoration-skip","text-decoration-skip-ink","text-decoration-style","text-decoration-thickness","text-emphasis","text-emphasis-color","text-emphasis-position","text-emphasis-style","text-indent","text-justify","text-orientation","text-overflow","text-rendering","text-shadow","text-size-adjust","text-transform","text-underline-offset","text-underline-position","text-wrap","text-wrap-mode","text-wrap-style","timeline-scope","top","touch-action","transform","transform-box","transform-origin","transform-style","transition","transition-behavior","transition-delay","transition-duration","transition-property","transition-timing-function","translate","unicode-bidi","user-modify","user-select","vector-effect","vertical-align","view-timeline","view-timeline-axis","view-timeline-inset","view-timeline-name","view-transition-name","visibility","voice-balance","voice-duration","voice-family","voice-pitch","voice-range","voice-rate","voice-stress","voice-volume","white-space","white-space-collapse","widows","width","will-change","word-break","word-spacing","word-wrap","writing-mode","x","y","z-index","zoom"].sort().reverse(),le=re.concat(se).sort().reverse()
;var ce="[0-9](_*[0-9])*",de=`\\.(${ce})`,ge="[0-9a-fA-F](_*[0-9a-fA-F])*",ue={
className:"number",variants:[{
begin:`(\\b(${ce})((${de})|\\.)?|(${de}))[eE][+-]?(${ce})[fFdD]?\\b`},{
begin:`\\b(${ce})((${de})[fFdD]?\\b|\\.([fFdD]\\b)?)`},{
begin:`(${de})[fFdD]?\\b`},{begin:`\\b(${ce})[fFdD]\\b`},{
begin:`\\b0[xX]((${ge})\\.?|(${ge})?\\.(${ge}))[pP][+-]?(${ce})[fFdD]?\\b`},{
begin:"\\b(0|[1-9](_*[0-9])*)[lL]?\\b"},{begin:`\\b0[xX](${ge})[lL]?\\b`},{
begin:"\\b0(_*[0-7])*[lL]?\\b"},{begin:"\\b0[bB][01](_*[01])*[lL]?\\b"}],
relevance:0};function be(e,n,t){return-1===t?"":e.replace(n,(a=>be(e,n,t-1)))}
const me="[A-Za-z$_][0-9A-Za-z$_]*",pe=["as","in","of","if","for","while","finally","var","new","function","do","return","void","else","break","catch","instanceof","with","throw","case","default","try","switch","continue","typeof","delete","let","yield","const","class","debugger","async","await","static","import","from","export","extends","using"],_e=["true","false","null","undefined","NaN","Infinity"],he=["Object","Function","Boolean","Symbol","Math","Date","Number","BigInt","String","RegExp","Array","Float32Array","Float64Array","Int8Array","Uint8Array","Uint8ClampedArray","Int16Array","Int32Array","Uint16Array","Uint32Array","BigInt64Array","BigUint64Array","Set","Map","WeakSet","WeakMap","ArrayBuffer","SharedArrayBuffer","Atomics","DataView","JSON","Promise","Generator","GeneratorFunction","AsyncFunction","Reflect","Proxy","Intl","WebAssembly"],fe=["Error","EvalError","InternalError","RangeError","ReferenceError","SyntaxError","TypeError","URIError"],Ee=["setInterval","setTimeout","clearInterval","clearTimeout","require","exports","eval","isFinite","isNaN","parseFloat","parseInt","decodeURI","decodeURIComponent","encodeURI","encodeURIComponent","escape","unescape"],ye=["arguments","this","super","console","window","document","localStorage","sessionStorage","module","global"],we=[].concat(Ee,he,fe)
;function ve(e){const n=e.regex,t=me,a={begin:/<[A-Za-z0-9\\._:-]+/,
end:/\/[A-Za-z0-9\\._:-]+>|\/>/,isTrulyOpeningTag:(e,n)=>{
const t=e[0].length+e.index,a=e.input[t]
;if("<"===a||","===a)return void n.ignoreMatch();let i
;">"===a&&(((e,{after:n})=>{const t="</"+e[0].slice(1)
;return-1!==e.input.indexOf(t,n)})(e,{after:t})||n.ignoreMatch())
;const r=e.input.substring(t)
;((i=r.match(/^\s*=/))||(i=r.match(/^\s+extends\s+/))&&0===i.index)&&n.ignoreMatch()
}},i={$pattern:me,keyword:pe,literal:_e,built_in:we,"variable.language":ye
},r="[0-9](_?[0-9])*",s=`\\.(${r})`,o="0|[1-9](_?[0-9])*|0[0-7]*[89][0-9]*",l={
className:"number",variants:[{
begin:`(\\b(${o})((${s})|\\.)?|(${s}))[eE][+-]?(${r})\\b`},{
begin:`\\b(${o})\\b((${s})\\b|\\.)?|(${s})\\b`},{
begin:"\\b(0|[1-9](_?[0-9])*)n\\b"},{
begin:"\\b0[xX][0-9a-fA-F](_?[0-9a-fA-F])*n?\\b"},{
begin:"\\b0[bB][0-1](_?[0-1])*n?\\b"},{begin:"\\b0[oO][0-7](_?[0-7])*n?\\b"},{
begin:"\\b0[0-7]+n?\\b"}],relevance:0},c={className:"subst",begin:"\\$\\{",
end:"\\}",keywords:i,contains:[]},d={begin:".?html`",end:"",starts:{end:"`",
returnEnd:!1,contains:[e.BACKSLASH_ESCAPE,c],subLanguage:"xml"}},g={
begin:".?css`",end:"",starts:{end:"`",returnEnd:!1,
contains:[e.BACKSLASH_ESCAPE,c],subLanguage:"css"}},u={begin:".?gql`",end:"",
starts:{end:"`",returnEnd:!1,contains:[e.BACKSLASH_ESCAPE,c],
subLanguage:"graphql"}},b={className:"string",begin:"`",end:"`",
contains:[e.BACKSLASH_ESCAPE,c]},m={className:"comment",
variants:[e.COMMENT(/\/\*\*(?!\/)/,"\\*/",{relevance:0,contains:[{
begin:"(?=@[A-Za-z]+)",relevance:0,contains:[{className:"doctag",
begin:"@[A-Za-z]+"},{className:"type",begin:"\\{",end:"\\}",excludeEnd:!0,
excludeBegin:!0,relevance:0},{className:"variable",begin:t+"(?=\\s*(-)|$)",
endsParent:!0,relevance:0},{begin:/(?=[^\n])\s/,relevance:0}]}]
}),e.C_BLOCK_COMMENT_MODE,e.C_LINE_COMMENT_MODE]
},p=[e.APOS_STRING_MODE,e.QUOTE_STRING_MODE,d,g,u,b,{match:/\$\d+/},l]
;c.contains=p.concat({begin:/\{/,end:/\}/,keywords:i,contains:["self"].concat(p)
});const _=[].concat(m,c.contains),h=_.concat([{begin:/(\s*)\(/,end:/\)/,
keywords:i,contains:["self"].concat(_)}]),f={className:"params",begin:/(\s*)\(/,
end:/\)/,excludeBegin:!0,excludeEnd:!0,keywords:i,contains:h},E={variants:[{
match:[/class/,/\s+/,t,/\s+/,/extends/,/\s+/,n.concat(t,"(",n.concat(/\./,t),")*")],
scope:{1:"keyword",3:"title.class",5:"keyword",7:"title.class.inherited"}},{
match:[/class/,/\s+/,t],scope:{1:"keyword",3:"title.class"}}]},y={relevance:0,
match:n.either(/\bJSON/,/\b[A-Z][a-z]+([A-Z][a-z]*|\d)*/,/\b[A-Z]{2,}([A-Z][a-z]+|\d)+([A-Z][a-z]*)*/,/\b[A-Z]{2,}[a-z]+([A-Z][a-z]+|\d)*([A-Z][a-z]*)*/),
className:"title.class",keywords:{_:[...he,...fe]}},w={variants:[{
match:[/function/,/\s+/,t,/(?=\s*\()/]},{match:[/function/,/\s*(?=\()/]}],
className:{1:"keyword",3:"title.function"},label:"func.def",contains:[f],
illegal:/%/},v={
match:n.concat(/\b/,(N=[...Ee,"super","import"].map((e=>e+"\\s*\\(")),
n.concat("(?!",N.join("|"),")")),t,n.lookahead(/\s*\(/)),
className:"title.function",relevance:0};var N;const k={
begin:n.concat(/\./,n.lookahead(n.concat(t,/(?![0-9A-Za-z$_(])/))),end:t,
excludeBegin:!0,keywords:"prototype",className:"property",relevance:0},x={
match:[/get|set/,/\s+/,t,/(?=\()/],className:{1:"keyword",3:"title.function"},
contains:[{begin:/\(\)/},f]
},O="(\\([^()]*(\\([^()]*(\\([^()]*\\)[^()]*)*\\)[^()]*)*\\)|"+e.UNDERSCORE_IDENT_RE+")\\s*=>",M={
match:[/const|var|let/,/\s+/,t,/\s*/,/=\s*/,/(async\s*)?/,n.lookahead(O)],
keywords:"async",className:{1:"keyword",3:"title.function"},contains:[f]}
;return{name:"JavaScript",aliases:["js","jsx","mjs","cjs"],keywords:i,exports:{
PARAMS_CONTAINS:h,CLASS_REFERENCE:y},illegal:/#(?![$_A-z])/,
contains:[e.SHEBANG({label:"shebang",binary:"node",relevance:5}),{
label:"use_strict",className:"meta",relevance:10,
begin:/^\s*['"]use (strict|asm)['"]/
},e.APOS_STRING_MODE,e.QUOTE_STRING_MODE,d,g,u,b,m,{match:/\$\d+/},l,y,{
scope:"attr",match:t+n.lookahead(":"),relevance:0},M,{
begin:"("+e.RE_STARTERS_RE+"|\\b(case|return|throw)\\b)\\s*",
keywords:"return throw case",relevance:0,contains:[m,e.REGEXP_MODE,{
className:"function",begin:O,returnBegin:!0,end:"\\s*=>",contains:[{
className:"params",variants:[{begin:e.UNDERSCORE_IDENT_RE,relevance:0},{
className:null,begin:/\(\s*\)/,skip:!0},{begin:/(\s*)\(/,end:/\)/,
excludeBegin:!0,excludeEnd:!0,keywords:i,contains:h}]}]},{begin:/,/,relevance:0
},{match:/\s+/,relevance:0},{variants:[{begin:"<>",end:"</>"},{
match:/<[A-Za-z0-9\\._:-]+\s*\/>/},{begin:a.begin,
"on:begin":a.isTrulyOpeningTag,end:a.end}],subLanguage:"xml",contains:[{
begin:a.begin,end:a.end,skip:!0,contains:["self"]}]}]},w,{
beginKeywords:"while if switch catch for"},{
begin:"\\b(?!function)"+e.UNDERSCORE_IDENT_RE+"\\([^()]*(\\([^()]*(\\([^()]*\\)[^()]*)*\\)[^()]*)*\\)\\s*\\{",
returnBegin:!0,label:"func.def",contains:[f,e.inherit(e.TITLE_MODE,{begin:t,
className:"title.function"})]},{match:/\.\.\./,relevance:0},k,{match:"\\$"+t,
relevance:0},{match:[/\bconstructor(?=\s*\()/],className:{1:"title.function"},
contains:[f]},v,{relevance:0,match:/\b[A-Z][A-Z_0-9]+\b/,
className:"variable.constant"},E,x,{match:/\$[(.]/}]}}
const Ne=e=>b(/\b/,e,/\w$/.test(e)?/\b/:/\B/),ke=["Protocol","Type"].map(Ne),xe=["init","self"].map(Ne),Oe=["Any","Self"],Me=["actor","any","associatedtype","async","await",/as\?/,/as!/,"as","borrowing","break","case","catch","class","consume","consuming","continue","convenience","copy","default","defer","deinit","didSet","distributed","do","dynamic","each","else","enum","extension","fallthrough",/fileprivate\(set\)/,"fileprivate","final","for","func","get","guard","if","import","indirect","infix",/init\?/,/init!/,"inout",/internal\(set\)/,"internal","in","is","isolated","nonisolated","lazy","let","macro","mutating","nonmutating",/open\(set\)/,"open","operator","optional","override","package","postfix","precedencegroup","prefix",/private\(set\)/,"private","protocol",/public\(set\)/,"public","repeat","required","rethrows","return","set","some","static","struct","subscript","super","switch","throws","throw",/try\?/,/try!/,"try","typealias",/unowned\(safe\)/,/unowned\(unsafe\)/,"unowned","var","weak","where","while","willSet"],Ae=["false","nil","true"],Se=["assignment","associativity","higherThan","left","lowerThan","none","right"],Ce=["#colorLiteral","#column","#dsohandle","#else","#elseif","#endif","#error","#file","#fileID","#fileLiteral","#filePath","#function","#if","#imageLiteral","#keyPath","#line","#selector","#sourceLocation","#warning"],Te=["abs","all","any","assert","assertionFailure","debugPrint","dump","fatalError","getVaList","isKnownUniquelyReferenced","max","min","numericCast","pointwiseMax","pointwiseMin","precondition","preconditionFailure","print","readLine","repeatElement","sequence","stride","swap","swift_unboxFromSwiftValueWithType","transcode","type","unsafeBitCast","unsafeDowncast","withExtendedLifetime","withUnsafeMutablePointer","withUnsafePointer","withVaList","withoutActuallyEscaping","zip"],Re=m(/[/=\-+!*%<>&|^~?]/,/[\u00A1-\u00A7]/,/[\u00A9\u00AB]/,/[\u00AC\u00AE]/,/[\u00B0\u00B1]/,/[\u00B6\u00BB\u00BF\u00D7\u00F7]/,/[\u2016-\u2017]/,/[\u2020-\u2027]/,/[\u2030-\u203E]/,/[\u2041-\u2053]/,/[\u2055-\u205E]/,/[\u2190-\u23FF]/,/[\u2500-\u2775]/,/[\u2794-\u2BFF]/,/[\u2E00-\u2E7F]/,/[\u3001-\u3003]/,/[\u3008-\u3020]/,/[\u3030]/),De=m(Re,/[\u0300-\u036F]/,/[\u1DC0-\u1DFF]/,/[\u20D0-\u20FF]/,/[\uFE00-\uFE0F]/,/[\uFE20-\uFE2F]/),Ie=b(Re,De,"*"),Le=m(/[a-zA-Z_]/,/[\u00A8\u00AA\u00AD\u00AF\u00B2-\u00B5\u00B7-\u00BA]/,/[\u00BC-\u00BE\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u00FF]/,/[\u0100-\u02FF\u0370-\u167F\u1681-\u180D\u180F-\u1DBF]/,/[\u1E00-\u1FFF]/,/[\u200B-\u200D\u202A-\u202E\u203F-\u2040\u2054\u2060-\u206F]/,/[\u2070-\u20CF\u2100-\u218F\u2460-\u24FF\u2776-\u2793]/,/[\u2C00-\u2DFF\u2E80-\u2FFF]/,/[\u3004-\u3007\u3021-\u302F\u3031-\u303F\u3040-\uD7FF]/,/[\uF900-\uFD3D\uFD40-\uFDCF\uFDF0-\uFE1F\uFE30-\uFE44]/,/[\uFE47-\uFEFE\uFF00-\uFFFD]/),Be=m(Le,/\d/,/[\u0300-\u036F\u1DC0-\u1DFF\u20D0-\u20FF\uFE20-\uFE2F]/),$e=b(Le,Be,"*"),Fe=b(/[A-Z]/,Be,"*"),ze=["attached","autoclosure",b(/convention\(/,m("swift","block","c"),/\)/),"discardableResult","dynamicCallable","dynamicMemberLookup","escaping","freestanding","frozen","GKInspectable","IBAction","IBDesignable","IBInspectable","IBOutlet","IBSegueAction","inlinable","main","nonobjc","NSApplicationMain","NSCopying","NSManaged",b(/objc\(/,$e,/\)/),"objc","objcMembers","propertyWrapper","requires_stored_property_inits","resultBuilder","Sendable","testable","UIApplicationMain","unchecked","unknown","usableFromInline","warn_unqualified_access"],je=["iOS","iOSApplicationExtension","macOS","macOSApplicationExtension","macCatalyst","macCatalystApplicationExtension","watchOS","watchOSApplicationExtension","tvOS","tvOSApplicationExtension","swift"]
;var Ue=Object.freeze({__proto__:null,grmr_bash:e=>{const n=e.regex,t={},a={
begin:/\$\{/,end:/\}/,contains:["self",{begin:/:-/,contains:[t]}]}
;Object.assign(t,{className:"variable",variants:[{
begin:n.concat(/\$[\w\d#@][\w\d_]*/,"(?![\\w\\d])(?![$])")},a]});const i={
className:"subst",begin:/\$\(/,end:/\)/,contains:[e.BACKSLASH_ESCAPE]
},r=e.inherit(e.COMMENT(),{match:[/(^|\s)/,/#.*$/],scope:{2:"comment"}}),s={
begin:/<<-?\s*(?=\w+)/,starts:{contains:[e.END_SAME_AS_BEGIN({begin:/(\w+)/,
end:/(\w+)/,className:"string"})]}},o={className:"string",begin:/"/,end:/"/,
contains:[e.BACKSLASH_ESCAPE,t,i]};i.contains.push(o);const l={begin:/\$?\(\(/,
end:/\)\)/,contains:[{begin:/\d+#[0-9a-f]+/,className:"number"},e.NUMBER_MODE,t]
},c=e.SHEBANG({binary:"(fish|bash|zsh|sh|csh|ksh|tcsh|dash|scsh)",relevance:10
}),d={className:"function",begin:/\w[\w\d_]*\s*\(\s*\)\s*\{/,returnBegin:!0,
contains:[e.inherit(e.TITLE_MODE,{begin:/\w[\w\d_]*/})],relevance:0};return{
name:"Bash",aliases:["sh","zsh"],keywords:{$pattern:/\b[a-z][a-z0-9._-]+\b/,
keyword:["if","then","else","elif","fi","time","for","while","until","in","do","done","case","esac","coproc","function","select"],
literal:["true","false"],
built_in:["break","cd","continue","eval","exec","exit","export","getopts","hash","pwd","readonly","return","shift","test","times","trap","umask","unset","alias","bind","builtin","caller","command","declare","echo","enable","help","let","local","logout","mapfile","printf","read","readarray","source","sudo","type","typeset","ulimit","unalias","set","shopt","autoload","bg","bindkey","bye","cap","chdir","clone","comparguments","compcall","compctl","compdescribe","compfiles","compgroups","compquote","comptags","comptry","compvalues","dirs","disable","disown","echotc","echoti","emulate","fc","fg","float","functions","getcap","getln","history","integer","jobs","kill","limit","log","noglob","popd","print","pushd","pushln","rehash","sched","setcap","setopt","stat","suspend","ttyctl","unfunction","unhash","unlimit","unsetopt","vared","wait","whence","where","which","zcompile","zformat","zftp","zle","zmodload","zparseopts","zprof","zpty","zregexparse","zsocket","zstyle","ztcp","chcon","chgrp","chown","chmod","cp","dd","df","dir","dircolors","ln","ls","mkdir","mkfifo","mknod","mktemp","mv","realpath","rm","rmdir","shred","sync","touch","truncate","vdir","b2sum","base32","base64","cat","cksum","comm","csplit","cut","expand","fmt","fold","head","join","md5sum","nl","numfmt","od","paste","ptx","pr","sha1sum","sha224sum","sha256sum","sha384sum","sha512sum","shuf","sort","split","sum","tac","tail","tr","tsort","unexpand","uniq","wc","arch","basename","chroot","date","dirname","du","echo","env","expr","factor","groups","hostid","id","link","logname","nice","nohup","nproc","pathchk","pinky","printenv","printf","pwd","readlink","runcon","seq","sleep","stat","stdbuf","stty","tee","test","timeout","tty","uname","unlink","uptime","users","who","whoami","yes"]
},contains:[c,e.SHEBANG(),d,l,r,s,{match:/(\/[a-z._-]+)+/},o,{match:/\\"/},{
className:"string",begin:/'/,end:/'/},{match:/\\'/},t]}},grmr_c:e=>{
const n=e.regex,t=e.COMMENT("//","$",{contains:[{begin:/\\\n/}]
}),a="decltype\\(auto\\)",i="[a-zA-Z_]\\w*::",r="("+a+"|"+n.optional(i)+"[a-zA-Z_]\\w*"+n.optional("<[^<>]+>")+")",s={
className:"type",variants:[{begin:"\\b[a-z\\d_]*_t\\b"},{
match:/\batomic_[a-z]{3,6}\b/}]},o={className:"string",variants:[{
begin:'(u8?|U|L)?"',end:'"',illegal:"\\n",contains:[e.BACKSLASH_ESCAPE]},{
begin:"(u8?|U|L)?'(\\\\(x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4,8}|[0-7]{3}|\\S)|.)",
end:"'",illegal:"."},e.END_SAME_AS_BEGIN({
begin:/(?:u8?|U|L)?R"([^()\\ ]{0,16})\(/,end:/\)([^()\\ ]{0,16})"/})]},l={
className:"number",variants:[{match:/\b(0b[01']+)/},{
match:/(-?)\b([\d']+(\.[\d']*)?|\.[\d']+)((ll|LL|l|L)(u|U)?|(u|U)(ll|LL|l|L)?|f|F|b|B)/
},{
match:/(-?)\b(0[xX][a-fA-F0-9]+(?:'[a-fA-F0-9]+)*(?:\.[a-fA-F0-9]*(?:'[a-fA-F0-9]*)*)?(?:[pP][-+]?[0-9]+)?(l|L)?(u|U)?)/
},{match:/(-?)\b\d+(?:'\d+)*(?:\.\d*(?:'\d*)*)?(?:[eE][-+]?\d+)?/}],relevance:0
},c={className:"meta",begin:/#\s*[a-z]+\b/,end:/$/,keywords:{
keyword:"if else elif endif define undef warning error line pragma _Pragma ifdef ifndef elifdef elifndef include"
},contains:[{begin:/\\\n/,relevance:0},e.inherit(o,{className:"string"}),{
className:"string",begin:/<.*?>/},t,e.C_BLOCK_COMMENT_MODE]},d={
className:"title",begin:n.optional(i)+e.IDENT_RE,relevance:0
},g=n.optional(i)+e.IDENT_RE+"\\s*\\(",u={
keyword:["asm","auto","break","case","continue","default","do","else","enum","extern","for","fortran","goto","if","inline","register","restrict","return","sizeof","typeof","typeof_unqual","struct","switch","typedef","union","volatile","while","_Alignas","_Alignof","_Atomic","_Generic","_Noreturn","_Static_assert","_Thread_local","alignas","alignof","noreturn","static_assert","thread_local","_Pragma"],
type:["float","double","signed","unsigned","int","short","long","char","void","_Bool","_BitInt","_Complex","_Imaginary","_Decimal32","_Decimal64","_Decimal96","_Decimal128","_Decimal64x","_Decimal128x","_Float16","_Float32","_Float64","_Float128","_Float32x","_Float64x","_Float128x","const","static","constexpr","complex","bool","imaginary"],
literal:"true false NULL",
built_in:"std string wstring cin cout cerr clog stdin stdout stderr stringstream istringstream ostringstream auto_ptr deque list queue stack vector map set pair bitset multiset multimap unordered_set unordered_map unordered_multiset unordered_multimap priority_queue make_pair array shared_ptr abort terminate abs acos asin atan2 atan calloc ceil cosh cos exit exp fabs floor fmod fprintf fputs free frexp fscanf future isalnum isalpha iscntrl isdigit isgraph islower isprint ispunct isspace isupper isxdigit tolower toupper labs ldexp log10 log malloc realloc memchr memcmp memcpy memset modf pow printf putchar puts scanf sinh sin snprintf sprintf sqrt sscanf strcat strchr strcmp strcpy strcspn strlen strncat strncmp strncpy strpbrk strrchr strspn strstr tanh tan vfprintf vprintf vsprintf endl initializer_list unique_ptr"
},b=[c,s,t,e.C_BLOCK_COMMENT_MODE,l,o],m={variants:[{begin:/=/,end:/;/},{
begin:/\(/,end:/\)/},{beginKeywords:"new throw return else",end:/;/}],
keywords:u,contains:b.concat([{begin:/\(/,end:/\)/,keywords:u,
contains:b.concat(["self"]),relevance:0}]),relevance:0},p={
begin:"("+r+"[\\*&\\s]+)+"+g,returnBegin:!0,end:/[{;=]/,excludeEnd:!0,
keywords:u,illegal:/[^\w\s\*&:<>.]/,contains:[{begin:a,keywords:u,relevance:0},{
begin:g,returnBegin:!0,contains:[e.inherit(d,{className:"title.function"})],
relevance:0},{relevance:0,match:/,/},{className:"params",begin:/\(/,end:/\)/,
keywords:u,relevance:0,contains:[t,e.C_BLOCK_COMMENT_MODE,o,l,s,{begin:/\(/,
end:/\)/,keywords:u,relevance:0,contains:["self",t,e.C_BLOCK_COMMENT_MODE,o,l,s]
}]},s,t,e.C_BLOCK_COMMENT_MODE,c]};return{name:"C",aliases:["h"],keywords:u,
disableAutodetect:!0,illegal:"</",contains:[].concat(m,p,b,[c,{
begin:e.IDENT_RE+"::",keywords:u},{className:"class",
beginKeywords:"enum class struct union",end:/[{;:<>=]/,contains:[{
beginKeywords:"final class struct"},e.TITLE_MODE]}]),exports:{preprocessor:c,
strings:o,keywords:u}}},grmr_cpp:e=>{const n=e.regex,t=e.COMMENT("//","$",{
contains:[{begin:/\\\n/}]
}),a="decltype\\(auto\\)",i="[a-zA-Z_]\\w*::",r="(?!struct)("+a+"|"+n.optional(i)+"[a-zA-Z_]\\w*"+n.optional("<[^<>]+>")+")",s={
className:"type",begin:"\\b[a-z\\d_]*_t\\b"},o={className:"string",variants:[{
begin:'(u8?|U|L)?"',end:'"',illegal:"\\n",contains:[e.BACKSLASH_ESCAPE]},{
begin:"(u8?|U|L)?'(\\\\(x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4,8}|[0-7]{3}|\\S)|.)",
end:"'",illegal:"."},e.END_SAME_AS_BEGIN({
begin:/(?:u8?|U|L)?R"([^()\\ ]{0,16})\(/,end:/\)([^()\\ ]{0,16})"/})]},l={
className:"number",variants:[{
begin:"[+-]?(?:(?:[0-9](?:'?[0-9])*\\.(?:[0-9](?:'?[0-9])*)?|\\.[0-9](?:'?[0-9])*)(?:[Ee][+-]?[0-9](?:'?[0-9])*)?|[0-9](?:'?[0-9])*[Ee][+-]?[0-9](?:'?[0-9])*|0[Xx](?:[0-9A-Fa-f](?:'?[0-9A-Fa-f])*(?:\\.(?:[0-9A-Fa-f](?:'?[0-9A-Fa-f])*)?)?|\\.[0-9A-Fa-f](?:'?[0-9A-Fa-f])*)[Pp][+-]?[0-9](?:'?[0-9])*)(?:[Ff](?:16|32|64|128)?|(BF|bf)16|[Ll]|)"
},{
begin:"[+-]?\\b(?:0[Bb][01](?:'?[01])*|0[Xx][0-9A-Fa-f](?:'?[0-9A-Fa-f])*|0(?:'?[0-7])*|[1-9](?:'?[0-9])*)(?:[Uu](?:LL?|ll?)|[Uu][Zz]?|(?:LL?|ll?)[Uu]?|[Zz][Uu]|)"
}],relevance:0},c={className:"meta",begin:/#\s*[a-z]+\b/,end:/$/,keywords:{
keyword:"if else elif endif define undef warning error line pragma _Pragma ifdef ifndef include"
},contains:[{begin:/\\\n/,relevance:0},e.inherit(o,{className:"string"}),{
className:"string",begin:/<.*?>/},t,e.C_BLOCK_COMMENT_MODE]},d={
className:"title",begin:n.optional(i)+e.IDENT_RE,relevance:0
},g=n.optional(i)+e.IDENT_RE+"\\s*\\(",u={
type:["bool","char","char16_t","char32_t","char8_t","double","float","int","long","short","void","wchar_t","unsigned","signed","const","static"],
keyword:["alignas","alignof","and","and_eq","asm","atomic_cancel","atomic_commit","atomic_noexcept","auto","bitand","bitor","break","case","catch","class","co_await","co_return","co_yield","compl","concept","const_cast|10","consteval","constexpr","constinit","continue","decltype","default","delete","do","dynamic_cast|10","else","enum","explicit","export","extern","false","final","for","friend","goto","if","import","inline","module","mutable","namespace","new","noexcept","not","not_eq","nullptr","operator","or","or_eq","override","private","protected","public","reflexpr","register","reinterpret_cast|10","requires","return","sizeof","static_assert","static_cast|10","struct","switch","synchronized","template","this","thread_local","throw","transaction_safe","transaction_safe_dynamic","true","try","typedef","typeid","typename","union","using","virtual","volatile","while","xor","xor_eq"],
literal:["NULL","false","nullopt","nullptr","true"],built_in:["_Pragma"],
_type_hints:["any","auto_ptr","barrier","binary_semaphore","bitset","complex","condition_variable","condition_variable_any","counting_semaphore","deque","false_type","flat_map","flat_set","future","imaginary","initializer_list","istringstream","jthread","latch","lock_guard","multimap","multiset","mutex","optional","ostringstream","packaged_task","pair","promise","priority_queue","queue","recursive_mutex","recursive_timed_mutex","scoped_lock","set","shared_future","shared_lock","shared_mutex","shared_timed_mutex","shared_ptr","stack","string_view","stringstream","timed_mutex","thread","true_type","tuple","unique_lock","unique_ptr","unordered_map","unordered_multimap","unordered_multiset","unordered_set","variant","vector","weak_ptr","wstring","wstring_view"]
},b={className:"function.dispatch",relevance:0,keywords:{
_hint:["abort","abs","acos","apply","as_const","asin","atan","atan2","calloc","ceil","cerr","cin","clog","cos","cosh","cout","declval","endl","exchange","exit","exp","fabs","floor","fmod","forward","fprintf","fputs","free","frexp","fscanf","future","invoke","isalnum","isalpha","iscntrl","isdigit","isgraph","islower","isprint","ispunct","isspace","isupper","isxdigit","labs","launder","ldexp","log","log10","make_pair","make_shared","make_shared_for_overwrite","make_tuple","make_unique","malloc","memchr","memcmp","memcpy","memset","modf","move","pow","printf","putchar","puts","realloc","scanf","sin","sinh","snprintf","sprintf","sqrt","sscanf","std","stderr","stdin","stdout","strcat","strchr","strcmp","strcpy","strcspn","strlen","strncat","strncmp","strncpy","strpbrk","strrchr","strspn","strstr","swap","tan","tanh","terminate","to_underlying","tolower","toupper","vfprintf","visit","vprintf","vsprintf"]
},
begin:n.concat(/\b/,/(?!decltype)/,/(?!if)/,/(?!for)/,/(?!switch)/,/(?!while)/,e.IDENT_RE,n.lookahead(/(<[^<>]+>|)\s*\(/))
},m=[b,c,s,t,e.C_BLOCK_COMMENT_MODE,l,o],p={variants:[{begin:/=/,end:/;/},{
begin:/\(/,end:/\)/},{beginKeywords:"new throw return else",end:/;/}],
keywords:u,contains:m.concat([{begin:/\(/,end:/\)/,keywords:u,
contains:m.concat(["self"]),relevance:0}]),relevance:0},_={className:"function",
begin:"("+r+"[\\*&\\s]+)+"+g,returnBegin:!0,end:/[{;=]/,excludeEnd:!0,
keywords:u,illegal:/[^\w\s\*&:<>.]/,contains:[{begin:a,keywords:u,relevance:0},{
begin:g,returnBegin:!0,contains:[d],relevance:0},{begin:/::/,relevance:0},{
begin:/:/,endsWithParent:!0,contains:[o,l]},{relevance:0,match:/,/},{
className:"params",begin:/\(/,end:/\)/,keywords:u,relevance:0,
contains:[t,e.C_BLOCK_COMMENT_MODE,o,l,s,{begin:/\(/,end:/\)/,keywords:u,
relevance:0,contains:["self",t,e.C_BLOCK_COMMENT_MODE,o,l,s]}]
},s,t,e.C_BLOCK_COMMENT_MODE,c]};return{name:"C++",
aliases:["cc","c++","h++","hpp","hh","hxx","cxx"],keywords:u,illegal:"</",
classNameAliases:{"function.dispatch":"built_in"},
contains:[].concat(p,_,b,m,[c,{
begin:"\\b(deque|list|queue|priority_queue|pair|stack|vector|map|set|bitset|multiset|multimap|unordered_map|unordered_set|unordered_multiset|unordered_multimap|array|tuple|optional|variant|function|flat_map|flat_set)\\s*<(?!<)",
end:">",keywords:u,contains:["self",s]},{begin:e.IDENT_RE+"::",keywords:u},{
match:[/\b(?:enum(?:\s+(?:class|struct))?|class|struct|union)/,/\s+/,/\w+/],
className:{1:"keyword",3:"title.class"}}])}},grmr_csharp:e=>{const n={
keyword:["abstract","as","base","break","case","catch","class","const","continue","do","else","event","explicit","extern","finally","fixed","for","foreach","goto","if","implicit","in","interface","internal","is","lock","namespace","new","operator","out","override","params","private","protected","public","readonly","record","ref","return","scoped","sealed","sizeof","stackalloc","static","struct","switch","this","throw","try","typeof","unchecked","unsafe","using","virtual","void","volatile","while"].concat(["add","alias","and","ascending","args","async","await","by","descending","dynamic","equals","file","from","get","global","group","init","into","join","let","nameof","not","notnull","on","or","orderby","partial","record","remove","required","scoped","select","set","unmanaged","value|0","var","when","where","with","yield"]),
built_in:["bool","byte","char","decimal","delegate","double","dynamic","enum","float","int","long","nint","nuint","object","sbyte","short","string","ulong","uint","ushort"],
literal:["default","false","null","true"]},t=e.inherit(e.TITLE_MODE,{
begin:"[a-zA-Z](\\.?\\w)*"}),a={className:"number",variants:[{
begin:"\\b(0b[01']+)"},{
begin:"(-?)\\b([\\d']+(\\.[\\d']*)?|\\.[\\d']+)(u|U|l|L|ul|UL|f|F|b|B)"},{
begin:"(-?)(\\b0[xX][a-fA-F0-9']+|(\\b[\\d']+(\\.[\\d']*)?|\\.[\\d']+)([eE][-+]?[\\d']+)?)"
}],relevance:0},i={className:"string",begin:'@"',end:'"',contains:[{begin:'""'}]
},r=e.inherit(i,{illegal:/\n/}),s={className:"subst",begin:/\{/,end:/\}/,
keywords:n},o=e.inherit(s,{illegal:/\n/}),l={className:"string",begin:/\$"/,
end:'"',illegal:/\n/,contains:[{begin:/\{\{/},{begin:/\}\}/
},e.BACKSLASH_ESCAPE,o]},c={className:"string",begin:/\$@"/,end:'"',contains:[{
begin:/\{\{/},{begin:/\}\}/},{begin:'""'},s]},d=e.inherit(c,{illegal:/\n/,
contains:[{begin:/\{\{/},{begin:/\}\}/},{begin:'""'},o]})
;s.contains=[c,l,i,e.APOS_STRING_MODE,e.QUOTE_STRING_MODE,a,e.C_BLOCK_COMMENT_MODE],
o.contains=[d,l,r,e.APOS_STRING_MODE,e.QUOTE_STRING_MODE,a,e.inherit(e.C_BLOCK_COMMENT_MODE,{
illegal:/\n/})];const g={variants:[{className:"string",
begin:/"""("*)(?!")(.|\n)*?"""\1/,relevance:1
},c,l,i,e.APOS_STRING_MODE,e.QUOTE_STRING_MODE]},u={begin:"<",end:">",
contains:[{beginKeywords:"in out"},t]
},b=e.IDENT_RE+"(<"+e.IDENT_RE+"(\\s*,\\s*"+e.IDENT_RE+")*>)?(\\[\\])?",m={
begin:"@"+e.IDENT_RE,relevance:0};return{name:"C#",aliases:["cs","c#"],
keywords:n,illegal:/::/,contains:[e.COMMENT("///","$",{returnBegin:!0,
contains:[{className:"doctag",variants:[{begin:"///",relevance:0},{
begin:"\x3c!--|--\x3e"},{begin:"</?",end:">"}]}]
}),e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE,{className:"meta",begin:"#",
end:"$",keywords:{
keyword:"if else elif endif define undef warning error line region endregion pragma checksum"
}},g,a,{beginKeywords:"class interface",relevance:0,end:/[{;=]/,
illegal:/[^\s:,]/,contains:[{beginKeywords:"where class"
},t,u,e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE]},{beginKeywords:"namespace",
relevance:0,end:/[{;=]/,illegal:/[^\s:]/,
contains:[t,e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE]},{
beginKeywords:"record",relevance:0,end:/[{;=]/,illegal:/[^\s:]/,
contains:[t,u,e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE]},{className:"meta",
begin:"^\\s*\\[(?=[\\w])",excludeBegin:!0,end:"\\]",excludeEnd:!0,contains:[{
className:"string",begin:/"/,end:/"/}]},{
beginKeywords:"new return throw await else",relevance:0},{className:"function",
begin:"("+b+"\\s+)+"+e.IDENT_RE+"\\s*(<[^=]+>\\s*)?\\(",returnBegin:!0,
end:/\s*[{;=]/,excludeEnd:!0,keywords:n,contains:[{
beginKeywords:"public private protected static internal protected abstract async extern override unsafe virtual new sealed partial",
relevance:0},{begin:e.IDENT_RE+"\\s*(<[^=]+>\\s*)?\\(",returnBegin:!0,
contains:[e.TITLE_MODE,u],relevance:0},{match:/\(\)/},{className:"params",
begin:/\(/,end:/\)/,excludeBegin:!0,excludeEnd:!0,keywords:n,relevance:0,
contains:[g,a,e.C_BLOCK_COMMENT_MODE]
},e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE]},m]}},grmr_css:e=>{
const n=e.regex,t=te(e),a=[e.APOS_STRING_MODE,e.QUOTE_STRING_MODE];return{
name:"CSS",case_insensitive:!0,illegal:/[=|'\$]/,keywords:{
keyframePosition:"from to"},classNameAliases:{keyframePosition:"selector-tag"},
contains:[t.BLOCK_COMMENT,{begin:/-(webkit|moz|ms|o)-(?=[a-z])/
},t.CSS_NUMBER_MODE,{className:"selector-id",begin:/#[A-Za-z0-9_-]+/,relevance:0
},{className:"selector-class",begin:"\\.[a-zA-Z-][a-zA-Z0-9_-]*",relevance:0
},t.ATTRIBUTE_SELECTOR_MODE,{className:"selector-pseudo",variants:[{
begin:":("+re.join("|")+")"},{begin:":(:)?("+se.join("|")+")"}]
},t.CSS_VARIABLE,{className:"attribute",begin:"\\b("+oe.join("|")+")\\b"},{
begin:/:/,end:/[;}{]/,
contains:[t.BLOCK_COMMENT,t.HEXCOLOR,t.IMPORTANT,t.CSS_NUMBER_MODE,...a,{
begin:/(url|data-uri)\(/,end:/\)/,relevance:0,keywords:{built_in:"url data-uri"
},contains:[...a,{className:"string",begin:/[^)]/,endsWithParent:!0,
excludeEnd:!0}]},t.FUNCTION_DISPATCH]},{begin:n.lookahead(/@/),end:"[{;]",
relevance:0,illegal:/:/,contains:[{className:"keyword",begin:/@-?\w[\w]*(-\w+)*/
},{begin:/\s/,endsWithParent:!0,excludeEnd:!0,relevance:0,keywords:{
$pattern:/[a-z-]+/,keyword:"and or not only",attribute:ie.join(" ")},contains:[{
begin:/[a-z-]+(?=:)/,className:"attribute"},...a,t.CSS_NUMBER_MODE]}]},{
className:"selector-tag",begin:"\\b("+ae.join("|")+")\\b"}]}},grmr_diff:e=>{
const n=e.regex;return{name:"Diff",aliases:["patch"],contains:[{
className:"meta",relevance:10,
match:n.either(/^@@ +-\d+,\d+ +\+\d+,\d+ +@@/,/^\*\*\* +\d+,\d+ +\*\*\*\*$/,/^--- +\d+,\d+ +----$/)
},{className:"comment",variants:[{
begin:n.either(/Index: /,/^index/,/={3,}/,/^-{3}/,/^\*{3} /,/^\+{3}/,/^diff --git/),
end:/$/},{match:/^\*{15}$/}]},{className:"addition",begin:/^\+/,end:/$/},{
className:"deletion",begin:/^-/,end:/$/},{className:"addition",begin:/^!/,
end:/$/}]}},grmr_go:e=>{const n={
keyword:["break","case","chan","const","continue","default","defer","else","fallthrough","for","func","go","goto","if","import","interface","map","package","range","return","select","struct","switch","type","var"],
type:["bool","byte","complex64","complex128","error","float32","float64","int8","int16","int32","int64","string","uint8","uint16","uint32","uint64","int","uint","uintptr","rune"],
literal:["true","false","iota","nil"],
built_in:["append","cap","close","complex","copy","imag","len","make","new","panic","print","println","real","recover","delete"]
};return{name:"Go",aliases:["golang"],keywords:n,illegal:"</",
contains:[e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE,{className:"string",
variants:[e.QUOTE_STRING_MODE,e.APOS_STRING_MODE,{begin:"`",end:"`"}]},{
className:"number",variants:[{
match:/-?\b0[xX]\.[a-fA-F0-9](_?[a-fA-F0-9])*[pP][+-]?\d(_?\d)*i?/,relevance:0
},{
match:/-?\b0[xX](_?[a-fA-F0-9])+((\.([a-fA-F0-9](_?[a-fA-F0-9])*)?)?[pP][+-]?\d(_?\d)*)?i?/,
relevance:0},{match:/-?\b0[oO](_?[0-7])*i?/,relevance:0},{
match:/-?\.\d(_?\d)*([eE][+-]?\d(_?\d)*)?i?/,relevance:0},{
match:/-?\b\d(_?\d)*(\.(\d(_?\d)*)?)?([eE][+-]?\d(_?\d)*)?i?/,relevance:0}]},{
begin:/:=/},{className:"function",beginKeywords:"func",end:"\\s*(\\{|$)",
excludeEnd:!0,contains:[e.TITLE_MODE,{className:"params",begin:/\(/,end:/\)/,
endsParent:!0,keywords:n,illegal:/["']/}]}]}},grmr_graphql:e=>{const n=e.regex
;return{name:"GraphQL",aliases:["gql"],case_insensitive:!0,disableAutodetect:!1,
keywords:{
keyword:["query","mutation","subscription","type","input","schema","directive","interface","union","scalar","fragment","enum","on"],
literal:["true","false","null"]},
contains:[e.HASH_COMMENT_MODE,e.QUOTE_STRING_MODE,e.NUMBER_MODE,{
scope:"punctuation",match:/[.]{3}/,relevance:0},{scope:"punctuation",
begin:/[\!\(\)\:\=\[\]\{\|\}]{1}/,relevance:0},{scope:"variable",begin:/\$/,
end:/\W/,excludeEnd:!0,relevance:0},{scope:"meta",match:/@\w+/,excludeEnd:!0},{
scope:"symbol",begin:n.concat(/[_A-Za-z][_0-9A-Za-z]*/,n.lookahead(/\s*:/)),
relevance:0}],illegal:[/[;<']/,/BEGIN/]}},grmr_ini:e=>{const n=e.regex,t={
className:"number",relevance:0,variants:[{begin:/([+-]+)?[\d]+_[\d_]+/},{
begin:e.NUMBER_RE}]},a=e.COMMENT();a.variants=[{begin:/;/,end:/$/},{begin:/#/,
end:/$/}];const i={className:"variable",variants:[{begin:/\$[\w\d"][\w\d_]*/},{
begin:/\$\{(.*?)\}/}]},r={className:"literal",
begin:/\bon|off|true|false|yes|no\b/},s={className:"string",
contains:[e.BACKSLASH_ESCAPE],variants:[{begin:"'''",end:"'''",relevance:10},{
begin:'"""',end:'"""',relevance:10},{begin:'"',end:'"'},{begin:"'",end:"'"}]
},o={begin:/\[/,end:/\]/,contains:[a,r,i,s,t,"self"],relevance:0
},l=n.either(/[A-Za-z0-9_-]+/,/"(\\"|[^"])*"/,/'[^']*'/);return{
name:"TOML, also INI",aliases:["toml"],case_insensitive:!0,illegal:/\S/,
contains:[a,{className:"section",begin:/\[+/,end:/\]+/},{
begin:n.concat(l,"(\\s*\\.\\s*",l,")*",n.lookahead(/\s*=\s*[^#\s]/)),
className:"attr",starts:{end:/$/,contains:[a,o,r,i,s,t]}}]}},grmr_java:e=>{
const n=e.regex,t="[\xc0-\u02b8a-zA-Z_$][\xc0-\u02b8a-zA-Z_$0-9]*",a=t+be("(?:<"+t+"~~~(?:\\s*,\\s*"+t+"~~~)*>)?",/~~~/g,2),i={
keyword:["synchronized","abstract","private","var","static","if","const ","for","while","strictfp","finally","protected","import","native","final","void","enum","else","break","transient","catch","instanceof","volatile","case","assert","package","default","public","try","switch","continue","throws","protected","public","private","module","requires","exports","do","sealed","yield","permits","goto","when"],
literal:["false","true","null"],
type:["char","boolean","long","float","int","byte","short","double"],
built_in:["super","this"]},r={className:"meta",begin:"@"+t,contains:[{
begin:/\(/,end:/\)/,contains:["self"]}]},s={className:"params",begin:/\(/,
end:/\)/,keywords:i,relevance:0,contains:[e.C_BLOCK_COMMENT_MODE],endsParent:!0}
;return{name:"Java",aliases:["jsp"],keywords:i,illegal:/<\/|#/,
contains:[e.COMMENT("/\\*\\*","\\*/",{relevance:0,contains:[{begin:/\w+@/,
relevance:0},{className:"doctag",begin:"@[A-Za-z]+"}]}),{
begin:/import java\.[a-z]+\./,keywords:"import",relevance:2
},e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE,{begin:/"""/,end:/"""/,
className:"string",contains:[e.BACKSLASH_ESCAPE]
},e.APOS_STRING_MODE,e.QUOTE_STRING_MODE,{
match:[/\b(?:class|interface|enum|extends|implements|new)/,/\s+/,t],className:{
1:"keyword",3:"title.class"}},{match:/non-sealed/,scope:"keyword"},{
begin:[n.concat(/(?!else)/,t),/\s+/,t,/\s+/,/=(?!=)/],className:{1:"type",
3:"variable",5:"operator"}},{begin:[/record/,/\s+/,t],className:{1:"keyword",
3:"title.class"},contains:[s,e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE]},{
beginKeywords:"new throw return else",relevance:0},{
begin:["(?:"+a+"\\s+)",e.UNDERSCORE_IDENT_RE,/\s*(?=\()/],className:{
2:"title.function"},keywords:i,contains:[{className:"params",begin:/\(/,
end:/\)/,keywords:i,relevance:0,
contains:[r,e.APOS_STRING_MODE,e.QUOTE_STRING_MODE,ue,e.C_BLOCK_COMMENT_MODE]
},e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE]},ue,r]}},grmr_javascript:ve,
grmr_json:e=>{const n=["true","false","null"],t={scope:"literal",
beginKeywords:n.join(" ")};return{name:"JSON",aliases:["jsonc"],keywords:{
literal:n},contains:[{className:"attr",begin:/"(\\.|[^\\"\r\n])*"(?=\s*:)/,
relevance:1.01},{match:/[{}[\],:]/,className:"punctuation",relevance:0
},e.QUOTE_STRING_MODE,t,e.C_NUMBER_MODE,e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE],
illegal:"\\S"}},grmr_kotlin:e=>{const n={
keyword:"abstract as val var vararg get set class object open private protected public noinline crossinline dynamic final enum if else do while for when throw try catch finally import package is in fun override companion reified inline lateinit init interface annotation data sealed internal infix operator out by constructor super tailrec where const inner suspend typealias external expect actual",
built_in:"Byte Short Char Int Long Boolean Float Double Void Unit Nothing",
literal:"true false null"},t={className:"symbol",begin:e.UNDERSCORE_IDENT_RE+"@"
},a={className:"subst",begin:/\$\{/,end:/\}/,contains:[e.C_NUMBER_MODE]},i={
className:"variable",begin:"\\$"+e.UNDERSCORE_IDENT_RE},r={className:"string",
variants:[{begin:'"""',end:'"""(?=[^"])',contains:[i,a]},{begin:"'",end:"'",
illegal:/\n/,contains:[e.BACKSLASH_ESCAPE]},{begin:'"',end:'"',illegal:/\n/,
contains:[e.BACKSLASH_ESCAPE,i,a]}]};a.contains.push(r);const s={
className:"meta",
begin:"@(?:file|property|field|get|set|receiver|param|setparam|delegate)\\s*:(?:\\s*"+e.UNDERSCORE_IDENT_RE+")?"
},o={className:"meta",begin:"@"+e.UNDERSCORE_IDENT_RE,contains:[{begin:/\(/,
end:/\)/,contains:[e.inherit(r,{className:"string"}),"self"]}]
},l=ue,c=e.COMMENT("/\\*","\\*/",{contains:[e.C_BLOCK_COMMENT_MODE]}),d={
variants:[{className:"type",begin:e.UNDERSCORE_IDENT_RE},{begin:/\(/,end:/\)/,
contains:[]}]},g=d;return g.variants[1].contains=[d],d.variants[1].contains=[g],
{name:"Kotlin",aliases:["kt","kts"],keywords:n,
contains:[e.COMMENT("/\\*\\*","\\*/",{relevance:0,contains:[{className:"doctag",
begin:"@[A-Za-z]+"}]}),e.C_LINE_COMMENT_MODE,c,{className:"keyword",
begin:/\b(break|continue|return|this)\b/,starts:{contains:[{className:"symbol",
begin:/@\w+/}]}},t,s,o,{className:"function",beginKeywords:"fun",end:"[(]|$",
returnBegin:!0,excludeEnd:!0,keywords:n,relevance:5,contains:[{
begin:e.UNDERSCORE_IDENT_RE+"\\s*\\(",returnBegin:!0,relevance:0,
contains:[e.UNDERSCORE_TITLE_MODE]},{className:"type",begin:/</,end:/>/,
keywords:"reified",relevance:0},{className:"params",begin:/\(/,end:/\)/,
endsParent:!0,keywords:n,relevance:0,contains:[{begin:/:/,end:/[=,\/]/,
endsWithParent:!0,contains:[d,e.C_LINE_COMMENT_MODE,c],relevance:0
},e.C_LINE_COMMENT_MODE,c,s,o,r,e.C_NUMBER_MODE]},c]},{
begin:[/class|interface|trait/,/\s+/,e.UNDERSCORE_IDENT_RE],beginScope:{
3:"title.class"},keywords:"class interface trait",end:/[:\{(]|$/,excludeEnd:!0,
illegal:"extends implements",contains:[{
beginKeywords:"public protected internal private constructor"
},e.UNDERSCORE_TITLE_MODE,{className:"type",begin:/</,end:/>/,excludeBegin:!0,
excludeEnd:!0,relevance:0},{className:"type",begin:/[,:]\s*/,end:/[<\(,){\s]|$/,
excludeBegin:!0,returnEnd:!0},s,o]},r,{className:"meta",begin:"^#!/usr/bin/env",
end:"$",illegal:"\n"},l]}},grmr_less:e=>{
const n=te(e),t=le,a="[\\w-]+",i="("+a+"|@\\{"+a+"\\})",r=[],s=[],o=e=>({
className:"string",begin:"~?"+e+".*?"+e}),l=(e,n,t)=>({className:e,begin:n,
relevance:t}),c={$pattern:/[a-z-]+/,keyword:"and or not only",
attribute:ie.join(" ")},d={begin:"\\(",end:"\\)",contains:s,keywords:c,
relevance:0}
;s.push(e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE,o("'"),o('"'),n.CSS_NUMBER_MODE,{
begin:"(url|data-uri)\\(",starts:{className:"string",end:"[\\)\\n]",
excludeEnd:!0}
},n.HEXCOLOR,d,l("variable","@@?"+a,10),l("variable","@\\{"+a+"\\}"),l("built_in","~?`[^`]*?`"),{
className:"attribute",begin:a+"\\s*:",end:":",returnBegin:!0,excludeEnd:!0
},n.IMPORTANT,{beginKeywords:"and not"},n.FUNCTION_DISPATCH);const g=s.concat({
begin:/\{/,end:/\}/,contains:r}),u={beginKeywords:"when",endsWithParent:!0,
contains:[{beginKeywords:"and not"}].concat(s)},b={begin:i+"\\s*:",
returnBegin:!0,end:/[;}]/,relevance:0,contains:[{begin:/-(webkit|moz|ms|o)-/
},n.CSS_VARIABLE,{className:"attribute",begin:"\\b("+oe.join("|")+")\\b",
end:/(?=:)/,starts:{endsWithParent:!0,illegal:"[<=$]",relevance:0,contains:s}}]
},m={className:"keyword",
begin:"@(import|media|charset|font-face|(-[a-z]+-)?keyframes|supports|document|namespace|page|viewport|host)\\b",
starts:{end:"[;{}]",keywords:c,returnEnd:!0,contains:s,relevance:0}},p={
className:"variable",variants:[{begin:"@"+a+"\\s*:",relevance:15},{begin:"@"+a
}],starts:{end:"[;}]",returnEnd:!0,contains:g}},_={variants:[{
begin:"[\\.#:&\\[>]",end:"[;{}]"},{begin:i,end:/\{/}],returnBegin:!0,
returnEnd:!0,illegal:"[<='$\"]",relevance:0,
contains:[e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE,u,l("keyword","all\\b"),l("variable","@\\{"+a+"\\}"),{
begin:"\\b("+ae.join("|")+")\\b",className:"selector-tag"
},n.CSS_NUMBER_MODE,l("selector-tag",i,0),l("selector-id","#"+i),l("selector-class","\\."+i,0),l("selector-tag","&",0),n.ATTRIBUTE_SELECTOR_MODE,{
className:"selector-pseudo",begin:":("+re.join("|")+")"},{
className:"selector-pseudo",begin:":(:)?("+se.join("|")+")"},{begin:/\(/,
end:/\)/,relevance:0,contains:g},{begin:"!important"},n.FUNCTION_DISPATCH]},h={
begin:a+":(:)?"+`(${t.join("|")})`,returnBegin:!0,contains:[_]}
;return r.push(e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE,m,p,h,b,_,u,n.FUNCTION_DISPATCH),
{name:"Less",case_insensitive:!0,illegal:"[=>'/<($\"]",contains:r}},
grmr_lua:e=>{const n="\\[=*\\[",t="\\]=*\\]",a={begin:n,end:t,contains:["self"]
},i=[e.COMMENT("--(?!"+n+")","$"),e.COMMENT("--"+n,t,{contains:[a],relevance:10
})];return{name:"Lua",aliases:["pluto"],keywords:{
$pattern:e.UNDERSCORE_IDENT_RE,literal:"true false nil",
keyword:"and break do else elseif end for goto if in local not or repeat return then until while",
built_in:"_G _ENV _VERSION __index __newindex __mode __call __metatable __tostring __len __gc __add __sub __mul __div __mod __pow __concat __unm __eq __lt __le assert collectgarbage dofile error getfenv getmetatable ipairs load loadfile loadstring module next pairs pcall print rawequal rawget rawset require select setfenv setmetatable tonumber tostring type unpack xpcall arg self coroutine resume yield status wrap create running debug getupvalue debug sethook getmetatable gethook setmetatable setlocal traceback setfenv getinfo setupvalue getlocal getregistry getfenv io lines write close flush open output type read stderr stdin input stdout popen tmpfile math log max acos huge ldexp pi cos tanh pow deg tan cosh sinh random randomseed frexp ceil floor rad abs sqrt modf asin min mod fmod log10 atan2 exp sin atan os exit setlocale date getenv difftime remove time clock tmpname rename execute package preload loadlib loaded loaders cpath config path seeall string sub upper len gfind rep find match char dump gmatch reverse byte format gsub lower table setn insert getn foreachi maxn foreach concat sort remove"
},contains:i.concat([{className:"function",beginKeywords:"function",end:"\\)",
contains:[e.inherit(e.TITLE_MODE,{
begin:"([_a-zA-Z]\\w*\\.)*([_a-zA-Z]\\w*:)?[_a-zA-Z]\\w*"}),{className:"params",
begin:"\\(",endsWithParent:!0,contains:i}].concat(i)
},e.C_NUMBER_MODE,e.APOS_STRING_MODE,e.QUOTE_STRING_MODE,{className:"string",
begin:n,end:t,contains:[a],relevance:5}])}},grmr_makefile:e=>{const n={
className:"variable",variants:[{begin:"\\$\\("+e.UNDERSCORE_IDENT_RE+"\\)",
contains:[e.BACKSLASH_ESCAPE]},{begin:/\$[@%<?\^\+\*]/}]},t={className:"string",
begin:/"/,end:/"/,contains:[e.BACKSLASH_ESCAPE,n]},a={className:"variable",
begin:/\$\([\w-]+\s/,end:/\)/,keywords:{
built_in:"subst patsubst strip findstring filter filter-out sort word wordlist firstword lastword dir notdir suffix basename addsuffix addprefix join wildcard realpath abspath error warning shell origin flavor foreach if or and call eval file value"
},contains:[n,t]},i={begin:"^"+e.UNDERSCORE_IDENT_RE+"\\s*(?=[:+?]?=)"},r={
className:"section",begin:/^[^\s]+:/,end:/$/,contains:[n]};return{
name:"Makefile",aliases:["mk","mak","make"],keywords:{$pattern:/[\w-]+/,
keyword:"define endef undefine ifdef ifndef ifeq ifneq else endif include -include sinclude override export unexport private vpath"
},contains:[e.HASH_COMMENT_MODE,n,t,a,i,{className:"meta",begin:/^\.PHONY:/,
end:/$/,keywords:{$pattern:/[\.\w]+/,keyword:".PHONY"}},r]}},grmr_markdown:e=>{
const n={begin:/<\/?[A-Za-z_]/,end:">",subLanguage:"xml",relevance:0},t={
variants:[{begin:/\[.+?\]\[.*?\]/,relevance:0},{
begin:/\[.+?\]\(((data|javascript|mailto):|(?:http|ftp)s?:\/\/).*?\)/,
relevance:2},{
begin:e.regex.concat(/\[.+?\]\(/,/[A-Za-z][A-Za-z0-9+.-]*/,/:\/\/.*?\)/),
relevance:2},{begin:/\[.+?\]\([./?&#].*?\)/,relevance:1},{
begin:/\[.*?\]\(.*?\)/,relevance:0}],returnBegin:!0,contains:[{match:/\[(?=\])/
},{className:"string",relevance:0,begin:"\\[",end:"\\]",excludeBegin:!0,
returnEnd:!0},{className:"link",relevance:0,begin:"\\]\\(",end:"\\)",
excludeBegin:!0,excludeEnd:!0},{className:"symbol",relevance:0,begin:"\\]\\[",
end:"\\]",excludeBegin:!0,excludeEnd:!0}]},a={className:"strong",contains:[],
variants:[{begin:/_{2}(?!\s)/,end:/_{2}/},{begin:/\*{2}(?!\s)/,end:/\*{2}/}]
},i={className:"emphasis",contains:[],variants:[{begin:/\*(?![*\s])/,end:/\*/},{
begin:/_(?![_\s])/,end:/_/,relevance:0}]},r=e.inherit(a,{contains:[]
}),s=e.inherit(i,{contains:[]});a.contains.push(s),i.contains.push(r)
;let o=[n,t];return[a,i,r,s].forEach((e=>{e.contains=e.contains.concat(o)
})),o=o.concat(a,i),{name:"Markdown",aliases:["md","mkdown","mkd"],contains:[{
className:"section",variants:[{begin:"^#{1,6}",end:"$",contains:o},{
begin:"(?=^.+?\\n[=-]{2,}$)",contains:[{begin:"^[=-]*$"},{begin:"^",end:"\\n",
contains:o}]}]},n,{className:"bullet",begin:"^[ \t]*([*+-]|(\\d+\\.))(?=\\s+)",
end:"\\s+",excludeEnd:!0},a,i,{className:"quote",begin:"^>\\s+",contains:o,
end:"$"},{className:"code",variants:[{begin:"(`{3,})[^`](.|\\n)*?\\1`*[ ]*"},{
begin:"(~{3,})[^~](.|\\n)*?\\1~*[ ]*"},{begin:"```",end:"```+[ ]*$"},{
begin:"~~~",end:"~~~+[ ]*$"},{begin:"`.+?`"},{begin:"(?=^( {4}|\\t))",
contains:[{begin:"^( {4}|\\t)",end:"(\\n)$"}],relevance:0}]},{
begin:"^[-\\*]{3,}",end:"$"},t,{begin:/^\[[^\n]+\]:/,returnBegin:!0,contains:[{
className:"symbol",begin:/\[/,end:/\]/,excludeBegin:!0,excludeEnd:!0},{
className:"link",begin:/:\s*/,end:/$/,excludeBegin:!0}]},{scope:"literal",
match:/&([a-zA-Z0-9]+|#[0-9]{1,7}|#[Xx][0-9a-fA-F]{1,6});/}]}},
grmr_objectivec:e=>{const n=/[a-zA-Z@][a-zA-Z0-9_]*/,t={$pattern:n,
keyword:["@interface","@class","@protocol","@implementation"]};return{
name:"Objective-C",aliases:["mm","objc","obj-c","obj-c++","objective-c++"],
keywords:{"variable.language":["this","super"],$pattern:n,
keyword:["while","export","sizeof","typedef","const","struct","for","union","volatile","static","mutable","if","do","return","goto","enum","else","break","extern","asm","case","default","register","explicit","typename","switch","continue","inline","readonly","assign","readwrite","self","@synchronized","id","typeof","nonatomic","IBOutlet","IBAction","strong","weak","copy","in","out","inout","bycopy","byref","oneway","__strong","__weak","__block","__autoreleasing","@private","@protected","@public","@try","@property","@end","@throw","@catch","@finally","@autoreleasepool","@synthesize","@dynamic","@selector","@optional","@required","@encode","@package","@import","@defs","@compatibility_alias","__bridge","__bridge_transfer","__bridge_retained","__bridge_retain","__covariant","__contravariant","__kindof","_Nonnull","_Nullable","_Null_unspecified","__FUNCTION__","__PRETTY_FUNCTION__","__attribute__","getter","setter","retain","unsafe_unretained","nonnull","nullable","null_unspecified","null_resettable","class","instancetype","NS_DESIGNATED_INITIALIZER","NS_UNAVAILABLE","NS_REQUIRES_SUPER","NS_RETURNS_INNER_POINTER","NS_INLINE","NS_AVAILABLE","NS_DEPRECATED","NS_ENUM","NS_OPTIONS","NS_SWIFT_UNAVAILABLE","NS_ASSUME_NONNULL_BEGIN","NS_ASSUME_NONNULL_END","NS_REFINED_FOR_SWIFT","NS_SWIFT_NAME","NS_SWIFT_NOTHROW","NS_DURING","NS_HANDLER","NS_ENDHANDLER","NS_VALUERETURN","NS_VOIDRETURN"],
literal:["false","true","FALSE","TRUE","nil","YES","NO","NULL"],
built_in:["dispatch_once_t","dispatch_queue_t","dispatch_sync","dispatch_async","dispatch_once"],
type:["int","float","char","unsigned","signed","short","long","double","wchar_t","unichar","void","bool","BOOL","id|0","_Bool"]
},illegal:"</",contains:[{className:"built_in",
begin:"\\b(AV|CA|CF|CG|CI|CL|CM|CN|CT|MK|MP|MTK|MTL|NS|SCN|SK|UI|WK|XC)\\w+"
},e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE,e.C_NUMBER_MODE,e.QUOTE_STRING_MODE,e.APOS_STRING_MODE,{
className:"string",variants:[{begin:'@"',end:'"',illegal:"\\n",
contains:[e.BACKSLASH_ESCAPE]}]},{className:"meta",begin:/#\s*[a-z]+\b/,end:/$/,
keywords:{
keyword:"if else elif endif define undef warning error line pragma ifdef ifndef include"
},contains:[{begin:/\\\n/,relevance:0},e.inherit(e.QUOTE_STRING_MODE,{
className:"string"}),{className:"string",begin:/<.*?>/,end:/$/,illegal:"\\n"
},e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE]},{className:"class",
begin:"("+t.keyword.join("|")+")\\b",end:/(\{|$)/,excludeEnd:!0,keywords:t,
contains:[e.UNDERSCORE_TITLE_MODE]},{begin:"\\."+e.UNDERSCORE_IDENT_RE,
relevance:0}]}},grmr_perl:e=>{const n=e.regex,t=/[dualxmsipngr]{0,12}/,a={
$pattern:/[\w.]+/,
keyword:"abs accept alarm and atan2 bind binmode bless break caller chdir chmod chomp chop chown chr chroot class close closedir connect continue cos crypt dbmclose dbmopen defined delete die do dump each else elsif endgrent endhostent endnetent endprotoent endpwent endservent eof eval exec exists exit exp fcntl field fileno flock for foreach fork format formline getc getgrent getgrgid getgrnam gethostbyaddr gethostbyname gethostent getlogin getnetbyaddr getnetbyname getnetent getpeername getpgrp getpriority getprotobyname getprotobynumber getprotoent getpwent getpwnam getpwuid getservbyname getservbyport getservent getsockname getsockopt given glob gmtime goto grep gt hex if index int ioctl join keys kill last lc lcfirst length link listen local localtime log lstat lt ma map method mkdir msgctl msgget msgrcv msgsnd my ne next no not oct open opendir or ord our pack package pipe pop pos print printf prototype push q|0 qq quotemeta qw qx rand read readdir readline readlink readpipe recv redo ref rename require reset return reverse rewinddir rindex rmdir say scalar seek seekdir select semctl semget semop send setgrent sethostent setnetent setpgrp setpriority setprotoent setpwent setservent setsockopt shift shmctl shmget shmread shmwrite shutdown sin sleep socket socketpair sort splice split sprintf sqrt srand stat state study sub substr symlink syscall sysopen sysread sysseek system syswrite tell telldir tie tied time times tr truncate uc ucfirst umask undef unless unlink unpack unshift untie until use utime values vec wait waitpid wantarray warn when while write x|0 xor y|0"
},i={className:"subst",begin:"[$@]\\{",end:"\\}",keywords:a},r={begin:/->\{/,
end:/\}/},s={scope:"attr",match:/\s+:\s*\w+(\s*\(.*?\))?/},o={scope:"variable",
variants:[{begin:/\$\d/},{
begin:n.concat(/[$%@](?!")(\^\w\b|#\w+(::\w+)*|\{\w+\}|\w+(::\w*)*)/,"(?![A-Za-z])(?![@$%])")
},{begin:/[$%@](?!")[^\s\w{=]|\$=/,relevance:0}],contains:[s]},l={
className:"number",variants:[{match:/0?\.[0-9][0-9_]+\b/},{
match:/\bv?(0|[1-9][0-9_]*(\.[0-9_]+)?|[1-9][0-9_]*)\b/},{
match:/\b0[0-7][0-7_]*\b/},{match:/\b0x[0-9a-fA-F][0-9a-fA-F_]*\b/},{
match:/\b0b[0-1][0-1_]*\b/}],relevance:0
},c=[e.BACKSLASH_ESCAPE,i,o],d=[/!/,/\//,/\|/,/\?/,/'/,/"/,/#/],g=(e,a,i="\\1")=>{
const r="\\1"===i?i:n.concat(i,a)
;return n.concat(n.concat("(?:",e,")"),a,/(?:\\.|[^\\\/])*?/,r,/(?:\\.|[^\\\/])*?/,i,t)
},u=(e,a,i)=>n.concat(n.concat("(?:",e,")"),a,/(?:\\.|[^\\\/])*?/,i,t),b=[o,e.HASH_COMMENT_MODE,e.COMMENT(/^=\w/,/=cut/,{
endsWithParent:!0}),r,{className:"string",contains:c,variants:[{
begin:"q[qwxr]?\\s*\\(",end:"\\)",relevance:5},{begin:"q[qwxr]?\\s*\\[",
end:"\\]",relevance:5},{begin:"q[qwxr]?\\s*\\{",end:"\\}",relevance:5},{
begin:"q[qwxr]?\\s*\\|",end:"\\|",relevance:5},{begin:"q[qwxr]?\\s*<",end:">",
relevance:5},{begin:"qw\\s+q",end:"q",relevance:5},{begin:"'",end:"'",
contains:[e.BACKSLASH_ESCAPE]},{begin:'"',end:'"'},{begin:"`",end:"`",
contains:[e.BACKSLASH_ESCAPE]},{begin:/\{\w+\}/,relevance:0},{
begin:"-?\\w+\\s*=>",relevance:0}]},l,{
begin:"(\\/\\/|"+e.RE_STARTERS_RE+"|\\b(split|return|print|reverse|grep)\\b)\\s*",
keywords:"split return print reverse grep",relevance:0,
contains:[e.HASH_COMMENT_MODE,{className:"regexp",variants:[{
begin:g("s|tr|y",n.either(...d,{capture:!0}))},{begin:g("s|tr|y","\\(","\\)")},{
begin:g("s|tr|y","\\[","\\]")},{begin:g("s|tr|y","\\{","\\}")}],relevance:2},{
className:"regexp",variants:[{begin:/(m|qr)\/\//,relevance:0},{
begin:u("(?:m|qr)?",/\//,/\//)},{begin:u("m|qr",n.either(...d,{capture:!0
}),/\1/)},{begin:u("m|qr",/\(/,/\)/)},{begin:u("m|qr",/\[/,/\]/)},{
begin:u("m|qr",/\{/,/\}/)}]}]},{className:"function",beginKeywords:"sub method",
end:"(\\s*\\(.*?\\))?[;{]",excludeEnd:!0,relevance:5,contains:[e.TITLE_MODE,s]
},{className:"class",beginKeywords:"class",end:"[;{]",excludeEnd:!0,relevance:5,
contains:[e.TITLE_MODE,s,l]},{begin:"-\\w\\b",relevance:0},{begin:"^__DATA__$",
end:"^__END__$",subLanguage:"mojolicious",contains:[{begin:"^@@.*",end:"$",
className:"comment"}]}];return i.contains=b,r.contains=b,{name:"Perl",
aliases:["pl","pm"],keywords:a,contains:b}},grmr_php:e=>{
const n=e.regex,t=/(?![A-Za-z0-9])(?![$])/,a=n.concat(/[a-zA-Z_\x7f-\xff][a-zA-Z0-9_\x7f-\xff]*/,t),i=n.concat(/(\\?[A-Z][a-z0-9_\x7f-\xff]+|\\?[A-Z]+(?=[A-Z][a-z0-9_\x7f-\xff])){1,}/,t),r=n.concat(/[A-Z]+/,t),s={
scope:"variable",match:"\\$+"+a},o={scope:"subst",variants:[{begin:/\$\w+/},{
begin:/\{\$/,end:/\}/}]},l=e.inherit(e.APOS_STRING_MODE,{illegal:null
}),c="[ \t\n]",d={scope:"string",variants:[e.inherit(e.QUOTE_STRING_MODE,{
illegal:null,contains:e.QUOTE_STRING_MODE.contains.concat(o)}),l,{
begin:/<<<[ \t]*(?:(\w+)|"(\w+)")\n/,end:/[ \t]*(\w+)\b/,
contains:e.QUOTE_STRING_MODE.contains.concat(o),"on:begin":(e,n)=>{
n.data._beginMatch=e[1]||e[2]},"on:end":(e,n)=>{
n.data._beginMatch!==e[1]&&n.ignoreMatch()}},e.END_SAME_AS_BEGIN({
begin:/<<<[ \t]*'(\w+)'\n/,end:/[ \t]*(\w+)\b/})]},g={scope:"number",variants:[{
begin:"\\b0[bB][01]+(?:_[01]+)*\\b"},{begin:"\\b0[oO][0-7]+(?:_[0-7]+)*\\b"},{
begin:"\\b0[xX][\\da-fA-F]+(?:_[\\da-fA-F]+)*\\b"},{
begin:"(?:\\b\\d+(?:_\\d+)*(\\.(?:\\d+(?:_\\d+)*))?|\\B\\.\\d+)(?:[eE][+-]?\\d+)?"
}],relevance:0
},u=["false","null","true"],b=["__CLASS__","__DIR__","__FILE__","__FUNCTION__","__COMPILER_HALT_OFFSET__","__LINE__","__METHOD__","__NAMESPACE__","__TRAIT__","die","echo","exit","include","include_once","print","require","require_once","array","abstract","and","as","binary","bool","boolean","break","callable","case","catch","class","clone","const","continue","declare","default","do","double","else","elseif","empty","enddeclare","endfor","endforeach","endif","endswitch","endwhile","enum","eval","extends","final","finally","float","for","foreach","from","global","goto","if","implements","instanceof","insteadof","int","integer","interface","isset","iterable","list","match|0","mixed","new","never","object","or","private","protected","public","readonly","real","return","string","switch","throw","trait","try","unset","use","var","void","while","xor","yield"],m=["Error|0","AppendIterator","ArgumentCountError","ArithmeticError","ArrayIterator","ArrayObject","AssertionError","BadFunctionCallException","BadMethodCallException","CachingIterator","CallbackFilterIterator","CompileError","Countable","DirectoryIterator","DivisionByZeroError","DomainException","EmptyIterator","ErrorException","Exception","FilesystemIterator","FilterIterator","GlobIterator","InfiniteIterator","InvalidArgumentException","IteratorIterator","LengthException","LimitIterator","LogicException","MultipleIterator","NoRewindIterator","OutOfBoundsException","OutOfRangeException","OuterIterator","OverflowException","ParentIterator","ParseError","RangeException","RecursiveArrayIterator","RecursiveCachingIterator","RecursiveCallbackFilterIterator","RecursiveDirectoryIterator","RecursiveFilterIterator","RecursiveIterator","RecursiveIteratorIterator","RecursiveRegexIterator","RecursiveTreeIterator","RegexIterator","RuntimeException","SeekableIterator","SplDoublyLinkedList","SplFileInfo","SplFileObject","SplFixedArray","SplHeap","SplMaxHeap","SplMinHeap","SplObjectStorage","SplObserver","SplPriorityQueue","SplQueue","SplStack","SplSubject","SplTempFileObject","TypeError","UnderflowException","UnexpectedValueException","UnhandledMatchError","ArrayAccess","BackedEnum","Closure","Fiber","Generator","Iterator","IteratorAggregate","Serializable","Stringable","Throwable","Traversable","UnitEnum","WeakReference","WeakMap","Directory","__PHP_Incomplete_Class","parent","php_user_filter","self","static","stdClass"],p={
keyword:b,literal:(e=>{const n=[];return e.forEach((e=>{
n.push(e),e.toLowerCase()===e?n.push(e.toUpperCase()):n.push(e.toLowerCase())
})),n})(u),built_in:m},_=e=>e.map((e=>e.replace(/\|\d+$/,""))),h={variants:[{
match:[/new/,n.concat(c,"+"),n.concat("(?!",_(m).join("\\b|"),"\\b)"),i],scope:{
1:"keyword",4:"title.class"}}]},f=n.concat(a,"\\b(?!\\()"),E={variants:[{
match:[n.concat(/::/,n.lookahead(/(?!class\b)/)),f],scope:{2:"variable.constant"
}},{match:[/::/,/class/],scope:{2:"variable.language"}},{
match:[i,n.concat(/::/,n.lookahead(/(?!class\b)/)),f],scope:{1:"title.class",
3:"variable.constant"}},{match:[i,n.concat("::",n.lookahead(/(?!class\b)/))],
scope:{1:"title.class"}},{match:[i,/::/,/class/],scope:{1:"title.class",
3:"variable.language"}}]},y={scope:"attr",
match:n.concat(a,n.lookahead(":"),n.lookahead(/(?!::)/))},w={relevance:0,
begin:/\(/,end:/\)/,keywords:p,contains:[y,s,E,e.C_BLOCK_COMMENT_MODE,d,g,h]
},v={relevance:0,
match:[/\b/,n.concat("(?!fn\\b|function\\b|",_(b).join("\\b|"),"|",_(m).join("\\b|"),"\\b)"),a,n.concat(c,"*"),n.lookahead(/(?=\()/)],
scope:{3:"title.function.invoke"},contains:[w]};w.contains.push(v)
;const N=[y,E,e.C_BLOCK_COMMENT_MODE,d,g,h],k={
begin:n.concat(/#\[\s*\\?/,n.either(i,r)),beginScope:"meta",end:/]/,
endScope:"meta",keywords:{literal:u,keyword:["new","array"]},contains:[{
begin:/\[/,end:/]/,keywords:{literal:u,keyword:["new","array"]},
contains:["self",...N]},...N,{scope:"meta",variants:[{match:i},{match:r}]}]}
;return{case_insensitive:!1,keywords:p,
contains:[k,e.HASH_COMMENT_MODE,e.COMMENT("//","$"),e.COMMENT("/\\*","\\*/",{
contains:[{scope:"doctag",match:"@[A-Za-z]+"}]}),{match:/__halt_compiler\(\);/,
keywords:"__halt_compiler",starts:{scope:"comment",end:e.MATCH_NOTHING_RE,
contains:[{match:/\?>/,scope:"meta",endsParent:!0}]}},{scope:"meta",variants:[{
begin:/<\?php/,relevance:10},{begin:/<\?=/},{begin:/<\?/,relevance:.1},{
begin:/\?>/}]},{scope:"variable.language",match:/\$this\b/},s,v,E,{
match:[/const/,/\s/,a],scope:{1:"keyword",3:"variable.constant"}},h,{
scope:"function",relevance:0,beginKeywords:"fn function",end:/[;{]/,
excludeEnd:!0,illegal:"[$%\\[]",contains:[{beginKeywords:"use"
},e.UNDERSCORE_TITLE_MODE,{begin:"=>",endsParent:!0},{scope:"params",
begin:"\\(",end:"\\)",excludeBegin:!0,excludeEnd:!0,keywords:p,
contains:["self",k,s,E,e.C_BLOCK_COMMENT_MODE,d,g]}]},{scope:"class",variants:[{
beginKeywords:"enum",illegal:/[($"]/},{beginKeywords:"class interface trait",
illegal:/[:($"]/}],relevance:0,end:/\{/,excludeEnd:!0,contains:[{
beginKeywords:"extends implements"},e.UNDERSCORE_TITLE_MODE]},{
beginKeywords:"namespace",relevance:0,end:";",illegal:/[.']/,
contains:[e.inherit(e.UNDERSCORE_TITLE_MODE,{scope:"title.class"})]},{
beginKeywords:"use",relevance:0,end:";",contains:[{
match:/\b(as|const|function)\b/,scope:"keyword"},e.UNDERSCORE_TITLE_MODE]},d,g]}
},grmr_php_template:e=>({name:"PHP template",subLanguage:"xml",contains:[{
begin:/<\?(php|=)?/,end:/\?>/,subLanguage:"php",contains:[{begin:"/\\*",
end:"\\*/",skip:!0},{begin:'b"',end:'"',skip:!0},{begin:"b'",end:"'",skip:!0
},e.inherit(e.APOS_STRING_MODE,{illegal:null,className:null,contains:null,
skip:!0}),e.inherit(e.QUOTE_STRING_MODE,{illegal:null,className:null,
contains:null,skip:!0})]}]}),grmr_plaintext:e=>({name:"Plain text",
aliases:["text","txt"],disableAutodetect:!0}),grmr_python:e=>{
const n=e.regex,t=/[\p{XID_Start}_]\p{XID_Continue}*/u,a=["and","as","assert","async","await","break","case","class","continue","def","del","elif","else","except","finally","for","from","global","if","import","in","is","lambda","match","nonlocal|10","not","or","pass","raise","return","try","while","with","yield"],i={
$pattern:/[A-Za-z]\w+|__\w+__/,keyword:a,
built_in:["__import__","abs","all","any","ascii","bin","bool","breakpoint","bytearray","bytes","callable","chr","classmethod","compile","complex","delattr","dict","dir","divmod","enumerate","eval","exec","filter","float","format","frozenset","getattr","globals","hasattr","hash","help","hex","id","input","int","isinstance","issubclass","iter","len","list","locals","map","max","memoryview","min","next","object","oct","open","ord","pow","print","property","range","repr","reversed","round","set","setattr","slice","sorted","staticmethod","str","sum","super","tuple","type","vars","zip"],
literal:["__debug__","Ellipsis","False","None","NotImplemented","True"],
type:["Any","Callable","Coroutine","Dict","List","Literal","Generic","Optional","Sequence","Set","Tuple","Type","Union"]
},r={className:"meta",begin:/^(>>>|\.\.\.) /},s={className:"subst",begin:/\{/,
end:/\}/,keywords:i,illegal:/#/},o={begin:/\{\{/,relevance:0},l={
className:"string",contains:[e.BACKSLASH_ESCAPE],variants:[{
begin:/([uU]|[bB]|[rR]|[bB][rR]|[rR][bB])?'''/,end:/'''/,
contains:[e.BACKSLASH_ESCAPE,r],relevance:10},{
begin:/([uU]|[bB]|[rR]|[bB][rR]|[rR][bB])?"""/,end:/"""/,
contains:[e.BACKSLASH_ESCAPE,r],relevance:10},{
begin:/([fF][rR]|[rR][fF]|[fF])'''/,end:/'''/,
contains:[e.BACKSLASH_ESCAPE,r,o,s]},{begin:/([fF][rR]|[rR][fF]|[fF])"""/,
end:/"""/,contains:[e.BACKSLASH_ESCAPE,r,o,s]},{begin:/([uU]|[rR])'/,end:/'/,
relevance:10},{begin:/([uU]|[rR])"/,end:/"/,relevance:10},{
begin:/([bB]|[bB][rR]|[rR][bB])'/,end:/'/},{begin:/([bB]|[bB][rR]|[rR][bB])"/,
end:/"/},{begin:/([fF][rR]|[rR][fF]|[fF])'/,end:/'/,
contains:[e.BACKSLASH_ESCAPE,o,s]},{begin:/([fF][rR]|[rR][fF]|[fF])"/,end:/"/,
contains:[e.BACKSLASH_ESCAPE,o,s]},e.APOS_STRING_MODE,e.QUOTE_STRING_MODE]
},c="[0-9](_?[0-9])*",d=`(\\b(${c}))?\\.(${c})|\\b(${c})\\.`,g="\\b|"+a.join("|"),u={
className:"number",relevance:0,variants:[{
begin:`(\\b(${c})|(${d}))[eE][+-]?(${c})[jJ]?(?=${g})`},{begin:`(${d})[jJ]?`},{
begin:`\\b([1-9](_?[0-9])*|0+(_?0)*)[lLjJ]?(?=${g})`},{
begin:`\\b0[bB](_?[01])+[lL]?(?=${g})`},{begin:`\\b0[oO](_?[0-7])+[lL]?(?=${g})`
},{begin:`\\b0[xX](_?[0-9a-fA-F])+[lL]?(?=${g})`},{begin:`\\b(${c})[jJ](?=${g})`
}]},b={className:"comment",begin:n.lookahead(/# type:/),end:/$/,keywords:i,
contains:[{begin:/# type:/},{begin:/#/,end:/\b\B/,endsWithParent:!0}]},m={
className:"params",variants:[{className:"",begin:/\(\s*\)/,skip:!0},{begin:/\(/,
end:/\)/,excludeBegin:!0,excludeEnd:!0,keywords:i,
contains:["self",r,u,l,e.HASH_COMMENT_MODE]}]};return s.contains=[l,u,r],{
name:"Python",aliases:["py","gyp","ipython"],unicodeRegex:!0,keywords:i,
illegal:/(<\/|\?)|=>/,contains:[r,u,{scope:"variable.language",match:/\bself\b/
},{beginKeywords:"if",relevance:0},{match:/\bor\b/,scope:"keyword"
},l,b,e.HASH_COMMENT_MODE,{match:[/\bdef/,/\s+/,t],scope:{1:"keyword",
3:"title.function"},contains:[m]},{variants:[{
match:[/\bclass/,/\s+/,t,/\s*/,/\(\s*/,t,/\s*\)/]},{match:[/\bclass/,/\s+/,t]}],
scope:{1:"keyword",3:"title.class",6:"title.class.inherited"}},{
className:"meta",begin:/^[\t ]*@/,end:/(?=#)|$/,contains:[u,m,l]}]}},
grmr_python_repl:e=>({aliases:["pycon"],contains:[{className:"meta.prompt",
starts:{end:/ |$/,starts:{end:"$",subLanguage:"python"}},variants:[{
begin:/^>>>(?=[ ]|$)/},{begin:/^\.\.\.(?=[ ]|$)/}]}]}),grmr_r:e=>{
const n=e.regex,t=/(?:(?:[a-zA-Z]|\.[._a-zA-Z])[._a-zA-Z0-9]*)|\.(?!\d)/,a=n.either(/0[xX][0-9a-fA-F]+\.[0-9a-fA-F]*[pP][+-]?\d+i?/,/0[xX][0-9a-fA-F]+(?:[pP][+-]?\d+)?[Li]?/,/(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?[Li]?/),i=/[=!<>:]=|\|\||&&|:::?|<-|<<-|->>|->|\|>|[-+*\/?!$&|:<=>@^~]|\*\*/,r=n.either(/[()]/,/[{}]/,/\[\[/,/[[\]]/,/\\/,/,/)
;return{name:"R",keywords:{$pattern:t,
keyword:"function if in break next repeat else for while",
literal:"NULL NA TRUE FALSE Inf NaN NA_integer_|10 NA_real_|10 NA_character_|10 NA_complex_|10",
built_in:"LETTERS letters month.abb month.name pi T F abs acos acosh all any anyNA Arg as.call as.character as.complex as.double as.environment as.integer as.logical as.null.default as.numeric as.raw asin asinh atan atanh attr attributes baseenv browser c call ceiling class Conj cos cosh cospi cummax cummin cumprod cumsum digamma dim dimnames emptyenv exp expression floor forceAndCall gamma gc.time globalenv Im interactive invisible is.array is.atomic is.call is.character is.complex is.double is.environment is.expression is.finite is.function is.infinite is.integer is.language is.list is.logical is.matrix is.na is.name is.nan is.null is.numeric is.object is.pairlist is.raw is.recursive is.single is.symbol lazyLoadDBfetch length lgamma list log max min missing Mod names nargs nzchar oldClass on.exit pos.to.env proc.time prod quote range Re rep retracemem return round seq_along seq_len seq.int sign signif sin sinh sinpi sqrt standardGeneric substitute sum switch tan tanh tanpi tracemem trigamma trunc unclass untracemem UseMethod xtfrm"
},contains:[e.COMMENT(/#'/,/$/,{contains:[{scope:"doctag",match:/@examples/,
starts:{end:n.lookahead(n.either(/\n^#'\s*(?=@[a-zA-Z]+)/,/\n^(?!#')/)),
endsParent:!0}},{scope:"doctag",begin:"@param",end:/$/,contains:[{
scope:"variable",variants:[{match:t},{match:/`(?:\\.|[^`\\])+`/}],endsParent:!0
}]},{scope:"doctag",match:/@[a-zA-Z]+/},{scope:"keyword",match:/\\[a-zA-Z]+/}]
}),e.HASH_COMMENT_MODE,{scope:"string",contains:[e.BACKSLASH_ESCAPE],
variants:[e.END_SAME_AS_BEGIN({begin:/[rR]"(-*)\(/,end:/\)(-*)"/
}),e.END_SAME_AS_BEGIN({begin:/[rR]"(-*)\{/,end:/\}(-*)"/
}),e.END_SAME_AS_BEGIN({begin:/[rR]"(-*)\[/,end:/\](-*)"/
}),e.END_SAME_AS_BEGIN({begin:/[rR]'(-*)\(/,end:/\)(-*)'/
}),e.END_SAME_AS_BEGIN({begin:/[rR]'(-*)\{/,end:/\}(-*)'/
}),e.END_SAME_AS_BEGIN({begin:/[rR]'(-*)\[/,end:/\](-*)'/}),{begin:'"',end:'"',
relevance:0},{begin:"'",end:"'",relevance:0}]},{relevance:0,variants:[{scope:{
1:"operator",2:"number"},match:[i,a]},{scope:{1:"operator",2:"number"},
match:[/%[^%]*%/,a]},{scope:{1:"punctuation",2:"number"},match:[r,a]},{scope:{
2:"number"},match:[/[^a-zA-Z0-9._]|^/,a]}]},{scope:{3:"operator"},
match:[t,/\s+/,/<-/,/\s+/]},{scope:"operator",relevance:0,variants:[{match:i},{
match:/%[^%]*%/}]},{scope:"punctuation",relevance:0,match:r},{begin:"`",end:"`",
contains:[{begin:/\\./}]}]}},grmr_ruby:e=>{
const n=e.regex,t="([a-zA-Z_]\\w*[!?=]?|[-+~]@|<<|>>|=~|===?|<=>|[<>]=?|\\*\\*|[-/+%^&*~`|]|\\[\\]=?)",a=n.either(/\b([A-Z]+[a-z0-9]+)+/,/\b([A-Z]+[a-z0-9]+)+[A-Z]+/),i=n.concat(a,/(::\w+)*/),r={
"variable.constant":["__FILE__","__LINE__","__ENCODING__"],
"variable.language":["self","super"],
keyword:["alias","and","begin","BEGIN","break","case","class","defined","do","else","elsif","end","END","ensure","for","if","in","module","next","not","or","redo","require","rescue","retry","return","then","undef","unless","until","when","while","yield","include","extend","prepend","public","private","protected","raise","throw"],
built_in:["proc","lambda","attr_accessor","attr_reader","attr_writer","define_method","private_constant","module_function"],
literal:["true","false","nil"]},s={className:"doctag",begin:"@[A-Za-z]+"},o={
begin:"#<",end:">"},l=[e.COMMENT("#","$",{contains:[s]
}),e.COMMENT("^=begin","^=end",{contains:[s],relevance:10
}),e.COMMENT("^__END__",e.MATCH_NOTHING_RE)],c={className:"subst",begin:/#\{/,
end:/\}/,keywords:r},d={className:"string",contains:[e.BACKSLASH_ESCAPE,c],
variants:[{begin:/'/,end:/'/},{begin:/"/,end:/"/},{begin:/`/,end:/`/},{
begin:/%[qQwWx]?\(/,end:/\)/},{begin:/%[qQwWx]?\[/,end:/\]/},{
begin:/%[qQwWx]?\{/,end:/\}/},{begin:/%[qQwWx]?</,end:/>/},{begin:/%[qQwWx]?\//,
end:/\//},{begin:/%[qQwWx]?%/,end:/%/},{begin:/%[qQwWx]?-/,end:/-/},{
begin:/%[qQwWx]?\|/,end:/\|/},{begin:/\B\?(\\\d{1,3})/},{
begin:/\B\?(\\x[A-Fa-f0-9]{1,2})/},{begin:/\B\?(\\u\{?[A-Fa-f0-9]{1,6}\}?)/},{
begin:/\B\?(\\M-\\C-|\\M-\\c|\\c\\M-|\\M-|\\C-\\M-)[\x20-\x7e]/},{
begin:/\B\?\\(c|C-)[\x20-\x7e]/},{begin:/\B\?\\?\S/},{
begin:n.concat(/<<[-~]?'?/,n.lookahead(/(\w+)(?=\W)[^\n]*\n(?:[^\n]*\n)*?\s*\1\b/)),
contains:[e.END_SAME_AS_BEGIN({begin:/(\w+)/,end:/(\w+)/,
contains:[e.BACKSLASH_ESCAPE,c]})]}]},g="[0-9](_?[0-9])*",u={className:"number",
relevance:0,variants:[{
begin:`\\b([1-9](_?[0-9])*|0)(\\.(${g}))?([eE][+-]?(${g})|r)?i?\\b`},{
begin:"\\b0[dD][0-9](_?[0-9])*r?i?\\b"},{begin:"\\b0[bB][0-1](_?[0-1])*r?i?\\b"
},{begin:"\\b0[oO][0-7](_?[0-7])*r?i?\\b"},{
begin:"\\b0[xX][0-9a-fA-F](_?[0-9a-fA-F])*r?i?\\b"},{
begin:"\\b0(_?[0-7])+r?i?\\b"}]},b={variants:[{match:/\(\)/},{
className:"params",begin:/\(/,end:/(?=\))/,excludeBegin:!0,endsParent:!0,
keywords:r}]},m=[d,{variants:[{match:[/class\s+/,i,/\s+<\s+/,i]},{
match:[/\b(class|module)\s+/,i]}],scope:{2:"title.class",
4:"title.class.inherited"},keywords:r},{match:[/(include|extend)\s+/,i],scope:{
2:"title.class"},keywords:r},{relevance:0,match:[i,/\.new[. (]/],scope:{
1:"title.class"}},{relevance:0,match:/\b[A-Z][A-Z_0-9]+\b/,
className:"variable.constant"},{relevance:0,match:a,scope:"title.class"},{
match:[/def/,/\s+/,t],scope:{1:"keyword",3:"title.function"},contains:[b]},{
begin:e.IDENT_RE+"::"},{className:"symbol",
begin:e.UNDERSCORE_IDENT_RE+"(!|\\?)?:",relevance:0},{className:"symbol",
begin:":(?!\\s)",contains:[d,{begin:t}],relevance:0},u,{className:"variable",
begin:"(\\$\\W)|((\\$|@@?)(\\w+))(?=[^@$?])(?![A-Za-z])(?![@$?'])"},{
className:"params",begin:/\|(?!=)/,end:/\|/,excludeBegin:!0,excludeEnd:!0,
relevance:0,keywords:r},{begin:"("+e.RE_STARTERS_RE+"|unless)\\s*",
keywords:"unless",contains:[{className:"regexp",contains:[e.BACKSLASH_ESCAPE,c],
illegal:/\n/,variants:[{begin:"/",end:"/[a-z]*"},{begin:/%r\{/,end:/\}[a-z]*/},{
begin:"%r\\(",end:"\\)[a-z]*"},{begin:"%r!",end:"![a-z]*"},{begin:"%r\\[",
end:"\\][a-z]*"}]}].concat(o,l),relevance:0}].concat(o,l)
;c.contains=m,b.contains=m;const p=[{begin:/^\s*=>/,starts:{end:"$",contains:m}
},{className:"meta.prompt",
begin:"^([>?]>|[\\w#]+\\(\\w+\\):\\d+:\\d+[>*]|(\\w+-)?\\d+\\.\\d+\\.\\d+(p\\d+)?[^\\d][^>]+>)(?=[ ])",
starts:{end:"$",keywords:r,contains:m}}];return l.unshift(o),{name:"Ruby",
aliases:["rb","gemspec","podspec","thor","irb"],keywords:r,illegal:/\/\*/,
contains:[e.SHEBANG({binary:"ruby"})].concat(p).concat(l).concat(m)}},
grmr_rust:e=>{
const n=e.regex,t=/(r#)?/,a=n.concat(t,e.UNDERSCORE_IDENT_RE),i=n.concat(t,e.IDENT_RE),r={
className:"title.function.invoke",relevance:0,
begin:n.concat(/\b/,/(?!let|for|while|if|else|match\b)/,i,n.lookahead(/\s*\(/))
},s="([ui](8|16|32|64|128|size)|f(32|64))?",o=["drop ","Copy","Send","Sized","Sync","Drop","Fn","FnMut","FnOnce","ToOwned","Clone","Debug","PartialEq","PartialOrd","Eq","Ord","AsRef","AsMut","Into","From","Default","Iterator","Extend","IntoIterator","DoubleEndedIterator","ExactSizeIterator","SliceConcatExt","ToString","assert!","assert_eq!","bitflags!","bytes!","cfg!","col!","concat!","concat_idents!","debug_assert!","debug_assert_eq!","env!","eprintln!","panic!","file!","format!","format_args!","include_bytes!","include_str!","line!","local_data_key!","module_path!","option_env!","print!","println!","select!","stringify!","try!","unimplemented!","unreachable!","vec!","write!","writeln!","macro_rules!","assert_ne!","debug_assert_ne!"],l=["i8","i16","i32","i64","i128","isize","u8","u16","u32","u64","u128","usize","f32","f64","str","char","bool","Box","Option","Result","String","Vec"]
;return{name:"Rust",aliases:["rs"],keywords:{$pattern:e.IDENT_RE+"!?",type:l,
keyword:["abstract","as","async","await","become","box","break","const","continue","crate","do","dyn","else","enum","extern","false","final","fn","for","if","impl","in","let","loop","macro","match","mod","move","mut","override","priv","pub","ref","return","self","Self","static","struct","super","trait","true","try","type","typeof","union","unsafe","unsized","use","virtual","where","while","yield"],
literal:["true","false","Some","None","Ok","Err"],built_in:o},illegal:"</",
contains:[e.C_LINE_COMMENT_MODE,e.COMMENT("/\\*","\\*/",{contains:["self"]
}),e.inherit(e.QUOTE_STRING_MODE,{begin:/b?"/,illegal:null}),{
className:"symbol",begin:/'[a-zA-Z_][a-zA-Z0-9_]*(?!')/},{scope:"string",
variants:[{begin:/b?r(#*)"(.|\n)*?"\1(?!#)/},{begin:/b?'/,end:/'/,contains:[{
scope:"char.escape",match:/\\('|\w|x\w{2}|u\w{4}|U\w{8})/}]}]},{
className:"number",variants:[{begin:"\\b0b([01_]+)"+s},{begin:"\\b0o([0-7_]+)"+s
},{begin:"\\b0x([A-Fa-f0-9_]+)"+s},{
begin:"\\b(\\d[\\d_]*(\\.[0-9_]+)?([eE][+-]?[0-9_]+)?)"+s}],relevance:0},{
begin:[/fn/,/\s+/,a],className:{1:"keyword",3:"title.function"}},{
className:"meta",begin:"#!?\\[",end:"\\]",contains:[{className:"string",
begin:/"/,end:/"/,contains:[e.BACKSLASH_ESCAPE]}]},{
begin:[/let/,/\s+/,/(?:mut\s+)?/,a],className:{1:"keyword",3:"keyword",
4:"variable"}},{begin:[/for/,/\s+/,a,/\s+/,/in/],className:{1:"keyword",
3:"variable",5:"keyword"}},{begin:[/type/,/\s+/,a],className:{1:"keyword",
3:"title.class"}},{begin:[/(?:trait|enum|struct|union|impl|for)/,/\s+/,a],
className:{1:"keyword",3:"title.class"}},{begin:e.IDENT_RE+"::",keywords:{
keyword:"Self",built_in:o,type:l}},{className:"punctuation",begin:"->"},r]}},
grmr_scss:e=>{const n=te(e),t=se,a=re,i="@[a-z-]+",r={className:"variable",
begin:"(\\$[a-zA-Z-][a-zA-Z0-9_-]*)\\b",relevance:0};return{name:"SCSS",
case_insensitive:!0,illegal:"[=/|']",
contains:[e.C_LINE_COMMENT_MODE,e.C_BLOCK_COMMENT_MODE,n.CSS_NUMBER_MODE,{
className:"selector-id",begin:"#[A-Za-z0-9_-]+",relevance:0},{
className:"selector-class",begin:"\\.[A-Za-z0-9_-]+",relevance:0
},n.ATTRIBUTE_SELECTOR_MODE,{className:"selector-tag",
begin:"\\b("+ae.join("|")+")\\b",relevance:0},{className:"selector-pseudo",
begin:":("+a.join("|")+")"},{className:"selector-pseudo",
begin:":(:)?("+t.join("|")+")"},r,{begin:/\(/,end:/\)/,
contains:[n.CSS_NUMBER_MODE]},n.CSS_VARIABLE,{className:"attribute",
begin:"\\b("+oe.join("|")+")\\b"},{
begin:"\\b(whitespace|wait|w-resize|visible|vertical-text|vertical-ideographic|uppercase|upper-roman|upper-alpha|underline|transparent|top|thin|thick|text|text-top|text-bottom|tb-rl|table-header-group|table-footer-group|sw-resize|super|strict|static|square|solid|small-caps|separate|se-resize|scroll|s-resize|rtl|row-resize|ridge|right|repeat|repeat-y|repeat-x|relative|progress|pointer|overline|outside|outset|oblique|nowrap|not-allowed|normal|none|nw-resize|no-repeat|no-drop|newspaper|ne-resize|n-resize|move|middle|medium|ltr|lr-tb|lowercase|lower-roman|lower-alpha|loose|list-item|line|line-through|line-edge|lighter|left|keep-all|justify|italic|inter-word|inter-ideograph|inside|inset|inline|inline-block|inherit|inactive|ideograph-space|ideograph-parenthesis|ideograph-numeric|ideograph-alpha|horizontal|hidden|help|hand|groove|fixed|ellipsis|e-resize|double|dotted|distribute|distribute-space|distribute-letter|distribute-all-lines|disc|disabled|default|decimal|dashed|crosshair|collapse|col-resize|circle|char|center|capitalize|break-word|break-all|bottom|both|bolder|bold|block|bidi-override|below|baseline|auto|always|all-scroll|absolute|table|table-cell)\\b"
},{begin:/:/,end:/[;}{]/,relevance:0,
contains:[n.BLOCK_COMMENT,r,n.HEXCOLOR,n.CSS_NUMBER_MODE,e.QUOTE_STRING_MODE,e.APOS_STRING_MODE,n.IMPORTANT,n.FUNCTION_DISPATCH]
},{begin:"@(page|font-face)",keywords:{$pattern:i,keyword:"@page @font-face"}},{
begin:"@",end:"[{;]",returnBegin:!0,keywords:{$pattern:/[a-z-]+/,
keyword:"and or not only",attribute:ie.join(" ")},contains:[{begin:i,
className:"keyword"},{begin:/[a-z-]+(?=:)/,className:"attribute"
},r,e.QUOTE_STRING_MODE,e.APOS_STRING_MODE,n.HEXCOLOR,n.CSS_NUMBER_MODE]
},n.FUNCTION_DISPATCH]}},grmr_shell:e=>({name:"Shell Session",
aliases:["console","shellsession"],contains:[{className:"meta.prompt",
begin:/^\s{0,3}[/~\w\d[\]()@-]*[>%$#][ ]?/,starts:{end:/[^\\](?=\s*$)/,
subLanguage:"bash"}}]}),grmr_sql:e=>{
const n=e.regex,t=e.COMMENT("--","$"),a=["abs","acos","array_agg","asin","atan","avg","cast","ceil","ceiling","coalesce","corr","cos","cosh","count","covar_pop","covar_samp","cume_dist","dense_rank","deref","element","exp","extract","first_value","floor","json_array","json_arrayagg","json_exists","json_object","json_objectagg","json_query","json_table","json_table_primitive","json_value","lag","last_value","lead","listagg","ln","log","log10","lower","max","min","mod","nth_value","ntile","nullif","percent_rank","percentile_cont","percentile_disc","position","position_regex","power","rank","regr_avgx","regr_avgy","regr_count","regr_intercept","regr_r2","regr_slope","regr_sxx","regr_sxy","regr_syy","row_number","sin","sinh","sqrt","stddev_pop","stddev_samp","substring","substring_regex","sum","tan","tanh","translate","translate_regex","treat","trim","trim_array","unnest","upper","value_of","var_pop","var_samp","width_bucket"],i=a,r=["abs","acos","all","allocate","alter","and","any","are","array","array_agg","array_max_cardinality","as","asensitive","asin","asymmetric","at","atan","atomic","authorization","avg","begin","begin_frame","begin_partition","between","bigint","binary","blob","boolean","both","by","call","called","cardinality","cascaded","case","cast","ceil","ceiling","char","char_length","character","character_length","check","classifier","clob","close","coalesce","collate","collect","column","commit","condition","connect","constraint","contains","convert","copy","corr","corresponding","cos","cosh","count","covar_pop","covar_samp","create","cross","cube","cume_dist","current","current_catalog","current_date","current_default_transform_group","current_path","current_role","current_row","current_schema","current_time","current_timestamp","current_path","current_role","current_transform_group_for_type","current_user","cursor","cycle","date","day","deallocate","dec","decimal","decfloat","declare","default","define","delete","dense_rank","deref","describe","deterministic","disconnect","distinct","double","drop","dynamic","each","element","else","empty","end","end_frame","end_partition","end-exec","equals","escape","every","except","exec","execute","exists","exp","external","extract","false","fetch","filter","first_value","float","floor","for","foreign","frame_row","free","from","full","function","fusion","get","global","grant","group","grouping","groups","having","hold","hour","identity","in","indicator","initial","inner","inout","insensitive","insert","int","integer","intersect","intersection","interval","into","is","join","json_array","json_arrayagg","json_exists","json_object","json_objectagg","json_query","json_table","json_table_primitive","json_value","lag","language","large","last_value","lateral","lead","leading","left","like","like_regex","listagg","ln","local","localtime","localtimestamp","log","log10","lower","match","match_number","match_recognize","matches","max","member","merge","method","min","minute","mod","modifies","module","month","multiset","national","natural","nchar","nclob","new","no","none","normalize","not","nth_value","ntile","null","nullif","numeric","octet_length","occurrences_regex","of","offset","old","omit","on","one","only","open","or","order","out","outer","over","overlaps","overlay","parameter","partition","pattern","per","percent","percent_rank","percentile_cont","percentile_disc","period","portion","position","position_regex","power","precedes","precision","prepare","primary","procedure","ptf","range","rank","reads","real","recursive","ref","references","referencing","regr_avgx","regr_avgy","regr_count","regr_intercept","regr_r2","regr_slope","regr_sxx","regr_sxy","regr_syy","release","result","return","returns","revoke","right","rollback","rollup","row","row_number","rows","running","savepoint","scope","scroll","search","second","seek","select","sensitive","session_user","set","show","similar","sin","sinh","skip","smallint","some","specific","specifictype","sql","sqlexception","sqlstate","sqlwarning","sqrt","start","static","stddev_pop","stddev_samp","submultiset","subset","substring","substring_regex","succeeds","sum","symmetric","system","system_time","system_user","table","tablesample","tan","tanh","then","time","timestamp","timezone_hour","timezone_minute","to","trailing","translate","translate_regex","translation","treat","trigger","trim","trim_array","true","truncate","uescape","union","unique","unknown","unnest","update","upper","user","using","value","values","value_of","var_pop","var_samp","varbinary","varchar","varying","versioning","when","whenever","where","width_bucket","window","with","within","without","year","add","asc","collation","desc","final","first","last","view"].filter((e=>!a.includes(e))),s={
match:n.concat(/\b/,n.either(...i),/\s*\(/),relevance:0,keywords:{built_in:i}}
;function o(e){
return n.concat(/\b/,n.either(...e.map((e=>e.replace(/\s+/,"\\s+")))),/\b/)}
const l={scope:"keyword",
match:o(["create table","insert into","primary key","foreign key","not null","alter table","add constraint","grouping sets","on overflow","character set","respect nulls","ignore nulls","nulls first","nulls last","depth first","breadth first"]),
relevance:0};return{name:"SQL",case_insensitive:!0,illegal:/[{}]|<\//,keywords:{
$pattern:/\b[\w\.]+/,keyword:((e,{exceptions:n,when:t}={})=>{const a=t
;return n=n||[],e.map((e=>e.match(/\|\d+$/)||n.includes(e)?e:a(e)?e+"|0":e))
})(r,{when:e=>e.length<3}),literal:["true","false","unknown"],
type:["bigint","binary","blob","boolean","char","character","clob","date","dec","decfloat","decimal","float","int","integer","interval","nchar","nclob","national","numeric","real","row","smallint","time","timestamp","varchar","varying","varbinary"],
built_in:["current_catalog","current_date","current_default_transform_group","current_path","current_role","current_schema","current_transform_group_for_type","current_user","session_user","system_time","system_user","current_time","localtime","current_timestamp","localtimestamp"]
},contains:[{scope:"type",
match:o(["double precision","large object","with timezone","without timezone"])
},l,s,{scope:"variable",match:/@[a-z0-9][a-z0-9_]*/},{scope:"string",variants:[{
begin:/'/,end:/'/,contains:[{match:/''/}]}]},{begin:/"/,end:/"/,contains:[{
match:/""/}]},e.C_NUMBER_MODE,e.C_BLOCK_COMMENT_MODE,t,{scope:"operator",
match:/[-+*/=%^~]|&&?|\|\|?|!=?|<(?:=>?|<|>)?|>[>=]?/,relevance:0}]}},
grmr_swift:e=>{const n={match:/\s+/,relevance:0},t=e.COMMENT("/\\*","\\*/",{
contains:["self"]}),a=[e.C_LINE_COMMENT_MODE,t],i={match:[/\./,m(...ke,...xe)],
className:{2:"keyword"}},r={match:b(/\./,m(...Me)),relevance:0
},s=Me.filter((e=>"string"==typeof e)).concat(["_|0"]),o={variants:[{
className:"keyword",
match:m(...Me.filter((e=>"string"!=typeof e)).concat(Oe).map(Ne),...xe)}]},l={
$pattern:m(/\b\w+/,/#\w+/),keyword:s.concat(Ce),literal:Ae},c=[i,r,o],g=[{
match:b(/\./,m(...Te)),relevance:0},{className:"built_in",
match:b(/\b/,m(...Te),/(?=\()/)}],u={match:/->/,relevance:0},p=[u,{
className:"operator",relevance:0,variants:[{match:Ie},{match:`\\.(\\.|${De})+`}]
}],_="([0-9]_*)+",h="([0-9a-fA-F]_*)+",f={className:"number",relevance:0,
variants:[{match:`\\b(${_})(\\.(${_}))?([eE][+-]?(${_}))?\\b`},{
match:`\\b0x(${h})(\\.(${h}))?([pP][+-]?(${_}))?\\b`},{match:/\b0o([0-7]_*)+\b/
},{match:/\b0b([01]_*)+\b/}]},E=(e="")=>({className:"subst",variants:[{
match:b(/\\/,e,/[0\\tnr"']/)},{match:b(/\\/,e,/u\{[0-9a-fA-F]{1,8}\}/)}]
}),y=(e="")=>({className:"subst",match:b(/\\/,e,/[\t ]*(?:[\r\n]|\r\n)/)
}),w=(e="")=>({className:"subst",label:"interpol",begin:b(/\\/,e,/\(/),end:/\)/
}),v=(e="")=>({begin:b(e,/"""/),end:b(/"""/,e),contains:[E(e),y(e),w(e)]
}),N=(e="")=>({begin:b(e,/"/),end:b(/"/,e),contains:[E(e),w(e)]}),k={
className:"string",
variants:[v(),v("#"),v("##"),v("###"),N(),N("#"),N("##"),N("###")]
},x=[e.BACKSLASH_ESCAPE,{begin:/\[/,end:/\]/,relevance:0,
contains:[e.BACKSLASH_ESCAPE]}],O={begin:/\/[^\s](?=[^/\n]*\/)/,end:/\//,
contains:x},M=e=>{const n=b(e,/\//),t=b(/\//,e);return{begin:n,end:t,
contains:[...x,{scope:"comment",begin:`#(?!.*${t})`,end:/$/}]}},A={
scope:"regexp",variants:[M("###"),M("##"),M("#"),O]},S={match:b(/`/,$e,/`/)
},C=[S,{className:"variable",match:/\$\d+/},{className:"variable",
match:`\\$${Be}+`}],T=[{match:/(@|#(un)?)available/,scope:"keyword",starts:{
contains:[{begin:/\(/,end:/\)/,keywords:je,contains:[...p,f,k]}]}},{
scope:"keyword",match:b(/@/,m(...ze),d(m(/\(/,/\s+/)))},{scope:"meta",
match:b(/@/,$e)}],R={match:d(/\b[A-Z]/),relevance:0,contains:[{className:"type",
match:b(/(AV|CA|CF|CG|CI|CL|CM|CN|CT|MK|MP|MTK|MTL|NS|SCN|SK|UI|WK|XC)/,Be,"+")
},{className:"type",match:Fe,relevance:0},{match:/[?!]+/,relevance:0},{
match:/\.\.\./,relevance:0},{match:b(/\s+&\s+/,d(Fe)),relevance:0}]},D={
begin:/</,end:/>/,keywords:l,contains:[...a,...c,...T,u,R]};R.contains.push(D)
;const I={begin:/\(/,end:/\)/,relevance:0,keywords:l,contains:["self",{
match:b($e,/\s*:/),keywords:"_|0",relevance:0
},...a,A,...c,...g,...p,f,k,...C,...T,R]},L={begin:/</,end:/>/,
keywords:"repeat each",contains:[...a,R]},B={begin:/\(/,end:/\)/,keywords:l,
contains:[{begin:m(d(b($e,/\s*:/)),d(b($e,/\s+/,$e,/\s*:/))),end:/:/,
relevance:0,contains:[{className:"keyword",match:/\b_\b/},{className:"params",
match:$e}]},...a,...c,...p,f,k,...T,R,I],endsParent:!0,illegal:/["']/},$={
match:[/(func|macro)/,/\s+/,m(S.match,$e,Ie)],className:{1:"keyword",
3:"title.function"},contains:[L,B,n],illegal:[/\[/,/%/]},F={
match:[/\b(?:subscript|init[?!]?)/,/\s*(?=[<(])/],className:{1:"keyword"},
contains:[L,B,n],illegal:/\[|%/},z={match:[/operator/,/\s+/,Ie],className:{
1:"keyword",3:"title"}},j={begin:[/precedencegroup/,/\s+/,Fe],className:{
1:"keyword",3:"title"},contains:[R],keywords:[...Se,...Ae],end:/}/},U={
begin:[/(struct|protocol|class|extension|enum|actor)/,/\s+/,$e,/\s*/],
beginScope:{1:"keyword",3:"title.class"},keywords:l,contains:[L,...c,{begin:/:/,
end:/\{/,keywords:l,contains:[{scope:"title.class.inherited",match:Fe},...c],
relevance:0}]};for(const e of k.variants){
const n=e.contains.find((e=>"interpol"===e.label));n.keywords=l
;const t=[...c,...g,...p,f,k,...C];n.contains=[...t,{begin:/\(/,end:/\)/,
contains:["self",...t]}]}return{name:"Swift",keywords:l,contains:[...a,$,F,{
match:[/class\b/,/\s+/,/func\b/,/\s+/,/\b[A-Za-z_][A-Za-z0-9_]*\b/],scope:{
1:"keyword",3:"keyword",5:"title.function"}},{match:[/class\b/,/\s+/,/var\b/],
scope:{1:"keyword",3:"keyword"}},U,z,j,{beginKeywords:"import",end:/$/,
contains:[...a],relevance:0},A,...c,...g,...p,f,k,...C,...T,R,I]}},
grmr_typescript:e=>{
const n=e.regex,t=ve(e),a=me,i=["any","void","number","boolean","string","object","never","symbol","bigint","unknown"],r={
begin:[/namespace/,/\s+/,e.IDENT_RE],beginScope:{1:"keyword",3:"title.class"}
},s={beginKeywords:"interface",end:/\{/,excludeEnd:!0,keywords:{
keyword:"interface extends",built_in:i},contains:[t.exports.CLASS_REFERENCE]
},o={$pattern:me,
keyword:pe.concat(["type","interface","public","private","protected","implements","declare","abstract","readonly","enum","override","satisfies"]),
literal:_e,built_in:we.concat(i),"variable.language":ye},l={className:"meta",
begin:"@"+a},c=(e,n,t)=>{const a=e.contains.findIndex((e=>e.label===n))
;if(-1===a)throw Error("can not find mode to replace");e.contains.splice(a,1,t)}
;Object.assign(t.keywords,o),t.exports.PARAMS_CONTAINS.push(l)
;const d=t.contains.find((e=>"attr"===e.scope)),g=Object.assign({},d,{
match:n.concat(a,n.lookahead(/\s*\?:/))})
;return t.exports.PARAMS_CONTAINS.push([t.exports.CLASS_REFERENCE,d,g]),
t.contains=t.contains.concat([l,r,s,g]),
c(t,"shebang",e.SHEBANG()),c(t,"use_strict",{className:"meta",relevance:10,
begin:/^\s*['"]use strict['"]/
}),t.contains.find((e=>"func.def"===e.label)).relevance=0,Object.assign(t,{
name:"TypeScript",aliases:["ts","tsx","mts","cts"]}),t},grmr_vbnet:e=>{
const n=e.regex,t=/\d{1,2}\/\d{1,2}\/\d{4}/,a=/\d{4}-\d{1,2}-\d{1,2}/,i=/(\d|1[012])(:\d+){0,2} *(AM|PM)/,r=/\d{1,2}(:\d{1,2}){1,2}/,s={
className:"literal",variants:[{begin:n.concat(/# */,n.either(a,t),/ *#/)},{
begin:n.concat(/# */,r,/ *#/)},{begin:n.concat(/# */,i,/ *#/)},{
begin:n.concat(/# */,n.either(a,t),/ +/,n.either(i,r),/ *#/)}]
},o=e.COMMENT(/'''/,/$/,{contains:[{className:"doctag",begin:/<\/?/,end:/>/}]
}),l=e.COMMENT(null,/$/,{variants:[{begin:/'/},{begin:/([\t ]|^)REM(?=\s)/}]})
;return{name:"Visual Basic .NET",aliases:["vb"],case_insensitive:!0,
classNameAliases:{label:"symbol"},keywords:{
keyword:"addhandler alias aggregate ansi as async assembly auto binary by byref byval call case catch class compare const continue custom declare default delegate dim distinct do each equals else elseif end enum erase error event exit explicit finally for friend from function get global goto group handles if implements imports in inherits interface into iterator join key let lib loop me mid module mustinherit mustoverride mybase myclass namespace narrowing new next notinheritable notoverridable of off on operator option optional order overloads overridable overrides paramarray partial preserve private property protected public raiseevent readonly redim removehandler resume return select set shadows shared skip static step stop structure strict sub synclock take text then throw to try unicode until using when where while widening with withevents writeonly yield",
built_in:"addressof and andalso await directcast gettype getxmlnamespace is isfalse isnot istrue like mod nameof new not or orelse trycast typeof xor cbool cbyte cchar cdate cdbl cdec cint clng cobj csbyte cshort csng cstr cuint culng cushort",
type:"boolean byte char date decimal double integer long object sbyte short single string uinteger ulong ushort",
literal:"true false nothing"},
illegal:"//|\\{|\\}|endif|gosub|variant|wend|^\\$ ",contains:[{
className:"string",begin:/"(""|[^/n])"C\b/},{className:"string",begin:/"/,
end:/"/,illegal:/\n/,contains:[{begin:/""/}]},s,{className:"number",relevance:0,
variants:[{begin:/\b\d[\d_]*((\.[\d_]+(E[+-]?[\d_]+)?)|(E[+-]?[\d_]+))[RFD@!#]?/
},{begin:/\b\d[\d_]*((U?[SIL])|[%&])?/},{begin:/&H[\dA-F_]+((U?[SIL])|[%&])?/},{
begin:/&O[0-7_]+((U?[SIL])|[%&])?/},{begin:/&B[01_]+((U?[SIL])|[%&])?/}]},{
className:"label",begin:/^\w+:/},o,l,{className:"meta",
begin:/[\t ]*#(const|disable|else|elseif|enable|end|externalsource|if|region)\b/,
end:/$/,keywords:{
keyword:"const disable else elseif enable end externalsource if region then"},
contains:[l]}]}},grmr_wasm:e=>{e.regex;const n=e.COMMENT(/\(;/,/;\)/)
;return n.contains.push("self"),{name:"WebAssembly",keywords:{$pattern:/[\w.]+/,
keyword:["anyfunc","block","br","br_if","br_table","call","call_indirect","data","drop","elem","else","end","export","func","global.get","global.set","local.get","local.set","local.tee","get_global","get_local","global","if","import","local","loop","memory","memory.grow","memory.size","module","mut","nop","offset","param","result","return","select","set_global","set_local","start","table","tee_local","then","type","unreachable"]
},contains:[e.COMMENT(/;;/,/$/),n,{match:[/(?:offset|align)/,/\s*/,/=/],
className:{1:"keyword",3:"operator"}},{className:"variable",begin:/\$[\w_]+/},{
match:/(\((?!;)|\))+/,className:"punctuation",relevance:0},{
begin:[/(?:func|call|call_indirect)/,/\s+/,/\$[^\s)]+/],className:{1:"keyword",
3:"title.function"}},e.QUOTE_STRING_MODE,{match:/(i32|i64|f32|f64)(?!\.)/,
className:"type"},{className:"keyword",
match:/\b(f32|f64|i32|i64)(?:\.(?:abs|add|and|ceil|clz|const|convert_[su]\/i(?:32|64)|copysign|ctz|demote\/f64|div(?:_[su])?|eqz?|extend_[su]\/i32|floor|ge(?:_[su])?|gt(?:_[su])?|le(?:_[su])?|load(?:(?:8|16|32)_[su])?|lt(?:_[su])?|max|min|mul|nearest|neg?|or|popcnt|promote\/f32|reinterpret\/[fi](?:32|64)|rem_[su]|rot[lr]|shl|shr_[su]|store(?:8|16|32)?|sqrt|sub|trunc(?:_[su]\/f(?:32|64))?|wrap\/i64|xor))\b/
},{className:"number",relevance:0,
match:/[+-]?\b(?:\d(?:_?\d)*(?:\.\d(?:_?\d)*)?(?:[eE][+-]?\d(?:_?\d)*)?|0x[\da-fA-F](?:_?[\da-fA-F])*(?:\.[\da-fA-F](?:_?[\da-fA-D])*)?(?:[pP][+-]?\d(?:_?\d)*)?)\b|\binf\b|\bnan(?::0x[\da-fA-F](?:_?[\da-fA-D])*)?\b/
}]}},grmr_xml:e=>{
const n=e.regex,t=n.concat(/[\p{L}_]/u,n.optional(/[\p{L}0-9_.-]*:/u),/[\p{L}0-9_.-]*/u),a={
className:"symbol",begin:/&[a-z]+;|&#[0-9]+;|&#x[a-f0-9]+;/},i={begin:/\s/,
contains:[{className:"keyword",begin:/#?[a-z_][a-z1-9_-]+/,illegal:/\n/}]
},r=e.inherit(i,{begin:/\(/,end:/\)/}),s=e.inherit(e.APOS_STRING_MODE,{
className:"string"}),o=e.inherit(e.QUOTE_STRING_MODE,{className:"string"}),l={
endsWithParent:!0,illegal:/</,relevance:0,contains:[{className:"attr",
begin:/[\p{L}0-9._:-]+/u,relevance:0},{begin:/=\s*/,relevance:0,contains:[{
className:"string",endsParent:!0,variants:[{begin:/"/,end:/"/,contains:[a]},{
begin:/'/,end:/'/,contains:[a]},{begin:/[^\s"'=<>`]+/}]}]}]};return{
name:"HTML, XML",
aliases:["html","xhtml","rss","atom","xjb","xsd","xsl","plist","wsf","svg"],
case_insensitive:!0,unicodeRegex:!0,contains:[{className:"meta",begin:/<![a-z]/,
end:/>/,relevance:10,contains:[i,o,s,r,{begin:/\[/,end:/\]/,contains:[{
className:"meta",begin:/<![a-z]/,end:/>/,contains:[i,r,o,s]}]}]
},e.COMMENT(/<!--/,/-->/,{relevance:10}),{begin:/<!\[CDATA\[/,end:/\]\]>/,
relevance:10},a,{className:"meta",end:/\?>/,variants:[{begin:/<\?xml/,
relevance:10,contains:[o]},{begin:/<\?[a-z][a-z0-9]+/}]},{className:"tag",
begin:/<style(?=\s|>)/,end:/>/,keywords:{name:"style"},contains:[l],starts:{
end:/<\/style>/,returnEnd:!0,subLanguage:["css","xml"]}},{className:"tag",
begin:/<script(?=\s|>)/,end:/>/,keywords:{name:"script"},contains:[l],starts:{
end:/<\/script>/,returnEnd:!0,subLanguage:["javascript","handlebars","xml"]}},{
className:"tag",begin:/<>|<\/>/},{className:"tag",
begin:n.concat(/</,n.lookahead(n.concat(t,n.either(/\/>/,/>/,/\s/)))),
end:/\/?>/,contains:[{className:"name",begin:t,relevance:0,starts:l}]},{
className:"tag",begin:n.concat(/<\//,n.lookahead(n.concat(t,/>/))),contains:[{
className:"name",begin:t,relevance:0},{begin:/>/,relevance:0,endsParent:!0}]}]}
},grmr_yaml:e=>{
const n="true false yes no null",t="[\\w#;/?:@&=+$,.~*'()[\\]]+",a={
className:"string",relevance:0,variants:[{begin:/"/,end:/"/},{begin:/\S+/}],
contains:[e.BACKSLASH_ESCAPE,{className:"template-variable",variants:[{
begin:/\{\{/,end:/\}\}/},{begin:/%\{/,end:/\}/}]}]},i=e.inherit(a,{variants:[{
begin:/'/,end:/'/,contains:[{begin:/''/,relevance:0}]},{begin:/"/,end:/"/},{
begin:/[^\s,{}[\]]+/}]}),r={end:",",endsWithParent:!0,excludeEnd:!0,keywords:n,
relevance:0},s={begin:/\{/,end:/\}/,contains:[r],illegal:"\\n",relevance:0},o={
begin:"\\[",end:"\\]",contains:[r],illegal:"\\n",relevance:0},l=[{
className:"attr",variants:[{begin:/[\w*@][\w*@ :()\./-]*:(?=[ \t]|$)/},{
begin:/"[\w*@][\w*@ :()\./-]*":(?=[ \t]|$)/},{
begin:/'[\w*@][\w*@ :()\./-]*':(?=[ \t]|$)/}]},{className:"meta",
begin:"^---\\s*$",relevance:10},{className:"string",
begin:"[\\|>]([1-9]?[+-])?[ ]*\\n( +)[^ ][^\\n]*\\n(\\2[^\\n]+\\n?)*"},{
begin:"<%[%=-]?",end:"[%-]?%>",subLanguage:"ruby",excludeBegin:!0,excludeEnd:!0,
relevance:0},{className:"type",begin:"!\\w+!"+t},{className:"type",
begin:"!<"+t+">"},{className:"type",begin:"!"+t},{className:"type",begin:"!!"+t
},{className:"meta",begin:"&"+e.UNDERSCORE_IDENT_RE+"$"},{className:"meta",
begin:"\\*"+e.UNDERSCORE_IDENT_RE+"$"},{className:"bullet",begin:"-(?=[ ]|$)",
relevance:0},e.HASH_COMMENT_MODE,{beginKeywords:n,keywords:{literal:n}},{
className:"number",
begin:"\\b[0-9]{4}(-[0-9][0-9]){0,2}([Tt \\t][0-9][0-9]?(:[0-9][0-9]){2})?(\\.[0-9]*)?([ \\t])*(Z|[-+][0-9][0-9]?(:[0-9][0-9])?)?\\b"
},{className:"number",begin:e.C_NUMBER_RE+"\\b",relevance:0},s,o,{
className:"string",relevance:0,begin:/'/,end:/'/,contains:[{match:/''/,
scope:"char.escape",relevance:0}]},a],c=[...l]
;return c.pop(),c.push(i),r.contains=c,{name:"YAML",case_insensitive:!0,
aliases:["yml"],contains:l}}});const Pe=ne;for(const e of Object.keys(Ue)){
const n=e.replace("grmr_","").replace("_","-");Pe.registerLanguage(n,Ue[e])}
return Pe}()
;"object"==typeof exports&&"undefined"!=typeof module&&(module.exports=hljs);;
/* Document requests are measured on the server. Report only changes of the visible screen. */
const siteViews = (() => {
  const pagePath = location.pathname.replace(/\/$/, '');
  const documentName = {
    '/app': 'app', '/platform': 'platform', '/s/index.html': 'app', '/s/platform.html': 'platform'
  }[pagePath] || 'landing';
  let active = documentName;
  let identity = null;

  function report(page) {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    const id = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
    const body = new Blob([JSON.stringify({page, id})], {type: 'application/json'});
    if (!navigator.sendBeacon?.('/api/public/view', body)) {
      fetch('/api/public/view', {method: 'POST', body, credentials: 'same-origin', keepalive: true}).catch(() => {});
    }
  }

  function show(screen, {initial = false, context = ''} = {}) {
    const page = documentName + ':' + screen;
    const next = page + ':' + context;
    if (next === identity) return;
    identity = next;
    active = page;
    if (!initial) report(page);
  }

  function onHash(initial) {
    const screen = location.hash.slice(1);
    const landing = ['manifesto', 'flow', 'start', 'features', 'research', 'forge', 'skill', 'trust', 'community', 'faq'];
    const app = ['project-tasks', 'conversation', 'coordination-page', 'delivery', 'team-settings'];
    if (documentName === 'landing' && landing.includes(screen)) show(screen, {initial});
    if (documentName === 'app' && app.includes(screen)) show(screen, {initial});
  }

  onHash(true);
  window.addEventListener('hashchange', () => onHash(false));
  window.addEventListener('pageshow', event => { if (event.persisted) report(active); });
  return {show};
})();
;
/* 协作中台前端。动态文本一律经过 esc() 再写入 innerHTML。 */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const _u = new URL(location.href), _hp = new URLSearchParams(location.hash.slice(1)), _code = _hp.get('code');
const LEGACY_HOSTS = new Set(['199.7.140.33', '199.7.140.112']);
const publicOrigin = LEGACY_HOSTS.has(location.hostname) ? 'https://www.teamagents.top' : location.origin;
if (LEGACY_HOSTS.has(location.hostname)) {
  const target = 'https://www.teamagents.top' + location.pathname + location.search + location.hash;
  document.addEventListener('DOMContentLoaded', () => {
    const bar = document.createElement('div');
    bar.style.cssText = 'position:fixed;inset:0 0 auto 0;z-index:9999;background:#18304f;color:#fff;padding:10px 16px;text-align:center;font-size:14px;';
    bar.innerHTML = '当前旧地址已停止维护，请前往正式站点：<a href="' + esc(target) + '" style="color:#82aaff;font-weight:600;margin:0 8px;">www.teamagents.top</a> 或 <a href="https://teamworkagent.top" style="color:#61dbc5;font-weight:600;margin:0 8px;">teamworkagent.top</a>';
    document.body.prepend(bar);
  });
}
/* 一次性登录码：#code=ic_… 换取令牌后立即从地址栏移除；不再接受链接里直接携带长期令牌（#t= / ?t=） */
if (_hp.has('t') || _u.searchParams.has('t')) {
  _u.searchParams.delete('t'); _hp.delete('t');
  history.replaceState(null, '', _u.pathname + _u.search + (_hp.toString() ? '#' + _hp : ''));
}
const LOGIN_CODE_READY = !_code ? Promise.resolve() : (async () => {
  _hp.delete('code');
  history.replaceState(null, '', _u.pathname + _u.search + (_hp.toString() ? '#' + _hp : ''));
  try {
    const r = await fetch('/api/install-code/exchange', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({code: _code})});
    const d = await r.json();
    if (d.ok && d.token) { forgetReviewTab(); localStorage.setItem('tm_token', d.token); localStorage.setItem('tm_entry', 'token'); location.reload(); }
  } catch (_) { /* 码无效或过期时停留在登录页 */ }
})();
const reviewSessionKey='tm_review_session';
let rdOverview, rdHumanFlight, rdActive=false,rdCycle=0;
const rdReads=new Map();
async function reviewScope(d){
  if(!d?.team_id||d.me?.id!==3||d.project_id!=='default'||!globalThis.crypto?.subtle)return false;
  const buf=await crypto.subtle.digest('SHA-256',new TextEncoder().encode([d.team_id,3,'default'].join(':')));
  return Array.from(new Uint8Array(buf),n=>n.toString(16).padStart(2,'0')).join('')==='__REVIEW_SCOPE_SHA256__';
}
function forgetCurrent(token,exit=true){
  if(!token)return;
  const key='tm_saved_teams', saved=localStorage.getItem(key);
  if(saved){
    try{
      const list=JSON.parse(saved), rest=list.filter(t=>t?.token!==token);
      if(rest.length!==list.length)rest.length?localStorage.setItem(key,JSON.stringify(rest)):localStorage.removeItem(key);
    }catch{if(saved.includes(token))localStorage.removeItem(key)}
  }
  localStorage.removeItem('tm_project_'+token);
  if(localStorage.getItem('tm_token')===token){
    localStorage.removeItem('tm_token');
    localStorage.removeItem('tm_entry');
  }
  if(exit&&sessionStorage.getItem(reviewSessionKey)===token)sessionStorage.removeItem(reviewSessionKey);
}
function useReviewTab(token){
  sessionStorage.setItem(reviewSessionKey,token);
  forgetCurrent(token,false);
}
function forgetReviewTab(){
  const token=sessionStorage.getItem(reviewSessionKey);
  if(token)forgetCurrent(token);
}


// Retire inactive reviewer credentials from older saved-team entries.
async function cleanLegacyReviewEntries(){
  for(const t of savedTeams()){
    if(t.member!=='评审体验员'||!t.team_id||t.token===TOKEN)continue;
    if(await reviewScope({team_id:t.team_id,me:{id:3},project_id:'default'}) &&
       t.token!==localStorage.getItem('tm_token') && t.token!==TOKEN)forgetCurrent(t.token);
  }
}
setTimeout(()=>cleanLegacyReviewEntries().catch(()=>{}),0);

let TOKEN = sessionStorage.getItem(reviewSessionKey) || localStorage.getItem('tm_token') || '', ME = null, LASTEV = 0, TIMER = null, TICK = null;
/* 功能开关：低频模块默认关闭。服务端在 /api/overview 返回本团队已启用的模块；未读到之前一律视为关闭，不发请求。
   带 data-feature 的入口按开关显示或隐藏；路由本身也由服务端拦截。 */
const FEATURE_KEYS = ['forge', 'network', 'a2a', 'pilot', 'runners', 'org_view', 'proactive'];   // 第 05 段：新增主动提醒开关
let FEATURES = {};
function featureOn(key) { return !FEATURE_KEYS.includes(key) || FEATURES[key] === true; }
function featureSignature() { return FEATURE_KEYS.map(k => featureOn(k) ? 1 : 0).join(''); }
function applyFeatures(map) {
  const before = featureSignature();
  FEATURES = map && typeof map === 'object' ? map : {};
  document.querySelectorAll('[data-feature]').forEach(el => {
    if (el.closest('.pf-sidebar')) return;
    el.hidden = !featureOn(el.dataset.feature) || (el.classList.contains('adm') && ME?.role !== 'admin');
  });
  if (before !== featureSignature()) document.dispatchEvent(new CustomEvent('teamagent:features'));
}
document.addEventListener('teamagent:features', () => {
  if (!ME) return;
  window.refreshSurfacePanel?.(PROJECT_ID, PROJECT_KIND);
  if (document.getElementById('manage-engine')?.open) showForge();
});
let PROJECT_ID = localStorage.getItem('tm_project_' + TOKEN) || 'default';
const backlinkProject = _u.searchParams.get('project') || '';
const backlinkTeam = _u.searchParams.get('team') || '';
if (/^\d+$/.test(_u.searchParams.get('ledger') || '') && /^(default|[a-f0-9]{32})$/.test(backlinkProject) &&
    TOKEN && (backlinkTeam === 'legacy' ? /^tm_[a-f0-9]{32}$/.test(TOKEN) : TOKEN.startsWith('tm_' + backlinkTeam + '_'))) {
  PROJECT_ID = backlinkProject;
}
let O = null, SIG = '', FIRST = true, DOM = 1, SEEN = {}, NEW = new Set();
let serverClock = null, projectClock = null, resumeClock = false;
let PROJECT_KIND = '', PROJECT_STATE = '', RESEARCH_BOARD = null;
const STAT = {todo: '待办', doing: '进行中', review: '待审', done: '完成', blocked: '受阻'};
const GLY = {done: '✓', blocked: '!', review: '', doing: '', todo: ''};
const colorOf = (o, id) => { const i = o.members.findIndex(m => m.id === id); return i < 0 ? '#8893a7' : `var(--m${i % 4})`; };

const workspaceDraftPrefix = 'tm_draft_v1/';
let workspaceDraftsClosed = false;
function workspaceDraftScope() {
  const account = ME?.account_id != null ? `account/${ME.account_id}/` :
    localStorage.getItem('tm_entry') === 'account' ? '' : 'member/';
  return ME?.team_id && account ? `${workspaceDraftPrefix}${account}${encodeURIComponent(ME.team_id)}/${ME.id}/` : '';
}
function readWorkspaceDraft(key) {
  try { return key ? JSON.parse(localStorage.getItem(key)) : null; } catch { return null; }
}
function writeWorkspaceDraft(key, draft) {
  if (!key || workspaceDraftsClosed) return;
  try { if (draft) localStorage.setItem(key, JSON.stringify(draft)); else localStorage.removeItem(key); } catch { /* local storage unavailable */ }
}
function clearWorkspaceDrafts(scope) {
  workspaceDraftsClosed = true;
  if (!scope) return;
  try { Object.keys(localStorage).filter(key => key.startsWith(scope)).forEach(key => localStorage.removeItem(key)); } catch { /* local storage unavailable */ }
}

const sleep = ms => new Promise(r => setTimeout(r, ms));
const netError = (msg, status) => { const e = new Error(msg); e.net = true; e.status = status || 0; return e; };
/* 网关(Cloud Pivot nginx)偶尔会对健康的 hub 返回 502/503/504 空响应或断开连接:
   GET 自动重试 2 次(0.5s / 1.5s)，POST 不自动重试(可能已生效)。只有真正的 HTTP 401 才会退出登录。 */
function api(path,body) {
  if(body!==undefined||!rdActive||!TOKEN||(!path.startsWith('/api/repo/')&& !path.startsWith('/api/assets?') && path!=='/api/assets/inbox'))return rdRequest(path,body);
  const key=JSON.stringify([TOKEN,PROJECT_ID,path]);
  if(!rdReads.has(key))rdReads.set(key,rdRequest(path).finally(()=>rdReads.delete(key)));
  return rdReads.get(key);
}
async function rdRequest(path,body) {
  const isGet = body === undefined, tries = isGet ? 3 : 1;
  /* 账号已登录但还没有团队时没有成员令牌：团队接口不发请求，避免 401 把人退回登录页 */
  if (!TOKEN) { const e = new Error('请先在“团队与账号”中创建或加入团队'); e.noTeam = true; throw e; }
  let last = netError('网络异常');
  for (let i = 0; i < tries; i++) {
    if (i) await sleep(i === 1 ? 500 : 1500);
    let r, txt;
    try {
      r = await fetch(path, {
        method: isGet ? 'GET' : 'POST',
        headers: {'Authorization': 'Bearer ' + TOKEN, 'Content-Type': 'application/json','X-Project-ID':PROJECT_ID,
          ...(path === '/api/overview' && localStorage.getItem('tm_entry') === 'account' ? {'X-TeamAgent-Entry': 'account'} : {})},
        body: isGet ? undefined : JSON.stringify(body)});
      if (r.status === 401) {
        const accountMode=entryMode()==='account'; forgetCurrent(TOKEN); TOKEN = '';
        // 账号登录进入的团队令牌失效（如被移出团队）：回到账号的团队列表，而不是退出登录
        if (accountMode) {localStorage.setItem('tm_entry','account');location.reload();} else showLogin();
        const e = new Error('401'); e.status = 401; throw e;
      }
      txt = await r.text();
    } catch (e) { if (e.status === 401) throw e; last = netError('网络异常：' + (e.message || e)); continue; }
    if (isGet && (r.status === 502 || r.status === 503 || r.status === 504)) { last = netError('网关暂时不可用 (' + r.status + ')', r.status); continue; }
    let j = null;
    try { j = txt ? JSON.parse(txt) : null; } catch (e) { /* 非 JSON */ }
    if (j?.project_not_found && PROJECT_ID !== 'default') {
      if (isGet) {
        PROJECT_ID = 'default';
        localStorage.removeItem('tm_project_' + TOKEN);
        return api(path, body);
      }
      j.error = j.error || '当前项目已失效或不存在，请刷新并切换项目后重试';
      Object.defineProperty(j, '_status', {value: r.status, configurable: true});
      return j;
    }
    if (j && typeof j === 'object') {
      Object.defineProperty(j, '_status', {value: r.status, configurable: true});
      return j;
    }
    last = netError(txt ? '响应不是 JSON (' + r.status + ')' : '空响应 (' + r.status + ')', r.status);
  }
  throw last;
}
function toast(msg, kind = '') {
  const t = document.createElement('div'); t.className = 'toast ' + kind; t.textContent = msg;
  $('toasts').appendChild(t);
  setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 280); }, 3800);
}
function countTo(el, to, fmt = v => Math.round(v)) {
  const from = parseFloat(el.dataset.v || 0); el.dataset.v = to;
  if (from === to) { el.textContent = fmt(to); return; }
  const t0 = performance.now();
  const step = now => {
    const p = Math.min(1, (now - t0) / 800), e = 1 - Math.pow(1 - p, 3);
    el.textContent = fmt(from + (to - from) * e);
    if (p < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
let pend = 0;
function busy(on) { pend = Math.max(0, pend + (on ? 1 : -1)); $('jobbar').classList.toggle('on', pend > 0); }
async function withBtn(btn, fn) {
  btn.disabled = true; btn.classList.add('busy'); busy(true);
  try { return await fn(); } finally { btn.disabled = btn.dataset.cooldown === '1'; btn.classList.remove('busy'); busy(false); }
}
async function waitJob(id) {
  let fails = 0;
  for (;;) {
    try {
      const r = await api('/api/jobs/' + id);
      if (r && (r.missing || r._status === 404 || (!r.ok && !r.job))) {
        const err = new Error(r.error || '作业不存在或已过期，请重试');
        err.status = r._status || 404;
        err.missing = true;
        throw err;
      }
      const j = r && r.job;
      fails = 0;
      if (j && j.state !== 'running') return j;
    } catch (e) { if (e.status === 401 || e.status === 404 || e.missing || ++fails >= 5) throw e; }   // 网关抖动时多等几轮
    await sleep(1800);
  }
}
/* ---------- 项目时钟 ---------- */
const serverNow = () => serverClock && serverClock.ts + (performance.now() - serverClock.at) / 1000;

function syncClock(o, project) {
  // Status polling must not move the clock. Recalibrate only after a suspension with measurable drift.
  if (!serverClock || (resumeClock && Math.abs(o.server_ts - serverNow()) > 2)) {
    serverClock = {ts: o.server_ts, at: performance.now()};
  }
  resumeClock = false;
  const end = o.ends_at ?? (o.deadline_ts || (o.start_ts ? o.start_ts + o.duration_min * 60 : null));
  const key = JSON.stringify([project, o.start_ts, end, o.deadline_ts ? null : o.duration_min]);
  if (projectClock?.key === key) return false;
  const start = o.start_ts || o.server_ts;
  projectClock = {key, start, end, total: end ? Math.max(60, end - start) : o.duration_min * 60};
  return true;
}

function drawClock(sec) {
  const el = $('clock'), s = Math.max(0, Math.ceil(sec));
  const digits = n => String(n).padStart(2, '0');
  const parts = [digits(Math.floor(s / 3600)), digits(Math.floor(s / 60) % 60), digits(s % 60)];
  const value = s ? parts.join(':') : '时间到';
  if (el.dataset.value === value) return;
  el.dataset.value = value;
  el.setAttribute('aria-label', '项目剩余时间 ' + value);
  if (!s) el.textContent = value;
  else el.innerHTML = parts.join('<span class="sep">:</span>');
  el.classList.toggle('over', !s);
}

function tick() {
  if (!O || !projectClock) return;
  const {start, end, total} = projectClock;
  const now = serverNow(), left = end ? end - now : total;
  const elapsed = end ? Math.max(0, (now - start) / 60) : 0;
  /* 时分秒倒计时只在限时项目显示；普通项目只在状态条显示截止日期和剩余天数 */
  if (O.timed) {
    $('clock').classList.toggle('off', !O.started);
    drawClock(left);
    $('tsub').textContent = !O.started ? '未开始' : '';
  }
  const nd = document.querySelector('.needle');
  if (nd) { nd.classList.toggle('hide', !O.started || elapsed > DOM); nd.style.left = Math.min(100, elapsed / DOM * 100) + '%'; }
  tickCountdown(); tickLive();
}

function clockLoop() {
  tick();
  const left = projectClock?.end ? projectClock.end - serverNow() : 0;
  const next = left > 0 ? (left - Math.floor(left)) * 1000 : 1000;
  TICK = setTimeout(clockLoop, Math.max(16, next + 4));
}
/* 受阻任务的自动重试倒计时：冷却 = min(600, 45*2^(attempts-1)) 秒，用服务器时钟避免本机时间偏差 */
const MAX_ATTEMPTS = 20;
const cooldownOf = n => Math.min(600, 45 * Math.pow(2, Math.max(0, n - 1)));
function retryDue(t) {
  if (t.status !== 'blocked' || !t.blocked_at || !t.attempts || t.attempts >= MAX_ATTEMPTS) return null;
  return t.blocked_at + cooldownOf(t.attempts);
}
const fmtMS = s => { s = Math.max(0, Math.ceil(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
function tickCountdown() {
  const now = serverNow(); if (now == null) return;
  document.querySelectorAll('.cd').forEach(el => {
    const left = +el.dataset.due - now;
    el.textContent = left > 1 ? `约 ${fmtMS(left)} 后重试` : '即将重试';
  });
}

/* ---------- 本地端在线状态 ---------- */
const AG_LABEL = {online: '当前项目可接单', draining: 'Agent 正在收尾', paused:'Agent 暂停接单', stopped:'Agent 停止', ready:'Agent 停止', recent: '刚离开', offline: 'Agent 离线', never: '未安装'};
const agClass = m => ({online: 'on', stopped:'off', ready:'off', recent: 'recent', offline: 'off', never: 'never'})[m.agent.state];
function ago(s) {
  if (s == null) return '';
  if (s < 90) return '刚刚'; if (s < 3600) return Math.round(s / 60) + ' 分钟前';
  if (s < 86400) return Math.round(s / 3600) + ' 小时前'; return Math.round(s / 86400) + ' 天前';
}
function agText(m) {
  const a = m.agent;
  if (a.state === 'never') return '还没有安装，请先「下载电脑端」';
  if (a.state === 'online') return '任务执行器可接任务' + (a.host ? '，' + a.host : '');
  if (a.state === 'draining') return '执行器正在完成已接任务';
  return (m.device_online?'设备在线，Agent 未接任务。':'设备离线。')+`最后一次联系 ${ago(a.age)}` + (a.host ? '，' + a.host : '');
}
function agBadge(m) { return `<span class="ag ${m.agent.state}" title="${esc(agText(m))}">设备${m.device_online?'在线':'离线'} · ${AG_LABEL[m.agent.state]||'Agent 停止'}</span>`; }

/* ---------- 预计完成: 优先用服务端按实际速度校准的 forecast，缺失时退回按工时估算 ---------- */
const calOf = t => (typeof t.cal_min === 'number' && t.cal_min > 0 ? t.cal_min : t.est_min);
const fmtMin = m => {
  m = Math.max(0, Math.round(m));
  if (m < 1) return '不到 1 分钟';
  if (m <= 90) return m + ' 分钟';
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h} 小时 ${r} 分钟` : `${h} 小时`;
};
const hmOf = d => pad2(d.getHours()) + ':' + pad2(d.getMinutes());
function etaClock(ts) {
  const d = new Date(ts * 1000), n = new Date();
  const same = d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
  return (same ? '' : `${d.getMonth() + 1}月${d.getDate()}日 `) + hmOf(d);
}

/* ---------- 泳道时间轴: 每位成员一行，任务按顺序排成块 ---------- */
/* 先按依赖做拓扑排序(遇到环就忽略回边)，再按顺序排位置：不递归，数据里即使有循环依赖也不会卡死整页 */
function topoOrder(tasks) {
  const byId = Object.fromEntries(tasks.map(t => [t.id, t]));
  const state = {}, order = [];
  const visit = t => {
    if (state[t.id]) return;
    state[t.id] = 1;
    (t.deps || []).forEach(d => { if (byId[d] && !state[d]) visit(byId[d]); });
    state[t.id] = 2; order.push(t);
  };
  tasks.forEach(visit);
  return order;
}
/* 负责人不在成员列表里(已删除/未知)的任务并入"未分配"(key 0)，不能凭空消失 */
const laneOf = (o, t) => o.members.some(m => m.id === t.assignee) ? t.assignee : 0;
/* ---------- 实时动静 / 负载 / 进度份额 ---------- */
const FRESH_S = 90, STALE_S = 180;
const remainOf = t => t.status === 'done' ? 0 : calOf(t) * (1 - (t.progress || 0) / 100);
const memLoad = (o, m) => typeof m.load_min === 'number' ? m.load_min : o.tasks.filter(t => t.assignee === m.id).reduce((a, t) => a + remainOf(t), 0);
const memRunning = (o, m) => typeof m.running === 'number' ? m.running : o.tasks.filter(t => t.assignee === m.id && t.status === 'doing').length;
/* 成员的"已完成 / 进行中"份额(按校准分钟加权，百分比)，只用任务数据推导 */
function memShare(o, m) {
  const ts = o.tasks.filter(t => t.assignee === m.id), tot = ts.reduce((a, t) => a + calOf(t), 0);
  if (!tot) return {done: 0, doing: 0, n: 0};
  const done = ts.reduce((a, t) => a + calOf(t) * (t.status === 'done' ? 1 : (t.progress || 0) / 100), 0);
  const doing = ts.filter(t => t.status === 'doing').reduce((a, t) => a + calOf(t) * (1 - (t.progress || 0) / 100), 0);
  return {done: done / tot * 100, doing: doing / tot * 100, n: ts.length};
}
const shareBar = sh => `<span class="smb" title="${sh.n ? `已完成 ${Math.round(sh.done)}%，进行中 ${Math.round(sh.doing)}%` : '还没有任务'}"><i class="sd" style="width:${sh.done.toFixed(1)}%"></i><i class="sg" style="width:${sh.doing.toFixed(1)}%"></i></span>`;
const liveAttr = t => t.status === 'doing' && t.updated_at ? ` data-upd="${+t.updated_at}"` : '';
function liveText(age) {
  if (age < 10) return '刚刚有动静';
  if (age < 90) return Math.round(age) + ' 秒前有动静';
  return Math.round(age / 60) + ' 分钟前有动静';
}
function tickLive() {
  const now = serverNow(); if (now == null) return;
  document.querySelectorAll('[data-upd]').forEach(el => {
    const age = Math.max(0, now - +el.dataset.upd), fresh = age <= FRESH_S, stale = age > STALE_S;
    el.classList.toggle('live', fresh); el.classList.toggle('stale', stale);
    const tx = el.querySelector('.lvt');
    if (tx) { tx.textContent = liveText(age); el.querySelector('.stg').hidden = !stale; }
  });
}
const liveHtml = t => t.status === 'doing' && t.updated_at
  ? `<span class="lv" data-upd="${+t.updated_at}"><i class="pls"></i><span class="lvt"></span><span class="stg" hidden>可能卡住</span></span>` : '';

function layout(o) {
  const order = topoOrder(o.tasks).filter(t => !t.schedule_issue);
  const by = {}; order.forEach(t => (by[laneOf(o, t)] = by[laneOf(o, t)] || []).push(t));
  const pos = {}, laneEnd = {};
  order.forEach(t => {
    const k = laneOf(o, t);
    if (t.planned_start && t.planned_end) {
      const s = Math.max(0, (t.planned_start - projectClock.start) / 60);
      const e = s + (t.planned_end - t.planned_start) / 60;
      pos[t.id] = {s, e};
      laneEnd[k] = Math.max(e, laneEnd[k] || 0);
      return;
    }
    let s = laneEnd[k] || 0;
    (t.deps || []).forEach(d => { if (pos[d]) s = Math.max(s, pos[d].e); });  // 回边的依赖还没排到，自然被忽略
    const minutes = Math.max(1, Number(t.est_min) || 30);
    pos[t.id] = {s, e: s + minutes}; laneEnd[k] = s + minutes;
  });
  return {by, pos, scheduledEnd: Math.max(1, ...Object.values(laneEnd))};
}
/* 进度条平滑动画: 重绘会新建元素，先按上一次的进度画出来，下一帧再改成新值，CSS width 过渡才会生效 */
let PREVP = {};
function animateProgress(o) {
  void document.body.offsetWidth;
  requestAnimationFrame(() => {
    document.querySelectorAll('[data-to]').forEach(el => {
      if (el.classList.contains('blk')) el.style.setProperty('--p', el.dataset.to + '%'); else el.style.width = el.dataset.to + '%';
    });
    o.tasks.forEach(t => { PREVP[t.id] = t.progress; });
  });
}
let timelineTask = null;
const timelineSteps = [5, 10, 15, 30, 60, 120, 180, 360, 720, 1440];
function timelineTime(min) {
  if (min < 60) return min + ' 分钟';
  if (min % 1440 === 0) return min / 1440 + ' 天';
  if (min % 60 === 0) return min / 60 + ' 小时';
  return Math.floor(min / 60) + ' 小时 ' + min % 60 + ' 分';
}
function timelineDetail() {
  const box = $('timeline-task');
  const task = O?.tasks.find(t => t.id === timelineTask);
  box.hidden = !task;
  if (!task) return;
  $('timeline-title').textContent = task.title;
  const owner = O.members.find(m => m.id === task.assignee)?.name || '未分配';
  $('timeline-meta').textContent = [owner, STAT[task.status], task.progress + '%', `预计 ${Math.round(calOf(task))} 分钟`, scheduleCaption(task)].filter(Boolean).join(' · ');
  $('timeline-description').textContent = task.detail || '';
}
$('timeline-close').onclick = () => {
  $('tl').querySelector(`.blk[data-id="${timelineTask}"]`)?.focus();
  timelineTask = null;
  timelineDetail();
};
$('timeline-range').onchange = () => {
  if (O) { $('tl').scrollLeft = 0; renderTimeline(O); tick(); }
};
function renderTimeline(o) {
  const viewport = $('tl');
  $('timeline-toolbar').hidden = !o.tasks.length;
  timelineDetail();
  if (!o.tasks.length) {
    viewport.innerHTML = '<div class="empty">还没有任务。负责人可以点「添加任务」，或「AI 帮我拆任务」。</div>';
    return;
  }
  const {by, pos, scheduledEnd} = layout(o);
  if (!Object.keys(pos).length) {
    viewport.innerHTML = '<div class="empty">任务尚未排入日程，请在任务清单查看冲突。</div>';
    $('timeline-toolbar').hidden = true;
    return;
  }
  const duration = projectClock.total / 60;
  const full = $('timeline-range').value === 'project';
  const maxEnd = DOM = full ? Math.max(duration, scheduledEnd) : scheduledEnd;
  const shortest = Math.max(5, Math.min(...Object.values(pos).map(p => p.e - p.s)));
  const plotWidth = full ? 600 : Math.min(12000, Math.max(600, Math.ceil(scheduledEnd / shortest * 112)));
  const pct = m => (m / maxEnd * 100) + '%';
  const target = maxEnd * 104 / plotWidth;
  const step = timelineSteps.find(n => n >= target) || Math.ceil(target / 1440) * 1440, marks = [];
  for (let m = 0; m <= maxEnd; m += step) marks.push(m);
  const conflicts = o.tasks.filter(t => t.schedule_issue).length;
  $('timeline-summary').textContent = `从项目开始算起 · ${timelineTime(Math.round(maxEnd))}${conflicts ? ' · ' + conflicts + ' 项待排期' : ''}`;
  const maxLoad = Math.max(0, ...o.members.map(m => memLoad(o, m)));
  let h = `<div class="tlg" style="--timeline-plot:${plotWidth}px"><div class="timeline-label"></div><div class="axis">` +
    marks.map(m => `<span class="${m > maxEnd * (1 - 85 / plotWidth) ? 'tick-end' : ''}" style="left:${pct(m)}">${m ? timelineTime(m) : '开始'}</span>`).join('') + '</div>';
  const rows = o.members.map((m, i) => ({id: m.id, name: m.name, m, c: `var(--m${i % 4})`}));
  if (by[0]) rows.push({id: 0, name: '未分配', m: null, c: '#8893a7'});
  rows.forEach(r => {
    const mine = (by[r.id] || []);
    let load = '';
    if (r.m) {
      const ld = memLoad(o, r.m), run = memRunning(o, r.m);
      load = `<div class="ld" title="未完成工作按实际速度校准后约 ${Math.round(ld)} 分钟"><span class="lbar"><i style="width:${maxLoad > 0 ? Math.min(100, ld / maxLoad * 100).toFixed(1) : 0}%"></i></span><span class="ldt">负载 ${Math.round(ld)} 分钟${run ? ' · 进行 ' + run : ''}</span></div>`;
    }
    h += `<div class="ll"><i class="dot ${r.m ? agClass(r.m) : 'off'}"></i><span class="timeline-name">${esc(r.name)}</span>${ME && ME.id === r.id ? '<span class="you">我</span>' : ''}${r.m ? agBadge(r.m) : ''}${load}</div><div class="lt">` +
      mine.map(t => { const p = pos[t.id], width = (p.e - p.s) / maxEnd;
        const bl = t.status === 'blocked', fin = bl && (t.attempts || 0) >= MAX_ATTEMPTS;
        const tip = `${t.title}（${STAT[t.status]} ${t.progress}%，预计 ${Math.round(calOf(t))} 分钟）` + (bl ? (fin ? '，已停止自动重试' : `，自动重试中，已尝试 ${t.attempts || 0} 次`) + (t.last_note ? '：' + t.last_note : '') : '');
        const from = PREVP[t.id] != null ? PREVP[t.id] : t.progress;
        return `<button type="button" class="blk st-${t.status}${fin ? ' fin' : ''}${width * plotWidth < 32 ? ' is-narrow' : ''}${NEW.has(t.id) ? ' just' : ''}" data-id="${t.id}"${liveAttr(t)} data-to="${t.progress}" style="--c:${r.c};--p:${from}%;left:${pct(p.s)};width:${width * 100}%" aria-label="${esc(tip)}" title="${esc(tip)}"><span class="bt">${esc(t.title)}</span></button>`; }).join('') + '</div>';
  });
  h += '<div class="nl">' + marks.map(m => `<i class="gl" style="left:${pct(m)}"></i>`).join('') +
    (duration < maxEnd ? `<i class="dead" style="left:${pct(duration)}"></i>` : '') + '<i class="needle"></i></div></div>';
  const focused = viewport.contains(document.activeElement) ? document.activeElement.dataset.id : null;
  const scrollLeft = viewport.scrollLeft;
  viewport.innerHTML = h;
  viewport.scrollLeft = scrollLeft;
  if (focused) viewport.querySelector(`.blk[data-id="${focused}"]`)?.focus({preventScroll: true});
}
$('tl').onclick = e => {
  const task = e.target.closest('.blk');
  if (task) openHubTask(Number(task.dataset.id));
};
$('tl').onpointerover = e => {
  const task = e.target.closest('.blk');
  if (task) hl(task.dataset.id, true);
};
$('tl').onpointerout = e => {
  const task = e.target.closest('.blk');
  if (task && !task.contains(e.relatedTarget)) hl(task.dataset.id, false);
};
function hl(id, on) {
  document.querySelectorAll(`[data-id="${id}"]`).forEach(e => e.classList.toggle('hl', on));
}

/* ---------- 负载均衡提示 + AI 调度 ---------- */
let FAIRSIG = '';
function renderFair(o) {
  const box = $('fair'), f = o.fairness || {}, fl = f.load || {};
  const rows = o.members.map(m => ({name: m.name, load: typeof fl[m.id] === 'number' ? fl[m.id] : memLoad(o, m)}));
  let h = '';
  if (rows.length >= 2) {
    const busy = rows.reduce((a, r) => r.load > a.load ? r : a), idle = rows.reduce((a, r) => r.load < a.load ? r : a);
    const imb = typeof f.imbalance === 'number' ? f.imbalance : (idle.load > 0 ? busy.load / idle.load : (busy.load > 0 ? Infinity : 0));
    if (imb >= 2 && busy.load > 0) {
      const isAdmin = ME && ME.role === 'admin';
      h += `<div class="fairbn"><span class="fi">⚖</span><span class="ft">负载不均: <b>${esc(busy.name)}</b>(${Math.round(busy.load)} 分钟) vs <b>${esc(idle.name)}</b>(${Math.round(idle.load)} 分钟),调度器会自动调整</span>` +
        (isAdmin ? `<button class="btn ghost adm" id="dispatchbtn">重新安排</button>` : '') + '</div>';
    }
  }
  const dp = o.dispatch;
  if (dp && dp.last_note) {
    h += `<div class="dispnote"><span class="fi">⇄</span><span>上次 AI 调度${dp.last_ts ? ' ' + hmOf(new Date(dp.last_ts * 1000)) : ''}: ${esc(dp.last_note)}</span></div>`;
  }
  if (h === FAIRSIG) return;
  FAIRSIG = h; box.innerHTML = h; box.hidden = !h;
}
$('fair').addEventListener('click', e => { if (e.target.closest('#dispatchbtn')) openHubPlanAdjust('dispatch'); });
/* ---------- 任务清单 ---------- */
function renderList(o) {
  const by = {}; o.tasks.forEach(t => (by[laneOf(o, t)] = by[laneOf(o, t)] || []).push(t));
  /* 第 07 步：任务行只保留标题、1 个状态标签、负责人、进度或一句话状态。
     由成员设备离线 / Agent 未启动导致的等待只在成员分组条上说一次；任务自己的原因放进状态标签的悬停提示。
     经验指导、补充必验项、任务重配在任务详情中（shared/task_views.js），权限不变。 */
  const SHARED_WAITS = new Set(['等待有人打开电脑端来执行', '项目当前未开放执行']);
  const flowNote = t => {
    const f = t.flow, ref = k => k[0] === 'a' ? '#' + k.slice(1) : '人员任务 ' + k.slice(1);
    if (!f || f.mode === 'done') return (t.deps || []).length && t.status !== 'done' ? '等待 #' + t.deps.join('、#') : '';
    return [{contract: '按约定先行 · 上游 ' + (f.unlocked_by || []).map(ref).join('、'), serial: '串行 · 等待 ' + (f.blocked_by || []).map(ref).join('、')}[f.mode], f.critical ? '关键路径：它晚，整体就晚' : ''].filter(Boolean).join('；');
  };
  const taskTag = t => {
    if(rdActive && t.id===3 && t.status==='review')return '<button class="btn ghost rd-front-button" type="button" data-rd="inspect">前端验收</button>';
    const cs = t.confirm_state || 'auto', own = t.execution_wait && !SHARED_WAITS.has(t.execution_wait) ? t.execution_wait : '';
    const n = t.attempts || 0, stopped = t.status === 'blocked' && n >= MAX_ATTEMPTS;
    const tip = [own, t.status === 'blocked' ? (stopped ? `已尝试 ${n} 次，不再自动重试，需要人工处理` : `受阻后自动重试${n ? '，已尝试 ' + n + ' 次' : ''}`) : '',
      t.status === 'blocked' ? (t.last_note || '').trim() : '', flowNote(t), t.schedule_issue ? '排期冲突：' + t.schedule_issue : '', t.recovery_note || '',
      cs === 'pending' ? '等待负责人结合自身经验确认后放行' : cs === 'declined' ? '负责人已退回该分工，请负责人换人' : ''].filter(Boolean).join('\n');
    const [label, cls] = cs === 'pending' && t.status !== 'done' ? ['待负责人确认', 'pending'] : cs === 'declined' && t.status !== 'done' ? ['已退回，待换人', 'declined']
      : stopped ? ['需人工处理', 'bad'] : t.status === 'blocked' ? ['受阻', 'bad'] : own && t.status === 'todo' ? [own, 'wait']
      : t.schedule_issue && t.status !== 'done' ? ['排期冲突', 'bad'] : [STAT[t.status] || t.status, ''];
    return `<span class="ttag ${cls}"${tip ? ` title="${esc(tip)}"` : ''}>${esc(label)}</span>`;
  };
  const oneLine = t => {
    if (t.status === 'doing') return liveHtml(t) || `<span class="sub">约 ${Math.round(calOf(t))} 分钟</span>`;
    const due = retryDue(t);
    if (due != null && O && O.server_ts != null) return `<span class="cd sub" data-due="${due}"></span>`;
    return '';
  };
  const owner = t => O.members.find(m => m.id === t.assignee)?.name || '未分配';
  const row = (t, c) => `<div class="trow st-${t.status}" data-id="${t.id}" style="--c:${c}"><i class="gy">${GLY[t.status]}</i>
    <div class="tt"><button type="button" class="task-open" data-task-detail="agent:${t.id}" data-task-focus="agent-${t.id}" data-task-action="detail" title="${esc(t.title)} · 查看说明、验收标准与操作">${esc(t.title)}</button>${taskTag(t)}<span class="towner sub">${esc(owner(t))}</span>${oneLine(t)}</div>
    <div class="tp"><i data-to="${t.progress}" style="width:${PREVP[t.id] != null ? PREVP[t.id] : t.progress}%"></i></div><span class="pc">${t.progress}%</span></div>`;
  /* 成员分组条：设备与 Agent 状态只在这里说一次，并给出处理入口 */
  const memberAction = (m, ts) => {
    const open = ts.some(t => !['done', 'cancelled', 'review'].includes(t.status));
    if (m.agent.state === 'online' || !open || O.tasks.every(t => t.execution_wait === '项目当前未开放执行' || t.status === 'done')) return '';
    if (m.id === ME?.id) return '<button type="button" class="btn ghost gh-act" data-gs="connection">打开电脑端</button>';
    if (ME?.role === 'admin') return '<button type="button" class="btn ghost gh-act" data-gh-adjust>重新安排</button>';
    return '';
  };
  const research = PROJECT_KIND === 'research';
  let h = o.members.map((m, i) => {
    const c = `var(--m${i % 4})`, ts = by[m.id] || [], d = ts.filter(t => t.status === 'done').length;
    const ep = m.ai_endpoint ? `<span class="ep-tag" title="负责人人机终端端口">${esc(m.ai_endpoint)}</span>` : '';
    const live = m.agent.state === 'online' && m.activity ? `<span class="act">${esc(m.activity)}</span>` : '';
    return `<div class="grp" style="--c:${c}"><div class="gh"><i class="dot ${agClass(m)}"></i><b>${esc(m.name)}</b>${agBadge(m)}${ep}
      ${live}${memberAction(m, ts)}<span class="gs">${d}/${ts.length}</span></div>` +
      (ts.map(t => row(t, c)).join('') || '<div class="empty">还没有分到任务</div>') + '</div>';
  }).join('');
  if (by[0]) h += `<div class="grp" style="--c:#8893a7"><div class="gh"><b>未分配</b></div>${by[0].map(t => row(t, '#8893a7')).join('')}</div>`;
  /* 项目未开放执行时，所有任务原因相同：只在列表顶部说一次 */
  if (o.tasks.some(t => t.execution_wait === '项目当前未开放执行')) h = `<p class="list-note sub" role="status">项目当前未开放执行，任务暂不派发。可在「项目参数」中开启。</p>` + h;
  if (!research) {
    /* 第 03 段：默认列表同时展示 AI 执行与由人完成的任务，按状态和截止时间排序 */
    const u = unifiedTasks(o);
    const saved = (rdActive?sessionStorage:localStorage).getItem('tm_task_filter');
    const filter = ['all', 'mine', 'review'].includes(saved) ? saved : (rdActive || ME?.role === 'admin' ? 'all' : 'mine');
    const pick = t => filter === 'mine' ? t.mine : filter === 'review' ? t.review : true;
    const only = TASK_KIND_FILTER;
    const items = u.all.filter(t => t.status !== 'cancelled' && pick(t) && (!only || t.kind === only));
    const tag = t => `<span class="kind-tag kind-${t.kind}">${t.kind === 'human' ? '人完成' : 'AI 执行'}</span>`;
    const hrow = t => {
      const canAi = (t.mine || ME?.role === 'admin') && ['todo', 'rework'].includes(t.status);
      const canSub = t.mine && ['todo', 'doing', 'rework'].includes(t.status);
      const acts = `<span class="tacts" style="margin-left:auto;display:inline-flex;gap:6px;flex-shrink:0">${canAi ? `<button type="button" class="btn ghost" data-row-webai="${t.id}" style="padding:2px 8px;font-size:12px">让 AI 做</button>` : ''}${canSub ? `<button type="button" class="btn ghost" data-row-submit="${t.id}" style="padding:2px 8px;font-size:12px">提交成果</button>` : ''}${t.review ? `<button type="button" class="btn" data-task-detail="human:${t.id}" style="padding:2px 8px;font-size:12px">去审核</button>` : ''}</span>`;
      return `<div class="trow st-${t.status}" data-human-id="${t.id}"><i class="gy">${GLY[t.status] || ''}</i>
      <div class="tt"><button type="button" class="task-open" data-task-detail="human:${t.id}" data-task-focus="human-${t.id}" title="${esc(t.title)}">${esc(t.title)}</button>${tag(t)}<span class="ttag">${esc(t.label || STAT[t.status] || t.status)}</span><span class="towner sub">${esc(t.raw.assignee_name || '未分配')}</span>${t.due ? `<span class="sub">截止 ${scheduleTime(t.due)}</span>` : ''}${acts}</div></div>`;
    };
    const arow = t => row(t.raw, 'var(--m0)').replace('</button>', '</button>' + tag(t));
    const chips = [['all', '全部'], ['mine', '我的'], ['review', rdActive ? '待我审核 · 人工' : '待我审核']].map(([k, v]) =>
      `<button type="button" class="hx-chip ${filter === k ? 'on' : ''}" data-task-filter="${k}" aria-pressed="${filter === k}">${v}</button>`).join('');
    const kindNote = only ? `<span class="sub">只看${only === 'human' ? '人完成' : 'AI 执行'}的任务 <button type="button" class="wl-link" data-task-kind="">显示全部</button></span>` : '';
    const empty = filter === 'mine' ? '暂时没有分给你的任务' : filter === 'review' ? '没有等你审核的任务' : '还没有任务，点「新建任务」添加第一项';
    h = `<div class="task-filters hx-filters" role="group" aria-label="筛选任务">${chips}${kindNote}${rdActive?'<span class="rd-explain sub">待我审核仅列出指派给你的人工审核。我的待办还包含协作问题。</span>':''}</div>` +
      (o.tasks.some(t => t.execution_wait === '项目当前未开放执行') ? '<p class="list-note sub" role="status">项目当前未开放执行，AI 任务暂不派发。可在「项目参数」中开启。</p>' : '') +
      `<div class="grp unified-list">${items.map(t => t.kind === 'human' ? hrow(t) : arow(t)).join('') || `<div class="empty">${empty}</div>`}</div>`;
  }
  if (research) {
    const human = (RESEARCH_BOARD?.items || []).filter(x => !x.waiting)
      .sort((a, b) => Number(b.member === ME?.id) - Number(a.member === ME?.id));
    const hrow = x => `<div class="trow hrow st-doing" data-board="${esc(x.kind)}" data-id="${x.id}" data-paper="${x.paper_id || ''}" data-task-focus="${esc(x.kind)}-${x.id}" data-task-action="open" tabindex="0" role="button"><i class="gy">人</i>
      <div class="tt"><b>${esc(x.action)}：${esc(x.title)}</b><span class="sub">${esc(RESEARCH_BOARD.names[x.member] || '未分配')}${x.due_ts ? ' · 截止 ' + scheduleTime(x.due_ts) : ''}</span></div></div>`;
    const open = $('cols').querySelector('[data-agent-details]')?.open ?? (!human.length && o.tasks.length > 0);
    const personal = human.map(hrow).join('') || `<div class="empty">${RESEARCH_BOARD ? '暂无人工待办' : '正在读取待办…'}</div>`;
    h = `<div class="grp"><div class="gh"><b>人工待办</b><span class="gs">${human.length} 项</span></div>${personal}</div>
      <details class="px-task-details" data-agent-details ${open ? 'open' : ''}><summary>Agent 执行明细 · ${o.tasks.filter(t => t.status === 'done').length}/${o.tasks.length} 已完成</summary>${h}</details>`;
  }
  keepTaskFocus($('cols'), () => { $('cols').innerHTML = h; },
    () => $('cols').querySelector('[data-agent-details] > summary') || (!$('plan').disabled && $('plan').getClientRects().length ? $('plan') : $('project-tasks-title')));
  tickCountdown();
  document.querySelectorAll('.trow').forEach(r => { r.onmouseenter = () => hl(r.dataset.id, true); r.onmouseleave = () => hl(r.dataset.id, false); });
}
/* 成员分组条的「改派」：打开调整计划（仅管理员可见，接口与权限不变） */
document.addEventListener('click', e => { if (e.target.closest('[data-gh-adjust]')) $('adjustPlan')?.click(); });
/* ---------- 首屏状态条：进度、需要我处理、阻塞、截止 ---------- */
function deadlineText(ts, now) {
  const d = new Date(ts * 1000), days = Math.ceil((ts - now) / 86400);
  const date = `${d.getMonth() + 1} 月 ${d.getDate()} 日`;
  if (ts <= now) return `截止 ${date} · 已过期`;
  return `截止 ${date} · ${days <= 1 ? '今天截止' : '剩 ' + days + ' 天'}`;
}
/* 第 03 段：AI 执行的任务与由人完成的任务合成一份清单。列表、进度、需要我处理、阻塞只在这里计算。 */
let HUMAN_TASKS = [];
let TASK_KIND_FILTER = '';   // '' 全部类型；'human' 只看人完成；'agent' 只看 AI 执行
function rerenderTaskList() { if (O) { SIG = ''; try { renderList(O); } catch (e) { console.error('任务清单渲染失败', e); } } }
/* 原来跳到「人员任务」分页的入口改为：默认列表 + 「人完成」筛选 */
window.showTaskKind = kind => {
  TASK_KIND_FILTER = kind === 'human' || kind === 'agent' ? kind : '';
  if (typeof showTaskView === 'function') showTaskView('list');
  rerenderTaskList();
  $('project-tasks-title')?.focus();
};
document.addEventListener('click', e => {
  const f = e.target.closest('[data-task-filter]');
  if (f) { (rdActive?sessionStorage:localStorage).setItem('tm_task_filter', f.dataset.taskFilter); rerenderTaskList(); return; }
  const k = e.target.closest('[data-task-kind]');
  if (k) { TASK_KIND_FILTER = k.dataset.taskKind || ''; rerenderTaskList(); }
});
const HUMAN_DONE = {done: 'done', approved: 'done', accepted: 'done', cancelled: 'cancelled'};
function unifiedTasks(o) {
  const me = ME?.id;
  const agent = (o?.tasks || []).map(t => ({kind: 'agent', id: t.id, title: t.title, status: t.status, assignee: t.assignee,
    due: t.planned_end || null, mine: t.assignee === me, review: t.status === 'review' && ME?.role === 'admin', raw: t}));
  const human = HUMAN_TASKS.map(t => ({kind: 'human', id: t.id, title: t.title, assignee: t.assignee,
    status: HUMAN_DONE[t.status] || (t.status === 'submitted' ? 'review' : t.status === 'rework' ? 'doing' : t.status),
    label: t.status_label, due: t.due_ts || null, mine: t.assignee === me, review: !!t.can_review, raw: t}));
  const all = [...agent, ...human];
  const rank = {blocked: 0, review: 1, doing: 2, todo: 3, done: 8, cancelled: 9};
  all.sort((a, b) => (rank[a.status] ?? 4) - (rank[b.status] ?? 4) || (a.due || 9e18) - (b.due || 9e18) || a.id - b.id);
  const live = all.filter(t => t.status !== 'cancelled');
  return {all, live, done: live.filter(t => t.status === 'done').length,
    blocked: live.filter(t => t.status === 'blocked').length,
    mine: live.filter(t => (t.mine && !['done', 'review'].includes(t.status)) || t.review).length};
}
window.unifiedTasks = unifiedTasks;
function renderStatusStrip(o, mine) {
  const u = unifiedTasks(o), live = u.live, done = u.done;
  $('ssProgress').textContent = `${done} / ${live.length}`;
  $('pbar').style.width = (live.length ? Math.round(done / live.length * 100) : 0) + '%';
  $('ssMine').textContent = Number.isFinite(mine) ? mine : u.mine;
  const blocked = u.blocked;
  $('ssBlocked').textContent = blocked;
  $('ssBlockedItem').classList.toggle('bad', blocked > 0);
  $('ssDeadline').hidden = !o.deadline_ts;
  if (o.deadline_ts) $('ssDeadlineText').textContent = deadlineText(o.deadline_ts, o.server_ts).replace(/^截止 /, '');
  $('ssTimer').hidden = !o.timed;
}
/* ---------- 刷新 ---------- */
let _refreshFlight = null;
let _lastRefreshAt = 0;
async function refresh(force = false) {
  if (_refreshFlight) return _refreshFlight;
  if (!force && Date.now() - _lastRefreshAt < 1800) return;
  _refreshFlight = _doRefresh().then(r => { _lastRefreshAt = Date.now(); return r; }).finally(() => { _refreshFlight = null; });
  return _refreshFlight;
}
async function _doRefresh() {
  const cycle=++rdCycle,token=TOKEN,project=PROJECT_ID;
  const fast=!!rdOverview||!!(token&&token===sessionStorage.getItem(reviewSessionKey)&&project==='default');
  const head=rdOverview,next=rdHumanFlight;
  rdOverview=rdHumanFlight=null;
  const extras=()=>Promise.all([api('/api/budget'),api('/api/events')]);
  const [d,hRes,extra]=await Promise.all([
    head||api('/api/overview'),
    (next?next.then(r=>r?.ok?r:api('/api/human/tasks')):api('/api/human/tasks')).catch(()=>null),
    fast?null:extras()
  ]);
  if(fast&&(token!==TOKEN||project!==PROJECT_ID))return;
  if (hRes?.ok && Array.isArray(hRes.tasks)) HUMAN_TASKS = hRes.tasks;
  rdActive=await reviewScope(d);
  if(rdActive && entryMode()==='token' && TOKEN)useReviewTab(TOKEN);
  ME = d.me; const o = d.overview;
  applyFeatures(d.features);
  PROJECT_ID = d.project_id;
  /* 项目性质: 开发项目任务清单展示编程任务; 科研项目展示论文写作、实验与人工事项。调度与执行框架相同 */
  const kind = d.project_state?.kind || 'dev';
  if (kind !== PROJECT_KIND) { PROJECT_KIND = kind; document.body.classList.toggle('kind-research', kind === 'research'); SIG = ''; window.onProjectKind?.(kind); }
  const previousProjectState = PROJECT_STATE;
  PROJECT_STATE = d.project_state?.state || '';
  const rw = $('research-workspace');
  if (rw) rw.hidden = PROJECT_KIND !== 'research';
  ME.team_id = d.team_id;
  document.dispatchEvent(new CustomEvent('teamagent:ready',{detail:{human:hRes?.ok?hRes:null}}));
  window.refreshSurfacePanel?.(d.project_id, kind);
  $('app').hidden = false; $('login').hidden = true;
  document.querySelectorAll('.adm').forEach(e => e.hidden = ME.role !== 'admin');
  $('plan').hidden = PROJECT_KIND === 'research' || ME.role !== 'admin';
  $('newTask').textContent = ME.role === 'admin' ? '新建任务' : '发起协助';
  if ($('clockbtn')) $('clockbtn').hidden = !o.timed || !!o.deadline_ts || o.started || ME.role !== 'admin';
  $('who').textContent = ME.name + (rdActive ? '（项目评审）' : ME.owner ? '（所有者）' : ME.role === 'admin' ? '（管理员）' : '');
  if (typeof syncUserMenu === 'function') syncUserMenu();
  O = o;
  if (previousProjectState && previousProjectState !== PROJECT_STATE) showProjectAgents();
  if (syncClock(o, d.project_id) || !TICK) { clearTimeout(TICK); clockLoop(); }
  if (document.activeElement !== $('dlin')) $('dlin').value = o.deadline_ts ? toLocalInput(new Date(o.deadline_ts * 1000)) : '';
  $('dlclr').hidden = !o.deadline_ts;
  renderStatusStrip(o, d.my_todo);
  NEW = new Set();
  o.tasks.forEach(t => { if (SEEN[t.id] && SEEN[t.id] !== 'done' && t.status === 'done') { NEW.add(t.id); toast('完成：' + t.title, 'ok'); } SEEN[t.id] = t.status; });
  const cgChk = $('confirmGateChk');
  if (cgChk && document.activeElement !== cgChk) cgChk.checked = !!o.require_owner_confirm;
  const sig = JSON.stringify([rdActive?HUMAN_TASKS.map(t=>[t.id,t.status,t.can_review]):null,projectClock.key, !!o.require_owner_confirm, o.tasks.map(t => [t.id, t.title, t.detail, t.status, t.execution_wait, t.progress, t.assignee, t.est_min, t.cal_min, t.deps, t.attempts, t.blocked_at, t.last_note, t.recovery_note, t.assign_reason, t.confirm_state, t.owner_guidance, t.planned_start, t.planned_end, t.schedule_issue, o.server_ts >= t.planned_end, t.updated_at ? Math.floor(t.updated_at / 10) : 0, t.flow ? [t.flow.mode, t.flow.critical, t.flow.blocked_by, t.flow.unlocked_by] : 0]), o.members.map(m => [m.id, m.agent.state, m.device_online, Math.floor((m.agent.age || 0) / 60), m.activity, m.name, m.ai_endpoint || '', Math.round(m.load_min || 0), m.running || 0])]);
  if (sig !== SIG) {
    SIG = sig;
    try { renderTimeline(o); } catch (e) { console.error('时间轴渲染失败', e); $('tl').innerHTML = '<div class="empty">列表加载失败，请刷新重试 <button type="button" class="btn ghost" onclick="SIG=String();refresh()">重试</button></div>'; }
    try { renderList(o); } catch (e) { console.error('任务清单渲染失败', e); $('cols').innerHTML = '<div class="empty">列表加载失败，请刷新重试 <button type="button" class="btn ghost" onclick="SIG=String();refresh()">重试</button></div>'; }
    tick();
    const nd = document.querySelector('.needle'); if (nd && FIRST) { nd.classList.add('sweep'); setTimeout(() => nd.classList.remove('sweep'), 1600); }
    FIRST = false;
    animateProgress(o);
  }
  try { renderFair(o); } catch (e) { console.error('负载提示渲染失败', e); }
  if(fast){
    if(token===TOKEN&&project===PROJECT_ID){
      extras().then(([budget,events])=>{
        if(token===TOKEN&&project===PROJECT_ID&&cycle===rdCycle&&ME)rdRenderSupplement(budget,events);
      }).catch(()=>{});
    }
    return;
  }
  rdRenderSupplement(...extra);
}
function rdRenderSupplement(bRes,evRes){
  const b = bRes.budget;
  window.LAST_BUDGET = b;
  if (typeof renderBilling === 'function') renderBilling(b);
  $('bmem').innerHTML = b.members.map((m, i) => {
    const p = m.budget_cny ? m.spent_cny / m.budget_cny * 100 : 0;
    return `<div class="mrow"><i class="sw" style="background:var(--m${i % 4})"></i><span>${esc(m.name)}</span><span class="rem ${m.remaining < 50 ? 'bad' : ''}">¥${m.remaining}</span>
      <div class="meter"><i class="${p > 80 ? 'hot' : ''}" style="width:${Math.min(100, p)}%"></i></div>
      <span class="sub">${m.eta_min == null ? '近 30 分钟没有消耗' : '按当前速度还能用 ' + m.eta_min + ' 分钟'}</span></div>`;
  }).join('');
  const ev = evRes.events, prev = LASTEV;
  LASTEV = ev.length ? Math.max(LASTEV, ...ev.map(e => e.id)) : LASTEV;
  if (typeof rememberTeam === 'function') rememberTeam();
  const evSig = ev.length ? `${ev[0].id}:${ev[ev.length - 1].id}:${ev.length}` : '0';
  if ($('events').dataset.sig !== evSig) {
    $('events').dataset.sig = evSig;
    $('events').innerHTML = ev.map(e => `<div class="ev ${e.kind === 'dispatch' ? 'dsp' : ''} ${prev && e.id > prev ? 'new' : ''}"><time>${new Date(e.ts * 1000).toTimeString().slice(0, 8)}</time>
      <span>${e.kind === 'dispatch' ? '<span class="evk dsp" title="AI 调度">⇄</span>' : ''}<b>${esc(e.member || '系统')}</b> ${esc(e.msg)}</span></div>`).join('') || '<div class="empty">队员开始工作后，这里会显示每一次提交和进度。</div>';
  }
}

/* ---------- 登录与启动 ---------- */
function showLogin() {
  if(rdActive){rdActive=false;ME=null;document.dispatchEvent(new Event('rd:leave'))}
  $('app').hidden = true; $('login').hidden = false;
  clearInterval(TIMER); clearTimeout(TICK); TICK = null;
  ME = null; O = null; serverClock = null; projectClock = null;
  PROJECT_KIND = ''; PROJECT_STATE = ''; RESEARCH_BOARD = null;
  document.body.classList.remove('kind-research', 'has-surface-panel');
  delete document.body.dataset.kind;
  const kb = $('projectKindBadge'); if (kb) kb.hidden = true;
  const rw = $('research-workspace'); if (rw) rw.hidden = true;
}
let REFRESHING = false;
async function boot() {
  await refresh(); clearInterval(TIMER);
  restoreHubTab();
  if (typeof loadTeamChoices === 'function' && entryMode() === 'account' && !ACCOUNT_CHECKING) loadTeamChoices().catch(() => {});
  if ($('manage-team')?.open && typeof openTeams === 'function' && !TEAM_STATE) openTeams();
  if ($('manage-schedule')?.open && typeof openInitialSchedule === 'function') openInitialSchedule();
  /* 首屏立即加载对话、项目选择器、上手清单、代码与引擎，不等第一个轮询周期 */
  if (typeof chatTick === 'function') chatTick();
  const initialAnchor = location.hash;
  if (typeof refreshProjects === 'function') refreshProjects().then(() => {
    if (location.hash === initialAnchor && !document.querySelector('dialog[open]')) restoreWorkspaceLink();
  }).catch(() => {});
  if (typeof gettingStarted === 'function') gettingStarted().catch(() => {});
  restoreWorkspaceLink();
  resumeHubTodo();
  if (typeof refreshNotifyCount === 'function') { refreshNotifyCount(); resumeNotifyTarget(); }
  TIMER = setInterval(async () => {
    if (document.hidden || REFRESHING) return;
    REFRESHING = true;
    try { await refresh(); } catch (e) { /* 掉线或网关抖动：静默，下一轮重试；401 已在 api() 里处理 */ } finally { REFRESHING = false; }
  }, 6000);
}
/* 切回标签页时立刻刷新一次，不用等下一个 3 秒 */
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { resumeClock = true; return; }
  if (!TOKEN || !TIMER || REFRESHING) return;
  REFRESHING = true; refresh().catch(() => {}).finally(() => { REFRESHING = false; });
});
/* 启动：只有 401 才回到登录页；其他错误(网络抖动、网关 5xx)提示后每 3 秒重试 */
let _bootWarned = false, _bootBusy = false;
function bootRetry() {
  if (_bootBusy) return; _bootBusy = true;
  boot().then(() => { _bootWarned = false; }).catch(e => {
    if (e && e.status === 401) return;   // api() 已显示登录页
    console.warn('启动失败，3 秒后重试', e);
    if (!_bootWarned) { _bootWarned = true; toast('连接服务器不稳定，正在重试', 'bad'); }
    setTimeout(bootRetry, 3000);
  }).finally(() => { _bootBusy = false; });
}
function rdFetchNow(code,parallel){
  const read=path=>fetch(path,{headers:{Authorization:'Bearer '+code,'X-Project-ID':'default'},
    cache:'no-store',signal:AbortSignal.timeout(20000),priority:'high'}).then(async r=>{
      if(!r.ok)throw Object.assign(Error(),{status:r.status});
      return await r.json();
    });
  const overview=read('/api/overview').then(data=>({data}),error=>({error}));
  const humans=parallel&&/^tm_[a-f0-9]{32}_[a-f0-9]{32}$/.test(code)
    ? read('/api/human/tasks').catch(()=>null):null;
  return {overview,humans,code};
}
$('go').onclick=()=>rdSignIn();
async function rdSignIn(staged){
  const btn=$('go'),field=$('tok'),candidate=field.value.trim();
  if(!candidate||btn.disabled){if(!candidate)$('loginerr').textContent='请填写登录码';return}
  btn.disabled=field.disabled=true;btn.textContent='正在进入团队…';$('loginerr').textContent='';
  try{
    const fresh=new URLSearchParams(location.search).get('entry')==='review';
    const job=staged?.code===candidate?staged:rdFetchNow(candidate,fresh);
    const {data,error}=await job.overview;
    if(error)throw error;
    if(!data?.ok||!data.me)throw Error();
    field.value='';
    if(!TOKEN&&!ACCOUNT&&!pendingInvite&&await reviewScope(data)){
      if(fresh)history.replaceState(null,'',location.pathname);
      useReviewTab(candidate);
      TOKEN=candidate;PROJECT_ID='default';rdOverview=data;rdHumanFlight=job.humans;
      try{await boot()}catch{location.reload()}
    }else{
      forgetReviewTab();
      localStorage.setItem('tm_token',candidate);localStorage.setItem('tm_entry','token');location.reload();
    }
  }catch(e){
    $('loginerr').textContent=e.status===401?'登录码无效，请向负责人确认':'暂时无法连接，请稍后重试';
    const c=document.querySelector('.lcard');c.classList.remove('shake');void c.offsetWidth;c.classList.add('shake');
  }finally{
    btn.disabled=field.disabled=false;btn.textContent='进入团队';
  }
}

document.addEventListener('click',e=>{
  if(e.target.closest?.('[data-auth]:not([data-auth="token"])'))$('tok').value='';
});
$('tok').onkeydown = e => { if (e.key === 'Enter') $('go').click(); };

/* ---------- 管理员动作 ---------- */
function planScheduleSummary(result) {
  if (!result?.uses_calendar) return '';
  return ` · 已排期 ${result.scheduled} 项${result.conflict_count ? ' · ' + result.conflict_count + ' 项需调整' : ''}`;
}
$('plan').onclick = e => withBtn(e.currentTarget, () => {
  const hasTasks = ((O?.tasks?.length || 0) + (typeof HUMAN_TASKS !== 'undefined' ? HUMAN_TASKS.length : 0)) > 0;
  const go = () => {
    if (!hasTasks || typeof openPlanAdjust !== 'function') return runPlan();
    const d = document.createElement('dialog');
    d.className = 'usage-dialog team-setup-dialog';
    d.innerHTML = `<div class="dh"><h2>AI 帮我拆任务</h2><button class="btn ghost" type="button" data-close>关闭</button></div>
      <p>当前项目已经有任务，你想怎么操作？</p>
      <div class="row"><button class="btn" type="button" data-act="plan">重新拆任务</button><button class="btn ghost" type="button" data-act="adjust">重新安排现有任务</button></div>`;
    document.body.appendChild(d); d.showModal();
    const close = () => { d.close(); d.remove(); };
    d.querySelector('[data-close]').onclick = close;
    d.querySelector('[data-act=plan]').onclick = () => { close(); runPlan(); };
    d.querySelector('[data-act=adjust]').onclick = () => { close(); $('adjustPlan')?.click(); };
  };
  return window.aiGate ? window.aiGate(go) : go();
});   // 第 07/11 段：第一次用 AI 先看说明卡；已有任务时可选重新拆或重新安排
async function runPlan() {
  if (!O?.brief?.trim()) { showProjectGoalForPlanning(); return; }
  try {
    const r = await api('/api/admin/plan', {});
    if (r.goal_required) { showProjectGoalForPlanning(); return; }
    if (!r.job_id) return toast(r.error || '规划失败', 'bad');
    toast('AI 正在拆任务，可在「规划进度」查看');
    await watchProjectPlan(r);
  } catch (err) { toast(err.message || '规划失败', 'bad'); }
}
async function watchProjectPlan(r) {
  openMonitor(true);
  const j = await watchJob(r.job_id) || await waitJob(r.job_id);
  if (j.state === 'done') {
    FIRST = true; SIG = ''; toast(`已生成 ${j.result.tasks} 个任务` + planScheduleSummary(j.result), 'ok');
    // 第 08 段：规划完成后，没有在线电脑端时提示负责人
    await refresh().catch(() => {});
    const waiting = (O?.tasks || []).filter(t => t.execution_wait === '等待有人打开电脑端来执行').length;
    if (waiting && !(O?.members || []).some(m => m.online)) toast(`有 ${waiting} 项任务需要电脑端执行，现在还没有人打开`, 'bad');
  }
  else toast('规划失败：' + ((j.result || {}).error || 'AI 暂时没有回应，请稍后重试'), 'bad');
  refresh().catch(() => {});
}
/* 截止时间: datetime-local 按浏览器本地时区解释，转成秒级时间戳交给服务器 */
const pad2 = n => String(n).padStart(2, '0');
const toLocalInput = d => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
$('dlset').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const v = $('dlin').value;
    if (!v) return toast('请先选择截止的日期和时间', 'bad');
    const ts = new Date(v).getTime() / 1000;
    if (!(ts > Date.now() / 1000)) return toast('截止时间必须晚于现在', 'bad');
    const r = await api('/api/admin/deadline', {deadline_ts: ts});
    if (!r.ok) return toast(r.error || '设置失败', 'bad');
    toast('截止时间已设置', 'ok'); refresh().catch(() => {});
  } catch (err) { toast(err.message || '设置失败', 'bad'); }
});
$('dlclr').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api('/api/admin/deadline', {clear: true});
    toast(r.ok ? '已取消截止时间，恢复按固定时长计时' : (r.error || '失败'), r.ok ? 'ok' : 'bad'); refresh().catch(() => {});
  } catch (err) { toast(err.message || '取消失败', 'bad'); }
});
if ($('clockbtn')) $('clockbtn').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api('/api/admin/start-clock', {});
    if (!r.ok) return toast(r.error || '启动计时失败', 'bad');
    toast('计时开始', 'ok'); refresh().catch(() => {});
  } catch (err) { toast(err.message || '启动计时失败', 'bad'); }
});
$('deploy').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api('/api/deploy', {});
    if (!r.ok || !r.job_id) return toast(r.error || '无法创建部署任务', 'bad');
    $('deploydetail').hidden = false; $('deploylog').textContent = '正在检查、打包并部署作品…';
    toast(r.existing ? '已有部署任务，正在查看进度' : '正在部署');
    const poll = setInterval(async () => {
      try { const s = await api('/api/jobs/' + r.job_id + '/stream'); $('deploylog').textContent = s.text || s.stage || '部署中…'; } catch (_) {}
    }, 2000);
    let j;
    try { j = await waitJob(r.job_id); } finally { clearInterval(poll); }
    if (j.state === 'done') {
      $('deployres').innerHTML = `已上线：<a target="_blank" rel="noopener" href="${esc(j.result.url)}">${esc(j.result.url)}</a>`;
      toast('部署成功', 'ok');
      $('deploylog').textContent = (j.result.log || []).join('\n') + '\n已上线：' + j.result.url;
    } else {
      const error = (j.result || {}).error || '服务暂时没有回应，请稍后重试';
      $('deploylog').textContent = error; $('deployres').textContent = '部署失败，请查看下方详情';
      toast('部署失败，请查看部署详情', 'bad');
    }
  } catch (err) { toast(err.message || '部署失败', 'bad'); }
});
$('dl').onclick = async () => {
  try {
    const r = await fetch('/api/repo/archive.zip', {headers: {'Authorization': 'Bearer ' + TOKEN, 'X-Project-ID': PROJECT_ID}});
    if (!r.ok) {
      let msg = '下载失败 (' + r.status + ')';
      try { const j = await r.json(); if (j?.error) msg = j.error; } catch (_) {}
      return toast(msg, 'bad');
    }
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement('a'); a.href = url; a.download = 'project.zip'; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (err) { toast(err.message || '下载失败', 'bad'); }
};

/* ---------- 暗色模式与右上角用户菜单 ---------- */
let ACCOUNT_CHECKING = false;
function safeAccount() {
  try { return typeof ACCOUNT !== 'undefined' ? ACCOUNT : null; } catch (_) { return null; }
}
function preferredTheme() {
  try {
    const saved = localStorage.getItem('teamagent-theme');
    if (saved === 'dark' || saved === 'light') return saved;
    if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) return 'dark';
  } catch (_) {}
  return 'light';
}
function currentTheme() {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}
function applyTheme(mode, persist = true) {
  const dark = mode === 'dark';
  if (dark) document.documentElement.dataset.theme = 'dark';
  else delete document.documentElement.dataset.theme;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = dark ? '#0d1117' : '#eef1f5';
  if (persist) { try { localStorage.setItem('teamagent-theme', dark ? 'dark' : 'light'); } catch (_) {} }
  const btn = $('themeToggle');
  if (btn) {
    btn.textContent = dark ? '☀ 浅色' : '☾ 暗色';
    btn.setAttribute('aria-pressed', String(dark));
  }
}
function toggleTheme() { applyTheme(currentTheme() === 'dark' ? 'light' : 'dark', true); }

function syncUserMenu() {
  const acctObj = safeAccount();
  const name = ME?.name || acctObj?.name || '未登录';
  const roleLabel = ME ? (ME.owner ? '所有者' : ME.role === 'admin' ? '管理员' : '成员') : '';
  const avatar = $('whoAvatar');
  if (avatar) avatar.textContent = (name && name !== '未登录') ? name.trim().charAt(0).toUpperCase() : '?';
  const uName = $('userMenuName');
  if (uName) uName.textContent = name;
  const uMeta = $('userMenuMeta');
  if (uMeta) {
    const acct = acctObj ? `@${acctObj.username}` : (ACCOUNT_CHECKING ? '正在确认账号身份…' : (TOKEN ? '登录码进入' : '未登录账号'));
    uMeta.textContent = [roleLabel, acct].filter(Boolean).join(' · ');
  }
  const hasAcct = !!acctObj;
  const loginBtn = $('userMenuLogin');
  if (loginBtn) loginBtn.textContent = hasAcct ? '切换账号' : (ACCOUNT_CHECKING ? '登录 / 切换账号' : '登录账号');
  const logoutBtn = $('userMenuLogout');
  if (logoutBtn) {
    logoutBtn.hidden = !(hasAcct || TOKEN);
    logoutBtn.textContent = hasAcct ? '退出登录' : (ACCOUNT_CHECKING ? '退出登录' : '退出当前团队');
  }
}

function initHeaderControls() {
  applyTheme(preferredTheme(), false);
  const closeMenu = (refocus = false) => {
    const m = $('userMenu');
    if (m && m.open) { m.open = false; if (refocus) m.querySelector('summary')?.focus(); }
  };
  if ($('themeToggle')) $('themeToggle').onclick = toggleTheme;
  if ($('userMenuTeams')) $('userMenuTeams').onclick = () => { closeMenu(); if (typeof openTeams === 'function') openTeams(); };
  if ($('userMenuMine')) $('userMenuMine').onclick = () => { closeMenu(); if (typeof openMine === 'function') openMine(true); };
  if ($('userMenuSettings')) $('userMenuSettings').onclick = () => { closeMenu(); if (typeof hubManage === 'function') hubManage('team', true); };
  if ($('userMenuLogin')) $('userMenuLogin').onclick = () => {
    closeMenu();
    if (typeof rememberTeam === 'function') rememberTeam();
    showLogin();
    if (typeof authMode === 'function') authMode('signin');
    if (typeof siteViews !== 'undefined' && siteViews?.show) siteViews.show('signin');
  };
  if ($('userMenuLogout')) $('userMenuLogout').onclick = async () => {
    closeMenu();
    if (ACCOUNT_CHECKING && typeof loadAccount === 'function') {
      try { await loadAccount(); } catch (_) {}
      ACCOUNT_CHECKING = false;
    }
    if (safeAccount() && typeof signOut === 'function') {
      signOut();
    } else {
      if (typeof clearWorkspaceDrafts === 'function' && typeof workspaceDraftScope === 'function') clearWorkspaceDrafts(workspaceDraftScope());
      forgetCurrent(TOKEN); TOKEN='';
      location.reload();
    }
  };
  document.addEventListener('toggle', e => {
    const d = e.target;
    if (!d || !d.open || !d.matches?.('#app .top details.compact-menu')) return;
    const sum = d.querySelector('summary');
    if (sum) {
      const top = Math.max(44, Math.min(window.innerHeight - 160, Math.round(sum.getBoundingClientRect().bottom + 6)));
      d.style.setProperty('--menu-top', `${top}px`);
    }
    const items = d.querySelector('.menu-items');
    if (items) {
      items.classList.remove('flip-left');
      const rect = items.getBoundingClientRect();
      if (rect.left < 8) items.classList.add('flip-left');
    }
  }, true);
  document.addEventListener('click', e => {
    const m = $('userMenu');
    if (m && m.open && !m.contains(e.target)) m.open = false;
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') closeMenu(true);
  });
  if (TOKEN && typeof loadAccount === 'function') {
    ACCOUNT_CHECKING = true;
    syncUserMenu();
    loadAccount().catch(() => {}).finally(() => { ACCOUNT_CHECKING = false; syncUserMenu(); });
  } else {
    syncUserMenu();
  }
}

const _onDomReady = fn => document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', fn, {once: true}) : queueMicrotask(fn);
_onDomReady(() => { initHeaderControls(); if (TOKEN) bootRetry(); else showLogin(); });
;
/* Structured token pricing used by team settings and the website administration page. */
const PRICE_KINDS = {input: '普通输入', output: '输出', cache_read: '缓存读取', cache_write: '缓存写入'};

function createPricingEditor(root, addButton) {
  const buttonClass = addButton.className;
  const days = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  const timezones = ['Asia/Shanghai', 'UTC', ...(Intl.supportedValuesOf?.('timeZone') || ['Asia/Hong_Kong', 'Asia/Tokyo', 'Europe/London', 'America/New_York'])];
  const models = document.createElement('datalist');
  models.id = `${root.id}-models`;
  root.after(models);
  const button = (text, attr) => `<button type="button" class="${esc(buttonClass)}" ${attr}>${text}</button>`;
  const fields = (rate, fallback = false) => `<div class="price-fields">${Object.entries(PRICE_KINDS).map(([k, label]) =>
    `<label>${label}<input type="number" data-rate="${k}" min="0" step="any" value="${esc(rate[k] ?? '')}" placeholder="${fallback ? '沿用基础价' : '未设置'}"></label>`).join('')}</div>`;

  function addPeriod(card, p = {}, focus = false) {
    const period = document.createElement('fieldset');
    period.className = 'price-period';
    period.innerHTML = `<legend>分时规则</legend><div class="price-line"><label>时段名称<input data-p="name" maxlength="80" placeholder="例如夜间优惠" value="${esc(p.name ?? '')}"></label>${button('删除时段', 'data-remove')}</div>
      <div class="price-fields"><label>开始时间<input type="time" data-p="start" value="${esc(p.start || '00:00')}"></label><label>结束时间<input type="time" data-p="end" value="${esc(p.end || '00:00')}"></label><label>生效日期<input type="date" data-p="effective_from" value="${esc(p.effective_from ?? '')}"></label><label>截止日期<input type="date" data-p="effective_to" value="${esc(p.effective_to ?? '')}"></label></div>
      <fieldset class="price-days"><legend>适用星期</legend>${days.map((day, i) => `<label><input type="checkbox" data-weekday="${i + 1}" ${!p.weekdays || p.weekdays.includes(i + 1) ? 'checked' : ''}>${day}</label>`).join('')}</fieldset>
      ${fields(p, true)}`;
    period.querySelector('[data-remove]').onclick = () => period.remove();
    card.querySelector('.price-periods').append(period);
    if (focus) period.querySelector('[data-p="name"]').focus();
  }

  function addPrice(model = '', rate = {}, focus = false) {
    const card = document.createElement('fieldset');
    card.className = 'price-card';
    const zones = [...new Set([...timezones, rate.timezone || 'Asia/Shanghai'])];
    card.innerHTML = `<legend>价格设置</legend><div class="price-line"><label>适用范围<select data-scope><option value="model">指定模型</option><option value="all" ${model === '*' ? 'selected' : ''}>通用价格</option></select></label>
      <label data-model-field>模型名或前缀<input data-model list="${esc(models.id)}" placeholder="选择或填写模型名" value="${esc(model === '*' ? '' : model)}"></label>${button('删除价格', 'data-remove')}</div>
      <label class="price-check"><input type="checkbox" data-enabled ${rate.enabled ? 'checked' : ''}>启用计费</label>
      <div class="price-meta"><label>币种<select data-currency><option value="CNY">人民币（CNY）</option><option value="USD" ${rate.currency === 'USD' ? 'selected' : ''}>美元（USD）</option></select></label>
      <label>1 美元折合人民币<input data-fx type="number" min="0" step="any" value="${esc(rate.cny_per_unit ?? 1)}"></label>
      <label>计价时区<select data-zone>${zones.map(z => `<option ${z === (rate.timezone || 'Asia/Shanghai') ? 'selected' : ''}>${esc(z)}</option>`).join('')}</select></label></div>
      ${fields(rate)}<div class="price-periods"></div>${button('添加分时规则', 'data-add-period')}`;
    const scope = card.querySelector('[data-scope]');
    const currency = card.querySelector('[data-currency]');
    const fx = card.querySelector('[data-fx]');
    scope.onchange = () => { card.querySelector('[data-model-field]').hidden = scope.value === 'all'; };
    currency.onchange = () => { fx.disabled = currency.value === 'CNY'; };
    scope.onchange(); currency.onchange();
    card.querySelector('[data-remove]').onclick = () => card.remove();
    card.querySelector('[data-add-period]').onclick = () => addPeriod(card, {}, true);
    root.append(card);
    (rate.periods || []).forEach(p => addPeriod(card, p));
    if (focus) card.querySelector('[data-model]').focus();
  }

  function read() {
    const entries = new Map();
    const rates = el => Object.fromEntries([...el.querySelectorAll(':scope > .price-fields [data-rate]')].map(e => [e.dataset.rate, e.value === '' ? null : e.valueAsNumber]));
    for (const card of root.querySelectorAll('.price-card')) {
      const val = selector => card.querySelector(selector).value;
      const model = val('[data-scope]') === 'all' ? '*' : val('[data-model]').trim();
      const enabled = card.querySelector('[data-enabled]').checked;
      const base = rates(card);
      const rules = [...card.querySelectorAll('.price-period')];
      if ([...card.querySelectorAll('input[type=number]')].some(e => !e.disabled && !e.validity.valid)) throw Error('价格和汇率须为非负数字');
      if (!model && !enabled && !rules.length && Object.values(base).every(v => v === null)) continue;
      if (!model) throw Error('请填写模型名或选择通用价格');
      if (entries.has(model)) throw Error(model === '*' ? '只能设置一项通用价格' : `模型价格重复：${model}`);
      if (enabled && (base.input === null || base.output === null)) throw Error(`请填写${model === '*' ? '通用价格' : model}的普通输入和输出单价`);
      const currency = val('[data-currency]');
      const fx = currency === 'CNY' ? 1 : Number(val('[data-fx]'));
      if (fx <= 0) throw Error('美元换算汇率须大于零');
      const periods = rules.map((el, i) => {
        const weekdays = [...el.querySelectorAll('[data-weekday]:checked')].map(e => Number(e.dataset.weekday));
        if (!weekdays.length) throw Error(`分时规则 ${i + 1} 请至少选择一个星期`);
        const values = Object.fromEntries([...el.querySelectorAll('[data-p]')].map(e => [e.dataset.p, e.value]));
        if (!values.start || !values.end) throw Error(`分时规则 ${i + 1} 请填写开始和结束时间`);
        if (values.effective_from && values.effective_to && values.effective_from > values.effective_to) throw Error('生效日期不能晚于截止日期');
        return {...rates(el), ...values, weekdays};
      });
      entries.set(model, {...base, enabled, currency, cny_per_unit: fx, timezone: val('[data-zone]'), periods});
    }
    return Object.fromEntries(entries);
  }

  function load(prices = {}) {
    root.replaceChildren();
    for (const [model, rate] of Object.entries(prices || {})) {
      addPrice(model, Array.isArray(rate) ? {input: rate[0], output: rate[1], enabled: false} : rate);
    }
    if (!root.childElementCount) addPrice();
  }

  function updateModels(names) {
    models.replaceChildren(...[...new Set(names || [])].map(name => {
      const option = document.createElement('option'); option.value = name; return option;
    }));
  }

  addButton.onclick = () => addPrice('', {}, true);
  return {load, read, updateModels};
}
;
/* User editable rates and a ledger that distinguishes actual, historical and pending charges. */
const BILL_STATUS = {actual: '按实际用量计费', legacy: '历史估算', missing_usage: '缺少 usage，待核对', unpriced: '未启用或缺少价格', tokendance: '按 TokenDance 实际扣费'};
const money6 = v => Number(v || 0).toFixed(6);
const tokenNum = v => Number(v || 0).toLocaleString('zh-CN');
const rateText = (v, r) => v == null ? '未设置' : `${r.currency === 'USD' ? '$' : '¥'}${v}`;

let _lastBillingSig = '';
function renderBilling(b) {
  const sig = JSON.stringify([b.total, b.left, b.gift_cny, b.statuses, b.current_rates, b.by_model, (b.ledger || []).slice(0, 20).map(u => [u.id, u.ts, u.cost, u.billing_status])]);
  if (sig === _lastBillingSig) return;
  _lastBillingSig = sig;
  const statuses = Object.fromEntries((b.statuses || []).map(s => [s.billing_status, s]));
  const pending = (statuses.missing_usage?.calls || 0) + (statuses.unpriced?.calls || 0);
  const gift = Number(b.gift_cny || 0), actual = Number(b.actual_budget ?? b.total ?? 0), eff = Number(b.total || 0);
  $('billingnote').textContent = `团队可用总额 ¥${eff.toFixed(2)}（赠送 ¥${gift.toFixed(2)} + 实际预算 ¥${actual.toFixed(2)}）· 剩余 ¥${Number(b.left || 0).toFixed(2)} · 按用量计费 ¥${money6(statuses.actual?.cost)} · 待核对 / 定价 ${pending} 次`;
  $('rateview').innerHTML = Object.entries(b.current_rates || {}).map(([model, r]) => `<tr><td>${esc(model)}</td><td>${esc(r.period)}<br><small>${esc(r.timezone || '')}</small></td>${Object.keys(PRICE_KINDS).map(k => `<td>${esc(rateText(r[k], r))}</td>`).join('')}<td>${r.enabled ? '已启用' : '未启用'}${r.currency === 'USD' ? `<br><small>1 USD = ${esc(r.cny_per_unit)} CNY</small>` : ''}</td></tr>`).join('') || '<tr><td colspan="7">尚未设置模型价格，请管理员在“设置”中添加。</td></tr>';
  $('modelusage').innerHTML = (b.by_model || []).map(m => `<tr><td>${esc(m.model)}</td><td>${tokenNum(m.calls)}</td><td>${tokenNum(m.in_tok)}</td><td>${tokenNum(m.out_tok)}</td><td>${tokenNum(m.cache_read_tok)}</td><td>${tokenNum(m.cache_write_tok)}</td><td>¥${money6(m.cost)}</td></tr>`).join('') || '<tr><td colspan="7">还没有调用记录</td></tr>';
  $('usageledger').innerHTML = (b.ledger || []).slice(0, 20).map(u => {
    const r = u.price_snapshot, breakdown = u.breakdown || {};
    const tok = {input: u.ordinary_in_tok, output: u.out_tok, cache_read: u.cache_read_tok, cache_write: u.cache_write_tok};
    const detail = r ? `<details><summary>${esc(r.period)} · 输入 ${tokenNum(u.in_tok)} / 输出 ${tokenNum(u.out_tok)}</summary>${Object.entries(PRICE_KINDS).map(([k, title]) => `<div>${title}：${tokenNum(tok[k])} token × ${esc(rateText(r[k], r))} / 百万 = ¥${money6(breakdown[k])}</div>`).join('')}<div>${esc(r.timezone || '')} · ${esc(r.currency)}${r.currency === 'USD' ? ' · 汇率 ' + esc(r.cny_per_unit) : ''}</div></details>` : '旧记录无完整价格快照';
    return `<tr><td>${esc(new Date(u.ts * 1000).toLocaleString('zh-CN'))}<br>${esc(u.member_name || '')}${u.path === '/brief' ? ' · 简报' : u.path === '/rework-advice' ? ' · 退回修改建议' : u.path === '/daily-report' ? ' · 日报' : u.path === '/advisor' ? ' · 参谋' : u.path === '/twin' ? ' · 分身' : u.path === '/memory' ? ' · 记忆' : ''}</td><td>${esc(u.model)}</td><td>${detail}</td><td>¥${money6(u.cost)}</td><td>${esc(BILL_STATUS[u.billing_status] || u.billing_status)}</td></tr>`;
  }).join('') || '<tr><td colspan="5">还没有调用记录</td></tr>';
}

const teamPricing = createPricingEditor($('priceeditor'), $('priceadd'));
function loadPricingEditor(prices, models) { teamPricing.updateModels(models); teamPricing.load(prices); }
function readPricingEditor() { return teamPricing.read(); }
document.getElementById('usageclose').onclick=()=>hubManage('usage',false);
$('billreconcile').onclick = e => withBtn(e.currentTarget, async () => {
  const r = await api('/api/budget/reconcile', {});
  if (!r.ok) return toast(r.error || '结算失败', 'bad');
  const td = r.tokendance_settled ? `（其中 TokenDance 实际扣费 ${r.tokendance_settled} 次）` : '';
  toast(`已结算 ${r.settled} 次，共 ¥${money6(r.cost)}${td}${r.tokendance_error ? '。' + r.tokendance_error : ''}`, r.tokendance_error ? 'bad' : 'ok'); refresh();
});
;
/* 设置抽屉: 上游模型、项目说明、预算、成员与安装命令。依赖 app.js 里的 $ api esc toast waitJob withBtn。 */
function openDrawer(on) { hubManage('settings',on); if(on&&TOKEN)loadSettings(); }
function openMine(on) { hubManage('connection',on); if(on&&TOKEN)loadMine(); }
/* 第 08 步起 #setbtn / #mybtn 由 workspace.js 在后面的脚本包里创建，这里用事件委托，避免启动时找不到元素而中断后续脚本 */
document.addEventListener('click', e => {
  if (e.target.closest?.('#setbtn')) openDrawer(true);
  else if (e.target.closest?.('#mybtn')) openMine(true);
});
$('closebtn').onclick = () => openDrawer(false);
$('myclose').onclick = () => openMine(false);

async function loadWinDownload() {
  const r = await fetch('/download/teamagent/windows/info').then(x => x.json()).catch(() => null);
  if (!r || !r.ok) return;
  const link = $('win_dl'), note = $('win_dl_note');
  if (!r.available) {
    link.hidden = true;
    note.textContent = 'Windows 客户端可执行程序还没有准备好，请联系网站管理员检查部署。';
  } else if (r.source === 'exe') {
    link.hidden = false;
    link.textContent = '下载 Windows 客户端（TeamAgent.exe）';
    const mb = r.size ? ` · ${(r.size / (1024 * 1024)).toFixed(1)} MB` : '';
    const ver = r.version ? `v${r.version}` : '';
    const sha = r.short_sha && r.short_sha !== r.version ? ` · #${r.short_sha}` : '';
    const built = r.built_at ? ` · 构建于 ${r.built_at.slice(0, 10)}` : '';
    note.textContent = `单文件可执行程序${ver ? `（${ver}${sha}${built}${mb}）` : ''}，下载后直接双击运行，用网站账号登录即可。旧版 Python 用户直接运行本程序即可迁移，原 ~/.teamhub 配置自动保留。`;
  } else {
    link.hidden = false;
    link.textContent = '下载 Windows 免安装版';
    note.textContent = '解压整个压缩包，打开 TeamAgent.exe，用网站账号登录并选择团队。';
  }
}
async function loadMine() {
  loadMcpToken();
  loadMcpClients();
  loadWinDownload();
  const r = await api('/api/me/budget');
  if (!r.ok) return toast(r.error || '读取失败', 'bad');
  const m = r.me;
  $('m_info').textContent = `已用 ¥${m.spent}，还剩 ¥${m.remaining}，当前上限 ¥${m.budget}`;
  const p = m.budget ? m.spent / m.budget * 100 : 0;
  $('m_bar').style.width = Math.min(100, p) + '%'; $('m_bar').classList.toggle('hot', p > 80);
  $('m_budget').value = m.budget; $('m_budget').min = m.min_budget; $('m_budget').max = m.max_budget;
  $('m_range').textContent = `可设范围 ¥${m.min_budget} 到 ¥${m.max_budget}。总预算扣掉储备金后，队友已占的部分不能再分给你。`;
  $('m_save').disabled = false;
  $('m_base').value = r.relay_url ? r.relay_url + '/v1' : '管理员还没有配置';
  $('m_key').value = r.relay_key;
  if ($('reminder_url')) $('reminder_url').value = publicOrigin + '/api/me/reminders';
}
$('reminder_copy')?.addEventListener('click', () => {
  if (copyText($('reminder_url').value)) toast('提醒接口地址已复制', 'ok');
  else prompt('请手动复制：', $('reminder_url').value);
});
$('reminder_test')?.addEventListener('click', async () => {
  const r = await api('/api/me/reminders');
  if (!r.ok) return toast(r.error || '读取提醒失败', 'bad');
  const text = r.voice_text || '当前没有待处理提醒';
  $('reminder_preview').textContent = '播报文案：' + text;
  if (typeof window !== 'undefined' && 'speechSynthesis' in window && typeof SpeechSynthesisUtterance === 'function') {
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = 'zh-CN';
      window.speechSynthesis.speak(u);
    } catch (e) {
      toast('浏览器语音播报不可用，已显示文字文案');
    }
  } else {
    toast('当前浏览器不支持语音朗读，已显示文字文案');
  }
});
$('m_save').onclick = e => withBtn(e.currentTarget, async () => {
  $('m_result').textContent = '正在保存我的额度…';
  const r = await api('/api/me/budget', {budget: $('m_budget').value});
  $('m_result').textContent = r.ok ? `我的额度已更新为 ¥${r.budget}。团队预算与单价未改变。` : (r.error || '保存失败');
  $('m_result').classList.toggle('bad', !r.ok);
  if (!r.ok) return;
  loadMine(); refresh();
});
/* 用量、预算与接入互相可达：按钮直接打开对应分页并定位到小节 */
document.addEventListener('click', e => {
  const b = e.target.closest('[data-go-usage],[data-go-settings]');
  if (!b) return;
  if (b.hasAttribute('data-go-usage')) { hubManage('usage'); loadMine(); $('my-quota')?.scrollIntoView({block: 'start'}); return; }
  const card = b.dataset.goSettings || 'set-model';
  enterSettings({'set-project': 'project', 'set-features': 'features'}[card] || 'model'); loadSettings();
  document.getElementById(card)?.scrollIntoView({block: 'start'});
});

/* 站点是 http，浏览器不提供 navigator.clipboard，只能用 execCommand */
function copyText(s) {
  const t = document.createElement('textarea'); t.value = s; t.style.cssText = 'position:fixed;opacity:0';
  document.body.appendChild(t); t.select();
  let ok = false; try { ok = document.execCommand('copy'); } catch (e) {}
  t.remove(); return ok;
}

$('mcp_url').value = publicOrigin + '/mcp';
$('mcp_http').hidden = !publicOrigin.startsWith('http:');
let mcpActive = null;
let mcpRequest = 0;
function showMcpState(active, scope, expiresAt) {
  mcpActive = active;
  const access = scope === 'account' ? '可访问账号加入的团队' : '仅可访问当前团队';
  $('mcp_status').textContent = (active ? '个人 Token 已启用' : '尚未启用个人 Token') + ' · ' + access +
    (active && expiresAt ? ' · 到期 ' + new Date(expiresAt * 1000).toLocaleString() : '');
  $('mcp_generate').textContent = active ? '重新生成 Token' : '生成个人 Token';
  $('mcp_generate').disabled = false;
  $('mcp_revoke').hidden = !active;
  $('mcp_revoke').disabled = !active;
}
let mcpSecret = '', mcpClients = null, mcpClientsRequest = 0;
const MCP_PLACEHOLDER = '<YOUR_TEAMAGENT_MCP_TOKEN>';
function showMcpSecret(token = '') {
  mcpSecret = token;
  $('mcp_value').value = token;
  $('mcp_new').hidden = !token;
  renderMcpClient();
}
async function loadMcpClients() {
  const attempt = ++mcpClientsRequest;
  const r = await api('/api/me/mcp-config');
  if (attempt !== mcpClientsRequest) return;
  if (!r.ok) { $('mcp_client_hint').textContent = r.error || '读取客户端列表失败，重新打开本页可重试。'; return; }
  mcpClients = r;
  const sel = $('mcp_client'), saved = sel.value || localStorage.getItem('tm_mcp_client') || 'claude_code';
  sel.replaceChildren(...Object.entries(r.clients).map(([k, c]) => new Option(c.label || k, k)));
  sel.value = r.clients[saved] ? saved : Object.keys(r.clients)[0];
  $('mcp_protocols').textContent = `MCP 兼容版本：${(r.protocols || []).join(', ')} · A2A 版本：${(r.a2a_protocols || []).join(', ')}` +
    ((r.workflow_steps || []).length ? ` · 推荐联调动作：${r.workflow_steps.join(' → ')}` : '');
  $('mcp_idem').textContent = r.idempotency_example ? JSON.stringify(r.idempotency_example, null, 2) : '';
  renderMcpClient();
}
/* 生成配置：预览里不出现令牌；复制或下载时才填入本页内存中的新令牌 */
function mcpConfigText(c, token) {
  if (c.json) {
    const raw = JSON.stringify(c.json, null, 2);
    return token ? JSON.stringify(JSON.parse(raw, (k, v) => typeof v === 'string' ? v.split(MCP_PLACEHOLDER).join(token) : v), null, 2) : raw;
  }
  return c.toml || '';
}
function renderMcpClient() {
  const c = mcpClients?.clients?.[$('mcp_client').value];
  $('mcp_copy_config').disabled = $('mcp_download_config').disabled = !c;
  if (!c) return;
  localStorage.setItem('tm_mcp_client', $('mcp_client').value);
  const masked = '<已生成的个人 Token · 复制时自动填入>';
  $('mcp_config_title').textContent = `${c.label} · ${c.json ? 'JSON 配置' : 'TOML 配置'}`;
  $('mcp_config_out').textContent = c.json ? mcpConfigText(c, mcpSecret ? masked : '') : c.toml;
  $('mcp_config_note').textContent = c.toml
    ? 'Codex 从环境变量 TEAMAGENT_MCP_TOKEN 读取令牌：复制配置后，再用“只复制 Token”设置该环境变量。'
    : mcpSecret ? '复制的配置已包含本页新生成的 Token，可直接粘贴到客户端。' : `配置中的 ${MCP_PLACEHOLDER} 需替换为个人 Token；先在第 2 步生成，复制时会自动填入。`;
  const hint = $('mcp_client_hint');
  hint.textContent = c.pilot_role === 'existing_client_baseline' ? '已有客户端基线。' : c.pilot_role === 'new_client_pilot' ? '新增客户端试点。' : '';
  if (c.docs) {   // 第 27 步：每种工具附官方说明链接
    const a = document.createElement('a');
    a.href = c.docs; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = '查看该工具的官方接入说明';
    hint.append(hint.textContent ? ' ' : '', a);
  }
  $('mcp_cmd_wrap').hidden = !c.command;
  $('mcp_cmd').textContent = c.command || '';
}
$('mcp_client').addEventListener('change', renderMcpClient);
async function copyPlain(text, label) {
  try { if (!navigator.clipboard) throw new Error(); await navigator.clipboard.writeText(text); }
  catch { if (!copyText(text)) return toast('复制失败，请手动复制' + label, 'bad'); }
  toast(label + '已复制', 'ok');
}
$('mcp_copy_config').onclick = () => {
  const c = mcpClients?.clients?.[$('mcp_client').value];
  if (c) copyPlain(mcpConfigText(c, c.json ? mcpSecret : ''), '配置');
};
$('mcp_download_config').onclick = () => {
  const key = $('mcp_client').value, c = mcpClients?.clients?.[key];
  if (!c) return;
  const a = document.createElement('a');
  a.download = c.toml ? 'config.toml' : ['windsurf', 'antigravity'].includes(key) ? 'mcp_config.json' : 'mcp.json';
  a.href = URL.createObjectURL(new Blob([mcpConfigText(c, c.json ? mcpSecret : '')], {type: c.toml ? 'text/plain' : 'application/json'}));
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
$('mcp_copy_cmd').onclick = () => {   // 第 27 步：有本页新令牌时，复制的命令直接可执行
  const cmd = $('mcp_cmd').textContent;
  copyPlain(mcpSecret ? cmd.split(MCP_PLACEHOLDER).join(mcpSecret) : cmd, '命令');
};
/* 检查连接：有本页新令牌时，按客户端方式真实调用 /mcp；否则只核对令牌状态 */
$('mcp_check').onclick = e => withBtn(e.currentTarget, async () => {
  const out = $('mcp_check_result');
  out.classList.remove('bad');
  out.textContent = '正在检查…';
  if (!mcpSecret) {
    const r = await api('/api/me/mcp-token');
    out.textContent = !r.ok ? (r.error || '读取令牌状态失败') : r.active
      ? `个人 Token 有效${r.expires_at ? '，到期 ' + new Date(r.expires_at * 1000).toLocaleString() : ''}。本页不保存旧 Token，要实际调用一次服务，请重新生成后再检查。`
      : r.expires_at ? '个人 Token 已过期，请重新生成。' : '还没有可用的个人 Token，请先在第 2 步生成。';
    out.classList.toggle('bad', !r.ok || !r.active);
    return;
  }
  try {
    const res = await fetch('/mcp', {method: 'POST', headers: {'Content-Type': 'application/json', Accept: 'application/json', Authorization: 'Bearer ' + mcpSecret},
      body: JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/list', params: {}})});
    const d = await res.json().catch(() => null);
    if (!res.ok || d?.error) throw Error(d?.error?.message || `连接失败（${res.status}）`);
    const names = (d.result?.tools || []).map(t => t.name);
    out.textContent = `连接正常：服务可用，当前 Token 可调用 ${names.length} 个工具（${names.join('、')}）。`;
  } catch (err) {
    out.textContent = (err.message || '连接失败') + '。可以重新生成 Token 后再试。';
    out.classList.add('bad');
  }
});
async function loadMcpToken() {
  if (!TOKEN) return;
  const attempt = ++mcpRequest;
  try {
    const r = await api('/api/me/mcp-token');
    if (attempt !== mcpRequest) return;
    if (!r.ok) throw new Error(r.error);
    showMcpState(r.active, r.scope, r.expires_at);
  } catch (e) {
    if (attempt === mcpRequest) $('mcp_status').textContent = '读取令牌状态失败。重新打开「连接电脑端」可重试。';
  }
}
async function changeMcpToken(action) {
  const ttl = $('mcp_ttl_min');
  if (action === 'generate' && (!ttl.value || !ttl.reportValidity())) return;
  if (mcpActive && !confirm(action === 'revoke' ? '撤销后，使用该 Token 的 MCP 客户端会立即断开。' :
    '重新生成后，旧 Token 会立即失效。')) return;
  ++mcpRequest;
  $('mcp_generate').disabled = true;
  $('mcp_revoke').disabled = true;
  try {
    const r = action === 'generate'
      ? await api('/api/me/mcp-token/refresh', {scopes: $('mcp_scope').value, ttl_sec: Number(ttl.value) * 60})
      : await api('/api/me/mcp-token', {action});
    if (!r.ok) throw new Error(r.error);
    showMcpSecret(document.getElementById('manage-connection')?.open && r.token ? r.token : '');
    $('mcp_check_result').textContent = '';
    showMcpState(r.active, r.scope, r.expires_at);
    toast(r.active ? '个人 MCP Token 已生成' : '个人 MCP Token 已撤销', 'ok');
  } catch (e) {
    toast(e.message || '更新 Token 失败', 'bad');
    await loadMcpToken();
  }
}
$('mcp_generate').onclick = () => changeMcpToken('generate');
$('mcp_revoke').onclick = () => changeMcpToken('revoke');
for (const [button, input, label] of [['mcp_copy_url', 'mcp_url', '地址'], ['mcp_copy_token', 'mcp_value', 'Token']]) {
  $(button).onclick = async () => {
    try {
      if (!navigator.clipboard) throw new Error();
      await navigator.clipboard.writeText($(input).value);
    } catch {
      if (!copyText($(input).value)) {
        $(input).select();
        return toast('请手动复制已选中的' + label, 'bad');
      }
    }
    toast(label + '已复制', 'ok');
  };
}

const modelFieldIds = ['s_url', 's_models', 's_def', 's_plan', 's_key'];
const modelFieldValues = () => modelFieldIds.map(id => $(id).value.trim());
let savedModel = null, savedModelFields = null, settingsLoadId = 0;
const modelLabel = value => `${value.source === 'platform' ? '平台模型' : '团队模型'} · ${value.model}`;
const hasUnsavedModel = () => savedModelFields && modelFieldValues().some((value, i) => value !== savedModelFields[i]);
function showSavedModel() {
  $('s_test_config').textContent = savedModel ? `已保存配置：${modelLabel(savedModel)}。` +
    (hasUnsavedModel() ? ' 表单有未保存的变更，本次测试使用上方已保存的配置。' : '') : '正在读取已保存的模型配置…';
}
for (const id of modelFieldIds) $(id).addEventListener('input', showSavedModel);

/* 功能模块：团队所有者开关低频模块；网站管理员统一设置的模块只读 */
async function loadFeatureSettings() {
  const r = await api('/api/features');
  if (!r.ok) { $('s_features_result').textContent = r.error || '读取功能模块失败'; return; }
  renderFeatureSettings(r);
}
function renderFeatureSettings(r) {
  const lock = !r.can_edit;
  $('s_features').innerHTML = r.features.map(f => `<label class="feature-row"><input type="checkbox" data-feature-key="${esc(f.key)}" ${f.enabled ? 'checked' : ''} ${lock || f.site_locked ? 'disabled' : ''}>` +
    `<span><b>${esc(f.name)}</b><span class="sub">${esc(f.desc)}${(r.suggest || []).includes(f.key) ? ' 团队已有 2 名以上成员或已配置 AI 助手，可以开启。' : ''}${f.depends_names.length ? ' 需要先开启：' + f.depends_names.map(esc).join('、') + '。' : ''}${f.site_locked ? ' 由网站管理员统一设置。' : ''}</span></span></label>`).join('');
  $('s_features_core').textContent = '始终开启：' + r.core.join('、');
  $('s_features_save').hidden = lock;
  $('s_features_scope').textContent = lock ? '作用对象：整个团队。只有团队所有者可以开关，你可以查看当前状态。' : '作用对象：整个团队。关闭模块不会删除已有数据，重新开启后恢复。';
  applyFeatures(r.enabled);
}
$('s_features_save').onclick = async () => {
  const features = {};
  $('s_features').querySelectorAll('input[data-feature-key]:not(:disabled)').forEach(x => { features[x.dataset.featureKey] = x.checked; });
  const r = await api('/api/features', {features});
  $('s_features_result').textContent = r.ok ? '已保存' : (r.error || '保存失败，请稍后重试');
  if (r.ok) renderFeatureSettings(r);
};
async function loadSettings({keepDraft = true, keepUpstream = false} = {}) {
  loadFeatureSettings();
  const load = ++settingsLoadId;
  const r = await api('/api/admin/settings');
  if (load !== settingsLoadId) return;
  if (!r.ok) return toast(r.error || '读取设置失败', 'bad');
  const c = r.config, u = r.relay || {};
  const existing = keepDraft && (keepUpstream || hasUnsavedModel()) ? modelFieldValues() : null;
  $('seterr').textContent = r.relay_error || '';
  /* 账号新建的团队: 说明当前使用平台模型(受网站管理员设定的平台额度约束)还是团队自己的模型 */
  const pf = u.platform, box = $('s_platform');
  modelSource = r.model_source || (pf ? (u.provider === 'tokendance' ? 'tokendance' : pf.mode === 'platform' ? 'platform' : 'own') : 'own');
  modelViews = pf ? ['tokendance', ...(r.platform_available ? ['platform'] : []), 'own'] : ['own'];
  renderTokendance(pf, u);
  const projectName = (typeof projectData !== 'undefined' && projectData?.projects?.find(x => x.id === PROJECT_ID)?.name) || '';
  $('s_project_scope').textContent = `作用对象：当前项目${projectName ? '「' + projectName + '」' : ''}。不会修改模型、预算或单价。`;
  if (pf) box.innerHTML = modelSource === 'platform'
    ? `平台额度 ¥${Number(pf.quota).toFixed(2)}，已用 ¥${Number(pf.spent).toFixed(2)}${pf.disabled ? '（网站管理员暂未开通，调用会被拒绝）' : ''}。费用按平台单价计算，额度用完后请联系网站管理员或改用 TokenDance。`
    : `平台模型由网站提供，有额度上限，按平台单价计费。<button type="button" class="btn ghost" id="s_clear_up">改用平台模型</button>`;
  $('s_clear_up')?.addEventListener('click', async () => {
    if ($('s_save').disabled || $('s_test').disabled || !confirm('清除团队自己的模型配置，改用平台模型？')) return;
    const j = await api('/api/admin/settings', {clear_upstream: true});
    $('s_save_result').textContent = j.ok && !j.relay_error ? '已改用平台模型' : (j.relay_error || j.error || '保存失败');
    await loadSettings({keepDraft: !j.ok || !!j.relay_error});
  });
  $('s_url').value = u.upstream_url || ''; $('s_key').value = '';
  $('s_keyst').textContent = u.has_key ? '（已设置）' : r.relay_error ? '（状态暂不可读）' : '（未设置）';
  $('s_models').value = (u.models || []).join(',');
  $('s_def').value = c.default_model || 'deepseek-chat'; $('s_plan').value = c.planner_model || 'deepseek-chat';
  policyModelList();
  savedModel = r.model_connection || {source: pf?.mode === 'platform' ? 'platform' : 'team', model: $('s_plan').value};
  savedModelFields = modelFieldValues();
  if (existing) modelFieldIds.forEach((id, i) => {
    if (!keepUpstream || ['s_url', 's_models', 's_key'].includes(id)) $(id).value = existing[i];
  });
  showSavedModel();
  if (!$('s_test').classList.contains('busy')) $('s_test').disabled = false;
  $('s_track').value = c.track || '';
  $('s_timed').checked = !!c.timed;
  $('s_total').value = c.total_budget; if ($('s_gift')) $('s_gift').value = c.gift_cny ?? 0; $('s_dur').value = c.duration_min;
  loadPricingEditor(c.prices, u.models); downgradeConfig={...(c.downgrade||{})}; $('s_dg_limit').value=downgradeConfig.below_cny??0; $('s_dg_model').value=downgradeConfig.model||''; $('downgrade-models').innerHTML=(u.models||[]).map(m=>`<option value="${esc(m)}"></option>`).join('');
  $('s_site').value = c.deploy_site || 'demo';
  showModelView(modelViews.includes(modelView) ? modelView : modelSource);
}

/* 第 09 步：模型账户按来源展开。TokenDance 不显示单价编辑器（费用以实际扣费为准）；
   平台模型只显示额度与已用金额；自己的 API Key 在“高级”里填写地址、Key 和高级计价。 */
let modelSource = 'own', modelViews = ['own'], modelView = '';
const MODEL_SOURCE_NAMES = {tokendance: 'TokenDance', platform: '平台模型', own: '使用自己的 API Key'};
function showModelView(view) {
  if (!modelViews.includes(view)) view = modelViews.includes(modelSource) ? modelSource : modelViews[0];
  const legacy = modelViews.length === 1;
  $('s_source').hidden = legacy;
  document.querySelectorAll('[data-model-view]').forEach(b => {
    b.hidden = !modelViews.includes(b.dataset.modelView);
    b.classList.toggle('on', b.dataset.modelView === view);
    b.setAttribute('aria-pressed', b.dataset.modelView === view);
  });
  $('s_source_note').textContent = `当前使用：${MODEL_SOURCE_NAMES[modelSource]}` +
    (view !== modelSource ? `。下面是改用${MODEL_SOURCE_NAMES[view]}的设置，完成连接或保存后才会切换。` : '');
  $('s_td').hidden = view !== 'tokendance';
  $('s_platform').hidden = view !== 'platform';
  $('s_own').hidden = view !== 'own';
  if (view === 'own' && !$('s_own').dataset.touched) $('s_own').open = true;
  $('s_pricing').hidden = view !== 'own';
  const note = {tokendance: '费用以 TokenDance 实际扣费为准，无需设置单价。', platform: '费用按网站设定的平台单价计算，无需设置单价。'}[view];
  $('s_price_note').hidden = !note; $('s_price_note').textContent = note || '';
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-model-view]');
  if (!b) return;
  modelView = b.dataset.modelView;
  showModelView(modelView);
});

/* TokenDance：团队用自己的 TokenDance 账户支付模型费用。授权走 S256 PKCE，Key 只保存在中转，网页不接触。 */
const TD_PERIOD = {month: '每月', week: '每周', day: '每天', total: '总额'};
function renderTokendance(pf, u) {
  const box = $('s_td');
  if (!pf) return;
  const on = u.provider === 'tokendance';
  if (!box.dataset.intro) box.dataset.intro = $('s_td_state').textContent;
  $('s_td_connect').textContent = on ? '重新授权' : '连接 TokenDance';
  $('s_td_topup').hidden = $('s_td_refresh').hidden = $('s_td_auto').parentElement.hidden = !on;
  if (!on) { $('s_td_state').textContent = box.dataset.intro; return; }
  api('/api/model-account').then(r => { if (r?.ok) $('s_td_auto').checked = r.auto_reconcile; }).catch(() => {});
  const limit = u.limit ? `，限额 ${TD_PERIOD[u.quota_period] || ''} ¥${Number(u.limit).toFixed(2)}` : '，未设限额';
  $('s_td_state').textContent = `已连接 TokenDance（Key 末四位 ${u.key_tail || '—'}${limit}）。正在读取余额…`;
  loadTokendanceBalance(limit);
}
async function loadTokendanceBalance(limit = '') {
  const r = await api('/api/tokendance/status');
  if (!r.ok || !r.connected) { $('s_td_state').textContent = r.error || '暂时无法读取 TokenDance 状态'; return; }
  const base = `已连接 TokenDance（Key 末四位 ${r.key_tail || '—'}${limit || (r.limit ? `，限额 ${TD_PERIOD[r.quota_period] || ''} ¥${Number(r.limit).toFixed(2)}` : '，未设限额')}）`;
  $('s_td_state').textContent = r.error ? `${base}。${r.error}` : `${base}。账户余额 ¥${Number(r.balance || 0).toFixed(2)}，累计已用 ¥${Number(r.used || 0).toFixed(2)}。在「用量与费用」点「结算待定价调用」可按 TokenDance 实际扣费入账。`;
}
$('s_td_connect').onclick = e => withBtn(e.currentTarget, async () => {
  const raw = $('s_td_limit').value.trim();
  const r = await api('/api/tokendance/authorize', {limit: raw === '' ? null : Number(raw), quota_period: $('s_td_period').value});
  if (!r.ok) { $('s_td_msg').textContent = r.error || '无法发起授权'; return; }
  $('s_td_msg').textContent = '正在前往 TokenDance 确认授权，10 分钟内有效…';
  location.href = r.url;
});
$('s_td_auto').onchange = async e => {
  const r = await api('/api/model-account/settings', {auto_reconcile: e.target.checked});
  $('s_td_msg').textContent = r?.ok ? (r.auto_reconcile ? '已开启每日自动对账' : '已关闭每日自动对账，可在「用量与费用」手动结算') : (r?.error || '保存失败，请重试');
};
$('s_td_refresh').onclick = e => withBtn(e.currentTarget, () => loadTokendanceBalance());
$('s_td_topup').onclick = e => withBtn(e.currentTarget, async () => {
  const amount = Number(prompt('充值金额（整数元，1–100000）', '20'));
  if (!Number.isInteger(amount) || amount < 1 || amount > 100000) { if (amount) $('s_td_msg').textContent = '充值金额须为 1 至 100000 的整数'; return; }
  const win = window.open('', '_blank');
  const r = await api('/api/tokendance/topup', {amount});
  if (!r.ok) { win?.close(); $('s_td_msg').textContent = r.error || '创建充值会话失败'; return; }
  if (win) win.location = r.payment_url; else location.href = r.payment_url;
  $('s_td_msg').textContent = '已打开 TokenDance 支付页面。付款完成后点「刷新余额」。';
});
(function tokendanceReturn() {
  const q = new URLSearchParams(location.search), st = q.get('tokendance');
  if (!st || q.get('return_to') === 'onboarding') return;   // 建团队向导的回跳由 onboarding.js 处理
  q.delete('tokendance');
  history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : '') + location.hash);
  const text = {connected: '已连接 TokenDance，团队模型改为从 TokenDance 账户扣费', denied: '已取消 TokenDance 授权',
                expired: 'TokenDance 授权已超时，请重新连接', failed: '连接 TokenDance 失败，请重试'}[st];
  if (text) setTimeout(() => { toast(text, st === 'connected' ? 'ok' : 'bad'); if (typeof hubTab === 'function') hubTab('settings'); }, 900);
})();

let downgradeConfig={};
function readDowngrade(){
 const value=$('s_dg_limit').value,limit=Number(value);
 if(value.trim()===''||!Number.isFinite(limit)||limit<0)throw Error('请输入不小于 0 的额度阈值');
 return {...downgradeConfig,below_cny:limit,model:$('s_dg_model').value.trim()};
}

$('s_own').addEventListener('toggle', () => { $('s_own').dataset.touched = '1'; });
async function saveSettingsPart(button, result, payload, okText) {
  result.classList.remove('bad');
  result.textContent = '正在保存…';
  const r = await api('/api/admin/settings', payload);
  if (!r.ok) throw Error(r.error || '保存失败');
  result.textContent = r.relay_error ? `${okText} ${r.relay_error}` : okText;
  result.classList.toggle('bad', !!r.relay_error);
  return r;
}
/* 团队模型：只提交本卡片的字段；上游地址、Key 与模型列表只在改动时提交 */
$('s_save').onclick = e => withBtn(e.currentTarget, async () => {
  $('s_test').disabled = true;
  $('s_msg').textContent = '';
  const [url, models, def, plan, key] = modelFieldValues(), saved = savedModelFields || [];
  try {
    const r = await saveSettingsPart(e.currentTarget, $('s_save_result'), {
      ...(url !== saved[0] || key ? {upstream_url: url} : {}), ...(key ? {upstream_key: key} : {}),
      ...(models !== saved[1] ? {models: models.split(',').map(x => x.trim()).filter(Boolean)} : {}),
      default_model: def, planner_model: plan}, '设置已保存。');
    await loadSettings({keepDraft: !!r.relay_error, keepUpstream: !!r.relay_error});
    refresh();
  } catch (err) {
    $('s_save_result').textContent = err.message || '保存失败';
    $('s_save_result').classList.add('bad');
  } finally { $('s_test').disabled = !savedModel; }
});
$('s_project_save').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    await saveSettingsPart(e.currentTarget, $('s_project_result'),
      {track: $('s_track').value, duration_min: +$('s_dur').value, deploy_site: $('s_site').value.trim(), timed: $('s_timed').checked}, '项目参数已保存，模型与定价未改变。');
    refresh();
  } catch (err) { $('s_project_result').textContent = err.message; $('s_project_result').classList.add('bad'); }
});
$('s_budget_save').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    await saveSettingsPart(e.currentTarget, $('s_budget_result'), {
      total_budget: +$('s_total').value, ...($('s_gift') ? {gift_cny: +$('s_gift').value} : {}),
      prices: readPricingEditor(), downgrade: readDowngrade()}, '预算与计价已保存。成员个人额度未改变。');
    refresh();
  } catch (err) { $('s_budget_result').textContent = err.message; $('s_budget_result').classList.add('bad'); }
});

$('s_test').onclick = e => withBtn(e.currentTarget, async () => {
  $('s_save').disabled = true;
  let selection = modelLabel(savedModel);
  $('s_msg').textContent = `正在测试已保存配置（${selection}）…`;
  $('s_msg').style.color = '';
  try {
    const r = await api('/api/admin/test-llm', {});
    if (r.model_connection) selection = modelLabel(r.model_connection);
    if (!r.ok) {
      const err = r.error || '探测启动失败';
      $('s_msg').textContent = `已保存配置（${selection}）连接失败：${err}`;
      $('s_msg').style.color = 'var(--bad, #b42318)';
      return toast('连接失败: ' + err, 'bad');
    }
    const j = await waitJob(r.job_id);
    if (j.state === 'done') {
      const res = j.result || {};
      if (res.model) selection = modelLabel({...r.model_connection, ...res});
      $('s_msg').textContent = `已保存配置（${selection}）连接正常（${res.ms ?? 0} ms）`;
      $('s_msg').style.color = 'var(--ok, #067647)';
      toast('模型连接正常', 'ok');
    } else {
      const err = (j.result || {}).error || '模型未返回有效响应，请检查模型接口地址、API Key 和模型服务状态';
      $('s_msg').textContent = `已保存配置（${selection}）连接失败：${err}`;
      $('s_msg').style.color = 'var(--bad, #b42318)';
      toast('连接失败: ' + err, 'bad');
    }
  } catch (err) {
    const msg = err.message || '网络异常';
    $('s_msg').textContent = `已保存配置（${selection}）连接失败：${msg}`;
    $('s_msg').style.color = 'var(--bad, #b42318)';
    toast('连接失败: ' + msg, 'bad');
  } finally { $('s_save').disabled = false; }
});

/* 第 24 步：模型选择只列出策略允许的模型（服务端同样拒绝范围外的模型） */
async function policyModelList() {
  if (typeof featureOn === 'function' && !featureOn('org_view')) return;   /* 第 05 段：模型策略属于智能组织 */
  const r = await api('/api/policy');
  const allowed = r?.effective?.allowed;
  let list = document.getElementById('policy-models');
  if (!list) { list = document.createElement('datalist'); list.id = 'policy-models'; document.body.appendChild(list); }
  list.innerHTML = (allowed || r?.upstream_models || []).map(m => `<option value="${esc(m)}">`).join('');
  for (const id of ['s_def', 's_plan']) $(id)?.setAttribute('list', 'policy-models');
  const hint = $('s_policy_hint') || Object.assign(document.createElement('p'), {id: 's_policy_hint', className: 'sub'});
  hint.textContent = allowed ? `模型策略：本团队仅允许使用 ${allowed.join('、')}。默认模型和规划模型只能从中选择。` : '';
  $('s_def')?.closest('.row')?.after(hint);
}
;
/* 规划监看: 轮询 /api/jobs/<id>/stream，显示阶段时间线、模型实时输出、速度和已解析任务数。依赖 app.js 里的 $ api esc toast。 */
let MON = {id: 0, off: 0, text: '', timer: null, resolve: null, t0: 0, lastChars: 0, lastTs: 0, speed: 0, fails: 0};
const KIND_NAME = {plan: 'AI 帮我拆任务', replan: '重新安排', dispatch: '重新安排'};
const fmtDur = s => { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };

function openMonitor(on) {
  $('mondrawer').classList.toggle('on', on); $('veil').classList.toggle('on', on);
  if (on) { $('drawer').classList.remove('on'); $('mydrawer').classList.remove('on'); }
}
$('monbtn').onclick = async () => {
  openMonitor(true);
  if (MON.id && MON.timer) return;           // 正在监看，不重置
  const r = await api('/api/jobs/latest?kind=plan,replan,dispatch');
  if (r.job_id) watchJob(r.job_id); else $('monsum').textContent = '还没有规划或调度记录。点「AI 帮我拆任务」开始。';
};
$('monclose').onclick = () => openMonitor(false);
$('veil').addEventListener('click', () => openMonitor(false));
document.addEventListener('keydown', e => { if (e.key === 'Escape') openMonitor(false); });

function renderMonitor(d) {
  const j = d.job, run = j.state === 'running', failed = j.state === 'failed';
  const start = j.created_at, end = run ? d.now : (j.finished_at || d.now);
  const pill = $('monstate');
  pill.textContent = run ? '进行中' : failed ? '失败' : '已完成';
  pill.className = 'pill ' + (run ? 'run' : failed ? 'bad' : 'ok');
  const kn = KIND_NAME[j.kind] || j.kind;
  $('monretry').hidden = !failed || !ME || ME.role !== 'admin' || !['plan','replan'].includes(j.kind);
  $('monretry').dataset.kind = j.kind;
  $('monsum').textContent = `${kn} #${j.id}`;
  $('montitle').textContent = j.kind === 'dispatch' ? '规划进度' : '规划进度';
  $('mon_el').textContent = fmtDur(end - start);
  $('mon_ch').textContent = d.chars.toLocaleString();
  $('mon_th').textContent = d.think_chars.toLocaleString();
  const now = performance.now();
  if (MON.lastTs && d.chars >= MON.lastChars && now > MON.lastTs) {
    const inst = (d.chars - MON.lastChars) / ((now - MON.lastTs) / 1000);
    MON.speed = MON.speed ? MON.speed * 0.6 + inst * 0.4 : inst;
  }
  MON.lastChars = d.chars; MON.lastTs = now;
  $('mon_sp').textContent = run ? Math.round(MON.speed) : '-';
  const full = MON.text;
  $('mon_tk').textContent = (full.match(/"key"\s*:/g) || []).length;

  const st = d.stages, endTs = j.finished_at || d.now;
  let h = st.map((s, i) => {
    const next = st[i + 1] ? st[i + 1].ts : endTs, last = i === st.length - 1;
    const cls = last ? (run ? 'cur' : failed ? 'err' : 'done') : 'done';
    return `<li class="${cls}"><span>${esc(s.stage)}${last && failed ? '（出错）' : ''}</span><time>${fmtDur(next - s.ts)}</time></li>`;
  }).join('');
  if (!st.length) h = run ? '<li class="cur"><span>排队中</span><time></time></li>' : '';
  $('mon_stages').innerHTML = h;

  const note = $('mon_note');
  if (failed) { note.textContent = '失败原因：' + ((j.result || {}).error || '未知'); note.className = 'monnote bad'; }
  else if (run && d.stage === '等待模型响应') {
    const wait = d.now - (st.length ? st[st.length - 1].ts : start);
    note.textContent = wait > 20 ? `已等待 ${Math.round(wait)} 秒还没收到内容：模型可能在先思考，或模型服务较慢。` : '';
    note.className = 'monnote sub';
  } else if (!run && j.state === 'done') { const r = j.result || {}; note.textContent = j.kind === 'dispatch' ? (r.note || r.summary || (typeof r.moved === 'number' ? `已调整 ${r.moved} 个任务` : 'AI 调度完成')) : `已生成 ${r.tasks != null ? r.tasks : 0} 个任务`; note.className = 'monnote sub'; }
  else { note.textContent = ''; note.className = 'monnote sub'; }

  const out = $('mon_out');
  if (full) {
    out.textContent = full;
    if ($('mon_follow').checked) out.scrollTop = out.scrollHeight;
  } else if (!run && failed) out.textContent = '（模型没有返回任何内容）';
}

/* 监看一个后台任务直到结束，返回最终 job，可替代 waitJob。
   被新的监看取代时：清掉旧定时器，并让旧 Promise 以 null 结束(调用方会退回 waitJob)，绝不悬挂。
   offset 一律用服务器返回的 next(Unicode 码点数)，不能用 JS 的 d.text.length(UTF-16 单元)。 */
function watchJob(jid) {
  if (MON.timer) clearTimeout(MON.timer);
  if (MON.resolve) { const old = MON.resolve; MON.resolve = null; old(null); }
  const mine = {id: jid, off: 0, text: '', timer: null, resolve: null, t0: Date.now(), lastChars: 0, lastTs: 0, speed: 0, fails: 0};
  MON = mine;
  $('mon_out').textContent = '等待模型输出…';
  return new Promise(resolve => {
    mine.resolve = resolve;
    const done = v => { if (mine.timer) { clearTimeout(mine.timer); mine.timer = null; } if (mine.resolve) { mine.resolve = null; resolve(v); } };
    const poll = async () => {
      mine.timer = null;
      if (MON !== mine) return done(null);   // 被新的监看取代
      let d;
      try { d = await api(`/api/jobs/${jid}/stream?offset=${mine.off}`); }
      catch (e) {
        if (MON !== mine) return done(null);
        if (e && e.status === 401) return done(null);
        if (++mine.fails >= 20) return done(null);          // 连续失败太久，交给调用方的 waitJob 兜底
        mine.timer = setTimeout(poll, 3000); return;
      }
      if (MON !== mine) return done(null);
      mine.fails = 0;
      if (!d.ok) return done(null);
      if (d.chars < mine.off) { mine.off = 0; mine.text = ''; }      // 服务端文本变短(被重置)，重新取
      else {
        mine.text += d.text;
        mine.off = typeof d.next === 'number' ? d.next : d.offset + [...d.text].length;   // 兜底也按码点数算
      }
      renderMonitor(d);
      if (d.job.state === 'running') mine.timer = setTimeout(poll, 1000);
      else done(d.job);
    };
    poll();
  });
}
;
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
;
/* 团队对话 / 本地动态 / 代码查看。依赖 app.js 的 $ api esc toast TOKEN ME O。
   所有用户内容走 esc() 或 textContent，不直接拼进 HTML。 */
const CH = {chatLast: 0, logLast: 0, logMember: 0, logGen: 0, tab: 'chat', unread: 0, timer: null, tree: null, rev: -1, sel: '', started: false,
  list: [], more: false, capped: false, loadingOlder: false, open: new Set(), polling: false, sending: false};
const INITIAL = 50, CHAT_CAP = 400, LOG_CAP = 300, GROUP_GAP = 180;   // 首屏条数 / 对话 DOM 上限 / 动态 DOM 上限 / 同人合并间隔(秒)
const EMPTY_CHAT = '<div class="empty">选择团队发消息，或选择云端 AI、成员的 Agent 提问。提问和回复会显示在团队对话里。</div>';
const mcolor = id => { const i = O ? O.members.findIndex(m => m.id === id) : -1; return i < 0 ? '#8893a7' : `var(--m${i % 4})`; };
const hhmm = ts => new Date(ts * 1000).toTimeString().slice(0, 5);
const nearBottom = el => el.scrollHeight - el.scrollTop - el.clientHeight < 60;
const dayKey = ts => { const d = new Date(ts * 1000); return d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate(); };
function dayLabel(ts) {
  const k = dayKey(ts), now = Date.now() / 1000;
  if (k === dayKey(now)) return '今天';
  if (k === dayKey(now - 86400)) return '昨天';
  const d = new Date(ts * 1000); return `${d.getMonth() + 1}月${d.getDate()}日`;
}

/* Markdown 渲染在 chat-markdown.js（与本地 Studio 共用）：先整体转义，再只生成固定标签 */
const mdMembers = () => O ? O.members.map(m => m.name) : [];
const isLong = t => t.length > 320 || (t.match(/\n/g) || []).length >= 8;

/* ---------- 对话：同一人 3 分钟内连续发言合并成一块 ---------- */
const asAgent = m => m.kind === 'agent' || !!m.as_agent;
const senderKey = m => m.kind === 'ai' ? 'ai' : asAgent(m) ? 'agent' + m.member_id : 'u' + m.member_id;
function dayEl(ts) { const d = document.createElement('div'); d.className = 'day'; d.innerHTML = `<span>${esc(dayLabel(ts))}</span>`; return d; }
function groupEl(m) {
  const ai = m.kind === 'ai', agent = asAgent(m), mine = !ai && !agent && ME && m.member_id === ME.id;
  const name = ai ? '云端AI' : agent ? `${m.member || '成员'} 的 Agent` : (m.member || '系统');
  const av = ai ? '<div class="av ai">AI</div>' : agent ? `<div class="av ai agent" style="--c:${mcolor(m.member_id)}">${esc((m.member || 'A').slice(0, 1))}</div>` : `<div class="av" style="--c:${mcolor(m.member_id)}">${esc(name.slice(0, 1))}</div>`;
  const g = document.createElement('div');
  g.className = 'cg ' + (ai || agent ? 'ai' : mine ? 'me' : 'other');
  g.innerHTML = `${av}<div class="cgb"><div class="mh"><b>${esc(name)}</b>${mine ? '<span class="you">我</span>' : ''}<time>${hhmm(m.ts)}</time></div></div>`;
  return g;
}
/* 问题卡片与进度行由 issue-views.js 渲染（与本地 Studio 共用）；普通消息的「⋯」菜单可转为问题或需验收的任务（点击、触屏、键盘均可达） */
const ISSUE_KINDS = ['issue', 'issue_ev'];
function lineEl(m) {
  if (ISSUE_KINDS.includes(m.kind) && typeof issueViews !== 'undefined') {
    const d = document.createElement('div'); d.className = 'ml ' + m.kind; d.dataset.id = m.id; d.title = hhmm(m.ts);
    d.innerHTML = m.kind === 'issue' ? issueViews.card(m.issue) : issueViews.evLine(m);
    if (m.kind === 'issue') issueViews.paintImages(d);
    return d;
  }
  const long = isLong(m.text || ''), open = CH.open.has(m.id);
  const meta = (m.kind === 'ask' ? '<span class="asktag">提问云端AI</span>' : m.kind === 'ask_agent' ? `<span class="asktag">问 ${esc(m.target_name || '成员')} 的 Agent</span>` : '') + (m.task ? `<span class="tk">${esc(m.task)}</span>` : '');
  const toIssue = `<details class="msg-menu"><summary aria-label="消息操作" title="消息操作">⋯</summary><div class="msg-menu-items">
    <button type="button" class="ix-from" data-ix="from-msg" data-id="${m.id}" title="指定接收方，对方回复并由你确认后关闭">创建需回复的问题</button>
    <button type="button" data-msg-task="${m.id}" title="指定负责人和验收条件，提交成果后审核">创建需验收的任务</button></div></details>`;
  const d = document.createElement('div');
  d.className = 'ml ' + m.kind + (long ? ' long' + (open ? ' open' : '') : '');
  d.dataset.id = m.id; d.title = hhmm(m.ts);
  d.innerHTML = (meta ? `<div class="mmeta">${meta}</div>` : '') + `<div class="mt">${chatMarkdown(m.text || '', {members: mdMembers()})}</div>` +
    (long ? `<button type="button" class="tgl" aria-expanded="${open}">${open ? '收起' : '展开'}</button>` : '') + toIssue;
  return d;
}
/* st = {prev: 上一条消息, group: 上一个分组元素}；container 可以是 #msgs 或 DocumentFragment */
function addMsg(container, st, m) {
  if (!st.prev || dayKey(st.prev.ts) !== dayKey(m.ts)) { container.appendChild(dayEl(m.ts)); st.group = null; }
  if (!(st.group && st.prev && senderKey(st.prev) === senderKey(m) && m.ts - st.prev.ts <= GROUP_GAP)) {
    st.group = groupEl(m); container.appendChild(st.group);
  }
  st.group.lastElementChild.appendChild(lineEl(m));
  st.prev = m;
}
function topEls() {     // 消息区顶部：加载更早 + 截断说明
  const f = document.createDocumentFragment();
  if (CH.more) { const b = document.createElement('button'); b.type = 'button'; b.className = 'morebtn'; b.textContent = '加载更早消息'; f.appendChild(b); }
  if (CH.capped) { const n = document.createElement('div'); n.className = 'capnote'; n.textContent = `为保持页面流畅，只保留最近 ${CHAT_CAP} 条；更早的可点上方“加载更早消息”继续查看。`; f.appendChild(n); }
  return f;
}
/* 整体重绘(首屏/加载更早/超过上限裁剪)。stick=true 贴底；否则保持距底部的距离不变，视觉上不跳 */
function renderAll(stick) {
  const box = $('msgs'), think = box.querySelector('.think'), fromBottom = box.scrollHeight - box.scrollTop;
  const frag = document.createDocumentFragment(), st = {prev: null, group: null};
  frag.appendChild(topEls());
  if (!CH.list.length) { box.innerHTML = EMPTY_CHAT; return; }
  CH.list.forEach(m => addMsg(frag, st, m));
  if (think) frag.appendChild(think);
  box.replaceChildren(frag);
  box.scrollTop = stick ? box.scrollHeight : box.scrollHeight - fromBottom;
  if(stick) requestAnimationFrame(()=>{if(CH.tab==='chat')box.scrollTop=box.scrollHeight;});
}
/* 轮询追加：接在最后一个分组后面，能合并就合并 */
function appendMsgs(rows) {
  const box = $('msgs'), stick = nearBottom(box);
  if (!CH.list.length || box.querySelector('.empty')) { CH.list = CH.list.concat(rows); renderAll(true); return; }
  box.querySelector('.think')?.remove();
  const st = {prev: CH.list[CH.list.length - 1], group: box.lastElementChild && box.lastElementChild.classList.contains('cg') ? box.lastElementChild : null};
  rows.forEach(m => addMsg(box, st, m));
  CH.list = CH.list.concat(rows);
  if (stick && CH.list.length > CHAT_CAP) { CH.list = CH.list.slice(-CHAT_CAP); CH.more = true; CH.capped = true; renderAll(true); return; }
  if (stick) box.scrollTop = box.scrollHeight;
}

function badge(n) {
  const t = document.querySelector?.('[data-tab="chat"]'); if (!t) return; t.querySelector('.bd')?.remove();
  if (n > 0) t.insertAdjacentHTML('beforeend', `<span class="bd">${n > 99 ? '99+' : n}</span>`);
}
function setThinking(on) {
  const box = $('msgs'), has = box.querySelector('.think');
  if (on && !has) { const stick = nearBottom(box); box.insertAdjacentHTML('beforeend', '<div class="think" aria-label="云端AI正在回复"><i></i><i></i><i></i></div>'); if (stick) box.scrollTop = box.scrollHeight; }
  else if (!on && has) has.remove();
}

/* 首次进入：先取最新一批(服务端最多 80 条)，只显示最近 50 条；更早的走 before 接口 */
async function pollChat(first) {
  const r = await api('/api/chat?since=' + (first ? 0 : CH.chatLast));
  if (!r.ok) return false;
  let rows = r.messages || [];
  if (first) {
    CH.list = []; CH.more = false; CH.capped = false; CH.open.clear();
    CH.more = rows.length >= INITIAL;          // 满一屏就假定还有更早的，点按钮后由服务端 more:false 纠正
    if (rows.length > INITIAL) rows = rows.slice(-INITIAL);
    CH.list = rows; CH.chatLast = rows.length ? rows[rows.length - 1].id : 0;
    renderAll(true);
  } else {
    // Sending and the timer can request the same cursor concurrently.
    rows = rows.filter(m => m.id > CH.chatLast);
    if (rows.length) {
      CH.chatLast = rows[rows.length - 1].id;
      appendMsgs(rows);
      if (CH.tab !== 'chat') { CH.unread += rows.filter(m => m.member_id !== (ME && ME.id)).length; badge(CH.unread); }
    }
  }
  setThinking(!!r.thinking);
  return true;
}
async function loadOlder(btn) {
  if (CH.loadingOlder || !CH.list.length) return;
  CH.loadingOlder = true; if (btn) { btn.disabled = true; btn.textContent = '加载中…'; }
  try {
    const r = await api('/api/chat?before=' + CH.list[0].id);
    if (!r.ok) return toast(r.error || '加载失败', 'bad');
    const rows = r.messages || [];
    CH.list = rows.concat(CH.list); CH.more = !!r.more && rows.length > 0;
    renderAll(false);          // 保持距底部距离不变 => 当前看的内容不动
  } catch (e) { toast('加载更早消息失败，请稍后再试', 'bad'); }
  finally { CH.loadingOlder = false; if (btn && btn.isConnected) { btn.disabled = false; btn.textContent = '加载更早消息'; } }
}
$('msgs').addEventListener('click', e => {
  const more = e.target.closest('.morebtn'); if (more) return loadOlder(more);
  const tg = e.target.closest('.tgl'); if (!tg) return;
  const ml = tg.closest('.ml'), box = $('msgs'), stick = nearBottom(box);
  const open = ml.classList.toggle('open'); tg.textContent = open ? '收起' : '展开'; tg.setAttribute('aria-expanded', open);
  open ? CH.open.add(+ml.dataset.id) : CH.open.delete(+ml.dataset.id);
  if (stick && open) box.scrollTop = box.scrollHeight;
});

/* ---------- 本地动态：单行紧凑 ---------- */
function drawFilters() {
  if (!O) return;
  const sig = O.members.map(m => m.id + m.name).join();
  if ($('logfilter').dataset.sig === sig) return;
  $('logfilter').dataset.sig = sig;
  $('logfilter').innerHTML = `<button class="chip ${CH.logMember ? '' : 'on'}" data-m="0">全部</button>` +
    O.members.map(m => `<button class="chip ${CH.logMember === m.id ? 'on' : ''}" data-m="${m.id}">${esc(m.name)}</button>`).join('');
  $('logfilter').querySelectorAll('.chip').forEach(b => b.onclick = () => {
    CH.logMember = +b.dataset.m; CH.logLast = 0; CH.logGen++; $('logfilter').dataset.sig = ''; $('logs').innerHTML = ''; drawFilters(); pollLogs();
  });
}
function logRow(m) {
  const tk = m.task ? `<span class="tk">${esc(m.task)}</span>` : '';
  return `<div class="lr" data-id="${m.id}"><time>${hhmm(m.ts)}</time><span class="chipm" style="--c:${mcolor(m.member_id)}">${esc(m.member || '系统')}</span>` +
    `<span class="lt2">${esc(m.text)}</span>${tk}</div>`;
}
async function pollLogs() {
  drawFilters();
  const gen = CH.logGen;
  const r = await api(`/api/logs?since=${CH.logLast}&member=${CH.logMember}`);
  if (!r.ok || gen !== CH.logGen) return;       // 期间切换了筛选，丢弃旧结果
  const box = $('logs');
  if (!CH.logLast && !r.messages.length) { box.innerHTML = '<div class="empty">队员的本地 AI 每开始一个新步骤，会在这里写一行。让它按 AGENTS.md 工作即可。</div>'; return; }
  if (!r.messages.length) return;
  const stick = nearBottom(box);
  if (box.querySelector('.empty')) box.innerHTML = '';
  box.insertAdjacentHTML('beforeend', r.messages.map(logRow).join(''));
  for (let n = box.children.length - LOG_CAP; n > 0; n--) box.firstElementChild.remove();   // 只保留最近 LOG_CAP 行
  CH.logLast = r.messages[r.messages.length - 1].id;
  if (stick) box.scrollTop = box.scrollHeight;
}
$('logs').addEventListener('click', e => { const r = e.target.closest('.lr'); if (r) r.classList.toggle('open'); });

/* ---------- 代码查看 ---------- */
function codeOpen() {
  const app = $('app');
  if (app?.hidden) return false;
  return !!document.getElementById?.('manage-code')?.open || CH.tab === 'code' || app?.dataset?.area === 'code';
}
async function loadTree() {
  const r = await api('/api/repo/tree');
  if (!r.ok || r.rev === CH.rev) return;
  CH.rev = r.rev;
  if (!r.files.length) {
    CH.sel = '';
    $('ftree').innerHTML = '<div class="empty">仓库还是空的。队员用 teamctl push 提交后，文件会出现在这里。</div>';
    if ($('vhead')) $('vhead').textContent = '选择左侧文件查看内容';
    if ($('vbody')) $('vbody').innerHTML = '';
    return;
  }
  const dirs = {};
  r.files.forEach(f => { const i = f.path.lastIndexOf('/'); const d = i < 0 ? '' : f.path.slice(0, i); (dirs[d] = dirs[d] || []).push(f); });
  $('ftree').innerHTML = Object.keys(dirs).sort().map(d =>
    (d ? `<div class="dir">${esc(d)}/</div>` : '') + dirs[d].map(f =>
      `<button data-p="${esc(f.path)}" title="${esc(f.path)}" class="${f.path === CH.sel ? 'on' : ''}">${esc(f.path.split('/').pop())}</button>`).join('')).join('');
  $('ftree').querySelectorAll('button').forEach(b => b.onclick = () => openFile(b.dataset.p));
  if (CH.sel) {
    if (r.files.some(f => f.path === CH.sel)) openFile(CH.sel, true);
    else {
      CH.sel = '';
      $('vhead').textContent = '当前文件已在新版本中被删除';
      $('vbody').innerHTML = '<div class="empty">该文件在最新提交中已移除，请从左侧选择其他文件。</div>';
    }
  }
}
async function openFile(path, quiet) {
  CH.sel = path;
  $('ftree').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.p === path));
  const r = await api('/api/repo/file?path=' + encodeURIComponent(path));
  if (CH.sel!==path) return;
  if (!r.ok) {
    if (quiet) {
      CH.sel = '';
      $('vhead').textContent = '文件暂不可用或已被删除';
      $('vbody').innerHTML = `<div class="empty">${esc(r.error || '文件已移除，请从左侧重新选择')}</div>`;
    } else toast(r.error || '读取失败', 'bad');
    return;
  }
  const bytes = Uint8Array.from(atob(r.file.content_b64), c => c.charCodeAt(0));
  const binary = bytes.slice(0, 4000).includes(0);
  const keep = $('vbody').scrollTop;
  $('vhead').textContent = `${path}　r${r.file.rev}　${bytes.length} 字节`;
  const content = binary ? '（二进制文件，不在网页中显示）' : new TextDecoder('utf-8', {fatal: false}).decode(bytes.slice(0, 200000)) + (bytes.length > 200000 ? '\n…（已截断，完整内容请下载代码）' : '');
  $('vbody').innerHTML=renderSource(binary?'':path,content);
  if (quiet) $('vbody').scrollTop = keep; else $('vbody').scrollTop = 0;
}

/* ---------- 轮询与发送 ---------- */
const chatDraftKey = () => {
  const scope = workspaceDraftScope();
  return scope ? scope + 'chat/' + encodeURIComponent(PROJECT_ID) : '';
};
let loadedChatDraft = null;
function saveChatDraft() {
  const key = chatDraftKey();
  if (!key || key !== loadedChatDraft) return;
  const text = $('chatin').value, to = $('askwho').value;
  writeWorkspaceDraft(key, text || to ? {text, to} : null);
}
/* 轮询出错(掉线、网关 5xx)一律静默，下一轮重试；不会跳到登录页(只有 api() 里真正的 401 才会) */
async function poll() {
  if (!TOKEN || !ME || document.hidden || CH.polling) return;
  CH.polling = true;
  try {
    if (!CH.started) { CH.started = await pollChat(true); } else await pollChat(false);
    if (document.querySelector?.('.work-activity[open]')) await pollLogs();
    if (codeOpen()) await loadTree();
  } catch (e) { /* 静默 */ }
  finally { CH.polling = false; }
}

async function send() {
  const el = $('chatin'), raw = el.value, text = raw.trim();
  if (!text || CH.sending) return;
  if (text.length > 4000) return toast(`消息过长（${text.length} / 4000 字），请精简后再发送`, 'bad');
  if(rdActive&&!confirm("确认发送到团队对话？所有成员可见，向 AI 或 Agent 提问会消耗模型额度。"))return;
  CH.sending = true;
  const button = $('chatsend'); button.disabled = true;
  try {
    const who = $('askwho').value, key = chatDraftKey();
    const r = await api('/api/chat', who && who !== 'cloud' ? {text, ask_agent: Number(who)} : {text, ask_ai: who === 'cloud'});
    if (!r.ok) return toast(r.error || '发送失败', 'bad');
    if (key === chatDraftKey()) {
      if (el.value === raw || el.value.trim() === text) {
        el.value = '';
        if ($('askwho').value === who) { $('askwho').value = ''; askLabel(); }
      } else if (el.value.startsWith(raw) && el.value !== raw) {
        el.value = el.value.slice(raw.length).replace(/^\s+/, '');
      }
      saveChatDraft();
    }
    try { await pollChat(false); } catch (e) { /* 发送已成功，稍后轮询会补上 */ }
    $('msgs').scrollTop = $('msgs').scrollHeight;
  } catch (e) { toast('发送失败，网络不稳定，请重试（内容还在输入框里）', 'bad'); }
  finally { CH.sending = false; button.disabled = false; el.focus(); }
}
$('chatsend').onclick = send;
/* 发送按钮与 Enter 使用同一对象选择器。 */
function askTargets() {
  const sel = $('askwho'); if (!sel || !O) return;
  const sig = O.members.map(m => m.id + m.name).join('|'); if (sel.dataset.sig === sig) return;
  const cur = sel.value; sel.dataset.sig = sig;
  sel.innerHTML = '<option value="">团队</option><option value="cloud">云端 AI</option>' + O.members.map(m => `<option value="${m.id}">${esc(m.name)} 的 Agent</option>`).join('');
  sel.value = [...sel.options].some(o => o.value === cur) ? cur : '';
  askLabel();
}
function askLabel() {
  const who = $('askwho').value;
  $('chatsend').textContent = who === 'cloud' ? '问云端 AI' : who ? '问 Agent' : '发给团队';
}
if ($('askwho')) $('askwho').onchange = () => { askLabel(); saveChatDraft(); };
$('chatin').addEventListener('input', saveChatDraft);
$('chatin').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); return send(); } };

/* 登录成功后 app.js 才有 ME，这里等一下再启动；换账号时重置 */
let _lastMe = null;
function chatTick() {
  const identity=TOKEN+'|'+(typeof PROJECT_ID==='undefined'?'default':PROJECT_ID)+'|'+ME?.id;
  if (ME && identity !== _lastMe) {
    _lastMe = identity;
    Object.assign(CH, {chatLast: 0, logLast: 0, logGen: CH.logGen + 1, started: false, rev: -1, list: [], more: false, capped: false});
    $('msgs').innerHTML = EMPTY_CHAT; $('logs').innerHTML = '';
    if (typeof issueViews !== 'undefined') issueViews.reset();
  }
  askTargets();
  const draftKey = chatDraftKey();
  if (draftKey !== loadedChatDraft) {
    loadedChatDraft = draftKey;
    const draft = readWorkspaceDraft(draftKey), select = $('askwho');
    $('chatin').value = draft?.text || '';
    select.value = [...select.options].some(option => option.value === draft?.to) ? draft.to : '';
    askLabel();
  }
  poll();
}
setInterval(() => { if (!document.hidden) chatTick(); }, 5000);

/* 消息菜单：转为需验收的任务时保留原消息作为来源；点击菜单外部收起 */
document.addEventListener('click', e => {
  const b = e.target.closest('[data-msg-task]');
  document.querySelectorAll('.msg-menu[open]').forEach(d => { if (!d.contains(e.target) || b) d.open = false; });
  if (!b) return;
  const m = CH.list.find(x => x.id === Number(b.dataset.msgTask));
  if (!m) return;
  const who = m.kind === 'ai' ? '云端AI' : m.kind === 'agent' || m.as_agent ? `${m.member} 的 Agent` : m.member || '成员';
  const text = (m.text || '').trim();
  openHubNewTask({title: text.split('\n')[0].replace(/^[#>*\s-]+/, '').slice(0, 60), detail: text.slice(0, 4000), source: `${who} ${hhmm(m.ts)} 的消息`, quote: text.slice(0, 600)});
});
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  const open = document.querySelector('.msg-menu[open]');
  if (open) { open.open = false; open.querySelector('summary').focus(); }
});
;
/* Account sessions use an HttpOnly cookie; team and desktop access retain member tokens. */
let ACCOUNT = null, AUTH_MODE = 'signin', TEAM_STATE = null, ACCOUNT_TEAMS = [];
const teamRole = t => t.owner ? '所有者' : t.role === 'admin' ? '管理员' : '成员';
/* 第 04 段：邀请上下文双保险——URL 查询参数 ?invite= 加 sessionStorage，刷新、切换注册/登录、注册成功后都不丢 */
const INVITE_KEY = 'tm_pending_invite';
let pendingInvite = new URLSearchParams(location.hash.slice(1)).get('invite')
  || new URLSearchParams(location.search).get('invite')
  || (() => { try { return sessionStorage.getItem(INVITE_KEY) || ''; } catch (_) { return ''; } })();
function keepInvite(code) {
  pendingInvite = code || '';
  try { if (pendingInvite) sessionStorage.setItem(INVITE_KEY, pendingInvite); else sessionStorage.removeItem(INVITE_KEY); } catch (_) {}
  const q = new URLSearchParams(location.search);
  if (pendingInvite) q.set('invite', pendingInvite); else q.delete('invite');
  history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : ''));
}
if (pendingInvite) keepInvite(pendingInvite);

/* Token login and account login are independent sessions: remember how the current team was entered. */
const entryMode = () => sessionStorage.getItem(reviewSessionKey) ? 'token' : localStorage.getItem('tm_entry') === 'account' ? 'account' : 'token';
function savedTeams() {
  try { return JSON.parse(localStorage.getItem('tm_saved_teams') || '[]').filter(t => t && t.token && t.name).slice(0, 10); }
  catch (_) { return []; }
}
function rememberTeam() {
  if(rdActive||localStorage.getItem('tm_token')!==TOKEN)return;
  // Only teams entered by token are kept for token re-entry; account teams are listed by the account itself.
  if (!TOKEN || !ME || !O || entryMode() !== 'token') return;
  const items = savedTeams().filter(t => t.token !== TOKEN);
  items.unshift({token: TOKEN, name: O.project || '协作团队', member: ME.name, team_id: ME.team_id});
  localStorage.setItem('tm_saved_teams', JSON.stringify(items.slice(0, 10)));
}
function enterToken(token, mode = 'account') {
  forgetReviewTab();
  rememberTeam();
  localStorage.setItem('tm_token', token); localStorage.setItem('tm_entry', mode);
  // 没有团队时欢迎页在团队设置页里；进入团队后落到工作台，而不是新团队的「成员与邀请」
  if (location.hash.startsWith('#team-settings')) history.replaceState(null, '', location.pathname + location.search);
  location.reload(); // Discard every old team's view, polling cursor and pending request together.
}
let _meFlight = null;
async function accountApi(path, body) {
  if (path === 'me' && body === undefined) {
    if (_meFlight) return _meFlight;
    _meFlight = (async () => {
      try {
        const r = await fetch('/api/accounts/me', {method: 'GET', headers: {'Content-Type': 'application/json'}, credentials: 'same-origin'});
        const txt = await r.text();
        let j = null;
        try { j = txt ? JSON.parse(txt) : null; } catch (_) {}
        if (!r.ok || !j?.ok) throw Object.assign(new Error(j?.error || '账号服务暂时不可用，请稍后重试'), {needCaptcha: !!j?.need_captcha || j?.reason_code === 'captcha_required'});
        return j;
      } finally { _meFlight = null; }
    })();
    return _meFlight;
  }
  const r = await fetch('/api/accounts/' + path, {method: body === undefined ? 'GET' : 'POST',
    headers: {'Content-Type': 'application/json'}, credentials: 'same-origin',
    body: body === undefined ? undefined : JSON.stringify(body)});
  const txt = await r.text();
  let j = null;
  try { j = txt ? JSON.parse(txt) : null; } catch (_) {}
  if (!r.ok || !j?.ok) throw Object.assign(new Error(j?.error || '账号服务暂时不可用，请稍后重试'), {needCaptcha: !!j?.need_captcha || j?.reason_code === 'captcha_required'});
  return j;
}
async function teamApi(path, body) {
  const j = await api('/api/team' + path, body);
  if (!j.ok) throw new Error(j.error || '操作失败');
  return j;
}
async function switchTeam(id) {
  if (!id || (id === ME?.team_id && entryMode() === 'account')) return;
  enterToken((await accountApi('enter', {team_id: id})).token);
}
function renderTeamSwitcher() {
  const select = $('team-picker');
  if (!select) return;
  const current = entryMode() === 'account' && ACCOUNT_TEAMS.some(t => t.id === ME?.team_id);
  select.parentElement.hidden = !current;
  const name = select.closest('.project-bar').querySelector(':scope > b');
  name.hidden = current;
  if (!current) return;
  select.replaceChildren(...ACCOUNT_TEAMS.map(t => new Option(t.name + ' · ' + teamRole(t), t.id, false, t.id === ME.team_id)));
  select.onchange = () => withBtn(select, async () => {
    const id = select.value;
    try { await switchTeam(id); } catch (e) { select.value = ME.team_id; toast(e.message, 'bad'); }
  });
}
async function loadTeamChoices() {
  ACCOUNT_TEAMS = (await accountApi('teams')).teams;
  renderTeamSwitcher();
}
function authMode(mode) {
  AUTH_MODE = mode;
  document.querySelectorAll('[data-auth]').forEach(b => b.classList.toggle('on', b.dataset.auth === mode));
  $('accountForm').hidden = mode === 'token'; $('tokenForm').hidden = mode !== 'token';
  $('registerName').hidden = mode !== 'signup'; $('accountName').required = mode === 'signup';
  $('registerAgree').hidden = mode !== 'signup'; $('accountAgree').required = mode === 'signup';
  $('accountPass').minLength = mode === 'signup' ? 10 : 1;
  $('accountPass').autocomplete = mode === 'signup' ? 'new-password' : 'current-password';
  $('accountPass').placeholder = mode === 'signup' ? '至少 10 位' : '';
  $('accountSubmit').textContent = mode === 'signup' ? '注册账号' : '登录';
  const userLabel = document.querySelector('label[for="accountUser"]');
  if (userLabel) userLabel.textContent = mode === 'signup' ? '用户名' : '账号或邮箱';
  $('accountUser').placeholder = mode === 'signup' ? '3 位以上字母、数字或下划线' : '账号或绑定的邮箱';
  $('registerEmail').hidden = mode !== 'signup' || EMAIL_VERIFY_ENABLED === false; $('forgotForm').hidden = true; $('forgotOpen').hidden = mode !== 'signin';
  const regEmail = $('registerEmail');
  if (regEmail && captchaHost().parentElement !== $('accountForm')) regEmail.before(captchaHost());
  $('captchaBox').hidden = mode !== 'signup' && !NEED_CAPTCHA; if (!$('captchaBox').hidden) loadCaptcha();
  const sso = $('ssoLogin'); if (sso) sso.dataset.mode = mode, sso.hidden = mode !== 'token' || !sso.childElementCount;
  $('loginerr').textContent = '';
}
document.querySelectorAll('[data-auth]').forEach(b => b.onclick = () => {
  if (AUTH_MODE === b.dataset.auth && $('forgotForm').hidden) return;
  authMode(b.dataset.auth);
  siteViews.show(b.dataset.auth);
});
if ($('toggleAccountPass')) {
  $('toggleAccountPass').onclick = () => {
    const inp = $('accountPass'), show = inp.type === 'password';
    inp.type = show ? 'text' : 'password';
    $('toggleAccountPass').textContent = show ? '隐藏' : '显示';
    $('toggleAccountPass').setAttribute('aria-pressed', String(show));
    $('toggleAccountPass').setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
  };
}
$('accountForm').onsubmit = e => {
  e.preventDefault();
  const user = $('accountUser').value.trim(), pass = $('accountPass').value;
  if (!user) { $('loginerr').className = 'bad'; $('loginerr').textContent = AUTH_MODE === 'signup' ? '请填写用户名' : '请填写账号或邮箱'; $('accountUser').focus(); return; }
  if (AUTH_MODE === 'signup' && !/^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,39}$/.test(user)) { $('loginerr').className = 'bad'; $('loginerr').textContent = '用户名须为 3–40 位字母、数字、点、下划线或连字符，且以字母或数字开头'; $('accountUser').focus(); return; }
  if (AUTH_MODE === 'signup' && EMAIL_VERIFY_ENABLED !== false) {
    if (!$('accountEmail').value.trim()) { $('loginerr').className = 'bad'; $('loginerr').textContent = '请填写邮箱地址'; $('accountEmail').focus(); return; }
    if (!/^\d{6}$/.test($('accountEmailCode').value.trim())) { $('loginerr').className = 'bad'; $('loginerr').textContent = '请填写邮箱收到的 6 位数字验证码'; $('accountEmailCode').focus(); return; }
  }
  if (!pass) { $('loginerr').className = 'bad'; $('loginerr').textContent = '请填写密码'; $('accountPass').focus(); return; }
  if (AUTH_MODE === 'signup' && pass.length < 10) { $('loginerr').className = 'bad'; $('loginerr').textContent = '密码长度至少为 10 位'; $('accountPass').focus(); return; }
  if (AUTH_MODE === 'signup' && !$('accountName').value.trim()) { $('loginerr').className = 'bad'; $('loginerr').textContent = '请填写昵称'; $('accountName').focus(); return; }
  withBtn($('accountSubmit'), async () => {
    try {
      if (AUTH_MODE === 'signup' && !$('accountAgree').checked) throw new Error('请先阅读并勾选同意《用户协议》和《隐私政策》');
      const r = await accountApi(AUTH_MODE === 'signup' ? 'register' : 'login', {
        username: $('accountUser').value, password: $('accountPass').value, name: $('accountName').value,
        ...securityFields(),
        ...(AUTH_MODE === 'signup' ? {agree: true} : {})});
      ACCOUNT = r.account; checkLegal(r.legal); $('accountPass').value = ''; $('loginerr').textContent = '';
      if (AUTH_MODE === 'signup') localStorage.setItem('tm_welcome_new', '1');
      // Signing in to an account leaves any token session; the account then lists only its own teams.
      if (TOKEN && entryMode() === 'token') { forgetCurrent(TOKEN); TOKEN=''; location.reload(); return; }
      if (TOKEN) await boot();
      await openTeams();
    } catch (err) { $('loginerr').className = 'bad'; $('loginerr').textContent = err.message; if (err.needCaptcha) { NEED_CAPTCHA = true; $('captchaBox').hidden = false; } if (!$('captchaBox').hidden) loadCaptcha(); }
  });
};
function teamError(err) { $('teamError').textContent = err.message || String(err); }
/* 第 14 段：老用户未绑邮箱时提示补绑，不强制；「以后再说」7 天内不再提示 */
function emailNudge(verified) {
  if (verified || Date.now() < +(localStorage.getItem('tm_email_nudge') || 0)) return;
  if (document.getElementById('emailNudge')) return;
  const bar = document.createElement('div');
  bar.id = 'emailNudge'; bar.className = 'notice'; bar.setAttribute('role', 'status');
  bar.innerHTML = '<span>你的账号还没有绑定邮箱，忘记密码时将无法找回。</span> <button class="btn ghost" type="button" data-n="bind">去绑定邮箱</button> <button class="btn ghost" type="button" data-n="later">以后再说</button>';
  bar.onclick = e => {
    const n = e.target.dataset.n; if (!n) return;
    if (n === 'later') localStorage.setItem('tm_email_nudge', String(Date.now() + 7 * 86400e3));
    else { location.hash = 'team-settings/notify'; let n = 0; const go = () => { const el = document.getElementById('email-settings'); if (el) el.scrollIntoView({block: 'center'}); else if (++n < 10) setTimeout(go, 300); }; setTimeout(go, 300); }
    bar.remove();
  };
  document.body.prepend(bar);
}
async function loadAccount(initial) {
  try { const r = initial?.account ? initial : await accountApi('me'); ACCOUNT = r.account; checkLegal(r.legal); emailNudge(r.email_verified); } catch (_) { ACCOUNT = null; }
  $('accountStatus').textContent = ACCOUNT ? `${ACCOUNT.name} · ${ACCOUNT.username}` : '登录码进入';
  $('accountLogout').hidden = !ACCOUNT; $('accountOpen').hidden = !!ACCOUNT;
  if (typeof syncUserMenu === 'function') syncUserMenu();
  $('manageAccount').hidden = !ACCOUNT;
  $('accountTeams').hidden = !ACCOUNT;
  ACCOUNT_TEAMS = [];
  $('linkAccount').hidden = true;
  if (!ACCOUNT) { renderTeamSwitcher(); return; }
  await loadTeamChoices();
  const teams = ACCOUNT_TEAMS;
  $('teamChoices').innerHTML = teams.map(t => {
    const current = t.id === ME?.team_id && entryMode() === 'account';
    return `<button class="team-choice" data-team="${esc(t.id)}"${current ? ' aria-current="true"' : ''}><b>${esc(t.name)}</b><span class="sub">${teamRole(t)} · ${current ? '当前团队' : '进入团队'}</span></button>`;
  }).join('') || '<p class="sub">创建一个团队，或用邀请链接加入。</p>';
  $('teamChoices').querySelectorAll('[data-team]').forEach(b => b.onclick = () => withBtn(b, async () => {
    try { await switchTeam(b.dataset.team); } catch (e) { teamError(e); }
  }));
  $('linkAccount').hidden = !TOKEN || !ME || !TEAM_STATE || TEAM_STATE.token_only || teams.some(t => t.id === TEAM_STATE.team.id);
}
let contributionsRequest = 0;
async function loadContributions() {
  if (!ME || TEAM_STATE?.me !== TEAM_STATE?.owner_id || !$('teamContributions').open) return;
  const sequence = ++contributionsRequest;
  const project = $('contributionProject'), days = $('contributionDays').value;
  const selected = project.value, status = $('contributionStatus'), rows = $('contributionRows');
  status.textContent = '正在读取统计…';
  rows.replaceChildren();
  try {
    const r = await teamApi('/contributions?' + new URLSearchParams({days, project: selected}));
    if (sequence !== contributionsRequest) return;
    project.replaceChildren(new Option('全部项目', ''), ...r.projects.map(p => new Option(p.name, p.id, false, p.id === selected)));
    rows.innerHTML = r.members.map(m => `<tr><th scope="row">${esc(m.name)} <span class="sub">${teamRole(m)}</span></th>
      <td>${m.agent_done}</td><td>${m.human_done}</td><td>${m.paper_done}</td><td>${m.pushes}</td><td>${m.active_days}</td>
      <td>${m.pending}</td><td>${m.overdue}</td>
      <td>${m.last_activity ? esc(new Date(m.last_activity * 1000).toLocaleString('zh-CN', {timeZone: 'Asia/Shanghai', hour12: false})) : '—'}</td></tr>`).join('');
    status.textContent = r.members.length ? '' : '当前没有可统计的团队成员。';
  } catch (error) {
    if (sequence === contributionsRequest) status.textContent = error.message;
  }
}
$('teamContributions').ontoggle = loadContributions;
$('contributionProject').onchange = loadContributions;
$('contributionDays').onchange = loadContributions;
$('contributionRefresh').onclick = loadContributions;
async function loadInvitations() {
  const r = await teamApi('/invitations');
  $('invitationList').innerHTML = r.invitations.map(i => {
    const active = !i.revoked && !i.used_by && i.expires > Date.now() / 1000;
    const state = i.revoked ? '已撤销' : i.used_by ? '已使用' : active ? '待加入 · ' + new Date(i.expires * 1000).toLocaleDateString() + ' 到期' : '已过期';
    return `<div class="invite-row"><span>${esc(i.label)} <small class="sub">${esc(state)}</small></span>${active ? `<button class="btn ghost" data-revoke="${i.id}">撤销</button>` : ''}</div>`;
  }).join('');
  $('invitationList').querySelectorAll('[data-revoke]').forEach(b => b.onclick = () => withBtn(b, async () => {
    try { await teamApi('/invitations/' + b.dataset.revoke + '/revoke', {}); await loadInvitations(); } catch (e) { teamError(e); }
  }));
}
async function loadCurrentTeam() {
  $('currentTeamSection').hidden = !TOKEN || !ME;
  $('teamExit').hidden = !TOKEN || !ME;
  if (!TOKEN || !ME) { TEAM_STATE = null; return; }
  const r = TEAM_STATE = await teamApi('');
  const owner = r.me === r.owner_id;
  $('currentTeamRole').textContent = teamRole({owner, role: r.admin ? 'admin' : 'member'});
  $('teamContributions').hidden = !owner;
  if (owner && $('teamContributions').open) loadContributions();
  $('teamName').value = r.team.name; $('teamTrack').value = r.team.track; $('teamBrief').value = r.team.brief;
  ['teamName', 'teamTrack', 'teamBrief'].forEach(id => $(id).readOnly = !r.admin);
  $('saveTeam').hidden = !r.admin; $('inviteSection').hidden = !r.admin || r.token_only;
  $('teamMembers').innerHTML = r.members.map(m => (r.admin && (r.me === r.owner_id || m.role !== 'admin')) || m.id === r.me ? `<form class="member-editor" data-mid="${m.id}">
    <input name="name" value="${esc(m.name)}" aria-label="成员姓名" required maxlength="40">
    <input name="skills" value="${esc(m.skills)}" aria-label="擅长知识与经验" placeholder="擅长领域知识与经验">
    <input name="ai_experience" value="${esc(m.ai_experience || '')}" aria-label="使用 AI 的经验" placeholder="使用 AI 的经验">
    <input name="ai_endpoint" value="${esc(m.ai_endpoint || '')}" list="endpoint-presets" aria-label="人机终端端口" placeholder="人机终端端口">
    <select name="role" aria-label="成员角色" ${m.id === r.me || !owner ? 'disabled' : ''}>${m.id === r.owner_id ? '<option value="admin">所有者</option>' : `<option value="member" ${m.role === 'member' ? 'selected' : ''}>成员</option><option value="admin" ${m.role === 'admin' ? 'selected' : ''}>管理员</option>`}</select>
    <button class="btn ghost" type="submit">保存</button>${m.id !== r.me && m.id !== r.owner_id && (owner || m.role !== 'admin') ? '<button class="btn ghost remove-member" type="button">移除</button>' : m.id === r.me ? '<span class="sub">我</span>' : ''}${r.admin && (owner || m.id === r.me || m.role !== 'admin') ? '<button class="btn ghost copy-member-login" type="button">复制登录链接</button>' : ''}</form>` : `<div class="invite-row"><b>${esc(m.name)}</b><span>${[m.skills, m.ai_experience ? 'AI经验: ' + m.ai_experience : '', m.ai_endpoint, teamRole({...m, owner:m.id === r.owner_id})].filter(Boolean).map(esc).join(' · ')}</span></div>`).join('');
  $('teamMembers').querySelectorAll('form').forEach(form => {
    const save = async remove => {
      try {
        const fields = {name: form.elements.name.value, skills: form.elements.skills.value,
          ai_experience: form.elements.ai_experience.value, ai_endpoint: form.elements.ai_endpoint.value};
        const result = Number(form.dataset.mid) === r.me ? await api('/api/me/profile', fields) :
          await teamApi('/members/' + form.dataset.mid, {...fields, role: remove ? 'removed' : form.elements.role.value});
        if (!result.ok) throw new Error(result.error || '保存失败');
        toast(remove ? '成员已移除，登录码已失效' : '成员已保存', 'ok'); await refresh(); await loadCurrentTeam();
      } catch (e) { teamError(e); }
    };
    form.onsubmit = e => { e.preventDefault(); withBtn(form.querySelector('[type=submit]'), () => save(false)); };
    const remove = form.querySelector('.remove-member');
    if (remove) remove.onclick = () => {
      if (confirm('移除此成员？其登录码将失效，历史记录保留。')) withBtn(remove, () => save(true));
    };
    const copy = form.querySelector('.copy-member-login');
    if (copy) copy.onclick = () => withBtn(copy, async () => {
      try {
        const result = await api('/api/admin/members/' + Number(form.dataset.mid) + '/login-code', {});
        if (!result.ok || !result.code) throw Error(result.error || '无法生成该成员的一次性登录码');
        const link = publicOrigin + '/app#code=' + encodeURIComponent(result.code);
        if (copyText(link)) toast('已复制一次性登录链接（10 分钟内有效，只能使用一次）', 'ok');
        else prompt('请手动复制登录链接', link);
      } catch (e) { teamError(e); }
    });
  });
  if (r.admin && !r.token_only) await loadInvitations();
}
async function openTeams(initial) {
  rememberTeam(); $('teamError').textContent = ''; $('newInvite').hidden = true;
  // 没有成员令牌时必须先确认账号已登录：未登录（如刚退出账号）停在登录页，绝不显示空白工作台
  if (!TOKEN) {
    try { await loadAccount(initial); } catch (_) { ACCOUNT = null; }
    if (!ACCOUNT) { $('app').classList.remove('no-team'); showLogin(); return; }
  }
  // 还没有团队（没有成员令牌）时显示欢迎页，不展示需要团队数据的空仪表盘
  $('app').classList.toggle('no-team', !TOKEN);
  if (typeof hubManage === 'function') {
    $('app').hidden = false; $('login').hidden = true;
    if (!$('manage-team').open) hubManage('team');
  }
  try {
    await loadCurrentTeam(); if (TOKEN) await loadAccount();
    if ((!TOKEN || (pendingInvite && ACCOUNT)) && typeof showWelcome === 'function') {
      if (pendingInvite && ACCOUNT && $('manage-team')?.open) hubManage('team', false);
      showWelcome();
    }
    if (typeof updateClosure === 'function') updateClosure();
    // Token-entered teams are never shown inside an account session.
    const items = ACCOUNT ? [] : savedTeams(); $('savedTeamSection').hidden = !items.length;
    $('savedTeams').innerHTML = items.map((t, i) => `<button class="team-choice" data-saved="${i}"><b>${esc(t.name)}</b><span class="sub">${esc(t.member)}${t.token === TOKEN ? ' · 当前团队' : ' · 进入团队'}</span></button>`).join('');
    $('savedTeams').querySelectorAll('[data-saved]').forEach(b => b.onclick = () => enterToken(items[+b.dataset.saved].token, 'token'));
    if (pendingInvite) { $('joinCode').value = pendingInvite; $('joinCode').focus(); }
  } catch (e) { teamError(e); }
}
document.addEventListener('click', e => { if (e.target.closest?.('#teambtn')) openTeams(); });   // #teambtn 由 workspace.js 稍后创建
$('manageAccount').onclick = () => openTeams();
$('teamClose').onclick = () => hubManage('team',false);
$('accountOpen').onclick = () => { rememberTeam(); showLogin(); hubManage('team',false); authMode('signin'); siteViews.show('signin'); };
$('teamExit').onclick = () => {
  clearWorkspaceDrafts(workspaceDraftScope());
  forgetCurrent(TOKEN); TOKEN=''; location.reload();
};
/* 退出账号：无论服务端会话是否已失效，都清掉本机的团队令牌、项目缓存与本地保存团队并回到登录页 */
async function signOut() {
  forgetReviewTab();
  let account = ME?.account_id || ACCOUNT?.id;
  if (!account) try { account = (await accountApi('me')).account.id; } catch { /* existing session ended */ }
  clearWorkspaceDrafts(account ? `${workspaceDraftPrefix}account/${account}/` : workspaceDraftScope());
  try { await accountApi('logout', {}); } catch (_) { /* 会话已失效时同样退出 */ }
  ['tm_token', 'tm_entry', 'tm_tool', 'tm_saved_teams'].forEach(k => localStorage.removeItem(k));
  Object.keys(localStorage).filter(k => k.startsWith('tm_project_')).forEach(k => localStorage.removeItem(k));
  location.replace(location.pathname);
}
$('accountLogout').onclick = signOut;
$('linkAccount').onclick = e => withBtn(e.currentTarget, async () => {
  try { await teamApi('/link-account', {}); enterToken(TOKEN); } catch (e) { teamError(e); }
});
$('createTeamForm').onsubmit = e => {
  e.preventDefault(); withBtn(e.submitter, async () => {
    try {
      const r = await accountApi('teams', {name: $('newTeamName').value, kind: defaultProjectKind()});
      if (r.model_account === 'pending') localStorage.setItem('tm_team_setup', r.team_id);
      enterToken(r.token);
    } catch (e) { teamError(e); }
  });
};
$('joinTeamForm').onsubmit = e => {
  e.preventDefault(); withBtn(e.submitter, async () => {
    try {
      let code = $('joinCode').value.trim();
      if (code.includes('?')) code = new URLSearchParams(code.split('?')[1].split('#')[0]).get('invite') || code;
      if (code.includes('#')) code = new URLSearchParams(code.split('#')[1]).get('invite') || code;
      const r = await accountApi('join', {code}); keepInvite('');
      if (r.token) enterToken(r.token);
      else if (r.team_id) enterToken((await accountApi('enter', {team_id: r.team_id})).token);
    } catch (e) { teamError(e); }
  });
};
$('teamEditForm').onsubmit = e => {
  e.preventDefault(); withBtn(e.submitter, async () => {
    try {
      await teamApi('', {name: $('teamName').value, track: $('teamTrack').value, brief: $('teamBrief').value});
      await refresh();
      await loadAccount();
      await refreshProjects();
      rememberTeam();
      toast('团队资料已保存', 'ok');
    }
    catch (e) { teamError(e); }
  });
};
$('inviteForm').onsubmit = e => {
  e.preventDefault(); withBtn(e.submitter, async () => {
    try {
      const r = await teamApi('/invitations', {label: $('inviteLabel').value});
      $('inviteUrl').value = publicOrigin + '/#invite=' + encodeURIComponent(r.code); $('newInvite').hidden = false;
      await loadInvitations();
    } catch (e) { teamError(e); }
  });
};
$('copyInvite').onclick = async () => {
  $('inviteUrl').select();
  try { await navigator.clipboard.writeText($('inviteUrl').value); toast('邀请链接已复制', 'ok'); }
  catch (_) { toast('链接已选中，按 Ctrl+C 复制'); }
};
/* 第 04 段：未登录时的邀请落地卡。邀请码已由 keepInvite 写入 URL 与 sessionStorage，刷新、切换注册/登录后重新显示 */
function showInviteLanding() {
  if (!pendingInvite) return;
  const card = document.querySelector('#login .lcard');
  if (!card) return;
  let box = document.getElementById('inviteLanding');
  if (!box) {
    box = document.createElement('div');
    box.id = 'inviteLanding'; box.className = 'invite-landing'; box.setAttribute('role', 'status');
    card.insertBefore(box, card.querySelector('.auth-tabs'));
  }
  box.innerHTML = '<p class="sub">正在读取邀请信息…</p>';
  fetch('/api/invitations/preview?' + new URLSearchParams({code: pendingInvite}), {credentials: 'same-origin'})
    .then(r => r.json()).then(p => {
      if (!p.ok) {
        box.innerHTML = `<b>邀请链接用不了</b><p>${esc(p.error || '邀请链接无效，请联系邀请你的人重新发一个链接。')}</p>${p.inviter ? `<p class="sub">邀请人：${esc(p.inviter)}</p>` : ''}`;
        return;
      }
      box.innerHTML = `<b>你被邀请加入「${esc(p.team_name || '团队')}」</b>
        <p class="sub">${p.inviter ? esc(p.inviter) + ' 邀请了你' : ''}${p.member_count ? ` · 现有 ${p.member_count} 名成员` : ''}</p>
        <div class="row"><button type="button" class="btn" data-invite-auth="signup">注册并加入</button><button type="button" class="btn ghost" data-invite-auth="signin">已有账号，登录并加入</button></div>`;
      box.querySelectorAll('[data-invite-auth]').forEach(b => b.onclick = () => {
        authMode(b.dataset.inviteAuth); siteViews.show(b.dataset.inviteAuth); $('accountUser').focus();
      });
    }).catch(() => { box.innerHTML = '<p class="sub">读取邀请信息失败，注册或登录后仍可确认加入。</p>'; });
}
const _startAccounts = () => {
  if ($('login').hasAttribute('data-early-signup') && $('login').dataset.authReady !== '1') return;
  if (pendingInvite) {
    openTeams().then(() => { if (!ACCOUNT) { hubManage('team',false); showLogin(); authMode('signup'); showInviteLanding(); } });
  } else if (!TOKEN) {
    /* 第 09 段：官网「免费创建团队」带 ?signup=1，未登录时直接打开注册页 */
    const q = new URLSearchParams(location.search);
    if (q.get('signup') === '1' && !['review','member'].includes(q.get('entry'))) {
      q.delete('signup');
      history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : '') + location.hash);
      showLogin();authMode('signup');siteViews.show('signup');
      accountApi('me').then(r => {
        if(!TOKEN&&!ACCOUNT&&AUTH_MODE==='signup'&&!$('accountUser').value&&!$('accountPass').value){
          return openTeams(r);
        }
      }).catch(()=>{});
      return;
    }
    accountApi('me').then(r => { if(!TOKEN && !ACCOUNT && AUTH_MODE==='signin') return openTeams(r); }).catch(() => {});
  }
};
// Deferred core may run at readyState=interactive before the welcome UI exists.
if (document.readyState === 'complete') queueMicrotask(_startAccounts);
else document.addEventListener('DOMContentLoaded', _startAccounts, {once:true});

/* 第 14 段：图形验证码、注册邮箱验证码、忘记密码 */
let NEED_CAPTCHA = false, CAPTCHA_ID = '', EMAIL_VERIFY_ENABLED = true;
async function loadCaptcha() {
  try {
    const r = await accountApi('captcha');
    CAPTCHA_ID = r.id; $('captchaImg').innerHTML = r.svg; $('captchaInput').value = '';
    if (typeof r.email_verify_policy === 'boolean') {
      EMAIL_VERIFY_ENABLED = r.email_verify_policy;
      if (AUTH_MODE === 'signup') $('registerEmail').hidden = !EMAIL_VERIFY_ENABLED;
    }
  } catch (_) {}
}
function securityFields() {
  const f = {captcha_id: CAPTCHA_ID, captcha: $('captchaInput').value};
  if (AUTH_MODE === 'signup') Object.assign(f, {email: $('accountEmail').value, email_code: $('accountEmailCode').value});
  return f;
}
function captchaHost() { return $('captchaBox'); }
$('captchaImg').onclick = loadCaptcha;
function startCodeCooldown(btn, sec = 60) {
  if (!btn) return;
  const orig = btn.dataset.origLabel || btn.textContent;
  btn.dataset.origLabel = orig;
  btn.dataset.cooldown = '1';
  let left = sec;
  btn.disabled = true;
  btn.textContent = `${left}s 后重试`;
  const t = setInterval(() => {
    left -= 1;
    if (left <= 0) { clearInterval(t); delete btn.dataset.cooldown; btn.disabled = false; btn.textContent = orig; }
    else btn.textContent = `${left}s 后重试`;
  }, 1000);
}
$('sendEmailCode').onclick = () => withBtn($('sendEmailCode'), async () => {
  const email = $('accountEmail').value.trim(), cap = $('captchaInput').value.trim();
  if (!email) { $('loginerr').className = 'bad'; $('loginerr').textContent = '请先填写邮箱地址'; $('accountEmail').focus(); return; }
  if (!cap) { $('loginerr').className = 'bad'; $('loginerr').textContent = '请先输入图形验证码'; $('captchaInput').focus(); return; }
  try { await accountApi('register/code', {email, captcha_id: CAPTCHA_ID, captcha: cap});
    $('loginerr').className = 'ok'; $('loginerr').textContent = '验证码已发送，请查收邮件，10 分钟内有效';
    startCodeCooldown($('sendEmailCode'), 60); }
  catch (e) { $('loginerr').className = 'bad'; $('loginerr').textContent = e.message; }
  loadCaptcha();
});
$('forgotOpen').onclick = () => { $('accountForm').hidden = true; $('forgotForm').hidden = false; $('forgotOpen').hidden = true;
  $('forgotForm').prepend(captchaHost()); captchaHost().hidden = false; loadCaptcha(); $('loginerr').textContent = ''; };
if ($('forgotBack')) $('forgotBack').onclick = () => { authMode('signin'); };
$('forgotSend').onclick = () => withBtn($('forgotSend'), async () => {
  const email = $('forgotEmail').value.trim(), cap = $('captchaInput').value.trim();
  if (!email) { $('loginerr').className = 'bad'; $('loginerr').textContent = '请先填写绑定的邮箱'; $('forgotEmail').focus(); return; }
  if (!cap) { $('loginerr').className = 'bad'; $('loginerr').textContent = '请先输入图形验证码'; $('captchaInput').focus(); return; }
  try { const r = await accountApi('password/forgot', {email, captcha_id: CAPTCHA_ID, captcha: cap});
    $('loginerr').className = 'ok'; $('loginerr').textContent = r.message;
    startCodeCooldown($('forgotSend'), 60); }
  catch (e) { $('loginerr').className = 'bad'; $('loginerr').textContent = e.message; }
  loadCaptcha();
});
$('forgotForm').onsubmit = e => { e.preventDefault(); withBtn($('forgotForm').querySelector('[type=submit]'), async () => {
  try { const body = {email: $('forgotEmail').value, code: $('forgotCode').value}; body['pass' + 'word'] = $('forgotNew').value;
    await accountApi('password/reset', body);
    authMode('signin');
    $('loginerr').className = 'ok'; $('loginerr').textContent = '密码已重置，请用新密码登录。其他设备上的登录已全部退出'; }
  catch (e) { $('loginerr').className = 'bad'; $('loginerr').textContent = e.message; }
}); };
async function loadEnterpriseSignIn() {
  const form = document.getElementById('ssoLogin');
  const enroll = document.getElementById('ssoEnroll');
  if (!form || !enroll) return;
  const response = await fetch('/api/accounts/sso', {credentials: 'same-origin'}).then(r => r.json()).catch(() => null);
  const providers = response?.providers || [];
  for (const provider of providers) {
    const link = document.createElement('a');
    link.className = 'btn ghost';
    link.href = '/auth/sso/' + encodeURIComponent(provider.id) + '/start';
    link.textContent = provider.label + ' 登录';
    form.append(link);
    const binding = document.createElement('form');
    binding.method = 'post';
    binding.action = '/api/accounts/sso/' + encodeURIComponent(provider.id) + '/bind';
    const button = document.createElement('button');
    button.className = 'btn ghost';
    button.textContent = '绑定 ' + provider.label;
    binding.append(button);
    enroll.append(binding);
  }
  enroll.hidden = !providers.length; form.hidden = !providers.length || form.dataset.mode !== 'token';
}
document.addEventListener('DOMContentLoaded', () => { loadEnterpriseSignIn().catch(() => {}); }, {once: true});

/* 协议版本提高后，老用户登录时提示重新确认；不阻塞已打开的会话，选择“稍后再看”后本次浏览不再提示。 */
function checkLegal(legal) {
  const dlg = $('legalDialog');
  if (!dlg || !legal?.needs_consent || dlg.open || sessionStorage.getItem('tm_legal_later') === legal.version) return;
  $('legalVersion').textContent = legal.version; $('legalError').textContent = '';
  dlg.dataset.version = legal.version;
  dlg.showModal();
}
$('legalAgree').onclick = e => withBtn(e.currentTarget, async () => {
  try { await accountApi('consent', {agree: true, version: $('legalDialog').dataset.version}); $('legalDialog').close(); toast('已确认最新的用户协议和隐私政策', 'ok'); }
  catch (err) { $('legalError').textContent = err.message; }
});
$('legalLater').onclick = () => { sessionStorage.setItem('tm_legal_later', $('legalDialog').dataset.version || ''); $('legalDialog').close(); };
;
let REASSIGN_TASK = null;
$('cols').addEventListener('click', e => {
  const button = e.target.closest('.task-reassign');
  if (!button || !O || ME.role !== 'admin') return;
  const t = O.tasks.find(t => t.id === +button.dataset.task);
  if (t) openReassign(t);
});
function openReassign(t) {
  REASSIGN_TASK = t.id;
  $('reassignTask').textContent = `#${t.id} ${t.title} · ${t.progress}%`;
  $('reassignMember').innerHTML = '<option value="">自动选择其他在线成员</option>' + O.members.map(m => `<option value="${m.id}">${esc(m.name)}${m.id === t.assignee ? '（原负责人，重新尝试）' : ''}${m.online ? ' · 在线' : ' · 离线，上线后执行'}</option>`).join('');
  $('reassignNote').value = ''; $('reassignError').textContent = '';
  $('reassignDialog').showModal();
}
$('reassignClose').onclick = () => $('reassignDialog').close();
$('reassignSubmit').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api(`/api/tasks/${REASSIGN_TASK}/reassign`, {assignee: $('reassignMember').value || null, note: $('reassignNote').value});
    if (!r.ok) { $('reassignError').textContent = r.error || '换人失败，请稍后重试'; return; }
    $('reassignDialog').close(); SIG = ''; toast('已换人', 'ok'); await refresh();
  } catch (err) { $('reassignError').textContent = err.message || '连接失败'; }
});
$('monretry').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api('/api/admin/' + (e.currentTarget.dataset.kind === 'replan' ? 'replan' : 'plan'), {});
    if (!r.job_id) return toast(r.error || '重试失败', 'bad');
    const j = await watchJob(r.job_id) || await waitJob(r.job_id);
    if (j?.state === 'done') { SIG = ''; toast('规划完成', 'ok'); await refresh(); }
    else toast(j?.error || 'AI 暂时没有回应，请稍后重试', 'bad');
  } catch (_) { toast('连接服务器失败，请稍后重试', 'bad'); }
});

/* ---------- 负责人确认分工与经验指导 ---------- */
let CONFIRM_TASK = null;
$('cols').addEventListener('click', e => {
  const btn = e.target.closest('.task-confirm');
  if (!btn || !O) return;
  const t = O.tasks.find(x => x.id === +btn.dataset.task);
  if (!t) return;
  openTaskConfirmation(t);
});
function openTaskConfirmation(t) {
  CONFIRM_TASK = t.id;
  const owner = O.members.find(m => m.id === t.assignee);
  $('confirmTaskTitle').textContent = `#${t.id} ${t.title}（负责人：${owner ? owner.name : '未分配'}）`;
  const parts = [];
  if (t.assign_reason) parts.push('分工依据：' + t.assign_reason);
  if (owner?.skills) parts.push('擅长知识与经验：' + owner.skills);
  if (owner?.ai_experience) parts.push('使用 AI 经验：' + owner.ai_experience);
  if (owner?.ai_endpoint) parts.push('电脑端：' + owner.ai_endpoint);
  $('confirmReason').textContent = parts.join(' ｜ ') || '请结合你的专业知识与使用 AI 的经验确认该任务分工。';
  $('confirmGuidance').value = t.owner_guidance || '';
  $('confirmError').textContent = '';
  $('confirmDecline').hidden = t.status !== 'todo';
  $('confirmDialog').showModal();
}
$('confirmClose')?.addEventListener('click', () => $('confirmDialog').close());
$('confirmSubmit')?.addEventListener('click', e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api(`/api/tasks/${CONFIRM_TASK}/confirm`, {owner_guidance: $('confirmGuidance').value});
    if (!r.ok) { $('confirmError').textContent = r.error || '确认失败'; return; }
    $('confirmDialog').close(); SIG = '';
    toast($('confirmGuidance').value.trim() ? '已确认分工并补充执行指导' : '已确认分工，电脑端可开始执行', 'ok');
    await refresh();
  } catch (err) { $('confirmError').textContent = err.message || '连接失败'; }
}));
$('confirmDecline')?.addEventListener('click', e => withBtn(e.currentTarget, async () => {
  const reason = $('confirmGuidance').value;   // 第 10 段：在对话框里写原因，不弹浏览器输入框
  if (!reason.trim()) { $('confirmError').textContent = '请先在上面的输入框写明退回原因，再点「退回换人」'; $('confirmGuidance').focus(); return; }
  try {
    const r = await api(`/api/tasks/${CONFIRM_TASK}/decline`, {reason: reason.trim()});
    if (!r.ok) { $('confirmError').textContent = r.error || '退回失败'; return; }
    $('confirmDialog').close(); SIG = '';
    const rec = r.recommended ? `，系统推荐改派给 ${r.recommended.name}（${r.recommended.reason}）` : '';
    toast('已退回，等待换人' + rec, 'ok');
    await refresh();
  } catch (err) { $('confirmError').textContent = err.message || '连接失败'; }
}));
$('confirmGateChk')?.addEventListener('change', async e => {
  const on = e.target.checked;
  try {
    const r = await api('/api/admin/settings', {require_owner_confirm: on});
    if (!r.ok) { e.target.checked = !on; return toast(r.error || '保存失败', 'bad'); }
    toast(on ? '已开启：拆任务或换人后须由对应负责人先确认再执行' : '已关闭：规划后电脑端可直接执行', 'ok');
    SIG = ''; await refresh();
  } catch (err) { e.target.checked = !on; toast(err.message || '保存失败', 'bad'); }
});

/* ---------- 活动研发任务：补充结构化必验项入口 ---------- */
$('cols').addEventListener('click', e => {
  const btn = e.target.closest('.task-accept-items');
  if (!btn || !O) return;
  const t = O.tasks.find(x => x.id === +btn.dataset.task);
  if (t) openAcceptItems(t);
});
function openAcceptItems(t) {
  let dlg = $('acceptItemsDialog');
  if (!dlg) {
    dlg = document.createElement('dialog');
    dlg.id = 'acceptItemsDialog';
    dlg.className = 'dlg';
    document.body.appendChild(dlg);
  }
  const owns = Array.isArray(t.owns) ? t.owns.filter(Boolean) : [];
  const firstOwn = owns[0] || '';
  const sampleFile = firstOwn
    ? (firstOwn.endsWith('/') ? `${firstOwn}README.md` : firstOwn)
    : '';
  const hasTestScope = owns.some(p => /test/i.test(p));
  const defaultItems = [
    {
      id: 'req-deliverable',
      text: sampleFile ? `交付 ${sampleFile} 并符合任务范围要求` : `完成「${(t.title || '当前任务').slice(0, 24)}」核心交付产物`,
      path: sampleFile,
      kind: sampleFile ? 'file' : 'check',
      required: true,
    },
    {
      id: 'req-verify',
      text: hasTestScope ? '交付可执行测试脚本并通过本轮检查' : '提供本轮验证步骤与检查结果',
      path: hasTestScope ? (owns.find(p => /test/i.test(p)) || '') : '',
      kind: hasTestScope ? 'test' : 'check',
      required: true,
    },
  ];
  const existing = Array.isArray(t.accept_items) && t.accept_items.length
    ? t.accept_items
    : defaultItems;
  const rowTpl = (it = {}) => {
    const k = ['check', 'file', 'test'].includes(it.kind) ? it.kind : 'check';
    const reqChecked = it.required !== false ? 'checked' : '';
    return `<div class="ai-row" style="display:grid;grid-template-columns:1fr 140px 88px 66px auto;gap:6px;margin-bottom:6px;align-items:center">
    <input name="id" type="hidden" value="${esc(it.id || 'req-' + Math.random().toString(36).slice(2, 8))}">
    <input name="text" placeholder="验收说明" value="${esc(it.text || '')}" required>
    <input name="path" placeholder="关联文件路径(可选)" value="${esc(it.path || '')}">
    <select name="kind" aria-label="验收类型">
      <option value="check"${k === 'check' ? ' selected' : ''}>要检查的点</option>
      <option value="file"${k === 'file' ? ' selected' : ''}>要交的文件</option>
      <option value="test"${k === 'test' ? ' selected' : ''}>要通过的测试</option>
    </select>
    <label style="display:flex;align-items:center;gap:4px;font-size:12px;white-space:nowrap"><input type="checkbox" name="required" ${reqChecked}> 必验</label>
    <button type="button" class="btn ghost ai-rm">移除</button></div>`;
  };
  dlg.innerHTML = `<form class="hx-form" method="dialog" style="min-width:660px;max-width:94vw">
    <h3>结构化验收项 · #${t.id} ${esc(t.title)}</h3>
    ${t.accept ? `<p class="sub">原自由文本标准（保留可读）：${esc(t.accept)}</p>` : ''}
    ${owns.length ? `<p class="sub">任务交付范围：<code>${esc(owns.join(', '))}</code></p>` : ''}
    <div id="aiRows">${existing.map(rowTpl).join('')}</div>
    <div style="display:flex;gap:8px;margin-top:8px"><button type="button" class="btn ghost" id="aiAdd">+ 新增验收项</button><span style="flex:1"></span>
      <button type="button" class="btn ghost" id="aiCancel">取消</button><button type="submit" class="btn">保存验收项</button></div>
    <p class="bad" id="aiErr" role="alert"></p></form>`;
  const rowsEl = dlg.querySelector('#aiRows');
  dlg.querySelector('#aiAdd').onclick = () => rowsEl.insertAdjacentHTML('beforeend', rowTpl({
    id: `req-${rowsEl.children.length + 1}`,
    path: sampleFile,
    kind: sampleFile ? 'file' : 'check',
    required: true,
  }));
  rowsEl.onclick = ev => { if (ev.target.closest('.ai-rm')) ev.target.closest('.ai-row')?.remove(); };
  dlg.querySelector('#aiCancel').onclick = () => dlg.close();
  dlg.querySelector('form').onsubmit = async ev => {
    ev.preventDefault();
    const errEl = dlg.querySelector('#aiErr');
    errEl.textContent = '';
    const items = [...rowsEl.querySelectorAll('.ai-row')].map(r => ({
      id: r.querySelector('[name=id]').value.trim(),
      text: r.querySelector('[name=text]').value.trim(),
      path: r.querySelector('[name=path]').value.trim(),
      kind: r.querySelector('[name=kind]')?.value || 'check',
      required: !!r.querySelector('[name=required]')?.checked,
    }));
    try {
      const r = await api(`/api/tasks/${t.id}/accept-items`, {accept_items: items});
      if (!r.ok) { errEl.textContent = (r.error || '保存失败') + (r.next_step ? ` 下一步：${r.next_step}` : ''); return; }
      dlg.close(); SIG = ''; toast(`已保存 ${items.length} 条结构化验收项`, 'ok'); await refresh();
    } catch (err) { errEl.textContent = err.message || '保存失败'; }
  };
  dlg.showModal();
}

/* ---------- 共用任务详情、单项新建与调整计划（shared/task_views.js） ---------- */
const hubTaskIo = {
  async get(path) { const r = await api(path); if (!r.ok) throw Error(r.error || '读取失败'); return r; },
  async post(path, body) { const r = await api(path, body); if (!r.ok) throw Object.assign(Error(r.error || '操作失败'), {status: r._status}); return r; },
  async waitJob(id) { openMonitor(true); return await watchJob(id) || await waitJob(id); },
};
function hubTaskContext() {
  return {tasks: O?.tasks || [], members: O?.members || [], me: ME, admin: ME?.role === 'admin', toast, io: hubTaskIo,
    actions: {
      refresh: () => { SIG = ''; refresh().catch(() => {}); humanViews.loadHumans?.(true)?.catch?.(() => {}); },   // 第 08 段：改为由人完成后刷新统一列表
      confirm: openTaskConfirmation, accept: openAcceptItems, reassign: openReassign,
      contract: async preset => { hubManage('orch'); await orchViews.load(true); orchViews.edit(preset); },
      gates: () => humanViews.gates(),
      humans: id => humanViews.detail(id),
      adjust: key => openHubPlanAdjust(key),
    }};
}
function openHubTask(id) {
  const t = O?.tasks.find(x => x.id === Number(id));
  if (!t) { toast('该任务已移除或不在当前项目', 'bad'); return; }
  openTaskDetail(t, hubTaskContext());
}
function openHubNewTask(prefill) {
  if (!O || !ME) return;
  const research = PROJECT_KIND === 'research';
  const modelReady = O?.model_account ? !!O.model_account.ready : true;
  openNewTask({io: hubTaskIo, tasks: O.tasks, members: O.members, me: ME, admin: ME.role === 'admin', research, modelReady, prefill,
    openPaperWork: () => { workspaceSection('research-workspace', false); paperViews.addWork().catch(err => toast(err.message, 'bad')); },
    done(r, mode) {
      SIG = '';
      if (mode === 'agent') toast(`已创建任务 #${r.task_id}${r.confirm_state === 'pending' ? '，等待负责人确认' : ''}`, 'ok');
      else toast(r.task?.agent_task ? `已创建人员任务「${r.task.title}」，Agent 已接手并会提交独立审核` : `已创建人员任务「${r.task?.title || ''}」，分配给 ${r.task?.assignee_name || '负责人'}`, 'ok');
      /* 第 03 段：创建成功后先刷新统一列表，再直接打开这条任务的详情（负责人、状态、下一步） */
      const kind = mode === 'agent' ? 'agent' : 'human', id = mode === 'agent' ? r.task_id : r.task?.id;
      const openDetail = () => {
        if (!id) return;
        const b = document.createElement('button');
        b.type = 'button'; b.hidden = true; b.dataset.taskDetail = `${kind}:${id}`;
        document.body.appendChild(b); b.click(); b.remove();
      };
      Promise.allSettled([refresh(), humanViews.loadHumans(true)]).then(openDetail);
      if (research && typeof loadBoard === 'function') loadBoard();
    }});
}
function openHubPlanAdjust(preset) {
  if (!O || ME?.role !== 'admin') return;
  openPlanAdjust({io: hubTaskIo, members: O.members, research: PROJECT_KIND === 'research', toast,
    refresh: async () => { SIG = ''; await refresh(); },
    paperSchedule: () => { workspaceSection('research-workspace', false); paperViews.schedule().catch(err => toast(err.message, 'bad')); }}, preset);
}
$('newTask').onclick = () => openHubNewTask();
$('adjustPlan').onclick = () => openHubPlanAdjust();
document.addEventListener('click', e => {
  const wai = e.target.closest('[data-row-webai]');
  if (wai) {
    const id = Number(wai.dataset.rowWebai);
    const go = () => withBtn(wai, async () => {
      const r = await api(`/api/human/tasks/${id}/web-ai`, {});
      if (!r?.ok) return toast(r?.error || '暂时无法启动网页 AI', 'bad');
      toast('已交给网页 AI 执行，完成后会进入审核', 'ok');
      SIG = ''; await refresh().catch(() => {});
    });
    if (typeof window.aiGate === 'function') window.aiGate(go); else go();
    return;
  }
  const sub = e.target.closest('[data-row-submit]');
  if (sub) {
    const id = Number(sub.dataset.rowSubmit);
    humanViews.detail(id, null, true).catch(() => toast('暂时无法打开任务', 'bad'));
    return;
  }
  const b = e.target.closest('[data-task-detail]');
  if (!b || !O) return;
  const [kind, id] = b.dataset.taskDetail.split(':');
  if (kind === 'agent') openHubTask(id);
  else humanViews.detail(Number(id)).catch(err => toast(err.message, 'bad'));
});
