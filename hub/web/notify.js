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
  if (kind === 'brief' && /^\d+$/.test(id)) { openNotifyDrawer(false); openBrief(Number(id)); return; }
  if (kind === 'daily' && /^\d+$/.test(id)) { openNotifyDrawer(false); openDailyReport(Number(id)); return; }   // 日报草稿属于本人，不切换项目
  if (kind === 'todo') { openNotifyDrawer(false); document.querySelector('[data-workspace-todo]')?.click(); return; }
  if (kind === 'handover' && /^\d+$/.test(id)) { openNotifyDrawer(false); openHandover(Number(id)); return; }
  if (kind === 'prep' && /^\d+$/.test(id)) { openNotifyDrawer(false); openPrep(Number(id)); return; }
  if (kind === 'twin') { openNotifyDrawer(false); openTwinSettings(); return; }
  if (kind === 'memory') { openNotifyDrawer(false); id === 'digest' ? openDigest() : openMemory(); return; }   // 记忆属于团队，不切换项目   // 简报属于团队，不切换项目
  if (project !== PROJECT_ID) {
    sessionStorage.setItem(NOTIFY_PENDING, link);
    chooseProject(project);
    return;
  }
  openNotifyDrawer(false);
  if (kind === 'contract' && /^\d+$/.test(id)) { openContractDiff(Number(id)); return; }
  if (kind === 'rework' && /^\d+$/.test(id)) { openRework(Number(id)); return; }
  if (kind === 'task' && /^\d+$/.test(id)) {
    hubManage('activity');
    timelineTask = Number(id); timelineDetail();
    const detailEl = $('timeline-task');
    if (detailEl) {
      detailEl.classList.add('workspace-anchor');
      detailEl.closest('details')?.setAttribute('open', '');
      workspaceSection('timeline-task');
      requestAnimationFrame(() => {
        detailEl.scrollIntoView({behavior: 'smooth', block: 'center'});
        detailEl.querySelector('#timeline-close')?.focus({preventScroll: true});
      });
    }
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
  return `<section class="set-card"><h3>提醒</h3><p class="set-scope">只影响你自己。免打扰期间的提醒会在结束后送达。</p>
  <form id="notify-prefs-form">
    <b class="np-title">提醒我哪些事</b>${notifyPicker('type', p.types, p.types.map(t => t.key).filter(k => e.types[k]), {own: true, locked: p.types.map(t => t.key).filter(k => team.types[k] === false)})}
    <b class="np-title">在哪里提醒</b><div class="np-ch">${p.channels.map(c => box('channel', c.key, c.label, e.channels[c.key], team.channels[c.key] === false)).join('')}</div>
    <div class="row"><div class="f"><label class="lb" for="np-start">免打扰开始</label><input id="np-start" name="start" type="time" value="${esc(q.start)}"></div>
      <div class="f"><label class="lb" for="np-end">免打扰结束</label><input id="np-end" name="end" type="time" value="${esc(q.end)}"></div>
      <div class="f"><label class="lb" for="np-limit">每天最多几条</label><input id="np-limit" name="limit" type="number" min="0" max="${team.daily_limit}" value="${e.daily_limit}"></div>
      <div class="f"><label class="lb" for="np-tz">时区</label><select id="np-tz" name="tz">${[...new Map([['Asia/Shanghai', '北京时间'], ['Asia/Tokyo', '东京'], ['Asia/Singapore', '新加坡'], ['Europe/London', '伦敦'], ['Europe/Paris', '巴黎'], ['America/New_York', '纽约'], ['America/Los_Angeles', '洛杉矶'], ...(['Asia/Shanghai', 'Asia/Tokyo', 'Asia/Singapore', 'Europe/London', 'Europe/Paris', 'America/New_York', 'America/Los_Angeles'].includes(e.tz) ? [] : [[e.tz, e.tz]])])].map(([k, v]) => `<option value="${esc(k)}" ${k === e.tz ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div></div>
    <div class="row"><button class="btn" type="submit" data-scope="mine">保存我的提醒设置</button>${p.can_edit_team ? '<button class="btn ghost" type="submit" data-scope="team">保存为团队默认值</button>' : ''}</div>
    <p class="sub" role="status" data-notify-prefs-msg></p>
  </form></section>`;
}
/* 第 11 段：提醒设置改为注册表。基础设置先渲染（会重置容器），其余区块并行加载，单个区块出错只影响它自己。
   group: 'org' 的区块属于「智能组织」分组，其余显示在「提醒」；都按登记的 order 排列，与返回先后无关。 */
const orgPrefsBody = document.createElement('div');
orgPrefsBody.id = 'orgPrefsBody';
document.body.appendChild(orgPrefsBody);
mountManagement('org', '智能组织', 'orgPrefsBody');
const NOTIFY_SECTIONS = [];
function registerNotifySection(sec) { NOTIFY_SECTIONS.push({order: NOTIFY_SECTIONS.length, group: 'notify', ...sec}); }
/* 重新读取某一张卡片时留在原位，不会跳到页面最后 */
function placeOrgCard(host) {
  const old = document.getElementById(host.id);
  if (old) old.replaceWith(host); else orgPrefsBody.appendChild(host);
}
async function loadSections(body, list) {
  const failed = await Promise.all(list.map(async x => {
    try { await x.load(); return null; } catch (err) { console.error('notify section failed', x.id, err); return x; }
  }));
  failed.filter(Boolean).forEach(x => {
    const card = document.createElement('section');
    card.className = 'set-card set-failed'; card.id = x.card;
    card.innerHTML = `<div><h3>${esc(x.title)}</h3><p class="sub" role="alert">这一项暂时没有读取到，其他设置不受影响。</p></div><button type="button" class="btn ghost" data-section-retry="${esc(x.id)}">重试</button>`;
    document.getElementById(x.card)?.remove();
    body.appendChild(card);
  });
  list.forEach(x => { const el = document.getElementById(x.card); if (el) body.appendChild(el); });
}
const sectionsOf = org => NOTIFY_SECTIONS.filter(x => (x.group === 'org') === org && (!x.feature || featureOn(x.feature))).sort((a, b) => a.order - b.order);
async function loadNotifyPrefs() {
  await loadNotifyPrefsCore();
  await loadSections(notifyPrefsBody, sectionsOf(false));
}
async function loadOrgPrefs() {
  if (!featureOn('org_view')) { orgPrefsBody.innerHTML = '<section class="set-card"><h3>智能组织</h3><p class="set-scope">还没有开启。团队所有者可以在「功能模块」里打开。</p></section>'; return; }
  if (!orgPrefsBody.querySelector('#org-metrics,#agent-cards')) orgPrefsBody.innerHTML = '';
  await loadSections(orgPrefsBody, sectionsOf(true));
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-section-retry]');
  if (!b) return;
  b.disabled = true;
  const x = NOTIFY_SECTIONS.find(v => v.id === b.dataset.sectionRetry), card = b.closest('.set-card');
  try { await x.load(); if (card.isConnected) card.remove(); loadSections(x.group === 'org' ? orgPrefsBody : notifyPrefsBody, []); }
  catch (err) { console.error('notify section failed', x.id, err); b.disabled = false; toast('还是没有读取到，请稍后再试', 'bad'); }
});
async function loadNotifyPrefsCore() {
  const r = await api('/api/notify/prefs');
  if (!r.ok) { notifyPrefsBody.innerHTML = `<p class="bad" role="alert">${esc(r.error || '暂时无法读取提醒设置，请稍后刷新')}</p>`; return; }
  notifyState.prefs = r;
  notifyPrefsBody.innerHTML = notifyPrefsHtml(r);
}
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'notify-prefs-form') return;
  e.preventDefault();
  const f = e.target, scope = e.submitter?.dataset.scope || 'mine', msg = f.querySelector('[data-notify-prefs-msg]');
  const pick = name => Object.fromEntries([...f.querySelectorAll(`input[name=${name}]`)].filter(x => !x.disabled || scope === 'team').map(x => [x.value, x.checked]));
  const body = {types: pick('type'), channels: pick('channel'), quiet: {start: f.start.value, end: f.end.value},
    daily_limit: Number(f.limit.value), tz: f.tz.value.trim() || 'Asia/Shanghai'};
  try {
    const r = await api(scope === 'team' ? '/api/notify/team-prefs' : '/api/notify/prefs', body);
    if (!r.ok) throw Error(r.error || '保存失败，请检查后重试');
    const savedText = scope === 'team' ? '团队默认值已保存，成员只能在此基础上调低。' : '我的提醒设置已保存。';
    await loadNotifyPrefs();
    const freshMsg = notifyPrefsBody.querySelector('#notify-prefs-form [data-notify-prefs-msg]');
    if (freshMsg) { freshMsg.textContent = savedText; freshMsg.classList.remove('bad'); }
  } catch (err) {
    const errMsg = notifyPrefsBody.querySelector('#notify-prefs-form [data-notify-prefs-msg]') || (msg?.isConnected ? msg : null);
    if (errMsg) { errMsg.textContent = `${err.message}。请检查设置后再点保存；如果一直失败，请刷新页面后重试。`; errMsg.classList.add('bad'); }
    else toast(`${err.message}。请刷新页面后重试。`, 'bad');
  }
});
document.addEventListener('toggle', e => {
  if (!e.target.open || !ME) return;
  if (e.target.id === 'manage-notify') loadNotifyPrefs().catch(() => {});
  if (e.target.id === 'manage-org') loadOrgPrefs().catch(() => {});
}, true);

/* 第 12 步：一键执行动作卡片。点动作 → 确认框（后果说明 + 可编辑参数）→ 用户确认 → 服务端重新校验后执行。
   改派的候选人不默认选中；排期调整先预览（不写入），预览后才能确认。 */
const actionDialog = document.createElement('dialog');
actionDialog.className = 'notify-action-dialog';
actionDialog.setAttribute('aria-labelledby', 'notify-action-title');
document.body.appendChild(actionDialog);
const ACTION_FIELDS = {text: ['催办内容', 'textarea'], note: ['换人说明', 'input'], title: ['任务目标', 'input'],
  accept: ['验收标准', 'textarea'], detail: ['任务说明', 'textarea']};
async function loadNotifyActions(li, n) {
  const host = li.querySelector('[data-notify-actions]');
  if (n.acted_at) { host.innerHTML = '<span class="sub">已处理</span>'; return; }
  const r = await api(`/api/notifications/${n.id}/actions`);
  if (!r.ok) { host.innerHTML = `<span class="sub bad">${esc(r.error || '暂时无法读取可执行的操作')}</span>`; return; }
  n.actions = r.actions.filter(a => a.allowed);
  const counts = {};
  n.actions.forEach(a => { counts[a.label] = (counts[a.label] || 0) + 1; });
  const renderBtn = (a, i) => {
    const tid = a.params?.task_id || a.task_id || '';
    const suffix = tid ? ` #${tid}` : '';
    const tip = a.consequence || a.target_title || '';
    return `<button type="button" class="btn ghost" data-notify-action="${i}"${tip ? ` title="${esc(tip)}"` : ''}>${esc(a.label + suffix)}</button>`;
  };
  if (n.actions.length <= 4) {
    host.innerHTML = n.actions.map(renderBtn).join('');
  } else {
    const head = n.actions.slice(0, 3).map(renderBtn).join('');
    const rest = n.actions.slice(3).map((a, idx) => renderBtn(a, idx + 3)).join('');
    host.innerHTML = `${head}<details class="notify-more-actions"><summary class="btn ghost">更多操作（+${n.actions.length - 3}）</summary><div class="notify-actions">${rest}</div></details>`;
  }
}
function actionFormHtml(a) {
  const fields = a.fields.filter(f => ACTION_FIELDS[f]).map(f => {
    const [label, tag] = ACTION_FIELDS[f], v = esc(a.params[f] ?? '');
    return `<label class="lb">${label}${tag === 'textarea' ? `<textarea name="${f}" rows="3">${v}</textarea>` : `<input name="${f}" value="${v}">`}</label>`;
  }).join('');
  const pick = a.candidates ? `<label class="lb">换给<select name="assignee" required><option value="" selected disabled>请选择成员</option>${
    a.candidates.map(m => `<option value="${m.id}">${esc(m.name)}</option>`).join('')}</select></label>` : '';
  return `<form method="dialog" class="notify-action-form"><h2 id="notify-action-title">${esc(a.label)}</h2>
    <p class="sub">${esc(a.consequence)}</p>${pick}${fields}
    ${a.preview ? '<div class="notify-preview" data-preview><button type="button" class="btn ghost" data-action-preview>先预览影响</button></div>' : ''}
    <div class="row"><button type="submit" class="btn" ${a.preview ? 'disabled' : ''}>确认执行</button><button type="button" class="btn ghost" data-action-cancel>取消</button></div>
    <p class="bad" role="alert" data-action-error></p></form>`;
}
function previewSummary(p) {
  const rows = (p.items || p.tasks || p.changes || []).slice(0, 8);
  return `<p>将排期 ${p.scheduled ?? rows.length} 项，冲突 ${p.conflict_count ?? 0} 项。确认后才会写入。</p>` +
    (rows.length ? '<ul>' + rows.map(x => `<li>${esc(x.title || ('#' + (x.id ?? x.task_id ?? '')))}</li>`).join('') + '</ul>' : '');
}
function openActionDialog(n, a) {
  actionDialog.innerHTML = actionFormHtml(a);
  const form = actionDialog.querySelector('form'), err = form.querySelector('[data-action-error]');
  form.querySelector('[data-action-cancel]').onclick = () => actionDialog.close();
  form.querySelector('[data-action-preview]')?.addEventListener('click', async e => {
    e.target.disabled = true;
    try {
      const r = await api(`/api/notifications/${n.id}/actions/${a.name}/preview`, {signal_id: a.signal_id, params: a.params});
      if (!r.ok) throw Error(r.error || '暂时无法预览，请稍后重试');
      form.querySelector('[data-preview]').innerHTML = previewSummary(r.preview);
      form.querySelector('[type=submit]').disabled = false;
    } catch (x) { err.textContent = x.message; e.target.disabled = false; }
  });
  form.onsubmit = async e => {
    e.preventDefault();
    const btn = form.querySelector('[type=submit]');
    if (btn.disabled) return;
    const params = {...a.params};
    for (const el of form.querySelectorAll('[name]')) params[el.name] = el.value;
    if (a.candidates && !params.assignee) { err.textContent = '请选择换给谁'; return; }
    btn.disabled = true; err.textContent = '';
    try {
      const r = await api(`/api/notifications/${n.id}/actions/${a.name}`, {signal_id: a.signal_id, params});
      if (!r.ok) throw Error(r.error || '执行失败，请稍后重试');
      actionDialog.close();
      n.acted_at = Date.now() / 1000;
      const nav = r.result?.navigate;
      if (typeof nav === 'string') openNotifyTarget(nav);
      else if (nav?.form === 'new_task') { openNotifyDrawer(false); openHubNewTask({...nav.prefill, source: `提醒 #${n.id}`}); }
      else { toast(r.already ? '这条提醒已经处理过' : `已${a.label}`, 'ok'); SIG = ''; refresh().catch(() => {}); loadNotify(); }
    } catch (x) { err.textContent = x.message; btn.disabled = false; }
  };
  actionDialog.showModal();
  (form.querySelector('select,textarea,input') || form.querySelector('[type=submit]')).focus();
}
notifyList.addEventListener('click', e => {
  const b = e.target.closest('[data-notify-action]'); if (!b) return;
  const n = notifyState.items[Number(b.closest('[data-notify]').dataset.notify)];
  openActionDialog(n, n.actions[Number(b.dataset.notifyAction)]);
});
/* 抽屉渲染后为每条未处理的提醒加载动作按钮 */
const renderNotifyBase = renderNotify;
renderNotify = function () {
  renderNotifyBase();
  notifyList.querySelectorAll('[data-notify]').forEach(li => {
    const n = notifyState.items[Number(li.dataset.notify)];
    if (n.type !== 'digest') loadNotifyActions(li, n).catch(() => {});
  });
};

/* 第 13 步：首屏项目雷达。只给团队所有者与管理员（服务端同样校验，成员调用返回 403）；
   与提醒共用同一批信号：这里只读取服务端排好序的最严重 3 条，不在前端重复计算。 */
const radarCard = $('radar-card'), radarList = $('radar-list');
const RADAR_SEV = {high: '严重', warn: '注意', info: '提示'};
let radarItems = [];
async function loadRadar() {
  if (!featureOn('proactive')) { if (radarCard) radarCard.hidden = true; return; }   /* 第 05 段：主动提醒关闭时不加载 */
  if (!radarCard) return;
  if (!ME || ME.role !== 'admin') { radarCard.hidden = true; return; }
  const r = await api('/api/radar');
  if (!r.ok) { radarCard.hidden = true; return; }
  radarItems = r.items || [];
  radarCard.hidden = false;
  radarCard.classList.toggle('empty', !radarItems.length);
  if (!radarItems.length) radarCard.open = false;
  else if (localStorage.getItem('tm_radar_closed') !== '1') radarCard.open = true;
  $('radar-count').textContent = radarItems.length
    ? `${r.total} 条风险${r.total > 3 ? ' · 显示最严重的 3 条' : ''}` : '目前没有需要你处理的风险';
  radarList.innerHTML = radarItems.map((x, i) => `<li class="radar-item sev-${esc(x.severity)}" data-radar="${i}">
    <span class="radar-sev">${esc(RADAR_SEV[x.severity] || '')}</span>
    <span class="radar-text"><button type="button" class="radar-go" data-radar-go title="${esc(x.body)}">${esc(x.title)}</button><span class="sub">${esc(x.body)}</span></span>
    ${x.action && x.notification ? `<button type="button" class="btn ghost" data-radar-act>${esc(x.action.label)}</button>` : ''}</li>`).join('');
}
radarCard?.querySelector('summary').addEventListener('click', e => {
  if (radarCard.classList.contains('empty')) { e.preventDefault(); return; }   // 没有风险时只占一行，不展开
  localStorage.setItem('tm_radar_closed', radarCard.open ? '1' : '0');
});
radarList?.addEventListener('click', async e => {
  const li = e.target.closest('[data-radar]'); if (!li) return;
  const x = radarItems[Number(li.dataset.radar)];
  if (e.target.closest('[data-radar-go]')) { if (x.link) openNotifyTarget(x.link); return; }
  if (!e.target.closest('[data-radar-act]')) return;
  try {
    const r = await api(`/api/notifications/${x.notification}/actions`);
    if (!r.ok) throw Error(r.error || '暂时无法读取可执行的操作，请稍后刷新');
    const a = r.actions.find(v => v.name === x.action.name && v.signal_id === x.signal && v.allowed);
    if (!a) throw Error('这条风险已经处理过或已经变化，请刷新雷达');
    openActionDialog({id: x.notification}, a);
  } catch (err) { toast(err.message, 'bad'); }
});
actionDialog.addEventListener('close', () => { loadRadar().catch(() => {}); });
const refreshNotifyCountBase = refreshNotifyCount;
refreshNotifyCount = async function () {
  loadRadar().catch(() => {});
  return refreshNotifyCountBase();
};

/* 团队设置 → 提醒：管理员可调整风险阈值，保存后服务端立即按新阈值重新评估 */
async function loadRadarSettings() {
  if (!featureOn('proactive')) return;   /* 第 05 段 */
  if (ME?.role !== 'admin') return;
  const r = await api('/api/proactive/settings');
  if (!r.ok) return;
  const host = document.createElement('section');
  host.className = 'set-card';
  host.id = 'radar-settings';
  host.innerHTML = `<h3>风险阈值（项目雷达）</h3><p class="set-scope">对整个团队生效，填 0 表示不检查这一项。</p>
    <form id="radar-settings-form"><div class="row">${r.fields.map(f => `<div class="f"><label class="lb" for="rs-${f.key}">${esc(f.label)}</label>
      <input id="rs-${f.key}" name="${f.key}" type="number" step="any" min="${f.min}" max="${f.max}" value="${esc(r.settings[f.key])}"></div>`).join('')}</div>
    <div class="row"><button class="btn" type="submit">保存风险阈值</button></div><p class="sub" role="status" data-radar-msg></p></form>`;
  notifyPrefsBody.querySelector('#radar-settings-form')?.closest('section')?.remove();
  notifyPrefsBody.appendChild(host);
}
registerNotifySection({id: 'loadRadarSettings', card: 'radar-settings', title: '风险阈值', order: 50, group: 'proactive', feature: 'proactive', load: loadRadarSettings});
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'radar-settings-form') return;
  e.preventDefault();
  e.stopImmediatePropagation();
  const f = e.target, msg = f.querySelector('[data-radar-msg]');
  const body = Object.fromEntries([...f.querySelectorAll('input[name]')].map(x => [x.name, Number(x.value)]));
  try {
    const r = await api('/api/proactive/settings', body);
    if (!r.ok) throw Error(r.error || '保存失败，请检查后重试');
    msg.textContent = '风险阈值已保存，雷达已按新阈值更新。'; msg.classList.remove('bad');
    loadRadar().catch(() => {});
  } catch (err) { msg.textContent = err.message; msg.classList.add('bad'); }
}, true);

/* 第 14 步：每日与每周简报。入口在雷达卡片与通知；只有所有者和管理员能打开（服务端校验）。 */
const briefDialog = document.createElement('dialog');
briefDialog.className = 'notify-action-dialog brief-dialog';
briefDialog.setAttribute('aria-labelledby', 'brief-title');
document.body.appendChild(briefDialog);
const BRIEF_SOURCE = {model: 'AI 整理', template: '模板版（模型暂不可用或校验未通过）'};
function briefListHtml(r) {
  return `<h2 id="brief-title">简报</h2><p class="sub">今天还可以生成 ${r.left_today} 份（含定时生成）。</p>
    <ul class="brief-list">${r.items.map(b => `<li><button type="button" class="radar-go" data-brief-open="${b.id}">${esc(b.title)} · ${esc(b.label)}</button>
      <span class="sub">${esc(BRIEF_SOURCE[b.source] || '')}${b.manual ? ' · 手动' : ''}</span></li>`).join('') || '<li class="sub">还没有简报</li>'}</ul>
    <div class="row">${ME?.role === 'admin' ? `<button type="button" class="btn" data-brief-now ${r.left_today ? '' : 'disabled'}>立即生成一份</button>` : ''}
    <button type="button" class="btn ghost" data-brief-close>关闭</button></div><p class="bad" role="alert" data-brief-err></p>`;
}
async function openBriefList() {
  const r = await api('/api/briefs');
  if (!r.ok) { toast(r.error || '暂时无法读取简报，请稍后刷新', 'bad'); return; }
  briefDialog.innerHTML = briefListHtml(r);
  if (!briefDialog.open) briefDialog.showModal();
}
async function openBrief(id) {
  const r = await api(`/api/briefs/${id}`);
  if (!r.ok) { toast(r.error || '暂时无法打开这份简报', 'bad'); return; }
  const b = r.brief;
  briefDialog.innerHTML = `<h2 id="brief-title">${esc(b.title)} · ${esc(b.label)}</h2><p class="sub">${esc(BRIEF_SOURCE[b.source] || '')}</p>
    <div class="brief-text">${esc(b.text).replace(/\n/g, '<br>')}</div>
    ${(b.data.top || []).length ? `<h3>最需要你处理</h3><ul class="brief-list">${b.data.top.map(x => `<li><button type="button" class="radar-go" data-brief-link="${esc(x.link)}">${esc(x.title)}</button><span class="sub">${esc(x.body)}</span></li>`).join('')}</ul>` : ''}
    <div class="row"><button type="button" class="btn ghost" data-brief-back>全部简报</button><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`;
  if (!briefDialog.open) briefDialog.showModal();
}
briefDialog.addEventListener('click', async e => {
  const t = e.target;
  if (t.closest('[data-brief-close]')) return briefDialog.close();
  if (t.closest('[data-brief-back]')) return openBriefList();
  const open = t.closest('[data-brief-open]'); if (open) return openBrief(Number(open.dataset.briefOpen));
  const link = t.closest('[data-brief-link]'); if (link) { briefDialog.close(); return openNotifyTarget(link.dataset.briefLink); }
  if (t.closest('[data-brief-now]')) {
    t.disabled = true;
    const r = await api('/api/briefs/generate', {kind: 'daily'});
    if (!r.ok) { briefDialog.querySelector('[data-brief-err]').textContent = r.error || '暂时无法生成简报，请稍后重试'; t.disabled = false; return; }
    openBrief(r.id); refreshNotifyCount();
  }
});
if (radarCard) {
  const briefBtn = document.createElement('button');
  briefBtn.type = 'button'; briefBtn.className = 'btn ghost radar-brief'; briefBtn.textContent = '简报';
  briefBtn.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); openBriefList(); });
  radarCard.querySelector('summary').appendChild(briefBtn);
}
async function loadBriefSettings() {
  if (!featureOn('proactive')) return;   /* 第 05 段 */
  if (ME?.role !== 'admin') return;
  const r = await api('/api/briefs/settings');
  if (!r.ok) return;
  const d = r.settings.daily, w = r.settings.weekly;
  const host = document.createElement('section');
  host.className = 'set-card';
  host.id = 'brief-settings';
  host.innerHTML = `<h3>简报</h3><p class="set-scope">发给所有者和管理员，每天最多生成 2 份。</p>
    <form id="brief-settings-form">
      <div class="set-line"><label class="check-field"><input type="checkbox" name="daily_on" ${d.on ? 'checked' : ''}> 每日简报</label><input name="daily_at" type="time" aria-label="每日简报生成时间" value="${esc(d.at)}"></div>
      <div class="set-line"><label class="check-field"><input type="checkbox" name="weekly_on" ${w.on ? 'checked' : ''}> 每周简报</label><select name="weekday" aria-label="每周哪天">${[...'一二三四五六日'].map((n, i) => `<option value="${i}" ${i === w.weekday ? 'selected' : ''}>周${n}</option>`).join('')}</select><input name="weekly_at" type="time" aria-label="每周简报生成时间" value="${esc(w.at)}"></div>
    <div class="row"><button class="btn" type="submit">保存简报设置</button></div><p class="sub" role="status" data-brief-msg></p></form>`;
  notifyPrefsBody.querySelector('#brief-settings-form')?.closest('section')?.remove();
  notifyPrefsBody.appendChild(host);
}
registerNotifySection({id: 'loadBriefSettings', card: 'brief-settings', title: '简报', order: 40, group: 'proactive', feature: 'proactive', load: loadBriefSettings});
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'brief-settings-form') return;
  e.preventDefault();
  e.stopImmediatePropagation();
  const f = e.target, msg = f.querySelector('[data-brief-msg]');
  const body = {daily: {on: f.daily_on.checked, at: f.daily_at.value}, weekly: {on: f.weekly_on.checked, at: f.weekly_at.value, weekday: Number(f.weekday.value)}};
  try {
    const r = await api('/api/briefs/settings', body);
    if (!r.ok) throw Error(r.error || '保存失败，请检查后重试');
    msg.textContent = '简报设置已保存。'; msg.classList.remove('bad');
  } catch (err) { msg.textContent = err.message; msg.classList.add('bad'); }
}, true);

/* 第 15 步：团队设置 → 提醒 → 群机器人。只有所有者和管理员能看到与配置（服务端同样校验）；
   用户只需粘贴一次群机器人链接：平台自动识别，先往群里试发，送达后才保存。链接与密钥只写不读。 */
const NOTIFY_IMPORTANT = ['brief', 'high'], NOTIFY_USUAL = ['brief', 'high', 'task_overdue', 'deadline_risk', 'blocked_chain', 'review_backlog', 'deadline_near', 'budget_alert'];
const NOTIFY_GROUPS = [['进度与截止', ['brief', 'high', 'task_overdue', 'deadline_risk', 'deadline_near', 'my_deadline', 'daily_plan', 'daily_report', 'team_digest']],
  ['协作与验收', ['upstream_delivered', 'blocked_chain', 'contract_unconfirmed', 'contract_changed', 'review_backlog', 'review_rejected', 'no_device', 'device_offline', 'member_silent']],
  ['费用', ['cost_anomaly', 'budget_alert']], ['其他', []]];
/* 推送范围：先选档位，需要时再展开逐项调整。勾选框始终是实际提交的内容。 */
function notifyPicker(name, types, selected, {none = false, disabled = false, locked = [], own = false} = {}) {
  const keys = types.map(t => t.key), has = new Set(keys);
  const important = has.has('high') ? NOTIFY_IMPORTANT : ['brief', 'task_overdue', 'deadline_risk', 'blocked_chain'];
  const sets = [none && ['none', '不发送', own ? '全部关闭' : '只在站内提醒', []], ['important', '只发重要的', has.has('high') ? '简报和高风险' : '简报、超时和阻塞', important], ['usual', '常用', has.has('high') ? '再加上超时、阻塞和截止' : '再加上审核、截止和预算', [...new Set([...important, ...NOTIFY_USUAL])]], ['all', '全部', '所有提醒都发', keys]]
    .filter(Boolean).map(([k, a, b, v]) => [k, a, b, v.filter(x => has.has(x) && !locked.includes(x))]);
  const same = v => v.length === selected.length && v.every(x => selected.includes(x));
  const now = sets.find(s => same(s[3]))?.[0] || 'custom', off = disabled ? 'disabled' : '';
  const used = new Set(NOTIFY_GROUPS.flatMap(g => g[1]));
  const box = t => `<label class="check-field"><input type="checkbox" name="${name}" value="${esc(t.key)}" ${selected.includes(t.key) ? 'checked' : ''} ${locked.includes(t.key) ? 'disabled' : off}> ${esc(t.label)}${locked.includes(t.key) ? '（团队已关闭）' : ''}</label>`;
  return `<div class="np" data-np="${name}"><div class="np-sets" role="radiogroup" aria-label="推送范围">${sets.map(([k, a, b, v]) => `<label class="np-set"><input type="radio" name="${name}-set" value="${k}" data-keys="${esc(v.join(','))}" ${k === now ? 'checked' : ''} ${off}><b>${a}</b><span>${b}</span></label>`).join('')}</div>
    <details class="np-more" ${now === 'custom' ? 'open' : ''}><summary>逐项选择</summary>${NOTIFY_GROUPS.map(([label, list]) => {
      const items = types.filter(t => label === '其他' ? !used.has(t.key) : list.includes(t.key));
      return items.length ? `<div class="np-group"><b>${label}</b><div>${items.map(box).join('')}</div></div>` : '';
    }).join('')}</details></div>`;
}
notifyPrefsBody.addEventListener('change', e => {
  const np = e.target.closest('[data-np]'); if (!np) return;
  const boxes = [...np.querySelectorAll('input[type=checkbox]')], radios = [...np.querySelectorAll('input[type=radio]')];
  if (e.target.type === 'radio') { const on = e.target.dataset.keys.split(','); boxes.forEach(x => { if (!x.disabled) x.checked = on.includes(x.value); }); }
  else {
    const on = boxes.filter(x => x.checked).map(x => x.value).sort().join();
    radios.forEach(r => { r.checked = r.dataset.keys.split(',').filter(Boolean).sort().join() === on; });
  }
  const bot = np.closest('[data-bot]');
  if (bot) saveBot(bot.dataset.bot, {types: boxes.filter(x => x.checked).map(x => x.value)});
});
const BOT_GUIDE = {
  feishu: {steps: ['在飞书群里打开「设置 → 群机器人 → 添加机器人」，选择「自定义机器人」', '名称随意，添加后复制它给出的链接']},
  dingtalk: {steps: ['在钉钉群里打开「群设置 → 机器人 → 添加机器人」，选择「自定义」', '安全设置勾选「自定义关键词」，填 TeamAgent，完成后复制链接']},
  wecom: {steps: ['在企业微信群里打开右上角菜单，选择「添加群机器人 → 新创建一个机器人」', '名称随意，添加后复制它给出的链接']},
};
const BOT_HOSTS = {'open.feishu.cn': 'feishu', 'open.larksuite.com': 'feishu', 'oapi.dingtalk.com': 'dingtalk', 'qyapi.weixin.qq.com': 'wecom'};
/* 粘贴内容里可能带说明文字或密钥：取出链接，钉钉的 SEC 密钥也一并识别 */
function readBotPaste(text) {
  const url = (String(text).match(/https:\/\/[^\s"'<>，。；]+/) || [''])[0], secret = (String(text).match(/\bSEC[0-9a-zA-Z]{20,}\b/) || [''])[0];
  let kind = ''; try { kind = BOT_HOSTS[new URL(url).hostname] || ''; } catch { /* 还没粘贴完整 */ }
  return {url, secret, kind};
}
function botHtml(b, types) {
  const bad = b.enabled && b.last_status === 'failed';
  const state = !b.enabled ? ['已停用', 'off'] : bad ? ['发送失败', 'bad'] : ['已连接', 'ok'];
  return `<li class="bot-item" data-bot="${b.id}"><div class="bot-row"><img class="bot-mark" src="/s/img/brands/${esc(b.kind)}.png" alt="" width="36" height="36">
      <div class="bot-name"><b>${esc(b.name)}</b><span class="bot-state ${state[1]}">${state[0]}</span></div>
      <button type="button" class="btn ghost" data-bot-test ${b.enabled ? '' : 'hidden'}>发测试消息</button><button type="button" class="btn ghost" data-bot-toggle="${b.enabled ? 'off' : 'on'}">${b.enabled ? '停用' : '重新启用'}</button><button type="button" class="btn ghost" data-bot-del>删除</button></div>
    ${bad || b.disabled_reason ? `<p class="bad" role="status">${esc(b.disabled_reason || b.last_detail)}</p>` : ''}
    ${notifyPicker('bt-' + b.id, types, b.types)}</li>`;
}
async function saveBot(id, body) {
  const r = await api(`/api/channels/${id}`, body).catch(() => null);
  toast(r?.ok ? '已保存' : r?.error || '保存失败，请稍后重试', r?.ok ? 'ok' : 'bad');
  return r;
}
async function loadBots() {
  if (ME?.role !== 'admin') return;
  const r = await api('/api/channels');
  if (!r.ok) return;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'bot-settings';
  host.innerHTML = `<h3>群机器人</h3><p class="set-scope">把简报和风险提醒发到团队的群里。</p>
    ${r.items.length ? `<ul class="bot-list">${r.items.map(b => botHtml(b, r.types)).join('')}</ul>` : ''}
    <div class="bot-kinds" role="group" aria-label="选择要连接的平台">${r.kinds.map(k => `<button type="button" class="bot-kind" data-bot-kind="${k.key}" aria-pressed="false"><img class="bot-mark" src="/s/img/brands/${k.key}.png" alt="" width="36" height="36"><b>${esc(k.label)}</b><span>连接</span></button>`).join('')}</div>
    <form id="bot-add-form" hidden></form>`;
  host.dataset.kinds = JSON.stringify(Object.fromEntries(r.kinds.map(k => [k.key, k.label])));
  const old = notifyPrefsBody.querySelector('#bot-settings');
  if (old) old.replaceWith(host); else notifyPrefsBody.appendChild(host);
}
function openBotForm(kind) {
  const host = document.getElementById('bot-settings'), f = host.querySelector('form'), label = JSON.parse(host.dataset.kinds)[kind];
  host.querySelectorAll('[data-bot-kind]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.botKind === kind)));
  f.hidden = false; f.dataset.kind = kind;
  f.innerHTML = `<ol class="bot-steps">${BOT_GUIDE[kind].steps.map(s => `<li>${esc(s)}</li>`).join('')}<li>回到这里，点「粘贴并连接」。群里会收到一条确认消息</li></ol>
    <div class="bot-paste"><input name="webhook" type="password" autocomplete="off" aria-label="${esc(label)}机器人链接" placeholder="也可以在这里按 Ctrl+V 粘贴链接"><button class="btn" type="submit">粘贴并连接</button></div>
    <label class="bot-secret" hidden>签名密钥<input name="secret" type="password" autocomplete="off" placeholder="从机器人的安全设置里复制"></label>
    <p role="status" data-bot-msg></p>`;
  f.querySelector('input').focus({preventScroll: true});
}
registerNotifySection({id: 'loadBots', card: 'bot-settings', title: '群机器人', order: 10, group: 'channels', load: loadBots});
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'bot-add-form') return;
  e.preventDefault(); e.stopImmediatePropagation();
  const f = e.target, msg = f.querySelector('[data-bot-msg]'), go = f.querySelector('button[type=submit]');
  const say = (text, bad) => { msg.textContent = text; msg.classList.toggle('bad', !!bad); };
  if (!f.webhook.value.trim()) {
    const clip = await navigator.clipboard?.readText?.().catch(() => '') || '';
    if (!readBotPaste(clip).kind) { f.webhook.focus(); return say(clip ? '剪贴板里不是群机器人链接，请先在群里复制链接。' : '浏览器没有允许读取剪贴板，请点一下输入框，再按 Ctrl+V 粘贴。', true); }
    f.webhook.value = clip;
  }
  const got = readBotPaste(f.webhook.value);
  if (!got.kind) return say('这不是群机器人链接，请回到群里完整复制。', true);
  const label = JSON.parse(document.getElementById('bot-settings').dataset.kinds)[got.kind];
  go.disabled = true; say(`正在连接${label}…`);
  const r = await api('/api/channels', {webhook: got.url, secret: f.secret.value.trim() || got.secret, types: NOTIFY_IMPORTANT, verify: true}).catch(() => null);
  go.disabled = false;
  if (!r?.ok) {
    say(r?.error || '网络不稳定，请重试。', true);
    if (r?.need_secret) { f.querySelector('.bot-secret').hidden = false; go.textContent = '连接'; f.secret.focus(); }
    return;
  }
  toast(`${label}群已连接，请到群里查看确认消息`, 'ok');
  loadBots();
}, true);
notifyPrefsBody.addEventListener('click', async e => {
  const kind = e.target.closest('[data-bot-kind]');
  if (kind) return openBotForm(kind.dataset.botKind);
  const li = e.target.closest('[data-bot]'); if (!li) return;
  const id = li.dataset.bot, b = e.target;
  try {
    let r;
    if (b.closest('[data-bot-test]')) { b.disabled = true; r = await api(`/api/channels/${id}/test`, {}); toast(r.ok && r.sent ? '测试消息已发送' : (r.detail || r.error || '发送失败'), r.ok && r.sent ? 'ok' : 'bad'); }
    else if (b.closest('[data-bot-toggle]')) r = await api(`/api/channels/${id}`, {enabled: b.dataset.botToggle === 'on'});
    else if (b.closest('[data-bot-del]')) { if (!confirm('删除这个群机器人？之后的提醒不再发到这个群。')) return; r = await api(`/api/channels/${id}/delete`, {}); }
    else return;
    if (r && !r.ok) throw Error(r.error || '操作失败，请稍后重试');
    loadBots();
  } catch (err) { toast(err.message, 'bad'); }
});

/* 外部消息里的“在 TeamAgent 中处理”：#signal-<编号> / #brief-<编号>；Studio 提醒行：#task- / #rework- / #contract-。未登录时先记下，登录后再定位到原来的提醒。 */
const HASH_TARGET = 'tm_hash_target';
if (/^#(signal|brief|task|rework|contract|daily|handover|prep)-\d+$/.test(location.hash) || /^#twin-claim-\d+$/.test(location.hash)) sessionStorage.setItem(HASH_TARGET, location.hash);
async function openHashTarget() {
  const h = sessionStorage.getItem(HASH_TARGET); if (!h || !ME) return;
  sessionStorage.removeItem(HASH_TARGET);
  const [kind, id] = h.slice(1).split('-');
  if (kind === 'brief') return openBrief(Number(id));
  if (kind !== 'signal') return openNotifyTarget(`/app?project=${encodeURIComponent(new URLSearchParams(location.search).get('project') || PROJECT_ID)}${h}`);   // Studio 提醒行直接打开任务 / 退回详情 / 约定对比
  const r = await api(`/api/signals/${id}/open`);
  if (!r.ok) { toast(r.error || '没有找到这条提醒', 'bad'); return; }
  openNotifyTarget(r.link);
}
const resumeNotifyTargetBase = resumeNotifyTarget;
resumeNotifyTarget = function () {
  resumeNotifyTargetBase();
  openHashTarget().catch(() => {});
};

/* 第 16 步：邮件提醒。邮箱验证后才接收；按类型选择哪些提醒另发邮件；网站管理员未配置发信邮箱时整体不可用并说明原因。 */
async function loadEmailPrefs() {
  const [r, p] = await Promise.all([api('/api/me/email'), Promise.resolve(notifyState.prefs)]);
  if (!r.ok || !p) return;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'email-settings';
  const types = p.types.filter(t => !['channel_disabled', 'digest'].includes(t.key));
  host.innerHTML = `<h3>邮件提醒</h3><p class="set-scope">重要提醒另发一份到你的邮箱，可随时退订。</p>
    ${!r.available ? `<p role="status">${esc(r.reason)}</p>` : !r.has_account ? '<p class="sub">用登录码进入的成员没有账号，无法绑定邮箱。请用账号登录后再设置。</p>' : `
    <form id="email-form"><div class="row"><div class="f"><label class="lb" for="em-addr">接收提醒的邮箱</label><input id="em-addr" name="email" type="email" value="${esc(r.email)}" autocomplete="email"></div>
      <div class="f"><span class="lb">状态</span><b class="${r.verified ? 'ok' : 'warn'}">${r.email ? (r.verified ? '已验证' : '未验证，验证后才会接收') : '未填写'}</b></div></div>
      <div class="row"><button class="btn ghost" type="submit" data-email-step="send">发送验证码</button>
        <input name="code" inputmode="numeric" maxlength="6" placeholder="6 位验证码" aria-label="验证码"><button class="btn ghost" type="submit" data-email-step="verify">验证</button></div>
      <b class="np-title">哪些提醒另发邮件</b>${notifyPicker('email_type', types, types.map(t => t.key).filter(k => p.effective.email_types?.[k]), {none: true, disabled: !r.verified})}
      <div class="row"><button class="btn" type="submit" data-email-step="types" ${r.verified ? '' : 'disabled'}>保存邮件提醒</button></div>
      <p class="sub" role="status" data-email-msg></p></form>`}`;
  notifyPrefsBody.querySelector('#email-settings')?.remove();
  notifyPrefsBody.querySelector('section')?.after(host);
  const addr = host.querySelector('#em-addr'), stat = addr?.closest('.row')?.querySelector('b');
  const syncStat = () => { if (!addr || !stat) return; const v = addr.value.trim(); if (v && v !== (r.email || '')) { stat.textContent = '未保存，点“发送验证码”后保存'; stat.className = 'warn'; } };
  addr?.addEventListener('input', syncStat); setTimeout(syncStat, 300);   /* 浏览器自动填充后也同步状态 */
}
registerNotifySection({id: 'loadEmailPrefs', card: 'email-settings', title: '邮件提醒', order: 20, group: 'channels', load: loadEmailPrefs});
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'email-form') return;
  e.preventDefault(); e.stopImmediatePropagation();
  const f = e.target, msg = f.querySelector('[data-email-msg]'), step = e.submitter?.dataset.emailStep;
  try {
    let r;
    if (step === 'send') r = await api('/api/me/email', {email: f.email.value.trim()});
    else if (step === 'verify') r = await api('/api/me/email/verify', {code: f.code.value.trim()});
    else r = await api('/api/notify/prefs', {email_types: Object.fromEntries([...f.querySelectorAll('input[name=email_type]')].map(x => [x.value, x.checked]))});
    if (!r.ok) throw Error(r.error || '操作失败，请稍后重试');
    msg.classList.remove('bad');
    msg.textContent = step === 'send' ? '验证码已发送，10 分钟内有效。' : step === 'verify' ? '邮箱已验证。' : '邮件提醒已保存。';
    if (step !== 'send') loadNotifyPrefs();
  } catch (err) { msg.textContent = err.message; msg.classList.add('bad'); }
}, true);

/* 第 17 步：约定对比、退回详情与修改建议（成员侧提醒的“查看”目标） */
async function openContractDiff(id) {
  const r = await api(`/api/contracts/${id}/diff`);
  if (!r.ok) { toast(r.error || '暂时无法打开这项约定，请稍后刷新', 'bad'); return; }
  const fmt = v => Array.isArray(v) ? v.join('\n') : String(v ?? '');
  const rows = Object.keys(r.labels).map(k => {
    const changed = r.changed.includes(k);
    return `<section class="diff-field${changed ? ' changed' : ''}"><h3>${esc(r.labels[k])}${changed ? '（已修改）' : ''}</h3>
      ${r.previous && changed ? `<p class="sub">上一版本（v${r.previous.version}）</p><pre class="diff-old">${esc(fmt(r.previous[k]))}</pre>` : ''}
      <p class="sub">当前版本（v${r.current.version}）</p><pre>${esc(fmt(r.current[k]))}</pre></section>`;
  }).join('');
  briefDialog.innerHTML = `<h2>约定对比：${esc(r.current.title)}</h2>
    <p class="sub">${r.previous ? `改了 ${r.changed.length ? r.changed.map(k => esc(r.labels[k])).join('、') : '措辞'}。请按新版本核对你的任务。` : '没有找到上一版本，只显示当前内容。'}</p>
    ${rows}<div class="row">${r.current.task_id ? `<button type="button" class="btn ghost" data-brief-link="/app?project=${encodeURIComponent(PROJECT_ID)}#task-${r.current.task_id}">打开上游任务</button>` : ''}<button type="button" class="btn ghost" data-brief-close>关闭</button></div>`;
  if (!briefDialog.open) briefDialog.showModal();
}
async function openRework(id) {
  briefDialog.innerHTML = '<h2>退回详情</h2><p class="sub">正在读取未通过的验收项和修改建议…</p>';
  if (!briefDialog.open) briefDialog.showModal();
  const r = await api(`/api/tasks/${id}/rework-advice`);
  if (!r.ok) { briefDialog.innerHTML = `<h2>退回详情</h2><p class="sub">${esc(r.error || '暂时无法读取退回详情，请稍后再试')}</p><div class="row"><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`; return; }
  const items = r.items.length ? `<ul class="brief-list">${r.items.map(x => `<li><b>${esc(x.criterion)}</b>${x.evidence ? `<span class="sub">${esc(x.evidence)}</span>` : ''}${x.fix ? `<span class="sub">建议：${esc(x.fix)}</span>` : ''}</li>`).join('')}</ul>` : '<p class="sub">审核没有列出具体的验收项，请参考审核意见。</p>';
  const advice = r.advice ? `<div class="brief-text">${esc(r.advice).replace(/\n/g, '<br>')}</div>`
    : `<p class="sub">${r.advice_state === 'pending' ? 'AI 修改建议正在生成，稍后重新打开即可看到。' : '这次没有生成 AI 修改建议，请按上面的验收项修改。'}</p>`;
  briefDialog.innerHTML = `<h2>退回详情</h2>${r.summary ? `<p>审核意见：${esc(r.summary)}</p>` : ''}
    <h3>没有通过的验收项</h3>${items}<h3>AI 修改建议</h3>${advice}
    <div class="row"><button type="button" class="btn" data-brief-link="/app?project=${encodeURIComponent(PROJECT_ID)}#task-${id}">去修改并再次提交</button><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`;
}

/* 第 18 步：日报草稿（只有本人可见；不会自动发出，只有点“发到团队对话”才发送）与今日计划、日报的时间设置 */
const DAILY_SOURCE = {model: 'AI 整理', template: '模板整理（模型暂不可用）'};
async function openDailyReport(id) {
  const r = await api(`/api/me/daily/reports/${id}`);
  if (!r.ok) { toast(r.error || '暂时无法打开这份日报草稿', 'bad'); return; }
  const d = r.report, sent = d.state === 'sent';
  briefDialog.innerHTML = `<h2>日报草稿 · ${esc(d.day)}</h2><p class="sub">${esc(DAILY_SOURCE[d.source] || '')} · 只有你能看到${sent ? ' · 已发到团队对话' : ''}</p>
    <form id="daily-form"><label class="lb" for="daily-text">内容（可以先修改）</label><textarea id="daily-text" name="text" rows="10">${esc(d.text)}</textarea>
    <div class="row"><button class="btn" type="submit" data-daily-send>发到团队对话</button><button class="btn ghost" type="button" data-daily-save>只保存</button>
    <button class="btn ghost" type="button" data-brief-close>不发，关闭</button></div><p class="sub" role="status" data-daily-msg>点“发到团队对话”才会发送到当前项目的团队对话；不发也没关系。</p></form>`;
  briefDialog.dataset.daily = String(id);
  if (!briefDialog.open) briefDialog.showModal();
}
briefDialog.addEventListener('click', async e => {
  const save = e.target.closest('[data-daily-save]');
  if (!save) return;
  const id = briefDialog.dataset.daily, msg = briefDialog.querySelector('[data-daily-msg]');
  const r = await api(`/api/me/daily/reports/${id}`, {text: briefDialog.querySelector('#daily-text').value});
  msg.textContent = r.ok ? '已保存，没有发送。' : (r.error || '保存失败，请稍后再试');
});
briefDialog.addEventListener('submit', async e => {
  if (e.target.id !== 'daily-form') return;
  e.preventDefault();
  const btn = e.target.querySelector('[data-daily-send]'), msg = e.target.querySelector('[data-daily-msg]');
  btn.disabled = true;
  const r = await api(`/api/me/daily/reports/${briefDialog.dataset.daily}/send`, {text: e.target.text.value});
  btn.disabled = false;
  if (!r.ok) { msg.textContent = r.error || '发送失败，请稍后再试'; return; }
  briefDialog.close(); toast('日报已发到团队对话', 'ok');
});
async function loadDailySettings() {
  if (!featureOn('proactive')) return;   /* 第 05 段 */
  const r = await api('/api/me/daily/settings');
  if (!r.ok) return;
  const p = r.settings.plan, d = r.settings.report;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'daily-settings';
  host.innerHTML = `<h3>今日计划与日报草稿</h3><p class="set-scope">工作日按时生成，只有你能看到，不会自动发出。</p>
    <form id="daily-settings-form">
      <div class="set-line"><label class="check-field"><input type="checkbox" name="plan_on" ${p.on ? 'checked' : ''}> 今日计划</label><input name="plan_at" type="time" aria-label="今日计划生成时间" value="${esc(p.at)}"></div>
      <div class="set-line"><label class="check-field"><input type="checkbox" name="report_on" ${d.on ? 'checked' : ''}> 日报草稿</label><input name="report_at" type="time" aria-label="日报草稿生成时间" value="${esc(d.at)}"></div>
    <div class="row"><button class="btn" type="submit">保存</button><button class="btn ghost" type="button" data-daily-now>现在生成日报草稿</button></div>
    <p class="sub" role="status" data-daily-set-msg></p></form>`;
  notifyPrefsBody.querySelector('#daily-settings')?.remove();
  notifyPrefsBody.appendChild(host);
}
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'daily-settings-form') return;
  e.preventDefault();
  const f = e.target, msg = f.querySelector('[data-daily-set-msg]');
  const r = await api('/api/me/daily/settings', {plan: {on: f.plan_on.checked, at: f.plan_at.value}, report: {on: f.report_on.checked, at: f.report_at.value}});
  msg.textContent = r.ok ? '已保存' : (r.error || '保存失败，请稍后再试');
});
notifyPrefsBody.addEventListener('click', async e => {
  const btn = e.target.closest('[data-daily-now]');
  if (!btn) return;
  btn.disabled = true;
  const r = await api('/api/me/daily/reports/generate', {});
  btn.disabled = false;
  if (!r.ok) { notifyPrefsBody.querySelector('[data-daily-set-msg]').textContent = r.error || '暂时无法生成，请稍后再试'; return; }
  openDailyReport(r.id);
});
registerNotifySection({id: 'loadDailySettings', card: 'daily-settings', title: '今日计划与日报草稿', order: 30, group: 'proactive', feature: 'proactive', load: loadDailySettings});

/* 第 19 步：组织。顶栏菜单里的“组织”入口只对有组织角色的账号显示；团队设置 → 账号与团队里由团队所有者决定是否加入组织。 */
async function loadOrgEntry() {
  if (!featureOn('org_view')) { document.getElementById('org-link')?.remove(); return; }   /* 第 05 段：智能组织关闭时不加载 */
  const menu = document.querySelector('header.top .compact-menu .menu-items');
  if (!menu || document.getElementById('org-link')) return;
  try {
    const r = await api('/api/orgs');
    if (!r.ok || !r.orgs?.length) return;
    const a = document.createElement('a');
    a.id = 'org-link'; a.className = 'btn ghost'; a.href = '/org'; a.textContent = '智能组织';
    menu.prepend(a);
  } catch { /* 没有账号会话时不显示 */ }
}
async function loadTeamOrg() {
  if (!featureOn('org_view')) return;   /* 第 05 段 */
  const host = document.getElementById('teamDialog');
  if (!host) return;
  const r = await api('/api/team/org');
  if (!r.ok) return;
  let card = document.getElementById('team-org-card');
  if (!card) { card = document.createElement('section'); card.id = 'team-org-card'; card.className = 'set-card'; host.appendChild(card); }
  card.innerHTML = `<h3>组织</h3><p class="set-scope">作用对象：整个团队。加入组织后，组织只能只读查看：${r.shares.map(esc).join('、')}；看不到：${r.never.map(esc).join('、')}。</p>
    ${r.org ? `<p>已加入组织「${esc(r.org.name)}」。</p>${r.owner ? '<button type="button" class="btn ghost" data-org-leave>退出组织</button><span class="sub">退出后组织立即无法再读取本团队的数据。</span>' : ''}`
      : '<p class="sub">本团队没有加入组织，行为与以前完全一样。</p>'}
    ${r.owner && !r.org ? `<p class="sub">团队编号（发给组织所有者用于邀请）：<code>${esc(r.team_id)}</code></p>` : ''}
    ${r.invites.map(i => `<div class="row"><span>组织「${esc(i.name)}」邀请本团队加入</span><button type="button" class="btn" data-org-decide="${i.id}:accept">同意加入</button><button type="button" class="btn ghost" data-org-decide="${i.id}:decline">拒绝</button></div>`).join('')}
    <div data-goal-requests></div><p class="sub" role="status" data-org-msg></p>`;
  if (!r.org) return;
  const q = await api('/api/team/goal-requests');
  const KIND = {project: '创建目标项目', support: '协助请求', scope: '评估缩小范围'};
  const pending = (q.items || []).filter(x => x.state === 'pending');
  card.querySelector('[data-goal-requests]').innerHTML = pending.length ? `<h4>组织的请求（同意前不产生任何改动）</h4>${pending.map(x => `<div class="row"><span>目标「${esc(x.goal)}」：${KIND[x.kind] || '请求'}${x.payload.name ? `「${esc(x.payload.name)}」` : ''}${x.payload.note ? ` — ${esc(x.payload.note)}` : ''}</span>${r.owner || ME.role === 'admin' ? `<button type="button" class="btn" data-goal-req="${x.id}:accept">同意</button><button type="button" class="btn ghost" data-goal-req="${x.id}:decline">拒绝</button>` : ''}</div>`).join('')}` : '';
}
document.addEventListener('click', async e => {
  const req = e.target.closest('[data-goal-req]');
  if (req) { const [id, action] = req.dataset.goalReq.split(':'); const r = await api(`/api/team/goal-requests/${id}/${action}`, {}); if (!r.ok) toast(r.error || '操作失败，请稍后再试', 'bad'); else loadTeamOrg(); return; }
  const decide = e.target.closest('[data-org-decide]'), leave = e.target.closest('[data-org-leave]');
  if (!decide && !leave) return;
  if (leave && !confirm('退出后组织立即无法读取本团队的数据，确定退出吗？')) return;
  const [id, action] = decide ? decide.dataset.orgDecide.split(':') : [];
  const r = await api(leave ? '/api/team/org/leave' : `/api/team/org/invites/${id}/${action}`, {});
  if (!r.ok) { document.querySelector('[data-org-msg]').textContent = r.error || '操作失败，请稍后再试'; return; }
  loadTeamOrg();
});
const resumeNotifyTargetOrg = resumeNotifyTarget;
resumeNotifyTarget = function () {
  resumeNotifyTargetOrg();
  loadOrgEntry();
  loadTeamOrg().catch(() => {});
};

/* 第 21 步：AI 工作分身。只有本人能看准备包、预检结果和交接草稿；认领、提交、发出交接都要本人点确认。 */
async function openPrep(tid) {
  const r = await api(`/api/tasks/${tid}/prep`);
  if (!r.ok) { toast(r.error || '暂时无法打开准备包', 'bad'); return; }
  const p = r.prep;
  briefDialog.innerHTML = `<h2>开工准备包 · ${esc(p.task.title)}</h2><p class="sub">${p.source === 'model' ? 'AI 工作分身整理' : '规则整理（模型暂不可用或已达今日上限）'} · 只有你能看到</p>
    <div class="brief-text">${esc(p.text).replace(/\n/g, '<br>')}</div>
    <div class="row"><button type="button" class="btn ghost" data-twin-precheck="${tid}">交付前自审</button><button type="button" class="btn ghost" data-brief-link="/app?project=${encodeURIComponent(PROJECT_ID)}#task-${tid}">打开任务</button><button type="button" class="btn ghost" data-brief-close>关闭</button></div><div data-twin-out></div>`;
  if (!briefDialog.open) briefDialog.showModal();
}
async function runPrecheck(tid) {
  const out = briefDialog.querySelector('[data-twin-out]') || briefDialog;
  out.innerHTML = '<p class="sub">正在按验收条件逐项预检…</p>';
  const r = await api(`/api/tasks/${tid}/precheck`, {});
  if (!r.ok) { out.innerHTML = `<p class="bad">${esc(r.error || '暂时无法预检')}</p>`; return; }
  out.innerHTML = `<h3>交付前自审（${r.risky} 项可能不通过）</h3><ul class="brief-list">${r.items.map(x => `<li><b class="${x.verdict === 'risk' ? 'warn' : 'ok'}">${x.verdict === 'risk' ? '可能不通过' : '看起来满足'}</b> ${esc(x.criterion)}<span class="sub">${esc(x.reason)}</span></li>`).join('')}</ul><p class="sub">${esc(r.note)}</p>`;
}
async function openHandover(id) {
  const r = await api(`/api/twin/handovers/${id}`);
  if (!r.ok) { toast(r.error || '没有找到这份交接说明', 'bad'); return; }
  const h = r.handover, mine = h.member_id === ME.id;
  briefDialog.innerHTML = `<h2>交接说明</h2><p class="sub">${h.state === 'sent' ? '已发出' : '草稿，只有你能看到；确认后才会发出'}</p>
    ${mine && h.state !== 'sent' ? `<form id="handover-form"><textarea name="text" rows="10" aria-label="交接说明">${esc(h.text)}</textarea>
      <label class="lb" for="handover-to">发给</label><select id="handover-to" name="to">${(O?.members || []).filter(m => m.id !== ME.id && ['admin', 'member'].includes(m.role)).map(m => `<option value="${m.id}">${esc(m.name)}</option>`).join('')}</select>
      <div class="row"><button class="btn" type="submit">确认发出</button><button type="button" class="btn ghost" data-brief-close>先不发</button></div><p class="sub" role="status" data-handover-msg></p></form>`
      : `<div class="brief-text">${esc(h.text).replace(/\n/g, '<br>')}</div><div class="row"><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`}`;
  briefDialog.dataset.handover = String(id);
  if (!briefDialog.open) briefDialog.showModal();
}
briefDialog.addEventListener('click', e => { const b = e.target.closest('[data-twin-precheck]'); if (b) runPrecheck(Number(b.dataset.twinPrecheck)); });
briefDialog.addEventListener('submit', async e => {
  if (e.target.id !== 'handover-form') return;
  e.preventDefault();
  const f = e.target, r = await api(`/api/me/twin/handover/${briefDialog.dataset.handover}/send`, {text: f.text.value, to_member: Number(f.to.value)});
  if (!r.ok) { f.querySelector('[data-handover-msg]').textContent = r.error || '发送失败，请稍后再试'; return; }
  briefDialog.close(); toast('交接说明已发出', 'ok');
});
async function loadTwinSettings() {
  if (!featureOn('org_view')) { document.getElementById('twin-settings')?.remove(); return; }   /* 第 31 步：智能组织关闭时不加载 */
  const r = await api('/api/me/twin');
  if (!r.ok) throw Error(r.error || '读取失败');
  const s = r.settings;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'twin-settings';
  const box = (k, label) => `<label class="check-field"><input type="checkbox" name="${k}" ${s[k] ? 'checked' : ''}> ${label}</label>`;
  host.innerHTML = `<h3>AI 工作分身</h3><p class="set-scope">产出只有你能看到，认领、提交和发出交接都要你确认。</p>
    <form id="twin-form"><div class="row">${box('prep', '开工准备包')}${box('claim', '认领建议')}${box('precheck', '交付前自审')}${box('handover', '交接说明')}</div>
      <div class="set-line"><span>每天最多调用模型<small>今天已用 ${r.calls_today} 次，用完后改用规则整理</small></span><input name="daily_calls" type="number" min="0" max="200" aria-label="每天最多调用模型次数" value="${s.daily_calls}"></div>
      <div class="row"><button class="btn" type="submit">保存</button><button class="btn ghost" type="button" data-twin-handover>生成交接说明</button></div><p class="sub" role="status" data-twin-msg></p></form>
    ${r.suggestions.length ? `<h4>认领建议（确认后才认领）</h4>${r.suggestions.map(x => `<div class="row"><span>「${esc(x.title)}」${esc(x.reason)}</span><button type="button" class="btn" data-twin-claim="${x.id}:accept">确认认领</button><button type="button" class="btn ghost" data-twin-claim="${x.id}:dismiss">忽略</button></div>`).join('')}` : ''}
    ${r.preps.length ? `<h4>开工准备包</h4>${r.preps.map(x => `<button type="button" class="btn ghost" data-prep="${esc(PROJECT_ID)}:${x.task_id}">${esc(x.title || '任务 #' + x.task_id)}</button>`).join('')}` : ''}
    ${ME.role === 'admin' ? `<form id="twin-quota-form" class="set-line"><span>全团队每天合计<small>今天已用 ${r.team_calls_today} 次</small></span><input name="quota" type="number" min="0" max="5000" aria-label="全团队每天合计次数" value="${r.team_quota}"><button class="btn ghost" type="submit">保存团队额度</button></form>` : ''}`;
  placeOrgCard(host);
}
function openTwinSettings() { location.hash = 'team-settings/org'; setTimeout(() => document.getElementById('twin-settings')?.scrollIntoView(), 300); }
orgPrefsBody.addEventListener('submit', async e => {
  const f = e.target;
  if (f.id !== 'twin-form' && f.id !== 'twin-quota-form') return;
  e.preventDefault();
  const r = f.id === 'twin-form'
    ? await api('/api/me/twin/settings', {prep: f.prep.checked, claim: f.claim.checked, precheck: f.precheck.checked, handover: f.handover.checked, daily_calls: Number(f.daily_calls.value)})
    : await api('/api/twin/team-quota', {quota: Number(f.quota.value)});
  toast(r.ok ? '已保存' : (r.error || '保存失败，请稍后再试'), r.ok ? 'ok' : 'bad');
});
document.addEventListener('click', async e => {
  const prep = e.target.closest('[data-prep]');
  if (prep) { const [, tid] = prep.dataset.prep.split(':'); document.querySelector('dialog.workspace-todo[open]')?.close(); openPrep(Number(tid)); return; }
  const claim = e.target.closest('[data-twin-claim]');
  if (claim) {
    const [id, action] = claim.dataset.twinClaim.split(':');
    const r = await api(`/api/me/twin/suggestions/${id}/${action}`, {});
    toast(r.ok ? (action === 'accept' ? '已认领' : '已忽略') : (r.error || '操作失败，请稍后再试'), r.ok ? 'ok' : 'bad');
    loadTwinSettings(); return;
  }
  if (e.target.closest('[data-twin-handover]')) {
    const r = await api('/api/me/twin/handover', {});
    if (!r.ok) { toast(r.error || '暂时无法生成交接说明', 'bad'); return; }
    openHandover(r.id);
  }
});
registerNotifySection({id: 'loadTwinSettings', card: 'twin-settings', title: 'AI 工作分身', order: 40, group: 'org', feature: 'org_view', load: loadTwinSettings});
/* 任务详情：本人负责的任务显示“开工准备包 / 交付前自审” */
const timelineDetailBase = timelineDetail;
timelineDetail = function () {
  timelineDetailBase();
  const box = document.getElementById('timeline-task'), task = O?.tasks.find(t => t.id === timelineTask);
  box?.querySelector('[data-twin-tools]')?.remove();
  if (!box || !task || task.assignee !== ME.id || ['done', 'cancelled'].includes(task.status)) return;
  const tools = document.createElement('div');
  tools.className = 'row'; tools.dataset.twinTools = '';
  tools.innerHTML = `<button type="button" class="btn ghost" data-prep="${esc(PROJECT_ID)}:${task.id}">开工准备包</button>`;
  box.appendChild(tools);
};
window.addEventListener('hashchange', () => {
  const m = location.hash.match(/^#(prep|handover)-(\d+)$/);
  if (m) openNotifyTarget(`/app?project=${encodeURIComponent(PROJECT_ID)}${location.hash}`);
});

/* 第 22 步：AI 效能与贡献报告。所有者和管理员导出整个团队；普通成员只能导出自己的部分（服务端判断）。 */
async function downloadReport(fmt, kind) {
  const res = await fetch(`/api/reports/team?format=${fmt}&kind=${kind}`, {headers: {Authorization: 'Bearer ' + TOKEN, 'X-Project-ID': PROJECT_ID}});
  if (!res.ok) { const d = await res.json().catch(() => null); toast(d?.error || `导出失败（${res.status}），请稍后再试`, 'bad'); return; }
  const url = URL.createObjectURL(await res.blob()), a = document.createElement('a');
  a.href = url; a.download = `${kind === 'ai_usage' ? 'AI使用说明' : 'AI效能与贡献报告'}.${fmt}`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function loadReportCard() {
  if (!featureOn('org_view')) { document.getElementById('report-card')?.remove(); return; }   /* 第 31 步：智能组织关闭时不加载 */
  const lead = ME.role === 'admin';
  const s = lead ? await api('/api/reports/settings') : null;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'report-card';
  host.innerHTML = `<h3>AI 效能与贡献报告</h3><p class="set-scope">${lead ? '汇总整个团队' : '只包含你自己的部分'}，只陈述数据，不评分、不排名。</p>
    <div class="row">${['md:Markdown', 'docx:Word', 'pdf:PDF'].map(x => { const [f, n] = x.split(':'); return `<button type="button" class="btn ghost" data-report="${f}:report">导出 ${n}</button>`; }).join('')}
      <button type="button" class="btn ghost" data-report="docx:ai_usage">AI 使用说明（Word）</button></div>
    ${lead && s?.ok ? `<label class="check-field"><input type="checkbox" data-report-share ${s.share_individuals ? 'checked' : ''}> 允许组织报告显示成员个人明细（默认只显示团队聚合）</label>` : ''}`;
  placeOrgCard(host);
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-report]');
  if (!b) return;
  const [fmt, kind] = b.dataset.report.split(':');
  downloadReport(fmt, kind);
});
document.addEventListener('change', async e => {
  const box = e.target.closest('[data-report-share]');
  if (!box) return;
  const r = await api('/api/reports/settings', {share_individuals: box.checked});
  toast(r.ok ? '已保存' : (r.error || '保存失败，请稍后再试'), r.ok ? 'ok' : 'bad');
});
registerNotifySection({id: 'loadReportCard', card: 'report-card', title: 'AI 效能与贡献报告', order: 60, group: 'org', feature: 'org_view', load: loadReportCard});

/* 第 34 步：智能组织指标（视图首屏，仅管理员）。每个数字可展开分子、分母与明细；不排名、不做个人绩效。 */
const ORG_METRIC_STATE = {period: 'week', view: 'real', open: ''};
/* 展示顺序、单位和一句话口径；数值与分子分母由服务端计算 */
const ORG_METRICS = [['agent_share', '%', '由 AI 助手完成的任务占比'], ['first_pass', '%', '第一次提交就通过验收'], ['rework_rate', '%', '被退回后重做的任务'],
  ['daa', '', '平均每天有动作的 AI 助手'], ['memory_reuse', ' 次', '团队记忆被任务引用'], ['per_yuan', '', '每花 1 元完成的任务数']];
function orgMetricTile(name, v, [key, unit, hint], min) {
  const has = typeof v.value === 'number', n = Number(v.den ?? v.num) || 0;
  const note = has ? (unit === '%' ? `${v.num} / ${v.den} 个任务` : key === 'daa' ? `统计 ${v.den} 天` : key === 'per_yuan' ? `${v.num} 个任务，花费 ¥${Number(v.den).toFixed(2)}` : hint)
    : n && v.value !== '暂无数据' ? `样本不足，已有 ${key === 'per_yuan' ? v.num : n} / ${min}` : hint;
  const body = `<span class="om-name">${esc(name.replace('（任务/元）', ''))}</span><b class="${has ? '' : 'none'}">${has ? esc(String(v.value)) + unit : '—'}</b><span class="om-note">${esc(note)}${v.missing ? `，缺失 ${esc(String(v.missing))}` : ''}</span>`;
  return v.items.length ? `<button type="button" class="om-tile" data-om-open="${key}" aria-expanded="${ORG_METRIC_STATE.open === key}">${body}</button>` : `<div class="om-tile">${body}</div>`;
}
function orgMetricDetail(r) {
  const v = r.metrics[ORG_METRIC_STATE.open];
  if (!v?.items.length) return '';
  const line = x => x.title ? `<span>${esc(x.title)}</span><span class="sub">#${esc(String(x.task))}</span>` : x.day ? `<span>${esc(x.day)}</span><span class="sub">${esc(String(x.agents))} 个 AI 助手</span>`
    : `<span>${x.task_id ? `任务 #${esc(String(x.task_id))} 引用了记忆 #${esc(String(x.memory_id))}` : `记忆 #${esc(String(x.memory_id ?? ''))}`}</span><span class="sub">${x.ts ? esc(notifyAgo(x.ts)) : ''}</span>`;
  return `<div class="om-detail"><h4>${esc(r.names[ORG_METRIC_STATE.open])}明细</h4><ul>${v.items.slice(0, 50).map(x => `<li>${line(x)}</li>`).join('')}</ul></div>`;
}
let orgMetricData = null;
function renderOrgMetrics(r) {
  orgMetricData = r;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'org-metrics';
  const none = Object.values(r.metrics).every(v => typeof v.value !== 'number');
  host.innerHTML = `<div class="om-head"><div><h3>智能组织指标</h3><p class="set-scope">整个团队的汇总，不做个人排名。${none ? `完成 ${r.min_sample} 个任务后开始显示比例。` : ''}</p></div>
      <div class="om-tools"><div class="om-seg" role="group" aria-label="统计周期">${[['day', '日'], ['week', '周'], ['month', '月']].map(([v, l]) => `<button type="button" data-om-period="${v}" aria-pressed="${ORG_METRIC_STATE.period === v}">${l}</button>`).join('')}</div>
      <select data-om="view" aria-label="数据范围">${[['real', '真实数据'], ['synthetic', '合成演示']].map(([v, l]) => `<option value="${v}" ${ORG_METRIC_STATE.view === v ? 'selected' : ''}>${l}</option>`).join('')}</select></div></div>
    <div class="om-grid">${ORG_METRICS.filter(([k]) => r.metrics[k]).map(m => orgMetricTile(r.names[m[0]], r.metrics[m[0]], m, r.min_sample)).join('')}</div>${orgMetricDetail(r)}
    <div class="om-foot"><span>导出</span><button type="button" data-om-export="csv">CSV</button><button type="button" data-om-export="md">Markdown</button></div>`;
  placeOrgCard(host);
}
async function loadOrgMetrics() {
  if (!featureOn('org_view') || ME?.role !== 'admin') { document.getElementById('org-metrics')?.remove(); return; }
  const {period, view} = ORG_METRIC_STATE, r = await api('/api/org-metrics?' + new URLSearchParams({period, view}));
  if (!r.ok) throw Error(r.error || '指标读取失败');
  renderOrgMetrics(r);
}
document.addEventListener('click', e => {
  const p = e.target.closest('[data-om-period]'), t = e.target.closest('[data-om-open]');
  if (p) { ORG_METRIC_STATE.period = p.dataset.omPeriod; loadOrgMetrics().catch(() => toast('暂时没有读取到指标，请稍后再试', 'bad')); }
  if (t && orgMetricData) {
    const k = t.dataset.omOpen;
    ORG_METRIC_STATE.open = ORG_METRIC_STATE.open === k ? '' : k;
    renderOrgMetrics(orgMetricData);
    document.querySelector(`[data-om-open="${k}"]`)?.focus({preventScroll: true});
  }
});
document.addEventListener('change', e => {
  const s = e.target.closest('[data-om]');
  if (!s) return;
  ORG_METRIC_STATE[s.dataset.om] = s.value;
  loadOrgMetrics().catch(() => {});
});
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-om-export]');
  if (!b) return;
  const fmt = b.dataset.omExport, q = new URLSearchParams({period: ORG_METRIC_STATE.period, view: ORG_METRIC_STATE.view, format: fmt});
  const res = await fetch('/api/org-metrics?' + q, {headers: {Authorization: 'Bearer ' + TOKEN, 'X-Project-ID': PROJECT_ID}});
  if (!res.ok) { toast(`导出失败（${res.status}），请稍后再试`, 'bad'); return; }
  const url = URL.createObjectURL(await res.blob()), a = document.createElement('a');
  a.href = url; a.download = `智能组织指标.${fmt}`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
registerNotifySection({id: 'loadOrgMetrics', card: 'org-metrics', title: '智能组织指标', order: 10, group: 'org', feature: 'org_view', load: loadOrgMetrics});

/* 第 33 步：推荐执行者（仅管理员）。只给建议，逐项点“确认改派”才生效，走现有改派接口，owns/依赖/租约规则不变。 */
async function loadCandidateCard() {
  if (!featureOn('org_view') || ME?.role !== 'admin') { document.getElementById('candidate-card')?.remove(); return; }
  const r = await api('/api/admin/candidates');
  if (!r.ok) throw Error(r.error || '读取失败');
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'candidate-card';
  /* 推荐的人就是现在的负责人时不用换，不显示 */
  const items = (r.items || []).filter(x => x.recommended && O?.tasks.find(t => t.id === x.task)?.assignee !== x.recommended.member_id);
  host.innerHTML = `<h3>推荐执行者</h3><p class="set-scope">还没开始的任务里，有更合适的人选时列在这里，确认后才会换人。</p>
    ${items.length ? `<ul class="agent-list">${items.map(x => `<li class="agent-item"><div class="agent-main"><p><b>${esc(x.title || `任务 #${x.task}`)}</b></p>
      <p class="sub">推荐 ${esc(x.reason)}${x.alternates.length ? `；备选 ${x.alternates.map(a => esc(a.label)).join('、')}` : ''}</p></div>
      <button type="button" class="btn ghost" data-cand-apply="${x.task}:${x.recommended.member_id}">换给${x.recommended.type === 'agent' ? '它' : ' ' + esc(x.recommended.label)}</button></li>`).join('')}</ul>`
      : '<p class="sub">现有分工已经合适，没有需要换人的任务。</p>'}`;
  placeOrgCard(host);
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-cand-apply]');
  if (!b) return;
  const [tid, mid] = b.dataset.candApply.split(':').map(Number);
  b.disabled = true;
  const r = await api(`/api/tasks/${tid}/reassign`, {assignee: mid, note: '按推荐确认换人'});
  if (!r.ok) { toast(r.error || '换人失败，请稍后再试', 'bad'); b.disabled = false; return; }
  toast('已换人', 'ok');
  loadCandidateCard().catch(() => {});
});
registerNotifySection({id: 'loadCandidateCard', card: 'candidate-card', title: '推荐执行者', order: 30, group: 'org', feature: 'org_view', load: loadCandidateCard});

/* 第 32 步：智能体身份卡与履历（智能组织视图内）。数据全部来自 /api/agents/cards，履历由服务端从原始记录汇总。 */
const AGENT_STATUS = {active: '启用', paused: '已暂停'};
async function loadAgentCards() {
  if (!featureOn('org_view')) { document.getElementById('agent-cards')?.remove(); return; }
  const r = await api('/api/agents/cards');
  if (!r.ok) throw Error(r.error || '读取失败');
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'agent-cards';
  const pct = v => v == null ? '样本不足' : v + '%';
  const ago = ts => ts ? notifyAgo(ts) : '还没有活动';
  host.innerHTML = `<h3>AI 助手</h3><p class="set-scope">每个助手都有负责人；审核、验收和改权限只能由人完成。</p>
    ${r.agents.length ? `<ul class="agent-list">${r.agents.map(a => `<li class="agent-item" data-agent="${a.id}"><div class="agent-main"><p><b>${esc(a.name)}</b><span class="agent-state ${a.status === 'active' ? 'on' : ''}">${esc(AGENT_STATUS[a.status] || a.status)}</span></p>
      <p class="sub">${esc(a.kind_name)}，${esc(a.owner_name || '未知')} 负责${a.paused_reason ? `，${esc(a.paused_reason)}` : ''}${a.tags.length ? `，擅长 ${a.tags.map(esc).join('、')}` : ''}</p></div>
      <dl class="agent-stats">${[['完成', `${a.resume.done} / ${a.resume.claimed}`], ['一次通过', pct(a.resume.first_pass_rate)], ['花费', `¥${Number(a.resume.cost_cny).toFixed(2)}`], ['最近活跃', ago(a.resume.last_active)]].map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>
      ${(a.owner === ME.id || ME.role === 'admin') ? `<button type="button" class="btn ghost" data-agent-toggle="${a.id}:${a.status === 'active' ? 'paused' : 'active'}">${a.status === 'active' ? '暂停' : '重新启用'}</button>` : ''}</li>`).join('')}</ul>`
      : '<p class="sub">还没有 AI 助手。启动本地 Agent 或接入外部编程工具后会自动出现。</p>'}`;
  placeOrgCard(host);
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-agent-toggle]');
  if (!b) return;
  const [id, status] = b.dataset.agentToggle.split(':');
  b.disabled = true;
  const r = await api(`/api/agents/${Number(id)}`, {status});
  if (!r.ok) { toast(r.error || '操作失败，请稍后再试', 'bad'); b.disabled = false; return; }
  loadAgentCards().catch(() => {});
});
registerNotifySection({id: 'loadAgentCards', card: 'agent-cards', title: 'AI 助手', order: 20, group: 'org', feature: 'org_view', load: loadAgentCards});

/* 第 23 步：组织记忆。检索（关键词 + 标签）、来源跳转、负责人审核候选、个人笔记、团队速览。 */
const MEMORY_LEVEL = {team: '团队', org: '组织', personal: '个人笔记'};
function memoryItem(m, review) {
  const src = (m.sources || []).map(s => s.link ? `<a href="${esc(s.link)}" data-brief-link="${esc(s.link)}">${esc(s.label)}</a>` : esc(s.label)).join('；');
  return `<li class="memory-item"><b>${esc(m.title)}</b> <span class="sub">${MEMORY_LEVEL[m.level] || ''}${m.state === 'stale' ? ' · 已过时，权重降低' : ''}${m.tags?.length ? ' · ' + m.tags.map(esc).join('、') : ''} · 引用 ${Number(m.refs || 0)} 次</span>
    <div>${esc(m.body).replace(/\n/g, '<br>')}</div>${src ? `<div class="sub">来源：${src}</div>` : ''}
    ${review ? `<form class="memory-review" data-memory-id="${m.id}">${m.flag ? `<p class="bad">${esc(m.flag)}</p>` : ''}
      <input name="title" value="${esc(m.title)}" aria-label="标题"><textarea name="body" rows="4" aria-label="内容">${esc(m.body)}</textarea>
      <input name="tags" value="${esc((m.tags || []).join('、'))}" aria-label="标签（用顿号分隔）">
      <div class="row"><select name="level" aria-label="层级"><option value="team">存为团队记忆</option>${review === 'org' ? '<option value="org">团队记忆并提议为组织记忆</option>' : ''}</select>
      <button class="btn" type="submit" name="action" value="approve">通过</button><button class="btn ghost" type="submit" name="action" value="discard">丢弃</button></div></form>`
      : `<div class="row"><button type="button" class="btn ghost" data-memory-fb="${m.level}:${m.id}:useful">有用</button><button type="button" class="btn ghost" data-memory-fb="${m.level}:${m.id}:outdated">已过时</button></div>`}</li>`;
}
async function loadMemoryCard() {
  if (!featureOn('org_view')) { document.getElementById('memory-card')?.remove(); return; }   /* 第 05 段 */
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'memory-card';
  host.innerHTML = `<h3>团队记忆</h3><p class="set-scope">经验由负责人审核后进入记忆，个人笔记只有你能看到。请不要写入密钥和隐私。</p>
    <form id="memory-search" class="row"><input name="q" placeholder="关键词" aria-label="关键词"><input name="tag" placeholder="标签" aria-label="标签"><button class="btn ghost" type="submit">检索</button><button class="btn ghost" type="button" data-memory-digest>团队速览</button></form>
    <ul class="brief-list" data-memory-results></ul><div data-memory-candidates></div>
    <details><summary>写一条个人笔记</summary><form id="memory-note"><input name="title" placeholder="标题" aria-label="笔记标题" required><textarea name="body" rows="3" aria-label="笔记内容" required></textarea><input name="tags" placeholder="标签，用顿号分隔" aria-label="笔记标签"><button class="btn" type="submit">保存笔记</button></form></details>
    <p class="sub" role="status" data-memory-msg></p>`;
  placeOrgCard(host);
  await memorySearch('', '');
  if (ME.role === 'admin') {
    const c = await api('/api/memory/candidates');
    if (c.ok && c.items.length) host.querySelector('[data-memory-candidates]').innerHTML = `<h4>待审核（未通过前不会被检索和引用）</h4><ul class="brief-list">${c.items.map(m => memoryItem(m, c.org ? 'org' : 'team')).join('')}</ul>`;
  }
}
async function memorySearch(q, tag) {
  const r = await api(`/api/memory?q=${encodeURIComponent(q)}&tag=${encodeURIComponent(tag)}`);
  const box = document.querySelector('[data-memory-results]');
  if (box) box.innerHTML = r.ok && r.items.length ? r.items.map(m => memoryItem(m)).join('') : '<li class="sub">没有找到相关记忆。换个关键词，或者等负责人审核通过新的候选。</li>';
}
function openMemory() { location.hash = 'team-settings/org'; setTimeout(() => document.getElementById('memory-card')?.scrollIntoView(), 300); }
async function openDigest() {
  const r = await api('/api/memory/digest');
  if (!r.ok) { toast(r.error || '暂时无法打开团队速览', 'bad'); return; }
  briefDialog.innerHTML = `<h2>团队速览</h2><div class="brief-text">${esc(r.text).replace(/\n/g, '<br>')}</div><div class="row"><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`;
  if (!briefDialog.open) briefDialog.showModal();
}
orgPrefsBody.addEventListener('submit', async e => {
  const f = e.target, msg = () => orgPrefsBody.querySelector('[data-memory-msg]');
  if (f.id === 'memory-search') { e.preventDefault(); memorySearch(f.q.value, f.tag.value); return; }
  if (f.id === 'memory-note') {
    e.preventDefault();
    const r = await api('/api/memory/notes', {title: f.title.value, body: f.body.value, tags: f.tags.value});
    msg().textContent = r.ok ? '笔记已保存，只有你能看到' : (r.error || '保存失败，请稍后再试');
    if (r.ok) { f.reset(); memorySearch('', ''); }
    return;
  }
  if (!f.classList.contains('memory-review')) return;
  e.preventDefault();
  const action = e.submitter?.value || 'approve';
  const r = await api(`/api/memory/${f.dataset.memoryId}/review`, {action, title: f.title.value, body: f.body.value, tags: f.tags.value, level: f.level.value});
  msg().textContent = r.ok ? (action === 'discard' ? '已丢弃' : r.proposed_to_org ? '已存为团队记忆，并提交组织管理员审批' : '已存为团队记忆') : (r.error || '操作失败，请稍后再试');
  if (r.ok) loadMemoryCard();
});
document.addEventListener('click', async e => {
  if (e.target.closest('[data-memory-digest]')) { openDigest(); return; }
  const fb = e.target.closest('[data-memory-fb]');
  if (!fb) return;
  const [level, id, kind] = fb.dataset.memoryFb.split(':');
  const r = await api(`/api/memory/${level}/${id}/feedback`, kind === 'outdated' ? {outdated: true} : {useful: true});
  toast(r.ok ? (kind === 'outdated' ? '已标记为已过时，负责人会收到复核提示' : '已记录，谢谢反馈') : (r.error || '操作失败，请稍后再试'), r.ok ? 'ok' : 'bad');
});
registerNotifySection({id: 'loadMemoryCard', card: 'memory-card', title: '团队记忆', order: 50, group: 'org', feature: 'org_view', load: loadMemoryCard});

/* 第 24 步：模型与预算策略。普通成员只读；所有者和管理员可以修改，团队只能在组织允许范围内收紧（服务端判断）。 */
async function loadPolicyCard() {
  if (!featureOn('org_view')) { document.getElementById('policy-card')?.remove(); return; }   /* 第 05 段 */
  const r = await api('/api/policy');
  if (!r.ok) throw Error(r.error || '读取失败');
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'policy-card';
  const t = r.team, e = r.effective, b = r.budget, edit = r.can_edit;
  const pool = [...new Set([...(r.org && r.org.mode === 'only' ? r.org.models : r.upstream_models), ...t.models])];
  const pct = b.budget > 0 ? Math.round(b.ratio * 100) : null;
  host.innerHTML = `<h3>模型与预算策略</h3><p class="set-scope">${r.org?.mode === 'only' ? '组织已限定模型，团队只能进一步收紧。' : ''}范围以外的模型会被直接拒绝。</p>
    <p>当前允许：${e.allowed ? e.allowed.map(esc).join('、') : '不限'}${Object.keys(e.purpose).length ? '；按用途：' + Object.entries(e.purpose).map(([k, v]) => `${esc(r.purposes[k])} ${esc(v)}`).join('、') : ''}</p>
    <p>本月费用 ${b.spent} 元${b.budget > 0 ? ` / 月度预算 ${b.budget} 元（${pct}%）${e.budget_source === 'org' ? '，由组织分配' : ''}` : '，未设置月度预算'}。达到 100% 时：${esc(r.on_full_options[e.on_full])}${e.on_full === 'downgrade' ? `，降级到「${esc(e.downgrade_to)}」` : ''}。</p>
    ${r.tokendance ? `<p class="sub">TokenDance：余额 ${esc(String(r.tokendance.balance ?? '未知'))}，授权限额 ${esc(String(r.tokendance.limit ?? '不限'))}（已用 ${esc(String(r.tokendance.used ?? '未知'))}）。与本团队月度预算两者取先到者${r.first_limit ? `，目前最先到的是「${esc(r.first_limit)}」` : ''}。</p>` : ''}
    ${edit ? `<form id="policy-form">
      <label class="check-field"><input type="radio" name="mode" value="all" ${t.mode !== 'only' ? 'checked' : ''}> 不限（在组织允许范围内）</label>
      <label class="check-field"><input type="radio" name="mode" value="only" ${t.mode === 'only' ? 'checked' : ''}> 仅使用指定模型</label>
      <div class="row">${pool.map(m => `<label class="check-field"><input type="checkbox" name="models" value="${esc(m)}" ${t.models.includes(m) ? 'checked' : ''}> ${esc(m)}</label>`).join('') || '<span class="sub">还没有读到可用的模型列表，请先在「团队模型」里保存模型列表或连接 TokenDance。</span>'}</div>
      <div class="row">${Object.entries(r.purposes).map(([k, label]) => `<div class="f"><label class="lb" for="pp-${k}">${esc(label)}用</label><input id="pp-${k}" name="pp-${k}" list="policy-pool" value="${esc(t.purpose[k] || '')}" placeholder="沿用默认"></div>`).join('')}</div>
      <datalist id="policy-pool">${pool.map(m => `<option value="${esc(m)}">`).join('')}</datalist>
      <div class="row"><div class="f"><label class="lb" for="pol-budget">团队月度预算（元，0 表示不设）</label><input id="pol-budget" name="monthly_budget" type="number" min="0" step="1" value="${t.monthly_budget}"></div>
        <div class="f"><label class="lb" for="pol-full">达到 100% 时</label><select id="pol-full" name="on_full">${Object.entries(r.on_full_options).map(([k, v]) => `<option value="${k}" ${t.on_full === k ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div>
        <div class="f"><label class="lb" for="pol-down">降级到</label><input id="pol-down" name="downgrade_to" list="policy-pool" value="${esc(t.downgrade_to)}"></div></div>
      <div class="row"><button class="btn" type="submit">保存策略</button></div><p class="sub" role="status" data-policy-msg></p></form>` : '<p class="sub">只有团队所有者和管理员可以修改策略。</p>'}`;
  placeOrgCard(host);
}
orgPrefsBody.addEventListener('submit', async e => {
  const f = e.target;
  if (f.id !== 'policy-form') return;
  e.preventDefault();
  const purpose = {};
  f.querySelectorAll('[name^="pp-"]').forEach(x => { if (x.value.trim()) purpose[x.name.slice(3)] = x.value.trim(); });
  const r = await api('/api/policy', {mode: f.mode.value, models: [...f.querySelectorAll('[name="models"]:checked')].map(x => x.value), purpose,
    monthly_budget: Number(f.monthly_budget.value || 0), on_full: f.on_full.value, downgrade_to: f.downgrade_to.value.trim()});
  f.querySelector('[data-policy-msg]').textContent = r.ok ? (r.relay_synced ? '已保存，并已同步到模型服务' : '已保存；模型服务暂未同步，平台仍会按策略拦截') : (r.error || '保存失败，请稍后再试');
  if (r.ok) loadPolicyCard();
});
registerNotifySection({id: 'loadPolicyCard', card: 'policy-card', title: '模型与预算策略', order: 70, group: 'org', feature: 'org_view', load: loadPolicyCard});
