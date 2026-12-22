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
    ['web_ai', 'AI 在网页里完成', modelReady ? '适合方案、报告、总结、文案等文档任务，由网页 AI 直接生成 Markdown 成果并进入审核。' : '需要先有赠送额度或连接 TokenPay，才能由网页 AI 生成成果。'],
    ...(research ? [] : [['agent', 'AI 在电脑上完成', modelReady ? '由负责人的电脑端 AI 领取执行，适合写代码、跑测试和数据处理。' : '需要先有赠送额度或连接 TokenPay，并打开电脑端执行。']]),
    ['auto', '自动判断（AI 能做的先交给 AI）', modelReady ? '保存后，系统判断 AI 能完成的部分会交给 AI 协助，成果仍须人工审核。' : '当前没有可用的 AI 额度，保存后将由负责人人工完成。'],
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
      <fieldset class="tv-modes"><legend>谁来做</legend>${modes.map(([k, label, hint]) => `<label class="tv-mode"><input type="radio" name="mode" value="${k}" ${k === initial ? 'checked' : ''} ${(k === 'agent' || k === 'web_ai') && !modelReady ? 'disabled aria-describedby="tv-model-hint"' : ''}><span><b>${label}</b><small>${hint}</small></span></label>`).join('')}${!research && !modelReady ? `<p class="hx-muted" id="tv-model-hint">AI 执行需要先有赠送额度或连接 TokenPay。<button type="button" class="hx-link" data-tv-connect>查看我的 AI 额度</button></p>` : ''}</fieldset>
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
  form.querySelector('[data-tv-connect]')?.addEventListener('click', () => { dlg.close?.(); if (typeof openWallet === 'function') openWallet().catch(() => {}); else if (ctx.openModelSettings) ctx.openModelSettings(); else if (typeof location !== 'undefined') location.hash = 'settings'; });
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
