const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const number = new Intl.NumberFormat('zh-CN');
const when = ts => ts ? new Date(ts * 1000).toLocaleString('zh-CN', {
  timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false
}) : '—';
const yuan = v => '¥' + Number(v || 0).toFixed(2);
const panels = [...document.querySelectorAll('[data-panel]')];
const nav = [...document.querySelectorAll('.pf-sidebar a')];
const platformPricing = createPricingEditor($('pf-price-editor'), $('pf-price-add'));
const teamDialog = $('pf-team-dialog');
let D = null;
let pendingOverview = null;
let pendingAdmins = null;
let adminsLoaded = false;
let pricingLoaded = false;
let initialScreen = true;
let trafficOn = false;
const livePanels = () => panels.filter(panel => panel.dataset.panel !== 'traffic' || trafficOn);

async function api(path, body) {
  const r = await fetch(path, {method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin',
    headers: body === undefined ? {} : {'Content-Type': 'application/json'}, body: body === undefined ? undefined : JSON.stringify(body)});
  let j = null;
  try { j = await r.json(); } catch (error) { /* 非 JSON */ }
  if (!j?.ok) {
    const error = Error(j?.error || '请求失败 (' + r.status + ')');
    error.status = r.status;
    throw error;
  }
  return j;
}

function toast(msg, bad) {
  const t = $('pf-toast');
  t.textContent = msg;
  t.className = bad ? 'bad' : '';
  clearTimeout(t._h);
  t._h = setTimeout(() => { t.textContent = ''; }, 3500);
}

function show(id) {
  for (const x of ['pf-login', 'pf-claim', 'pf-denied', 'pf-admin']) $(x).hidden = x !== id;
  if (id !== 'pf-admin') {
    siteViews.show(id.slice(3), {initial: initialScreen});
    initialScreen = false;
  }
}

async function boot() {
  const me = await api('/api/platform/me');
  $('pf-who').textContent = me.account?.username || '';
  $('pf-logout').hidden = !me.account;
  if (!me.account) return show('pf-login');
  if (!me.site_admin) return show(me.can_claim ? 'pf-claim' : 'pf-denied');
  setTraffic(!!me.traffic_map);
  show('pf-admin');
  selectPanel();
}

/* 站点流量地图关闭时隐藏「访问统计」入口，也不加载其脚本请求 */
function setTraffic(on) {
  trafficOn = on;
  document.querySelectorAll('.pf-sidebar [data-feature="traffic_map"]').forEach(link => { link.hidden = !on; });
}

function selectPanel() {
  if ($('pf-admin').hidden) return;
  const live = livePanels();
  const target = live.find(panel => '#' + panel.dataset.panel === location.hash) || live[0];
  siteViews.show(target.dataset.panel, {initial: initialScreen});
  initialScreen = false;
  panels.forEach(panel => { panel.hidden = panel !== target; });
  nav.forEach(link => {
    if (link.hash === '#' + target.dataset.panel) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  if (target.dataset.panel === 'traffic') {
    platformTraffic.open();
    return;
  }
  if (target.dataset.panel === 'accounts') {
    platformAccounts.open();
    return;
  }
  if (target.dataset.panel === 'admins' ? adminsLoaded : D) return;
  loadPanel(target);
}

function invalidateAccountLabels() {
  adminsLoaded = false;
  D = null;
}

async function loadPanel(panel) {
  if (panel.dataset.loading) return;
  panel.dataset.loading = 'true';
  panel.querySelector('.pf-load-notice')?.remove();
  const load = panel.dataset.panel === 'admins' ? loadAdmins : loadOverview;
  const notice = document.createElement('p');
  notice.className = 'pf-empty pf-load-notice';
  notice.setAttribute('role', 'status');
  notice.textContent = '正在加载…';
  panel.firstElementChild.after(notice);
  const cards = panel.querySelectorAll(':scope > .pf-card:not(dialog), :scope > .pf-stats');
  cards.forEach(card => { card.hidden = true; });
  try {
    await load();
    notice.remove();
    cards.forEach(card => { card.hidden = false; });
  } catch (error) {
    notice.textContent = '加载失败。' + error.message;
    const retry = document.createElement('button');
    retry.className = 'pf-btn ghost';
    retry.textContent = '重试';
    retry.onclick = () => loadPanel(panel);
    notice.append(retry);
  } finally {
    delete panel.dataset.loading;
  }
}

window.addEventListener('hashchange', () => {
  selectPanel();
  window.scrollTo(0, 0);
});

function loadOverview() {
  loadSmtp().catch(() => {});
  if (!pendingOverview) {
    pendingOverview = api('/api/platform/overview').then(renderOverview).finally(() => { pendingOverview = null; });
  }
  return pendingOverview;
}

function renderOverview(data) {
  D = data;
  const t = D.totals;
  $('pf-stats').innerHTML = [['全部团队', number.format(t.teams)], ['平台模型团队', number.format(t.platform_teams)],
    ['自带模型团队', number.format(t.own_teams)], ['平台累计费用', yuan(t.platform_spent)]]
    .map(([label, value]) => '<div><span>' + label + '</span><strong>' + esc(value) + '</strong></div>').join('');
  const pf = $('pf-policy');
  pf.trial_cny.value = D.policy.trial_cny;
  pf.auto.checked = !!D.policy.auto;
  pf.allow_unconnected.checked = !!D.policy.allow_unconnected;
  pf.email_verify_required.checked = D.policy.email_verify_required !== false;
  $('pf-mail-warn').hidden = D.mail_available !== false;
  pf.legal_version.value = D.legal_version || '';
  for (const k of TRIAL_KEYS) if (pf[k]) pf[k].value = D.policy[k] ?? 0;   // 第 07 段
  const ts = D.trial;
  $('pf-trial-stats').textContent = ts ? `已发放 ${ts.claims} 份，共 ${yuan(ts.granted_cny)}（今日 ${yuan(ts.granted_today_cny)}）· 已消耗 ${yuan(ts.spent_cny)}` + (ts.capped ? ' · ⚠ 已达到全站上限，暂停发放新额度，已发放的照常使用' : '') : '发放情况暂时读取失败';
  $('pf-trial-stats').classList.toggle('pf-bad', !!ts?.capped);
  renderFeatures(D.features || []);
  const r = D.relay || {};
  $('pf-relay').textContent = D.relay_error ? '模型服务暂时无法连接。' + D.relay_error :
    '上游 ' + (r.upstream_url || '未设置') + ' · Key ' + (r.has_key ? '尾号 ' + r.key_tail : '未设置') +
    ' · 待结算 ' + (r.billing_pending ?? 0) + ' 条';
  const m = $('pf-model');
  m.upstream_url.value = r.upstream_url || '';
  m.models.value = (r.models || []).join(', ');
  m.default_model.value = D.default_model || r.default_model || '';
  m.planner_model.value = D.planner_model || '';
  platformPricing.updateModels(r.models);
  if (!pricingLoaded) {
    platformPricing.load(D.prices);
    pricingLoaded = true;
    $('pf-price-add').disabled = $('pf-price-save').disabled = false;
  }
  renderTeams();
}

function loadAdmins() {
  if (!pendingAdmins) {
    pendingAdmins = api('/api/platform/admins').then(data => {
      $('pf-admins').innerHTML = data.admins.map(a => '<div class="pf-adm"><div><b>' + esc(a.name) +
        '</b><div class="pf-mut">' + esc(a.username) + ' · 添加于 ' + when(a.created) + '</div></div>' +
        (a.id === data.me ? '<span class="pf-tag">当前账号</span>' :
          '<button class="pf-btn ghost" data-rm="' + esc(a.username) + '">移除</button>') + '</div>').join('');
      adminsLoaded = true;
    }).finally(() => { pendingAdmins = null; });
  }
  return pendingAdmins;
}

function teamMode(team) {
  return team.mode === 'own' ? 'own' : team.disabled ? 'disabled' : 'platform';
}

function renderTeams() {
  if (!D) return;
  const q = $('pf-q').value.trim().toLowerCase();
  const mode = $('pf-mode').value;
  const rows = D.teams.filter(team => (!q || [team.name, ...team.accounts].join(' ').toLowerCase().includes(q)) &&
    (!mode || teamMode(team) === mode));
  $('pf-team-count').textContent = '显示 ' + number.format(rows.length) + ' / ' + number.format(D.teams.length) + ' 个团队';
  $('pf-teams').innerHTML = rows.map(team => {
    const pct = team.quota > 0 ? Math.max(0, Math.min(100, team.spent / team.quota * 100)) : 0;
    const statuses = {
      own: '<span class="pf-tag">自带模型</span>',
      disabled: '<span class="pf-tag bad">平台已停用</span>',
      platform: '<span class="pf-tag ok">平台模型</span>'
    };
    return '<tr><td><b>' + esc(team.name) + '</b><div class="pf-mut">' + number.format(team.members) + ' 人' +
      (team.accounts.length ? ' · ' + esc(team.accounts.join('、')) : '') + '</div></td><td>' + statuses[teamMode(team)] +
      '</td><td>' + yuan(team.spent) + ' / ' + yuan(team.quota) +
      '<div class="pf-meter" aria-hidden="true"><i style="width:' + pct + '%"></i></div><div class="pf-mut">' +
      (team.custom_quota ? '单独额度' : '默认额度') + '</div></td><td>' + number.format(team.calls) +
      ' 次<div class="pf-mut">' + when(team.last_used) + '</div></td><td><button class="pf-btn ghost" data-edit="' +
      esc(team.id) + '">编辑</button></td></tr>';
  }).join('') || '<tr><td colspan="5" class="pf-mut">没有符合条件的团队</td></tr>';
}

$('pf-login-form').onsubmit = async e => {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    await api('/api/accounts/login', {username: f.get('username'), password: f.get('password')});
    e.target.reset();
    await boot();
  } catch (err) {
    e.target.parentElement.querySelector('[data-err]').textContent = err.message;
  }
};
$('pf-claim-form').onsubmit = async e => {
  e.preventDefault();
  try {
    await api('/api/platform/claim', {code: new FormData(e.target).get('code')});
    e.target.reset();
    await boot();
  } catch (err) {
    e.target.parentElement.querySelector('[data-err]').textContent = err.message;
  }
};
$('pf-logout').onclick = async () => {
  try { await api('/api/accounts/logout', {}); location.reload(); }
  catch (err) { toast(err.message, true); }
};
$('pf-policy').onsubmit = async e => {
  e.preventDefault();
  const f = e.target;
  try {
    const r = await api('/api/platform/policy', {trial_cny: +f.trial_cny.value || 0, auto: f.auto.checked, allow_unconnected: f.allow_unconnected.checked, email_verify_required: f.email_verify_required.checked, legal_version: f.legal_version.value.trim(), ...Object.fromEntries(TRIAL_KEYS.map(k => [k, +f[k].value || 0]))});
    await loadOverview();
    toast(r?.relay_note || '接入策略已保存', !!r?.relay_note);
  } catch (err) { toast(err.message, true); }
};
const TRIAL_KEYS = ['trial_days', 'trial_daily_cap_cny', 'trial_total_cap_cny', 'teams_per_account_day', 'trial_claims_per_ip_day'];
const FEATURE_CHOICES = [['', '交给团队设置'], ['on', '全站开启'], ['off', '全站关闭']];
function renderFeatures(list) {
  $('pf-feature-list').innerHTML = list.map(f => {
    const value = f.override === true ? 'on' : f.override === false ? 'off' : '';
    const choices = f.site ? FEATURE_CHOICES.slice(1) : FEATURE_CHOICES;
    return '<label class="pf-row">' + esc(f.name) + '<select name="' + esc(f.key) + '">' +
      choices.map(([v, label]) => '<option value="' + v + '"' + (v === (f.site && !value ? 'off' : value) ? ' selected' : '') + '>' + label + '</option>').join('') +
      '</select><span class="pf-mut">' + esc(f.desc) + '</span></label>';
  }).join('');
}
$('pf-features').onsubmit = async e => {
  e.preventDefault();
  const values = {};
  for (const sel of e.target.querySelectorAll('select')) values[sel.name] = sel.value === 'on' ? true : sel.value === 'off' ? false : null;
  try {
    await api('/api/platform/policy', {features: values});
    setTraffic(values.traffic_map === true);
    await loadOverview();
    toast('功能模块已保存');
  } catch (err) { toast(err.message, true); }
};
$('pf-model').onsubmit = async e => {
  e.preventDefault();
  const f = e.target;
  try {
    await api('/api/platform/model', {upstream_url: f.upstream_url.value.trim(), upstream_key: f.upstream_key.value.trim(),
      models: f.models.value.split(',').map(s => s.trim()).filter(Boolean), default_model: f.default_model.value.trim(),
      planner_model: f.planner_model.value.trim()});
    f.upstream_key.value = '';
    await loadOverview();
    toast('平台模型已保存');
  } catch (err) { toast(err.message, true); }
};
/* 第 16 步：邮件发信通道（免 SMTP 本机直发 / 免 SMTP HTTPS 接口 / 自定义 SMTP）。密钥只写不读。 */
function syncMailModeFields() {
  const mode = $('pf-mail-mode')?.value || 'direct';
  if ($('pf-mail-direct-tip')) $('pf-mail-direct-tip').hidden = mode !== 'direct';
  if ($('pf-mail-resend')) $('pf-mail-resend').hidden = mode !== 'resend';
  if ($('pf-mail-smtp')) $('pf-mail-smtp').hidden = mode !== 'smtp';
}
$('pf-mail-mode')?.addEventListener('change', syncMailModeFields);
async function loadSmtp() {
  const r = await api('/api/platform/smtp'), f = $('pf-smtp'), m = r.smtp;
  for (const k of ['mode', 'host', 'port', 'username', 'sender', 'security', 'api_url']) {
    if (f[k]) f[k].value = m[k] ?? '';
  }
  f.password.placeholder = m.password_tail ? '已配置（' + m.password_tail + '），留空保留' : '尚未配置';
  if (f.api_key) f.api_key.placeholder = m.api_key_tail ? '已配置（' + m.api_key_tail + '），留空保留' : '尚未配置';
  syncMailModeFields();
  const modeLabel = {direct: '免 SMTP 本机直发', resend: 'HTTPS 发信接口（免 SMTP）', smtp: '自定义 SMTP'}[r.mode] || '未启用';
  $('pf-smtp-state').textContent = r.available
    ? `当前通道：${modeLabel}，邮件提醒已启用。密钥只写不读。`
    : '尚未启用发信通道，成员的邮件提醒暂不可用。可选择免 SMTP 本机直发或 HTTPS 接口。';
}
$('pf-smtp').onsubmit = async e => {
  e.preventDefault();
  const f = e.target, mode = f.mode.value;
  try {
    const body = {mode, sender: f.sender.value.trim()};
    if (mode === 'smtp') {
      Object.assign(body, {
        host: f.host.value.trim(), port: Number(f.port.value || 465), security: f.security.value,
        username: f.username.value.trim(), password: f.password.value,
      });
    } else if (mode === 'resend') {
      Object.assign(body, {api_url: f.api_url.value.trim(), api_key: f.api_key.value.trim()});
    }
    await api('/api/platform/smtp', body);
    f.password.value = '';
    if (f.api_key) f.api_key.value = '';
    await loadSmtp();
    toast('发信设置已保存');
  } catch (err) { toast(err.message, true); }
};
$('pf-smtp-test')?.addEventListener('click', async () => {
  const f = $('pf-smtp'), to = f.test_to.value.trim();
  if (!to) { toast('请先输入测试收件邮箱', true); return; }
  const btn = $('pf-smtp-test');
  btn.disabled = true;
  try {
    await api('/api/platform/smtp/test', {to});
    toast('测试邮件已发送');
  } catch (err) { toast(err.message, true); }
  finally { btn.disabled = false; }
});
$('pf-pricing').onsubmit = async e => {
  e.preventDefault();
  const save = $('pf-price-save'), msg = $('pf-price-status');
  if (save.disabled) return;
  save.disabled = true;
  msg.textContent = '';
  try {
    await api('/api/platform/model', {prices: platformPricing.read()});
    msg.className = 'pf-mut';
    msg.textContent = '平台单价已保存';
  } catch (err) {
    msg.className = 'pf-bad';
    msg.textContent = err.message;
  } finally { save.disabled = false; }
};
$('pf-teams').onclick = e => {
  const button = e.target.closest('[data-edit]');
  if (!button || !D) return;
  const team = D.teams.find(x => x.id === button.dataset.edit);
  if (!team) return;
  const form = $('pf-team-edit');
  form.dataset.id = team.id;
  form.quota.value = team.custom_quota ? team.quota : '';
  form.quota.placeholder = '默认 ' + yuan(D.policy.trial_cny);
  form.enabled.checked = !team.disabled;
  form.note.value = team.note;
  form.querySelector('[data-err]').textContent = '';
  $('pf-team-title').textContent = team.name;
  $('pf-team-summary').textContent = '平台已用 ' + yuan(team.spent) + ' · 当前额度 ' + yuan(team.quota);
  teamDialog.showModal();
};
$('pf-team-edit').onsubmit = async e => {
  e.preventDefault();
  const form = e.target;
  const save = form.querySelector('[data-submit]');
  save.disabled = true;
  try {
    await api('/api/platform/teams/' + encodeURIComponent(form.dataset.id), {
      quota: form.quota.value === '' ? null : +form.quota.value, disabled: !form.enabled.checked, note: form.note.value
    });
    teamDialog.close();
    await loadOverview();
    toast('团队配置已保存');
  } catch (err) {
    if (teamDialog.open) form.querySelector('[data-err]').textContent = err.message;
    else toast(err.message, true);
  } finally { save.disabled = false; }
};
$('pf-team-cancel').onclick = () => teamDialog.close();
$('pf-q').oninput = renderTeams;
$('pf-mode').onchange = renderTeams;
$('pf-admin-add').onsubmit = async e => {
  e.preventDefault();
  try {
    await api('/api/platform/admins', {username: new FormData(e.target).get('username')});
    e.target.reset();
    await loadAdmins();
    toast('已添加管理员');
  } catch (err) { toast(err.message, true); }
};
$('pf-admins').onclick = async e => {
  const b = e.target.closest('[data-rm]');
  if (!b || !confirm('移除网站管理员 ' + b.dataset.rm + '？')) return;
  try {
    await api('/api/platform/admins', {username: b.dataset.rm, remove: true});
    await loadAdmins();
    toast('已移除管理员');
  } catch (err) { toast(err.message, true); }
};
boot().catch(err => toast(err.message, true));

/* 第 16 段：上手漏斗 */
async function loadFunnel() {
  const f = document.getElementById('pf-funnel-range'), st = document.getElementById('pf-funnel-status');
  const ts = v => v ? String(new Date(v + 'T00:00:00').getTime() / 1000) : '';
  const q = new URLSearchParams({since: ts(f.since.value), until: f.until.value ? String(new Date(f.until.value + 'T00:00:00').getTime() / 1000 + 86400) : ''});
  st.textContent = '正在读取…';
  try {
    const d = await api('/api/platform/funnel?' + q);
    const pct = v => v == null ? '—' : (v * 100).toFixed(1) + '%';
    const m = d.metrics;
    document.getElementById('pf-funnel-metrics').innerHTML = [['首项任务创建率', m.first_task_rate], ['邀请接受率', m.invite_accept_rate], ['首次交付成功率', m.first_delivery_rate]]
      .map(([k, v]) => '<div class="pf-stat"><span>' + k + '</span><b>' + pct(v) + '</b></div>').join('');
    document.getElementById('pf-funnel-rows').innerHTML = d.steps.map((s, i) => '<tr><td>' + esc(s.name) + '</td><td>' + s.count + '</td><td>' +
      (i && d.steps[i - 1].count ? pct(s.count / d.steps[i - 1].count) : '—') + '</td></tr>').join('');
    st.textContent = '默认显示最近 30 天。';
  } catch (e) { st.textContent = '漏斗读取失败，请稍后重试。'; }
}
document.getElementById('pf-funnel-range').onsubmit = e => { e.preventDefault(); loadFunnel(); };
window.addEventListener('hashchange', () => { if (location.hash === '#funnel') loadFunnel(); });
if (location.hash === '#funnel') loadFunnel();
