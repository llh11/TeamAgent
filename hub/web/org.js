/* 第 19 步：组织驾驶舱（只读）。数据全部来自 /api/orgs/…，服务端已去掉对话原文、代码、文件和密钥。 */
'use strict';
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const RISK = {high: '高', warn: '中', info: '低', none: '无'};
const RANK = {high: 3, warn: 2, info: 1, none: 0};
const TREND = {better: ['好转', 'og-better'], worse: ['恶化', 'og-worse'], flat: ['持平', '']};
let ORG = null, DATA = null;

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
  const stats = [[s.projects, '进行中的项目'], [`${s.progress}%`, `整体进度（${s.done}/${s.tasks}）`], [s.high_risk_projects, '高风险项目'],
    [money(s.month_cost), '本月 AI 费用'], [s.budget_pct === null ? '未设预算' : `${s.budget_pct}%`, '预算使用比例']];
  $('og-status').innerHTML = stats.map(([v, l]) => `<div class="og-stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join('');
}
function sorted(rows) {
  const by = $('og-sort').value;
  const key = by === 'cost' ? r => -r.week_cost : by === 'deadline' ? r => r.deadline_ts || 9e15 : r => -(RANK[r.risk] * 1000 + r.risks);
  return [...rows].sort((a, b) => key(a) - key(b));
}
function renderMatrix() {
  const rows = sorted(DATA.projects);
  $('og-empty').hidden = rows.length > 0;
  $('og-rows').innerHTML = rows.map((p, i) => `<tr data-row="${i}">
    <td data-label="项目"><button type="button" class="og-link" data-open="${esc(p.team)}|${esc(p.id)}">${esc(p.name)}</button></td>
    <td data-label="团队">${esc(p.team_name)}</td>
    <td data-label="进度"><span class="og-bar" aria-hidden="true"><i style="width:${Number(p.progress) || 0}%"></i></span>${p.progress}%</td>
    <td data-label="截止">${day(p.deadline_ts)}</td>
    <td data-label="风险"><span class="og-risk-${esc(p.risk)}">${RISK[p.risk] || '无'}</span>${p.risk_title ? `<span class="og-basis">${esc(p.risk_title)}：${esc(p.risk_basis)}</span>` : ''}</td>
    <td data-label="本周花费">${money(p.week_cost)}</td>
    <td data-label="趋势"><span class="${TREND[p.trend][1]}">${TREND[p.trend][0]}</span><span class="og-basis">本周完成 ${p.done_this_week}，上周 ${p.done_last_week}</span></td></tr>`).join('');
  $('og-rows').dataset.order = JSON.stringify(rows.map(r => `${r.team}|${r.id}`));
}
function renderAttention() {
  const a = DATA.attention;
  $('og-attn').innerHTML = a.length ? a.map(x => `<li><b>${esc(x.team_name)} / ${esc(x.project_name)}：${esc(x.title)}</b>
    <span>依据：${esc(x.basis)}</span>${x.next ? `<span>建议的下一步：${esc(x.next)}（由团队负责人确认后执行）</span>` : ''}</li>`).join('')
    : '<li class="pf-mut">目前没有高风险或需要关注的事项。</li>';
}
async function loadFeed() {
  const r = await api(`/api/orgs/${ORG.id}/notifications`);
  const items = [...r.briefs.map(b => ({t: b.created_at, html: `<li><button type="button" class="og-link pf-link" data-brief="${b.id}">${b.kind === 'weekly' ? '组织周报' : '组织日报'}</button><span>${esc(b.period.split(':').slice(-1)[0])}</span></li>`})),
    ...r.items.filter(x => x.kind === 'signal').map(x => ({t: x.created_at, html: `<li><b class="og-risk-${esc(x.severity)}">${esc(x.title)}</b><span>${esc(x.summary)}</span></li>`}))]
    .sort((a, b) => b.t - a.t).slice(0, 20);
  $('og-feed').innerHTML = items.length ? items.map(x => x.html).join('') : '<li class="pf-mut">还没有组织提醒或简报。组织日报每天 21:30 生成。</li>';
}
async function loadManage() {
  const r = await api(`/api/orgs/${ORG.id}`);
  const owner = r.org.role === 'owner', s = r.settings;
  $('og-manage').innerHTML = `<p class="pf-mut">你的角色：${owner ? '组织所有者' : '组织管理员'}。组织只能只读查看各团队的汇总；任何改动都由团队负责人确认后执行。</p>
    <form id="og-invite"><label>邀请团队（团队编号）<input name="team_id" required pattern="[a-fA-F0-9]{32}" placeholder="团队设置 → 组织 里复制"></label><button class="pf-btn">发出邀请</button><p class="pf-bad" role="status" data-msg></p></form>
    ${r.invites.length ? `<p class="pf-mut">等待团队所有者确认：${r.invites.map(i => esc(i.team.slice(0, 8))).join('、')}</p>` : ''}
    ${owner ? `<form id="og-admin"><label>添加组织管理员（账号用户名）<input name="username" required></label><button class="pf-btn">添加</button><p class="pf-bad" role="status" data-msg></p></form>
    <p class="pf-mut">组织管理员：${r.admins.map(a => esc(a.name || a.username)).join('、') || '暂无'}</p>
    <form id="og-settings"><label><input type="checkbox" name="daily_on" ${s.daily.on ? 'checked' : ''}> 组织日报</label><label>时间<input type="time" name="daily_at" value="${esc(s.daily.at)}"></label>
      <label><input type="checkbox" name="weekly_on" ${s.weekly.on ? 'checked' : ''}> 组织周报（周${'一二三四五六日'[s.weekly.weekday]}）</label><label>时间<input type="time" name="weekly_at" value="${esc(s.weekly.at)}"></label>
      <button class="pf-btn">保存简报设置</button><p class="pf-mut" role="status" data-msg></p></form>` : ''}`;
}
async function load() {
  const c = await api(`/api/orgs/${ORG.id}/cockpit`);
  DATA = c;
  renderStatus(c.status); renderMatrix(); renderAttention();
  await Promise.all([loadFeed(), loadManage()]);
}
async function openProject(team, pid) {
  const r = await api(`/api/orgs/${ORG.id}/teams/${team}/projects/${pid}`);
  const p = r.project;
  $('og-dialog-body').innerHTML = `<h2 id="og-dialog-title">${esc(p.name)} · ${esc(r.team.name)}</h2><p class="pf-mut">只读的项目概览，不是团队工作台。</p>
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

document.addEventListener('click', e => {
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
    if (f.id === 'og-create') { const r = await api('/api/orgs', {name: f.name.value.trim()}); return start(r.org.id); }
    if (f.id === 'og-invite') { await api(`/api/orgs/${ORG.id}/invites`, {team_id: f.team_id.value.trim()}); msg.textContent = '已发出邀请，等待团队所有者在团队设置 → 组织里同意。'; f.reset(); return; }
    if (f.id === 'og-admin') { await api(`/api/orgs/${ORG.id}/admins`, {username: f.username.value.trim()}); return loadManage(); }
    if (f.id === 'og-settings') {
      await api(`/api/orgs/${ORG.id}/settings`, {daily: {on: f.daily_on.checked, at: f.daily_at.value}, weekly: {on: f.weekly_on.checked, at: f.weekly_at.value}});
      msg.textContent = '已保存';
    }
  } catch (err) { if (msg) msg.textContent = err.message; }
});
$('og-pick').addEventListener('change', e => start(e.target.value));

async function start(pick) {
  let r;
  try { r = await api('/api/orgs'); }
  catch (e) { if (e.status === 401) return show('og-login'); throw e; }
  if (!r.orgs.length) return show('og-none');
  ORG = r.orgs.find(o => o.id === pick) || r.orgs.find(o => o.id === localStorage.getItem('tm_org')) || r.orgs[0];
  localStorage.setItem('tm_org', ORG.id);
  $('og-pick').innerHTML = r.orgs.map(o => `<option value="${esc(o.id)}" ${o.id === ORG.id ? 'selected' : ''}>${esc(o.name)}</option>`).join('');
  $('og-pick').closest('label').hidden = r.orgs.length < 2;
  show('og-app');
  await load();
  const m = location.hash.match(/^#brief-(\d+)$/);
  if (m) openBrief(m[1]).catch(() => {});
  const p = location.hash.match(/^#project-([a-f0-9]{32})-(default|[a-f0-9]{32})$/);
  if (p) openProject(p[1], p[2]).catch(() => {});
}
start().catch(e => { document.querySelector('.og-main').insertAdjacentHTML('afterbegin', `<p class="pf-bad" role="alert">${esc(e.message)}</p>`); });
