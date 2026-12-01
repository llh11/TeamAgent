/* 设置抽屉: 上游模型、赛题、预算、成员与安装命令。依赖 app.js 里的 $ api esc toast waitJob withBtn。 */
function openDrawer(on) { hubManage('settings',on); if(on&&TOKEN)loadSettings(); }
function openMine(on) { hubManage('connection',on); if(on&&TOKEN)loadMine(); }
$('setbtn').onclick = () => openDrawer(true);
$('mybtn').onclick = () => openMine(true);
$('closebtn').onclick = () => openDrawer(false);
$('myclose').onclick = () => openMine(false);
$('veil').onclick = () => { openDrawer(false); openMine(false); };
document.addEventListener('keydown', e => { if (e.key === 'Escape') { openDrawer(false); openMine(false); } });

async function loadMine() {
  loadMcpToken();
  const r = await api('/api/me/budget');
  if (!r.ok) return toast(r.error || '读取失败', 'bad');
  const m = r.me;
  $('m_info').textContent = `已用 ¥${m.spent}，还剩 ¥${m.remaining}，当前上限 ¥${m.budget}`;
  const p = m.budget ? m.spent / m.budget * 100 : 0;
  $('m_bar').style.width = Math.min(100, p) + '%'; $('m_bar').classList.toggle('hot', p > 80);
  $('m_budget').value = m.budget; $('m_budget').min = m.min_budget; $('m_budget').max = m.max_budget;
  $('m_range').textContent = `可设范围 ¥${m.min_budget} 到 ¥${m.max_budget}。总预算扣掉储备金后，队友已占的部分不能再分给你。`;
  $('m_base').value = r.relay_url ? r.relay_url + '/v1' : '管理员还没有配置';
  $('m_key').value = r.relay_key;
  if ($('reminder_url')) $('reminder_url').value = publicOrigin + '/api/me/reminders';
}
$('reminder_copy')?.addEventListener('click', () => {
  if (copyText($('reminder_url').value)) toast('提醒接口地址已复制', 'ok');
  else prompt('请手动复制：', $('reminder_url').value);
});
$('reminder_test')?.addEventListener('click', async () => {
  const r = await api('/api/me/reminders');
  if (!r.ok) return toast(r.error || '读取提醒失败', 'bad');
  const text = r.voice_text || '当前没有待处理提醒';
  $('reminder_preview').textContent = '播报文案：' + text;
  if (typeof window !== 'undefined' && 'speechSynthesis' in window && typeof SpeechSynthesisUtterance === 'function') {
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = 'zh-CN';
      window.speechSynthesis.speak(u);
    } catch (e) {
      toast('浏览器语音播报不可用，已显示文字文案');
    }
  } else {
    toast('当前浏览器不支持语音朗读，已显示文字文案');
  }
});
$('m_save').onclick = e => withBtn(e.currentTarget, async () => {
  const r = await api('/api/me/budget', {budget: $('m_budget').value});
  if (!r.ok) return toast(r.error || '保存失败', 'bad');
  toast('额度已更新为 ¥' + r.budget, 'ok'); loadMine(); refresh();
});

/* 站点是 http，浏览器不提供 navigator.clipboard，只能用 execCommand */
function copyText(s) {
  const t = document.createElement('textarea'); t.value = s; t.style.cssText = 'position:fixed;opacity:0';
  document.body.appendChild(t); t.select();
  let ok = false; try { ok = document.execCommand('copy'); } catch (e) {}
  t.remove(); return ok;
}

$('mcp_url').value = publicOrigin + '/mcp';
$('mcp_http').hidden = !publicOrigin.startsWith('http:');
let mcpActive = null;
let mcpRequest = 0;
function showMcpState(active, scope) {
  mcpActive = active;
  const access = scope === 'account' ? '可访问账号加入的团队' : '仅可访问当前团队';
  $('mcp_status').textContent = (active ? '个人 Token 已启用' : '尚未启用个人 Token') + ' · ' + access;
  $('mcp_generate').textContent = active ? '重新生成 Token' : '生成个人 Token';
  $('mcp_generate').disabled = false;
  $('mcp_revoke').hidden = !active;
  $('mcp_revoke').disabled = !active;
}
function showMcpSecret(token = '') {
  $('mcp_value').value = token;
  $('mcp_new').hidden = !token;
}
async function loadMcpToken() {
  if (!TOKEN) return;
  const attempt = ++mcpRequest;
  try {
    const r = await api('/api/me/mcp-token');
    if (attempt !== mcpRequest) return;
    if (!r.ok) throw new Error(r.error);
    showMcpState(r.active, r.scope);
  } catch (e) {
    if (attempt === mcpRequest) $('mcp_status').textContent = '读取令牌状态失败。重新打开本地接入可重试。';
  }
}
async function changeMcpToken(action) {
  if (mcpActive && !confirm(action === 'revoke' ? '撤销后，使用该 Token 的 MCP 客户端会立即断开。' :
    '重新生成后，旧 Token 会立即失效。')) return;
  ++mcpRequest;
  $('mcp_generate').disabled = true;
  $('mcp_revoke').disabled = true;
  try {
    const r = await api('/api/me/mcp-token', {action});
    if (!r.ok) throw new Error(r.error);
    showMcpSecret(document.getElementById('manage-connection')?.open ? r.token : '');
    showMcpState(r.active, r.scope);
    toast(r.active ? '个人 MCP Token 已生成' : '个人 MCP Token 已撤销', 'ok');
  } catch (e) {
    toast(e.message || '更新 Token 失败', 'bad');
    await loadMcpToken();
  }
}
$('mcp_generate').onclick = () => changeMcpToken('generate');
$('mcp_revoke').onclick = () => changeMcpToken('revoke');
for (const [button, input, label] of [['mcp_copy_url', 'mcp_url', '地址'], ['mcp_copy_token', 'mcp_value', 'Token']]) {
  $(button).onclick = async () => {
    try {
      if (!navigator.clipboard) throw new Error();
      await navigator.clipboard.writeText($(input).value);
    } catch {
      if (!copyText($(input).value)) {
        $(input).select();
        return toast('请手动复制已选中的' + label, 'bad');
      }
    }
    toast(label + '已复制', 'ok');
  };
}

async function loadSettings() {
  const r = await api('/api/admin/settings');
  if (!r.ok) return toast(r.error || '读取设置失败', 'bad');
  const c = r.config, u = r.relay || {};
  $('seterr').textContent = r.relay_error ? 'relay 连接异常: ' + r.relay_error : '';
  /* 账号新建的团队: 说明当前使用平台模型(受网站管理员设定的平台额度约束)还是团队自己的模型 */
  const pf = u.platform; let box = $('s_platform');
  if (!box) { box = document.createElement('div'); box.id = 's_platform'; box.className = 'sub'; $('s_url').previousElementSibling.before(box); }
  box.hidden = !pf;
  if (pf) box.innerHTML = pf.mode === 'own'
    ? `本团队使用<b>自己配置的模型</b>，费用、单价与额度由团队自理。<button type="button" class="btn ghost" id="s_clear_up">改回平台模型</button>`
    : `本团队使用<b>平台模型</b>${pf.disabled ? '（网站管理员未开通）' : ''}：平台额度 ¥${Number(pf.quota).toFixed(2)}，已用 ¥${Number(pf.spent).toFixed(2)}，按平台单价计费。填写下方上游地址与 Key 并保存，即改用团队自己的模型，不再消耗平台额度。`;
  $('s_clear_up')?.addEventListener('click', async ev => { if (!confirm('清除团队自己的模型配置，改回平台模型？')) return; const j = await api('/api/admin/settings', {clear_upstream: true}); toast(j.ok && !j.relay_error ? '已改回平台模型' : (j.relay_error || j.error), j.ok && !j.relay_error ? 'ok' : 'bad'); loadSettings(); });
  $('s_url').value = u.upstream_url || ''; $('s_key').value = '';
  $('s_keyst').textContent = u.has_key ? '(已设置 ...' + u.key_tail + ')' : '(未设置)';
  $('s_models').value = (u.models || []).join(',');
  $('s_def').value = c.default_model || 'deepseek-chat'; $('s_plan').value = c.planner_model || 'deepseek-chat';
  $('s_name').value = c.project_name || ''; $('s_track').value = c.track || ''; $('s_brief').value = c.brief || '';
  $('s_total').value = c.total_budget; if ($('s_gift')) $('s_gift').value = c.gift_cny ?? 0; $('s_dur').value = c.duration_min;
  loadPricingEditor(c.prices, u.models); downgradeConfig={...(c.downgrade||{})}; $('s_dg_limit').value=downgradeConfig.below_cny??0; $('s_dg_model').value=downgradeConfig.model||''; $('downgrade-models').innerHTML=(u.models||[]).map(m=>`<option value="${esc(m)}"></option>`).join('');
  $('s_site').value = c.deploy_site || 'demo';
  if ($('s_confirm')) $('s_confirm').checked = !!c.require_owner_confirm;
  $('s_members').innerHTML = r.members.map(m => {
    const readonly = !ME?.owner && m.id !== ME?.id && (m.role === 'admin' || m.token === null);
    const dis = readonly ? ' disabled' : '';
    return `<div class="mem"${readonly ? ' data-readonly="1"' : ''}><input data-id="${m.id}" data-f="name" value="${esc(m.name)}" placeholder="成员姓名"${dis}>
      <input data-id="${m.id}" data-f="skills" placeholder="擅长领域知识与经验" value="${esc(m.skills)}"${dis}>
      <input data-id="${m.id}" data-f="ai_experience" placeholder="使用 AI 的经验（擅长工具/提示词/审查方法）" value="${esc(m.ai_experience || '')}"${dis}>
      <input data-id="${m.id}" data-f="ai_endpoint" list="endpoint-presets" placeholder="人机终端端口（如 Studio / WorkBuddy / 小豆）" value="${esc(m.ai_endpoint || '')}"${dis}>
      ${m.token ? `<span style="display:flex;gap:6px;flex-wrap:wrap"><button class="btn ghost" data-copy="${esc(publicOrigin + '/#t=' + encodeURIComponent(m.token))}" data-label="复制登录链接">复制登录链接</button>
</span>` : '<span class="sub">仅团队所有者可编辑所有者或其他管理员资料及查看其登录链接</span>'}</div>`;
  }).join('');
  document.querySelectorAll('[data-copy]').forEach(b => b.onclick = () => {
    if (copyText(b.dataset.copy)) { b.textContent = '已复制'; setTimeout(() => b.textContent = b.dataset.label, 1500); }
    else prompt('请手动复制：', b.dataset.copy);
  });
}

let downgradeConfig={};
function readDowngrade(){
 const value=$('s_dg_limit').value,limit=Number(value);
 if(value.trim()===''||!Number.isFinite(limit)||limit<0)throw Error('请输入不小于 0 的额度阈值');
 return {...downgradeConfig,below_cny:limit,model:$('s_dg_model').value.trim()};
}

$('s_save').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const ms = {};
    document.querySelectorAll('#s_members input:not(:disabled)').forEach(i => { (ms[i.dataset.id] = ms[i.dataset.id] || {id: +i.dataset.id})[i.dataset.f] = i.value; });
    const r = await api('/api/admin/settings', {
      upstream_url: $('s_url').value.trim(), upstream_key: $('s_key').value.trim(),
      models: $('s_models').value.split(',').map(s => s.trim()).filter(Boolean),
      default_model: $('s_def').value.trim(), planner_model: $('s_plan').value.trim(),
      project_name: $('s_name').value, track: $('s_track').value, brief: $('s_brief').value,
      total_budget: +$('s_total').value, ...($('s_gift') ? {gift_cny: +$('s_gift').value} : {}), duration_min: +$('s_dur').value,
      prices: readPricingEditor(), deploy_site: $('s_site').value.trim(), downgrade: readDowngrade(),
      ...($('s_confirm') ? {require_owner_confirm: $('s_confirm').checked} : {}), members: Object.values(ms)});
    if (!r.ok) return toast(r.error || '保存失败', 'bad');
    toast(r.relay_error ? '已保存, 但 relay 异常: ' + r.relay_error : '设置已保存', r.relay_error ? 'bad' : 'ok');
    loadSettings(); refresh();
  } catch (err) { toast(err.message, 'bad'); }
});

$('s_test').onclick = e => withBtn(e.currentTarget, async () => {
  $('s_msg').textContent = '测试中...';
  const r = await api('/api/admin/test-llm', {});
  if (!r.ok) { $('s_msg').textContent = ''; return toast(r.error || '失败', 'bad'); }
  const j = await waitJob(r.job_id);
  if (j.state === 'done') { $('s_msg').textContent = `连接正常: ${j.result.reply} (${j.result.ms}ms)`; toast('模型连接正常', 'ok'); }
  else { $('s_msg').textContent = ''; toast('连接失败: ' + ((j.result || {}).error || ''), 'bad'); }
});
