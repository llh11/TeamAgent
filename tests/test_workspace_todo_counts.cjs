/* 第 30 步 #19：待办范围计数与首屏「需要我处理」同口径（不含即将到期）。 */
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const ctx = vm.createContext({});
vm.runInContext(fs.readFileSync('shared/workspace_views.js', 'utf8'), ctx);
const items = [
  {kind: 'human_task', project_id: 'p1'}, {kind: 'issue', project_id: 'p1'},
  {kind: 'upcoming', project_id: 'p1'}, {kind: 'human_review', project_id: 'p2'},
  {kind: 'unknown_kind', project_id: 'p1'},
];
const cur = vm.runInContext('workspaceTodoCounts', ctx)(items.filter(i => i.project_id === 'p1'));
assert.equal(cur.actionable, 2); assert.equal(cur.upcoming, 1); assert.equal(cur.total, 3);
const all = ctx.workspaceTodoCounts(items);
assert.equal(all.actionable, 3); assert.equal(all.upcoming, 1);
assert.deepEqual({...ctx.workspaceTodoCounts([])}, {actionable: 0, upcoming: 0, total: 0});
assert.equal(ctx.workspaceTodoCounts(null).total, 0);
console.log('Workspace todo counts match the status-strip scope');
/* 第 30 步 #20：今天建议先做按 key 精确直达，同名任务不会跳错项目 */
const m = ctx.workspacePlanMatch;
const todos = [{key: 'p1:human_task:3', title: '写报告', project: 'A'}, {key: 'p2:human_task:3', title: '写报告', project: 'B'}];
assert.equal(m({key: 'p2:human_task:3', title: '写报告', project: 'B'}, todos), todos[1]);
assert.equal(m({key: 'x:task:9', title: '写报告', project: 'A'}, todos), todos[0]);
assert.equal(m({key: 'x:task:9', title: '不存在', project: 'A'}, todos), null);
assert.equal(m(null, todos), null);
console.log('Plan items jump to the exact todo by key');
