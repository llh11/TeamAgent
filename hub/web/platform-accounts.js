const platformAccounts = (() => {
  const byId = id => document.getElementById(id);
  const dialog = byId('pf-account-dialog');
  const tbody = byId('pf-account-rows');
  const status = byId('pf-account-status');
  const error = byId('pf-account-error');
  const signout = byId('pf-account-signout');
  const block = byId('pf-account-block');
  const form = byId('pf-account-name');
  const search = byId('pf-account-q');
  const filter = byId('pf-account-filter');
  let page = 1;
  let accounts = [];
  let active;
  let currentAccount;
  let generation = 0;
  let debounce;
  let saving = false;

  function renderRow(account) {
    const identity = account.site_admin ? '网站管理员' : '普通账号';
    const badge = account.blocked_at ? '<span class="pf-tag bad">暂停登录</span>' : '<span class="pf-tag ok">可登录</span>';
    const date = new Date(account.created * 1000).toLocaleDateString('zh-CN', {timeZone: 'Asia/Shanghai'});
    return '<tr><td><b>' + esc(account.username) + '</b><div class="pf-mut">' + esc(account.name) + '</div></td><td>' +
      identity + '</td><td>' + badge + '</td><td>' + number.format(account.teams) + '</td><td>' +
      number.format(account.sessions) + '</td><td>' + date + '</td><td><button class="pf-btn ghost" data-account-id="' +
      account.id + '">管理</button></td></tr>';
  }

  async function load() {
    const current = ++generation;
    status.textContent = '正在读取账号…';
    const pagination = byId('pf-account-pagination');
    pagination.hidden = true;
    try {
      const query = new URLSearchParams({q: search.value.trim(), status: filter.value, page});
      const data = await api('/api/platform/accounts?' + query);
      if (current !== generation) return;
      accounts = data.rows;
      currentAccount = data.me;
      status.textContent = '共 ' + number.format(data.total) + ' 个匹配账号';
      tbody.innerHTML = accounts.map(renderRow).join('') || '<tr><td colspan="7" class="pf-mut">没有符合条件的账号</td></tr>';
      page = data.page;
      pagination.hidden = data.pages <= 1;
      byId('pf-account-page').textContent = data.page + ' / ' + data.pages;
      byId('pf-account-prev').disabled = data.page <= 1;
      byId('pf-account-next').disabled = data.page >= data.pages;
    } catch (err) {
      if (current !== generation) return;
      tbody.replaceChildren();
      status.textContent = '账号加载失败。' + err.message;
    }
  }

  function refreshActions() {
    const own = active.id === currentAccount;
    signout.hidden = own;
    block.hidden = own || !!active.site_admin;
    block.textContent = active.blocked_at ? '恢复登录' : '暂停登录';
    signout.disabled = saving || Number(active.sessions) === 0;
    block.disabled = saving;
    form.querySelector('button').disabled = saving;
  }

  const creditForm = byId('pf-account-credit');
  function showCredit(credit, tokenpay) {
    creditForm.elements.amount.value = credit ? credit.granted : '';
    byId('pf-account-credit-state').textContent = !credit ? '正在读取…' :
      (credit.claimed ? '已用 ' + yuan(credit.spent) + '，剩余 ' + yuan(credit.left) : '尚未发放') + (tokenpay ? ' · 已连接 TokenPay' : tokenpay === false ? ' · 未连接 TokenPay' : '');
  }
  creditForm.onsubmit = async event => {
    event.preventDefault();
    const account = active;
    error.textContent = '';
    try {
      const data = await api('/api/platform/accounts/' + account.id, {action: 'credit', amount: creditForm.elements.amount.value});
      if (dialog.open && active === account) showCredit(data.credit);
      toast('赠送额度已保存');
    } catch (err) { error.textContent = err.message; }
  };

  async function openDialog(account) {
    active = {...account};
    byId('pf-account-title').textContent = account.username;
    form.elements.name.value = account.name;
    showCredit(null);
    error.textContent = '';
    refreshActions();
    const teams = byId('pf-account-teams');
    teams.innerHTML = '<li class="pf-mut">正在读取所属团队…</li>';
    dialog.showModal();
    try {
      const data = await api('/api/platform/accounts/' + account.id);
      if (!dialog.open || active.id !== account.id) return;
      teams.innerHTML = data.teams.map(team => '<li>' + esc(team.name) + ' <span class="pf-mut">· ' +
        (team.owner ? '所有者' : team.role === 'admin' ? '管理员' : '成员') + '</span></li>').join('') ||
        '<li class="pf-mut">暂未加入团队</li>';
      showCredit(data.credit, data.tokenpay);
    } catch (err) {
      if (dialog.open && active.id === account.id) teams.textContent = err.message;
    }
  }

  async function change(action, values = {}) {
    if (saving) return;
    const account = active;
    saving = true;
    error.textContent = '';
    refreshActions();
    try {
      await api('/api/platform/accounts/' + account.id, {action, ...values});
      if (action === 'rename') invalidateAccountLabels();
      if (action === 'block' || action === 'signout') account.sessions = 0;
      if (action === 'block') account.blocked_at = Date.now() / 1000;
      if (action === 'unblock') account.blocked_at = null;
      toast({rename: '显示名已保存', signout: '网页会话已结束', block: '账号登录已暂停', unblock: '账号登录已恢复'}[action]);
      await load();
    } catch (err) {
      if (dialog.open && active === account) error.textContent = err.message;
      else toast(err.message, true);
    } finally {
      saving = false;
      if (dialog.open) refreshActions();
    }
  }

  tbody.onclick = event => {
    const button = event.target.closest('[data-account-id]');
    if (!button) return;
    const account = accounts.find(row => row.id === Number(button.dataset.accountId));
    if (account) openDialog(account);
  };
  search.oninput = () => {
    page = 1;
    clearTimeout(debounce);
    debounce = setTimeout(load, 230);
  };
  filter.onchange = () => { page = 1; clearTimeout(debounce); load(); };
  byId('pf-account-prev').onclick = () => { page--; load(); };
  byId('pf-account-next').onclick = () => { page++; load(); };
  byId('pf-account-close').onclick = () => dialog.close();
  form.onsubmit = event => {
    event.preventDefault();
    change('rename', {name: form.elements.name.value});
  };
  signout.onclick = () => { if (confirm('结束 ' + active.username + ' 的全部网页会话？')) change('signout'); };
  /* 第 15 段：按账号导出个人数据、立即清理已过保留期的解散团队归档 */
  const exportBtn = document.createElement('button'); exportBtn.type = 'button'; exportBtn.className = 'pf-btn ghost'; exportBtn.textContent = '导出个人数据';
  const purgeBtn = document.createElement('button'); purgeBtn.type = 'button'; purgeBtn.className = 'pf-btn ghost'; purgeBtn.textContent = '立即清理';
  block.after(exportBtn, purgeBtn);
  exportBtn.onclick = async () => {
    error.textContent = '';
    try {
      const data = await api('/api/platform/accounts/' + active.id, {action: 'export'});
      const url = URL.createObjectURL(new Blob([JSON.stringify(data.export, null, 2)], {type: 'application/json'}));
      const link = document.createElement('a'); link.href = url; link.download = active.username + '-个人数据.json'; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast('个人数据已导出');
    } catch (err) { error.textContent = err.message; }
  };
  purgeBtn.onclick = async () => {
    if (!confirm('立即清理所有已解散且超过 7 天保留期的团队数据？清理后无法恢复。')) return;
    error.textContent = '';
    try {
      const data = await api('/api/platform/accounts/' + active.id, {action: 'purge'});
      toast(data.purged.length ? '已清理 ' + data.purged.length + ' 个团队归档' : '没有需要清理的团队归档');
    } catch (err) { error.textContent = err.message; }
  };
  block.onclick = () => {
    if (active.blocked_at) change('unblock');
    else if (confirm('暂停 ' + active.username + ' 的账号登录并结束已登录的会话？')) change('block');
  };
  byId('pf-account-visits').onclick = () => {
    dialog.close();
    platformTraffic.forAccount(active.username);
    location.hash = 'traffic';
  };
  return {open() { clearTimeout(debounce); load(); }};
})();
