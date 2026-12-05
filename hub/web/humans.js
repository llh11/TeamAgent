/* 网页端接入人员协同与资料库：共用渲染在 human-views.js，这里提供带令牌的请求、文件传输和工具箱分页状态。
   文件上传/下载通过带令牌的 fetch，不把令牌放进链接。 */
const hubHeaders = () => ({Authorization: 'Bearer ' + TOKEN, 'X-Project-ID': PROJECT_ID});
async function hubFile(id, inline) {
  const r = await fetch('/api/assets/' + id + '/file' + (inline ? '?inline=1' : ''), {headers: hubHeaders()});
  if (!r.ok) { let j = null; try { j = await r.json(); } catch (e) { /* 非 JSON */ } throw Error(j?.error || '下载失败 (' + r.status + ')'); }
  return r.blob();
}
const hubAssetIO = {
  async upload(files, fields) {
    const big = [...files].find(f => f.size > 50 * 1048576); if (big) throw Error(`${big.name} 超过单个文件 50 MB 的上限`);
    const fd = new FormData(); for (const f of files) fd.append('file', f);
    for (const [k, v] of Object.entries(fields || {})) if (v !== undefined && v !== null) fd.append(k, v);
    const r = await fetch('/api/assets', {method: 'POST', headers: hubHeaders(), body: fd});
    let j = null; try { j = await r.json(); } catch (e) { /* 非 JSON */ }
    if (!j?.ok) throw Error(j?.error || '上传失败 (' + r.status + ')');
    return j.assets;
  },
  async download(a) { const url = URL.createObjectURL(await hubFile(a.id)); const el = document.createElement('a'); el.href = url; el.download = a.name; el.click(); setTimeout(() => URL.revokeObjectURL(url), 2000); },
  async image(id) { return URL.createObjectURL(await hubFile(id, true)); }
};
const humanViews = installHumanViews($('humanBody'), $('libraryBody'), {
  ...hubAssetIO,
  async get(path) { const r = await api(path); if (!r.ok) throw Error(r.error || '读取失败'); return r; },
  async post(path, body) { const r = await api(path, body); if (!r.ok) throw Object.assign(Error(r.error || '操作失败'), {status:r._status}); return r; },
  waitJob: id => waitJob(id),
  newTask: pre => openHubNewTask(pre),
  toast: (msg, kind) => toast(msg, kind || ''),
  me: () => ME,
  isOpen: id => !!$('manage-' + id)?.open,
  badge(id, n) {
    const b = document.querySelector(`.tool-tab[data-tool="${id}"]`); if (!b) return;
    let s = b.querySelector('.hx-bd'); if (!n) { s?.remove(); return; }
    if (!s) { s = document.createElement('span'); s.className = 'hx-bd'; b.appendChild(s); } s.textContent = n;
  }});
document.getElementById('management-page')?.addEventListener('toggle', e => {
  if (!e.target.open) return;
  if (e.target.id === 'manage-humans') humanViews.loadHumans(true).catch(() => {});
  if (e.target.id === 'manage-library') humanViews.loadLibrary().catch(err => toast(err.message, 'bad'));
}, true);
setInterval(() => { if (TOKEN && ME && !document.hidden) humanViews.tick(); }, 15000);
let _humanBooted = false;
function humanBoot() {
  if (_humanBooted || !TOKEN || !ME) return;
  _humanBooted = true;
  humanViews.loadHumans(true).catch(() => {}); humanViews.tick();
  if ($('manage-library')?.open) humanViews.loadLibrary().catch(() => {});
}
document.addEventListener('teamagent:ready', humanBoot);
if (TOKEN && ME) humanBoot();
