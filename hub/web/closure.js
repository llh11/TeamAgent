/* 自主注销：团队所有者注销团队，账号持有人注销账号。
   两步确认：先说明影响，再输入团队名称/账号名并验证密码；确认文字完全一致前注销按钮不可点。 */
const closureDialog = document.createElement('dialog'); closureDialog.className = 'closure-dialog'; document.body.appendChild(closureDialog);
closureDialog.addEventListener('close', () => { closureDialog.innerHTML = ''; });

function updateClosure() {
  const owner = !!(TOKEN && ACCOUNT && TEAM_STATE && !TEAM_STATE.token_only && TEAM_STATE.me === TEAM_STATE.owner_id);
  $('dissolveRow').hidden = !owner; $('closeAccountRow').hidden = !ACCOUNT;
  $('closureZone').hidden = !owner && !ACCOUNT;
}
function leaveSession(keepAccount) {
  ['tm_token', 'tm_tool', 'tm_entry'].forEach(k => localStorage.removeItem(k));
  Object.keys(localStorage).filter(k => k.startsWith('tm_project_')).forEach(k => localStorage.removeItem(k));
  if (!keepAccount) localStorage.removeItem('tm_saved_teams');
  if (keepAccount) localStorage.setItem('tm_entry', 'account');
  location.replace(location.pathname);
}
function closureModal(title, body, confirmText, submitLabel, submit) {
  closureDialog.innerHTML = `<form class="closure-form" method="dialog">
    <div class="closure-head"><span class="closure-badge" aria-hidden="true">!</span><h2>${esc(title)}</h2></div>
    ${body}
    <label class="closure-field"><span>请输入 <b>${esc(confirmText)}</b> 以确认</span><input name="confirm" autocomplete="off" spellcheck="false" required></label>
    <label class="closure-field"><span>账号密码</span><input name="password" type="password" autocomplete="current-password" required></label>
    <p class="closure-error" role="alert"></p>
    <div class="closure-actions"><button type="button" class="btn ghost" data-cancel>取消</button><button type="submit" class="btn danger" disabled>${esc(submitLabel)}</button></div>
  </form>`;
  const form = closureDialog.querySelector('form'), go = form.querySelector('[type=submit]');
  const ready = () => { go.disabled = form.elements.confirm.value.trim() !== confirmText || !form.elements.password.value; };
  form.addEventListener('input', ready);
  form.querySelector('[data-cancel]').onclick = () => closureDialog.close();
  form.onsubmit = e => {
    e.preventDefault(); if (go.disabled) return;
    withBtn(go, async () => {
      try { await submit(form.elements.confirm.value.trim(), form.elements.password.value); }
      catch (x) { form.querySelector('.closure-error').textContent = x.message || '操作失败'; form.elements.password.value = ''; ready(); }
    });
  };
  closureDialog.showModal();
  setTimeout(() => form.elements.confirm.focus(), 50);
}

$('dissolveTeam').onclick = () => {
  const name = TEAM_STATE?.team?.name || '';
  closureModal(`注销团队「${name}」`, `<ul class="closure-list">
      <li>所有成员（包括你）立即失去这个团队的访问权限，成员令牌和本地 Agent 连接全部失效。</li>
      <li>团队的项目、任务、代码、对话、人员任务、资料库和账单记录一起从服务中移除。</li>
      <li>你的账号保留，可以继续创建或加入其他团队。</li>
      <li>服务器保留 7 天归档仅用于误操作恢复，之后自动清除；你无法自行恢复。</li>
    </ul>`, name, '永久注销团队', async (confirm, password) => {
    const r = await api('/api/team/dissolve', {confirm, password});
    if (!r.ok) throw Error(r.error || '注销失败');
    closureDialog.close(); toast(`团队「${r.team}」已注销`, 'ok');
    setTimeout(() => leaveSession(true), 900);
  });
};

async function openCloseAccount() {
  let plan;
  try { plan = await accountApi('closure'); } catch (x) { return toast(x.message, 'bad'); }
  const names = list => list.map(t => `「${esc(t.name)}」`).join('、');
  const blocked = plan.blocked.length ? `<div class="closure-blocked"><b>暂时不能注销</b>你是 ${names(plan.blocked)} 的所有者，团队里还有其他成员。请先在“团队与账号”中移除其他成员，或注销该团队后再注销账号。</div>` : '';
  closureModal('注销账号 ' + plan.username, `<ul class="closure-list">
      <li>账号和登录信息被删除，所有设备上的登录随即失效，该账号名之后可被重新注册。</li>
      ${plan.dissolve.length ? `<li>只有你一人的团队将一并注销：${names(plan.dissolve)}。</li>` : ''}
      ${plan.leave.length ? `<li>你将被移出：${names(plan.leave)}；你未完成的任务会释放给其他成员，历史记录保留。</li>` : ''}
      ${!plan.dissolve.length && !plan.leave.length ? '<li>你目前没有加入任何团队。</li>' : ''}
    </ul>${blocked}`, plan.username, '永久注销账号', async (confirm, password) => {
    await accountApi('delete', {confirm, password});
    closureDialog.close(); sessionStorage.setItem('tm_closed', '1');
    leaveSession(false);
  });
  if (plan.blocked.length) closureDialog.querySelectorAll('input,[type=submit]').forEach(x => { x.disabled = true; });
}
$('closeAccount').onclick = () => openCloseAccount();
if (sessionStorage.getItem('tm_closed')) { sessionStorage.removeItem('tm_closed'); $('loginerr').className = 'sub'; $('loginerr').textContent = '账号已注销。感谢使用 TeamAgent。'; }
