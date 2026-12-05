/* 网页端接入任务编排：共用渲染在 orchestration-views.js，这里提供带令牌的请求和工具箱分页状态。 */
const orchViews = installOrchViews(document.getElementById('orchBody'), {
  async get(path) {
    if (path === '/api/orchestration' && window.TeamAgentWorkspace) return window.TeamAgentWorkspace.orchestration(api);
    const r = await api(path); if (!r.ok) throw Error(r.error || '读取失败'); return r;
  },
  async post(path, body) { const r = await api(path, body); if (!r.ok) throw Error(r.error || '操作失败'); return r; },
  toast: (msg, kind) => toast(msg, kind || ''),
  isOpen: () => !!document.getElementById('manage-orch')?.open,
  changed: () => refresh().catch(() => {})});
document.getElementById('management-page')?.addEventListener('toggle', e => {
  if (e.target.open && e.target.id === 'manage-orch') orchViews.load(true).catch(() => {});
}, true);
setInterval(() => { if (TOKEN && ME && !document.hidden) orchViews.tick(); }, 15000);
