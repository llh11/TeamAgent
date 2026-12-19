/* 网页端接入科研 · 论文项目：共用渲染在 paper-views.js。
   项目性质决定主界面：科研项目在概览下方显示论文工作区，任务清单按成员列出 Agent 任务与需要本人处理的事项；
   开发项目不加载论文模块。调度、执行器、协进引擎与共享代码两类项目共用。 */
const paperViews = installPaperViews($('paperBody'), {
  ...hubAssetIO,
  async get(path) { const r = await api(path); if (!r.ok) { const e = Error(r.error || '读取失败'); e.data = r; throw e; } return r; },
  async post(path, body) { const r = await api(path, body); if (!r.ok) { const e = Error(r.error || '操作失败'); e.data = r; throw e; } return r; },
  saveText(name, text) { const url = URL.createObjectURL(new Blob([text], {type: 'text/plain;charset=utf-8'})); const el = document.createElement('a'); el.href = url; el.download = name; el.click(); setTimeout(() => URL.revokeObjectURL(url), 2000); },
  waitJob: id => waitJob(id),
  async repro(pid) {
    const r = await fetch(`/api/papers/${pid}/repro-bundle?download=1`, {headers: hubHeaders()});
    if (!r.ok) { const d = await r.json().catch(() => null); throw Object.assign(Error(d?.error || `下载失败（${r.status}）`), {data: d}); }
    const url = URL.createObjectURL(await r.blob()), el = document.createElement('a'); el.href = url; el.download = `paper-${pid}-repro.zip`; el.click(); setTimeout(() => URL.revokeObjectURL(url), 2000);
  },
  toast: (msg, kind) => toast(msg, kind || ''),
  me: () => ME,
  isOpen: () => PROJECT_KIND === 'research',
  badge() {},
  changed() { loadBoard(); }});
let paperKey = '';
let _boardFlight = null;
let _boardLoadedAt = 0;
async function loadBoard(force = false) {
  if (PROJECT_KIND !== 'research' || !TOKEN) return;
  if (_boardFlight) return _boardFlight;
  if (!force && Date.now() - _boardLoadedAt < 2000) return;
  const key = TOKEN + ':' + PROJECT_ID;
  _boardFlight = (async () => {
    try {
      const b = await api('/api/papers/board'); if (!b.ok || PROJECT_KIND !== 'research' || key !== TOKEN + ':' + PROJECT_ID) return;
      _boardLoadedAt = Date.now();
      const sig = JSON.stringify(b.items);
      if (sig !== JSON.stringify(RESEARCH_BOARD?.items)) { RESEARCH_BOARD = b; if (O) renderList(O); }
    } catch (e) { /* 网络抖动时保留上次的看板 */ }
  })().finally(() => { _boardFlight = null; });
  return _boardFlight;
}
window.onProjectKind = kind => {
  const research = kind === 'research';
  const isAdmin = ME?.role === 'admin';
  $('research-workspace').hidden = !research;
  $('plan').hidden = research || !isAdmin;
  $('plan').textContent = 'AI 帮我拆任务';
  if ($('clockbtn')) $('clockbtn').hidden = research || !isAdmin;
  document.querySelector('.task-panel h2').textContent = '任务清单';
  RESEARCH_BOARD = null;
  const curKey = TOKEN + ':' + PROJECT_ID;
  if (research && curKey !== paperKey) { paperKey = curKey; paperViews.reset(); paperViews.load(true).catch(() => {}); loadBoard(true); }
};
if (PROJECT_KIND) window.onProjectKind(PROJECT_KIND);
$('cols').addEventListener('click', e => {
  const r = e.target.closest('[data-board]'); if (!r) return;
  const id = +r.dataset.id, kind = r.dataset.board;
  if (kind === 'human') { window.showTaskKind ? window.showTaskKind('human') : hubManage('humans'); return; }
  paperViews.open(id, kind === 'review', +r.dataset.paper).catch(err => toast(err.message, 'bad'));
});
$('cols').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('[data-board]')) e.target.click(); });
setInterval(() => {
  if (!TOKEN || !ME || document.hidden || PROJECT_KIND !== 'research') return;
  const key = TOKEN + ':' + PROJECT_ID; if (key !== paperKey) { paperKey = key; paperViews.reset(); paperViews.load(true).catch(() => {}); }
  paperViews.tick(); loadBoard();
}, 15000);
