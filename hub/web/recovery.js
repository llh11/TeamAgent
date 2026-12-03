let REASSIGN_TASK = null;
$('cols').addEventListener('click', e => {
  const button = e.target.closest('.task-reassign');
  if (!button || !O || ME.role !== 'admin') return;
  const t = O.tasks.find(t => t.id === +button.dataset.task);
  if (!t) return;
  REASSIGN_TASK = t.id;
  $('reassignTask').textContent = `#${t.id} ${t.title} · ${t.progress}%`;
  $('reassignMember').innerHTML = '<option value="">自动选择其他在线成员</option>' + O.members.filter(m=>m.online).map(m => `<option value="${m.id}">${esc(m.name)}${m.id === t.assignee ? '（原负责人，重新尝试）' : ''}${m.online ? ' · Agent 在线' : ' · Agent 离线'}</option>`).join('');
  $('reassignNote').value = ''; $('reassignError').textContent = '';
  $('reassignDialog').showModal();
});
$('reassignClose').onclick = () => $('reassignDialog').close();
$('reassignSubmit').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api(`/api/tasks/${REASSIGN_TASK}/reassign`, {assignee: $('reassignMember').value || null, note: $('reassignNote').value});
    if (!r.ok) { $('reassignError').textContent = r.error || '重配失败'; return; }
    $('reassignDialog').close(); SIG = ''; toast('任务已重新分配', 'ok'); await refresh();
  } catch (err) { $('reassignError').textContent = err.message || '连接失败'; }
});
$('recoverNow').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api('/api/admin/recover', {});
    if (!r.ok) return toast(r.error || '调度失败', 'bad');
    toast(r.moves.length ? `已重配 ${r.moves.length} 个任务` : r.waiting.length ? `${r.waiting.length} 个异常任务暂无合适接手人` : '检查完成，暂无异常任务', r.moves.length ? 'ok' : '');
    SIG = ''; await refresh();
  } catch (err) { toast(err.message || '连接失败', 'bad'); }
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
});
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
$('confirmMineBtn')?.addEventListener('click', e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api('/api/tasks/confirm-mine', {});
    if (!r.ok) return toast(r.error || '批量确认失败', 'bad');
    SIG = ''; toast(`已确认 ${r.confirmed} 项分工，本地端口可开始执行`, 'ok'); await refresh();
  } catch (err) { toast(err.message || '网络异常', 'bad'); }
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
