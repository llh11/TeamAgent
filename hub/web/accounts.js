/* Account sessions use an HttpOnly cookie; team and desktop access retain member tokens. */
let ACCOUNT = null, AUTH_MODE = 'signin', TEAM_STATE = null, ACCOUNT_TEAMS = [];
const teamRole = t => t.owner ? '所有者' : t.role === 'admin' ? '管理员' : '成员';
let pendingInvite = new URLSearchParams(location.hash.slice(1)).get('invite') || '';
if (pendingInvite) history.replaceState(null, '', location.pathname + location.search);

/* Token login and account login are independent sessions: remember how the current team was entered. */
const entryMode = () => localStorage.getItem('tm_entry') === 'account' ? 'account' : 'token';
function savedTeams() {
  try { return JSON.parse(localStorage.getItem('tm_saved_teams') || '[]').filter(t => t && t.token && t.name).slice(0, 10); }
  catch (_) { return []; }
}
function rememberTeam() {
  // Only teams entered by token are kept for token re-entry; account teams are listed by the account itself.
  if (!TOKEN || !ME || !O || entryMode() !== 'token') return;
  const items = savedTeams().filter(t => t.token !== TOKEN);
  items.unshift({token: TOKEN, name: O.project || '协作团队', member: ME.name, team_id: ME.team_id});
  localStorage.setItem('tm_saved_teams', JSON.stringify(items.slice(0, 10)));
}
function enterToken(token, mode = 'account') {
  rememberTeam();
  localStorage.setItem('tm_token', token); localStorage.setItem('tm_entry', mode);
  // 没有团队时欢迎页在团队设置页里；进入团队后落到工作台，而不是新团队的「成员与邀请」
  if (location.hash.startsWith('#team-settings')) history.replaceState(null, '', location.pathname + location.search);
  location.reload(); // Discard every old team's view, polling cursor and pending request together.
}
async function accountApi(path, body) {
  const r = await fetch('/api/accounts/' + path, {method: body === undefined ? 'GET' : 'POST',
    headers: {'Content-Type': 'application/json'}, credentials: 'same-origin',
    body: body === undefined ? undefined : JSON.stringify(body)});
  const txt = await r.text();
  let j = null;
  try { j = txt ? JSON.parse(txt) : null; } catch (_) {}
  if (!r.ok || !j?.ok) throw new Error(j?.error || ('账号服务暂时不可用 (' + r.status + ')'));
  return j;
}
async function teamApi(path, body) {
  const j = await api('/api/team' + path, body);
  if (!j.ok) throw new Error(j.error || '操作失败');
  return j;
}
async function switchTeam(id) {
  if (!id || (id === ME?.team_id && entryMode() === 'account')) return;
  enterToken((await accountApi('enter', {team_id: id})).token);
}
function renderTeamSwitcher() {
  const select = $('team-picker');
  if (!select) return;
  const current = entryMode() === 'account' && ACCOUNT_TEAMS.some(t => t.id === ME?.team_id);
  select.parentElement.hidden = !current;
  const name = select.closest('.project-bar').querySelector(':scope > b');
  name.hidden = current;
  if (!current) return;
  select.replaceChildren(...ACCOUNT_TEAMS.map(t => new Option(t.name + ' · ' + teamRole(t), t.id, false, t.id === ME.team_id)));
  select.onchange = () => withBtn(select, async () => {
    const id = select.value;
    try { await switchTeam(id); } catch (e) { select.value = ME.team_id; toast(e.message, 'bad'); }
  });
}
async function loadTeamChoices() {
  ACCOUNT_TEAMS = (await accountApi('teams')).teams;
  renderTeamSwitcher();
}
function authMode(mode) {
  AUTH_MODE = mode;
  document.querySelectorAll('[data-auth]').forEach(b => b.classList.toggle('on', b.dataset.auth === mode));
  $('accountForm').hidden = mode === 'token'; $('tokenForm').hidden = mode !== 'token';
  $('registerName').hidden = mode !== 'signup'; $('accountName').required = mode === 'signup';
  $('registerAgree').hidden = mode !== 'signup'; $('accountAgree').required = mode === 'signup';
  $('accountPass').minLength = mode === 'signup' ? 10 : 1;
  $('accountPass').autocomplete = mode === 'signup' ? 'new-password' : 'current-password';
  $('accountPass').placeholder = mode === 'signup' ? '至少 10 位' : '';
  $('accountSubmit').textContent = mode === 'signup' ? '注册账号' : '登录';
  $('loginerr').textContent = '';
}
document.querySelectorAll('[data-auth]').forEach(b => b.onclick = () => {
  if (AUTH_MODE === b.dataset.auth) return;
  authMode(b.dataset.auth);
  siteViews.show(b.dataset.auth);
});
$('accountForm').onsubmit = e => {
  e.preventDefault();
  withBtn($('accountSubmit'), async () => {
    try {
      if (AUTH_MODE === 'signup' && !$('accountAgree').checked) throw new Error('请先阅读并勾选同意《用户协议》和《隐私政策》');
      const r = await accountApi(AUTH_MODE === 'signup' ? 'register' : 'login', {
        username: $('accountUser').value, password: $('accountPass').value, name: $('accountName').value,
        ...(AUTH_MODE === 'signup' ? {agree: true} : {})});
      ACCOUNT = r.account; checkLegal(r.legal); $('accountPass').value = ''; $('loginerr').textContent = '';
      if (AUTH_MODE === 'signup') localStorage.setItem('tm_welcome_new', '1');
      // Signing in to an account leaves any token session; the account then lists only its own teams.
      if (TOKEN && entryMode() === 'token') { rememberTeam(); localStorage.removeItem('tm_token'); location.reload(); return; }
      if (TOKEN) await boot();
      await openTeams();
    } catch (err) { $('loginerr').className = 'bad'; $('loginerr').textContent = err.message; }
  });
};
function teamError(err) { $('teamError').textContent = err.message || String(err); }
async function loadAccount() {
  try { const r = await accountApi('me'); ACCOUNT = r.account; checkLegal(r.legal); } catch (_) { ACCOUNT = null; }
  $('accountStatus').textContent = ACCOUNT ? `${ACCOUNT.name} · ${ACCOUNT.username}` : '令牌接入';
  $('accountLogout').hidden = !ACCOUNT; $('accountOpen').hidden = !!ACCOUNT;
  if (typeof syncUserMenu === 'function') syncUserMenu();
  $('manageAccount').hidden = !ACCOUNT;
  $('accountTeams').hidden = !ACCOUNT;
  ACCOUNT_TEAMS = [];
  $('linkAccount').hidden = true;
  if (!ACCOUNT) { renderTeamSwitcher(); return; }
  await loadTeamChoices();
  const teams = ACCOUNT_TEAMS;
  $('teamChoices').innerHTML = teams.map(t => {
    const current = t.id === ME?.team_id && entryMode() === 'account';
    return `<button class="team-choice" data-team="${esc(t.id)}"${current ? ' aria-current="true"' : ''}><b>${esc(t.name)}</b><span class="sub">${teamRole(t)} · ${current ? '当前团队' : '进入团队'}</span></button>`;
  }).join('') || '<p class="sub">创建一个团队，或用邀请链接加入。</p>';
  $('teamChoices').querySelectorAll('[data-team]').forEach(b => b.onclick = () => withBtn(b, async () => {
    try { await switchTeam(b.dataset.team); } catch (e) { teamError(e); }
  }));
  $('linkAccount').hidden = !TOKEN || !ME || !TEAM_STATE || TEAM_STATE.token_only || teams.some(t => t.id === TEAM_STATE.team.id);
}
let contributionsRequest = 0;
async function loadContributions() {
  if (!ME || TEAM_STATE?.me !== TEAM_STATE?.owner_id || !$('teamContributions').open) return;
  const sequence = ++contributionsRequest;
  const project = $('contributionProject'), days = $('contributionDays').value;
  const selected = project.value, status = $('contributionStatus'), rows = $('contributionRows');
  status.textContent = '正在读取统计…';
  rows.replaceChildren();
  try {
    const r = await teamApi('/contributions?' + new URLSearchParams({days, project: selected}));
    if (sequence !== contributionsRequest) return;
    project.replaceChildren(new Option('全部项目', ''), ...r.projects.map(p => new Option(p.name, p.id, false, p.id === selected)));
    rows.innerHTML = r.members.map(m => `<tr><th scope="row">${esc(m.name)} <span class="sub">${teamRole(m)}</span></th>
      <td>${m.agent_done}</td><td>${m.human_done}</td><td>${m.paper_done}</td><td>${m.pushes}</td><td>${m.active_days}</td>
      <td>${m.pending}</td><td>${m.overdue}</td>
      <td>${m.last_activity ? esc(new Date(m.last_activity * 1000).toLocaleString('zh-CN', {timeZone: 'Asia/Shanghai', hour12: false})) : '—'}</td></tr>`).join('');
    status.textContent = r.members.length ? '' : '当前没有可统计的团队成员。';
  } catch (error) {
    if (sequence === contributionsRequest) status.textContent = error.message;
  }
}
$('teamContributions').ontoggle = loadContributions;
$('contributionProject').onchange = loadContributions;
$('contributionDays').onchange = loadContributions;
$('contributionRefresh').onclick = loadContributions;
async function loadInvitations() {
  const r = await teamApi('/invitations');
  $('invitationList').innerHTML = r.invitations.map(i => {
    const active = !i.revoked && !i.used_by && i.expires > Date.now() / 1000;
    const state = i.revoked ? '已撤销' : i.used_by ? '已使用' : active ? '待加入 · ' + new Date(i.expires * 1000).toLocaleDateString() + ' 到期' : '已过期';
    return `<div class="invite-row"><span>${esc(i.label)} <small class="sub">${esc(state)}</small></span>${active ? `<button class="btn ghost" data-revoke="${i.id}">撤销</button>` : ''}</div>`;
  }).join('');
  $('invitationList').querySelectorAll('[data-revoke]').forEach(b => b.onclick = () => withBtn(b, async () => {
    try { await teamApi('/invitations/' + b.dataset.revoke + '/revoke', {}); await loadInvitations(); } catch (e) { teamError(e); }
  }));
}
async function loadCurrentTeam() {
  $('currentTeamSection').hidden = !TOKEN || !ME;
  $('teamExit').hidden = !TOKEN || !ME;
  if (!TOKEN || !ME) { TEAM_STATE = null; return; }
  const r = TEAM_STATE = await teamApi('');
  const owner = r.me === r.owner_id;
  $('currentTeamRole').textContent = teamRole({owner, role: r.admin ? 'admin' : 'member'});
  $('teamContributions').hidden = !owner;
  if (owner && $('teamContributions').open) loadContributions();
  $('teamName').value = r.team.name; $('teamTrack').value = r.team.track; $('teamBrief').value = r.team.brief;
  ['teamName', 'teamTrack', 'teamBrief'].forEach(id => $(id).readOnly = !r.admin);
  $('saveTeam').hidden = !r.admin; $('inviteSection').hidden = !r.admin || r.token_only;
  $('teamMembers').innerHTML = r.members.map(m => (r.admin && (r.me === r.owner_id || m.role !== 'admin')) || m.id === r.me ? `<form class="member-editor" data-mid="${m.id}">
    <input name="name" value="${esc(m.name)}" aria-label="成员姓名" required maxlength="40">
    <input name="skills" value="${esc(m.skills)}" aria-label="擅长知识与经验" placeholder="擅长领域知识与经验">
    <input name="ai_experience" value="${esc(m.ai_experience || '')}" aria-label="使用 AI 的经验" placeholder="使用 AI 的经验">
    <input name="ai_endpoint" value="${esc(m.ai_endpoint || '')}" list="endpoint-presets" aria-label="人机终端端口" placeholder="人机终端端口">
    <select name="role" aria-label="成员角色" ${m.id === r.me || !owner ? 'disabled' : ''}>${m.id === r.owner_id ? '<option value="admin">所有者</option>' : `<option value="member" ${m.role === 'member' ? 'selected' : ''}>成员</option><option value="admin" ${m.role === 'admin' ? 'selected' : ''}>管理员</option>`}</select>
    <button class="btn ghost" type="submit">保存</button>${m.id !== r.me && m.id !== r.owner_id && (owner || m.role !== 'admin') ? '<button class="btn ghost remove-member" type="button">移除</button>' : m.id === r.me ? '<span class="sub">我</span>' : ''}${r.admin && (owner || m.id === r.me || m.role !== 'admin') ? '<button class="btn ghost copy-member-login" type="button">复制登录链接</button>' : ''}</form>` : `<div class="invite-row"><b>${esc(m.name)}</b><span>${[m.skills, m.ai_experience ? 'AI经验: ' + m.ai_experience : '', m.ai_endpoint, teamRole({...m, owner:m.id === r.owner_id})].filter(Boolean).map(esc).join(' · ')}</span></div>`).join('');
  $('teamMembers').querySelectorAll('form').forEach(form => {
    const save = async remove => {
      try {
        const fields = {name: form.elements.name.value, skills: form.elements.skills.value,
          ai_experience: form.elements.ai_experience.value, ai_endpoint: form.elements.ai_endpoint.value};
        const result = Number(form.dataset.mid) === r.me ? await api('/api/me/profile', fields) :
          await teamApi('/members/' + form.dataset.mid, {...fields, role: remove ? 'removed' : form.elements.role.value});
        if (!result.ok) throw new Error(result.error || '保存失败');
        toast(remove ? '成员已移除，接入令牌已失效' : '成员已保存', 'ok'); await refresh(); await loadCurrentTeam();
      } catch (e) { teamError(e); }
    };
    form.onsubmit = e => { e.preventDefault(); withBtn(form.querySelector('[type=submit]'), () => save(false)); };
    const remove = form.querySelector('.remove-member');
    if (remove) remove.onclick = () => {
      if (confirm('移除此成员？其接入令牌将失效，历史记录保留。')) withBtn(remove, () => save(true));
    };
    const copy = form.querySelector('.copy-member-login');
    if (copy) copy.onclick = () => withBtn(copy, async () => {
      try {
        const result = await api('/api/admin/members/' + Number(form.dataset.mid) + '/login-code', {});
        if (!result.ok || !result.code) throw Error(result.error || '无法生成该成员的一次性登录码');
        const link = publicOrigin + '/app#code=' + encodeURIComponent(result.code);
        if (copyText(link)) toast('已复制一次性登录链接（10 分钟内有效，只能使用一次）', 'ok');
        else prompt('请手动复制登录链接', link);
      } catch (e) { teamError(e); }
    });
  });
  if (r.admin && !r.token_only) await loadInvitations();
}
async function openTeams() {
  rememberTeam(); $('teamError').textContent = ''; $('newInvite').hidden = true;
  // 没有成员令牌时必须先确认账号已登录：未登录（如刚退出账号）停在登录页，绝不显示空白工作台
  if (!TOKEN) {
    try { await loadAccount(); } catch (_) { ACCOUNT = null; }
    if (!ACCOUNT) { $('app').classList.remove('no-team'); showLogin(); return; }
  }
  // 还没有团队（没有成员令牌）时显示欢迎页，不展示需要团队数据的空仪表盘
  $('app').classList.toggle('no-team', !TOKEN);
  if (typeof hubManage === 'function') {
    $('app').hidden = false; $('login').hidden = true;
    if (!$('manage-team').open) hubManage('team');
  }
  try {
    await loadCurrentTeam(); if (TOKEN) await loadAccount();
    if (!TOKEN && typeof showWelcome === 'function') showWelcome();
    if (typeof updateClosure === 'function') updateClosure();
    // Token-entered teams are never shown inside an account session.
    const items = ACCOUNT ? [] : savedTeams(); $('savedTeamSection').hidden = !items.length;
    $('savedTeams').innerHTML = items.map((t, i) => `<button class="team-choice" data-saved="${i}"><b>${esc(t.name)}</b><span class="sub">${esc(t.member)}${t.token === TOKEN ? ' · 当前团队' : ' · 进入团队'}</span></button>`).join('');
    $('savedTeams').querySelectorAll('[data-saved]').forEach(b => b.onclick = () => enterToken(items[+b.dataset.saved].token, 'token'));
    if (pendingInvite) { $('joinCode').value = pendingInvite; $('joinCode').focus(); }
  } catch (e) { teamError(e); }
}
document.addEventListener('click', e => { if (e.target.closest?.('#teambtn')) openTeams(); });   // #teambtn 由 workspace.js 稍后创建
$('manageAccount').onclick = openTeams;
$('teamClose').onclick = () => hubManage('team',false);
$('accountOpen').onclick = () => { rememberTeam(); showLogin(); hubManage('team',false); authMode('signin'); siteViews.show('signin'); };
$('teamExit').onclick = () => {
  clearWorkspaceDrafts(workspaceDraftScope());
  rememberTeam(); localStorage.removeItem('tm_token'); location.reload();
};
/* 退出账号：无论服务端会话是否已失效，都清掉本机的团队令牌、项目缓存与本地保存团队并回到登录页 */
async function signOut() {
  let account = ME?.account_id || ACCOUNT?.id;
  if (!account) try { account = (await accountApi('me')).account.id; } catch { /* existing session ended */ }
  clearWorkspaceDrafts(account ? `${workspaceDraftPrefix}account/${account}/` : workspaceDraftScope());
  try { await accountApi('logout', {}); } catch (_) { /* 会话已失效时同样退出 */ }
  ['tm_token', 'tm_entry', 'tm_tool', 'tm_saved_teams'].forEach(k => localStorage.removeItem(k));
  Object.keys(localStorage).filter(k => k.startsWith('tm_project_')).forEach(k => localStorage.removeItem(k));
  location.replace(location.pathname);
}
$('accountLogout').onclick = signOut;
$('linkAccount').onclick = e => withBtn(e.currentTarget, async () => {
  try { await teamApi('/link-account', {}); enterToken(TOKEN); } catch (e) { teamError(e); }
});
$('createTeamForm').onsubmit = e => {
  e.preventDefault(); withBtn(e.submitter, async () => {
    try {
      const r = await accountApi('teams', {name: $('newTeamName').value, kind: defaultProjectKind()});
      if (r.model_account === 'pending') localStorage.setItem('tm_team_setup', r.team_id);
      enterToken(r.token);
    } catch (e) { teamError(e); }
  });
};
$('joinTeamForm').onsubmit = e => {
  e.preventDefault(); withBtn(e.submitter, async () => {
    try {
      let code = $('joinCode').value.trim();
      if (code.includes('#')) code = new URLSearchParams(code.split('#')[1]).get('invite') || '';
      const r = await accountApi('join', {code}); pendingInvite = ''; enterToken(r.token);
    } catch (e) { teamError(e); }
  });
};
$('teamEditForm').onsubmit = e => {
  e.preventDefault(); withBtn(e.submitter, async () => {
    try {
      await teamApi('', {name: $('teamName').value, track: $('teamTrack').value, brief: $('teamBrief').value});
      await refresh();
      await loadAccount();
      await refreshProjects();
      rememberTeam();
      toast('团队资料已保存', 'ok');
    }
    catch (e) { teamError(e); }
  });
};
$('inviteForm').onsubmit = e => {
  e.preventDefault(); withBtn(e.submitter, async () => {
    try {
      const r = await teamApi('/invitations', {label: $('inviteLabel').value});
      $('inviteUrl').value = publicOrigin + '/#invite=' + encodeURIComponent(r.code); $('newInvite').hidden = false;
      await loadInvitations();
    } catch (e) { teamError(e); }
  });
};
$('copyInvite').onclick = async () => {
  $('inviteUrl').select();
  try { await navigator.clipboard.writeText($('inviteUrl').value); toast('邀请链接已复制', 'ok'); }
  catch (_) { toast('链接已选中，按 Ctrl+C 复制'); }
};
const _startAccounts = () => {
  if (pendingInvite) {
    openTeams().then(() => { if (!ACCOUNT) { hubManage('team',false); showLogin(); authMode('signup'); $('loginerr').textContent = '注册或登录后，确认加入邀请团队。'; } });
  } else if (!TOKEN) {
    accountApi('me').then(r => { ACCOUNT = r.account; openTeams(); }).catch(() => {});
  }
};
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', _startAccounts, {once: true});
else _startAccounts();
async function loadEnterpriseSignIn() {
  const form = document.getElementById('ssoLogin');
  const enroll = document.getElementById('ssoEnroll');
  if (!form || !enroll) return;
  const response = await fetch('/api/accounts/sso', {credentials: 'same-origin'}).then(r => r.json()).catch(() => null);
  const providers = response?.providers || [];
  for (const provider of providers) {
    const link = document.createElement('a');
    link.className = 'btn ghost';
    link.href = '/auth/sso/' + encodeURIComponent(provider.id) + '/start';
    link.textContent = provider.label + ' 登录';
    form.append(link);
    const binding = document.createElement('form');
    binding.method = 'post';
    binding.action = '/api/accounts/sso/' + encodeURIComponent(provider.id) + '/bind';
    const button = document.createElement('button');
    button.className = 'btn ghost';
    button.textContent = '绑定 ' + provider.label;
    binding.append(button);
    enroll.append(binding);
  }
  form.hidden = enroll.hidden = !providers.length;
}
document.addEventListener('DOMContentLoaded', () => { loadEnterpriseSignIn().catch(() => {}); }, {once: true});

/* 协议版本提高后，老用户登录时提示重新确认；不阻塞已打开的会话，选择“稍后再看”后本次浏览不再提示。 */
function checkLegal(legal) {
  const dlg = $('legalDialog');
  if (!dlg || !legal?.needs_consent || dlg.open || sessionStorage.getItem('tm_legal_later') === legal.version) return;
  $('legalVersion').textContent = legal.version; $('legalError').textContent = '';
  dlg.dataset.version = legal.version;
  dlg.showModal();
}
$('legalAgree').onclick = e => withBtn(e.currentTarget, async () => {
  try { await accountApi('consent', {agree: true, version: $('legalDialog').dataset.version}); $('legalDialog').close(); toast('已确认最新的用户协议和隐私政策', 'ok'); }
  catch (err) { $('legalError').textContent = err.message; }
});
$('legalLater').onclick = () => { sessionStorage.setItem('tm_legal_later', $('legalDialog').dataset.version || ''); $('legalDialog').close(); };
