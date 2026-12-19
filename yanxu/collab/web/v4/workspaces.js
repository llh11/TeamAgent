function i(r, n) {
  if (typeof r != "object" || r === null || Array.isArray(r))
    throw new Error(`无法读取${n}`);
  return r;
}
function s(r, n) {
  const t = i(r, n);
  if (t.ok === !1) throw new Error(String(t.error ?? `无法读取${n}`));
  return t;
}
function c(r, n, t) {
  if (!Array.isArray(r)) throw new Error(`无法读取${n}`);
  for (const e of r)
    if (!t(i(e, n))) throw new Error(`${n}字段无效`);
  return r;
}
function f(r) {
  if (!Number.isSafeInteger(r) || r < 1) throw new Error("无效的工作项编号");
  return r;
}
async function a(r, n) {
  const t = s(await r(`/api/papers/sections/${f(n)}`), "论文章节"), e = i(t.section, "论文章节");
  if (e.id !== n || !Number.isSafeInteger(e.rev) || typeof e.content != "string")
    throw new Error("论文章节修订字段无效");
  return { ...t, section: e };
}
function p(r, n, t, e, o) {
  if (!Number.isSafeInteger(t) || t < 0) throw new Error("无效的审核修订号");
  return r(`/api/papers/sections/${f(n)}/review`, {
    decision: e,
    rev: t,
    comment: typeof o == "string" ? o : ""
  });
}
async function y(r) {
  const n = s(await r("/api/orchestration"), "编排图"), t = i(n.orchestration ?? n, "编排图"), e = c(t.nodes, "编排节点", (o) => Number.isSafeInteger(o.id) && (o.kind === "agent" || o.kind === "human") && typeof o.title == "string");
  return { ...n, orchestration: { ...t, nodes: e } };
}
async function w(r) {
  const n = s(await r("/api/runners/jobs"), "Runner 作业"), t = c(n.jobs, "Runner 作业", (e) => Number.isSafeInteger(e.id) && typeof e.state == "string" && typeof e.runner_id == "string");
  return { ...n, jobs: t };
}
async function u(r) {
  const n = s(await r("/api/engine/releases"), "Forge 试用版本");
  return c(n.releases, "Forge 试用版本", (t) => typeof t.id == "string" && typeof t.version == "string" && typeof t.strategy_id == "string" && typeof t.applicability == "string");
}
const g = { paperSection: a, reviewSection: p, orchestration: y, runnerJobs: w, forgeReleases: u };
typeof window < "u" && (window.TeamAgentWorkspace = g);
export {
  u as forgeReleases,
  y as orchestration,
  a as paperSection,
  p as reviewSection,
  w as runnerJobs,
  g as workspaces
};
