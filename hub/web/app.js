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
    if (d.ok && d.token) { localStorage.setItem('tm_token', d.token); localStorage.setItem('tm_entry', 'token'); location.reload(); }
  } catch (_) { /* 码无效或过期时停留在登录页 */ }
})();
let TOKEN = localStorage.getItem('tm_token') || '', ME = null, LASTEV = 0, TIMER = null, TICK = null;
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
async function api(path, body) {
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
        localStorage.removeItem('tm_token'); TOKEN = '';
        // 账号登录进入的团队令牌失效（如被移出团队）：回到账号的团队列表，而不是退出登录
        if (typeof entryMode === 'function' && entryMode() === 'account') location.reload(); else showLogin();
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
  try { return await fn(); } finally { btn.disabled = false; btn.classList.remove('busy'); busy(false); }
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
    const saved = localStorage.getItem('tm_task_filter');
    const filter = ['all', 'mine', 'review'].includes(saved) ? saved : (ME?.role === 'admin' ? 'all' : 'mine');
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
    const chips = [['all', '全部'], ['mine', '我的'], ['review', '待我审核']].map(([k, v]) =>
      `<button type="button" class="hx-chip ${filter === k ? 'on' : ''}" data-task-filter="${k}" aria-pressed="${filter === k}">${v}</button>`).join('');
    const kindNote = only ? `<span class="sub">只看${only === 'human' ? '人完成' : 'AI 执行'}的任务 <button type="button" class="wl-link" data-task-kind="">显示全部</button></span>` : '';
    const empty = filter === 'mine' ? '暂时没有分给你的任务' : filter === 'review' ? '没有等你审核的任务' : '还没有任务，点「新建任务」添加第一项';
    h = `<div class="task-filters hx-filters" role="group" aria-label="筛选任务">${chips}${kindNote}</div>` +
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
  if (f) { localStorage.setItem('tm_task_filter', f.dataset.taskFilter); rerenderTaskList(); return; }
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
  const [d, bRes, evRes, hRes] = await Promise.all([
    api('/api/overview'),
    api('/api/budget'),
    api('/api/events'),
    api('/api/human/tasks').catch(() => null),
  ]);
  if (hRes?.ok && Array.isArray(hRes.tasks)) HUMAN_TASKS = hRes.tasks;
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
  document.dispatchEvent(new CustomEvent('teamagent:ready'));
  window.refreshSurfacePanel?.(d.project_id, kind);
  $('app').hidden = false; $('login').hidden = true;
  document.querySelectorAll('.adm').forEach(e => e.hidden = ME.role !== 'admin');
  $('plan').hidden = PROJECT_KIND === 'research' || ME.role !== 'admin';
  $('newTask').textContent = ME.role === 'admin' ? '新建任务' : '发起协助';
  if ($('clockbtn')) $('clockbtn').hidden = !o.timed || !!o.deadline_ts || o.started || ME.role !== 'admin';
  $('who').textContent = ME.name + (ME.owner ? '（所有者）' : ME.role === 'admin' ? '（管理员）' : '');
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
  const sig = JSON.stringify([projectClock.key, !!o.require_owner_confirm, o.tasks.map(t => [t.id, t.title, t.detail, t.status, t.execution_wait, t.progress, t.assignee, t.est_min, t.cal_min, t.deps, t.attempts, t.blocked_at, t.last_note, t.recovery_note, t.assign_reason, t.confirm_state, t.owner_guidance, t.planned_start, t.planned_end, t.schedule_issue, o.server_ts >= t.planned_end, t.updated_at ? Math.floor(t.updated_at / 10) : 0, t.flow ? [t.flow.mode, t.flow.critical, t.flow.blocked_by, t.flow.unlocked_by] : 0]), o.members.map(m => [m.id, m.agent.state, m.device_online, Math.floor((m.agent.age || 0) / 60), m.activity, m.name, m.ai_endpoint || '', Math.round(m.load_min || 0), m.running || 0])]);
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
$('go').onclick = async () => {
  TOKEN = $('tok').value.trim(); localStorage.setItem('tm_token', TOKEN); localStorage.setItem('tm_entry', 'token');
  try { await api('/api/overview'); $('loginerr').textContent = ''; location.reload(); } catch (e) {
    $('loginerr').textContent = e && e.status === 401 ? '登录码无效，请向负责人确认' : '连接服务器失败，请检查网络后稍后再试'; const c = document.querySelector('.lcard');
    c.classList.remove('shake'); void c.offsetWidth; c.classList.add('shake');
  }
};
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
  if ($('userMenuWallet')) $('userMenuWallet').onclick = () => { closeMenu(); if (typeof openWallet === 'function') openWallet().catch(() => {}); };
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
      if (typeof rememberTeam === 'function') rememberTeam();
      localStorage.removeItem('tm_token');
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
  if (typeof loadAccount === 'function') {
    ACCOUNT_CHECKING = true;
    syncUserMenu();
    loadAccount().catch(() => {}).finally(() => { ACCOUNT_CHECKING = false; syncUserMenu(); });
  } else {
    syncUserMenu();
  }
}

const _onDomReady = fn => document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', fn, {once: true}) : fn();
_onDomReady(() => { initHeaderControls(); if (TOKEN) bootRetry(); else showLogin(); });
