/* 设置抽屉: 上游模型、项目说明、预算、成员与安装命令。依赖 app.js 里的 $ api esc toast waitJob withBtn。 */
function openDrawer(on) { hubManage('settings',on); if(on&&TOKEN)loadSettings(); }
function openMine(on) { hubManage('connection',on); if(on&&TOKEN)loadMine(); }
/* 第 08 步起 #setbtn / #mybtn 由 workspace.js 在后面的脚本包里创建，这里用事件委托，避免启动时找不到元素而中断后续脚本 */
document.addEventListener('click', e => {
  if (e.target.closest?.('#setbtn')) openDrawer(true);
  else if (e.target.closest?.('#mybtn')) openMine(true);
});
$('closebtn').onclick = () => openDrawer(false);
$('myclose').onclick = () => openMine(false);

async function loadWinDownload() {
  const r = await fetch('/download/teamagent/windows/info').then(x => x.json()).catch(() => null);
  if (!r || !r.ok) return;
  const link = $('win_dl'), note = $('win_dl_note');
  if (!r.available) {
    link.hidden = true;
    note.textContent = 'Windows 客户端可执行程序还没有准备好，请联系网站管理员检查部署。';
  } else if (r.source === 'exe') {
    link.hidden = false;
    link.textContent = '下载 Windows 客户端（TeamAgent.exe）';
    const mb = r.size ? ` · ${(r.size / (1024 * 1024)).toFixed(1)} MB` : '';
    const ver = r.version ? `v${r.version}` : '';
    const sha = r.short_sha && r.short_sha !== r.version ? ` · #${r.short_sha}` : '';
    const built = r.built_at ? ` · 构建于 ${r.built_at.slice(0, 10)}` : '';
    note.textContent = `单文件可执行程序${ver ? `（${ver}${sha}${built}${mb}）` : ''}，下载后直接双击运行，用网站账号登录即可。旧版 Python 用户直接运行本程序即可迁移，原 ~/.teamhub 配置自动保留。`;
  } else {
    link.hidden = false;
    link.textContent = '下载 Windows 免安装版';
    note.textContent = '解压整个压缩包，打开 TeamAgent.exe，用网站账号登录并选择团队。';
  }
}
async function loadMine() {
  loadMcpToken();
  loadMcpClients();
  loadWinDownload();
  const r = await api('/api/me/budget');
  if (!r.ok) return toast(r.error || '读取失败', 'bad');
  const m = r.me;
  $('m_info').textContent = `已用 ¥${m.spent}，还剩 ¥${m.remaining}，当前上限 ¥${m.budget}`;
  const p = m.budget ? m.spent / m.budget * 100 : 0;
  $('m_bar').style.width = Math.min(100, p) + '%'; $('m_bar').classList.toggle('hot', p > 80);
  $('m_budget').value = m.budget; $('m_budget').min = m.min_budget; $('m_budget').max = m.max_budget;
  $('m_range').textContent = `可设范围 ¥${m.min_budget} 到 ¥${m.max_budget}。总预算扣掉储备金后，队友已占的部分不能再分给你。`;
  $('m_save').disabled = false;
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
  $('m_result').textContent = '正在保存我的额度…';
  const r = await api('/api/me/budget', {budget: $('m_budget').value});
  $('m_result').textContent = r.ok ? `我的额度已更新为 ¥${r.budget}。团队预算与单价未改变。` : (r.error || '保存失败');
  $('m_result').classList.toggle('bad', !r.ok);
  if (!r.ok) return;
  loadMine(); refresh();
});
/* 用量、预算与接入互相可达：按钮直接打开对应分页并定位到小节 */
document.addEventListener('click', e => {
  const b = e.target.closest('[data-go-usage],[data-go-settings]');
  if (!b) return;
  if (b.hasAttribute('data-go-usage')) { hubManage('usage'); loadMine(); $('my-quota')?.scrollIntoView({block: 'start'}); return; }
  const card = b.dataset.goSettings || 'set-model';
  enterSettings({'set-project': 'project', 'set-features': 'features'}[card] || 'model'); loadSettings();
  document.getElementById(card)?.scrollIntoView({block: 'start'});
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
function showMcpState(active, scope, expiresAt) {
  mcpActive = active;
  const access = scope === 'account' ? '可访问账号加入的团队' : '仅可访问当前团队';
  $('mcp_status').textContent = (active ? '个人 Token 已启用' : '尚未启用个人 Token') + ' · ' + access +
    (active && expiresAt ? ' · 到期 ' + new Date(expiresAt * 1000).toLocaleString() : '');
  $('mcp_generate').textContent = active ? '重新生成 Token' : '生成个人 Token';
  $('mcp_generate').disabled = false;
  $('mcp_revoke').hidden = !active;
  $('mcp_revoke').disabled = !active;
}
let mcpSecret = '', mcpClients = null, mcpClientsRequest = 0;
const MCP_PLACEHOLDER = '<YOUR_TEAMAGENT_MCP_TOKEN>';
function showMcpSecret(token = '') {
  mcpSecret = token;
  $('mcp_value').value = token;
  $('mcp_new').hidden = !token;
  renderMcpClient();
}
async function loadMcpClients() {
  const attempt = ++mcpClientsRequest;
  const r = await api('/api/me/mcp-config');
  if (attempt !== mcpClientsRequest) return;
  if (!r.ok) { $('mcp_client_hint').textContent = r.error || '读取客户端列表失败，重新打开本页可重试。'; return; }
  mcpClients = r;
  const sel = $('mcp_client'), saved = sel.value || localStorage.getItem('tm_mcp_client') || 'claude_code';
  sel.replaceChildren(...Object.entries(r.clients).map(([k, c]) => new Option(c.label || k, k)));
  sel.value = r.clients[saved] ? saved : Object.keys(r.clients)[0];
  $('mcp_protocols').textContent = `MCP 兼容版本：${(r.protocols || []).join(', ')} · A2A 版本：${(r.a2a_protocols || []).join(', ')}` +
    ((r.workflow_steps || []).length ? ` · 推荐联调动作：${r.workflow_steps.join(' → ')}` : '');
  $('mcp_idem').textContent = r.idempotency_example ? JSON.stringify(r.idempotency_example, null, 2) : '';
  renderMcpClient();
}
/* 生成配置：预览里不出现令牌；复制或下载时才填入本页内存中的新令牌 */
function mcpConfigText(c, token) {
  if (c.json) {
    const raw = JSON.stringify(c.json, null, 2);
    return token ? JSON.stringify(JSON.parse(raw, (k, v) => typeof v === 'string' ? v.split(MCP_PLACEHOLDER).join(token) : v), null, 2) : raw;
  }
  return c.toml || '';
}
function renderMcpClient() {
  const c = mcpClients?.clients?.[$('mcp_client').value];
  $('mcp_copy_config').disabled = $('mcp_download_config').disabled = !c;
  if (!c) return;
  localStorage.setItem('tm_mcp_client', $('mcp_client').value);
  const masked = '<已生成的个人 Token · 复制时自动填入>';
  $('mcp_config_title').textContent = `${c.label} · ${c.json ? 'JSON 配置' : 'TOML 配置'}`;
  $('mcp_config_out').textContent = c.json ? mcpConfigText(c, mcpSecret ? masked : '') : c.toml;
  $('mcp_config_note').textContent = c.toml
    ? 'Codex 从环境变量 TEAMAGENT_MCP_TOKEN 读取令牌：复制配置后，再用“只复制 Token”设置该环境变量。'
    : mcpSecret ? '复制的配置已包含本页新生成的 Token，可直接粘贴到客户端。' : `配置中的 ${MCP_PLACEHOLDER} 需替换为个人 Token；先在第 2 步生成，复制时会自动填入。`;
  const hint = $('mcp_client_hint');
  hint.textContent = c.pilot_role === 'existing_client_baseline' ? '已有客户端基线。' : c.pilot_role === 'new_client_pilot' ? '新增客户端试点。' : '';
  if (c.docs) {   // 第 27 步：每种工具附官方说明链接
    const a = document.createElement('a');
    a.href = c.docs; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = '查看该工具的官方接入说明';
    hint.append(hint.textContent ? ' ' : '', a);
  }
  $('mcp_cmd_wrap').hidden = !c.command;
  $('mcp_cmd').textContent = c.command || '';
}
$('mcp_client').addEventListener('change', renderMcpClient);
async function copyPlain(text, label) {
  try { if (!navigator.clipboard) throw new Error(); await navigator.clipboard.writeText(text); }
  catch { if (!copyText(text)) return toast('复制失败，请手动复制' + label, 'bad'); }
  toast(label + '已复制', 'ok');
}
$('mcp_copy_config').onclick = () => {
  const c = mcpClients?.clients?.[$('mcp_client').value];
  if (c) copyPlain(mcpConfigText(c, c.json ? mcpSecret : ''), '配置');
};
$('mcp_download_config').onclick = () => {
  const key = $('mcp_client').value, c = mcpClients?.clients?.[key];
  if (!c) return;
  const a = document.createElement('a');
  a.download = c.toml ? 'config.toml' : ['windsurf', 'antigravity'].includes(key) ? 'mcp_config.json' : 'mcp.json';
  a.href = URL.createObjectURL(new Blob([mcpConfigText(c, c.json ? mcpSecret : '')], {type: c.toml ? 'text/plain' : 'application/json'}));
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
$('mcp_copy_cmd').onclick = () => {   // 第 27 步：有本页新令牌时，复制的命令直接可执行
  const cmd = $('mcp_cmd').textContent;
  copyPlain(mcpSecret ? cmd.split(MCP_PLACEHOLDER).join(mcpSecret) : cmd, '命令');
};
/* 检查连接：有本页新令牌时，按客户端方式真实调用 /mcp；否则只核对令牌状态 */
$('mcp_check').onclick = e => withBtn(e.currentTarget, async () => {
  const out = $('mcp_check_result');
  out.classList.remove('bad');
  out.textContent = '正在检查…';
  if (!mcpSecret) {
    const r = await api('/api/me/mcp-token');
    out.textContent = !r.ok ? (r.error || '读取令牌状态失败') : r.active
      ? `个人 Token 有效${r.expires_at ? '，到期 ' + new Date(r.expires_at * 1000).toLocaleString() : ''}。本页不保存旧 Token，要实际调用一次服务，请重新生成后再检查。`
      : r.expires_at ? '个人 Token 已过期，请重新生成。' : '还没有可用的个人 Token，请先在第 2 步生成。';
    out.classList.toggle('bad', !r.ok || !r.active);
    return;
  }
  try {
    const res = await fetch('/mcp', {method: 'POST', headers: {'Content-Type': 'application/json', Accept: 'application/json', Authorization: 'Bearer ' + mcpSecret},
      body: JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/list', params: {}})});
    const d = await res.json().catch(() => null);
    if (!res.ok || d?.error) throw Error(d?.error?.message || `连接失败（${res.status}）`);
    const names = (d.result?.tools || []).map(t => t.name);
    out.textContent = `连接正常：服务可用，当前 Token 可调用 ${names.length} 个工具（${names.join('、')}）。`;
  } catch (err) {
    out.textContent = (err.message || '连接失败') + '。可以重新生成 Token 后再试。';
    out.classList.add('bad');
  }
});
async function loadMcpToken() {
  if (!TOKEN) return;
  const attempt = ++mcpRequest;
  try {
    const r = await api('/api/me/mcp-token');
    if (attempt !== mcpRequest) return;
    if (!r.ok) throw new Error(r.error);
    showMcpState(r.active, r.scope, r.expires_at);
  } catch (e) {
    if (attempt === mcpRequest) $('mcp_status').textContent = '读取令牌状态失败。重新打开「连接电脑端」可重试。';
  }
}
async function changeMcpToken(action) {
  const ttl = $('mcp_ttl_min');
  if (action === 'generate' && (!ttl.value || !ttl.reportValidity())) return;
  if (mcpActive && !confirm(action === 'revoke' ? '撤销后，使用该 Token 的 MCP 客户端会立即断开。' :
    '重新生成后，旧 Token 会立即失效。')) return;
  ++mcpRequest;
  $('mcp_generate').disabled = true;
  $('mcp_revoke').disabled = true;
  try {
    const r = action === 'generate'
      ? await api('/api/me/mcp-token/refresh', {scopes: $('mcp_scope').value, ttl_sec: Number(ttl.value) * 60})
      : await api('/api/me/mcp-token', {action});
    if (!r.ok) throw new Error(r.error);
    showMcpSecret(document.getElementById('manage-connection')?.open && r.token ? r.token : '');
    $('mcp_check_result').textContent = '';
    showMcpState(r.active, r.scope, r.expires_at);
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

const modelFieldIds = ['s_url', 's_models', 's_def', 's_plan', 's_key'];
const modelFieldValues = () => modelFieldIds.map(id => $(id).value.trim());
let savedModel = null, savedModelFields = null, settingsLoadId = 0;
const modelLabel = value => `${value.source === 'platform' ? '平台模型' : '团队模型'} · ${value.model}`;
const hasUnsavedModel = () => savedModelFields && modelFieldValues().some((value, i) => value !== savedModelFields[i]);
function showSavedModel() {
  $('s_test_config').textContent = savedModel ? `已保存配置：${modelLabel(savedModel)}。` +
    (hasUnsavedModel() ? ' 表单有未保存的变更，本次测试使用上方已保存的配置。' : '') : '正在读取已保存的模型配置…';
}
for (const id of modelFieldIds) $(id).addEventListener('input', showSavedModel);

/* 功能模块：团队所有者开关低频模块；网站管理员统一设置的模块只读 */
async function loadFeatureSettings() {
  const r = await api('/api/features');
  if (!r.ok) { $('s_features_result').textContent = r.error || '读取功能模块失败'; return; }
  renderFeatureSettings(r);
}
function renderFeatureSettings(r) {
  const lock = !r.can_edit;
  $('s_features').innerHTML = r.features.map(f => `<label class="feature-row"><input type="checkbox" data-feature-key="${esc(f.key)}" ${f.enabled ? 'checked' : ''} ${lock || f.site_locked ? 'disabled' : ''}>` +
    `<span><b>${esc(f.name)}</b><span class="sub">${esc(f.desc)}${(r.suggest || []).includes(f.key) ? ' 团队已有 2 名以上成员或已配置 AI 助手，可以开启。' : ''}${f.depends_names.length ? ' 需要先开启：' + f.depends_names.map(esc).join('、') + '。' : ''}${f.site_locked ? ' 由网站管理员统一设置。' : ''}</span></span></label>`).join('');
  $('s_features_core').textContent = '始终开启：' + r.core.join('、');
  $('s_features_save').hidden = lock;
  $('s_features_scope').textContent = lock ? '作用对象：整个团队。只有团队所有者可以开关，你可以查看当前状态。' : '作用对象：整个团队。关闭模块不会删除已有数据，重新开启后恢复。';
  applyFeatures(r.enabled);
}
$('s_features_save').onclick = async () => {
  const features = {};
  $('s_features').querySelectorAll('input[data-feature-key]:not(:disabled)').forEach(x => { features[x.dataset.featureKey] = x.checked; });
  const r = await api('/api/features', {features});
  $('s_features_result').textContent = r.ok ? '已保存' : (r.error || '保存失败，请稍后重试');
  if (r.ok) renderFeatureSettings(r);
};
async function loadSettings({keepDraft = true, keepUpstream = false} = {}) {
  loadFeatureSettings();
  const load = ++settingsLoadId;
  const r = await api('/api/admin/settings');
  if (load !== settingsLoadId) return;
  if (!r.ok) return toast(r.error || '读取设置失败', 'bad');
  const c = r.config, u = r.relay || {};
  const existing = keepDraft && (keepUpstream || hasUnsavedModel()) ? modelFieldValues() : null;
  $('seterr').textContent = r.relay_error || '';
  /* 账号新建的团队: 说明当前使用平台模型(受网站管理员设定的平台额度约束)还是团队自己的模型 */
  const pf = u.platform, box = $('s_platform');
  modelSource = r.model_source || (pf ? (u.provider === 'tokendance' ? 'tokendance' : pf.mode === 'platform' ? 'platform' : 'own') : 'own');
  modelViews = pf ? ['tokendance', ...(r.platform_available ? ['platform'] : []), 'own'] : ['own'];
  renderTokendance(pf, u);
  const projectName = (typeof projectData !== 'undefined' && projectData?.projects?.find(x => x.id === PROJECT_ID)?.name) || '';
  $('s_project_scope').textContent = `作用对象：当前项目${projectName ? '「' + projectName + '」' : ''}。不会修改模型、预算或单价。`;
  if (pf) box.innerHTML = modelSource === 'platform'
    ? `平台额度 ¥${Number(pf.quota).toFixed(2)}，已用 ¥${Number(pf.spent).toFixed(2)}${pf.disabled ? '（网站管理员暂未开通，调用会被拒绝）' : ''}。费用按平台单价计算，额度用完后请联系网站管理员或改用 TokenDance。`
    : `平台模型由网站提供，有额度上限，按平台单价计费。<button type="button" class="btn ghost" id="s_clear_up">改用平台模型</button>`;
  $('s_clear_up')?.addEventListener('click', async () => {
    if ($('s_save').disabled || $('s_test').disabled || !confirm('清除团队自己的模型配置，改用平台模型？')) return;
    const j = await api('/api/admin/settings', {clear_upstream: true});
    $('s_save_result').textContent = j.ok && !j.relay_error ? '已改用平台模型' : (j.relay_error || j.error || '保存失败');
    await loadSettings({keepDraft: !j.ok || !!j.relay_error});
  });
  $('s_url').value = u.upstream_url || ''; $('s_key').value = '';
  $('s_keyst').textContent = u.has_key ? '（已设置）' : r.relay_error ? '（状态暂不可读）' : '（未设置）';
  $('s_models').value = (u.models || []).join(',');
  $('s_def').value = c.default_model || 'deepseek-chat'; $('s_plan').value = c.planner_model || 'deepseek-chat';
  policyModelList();
  savedModel = r.model_connection || {source: pf?.mode === 'platform' ? 'platform' : 'team', model: $('s_plan').value};
  savedModelFields = modelFieldValues();
  if (existing) modelFieldIds.forEach((id, i) => {
    if (!keepUpstream || ['s_url', 's_models', 's_key'].includes(id)) $(id).value = existing[i];
  });
  showSavedModel();
  if (!$('s_test').classList.contains('busy')) $('s_test').disabled = false;
  $('s_track').value = c.track || '';
  $('s_timed').checked = !!c.timed;
  $('s_total').value = c.total_budget; if ($('s_gift')) $('s_gift').value = c.gift_cny ?? 0; $('s_dur').value = c.duration_min;
  loadPricingEditor(c.prices, u.models); downgradeConfig={...(c.downgrade||{})}; $('s_dg_limit').value=downgradeConfig.below_cny??0; $('s_dg_model').value=downgradeConfig.model||''; $('downgrade-models').innerHTML=(u.models||[]).map(m=>`<option value="${esc(m)}"></option>`).join('');
  $('s_site').value = c.deploy_site || 'demo';
  showModelView(modelViews.includes(modelView) ? modelView : modelSource);
}

/* 第 09 步：模型账户按来源展开。TokenDance 不显示单价编辑器（费用以实际扣费为准）；
   平台模型只显示额度与已用金额；自己的 API Key 在“高级”里填写地址、Key 和高级计价。 */
let modelSource = 'own', modelViews = ['own'], modelView = '';
const MODEL_SOURCE_NAMES = {tokendance: 'TokenDance', platform: '平台模型', own: '使用自己的 API Key'};
function showModelView(view) {
  if (!modelViews.includes(view)) view = modelViews.includes(modelSource) ? modelSource : modelViews[0];
  const legacy = modelViews.length === 1;
  $('s_source').hidden = legacy;
  document.querySelectorAll('[data-model-view]').forEach(b => {
    b.hidden = !modelViews.includes(b.dataset.modelView);
    b.classList.toggle('on', b.dataset.modelView === view);
    b.setAttribute('aria-pressed', b.dataset.modelView === view);
  });
  $('s_source_note').textContent = `当前使用：${MODEL_SOURCE_NAMES[modelSource]}` +
    (view !== modelSource ? `。下面是改用${MODEL_SOURCE_NAMES[view]}的设置，完成连接或保存后才会切换。` : '');
  $('s_td').hidden = view !== 'tokendance';
  $('s_platform').hidden = view !== 'platform';
  $('s_own').hidden = view !== 'own';
  if (view === 'own' && !$('s_own').dataset.touched) $('s_own').open = true;
  $('s_pricing').hidden = view !== 'own';
  const note = {tokendance: '费用以 TokenDance 实际扣费为准，无需设置单价。', platform: '费用按网站设定的平台单价计算，无需设置单价。'}[view];
  $('s_price_note').hidden = !note; $('s_price_note').textContent = note || '';
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-model-view]');
  if (!b) return;
  modelView = b.dataset.modelView;
  showModelView(modelView);
});

/* TokenDance：团队用自己的 TokenDance 账户支付模型费用。授权走 S256 PKCE，Key 只保存在中转，网页不接触。 */
const TD_PERIOD = {month: '每月', week: '每周', day: '每天', total: '总额'};
function renderTokendance(pf, u) {
  const box = $('s_td');
  if (!pf) return;
  const on = u.provider === 'tokendance';
  if (!box.dataset.intro) box.dataset.intro = $('s_td_state').textContent;
  $('s_td_connect').textContent = on ? '重新授权' : '连接 TokenDance';
  $('s_td_topup').hidden = $('s_td_refresh').hidden = $('s_td_auto').parentElement.hidden = !on;
  if (!on) { $('s_td_state').textContent = box.dataset.intro; return; }
  api('/api/model-account').then(r => { if (r?.ok) $('s_td_auto').checked = r.auto_reconcile; }).catch(() => {});
  const limit = u.limit ? `，限额 ${TD_PERIOD[u.quota_period] || ''} ¥${Number(u.limit).toFixed(2)}` : '，未设限额';
  $('s_td_state').textContent = `已连接 TokenDance（Key 末四位 ${u.key_tail || '—'}${limit}）。正在读取余额…`;
  loadTokendanceBalance(limit);
}
async function loadTokendanceBalance(limit = '') {
  const r = await api('/api/tokendance/status');
  if (!r.ok || !r.connected) { $('s_td_state').textContent = r.error || '暂时无法读取 TokenDance 状态'; return; }
  const base = `已连接 TokenDance（Key 末四位 ${r.key_tail || '—'}${limit || (r.limit ? `，限额 ${TD_PERIOD[r.quota_period] || ''} ¥${Number(r.limit).toFixed(2)}` : '，未设限额')}）`;
  $('s_td_state').textContent = r.error ? `${base}。${r.error}` : `${base}。账户余额 ¥${Number(r.balance || 0).toFixed(2)}，累计已用 ¥${Number(r.used || 0).toFixed(2)}。在「用量与费用」点「结算待定价调用」可按 TokenDance 实际扣费入账。`;
}
$('s_td_connect').onclick = e => withBtn(e.currentTarget, async () => {
  const raw = $('s_td_limit').value.trim();
  const r = await api('/api/tokendance/authorize', {limit: raw === '' ? null : Number(raw), quota_period: $('s_td_period').value});
  if (!r.ok) { $('s_td_msg').textContent = r.error || '无法发起授权'; return; }
  $('s_td_msg').textContent = '正在前往 TokenDance 确认授权，10 分钟内有效…';
  location.href = r.url;
});
$('s_td_auto').onchange = async e => {
  const r = await api('/api/model-account/settings', {auto_reconcile: e.target.checked});
  $('s_td_msg').textContent = r?.ok ? (r.auto_reconcile ? '已开启每日自动对账' : '已关闭每日自动对账，可在「用量与费用」手动结算') : (r?.error || '保存失败，请重试');
};
$('s_td_refresh').onclick = e => withBtn(e.currentTarget, () => loadTokendanceBalance());
$('s_td_topup').onclick = e => withBtn(e.currentTarget, async () => {
  const amount = Number(prompt('充值金额（整数元，1–100000）', '20'));
  if (!Number.isInteger(amount) || amount < 1 || amount > 100000) { if (amount) $('s_td_msg').textContent = '充值金额须为 1 至 100000 的整数'; return; }
  const win = window.open('', '_blank');
  const r = await api('/api/tokendance/topup', {amount});
  if (!r.ok) { win?.close(); $('s_td_msg').textContent = r.error || '创建充值会话失败'; return; }
  if (win) win.location = r.payment_url; else location.href = r.payment_url;
  $('s_td_msg').textContent = '已打开 TokenDance 支付页面。付款完成后点「刷新余额」。';
});
(function tokendanceReturn() {
  const q = new URLSearchParams(location.search), st = q.get('tokendance');
  if (!st || q.get('return_to') === 'onboarding') return;   // 建团队向导的回跳由 onboarding.js 处理
  q.delete('tokendance');
  history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : '') + location.hash);
  const text = {connected: '已连接 TokenDance，团队模型改为从 TokenDance 账户扣费', denied: '已取消 TokenDance 授权',
                expired: 'TokenDance 授权已超时，请重新连接', failed: '连接 TokenDance 失败，请重试'}[st];
  if (text) setTimeout(() => { toast(text, st === 'connected' ? 'ok' : 'bad'); if (typeof hubTab === 'function') hubTab('settings'); }, 900);
})();

let downgradeConfig={};
function readDowngrade(){
 const value=$('s_dg_limit').value,limit=Number(value);
 if(value.trim()===''||!Number.isFinite(limit)||limit<0)throw Error('请输入不小于 0 的额度阈值');
 return {...downgradeConfig,below_cny:limit,model:$('s_dg_model').value.trim()};
}

$('s_own').addEventListener('toggle', () => { $('s_own').dataset.touched = '1'; });
async function saveSettingsPart(button, result, payload, okText) {
  result.classList.remove('bad');
  result.textContent = '正在保存…';
  const r = await api('/api/admin/settings', payload);
  if (!r.ok) throw Error(r.error || '保存失败');
  result.textContent = r.relay_error ? `${okText} ${r.relay_error}` : okText;
  result.classList.toggle('bad', !!r.relay_error);
  return r;
}
/* 团队模型：只提交本卡片的字段；上游地址、Key 与模型列表只在改动时提交 */
$('s_save').onclick = e => withBtn(e.currentTarget, async () => {
  $('s_test').disabled = true;
  $('s_msg').textContent = '';
  const [url, models, def, plan, key] = modelFieldValues(), saved = savedModelFields || [];
  try {
    const r = await saveSettingsPart(e.currentTarget, $('s_save_result'), {
      ...(url !== saved[0] || key ? {upstream_url: url} : {}), ...(key ? {upstream_key: key} : {}),
      ...(models !== saved[1] ? {models: models.split(',').map(x => x.trim()).filter(Boolean)} : {}),
      default_model: def, planner_model: plan}, '设置已保存。');
    await loadSettings({keepDraft: !!r.relay_error, keepUpstream: !!r.relay_error});
    refresh();
  } catch (err) {
    $('s_save_result').textContent = err.message || '保存失败';
    $('s_save_result').classList.add('bad');
  } finally { $('s_test').disabled = !savedModel; }
});
$('s_project_save').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    await saveSettingsPart(e.currentTarget, $('s_project_result'),
      {track: $('s_track').value, duration_min: +$('s_dur').value, deploy_site: $('s_site').value.trim(), timed: $('s_timed').checked}, '项目参数已保存，模型与定价未改变。');
    refresh();
  } catch (err) { $('s_project_result').textContent = err.message; $('s_project_result').classList.add('bad'); }
});
$('s_budget_save').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    await saveSettingsPart(e.currentTarget, $('s_budget_result'), {
      total_budget: +$('s_total').value, ...($('s_gift') ? {gift_cny: +$('s_gift').value} : {}),
      prices: readPricingEditor(), downgrade: readDowngrade()}, '预算与计价已保存。成员个人额度未改变。');
    refresh();
  } catch (err) { $('s_budget_result').textContent = err.message; $('s_budget_result').classList.add('bad'); }
});

$('s_test').onclick = e => withBtn(e.currentTarget, async () => {
  $('s_save').disabled = true;
  let selection = modelLabel(savedModel);
  $('s_msg').textContent = `正在测试已保存配置（${selection}）…`;
  $('s_msg').style.color = '';
  try {
    const r = await api('/api/admin/test-llm', {});
    if (r.model_connection) selection = modelLabel(r.model_connection);
    if (!r.ok) {
      const err = r.error || '探测启动失败';
      $('s_msg').textContent = `已保存配置（${selection}）连接失败：${err}`;
      $('s_msg').style.color = 'var(--bad, #b42318)';
      return toast('连接失败: ' + err, 'bad');
    }
    const j = await waitJob(r.job_id);
    if (j.state === 'done') {
      const res = j.result || {};
      if (res.model) selection = modelLabel({...r.model_connection, ...res});
      $('s_msg').textContent = `已保存配置（${selection}）连接正常（${res.ms ?? 0} ms）`;
      $('s_msg').style.color = 'var(--ok, #067647)';
      toast('模型连接正常', 'ok');
    } else {
      const err = (j.result || {}).error || '模型未返回有效响应，请检查模型接口地址、API Key 和模型服务状态';
      $('s_msg').textContent = `已保存配置（${selection}）连接失败：${err}`;
      $('s_msg').style.color = 'var(--bad, #b42318)';
      toast('连接失败: ' + err, 'bad');
    }
  } catch (err) {
    const msg = err.message || '网络异常';
    $('s_msg').textContent = `已保存配置（${selection}）连接失败：${msg}`;
    $('s_msg').style.color = 'var(--bad, #b42318)';
    toast('连接失败: ' + msg, 'bad');
  } finally { $('s_save').disabled = false; }
});

/* 第 24 步：模型选择只列出策略允许的模型（服务端同样拒绝范围外的模型） */
async function policyModelList() {
  if (typeof featureOn === 'function' && !featureOn('org_view')) return;   /* 第 05 段：模型策略属于智能组织 */
  const r = await api('/api/policy');
  const allowed = r?.effective?.allowed;
  let list = document.getElementById('policy-models');
  if (!list) { list = document.createElement('datalist'); list.id = 'policy-models'; document.body.appendChild(list); }
  list.innerHTML = (allowed || r?.upstream_models || []).map(m => `<option value="${esc(m)}">`).join('');
  for (const id of ['s_def', 's_plan']) $(id)?.setAttribute('list', 'policy-models');
  const hint = $('s_policy_hint') || Object.assign(document.createElement('p'), {id: 's_policy_hint', className: 'sub'});
  hint.textContent = allowed ? `模型策略：本团队仅允许使用 ${allowed.join('、')}。默认模型和规划模型只能从中选择。` : '';
  $('s_def')?.closest('.row')?.after(hint);
}
