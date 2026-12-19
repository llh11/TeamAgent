/* 团队对话 / 本地动态 / 代码查看。依赖 app.js 的 $ api esc toast TOKEN ME O。
   所有用户内容走 esc() 或 textContent，不直接拼进 HTML。 */
const CH = {chatLast: 0, logLast: 0, logMember: 0, logGen: 0, tab: 'chat', unread: 0, timer: null, tree: null, rev: -1, sel: '', started: false,
  list: [], more: false, capped: false, loadingOlder: false, open: new Set(), polling: false, sending: false};
const INITIAL = 50, CHAT_CAP = 400, LOG_CAP = 300, GROUP_GAP = 180;   // 首屏条数 / 对话 DOM 上限 / 动态 DOM 上限 / 同人合并间隔(秒)
const EMPTY_CHAT = '<div class="empty">选择团队发消息，或选择云端 AI、成员的 Agent 提问。提问和回复会显示在团队对话里。</div>';
const mcolor = id => { const i = O ? O.members.findIndex(m => m.id === id) : -1; return i < 0 ? '#8893a7' : `var(--m${i % 4})`; };
const hhmm = ts => new Date(ts * 1000).toTimeString().slice(0, 5);
const nearBottom = el => el.scrollHeight - el.scrollTop - el.clientHeight < 60;
const dayKey = ts => { const d = new Date(ts * 1000); return d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate(); };
function dayLabel(ts) {
  const k = dayKey(ts), now = Date.now() / 1000;
  if (k === dayKey(now)) return '今天';
  if (k === dayKey(now - 86400)) return '昨天';
  const d = new Date(ts * 1000); return `${d.getMonth() + 1}月${d.getDate()}日`;
}

/* Markdown 渲染在 chat-markdown.js（与本地 Studio 共用）：先整体转义，再只生成固定标签 */
const mdMembers = () => O ? O.members.map(m => m.name) : [];
const isLong = t => t.length > 320 || (t.match(/\n/g) || []).length >= 8;

/* ---------- 对话：同一人 3 分钟内连续发言合并成一块 ---------- */
const asAgent = m => m.kind === 'agent' || !!m.as_agent;
const senderKey = m => m.kind === 'ai' ? 'ai' : asAgent(m) ? 'agent' + m.member_id : 'u' + m.member_id;
function dayEl(ts) { const d = document.createElement('div'); d.className = 'day'; d.innerHTML = `<span>${esc(dayLabel(ts))}</span>`; return d; }
function groupEl(m) {
  const ai = m.kind === 'ai', agent = asAgent(m), mine = !ai && !agent && ME && m.member_id === ME.id;
  const name = ai ? '云端AI' : agent ? `${m.member || '成员'} 的 Agent` : (m.member || '系统');
  const av = ai ? '<div class="av ai">AI</div>' : agent ? `<div class="av ai agent" style="--c:${mcolor(m.member_id)}">${esc((m.member || 'A').slice(0, 1))}</div>` : `<div class="av" style="--c:${mcolor(m.member_id)}">${esc(name.slice(0, 1))}</div>`;
  const g = document.createElement('div');
  g.className = 'cg ' + (ai || agent ? 'ai' : mine ? 'me' : 'other');
  g.innerHTML = `${av}<div class="cgb"><div class="mh"><b>${esc(name)}</b>${mine ? '<span class="you">我</span>' : ''}<time>${hhmm(m.ts)}</time></div></div>`;
  return g;
}
/* 问题卡片与进度行由 issue-views.js 渲染（与本地 Studio 共用）；普通消息的「⋯」菜单可转为问题或需验收的任务（点击、触屏、键盘均可达） */
const ISSUE_KINDS = ['issue', 'issue_ev'];
function lineEl(m) {
  if (ISSUE_KINDS.includes(m.kind) && typeof issueViews !== 'undefined') {
    const d = document.createElement('div'); d.className = 'ml ' + m.kind; d.dataset.id = m.id; d.title = hhmm(m.ts);
    d.innerHTML = m.kind === 'issue' ? issueViews.card(m.issue) : issueViews.evLine(m);
    if (m.kind === 'issue') issueViews.paintImages(d);
    return d;
  }
  const long = isLong(m.text || ''), open = CH.open.has(m.id);
  const meta = (m.kind === 'ask' ? '<span class="asktag">提问云端AI</span>' : m.kind === 'ask_agent' ? `<span class="asktag">问 ${esc(m.target_name || '成员')} 的 Agent</span>` : '') + (m.task ? `<span class="tk">${esc(m.task)}</span>` : '');
  const toIssue = `<details class="msg-menu"><summary aria-label="消息操作" title="消息操作">⋯</summary><div class="msg-menu-items">
    <button type="button" class="ix-from" data-ix="from-msg" data-id="${m.id}" title="指定接收方，对方回复并由你确认后关闭">创建需回复的问题</button>
    <button type="button" data-msg-task="${m.id}" title="指定负责人和验收条件，提交成果后审核">创建需验收的任务</button></div></details>`;
  const d = document.createElement('div');
  d.className = 'ml ' + m.kind + (long ? ' long' + (open ? ' open' : '') : '');
  d.dataset.id = m.id; d.title = hhmm(m.ts);
  d.innerHTML = (meta ? `<div class="mmeta">${meta}</div>` : '') + `<div class="mt">${chatMarkdown(m.text || '', {members: mdMembers()})}</div>` +
    (long ? `<button type="button" class="tgl" aria-expanded="${open}">${open ? '收起' : '展开'}</button>` : '') + toIssue;
  return d;
}
/* st = {prev: 上一条消息, group: 上一个分组元素}；container 可以是 #msgs 或 DocumentFragment */
function addMsg(container, st, m) {
  if (!st.prev || dayKey(st.prev.ts) !== dayKey(m.ts)) { container.appendChild(dayEl(m.ts)); st.group = null; }
  if (!(st.group && st.prev && senderKey(st.prev) === senderKey(m) && m.ts - st.prev.ts <= GROUP_GAP)) {
    st.group = groupEl(m); container.appendChild(st.group);
  }
  st.group.lastElementChild.appendChild(lineEl(m));
  st.prev = m;
}
function topEls() {     // 消息区顶部：加载更早 + 截断说明
  const f = document.createDocumentFragment();
  if (CH.more) { const b = document.createElement('button'); b.type = 'button'; b.className = 'morebtn'; b.textContent = '加载更早消息'; f.appendChild(b); }
  if (CH.capped) { const n = document.createElement('div'); n.className = 'capnote'; n.textContent = `为保持页面流畅，只保留最近 ${CHAT_CAP} 条；更早的可点上方“加载更早消息”继续查看。`; f.appendChild(n); }
  return f;
}
/* 整体重绘(首屏/加载更早/超过上限裁剪)。stick=true 贴底；否则保持距底部的距离不变，视觉上不跳 */
function renderAll(stick) {
  const box = $('msgs'), think = box.querySelector('.think'), fromBottom = box.scrollHeight - box.scrollTop;
  const frag = document.createDocumentFragment(), st = {prev: null, group: null};
  frag.appendChild(topEls());
  if (!CH.list.length) { box.innerHTML = EMPTY_CHAT; return; }
  CH.list.forEach(m => addMsg(frag, st, m));
  if (think) frag.appendChild(think);
  box.replaceChildren(frag);
  box.scrollTop = stick ? box.scrollHeight : box.scrollHeight - fromBottom;
  if(stick) requestAnimationFrame(()=>{if(CH.tab==='chat')box.scrollTop=box.scrollHeight;});
}
/* 轮询追加：接在最后一个分组后面，能合并就合并 */
function appendMsgs(rows) {
  const box = $('msgs'), stick = nearBottom(box);
  if (!CH.list.length || box.querySelector('.empty')) { CH.list = CH.list.concat(rows); renderAll(true); return; }
  box.querySelector('.think')?.remove();
  const st = {prev: CH.list[CH.list.length - 1], group: box.lastElementChild && box.lastElementChild.classList.contains('cg') ? box.lastElementChild : null};
  rows.forEach(m => addMsg(box, st, m));
  CH.list = CH.list.concat(rows);
  if (stick && CH.list.length > CHAT_CAP) { CH.list = CH.list.slice(-CHAT_CAP); CH.more = true; CH.capped = true; renderAll(true); return; }
  if (stick) box.scrollTop = box.scrollHeight;
}

function badge(n) {
  const t = document.querySelector?.('[data-tab="chat"]'); if (!t) return; t.querySelector('.bd')?.remove();
  if (n > 0) t.insertAdjacentHTML('beforeend', `<span class="bd">${n > 99 ? '99+' : n}</span>`);
}
function setThinking(on) {
  const box = $('msgs'), has = box.querySelector('.think');
  if (on && !has) { const stick = nearBottom(box); box.insertAdjacentHTML('beforeend', '<div class="think" aria-label="云端AI正在回复"><i></i><i></i><i></i></div>'); if (stick) box.scrollTop = box.scrollHeight; }
  else if (!on && has) has.remove();
}

/* 首次进入：先取最新一批(服务端最多 80 条)，只显示最近 50 条；更早的走 before 接口 */
async function pollChat(first) {
  const r = await api('/api/chat?since=' + (first ? 0 : CH.chatLast));
  if (!r.ok) return false;
  let rows = r.messages || [];
  if (first) {
    CH.list = []; CH.more = false; CH.capped = false; CH.open.clear();
    CH.more = rows.length >= INITIAL;          // 满一屏就假定还有更早的，点按钮后由服务端 more:false 纠正
    if (rows.length > INITIAL) rows = rows.slice(-INITIAL);
    CH.list = rows; CH.chatLast = rows.length ? rows[rows.length - 1].id : 0;
    renderAll(true);
  } else {
    // Sending and the timer can request the same cursor concurrently.
    rows = rows.filter(m => m.id > CH.chatLast);
    if (rows.length) {
      CH.chatLast = rows[rows.length - 1].id;
      appendMsgs(rows);
      if (CH.tab !== 'chat') { CH.unread += rows.filter(m => m.member_id !== (ME && ME.id)).length; badge(CH.unread); }
    }
  }
  setThinking(!!r.thinking);
  return true;
}
async function loadOlder(btn) {
  if (CH.loadingOlder || !CH.list.length) return;
  CH.loadingOlder = true; if (btn) { btn.disabled = true; btn.textContent = '加载中…'; }
  try {
    const r = await api('/api/chat?before=' + CH.list[0].id);
    if (!r.ok) return toast(r.error || '加载失败', 'bad');
    const rows = r.messages || [];
    CH.list = rows.concat(CH.list); CH.more = !!r.more && rows.length > 0;
    renderAll(false);          // 保持距底部距离不变 => 当前看的内容不动
  } catch (e) { toast('加载更早消息失败，请稍后再试', 'bad'); }
  finally { CH.loadingOlder = false; if (btn && btn.isConnected) { btn.disabled = false; btn.textContent = '加载更早消息'; } }
}
$('msgs').addEventListener('click', e => {
  const more = e.target.closest('.morebtn'); if (more) return loadOlder(more);
  const tg = e.target.closest('.tgl'); if (!tg) return;
  const ml = tg.closest('.ml'), box = $('msgs'), stick = nearBottom(box);
  const open = ml.classList.toggle('open'); tg.textContent = open ? '收起' : '展开'; tg.setAttribute('aria-expanded', open);
  open ? CH.open.add(+ml.dataset.id) : CH.open.delete(+ml.dataset.id);
  if (stick && open) box.scrollTop = box.scrollHeight;
});

/* ---------- 本地动态：单行紧凑 ---------- */
function drawFilters() {
  if (!O) return;
  const sig = O.members.map(m => m.id + m.name).join();
  if ($('logfilter').dataset.sig === sig) return;
  $('logfilter').dataset.sig = sig;
  $('logfilter').innerHTML = `<button class="chip ${CH.logMember ? '' : 'on'}" data-m="0">全部</button>` +
    O.members.map(m => `<button class="chip ${CH.logMember === m.id ? 'on' : ''}" data-m="${m.id}">${esc(m.name)}</button>`).join('');
  $('logfilter').querySelectorAll('.chip').forEach(b => b.onclick = () => {
    CH.logMember = +b.dataset.m; CH.logLast = 0; CH.logGen++; $('logfilter').dataset.sig = ''; $('logs').innerHTML = ''; drawFilters(); pollLogs();
  });
}
function logRow(m) {
  const tk = m.task ? `<span class="tk">${esc(m.task)}</span>` : '';
  return `<div class="lr" data-id="${m.id}"><time>${hhmm(m.ts)}</time><span class="chipm" style="--c:${mcolor(m.member_id)}">${esc(m.member || '系统')}</span>` +
    `<span class="lt2">${esc(m.text)}</span>${tk}</div>`;
}
async function pollLogs() {
  drawFilters();
  const gen = CH.logGen;
  const r = await api(`/api/logs?since=${CH.logLast}&member=${CH.logMember}`);
  if (!r.ok || gen !== CH.logGen) return;       // 期间切换了筛选，丢弃旧结果
  const box = $('logs');
  if (!CH.logLast && !r.messages.length) { box.innerHTML = '<div class="empty">队员的本地 AI 每开始一个新步骤，会在这里写一行。让它按 AGENTS.md 工作即可。</div>'; return; }
  if (!r.messages.length) return;
  const stick = nearBottom(box);
  if (box.querySelector('.empty')) box.innerHTML = '';
  box.insertAdjacentHTML('beforeend', r.messages.map(logRow).join(''));
  for (let n = box.children.length - LOG_CAP; n > 0; n--) box.firstElementChild.remove();   // 只保留最近 LOG_CAP 行
  CH.logLast = r.messages[r.messages.length - 1].id;
  if (stick) box.scrollTop = box.scrollHeight;
}
$('logs').addEventListener('click', e => { const r = e.target.closest('.lr'); if (r) r.classList.toggle('open'); });

/* ---------- 代码查看 ---------- */
function codeOpen() {
  const app = $('app');
  if (app?.hidden) return false;
  return !!document.getElementById?.('manage-code')?.open || CH.tab === 'code' || app?.dataset?.area === 'code';
}
async function loadTree() {
  const r = await api('/api/repo/tree');
  if (!r.ok || r.rev === CH.rev) return;
  CH.rev = r.rev;
  if (!r.files.length) {
    CH.sel = '';
    $('ftree').innerHTML = '<div class="empty">仓库还是空的。队员用 teamctl push 提交后，文件会出现在这里。</div>';
    if ($('vhead')) $('vhead').textContent = '选择左侧文件查看内容';
    if ($('vbody')) $('vbody').innerHTML = '';
    return;
  }
  const dirs = {};
  r.files.forEach(f => { const i = f.path.lastIndexOf('/'); const d = i < 0 ? '' : f.path.slice(0, i); (dirs[d] = dirs[d] || []).push(f); });
  $('ftree').innerHTML = Object.keys(dirs).sort().map(d =>
    (d ? `<div class="dir">${esc(d)}/</div>` : '') + dirs[d].map(f =>
      `<button data-p="${esc(f.path)}" title="${esc(f.path)}" class="${f.path === CH.sel ? 'on' : ''}">${esc(f.path.split('/').pop())}</button>`).join('')).join('');
  $('ftree').querySelectorAll('button').forEach(b => b.onclick = () => openFile(b.dataset.p));
  if (CH.sel) {
    if (r.files.some(f => f.path === CH.sel)) openFile(CH.sel, true);
    else {
      CH.sel = '';
      $('vhead').textContent = '当前文件已在新版本中被删除';
      $('vbody').innerHTML = '<div class="empty">该文件在最新提交中已移除，请从左侧选择其他文件。</div>';
    }
  }
}
async function openFile(path, quiet) {
  CH.sel = path;
  $('ftree').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.p === path));
  const r = await api('/api/repo/file?path=' + encodeURIComponent(path));
  if (CH.sel!==path) return;
  if (!r.ok) {
    if (quiet) {
      CH.sel = '';
      $('vhead').textContent = '文件暂不可用或已被删除';
      $('vbody').innerHTML = `<div class="empty">${esc(r.error || '文件已移除，请从左侧重新选择')}</div>`;
    } else toast(r.error || '读取失败', 'bad');
    return;
  }
  const bytes = Uint8Array.from(atob(r.file.content_b64), c => c.charCodeAt(0));
  const binary = bytes.slice(0, 4000).includes(0);
  const keep = $('vbody').scrollTop;
  $('vhead').textContent = `${path}　r${r.file.rev}　${bytes.length} 字节`;
  const content = binary ? '（二进制文件，不在网页中显示）' : new TextDecoder('utf-8', {fatal: false}).decode(bytes.slice(0, 200000)) + (bytes.length > 200000 ? '\n…（已截断，完整内容请下载代码）' : '');
  $('vbody').innerHTML=renderSource(binary?'':path,content);
  if (quiet) $('vbody').scrollTop = keep; else $('vbody').scrollTop = 0;
}

/* ---------- 轮询与发送 ---------- */
const chatDraftKey = () => {
  const scope = workspaceDraftScope();
  return scope ? scope + 'chat/' + encodeURIComponent(PROJECT_ID) : '';
};
let loadedChatDraft = null;
function saveChatDraft() {
  const key = chatDraftKey();
  if (!key || key !== loadedChatDraft) return;
  const text = $('chatin').value, to = $('askwho').value;
  writeWorkspaceDraft(key, text || to ? {text, to} : null);
}
/* 轮询出错(掉线、网关 5xx)一律静默，下一轮重试；不会跳到登录页(只有 api() 里真正的 401 才会) */
async function poll() {
  if (!TOKEN || !ME || document.hidden || CH.polling) return;
  CH.polling = true;
  try {
    if (!CH.started) { CH.started = await pollChat(true); } else await pollChat(false);
    if (document.querySelector?.('.work-activity[open]')) await pollLogs();
    if (codeOpen()) await loadTree();
  } catch (e) { /* 静默 */ }
  finally { CH.polling = false; }
}

async function send() {
  const el = $('chatin'), raw = el.value, text = raw.trim();
  if (!text || CH.sending) return;
  if (text.length > 4000) return toast(`消息过长（${text.length} / 4000 字），请精简后再发送`, 'bad');
  CH.sending = true;
  const button = $('chatsend'); button.disabled = true;
  try {
    const who = $('askwho').value, key = chatDraftKey();
    const r = await api('/api/chat', who && who !== 'cloud' ? {text, ask_agent: Number(who)} : {text, ask_ai: who === 'cloud'});
    if (!r.ok) return toast(r.error || '发送失败', 'bad');
    if (key === chatDraftKey()) {
      if (el.value === raw || el.value.trim() === text) {
        el.value = '';
        if ($('askwho').value === who) { $('askwho').value = ''; askLabel(); }
      } else if (el.value.startsWith(raw) && el.value !== raw) {
        el.value = el.value.slice(raw.length).replace(/^\s+/, '');
      }
      saveChatDraft();
    }
    try { await pollChat(false); } catch (e) { /* 发送已成功，稍后轮询会补上 */ }
    $('msgs').scrollTop = $('msgs').scrollHeight;
  } catch (e) { toast('发送失败，网络不稳定，请重试（内容还在输入框里）', 'bad'); }
  finally { CH.sending = false; button.disabled = false; el.focus(); }
}
$('chatsend').onclick = send;
/* 发送按钮与 Enter 使用同一对象选择器。 */
function askTargets() {
  const sel = $('askwho'); if (!sel || !O) return;
  const sig = O.members.map(m => m.id + m.name).join('|'); if (sel.dataset.sig === sig) return;
  const cur = sel.value; sel.dataset.sig = sig;
  sel.innerHTML = '<option value="">团队</option><option value="cloud">云端 AI</option>' + O.members.map(m => `<option value="${m.id}">${esc(m.name)} 的 Agent</option>`).join('');
  sel.value = [...sel.options].some(o => o.value === cur) ? cur : '';
  askLabel();
}
function askLabel() {
  const who = $('askwho').value;
  $('chatsend').textContent = who === 'cloud' ? '问云端 AI' : who ? '问 Agent' : '发给团队';
}
if ($('askwho')) $('askwho').onchange = () => { askLabel(); saveChatDraft(); };
$('chatin').addEventListener('input', saveChatDraft);
$('chatin').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); return send(); } };

/* 登录成功后 app.js 才有 ME，这里等一下再启动；换账号时重置 */
let _lastMe = null;
function chatTick() {
  const identity=TOKEN+'|'+(typeof PROJECT_ID==='undefined'?'default':PROJECT_ID)+'|'+ME?.id;
  if (ME && identity !== _lastMe) {
    _lastMe = identity;
    Object.assign(CH, {chatLast: 0, logLast: 0, logGen: CH.logGen + 1, started: false, rev: -1, list: [], more: false, capped: false});
    $('msgs').innerHTML = EMPTY_CHAT; $('logs').innerHTML = '';
    if (typeof issueViews !== 'undefined') issueViews.reset();
  }
  askTargets();
  const draftKey = chatDraftKey();
  if (draftKey !== loadedChatDraft) {
    loadedChatDraft = draftKey;
    const draft = readWorkspaceDraft(draftKey), select = $('askwho');
    $('chatin').value = draft?.text || '';
    select.value = [...select.options].some(option => option.value === draft?.to) ? draft.to : '';
    askLabel();
  }
  poll();
}
setInterval(() => { if (!document.hidden) chatTick(); }, 5000);

/* 消息菜单：转为需验收的任务时保留原消息作为来源；点击菜单外部收起 */
document.addEventListener('click', e => {
  const b = e.target.closest('[data-msg-task]');
  document.querySelectorAll('.msg-menu[open]').forEach(d => { if (!d.contains(e.target) || b) d.open = false; });
  if (!b) return;
  const m = CH.list.find(x => x.id === Number(b.dataset.msgTask));
  if (!m) return;
  const who = m.kind === 'ai' ? '云端AI' : m.kind === 'agent' || m.as_agent ? `${m.member} 的 Agent` : m.member || '成员';
  const text = (m.text || '').trim();
  openHubNewTask({title: text.split('\n')[0].replace(/^[#>*\s-]+/, '').slice(0, 60), detail: text.slice(0, 4000), source: `${who} ${hhmm(m.ts)} 的消息`, quote: text.slice(0, 600)});
});
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  const open = document.querySelector('.msg-menu[open]');
  if (open) { open.open = false; open.querySelector('summary').focus(); }
});
