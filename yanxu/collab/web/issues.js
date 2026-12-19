/* 网页端接入团队问题：共用渲染在 issue-views.js，这里提供带令牌的请求、附件上传与下载、对话刷新和入口角标。
   附件复用资料库接口（hubFile / humanViews 的上传方式），令牌不放进链接。 */
const issueViews = installIssueViews({
  async get(path) { const r = await api(path); if (!r.ok) throw Error(r.error || '读取失败'); return r; },
  async post(path, body) { const r = await api(path, body); if (!r.ok) throw Error(r.error || '操作失败'); return r; },
  async upload(files, fields) {
    const big = [...files].find(f => f.size > 50 * 1048576); if (big) throw Error(`${big.name} 超过单个文件 50 MB 的上限`);
    const fd = new FormData(); for (const f of files) fd.append('file', f);
    for (const [k, v] of Object.entries(fields || {})) if (v !== undefined && v !== null) fd.append(k, v);
    const r = await fetch('/api/assets', {method: 'POST', headers: hubHeaders(), body: fd});
    let j = null; try { j = await r.json(); } catch (e) { /* 非 JSON */ }
    if (!j?.ok) throw Error(j?.error || '上传失败 (' + r.status + ')');
    return j.assets;
  },
  async image(id) { return URL.createObjectURL(await hubFile(id, true)); },
  async download(a) { const url = URL.createObjectURL(await hubFile(a.id)); const el = document.createElement('a'); el.href = url; el.download = a.name; el.click(); setTimeout(() => URL.revokeObjectURL(url), 2000); },
  toast: (msg, kind) => toast(msg, kind || ''),
  me: () => ME,
  message: id => CH.list.find(m => m.id === id),
  newTask: pre => openHubNewTask(pre),
  changed() { pollChat(false).catch(() => {}); },
  badge(c) {
    const b = $('issueList'); if (!b) return;
    const n = (c.inbox || 0) + (c.confirm || 0); let s = b.querySelector('.hx-bd');
    b.title = `我收到的未解决 ${c.inbox || 0} 个 · 待我确认 ${c.confirm || 0} 个 · 项目未解决 ${c.open || 0} 个`;
    if (!n) { s?.remove(); return; }
    if (!s) { s = document.createElement('span'); s.className = 'hx-bd'; b.appendChild(s); } s.textContent = n > 99 ? '99+' : n;
  }});
setInterval(() => { if (TOKEN && ME && !document.hidden) issueViews.tick(); }, 12000);
