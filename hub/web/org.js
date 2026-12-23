/* 第 19 步：组织驾驶舱（只读）。数据全部来自 /api/orgs/…，服务端已去掉对话原文、代码、文件和密钥。 */
'use strict';
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const RISK = {high: '高', warn: '中', info: '低', none: '无'};
const RANK = {high: 3, warn: 2, info: 1, none: 0};
const TREND = {better: ['好转', 'og-better'], worse: ['恶化', 'og-worse'], flat: ['持平', '']};
let ORG = null, DATA = null, MINE = [];

async function api(path, body) {
  const r = await fetch(path, {method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin',
    headers: body === undefined ? {} : {'Content-Type': 'application/json'}, body: body === undefined ? undefined : JSON.stringify(body)});
  let j = null;
  try { j = await r.json(); } catch { /* 非 JSON */ }
  if (!j?.ok) { const e = Error(j?.error || `请求失败（${r.status}），请稍后刷新`); e.status = r.status; throw e; }
  return j;
}
function show(id) { for (const x of ['og-login', 'og-none', 'og-app']) $(x).hidden = x !== id; }
const day = ts => { if (!ts) return '—'; const d = new Date(ts * 1000); return `${d.getMonth() + 1}/${d.getDate()}`; };
const money = v => `¥${Number(v || 0).toFixed(2)}`;

function renderStatus(s) {
  const stats = [['进行中的项目', s.projects], ['整体进度', `${s.progress}%`, s.tasks ? `${s.done} / ${s.tasks} 项任务` : ''], ['高风险项目', s.high_risk_projects, '', s.high_risk_projects ? 'bad' : ''],
    ['本月 AI 费用', money(s.month_cost), s.budget_pct === null ? '' : `已用预算的 ${s.budget_pct}%`]];
  $('og-status').innerHTML = stats.map(([l, v, note, cls]) => `<div class="og-stat"><span>${esc(l)}</span><b class="${cls || ''}">${esc(v)}</b>${note ? `<em>${esc(note)}</em>` : ''}</div>`).join('');
}
function sorted(rows) {
  const by = $('og-sort').value;
  const key = by === 'cost' ? r => -r.week_cost : by === 'deadline' ? r => r.deadline_ts || 9e15 : r => -(RANK[r.risk] * 1000 + r.risks);
  return [...rows].sort((a, b) => key(a) - key(b));
}
function renderMatrix() {
  const rows = sorted(DATA.projects);
  $('og-empty').hidden = rows.length > 0; $('og-table').hidden = $('og-sort').hidden = !rows.length;
  $('og-rows').innerHTML = rows.map((p, i) => `<tr data-row="${i}">
    <td data-label="项目"><button type="button" class="og-link" data-open="${esc(p.team)}|${esc(p.id)}">${esc(p.name)}</button>${p.team_name === p.name ? '' : `<span class="og-basis">${esc(p.team_name)}</span>`}</td>
    <td data-label="进度"><span class="og-bar" aria-hidden="true"><i style="width:${Number(p.progress) || 0}%"></i></span>${p.progress}%</td>
    <td data-label="截止">${day(p.deadline_ts)}</td>
    <td data-label="风险"><span class="og-tag ${esc(p.risk)}"${p.risk_basis ? ` title="${esc(p.risk_basis)}"` : ''}>${RISK[p.risk] || '无'}</span>${p.risk_title ? `<span class="og-basis">${esc(p.risk_title)}</span>` : ''}</td>
    <td data-label="本周花费">${money(p.week_cost)}</td>
    <td data-label="趋势"><span class="${TREND[p.trend][1]}" title="本周完成 ${p.done_this_week} 项，上周 ${p.done_last_week} 项">${TREND[p.trend][0]}</span></td>
    <td>${DATA.enterable.includes(p.team) ? `<button type="button" class="pf-btn ghost" data-enter="${esc(p.team)}|${esc(p.id)}">进入</button>` : ''}</td></tr>`).join('');
  $('og-rows').dataset.order = JSON.stringify(rows.map(r => `${r.team}|${r.id}`));
}
function renderAttention() {
  const a = DATA.attention;
  $('og-attn').innerHTML = a.length ? a.map(x => `<li><b>${esc(x.title)}</b><span>${esc(x.project_name === x.team_name ? x.team_name : `${x.team_name} / ${x.project_name}`)}</span>
    <span>${esc(x.basis)}</span>${x.next ? `<span class="og-next">建议：${esc(x.next)}</span>` : ''}</li>`).join('')
    : '<li class="og-calm">一切正常，暂时没有需要处理的事</li>';
}
async function loadFeed() {
  const r = await api(`/api/orgs/${ORG.id}/notifications`);
  const items = [...r.briefs.map(b => ({t: b.created_at, html: `<li><button type="button" class="og-brief" data-brief="${b.id}"><span class="og-kind ${b.kind === 'weekly' ? 'week' : ''}">${b.kind === 'weekly' ? '周报' : '日报'}</span><b>${esc(b.period.split(':').slice(-1)[0])}</b></button></li>`})),
    ...r.items.filter(x => x.kind === 'signal').map(x => ({t: x.created_at, html: `<li class="og-note"><b class="og-risk-${esc(x.severity)}">${esc(x.title)}</b><span>${esc(x.summary)}</span></li>`}))]
    .sort((a, b) => b.t - a.t).slice(0, 20);
  $('og-feed').innerHTML = items.length ? items.map(x => x.html).join('') : '<li class="og-calm">还没有简报，每天 21:30 自动生成</li>';
  $('og-feed').classList.add('short'); $('og-feed-more').hidden = items.length <= 5;
}
async function loadManage() {
  const r = await api(`/api/orgs/${ORG.id}`);
  const owner = r.org.role === 'owner', s = r.settings, free = MINE.filter(t => !t.org);
  $('og-manage').innerHTML = `<section data-pane="teams"><h3>添加我的团队</h3>
      ${free.length ? `<form id="og-add"><fieldset class="og-teams"><legend class="og-sr">选择团队</legend>${teamChecks(free)}</fieldset><button class="pf-btn">添加</button><p class="pf-bad" role="status" data-msg></p></form>` : '<p class="pf-mut">你创建的团队都已添加。</p>'}
      <details class="og-info"><summary>邀请别人的团队</summary><form id="og-invite"><label>团队编号<input name="team_id" required pattern="[a-fA-F0-9]{32}" placeholder="对方在团队设置的「组织」里复制给你"></label><button class="pf-btn ghost">发出邀请</button><p class="pf-bad" role="status" data-msg></p></form>
      ${r.invites.length ? `<p class="pf-mut">等待对方同意：${r.invites.map(i => esc(i.team.slice(0, 8))).join('、')}</p>` : ''}</details>
      ${owner ? `<h3>管理员</h3><p>${r.admins.map(a => `<span class="og-person">${esc(a.name || a.username)}</span>`).join('') || '<span class="pf-mut">只有你可以查看和管理</span>'}</p>
      <form id="og-admin" class="og-inline"><input name="username" required aria-label="账号用户名" placeholder="输入对方的账号用户名"><button class="pf-btn ghost">添加</button><p class="pf-bad" role="status" data-msg></p></form>` : ''}</section>
    ${owner ? `<section data-pane="briefs" hidden><h3>自动生成简报</h3><form id="og-settings">
      <div class="og-line"><label class="og-check"><input type="checkbox" name="daily_on" ${s.daily.on ? 'checked' : ''}> 每天</label><input type="time" name="daily_at" aria-label="日报时间" value="${esc(s.daily.at)}"></div>
      <div class="og-line"><label class="og-check"><input type="checkbox" name="weekly_on" ${s.weekly.on ? 'checked' : ''}> 每周${'一二三四五六日'[s.weekly.weekday]}</label><input type="time" name="weekly_at" aria-label="周报时间" value="${esc(s.weekly.at)}"></div>
      <button class="pf-btn">保存</button><p class="pf-mut" role="status" data-msg></p></form></section>` : ''}
    <section data-pane="policy" hidden><h3>模型与预算</h3><div id="og-policy"></div></section>
    <section data-pane="memory" hidden><h3>组织记忆</h3><p class="pf-mut">团队提交的经验，批准后所有团队都能用。</p><ul id="og-memories" class="og-feed"></ul></section>
    <section data-pane="report" hidden><h3>效能与贡献报告</h3><p class="pf-mut">按团队、项目和目标汇总，不含个人排名。</p>
      <div class="og-acts">${['docx:Word', 'pdf:PDF', 'md:Markdown'].map(x => { const [f, n] = x.split(':'); return `<a class="pf-btn ghost" href="/api/orgs/${encodeURIComponent(ORG.id)}/report?format=${f}" download>${n}</a>`; }).join('')}</div>
      <h3>AI 使用说明</h3><div class="og-acts"><a class="pf-btn ghost" href="/api/orgs/${encodeURIComponent(ORG.id)}/report?format=docx&kind=ai_usage" download>Word</a></div></section>`;
  showPane(setPane);
  loadOrgMemories();
  loadOrgPolicy();
}
/* 读取中先占位；某一块读取失败时只在那一块里提示并可重试，不影响其他内容 */
const HOLD = '<span class="og-hold" aria-hidden="true"></span>';
const failHtml = what => `<div class="og-fail" role="alert"><span>暂时没有读取到${what}</span><button type="button" class="pf-btn ghost" data-retry>重试</button></div>`;
function renderLoading() {
  $('og-status').innerHTML = ['进行中的项目', '整体进度', '高风险项目', '本月 AI 费用'].map(l => `<div class="og-stat"><span>${l}</span><b>${HOLD}</b></div>`).join('');
  $('og-table').hidden = $('og-sort').hidden = $('og-empty').hidden = true;
  $('og-matrix-state').innerHTML = HOLD + HOLD + HOLD; $('og-goals').innerHTML = HOLD + HOLD;
  $('og-attn').innerHTML = $('og-feed').innerHTML = `<li>${HOLD}${HOLD}</li>`; $('og-feed-more').hidden = true;
}
async function loadCockpit() {
  let c;
  try { c = await api(`/api/orgs/${ORG.id}/cockpit`); }
  catch (e) {
    console.error('org summary failed', e);
    $('og-status').innerHTML = `<div class="og-stat og-stat-fail">${failHtml('团队数据')}</div>`;
    $('og-matrix-state').innerHTML = failHtml('项目列表'); $('og-attn').innerHTML = `<li>${failHtml('风险提醒')}</li>`;
    return;
  }
  DATA = c;
  renderStatus(c.status); renderMatrix(); renderAttention();
  $('og-matrix-state').innerHTML = c.failed_teams ? `<div class="og-fail" role="alert"><span>有 ${c.failed_teams} 个团队的数据暂时没有读取到，下面的汇总不含它们</span><button type="button" class="pf-btn ghost" data-retry>重试</button></div>` : '';
}
async function load() {
  renderLoading();
  const part = (run, box, what) => run().catch(e => { console.error(what, e); $(box).innerHTML = box === 'og-feed' ? `<li>${failHtml(what)}</li>` : failHtml(what); });
  await Promise.all([loadCockpit(), part(loadFeed, 'og-feed', '简报'), part(loadManage, 'og-manage', '设置'), part(loadGoals, 'og-goals', '目标')]);
}
document.addEventListener('click', e => { if (e.target.closest('[data-retry]')) load(); });
async function openProject(team, pid) {
  const r = await api(`/api/orgs/${ORG.id}/teams/${team}/projects/${pid}`);
  const p = r.project;
  $('og-dialog-body').innerHTML = `<h2 id="og-dialog-title">${esc(p.name)} · ${esc(r.team.name)}</h2>${DATA?.enterable.includes(team) ? `<p><button type="button" class="pf-btn" data-enter="${esc(team)}|${esc(pid)}">进入这个项目</button></p>` : '<p class="pf-mut">你不是这个团队的成员，这里只显示汇总。</p>'}
    <p>进度 ${p.progress}%（${p.done}/${p.tasks} 个任务），截止 ${day(p.deadline_ts)}，本周花费 ${money(p.week_cost)}。</p>
    <p class="pf-mut">状态分布：${Object.entries(r.status_counts).map(([k, v]) => `${esc(k)} ${v}`).join('，') || '暂无任务'}</p>
    <h3>风险与依据</h3>${r.signals.length ? `<ul>${r.signals.map(s => `<li><b class="og-risk-${esc(s.severity)}">${esc(s.title)}</b><span class="og-basis">${esc(s.basis)}</span></li>`).join('')}</ul>` : '<p class="pf-mut">没有未处理的风险。</p>'}
    <h3>近期完成</h3>${r.recent_done.length ? `<ul>${r.recent_done.map(t => `<li>${esc(t)}</li>`).join('')}</ul>` : '<p class="pf-mut">暂无。</p>'}`;
  $('og-dialog').showModal();
}
async function openBrief(id) {
  const r = await api(`/api/orgs/${ORG.id}/briefs/${id}`);
  $('og-dialog-body').innerHTML = `<h2 id="og-dialog-title">${r.brief.kind === 'weekly' ? '组织周报' : '组织日报'}</h2><pre>${esc(r.brief.summary)}</pre>`;
  $('og-dialog').showModal();
}

const SET_PANES = {teams: '团队', briefs: '简报', policy: '模型与预算', memory: '组织记忆', report: '导出报告'};
let setPane = 'teams';
function showPane(id) {
  const panes = [...$('og-manage').querySelectorAll('[data-pane]')];
  setPane = panes.some(p => p.dataset.pane === id) ? id : 'teams';
  panes.forEach(p => { p.hidden = p.dataset.pane !== setPane; });
  $('og-set-nav').innerHTML = panes.map(p => `<button type="button" data-pane-go="${p.dataset.pane}" ${p.dataset.pane === setPane ? 'aria-current="page"' : ''}>${SET_PANES[p.dataset.pane]}</button>`).join('');
}
document.addEventListener('click', e => {
  const set = e.target.closest('[data-set]'), go = e.target.closest('[data-pane-go]');
  if (set) { showPane(set.dataset.set); $('og-settings-dialog').showModal(); }
  else if (go) { showPane(go.dataset.paneGo); $('og-set-nav').querySelector('[aria-current]').focus(); }
  else if (e.target.closest('[data-set-close]') || e.target === $('og-settings-dialog')) $('og-settings-dialog').close();
  else if (e.target === $('og-feed-more')) { const short = $('og-feed').classList.toggle('short'); $('og-feed-more').textContent = short ? '查看全部' : '收起'; }
});

const teamChecks = list => list.map(t => `<label><input type="checkbox" name="team" value="${esc(t.id)}" checked> ${esc(t.name)}</label>`).join('');
/* 直接进入团队工作台：换取本人在该团队的登录凭据，和工作台里切换团队是同一个接口 */
async function enterTeam(team, project) {
  const r = await api('/api/accounts/enter', {team_id: team});
  localStorage.setItem('tm_token', r.token); localStorage.setItem('tm_entry', 'account');
  if (project && project !== 'default') localStorage.setItem('tm_project_' + r.token, project); else localStorage.removeItem('tm_project_' + r.token);
  location.assign('/app');
}
$('og-team').addEventListener('change', e => { if (e.target.value) enterTeam(e.target.value).catch(err => alert(err.message)); });
document.addEventListener('click', e => {
  const enter = e.target.closest('[data-enter]');
  if (enter) { const [t, p] = enter.dataset.enter.split('|'); enterTeam(t, p).catch(err => alert(err.message)); return; }
  const open = e.target.closest('[data-open]');
  if (open) { const [t, p] = open.dataset.open.split('|'); openProject(t, p).catch(err => alert(err.message)); return; }
  const row = e.target.closest('tr[data-row]');
  if (row) { const [t, p] = JSON.parse($('og-rows').dataset.order)[Number(row.dataset.row)].split('|'); openProject(t, p).catch(err => alert(err.message)); return; }
  const brief = e.target.closest('[data-brief]');
  if (brief) { openBrief(brief.dataset.brief).catch(err => alert(err.message)); return; }
  if (e.target.closest('[data-close]')) $('og-dialog').close();
});
$('og-sort').addEventListener('change', () => DATA && renderMatrix());
document.addEventListener('submit', async e => {
  const f = e.target, msg = f.querySelector('[data-msg]') || f.parentElement.querySelector('[data-err]');
  e.preventDefault();
  try {
    if (f.id === 'og-create') { const r = await api('/api/orgs', {name: f.name.value.trim(), team_ids: [...f.querySelectorAll('[name=team]:checked')].map(x => x.value)}); return start(r.org.id); }
    if (f.id === 'og-add') { await api(`/api/orgs/${ORG.id}/my-teams`, {team_ids: [...f.querySelectorAll('[name=team]:checked')].map(x => x.value)}); $('og-settings-dialog').close(); return start(ORG.id); }
    if (f.id === 'og-invite') { await api(`/api/orgs/${ORG.id}/invites`, {team_id: f.team_id.value.trim()}); msg.textContent = '已发出邀请，等待团队所有者在团队设置 → 组织里同意。'; f.reset(); return; }
    if (f.id === 'og-admin') { await api(`/api/orgs/${ORG.id}/admins`, {username: f.username.value.trim()}); return loadManage(); }
    if (f.id === 'og-settings') {
      await api(`/api/orgs/${ORG.id}/settings`, {daily: {on: f.daily_on.checked, at: f.daily_at.value}, weekly: {on: f.weekly_on.checked, at: f.weekly_at.value}});
      msg.textContent = '已保存';
    }
  } catch (err) { if (msg) msg.textContent = err.message; }
});
$('og-pick').addEventListener('change', e => start(e.target.value).catch(startFailed));

async function start(pick) {
  let r, teams;
  try { [r, teams] = await Promise.all([api('/api/orgs'), api('/api/accounts/teams').then(x => x.teams).catch(() => [])]); }
  catch (e) { if (e.status === 401) return show('og-login'); throw e; }
  MINE = r.my_teams || []; DATA = null;
  $('og-team').innerHTML = '<option value="">选择团队</option>' + teams.map(t => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join('');
  $('og-mine').innerHTML = MINE.length ? teamChecks(MINE.filter(t => !t.org)) : '<p class="pf-mut">你还没有自己创建的团队，先到工作台新建一个。</p>';
  if (!r.orgs.length) return show('og-none');
  ORG = r.orgs.find(o => o.id === pick) || r.orgs.find(o => o.id === localStorage.getItem('tm_org')) || r.orgs[0];
  localStorage.setItem('tm_org', ORG.id);
  $('og-pick').innerHTML = r.orgs.map(o => `<option value="${esc(o.id)}" ${o.id === ORG.id ? 'selected' : ''}>${esc(o.name)}</option>`).join('');
  $('og-pick').closest('label').hidden = r.orgs.length < 2;
  show('og-app');
  $('og-name').textContent = ORG.name;
  await load();
  const gm = location.hash.match(/^#goal-(\d+)$/);
  if (gm) document.getElementById(`goal-${gm[1]}`)?.scrollIntoView();
  const m = location.hash.match(/^#brief-(\d+)$/);
  if (m) openBrief(m[1]).catch(() => {});
  const p = location.hash.match(/^#project-([a-f0-9]{32})-(default|[a-f0-9]{32})$/);
  if (p) openProject(p[1], p[2]).catch(() => {});
}
function startFailed(e) {
  document.getElementById('og-start-fail')?.remove();
  document.querySelector('.og-main').insertAdjacentHTML('afterbegin', `<div id="og-start-fail" class="pf-card og-fail" role="alert"><span>${esc(e.message)}</span><button type="button" class="pf-btn ghost">重新读取</button></div>`);
  document.querySelector('#og-start-fail button').onclick = () => location.reload();
}
start().catch(startFailed);

/* 第 20 步：目标、里程碑、偏差与 AI 参谋的调整方案；每个动作都要老板点确认，团队内部的改动变成给团队负责人的请求。 */
let GOALS = [];
const teamsNow = () => DATA?.teams || [];
async function loadGoals() {
  const r = await api(`/api/orgs/${ORG.id}/goals`);
  GOALS = r.goals;
  $('og-goal-basis').textContent = r.progress_basis; $('og-goal-info').hidden = !GOALS.length;
  $('og-goals').innerHTML = GOALS.length ? GOALS.map(goalHtml).join('') : '<div class="og-empty"><b>还没有目标</b><p>写下想达成的结果，AI 会给出推进方案，确认后再创建项目。</p></div>';
}
function goalHtml(x) {
  const g = x.goal, late = new Set(x.signals.filter(s => s.type === 'milestone_late').map(s => s.evidence.milestone_id));
  const plan = x.plan;
  return `<article class="og-goal" id="goal-${g.id}"><div class="og-goal-head"><h3>${esc(g.name)}</h3><span><span class="og-bar" aria-hidden="true"><i style="width:${Number(x.progress) || 0}%"></i></span>${x.progress}%</span></div>
    <span class="og-basis">${[esc(g.measure), g.deadline_ts ? `${day(g.deadline_ts)} 截止` : '', `已花费 ${money(x.cost)}${g.budget_cny ? ` / ${money(g.budget_cny)}` : ''}`, `${x.projects.length} 个项目`].filter(Boolean).join(' · ')}</span>
    <ul class="og-ms">${x.milestones.map(m => `<li class="${m.done_ts ? 'done' : late.has(m.id) ? 'late' : ''}">${esc(m.title)} · ${m.done_ts ? '已完成' : day(m.due_ts)}${m.done_ts ? '' : ` <button type="button" class="og-link" data-ms-done="${g.id}:${m.id}">标为完成</button>`}</li>`).join('') || ''}</ul>
    ${x.signals.length ? `<p>${x.signals.map(s => `<b class="og-risk-${esc(s.severity)}">${esc(s.label)}</b>`).join('、')}</p>` : ''}
    ${plan ? `<div class="og-opts">${plan.text ? `<p>${esc(plan.text)}</p>` : '<p class="pf-mut">参谋文字暂不可用，下面是规则给出的选项。</p>'}
      ${plan.options.map(o => `<div class="og-opt"><b>${esc(o.title)}</b><span>代价：${esc(o.cost)}</span><span>影响：${esc(o.impact)}</span>
        ${o.available ? `<button type="button" class="pf-btn ghost" data-goal-act="${g.id}" data-act='${esc(JSON.stringify(o.action))}'>确认执行</button>` : '<span>暂不可执行</span>'}</div>`).join('')}</div>` : ''}
    <div class="og-ask"><input aria-label="向参谋提问" placeholder="例如：为什么会延期？还有什么办法？" data-ask-input="${g.id}"><button type="button" class="pf-btn ghost" data-ask="${g.id}">问参谋</button>
      <button type="button" class="pf-btn ghost" data-draft="${g.id}">生成推进方案草案</button></div><div data-ask-out="${g.id}"></div></article>`;
}
function teamOptions(sel) { return teamsNow().map(t => `<option value="${esc(t.team)}" ${t.team === sel ? 'selected' : ''}>${esc(t.name)}</option>`).join(''); }
function goalForm() {
  $('og-dialog-body').innerHTML = `<h2 id="og-dialog-title">新建目标</h2><form id="og-goal-form" class="og-draft">
    <label>名称<input name="name" maxlength="80" required></label><label>衡量方式（可量化的结果）<input name="measure" required placeholder="例如：上线并有 100 家付费客户"></label>
    <label>截止日期<input name="deadline" type="date"></label><label>负责团队<select name="owner_team"><option value="">暂不指定</option>${teamOptions('')}</select></label>
    <label>预期费用（元，可不填）<input name="budget_cny" type="number" min="0" step="1"></label><button class="pf-btn">创建</button><p class="pf-bad" data-msg role="status"></p></form>`;
  $('og-dialog').showModal();
}
function draftForm(gid, did, d, source) {
  const lines = a => esc((a || []).join('\n'));
  $('og-dialog-body').innerHTML = `<h2 id="og-dialog-title">推进方案草案</h2><p class="pf-mut">${source === 'model' ? 'AI 参谋生成' : '规则模板生成（模型暂不可用）'}。这只是草案，可以修改；确认后才创建项目，具体任务仍由各团队拆解。</p>
    <form id="og-draft-form" class="og-draft" data-goal="${gid}" data-draft-id="${did}">
    <h3>项目与负责团队</h3>${d.projects.map((p, i) => `<label>项目 ${i + 1}<input name="p_name" value="${esc(p.name)}"></label><select name="p_team" aria-label="负责团队">${teamOptions(p.team)}</select><input type="hidden" name="p_why" value="${esc(p.why)}">`).join('')}
    <h3>里程碑</h3>${d.milestones.map((m, i) => `<label>里程碑 ${i + 1}<input name="m_title" value="${esc(m.title)}"></label><input name="m_due" type="date" value="${esc(m.due)}" aria-label="日期">`).join('')}
    <label>主要风险（每行一条）<textarea name="risks" rows="3">${lines(d.risks)}</textarea></label>
    <label>前提假设（每行一条）<textarea name="assumptions" rows="3">${lines(d.assumptions)}</textarea></label>
    <p class="pf-mut">人手与费用（估算）：${d.staffing.map(s => `${esc((teamsNow().find(t => t.team === s.team) || {}).name || '团队')} ${s.people} 人，约 ${money(s.cost_estimate_cny)}`).join('；') || '暂无'}</p>
    <button class="pf-btn">确认方案并创建项目</button><p class="pf-bad" data-msg role="status"></p></form>`;
  $('og-dialog-body').querySelector('form').dataset.staffing = JSON.stringify(d.staffing);
  $('og-dialog').showModal();
}
document.addEventListener('click', async e => {
  const t = e.target;
  try {
    if (t.closest('[data-goal-new]')) return goalForm();
    const done = t.closest('[data-ms-done]');
    if (done) { const [gid, mid] = done.dataset.msDone.split(':'); await api(`/api/orgs/${ORG.id}/goals/${gid}/milestones/${mid}/done`, {}); return loadGoals(); }
    const act = t.closest('[data-goal-act]');
    if (act) {
      const a = JSON.parse(act.dataset.act);
      if (!confirm('确认执行这个动作吗？涉及团队内部的改动会以请求的形式发给团队负责人，对方同意后才生效。')) return;
      const r = await api(`/api/orgs/${ORG.id}/goals/${act.dataset.goalAct}/actions`, a);
      alert(r.consequence); return loadGoals();
    }
    const draft = t.closest('[data-draft]');
    if (draft) { draft.disabled = true; const r = await api(`/api/orgs/${ORG.id}/goals/${draft.dataset.draft}/draft`, {}); draft.disabled = false; return draftForm(draft.dataset.draft, r.draft_id, r.draft, r.source); }
    const ask = t.closest('[data-ask]');
    if (ask) {
      const gid = ask.dataset.ask, out = document.querySelector(`[data-ask-out="${gid}"]`);
      out.textContent = '参谋正在整理依据…';
      const r = await api(`/api/orgs/${ORG.id}/goals/${gid}/ask`, {question: document.querySelector(`[data-ask-input="${gid}"]`).value});
      out.innerHTML = `${r.answer ? `<p>${esc(r.answer)}</p>` : `<p class="pf-mut">${esc(r.note)}</p>`}<ol class="og-sources">${r.sources.map(s => `<li>[${esc(s.id)}] <a class="pf-link" href="${esc(s.link)}">${esc(s.label)}</a>${s.detail ? `<span class="og-basis">${esc(s.detail)}</span>` : ''}</li>`).join('')}</ol>`;
    }
  } catch (err) { alert(err.message); }
});
document.addEventListener('submit', async e => {
  const f = e.target;
  if (f.id !== 'og-goal-form' && f.id !== 'og-draft-form') return;
  e.preventDefault(); e.stopImmediatePropagation();
  const msg = f.querySelector('[data-msg]');
  try {
    if (f.id === 'og-goal-form') {
      await api(`/api/orgs/${ORG.id}/goals`, {name: f.name.value, measure: f.measure.value, deadline: f.deadline.value || null, owner_team: f.owner_team.value, budget_cny: f.budget_cny.value || 0});
      $('og-dialog').close(); return loadGoals();
    }
    const all = n => [...f.querySelectorAll(`[name="${n}"]`)].map(x => x.value);
    const names = all('p_name'), teams = all('p_team'), whys = all('p_why'), titles = all('m_title'), dues = all('m_due');
    const draft = {projects: names.map((n, i) => ({name: n, team: teams[i], why: whys[i]})), milestones: titles.map((t, i) => ({title: t, due: dues[i] || null})),
      risks: f.risks.value.split('\n'), assumptions: f.assumptions.value.split('\n'), staffing: JSON.parse(f.dataset.staffing || '[]')};
    const base = `/api/orgs/${ORG.id}/goals/${f.dataset.goal}/drafts/${f.dataset.draftId}`;
    await api(base, {draft});
    const r = await api(`${base}/confirm`, {});
    $('og-dialog').close();
    alert(`已创建 ${r.created.length} 个项目${r.requested.length ? `；${r.requested.length} 个项目已发给对应团队负责人确认` : ''}。`);
    loadGoals();
  } catch (err) { msg.textContent = err.message; }
}, true);

/* 第 23 步：组织记忆审批 */
async function loadOrgMemories() {
  const r = await api(`/api/orgs/${ORG.id}/memories`);
  const box = $('og-memories');
  if (!box || !r.ok) return;
  const STATE = {pending: '待批准', active: '已生效', stale: '已过时'};
  box.innerHTML = r.items.length ? r.items.map(m => `<li><b>${esc(m.title)}</b> <span class="pf-mut">${STATE[m.state] || ''} · 引用 ${Number(m.refs || 0)} 次</span><div>${esc(m.body)}</div>
    <div>${m.state === 'pending' ? `<button type="button" class="pf-btn" data-om="${m.id}:approve">批准</button><button type="button" class="pf-btn ghost" data-om="${m.id}:reject">驳回</button>` : `<button type="button" class="pf-btn ghost" data-om="${m.id}:retire">停用</button>`}</div></li>`).join('')
    : '<li class="og-calm">还没有团队提交经验</li>';
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-om]');
  if (!b) return;
  const [id, action] = b.dataset.om.split(':');
  const r = await api(`/api/orgs/${ORG.id}/memories/${id}/${action}`, {});
  if (!r.ok) alert(r.error || '操作失败，请稍后再试');
  loadOrgMemories();
});

/* 第 24 步：组织级模型策略与各团队月度预算。与团队默认模型冲突时服务端拒绝保存并说明是哪个团队。 */
async function loadOrgPolicy() {
  const r = await api(`/api/orgs/${ORG.id}/policy`);
  const box = $('og-policy');
  if (!box || !r.ok) return;
  const p = r.policy, LV = {ok: '正常', warn: '已达 80%', full: '已用完'};
  box.innerHTML = `<form id="og-policy-form"><label class="og-check"><input type="radio" name="mode" value="all" ${p.mode !== 'only' ? 'checked' : ''}> 不限制模型</label>
    <label class="og-check"><input type="radio" name="mode" value="only" ${p.mode === 'only' ? 'checked' : ''}> 只允许指定模型</label>
    <div class="og-only"><label>允许的模型<input name="models" value="${esc(p.models.join(','))}" placeholder="多个模型用逗号分隔"></label></div>
    ${r.teams.length ? `<h4>各团队每月预算</h4>` : ''}<table class="og-table" ${r.teams.length ? '' : 'hidden'}><thead><tr><th>团队</th><th>本月已用（元）</th><th>月度预算（元）</th><th>状态</th></tr></thead><tbody>
    ${r.teams.map(t => `<tr><td>${esc(t.name || t.team.slice(0, 8))}</td><td>${t.spent}</td><td><input type="number" min="0" step="1" name="tb-${esc(t.team)}" value="${t.budget}" aria-label="${esc(t.name || '')} 的月度预算"></td><td>${LV[t.level] || ''}</td></tr>`).join('')}</tbody></table>
    <details class="og-info"><summary>按用途指定模型</summary>${Object.entries(r.purposes).map(([k, label]) => `<label>${esc(label)}用<input name="pp-${k}" value="${esc(p.purpose[k] || '')}" placeholder="沿用团队默认"></label>`).join('')}</details>
    <button class="pf-btn">保存</button><p class="pf-bad" role="status" data-msg></p></form>`;
}
document.addEventListener('submit', async e => {
  const f = e.target;
  if (f.id !== 'og-policy-form') return;
  e.preventDefault();
  const purpose = {}, team_budgets = {};
  f.querySelectorAll('[name^="pp-"]').forEach(x => { if (x.value.trim()) purpose[x.name.slice(3)] = x.value.trim(); });
  f.querySelectorAll('[name^="tb-"]').forEach(x => { team_budgets[x.name.slice(3)] = Number(x.value || 0); });
  const r = await api(`/api/orgs/${ORG.id}/policy`, {mode: f.mode.value, models: f.models.value, purpose, team_budgets});
  f.querySelector('[data-msg]').textContent = r.ok ? '已保存并下发给各团队' : (r.error || '保存失败，请稍后再试');
  if (r.ok) loadOrgPolicy();
});
