/* 第 11 步：提醒铃铛、提醒抽屉与「团队设置 → 提醒」偏好。依赖 app.js 的 $ api esc toast TOKEN ME PROJECT_ID，
   workspace.js 的 mountManagement hubTab hubManage enterSettings，projects.js 的 chooseProject。动作按钮在第 12 步接入。 */
const notifyState = {unread: 0, items: [], page: 1, more: false, loading: false, prefs: null};
const notifyBell = $('notify-bell'), notifyDrawer = $('notify-drawer'), notifyList = $('notify-list');
const NOTIFY_PENDING = 'tm_notify_open';

function notifyAgo(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return '刚刚';
  if (s < 3600) return Math.floor(s / 60) + ' 分钟前';
  if (s < 86400) return Math.floor(s / 3600) + ' 小时前';
  return new Date(ts * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'});
}
function renderNotifyBadge(n) {
  notifyState.unread = n;
  const badge = $('notify-badge');
  badge.hidden = !n;
  badge.textContent = n > 99 ? '99+' : String(n);
  notifyBell.setAttribute('aria-label', n ? `提醒，${n} 条未读` : '提醒');
}
async function refreshNotifyCount() {
  if (!TOKEN || !ME) return;
  try { const r = await api('/api/notifications/unread'); if (r.ok) renderNotifyBadge(r.unread); } catch { /* 下一轮再试 */ }
}
function notifyItemHtml(n, i) {
  const items = n.count > 1 ? n.items.slice(-3).reverse().map(x => `<li>${esc(x.title)}</li>`).join('') : '';
  return `<li class="notify-item${n.read ? '' : ' unread'} sev-${esc(n.severity)}" data-notify="${i}">
    <div class="notify-main"><b>${esc(n.title)}</b><p>${esc(n.body)}</p>${items ? `<ul class="notify-sub">${items}</ul>` : ''}
    <time datetime="${new Date(n.deliver_at * 1000).toISOString()}">${notifyAgo(n.deliver_at)}</time></div>
    <div class="notify-actions" data-notify-actions></div>
    <div class="notify-ops">${(n.link || n.items[0]?.link) ? '<button type="button" class="btn ghost" data-notify-open>查看</button>' : ''}
      <details class="notify-more"><summary class="btn ghost">稍后</summary><div class="notify-menu">
        <button type="button" class="btn ghost" data-notify-snooze="1h">1 小时后提醒</button><button type="button" class="btn ghost" data-notify-snooze="tomorrow">明天提醒</button>
        ${n.type !== 'digest' ? '<button type="button" class="btn ghost" data-notify-mute>不再提示此类</button>' : ''}</div></details></div></li>`;
}
function renderNotify() {
  const list = notifyState.items;
  notifyList.innerHTML = list.length ? list.map(notifyItemHtml).join('') +
    (notifyState.more ? '<li class="notify-more-row"><button type="button" class="btn ghost" data-notify-page>加载更多</button></li>' : '')
    : '<li class="notify-empty">暂无提醒。有需要你处理的事情时会出现在这里。</li>';
  $('notify-read-all').disabled = !notifyState.unread;
}
async function loadNotify(more = false) {
  if (notifyState.loading || !TOKEN) return;
  notifyState.loading = true;
  const page = more ? notifyState.page + 1 : 1;
  try {
    const r = await api('/api/notifications?size=20&page=' + page);
    if (!r.ok) throw Error(r.error || '暂时无法读取提醒，请稍后再试');
    notifyState.items = more ? notifyState.items.concat(r.items) : r.items;
    notifyState.page = page; notifyState.more = r.has_more;
    renderNotifyBadge(r.unread); renderNotify();
  } catch (e) {
    notifyList.innerHTML = `<li class="notify-empty" role="alert">${esc(e.message)}</li>`;
  } finally { notifyState.loading = false; }
}
function openNotifyDrawer(on) {
  notifyDrawer.hidden = !on;
  notifyBell.setAttribute('aria-expanded', on);
  if (on) { loadNotify(); notifyDrawer.querySelector('h2').focus(); } else notifyBell.focus({preventScroll: true});
}
async function notifyAct(n, action, body) {
  const r = await api(`/api/notifications/${n.id}/${action}`, body || {});
  if (!r.ok) throw Error(r.error || '操作失败，请稍后再试');
  renderNotifyBadge(r.unread);
  return r;
}
/* 「查看」：同一项目直接打开任务的执行详情；其他项目先切换项目，切换完成后再打开 */
function openNotifyTarget(link) {
  const url = new URL(link, location.origin), project = url.searchParams.get('project') || 'default', [kind, id] = url.hash.slice(1).split('-');
  if (project !== PROJECT_ID) {
    sessionStorage.setItem(NOTIFY_PENDING, link);
    chooseProject(project);
    return;
  }
  openNotifyDrawer(false);
  if (kind === 'task' && /^\d+$/.test(id)) {
    hubManage('activity');
    timelineTask = Number(id); timelineDetail();
    $('timeline-task')?.classList.add('workspace-anchor');
    workspaceSection('timeline-task');
  } else hubTab('list');
}
function resumeNotifyTarget() {
  const link = sessionStorage.getItem(NOTIFY_PENDING);
  if (!link) return;
  sessionStorage.removeItem(NOTIFY_PENDING);
  try { openNotifyTarget(link); } catch { /* 链接无效时留在工作台 */ }
}
notifyBell.addEventListener('click', () => openNotifyDrawer(notifyDrawer.hidden));
$('notify-close').addEventListener('click', () => openNotifyDrawer(false));
notifyDrawer.querySelector('.notify-foot').addEventListener('click', () => openNotifyDrawer(false));
notifyDrawer.addEventListener('keydown', e => { if (e.key === 'Escape') openNotifyDrawer(false); });
$('notify-read-all').addEventListener('click', async () => {
  try { await api('/api/notifications/read-all', {}); notifyState.items.forEach(n => { n.read = true; }); renderNotifyBadge(0); renderNotify(); }
  catch (e) { toast(e.message, 'bad'); }
});
notifyList.addEventListener('click', async e => {
  if (e.target.closest('[data-notify-page]')) return loadNotify(true);
  const li = e.target.closest('[data-notify]'); if (!li) return;
  const n = notifyState.items[Number(li.dataset.notify)];
  try {
    if (e.target.closest('[data-notify-open]')) {
      if (!n.read) { await notifyAct(n, 'read'); n.read = true; }
      return openNotifyTarget(n.link || n.items[0].link);
    }
    const snooze = e.target.closest('[data-notify-snooze]');
    if (snooze) { await notifyAct(n, 'snooze', {for: snooze.dataset.notifySnooze}); toast(snooze.dataset.notifySnooze === '1h' ? '1 小时后再提醒' : '明天再提醒', 'ok'); return loadNotify(); }
    if (e.target.closest('[data-notify-mute]')) {
      if (!confirm('不再接收这一类提醒？以后可以在团队设置 → 提醒中重新打开。')) return;
      await notifyAct(n, 'mute'); toast('已关闭这一类提醒', 'ok'); return loadNotify();
    }
  } catch (err) { toast(err.message, 'bad'); }
});
setInterval(() => { if (!document.hidden) refreshNotifyCount(); }, 30000);

/* 团队设置 → 提醒：成员只能在团队默认值基础上调低；管理员另可保存为团队默认值 */
const notifyPrefsBody = document.createElement('div');
notifyPrefsBody.id = 'notifyPrefsBody';
document.body.appendChild(notifyPrefsBody);
mountManagement('notify', '提醒', 'notifyPrefsBody');
function notifyPrefsHtml(p) {
  const e = p.effective, team = p.team, q = (p.mine.quiet || team.quiet || {start: '23:00', end: '08:00'});
  const box = (name, key, label, on, locked) => `<label class="check-field"><input type="checkbox" name="${name}" value="${esc(key)}" ${on ? 'checked' : ''} ${locked ? 'disabled' : ''}> ${esc(label)}${locked ? '（团队已关闭）' : ''}</label>`;
  return `<section class="set-card"><h3>提醒</h3><p class="set-scope">作用对象：我自己。只能在团队默认值基础上调低；免打扰期间的提醒在时段结束后送达，超过每日上限的提醒并入每日汇总。</p>
  <form id="notify-prefs-form">
    <fieldset><legend>提醒类型</legend>${p.types.map(t => box('type', t.key, t.label, e.types[t.key], team.types[t.key] === false)).join('')}</fieldset>
    <fieldset><legend>渠道</legend>${p.channels.map(c => box('channel', c.key, c.label, e.channels[c.key], team.channels[c.key] === false)).join('')}</fieldset>
    <div class="row"><div class="f"><label class="lb" for="np-start">免打扰开始</label><input id="np-start" name="start" type="time" value="${esc(q.start)}"></div>
      <div class="f"><label class="lb" for="np-end">免打扰结束</label><input id="np-end" name="end" type="time" value="${esc(q.end)}"></div>
      <div class="f"><label class="lb" for="np-limit">每日上限（团队默认 ${team.daily_limit} 条）</label><input id="np-limit" name="limit" type="number" min="0" max="${team.daily_limit}" value="${e.daily_limit}"></div>
      <div class="f"><label class="lb" for="np-tz">时区</label><input id="np-tz" name="tz" value="${esc(e.tz)}" placeholder="Asia/Shanghai"></div></div>
    <div class="row"><button class="btn" type="submit" data-scope="mine">保存我的提醒设置</button>${p.can_edit_team ? '<button class="btn ghost" type="submit" data-scope="team">保存为团队默认值</button>' : ''}</div>
    <p class="sub" role="status" data-notify-prefs-msg></p>
  </form></section>`;
}
async function loadNotifyPrefs() {
  const r = await api('/api/notify/prefs');
  if (!r.ok) { notifyPrefsBody.innerHTML = `<p class="bad" role="alert">${esc(r.error || '暂时无法读取提醒设置，请稍后刷新')}</p>`; return; }
  notifyState.prefs = r;
  notifyPrefsBody.innerHTML = notifyPrefsHtml(r);
}
notifyPrefsBody.addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, scope = e.submitter?.dataset.scope || 'mine', msg = f.querySelector('[data-notify-prefs-msg]');
  const pick = name => Object.fromEntries([...f.querySelectorAll(`input[name=${name}]`)].filter(x => !x.disabled || scope === 'team').map(x => [x.value, x.checked]));
  const body = {types: pick('type'), channels: pick('channel'), quiet: {start: f.start.value, end: f.end.value},
    daily_limit: Number(f.limit.value), tz: f.tz.value.trim() || 'Asia/Shanghai'};
  try {
    const r = await api(scope === 'team' ? '/api/notify/team-prefs' : '/api/notify/prefs', body);
    if (!r.ok) throw Error(r.error || '保存失败，请检查后重试');
    msg.textContent = scope === 'team' ? '团队默认值已保存，成员只能在此基础上调低。' : '我的提醒设置已保存。';
    msg.classList.remove('bad');
    loadNotifyPrefs();
  } catch (err) { msg.textContent = err.message; msg.classList.add('bad'); }
});
document.addEventListener('toggle', e => { if (e.target.id === 'manage-notify' && e.target.open && ME) loadNotifyPrefs().catch(() => {}); }, true);
