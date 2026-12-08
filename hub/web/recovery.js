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
  $('reassignMember').innerHTML = '<option value="">自动选择其他在线成员</option>' + O.members.filter(m=>m.online).map(m => `<option value="${m.id}">${esc(m.name)}${m.id === t.assignee ? '（原负责人，重新尝试）' : ''}${m.online ? ' · Agent 在线' : ' · Agent 离线'}</option>`).join('');
  $('reassignNote').value = ''; $('reassignError').textContent = '';
  $('reassignDialog').showModal();
}
$('reassignClose').onclick = () => $('reassignDialog').close();
$('reassignSubmit').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api(`/api/tasks/${REASSIGN_TASK}/reassign`, {assignee: $('reassignMember').value || null, note: $('reassignNote').value});
    if (!r.ok) { $('reassignError').textContent = r.error || '重配失败'; return; }
    $('reassignDialog').close(); SIG = ''; toast('任务已重新分配', 'ok'); await refresh();
  } catch (err) { $('reassignError').textContent = err.message || '连接失败'; }
});
$('monretry').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api('/api/admin/' + (e.currentTarget.dataset.kind === 'replan' ? 'replan' : 'plan'), {});
    if (!r.job_id) return toast(r.error || '重试失败', 'bad');
    const j = await watchJob(r.job_id) || await waitJob(r.job_id);
    if (j.state === 'done') { SIG = ''; toast('规划完成', 'ok'); await refresh(); }
  } catch (err) { toast(err.message || '连接失败', 'bad'); }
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
  if (owner?.ai_endpoint) parts.push('人机终端端口：' + owner.ai_endpoint);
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
    toast($('confirmGuidance').value.trim() ? '已确认分工并注入经验指导' : '已确认分工，本地端口可开始执行', 'ok');
    await refresh();
  } catch (err) { $('confirmError').textContent = err.message || '连接失败'; }
}));
$('confirmDecline')?.addEventListener('click', e => withBtn(e.currentTarget, async () => {
  const reason = prompt('请说明退回改派的原因（例如：超出我擅长领域，建议交给某方向负责人）：');
  if (reason === null) return;
  if (!reason.trim()) { $('confirmError').textContent = '请填写退回原因'; return; }
  try {
    const r = await api(`/api/tasks/${CONFIRM_TASK}/decline`, {reason: reason.trim()});
    if (!r.ok) { $('confirmError').textContent = r.error || '退回失败'; return; }
    $('confirmDialog').close(); SIG = '';
    const rec = r.recommended ? `，系统推荐改派给 ${r.recommended.name}（${r.recommended.reason}）` : '';
    toast('已退回改派' + rec, 'ok');
    await refresh();
  } catch (err) { $('confirmError').textContent = err.message || '连接失败'; }
}));
$('confirmGateChk')?.addEventListener('change', async e => {
  const on = e.target.checked;
  try {
    const r = await api('/api/admin/settings', {require_owner_confirm: on});
    if (!r.ok) { e.target.checked = !on; return toast(r.error || '保存失败', 'bad'); }
    toast(on ? '已开启：规划/改派后须由对应负责人先确认再执行' : '已关闭：规划后本地端口可直接执行', 'ok');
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
    return `<div class="ai-row" style="display:grid;grid-template-columns:110px 1fr 140px 88px 66px auto;gap:6px;margin-bottom:6px;align-items:center">
    <input name="id" placeholder="稳定标识如 req-1" value="${esc(it.id || '')}" required>
    <input name="text" placeholder="验收说明" value="${esc(it.text || '')}" required>
    <input name="path" placeholder="关联文件路径(可选)" value="${esc(it.path || '')}">
    <select name="kind" aria-label="验收类型">
      <option value="check"${k === 'check' ? ' selected' : ''}>检查项</option>
      <option value="file"${k === 'file' ? ' selected' : ''}>文件</option>
      <option value="test"${k === 'test' ? ' selected' : ''}>测试</option>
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
  return {tasks: O?.tasks || [], members: O?.members || [], me: ME, admin: ME?.role === 'admin', toast,
    actions: {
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
      refresh().catch(() => {});
      humanViews.loadHumans(true).catch(() => {});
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
  const b = e.target.closest('[data-task-detail]');
  if (!b || !O) return;
  const [kind, id] = b.dataset.taskDetail.split(':');
  if (kind === 'agent') openHubTask(id);
  else humanViews.detail(Number(id)).catch(err => toast(err.message, 'bad'));
});
