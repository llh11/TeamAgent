/* 开工向导：新建团队和新建项目共用。选场景 → 填要求、传资料 → 写清谁擅长什么 → AI 按资料和能力分工。
   资料和能力都存到服务端，规划、网页 AI、论文分工和 AI 对话读取同一份。 */
const KO_SCENES = {
  math: {label: '数学建模', kind: 'research', name: '数学建模队', goal: '例如：完成 2027 美赛 C 题，25 页以内英文论文',
    fields: [['赛题原文', 'area', '粘贴题目全文，或在下面上传题目 PDF'], ['竞赛与题号', 'text', '例如：国赛 B 题 / 美赛 C 题'], ['提交要求', 'area', '页数、语言、格式、是否要附代码和支撑材料'], ['可用工具', 'text', '例如：Python、MATLAB、LaTeX']],
    files: '赛题 PDF、附件数据（Excel / CSV）、论文模板、往届优秀论文', roles: [['建模手', '数学建模、优化、统计分析'], ['编程手', 'Python、数据处理、可视化'], ['论文手', '论文写作、LaTeX、图表排版']], skills: ['数学建模', '优化算法', '统计分析', 'Python', 'MATLAB', '数据可视化', '论文写作', 'LaTeX']},
  paper: {label: '科研论文', kind: 'research', name: '论文课题组', goal: '例如：研究时空图模型在交通流预测上的效果，投稿 IEEE TITS',
    fields: [['研究问题与假设', 'area', '想回答什么问题，预期贡献是什么'], ['投稿目标与格式', 'text', '期刊或会议、页数、模板'], ['已有基础', 'area', '手上有哪些数据、代码、实验结果或初稿'], ['导师或审稿人要求', 'area', '必须做的实验、对比方法、写作要求']],
    files: '参考文献、数据集说明、已有草稿、模板', roles: [['实验', '实验设计、Python、模型训练'], ['写作', '论文写作、文献综述'], ['数据', '数据采集、清洗、统计分析']], skills: ['文献综述', '实验设计', 'Python', '深度学习', '统计分析', '论文写作', '英文润色', 'LaTeX']},
  web: {label: '软件研发', kind: 'dev', name: '产品研发组', goal: '例如：做一个自习室预约网页，支持预约、改期和取消',
    fields: [['核心功能', 'area', '一行一个，写清楚谁在什么情况下做什么'], ['使用者', 'text', '例如：本校学生，约 500 人，主要用手机'], ['技术要求', 'text', '例如：Vue + Flask、部署到学校服务器；没有可留空'], ['验收方式', 'area', '怎样算做完，例如：两人同时预约同一时段会被拒绝']],
    files: '需求文档、原型图、接口文档、数据库表结构', roles: [['前端', 'Vue、页面设计、交互'], ['后端', 'Python、接口、数据库'], ['测试', '测试用例、联调、部署']], skills: ['前端', '后端', 'Python', 'Java', '数据库', 'UI 设计', '测试', '部署运维']},
  startup: {label: '创新创业', kind: 'general', name: '创新项目组', goal: '例如：完成“互联网+”校赛参赛材料和 8 分钟路演',
    fields: [['项目简介', 'area', '解决谁的什么问题，怎么做'], ['比赛与赛道要求', 'area', '评分标准、材料清单、字数和时长限制'], ['已有进展', 'area', '用户访谈、原型、专利、营收等真实情况']],
    files: '参赛通知、评分表、已有计划书、调研数据', roles: [['市场', '用户调研、竞品分析'], ['财务', '财务测算、商业模式'], ['路演', 'PPT 设计、演讲答辩']], skills: ['用户调研', '竞品分析', '财务测算', 'PPT 设计', '文案写作', '演讲答辩', '产品设计']},
  classwork: {label: '课程小组作业', kind: 'general', name: '课程小组', goal: '例如：完成市场营销课程小组报告和 10 分钟展示',
    fields: [['作业要求', 'area', '粘贴老师布置的要求和评分标准'], ['选题', 'text', '已定或备选的题目'], ['提交形式', 'text', '例如：3000 字报告 + PPT']],
    files: '作业通知、评分标准、课件、参考资料', roles: [['资料', '资料收集、数据整理'], ['撰写', '报告撰写、排版'], ['展示', 'PPT 设计、课堂展示']], skills: ['资料收集', '数据整理', '报告撰写', 'PPT 设计', '课堂展示', '排版']},
  business: {label: '商业计划书', kind: 'general', name: '商业策划组', goal: '例如：为社区咖啡店完成一份 20 页的融资计划书',
    fields: [['业务介绍', 'area', '卖什么、卖给谁、现在做到哪一步'], ['阅读对象', 'text', '投资人、银行、合作方或内部决策'], ['必须包含的内容', 'area', '例如：三年财务预测、资金用途']],
    files: '经营数据、市场报告、已有方案', roles: [['市场', '市场分析、竞品分析'], ['财务', '财务模型、成本测算'], ['统稿', '文案写作、排版']], skills: ['市场分析', '财务模型', '商业模式', '文案写作', 'PPT 设计', '数据分析']},
  event: {label: '活动筹备', kind: 'general', name: '活动筹备组', goal: '例如：4 月 20 日在图书馆前办一场 20 个摊位的创意市集',
    fields: [['时间与地点', 'text', '已确定或备选'], ['规模与对象', 'text', '例如：面向全校，约 300 人'], ['预算', 'text', '例如：3000 元，物料优先'], ['限制与注意', 'area', '场地规定、审批流程、安全要求']],
    files: '活动审批表、场地图、往届方案、物料清单', roles: [['外联', '场地沟通、赞助'], ['宣传', '海报设计、推文'], ['执行', '物料采购、现场统筹']], skills: ['活动策划', '场地沟通', '海报设计', '推文写作', '物料采购', '现场统筹']},
  doc: {label: '方案与报告', kind: 'general', name: '方案写作组', goal: '例如：写一份社区共享书架实施方案，预算 3000 元以内',
    fields: [['背景与用途', 'area', '给谁看，用来决定什么'], ['必须回答的问题', 'area', '一行一个'], ['格式要求', 'text', '字数、模板、交付格式']],
    files: '背景材料、模板、数据、过往文档', roles: [['调研', '资料收集、访谈'], ['撰写', '文案写作'], ['审校', '逻辑审核、排版']], skills: ['资料收集', '访谈', '文案写作', '数据分析', '排版', '逻辑审核']},
  team: {label: '企业协作', kind: 'general', name: '项目交付组', goal: '例如：6 月底前完成客户门户二期交付',
    fields: [['交付物清单', 'area', '一行一个，写清验收标准'], ['里程碑', 'area', '例如：4/15 需求确认，5/20 内测'], ['相关方与约束', 'area', '客户、审批人、预算、合规要求']],
    files: '合同范围、需求说明、会议纪要', roles: [['需求', '需求分析、客户沟通'], ['执行', '方案实施'], ['质量', '验收、风险跟踪']], skills: ['项目管理', '需求分析', '客户沟通', '方案实施', '质量验收', '数据分析']},
  other: {label: '其他', kind: 'general', name: '我的团队', goal: '写下想完成的事，一两句话就行',
    fields: [['具体要求', 'area', '范围、标准、限制，想到什么写什么']], files: '任何相关的文件', roles: [['成员', '']], skills: ['沟通协调', '文案写作', '数据分析', '设计', '编程', '项目管理']},
};
const KO_KEY = 'tm_kickoff';
const KO_MAX = 50 * 1048576;

async function koPost(path, token, project, body, isForm) {
  const headers = {Authorization: 'Bearer ' + token, 'X-Project-ID': project};
  if (!isForm) headers['Content-Type'] = 'application/json';
  const r = await fetch(path, {method: 'POST', headers, body: isForm ? body : JSON.stringify(body)});
  let j = null; try { j = await r.json(); } catch { /* 网关返回的不是 JSON */ }
  return j || {ok: false, error: `服务器暂时没有回应（${r.status}）`};
}
async function koUpload(token, project, files, step) {
  const failed = [];
  for (let i = 0; i < files.length; i++) {
    step(`正在上传资料 ${i + 1} / ${files.length}`);
    const fd = new FormData(); fd.append('file', files[i]); fd.append('folder', '项目资料'); fd.append('scope', 'project');
    const r = await koPost('/api/assets', token, project, fd, true).catch(() => null);
    if (!r?.ok) failed.push(files[i].name + (r?.error ? `（${r.error}）` : ''));
  }
  return failed;
}
/* 开始分工。返回写入 sessionStorage 的状态，进入工作台后由 kickoffPanel 接着显示。 */
async function koPlan(token, project, {kind, paperId, goal}) {
  const r = kind === 'research' && paperId
    ? await koPost(`/api/papers/${paperId}/plan`, token, project, {goal: goal || '按开工信息、资料和成员能力安排章节、实验与人工任务'})
    : await koPost('/api/admin/plan', token, project, {});
  return r.job_id ? {job: r.job_id} : {error: r.error || '暂时不能开始分工', reason: r.reason_code || ''};
}

function kickoffForm(host, {mode = 'team', scene = '', submit}) {
  let draft = null;
  if (mode === 'team') { try { draft = JSON.parse(sessionStorage.getItem('ta_demo_draft') || 'null'); } catch { /* 忽略损坏的草稿 */ } if (draft && KO_SCENES[draft.scene]) scene = draft.scene; }
  const team = mode === 'team', S = {scene: KO_SCENES[scene] ? scene : '', step: 0, files: [], mine: [], people: []};
  const titles = ['做什么', '要求与资料', '谁来做'];
  host.innerHTML = `<form class="ko" novalidate>
    <ol class="ko-steps">${titles.map((t, i) => `<li><button type="button" data-ko-go="${i}">${t}</button></li>`).join('')}</ol>
    <section data-ko="0">
      <fieldset class="ko-scenes"><legend>选一个最接近的场景</legend>${Object.entries(KO_SCENES).map(([k, s]) => `<label><input type="radio" name="scene" value="${k}"><span>${s.label}</span></label>`).join('')}</fieldset>
      <label class="ko-field"><span>${team ? '团队名称' : '项目名称'}</span><input name="name" maxlength="80" autocomplete="off"></label>
      <label class="ko-field"><span>想完成什么</span><textarea name="brief" rows="3" maxlength="10000"></textarea></label>
      <label class="ko-field ko-short"><span>截止时间（可选）</span><input name="deadline" type="datetime-local"></label>
    </section>
    <section data-ko="1" hidden>
      <p class="ko-tip">写得越具体，AI 分出来的任务越能直接执行。没有的可以留空，之后随时能补。</p>
      <div data-ko-fields></div>
      <div class="ko-drop" data-ko-drop><input type="file" multiple id="koFiles${team ? 'T' : 'P'}"><label for="koFiles${team ? 'T' : 'P'}"><b>上传资料</b><span data-ko-hint></span></label><ul data-ko-files></ul></div>
    </section>
    <section data-ko="2" hidden>
      <div class="ko-me"><b>我擅长</b><div class="ko-chips" data-ko-chips></div><input name="my_skills" maxlength="300" aria-label="补充我擅长的事" placeholder="其他，用逗号分隔"></div>
      <div class="ko-people"><b>还有谁一起</b><p class="ko-tip">可以先写好称呼和特长，AI 会按能力留好任务。之后把专属邀请发给本人，加入后直接接手。</p>
        <div data-ko-people></div><button type="button" class="btn ghost" data-ko-add>添加一位</button></div>
    </section>
    <p class="ko-error" role="alert"></p>
    <div class="ko-foot"><button type="button" class="btn ghost" data-ko-back>上一步</button><span class="ko-grow"></span>
      <button type="submit" class="btn ghost" data-ko-only>只创建，先不分工</button><button type="button" class="btn" data-ko-next>下一步</button><button type="submit" class="btn" data-ko-go-ai>创建并让 AI 分工</button></div>
  </form>`;
  const f = host.querySelector('form'), q = s => f.querySelector(s), err = m => { q('.ko-error').textContent = m || ''; };
  const def = () => KO_SCENES[S.scene] || KO_SCENES.other;
  let autoName = '';
  function paintScene() {
    const d = def();
    if (team && (!f.name.value || f.name.value === autoName)) { autoName = S.scene ? d.name : ''; f.name.value = autoName; }
    f.brief.placeholder = d.goal;
    const kept = Object.fromEntries([...f.querySelectorAll('[data-ko-f]')].map(e => [e.dataset.koF, e.value]));
    q('[data-ko-fields]').innerHTML = d.fields.map(([l, t, p]) => `<label class="ko-field"><span>${esc(l)}</span>${t === 'area' ? `<textarea rows="3" data-ko-f="${esc(l)}" placeholder="${esc(p)}" maxlength="6000"></textarea>` : `<input data-ko-f="${esc(l)}" placeholder="${esc(p)}" maxlength="400">`}</label>`).join('');
    for (const e of f.querySelectorAll('[data-ko-f]')) if (kept[e.dataset.koF]) e.value = kept[e.dataset.koF];
    q('[data-ko-hint]').textContent = `点击选择或拖到这里。${d.files}。Word、Excel、PPT、PDF 和文本里的文字会交给 AI 阅读，单个 50 MB 以内`;
    S.mine = S.mine.filter(x => d.skills.includes(x));
    q('[data-ko-chips]').innerHTML = d.skills.map(x => `<button type="button" class="ko-chip" aria-pressed="${S.mine.includes(x)}" data-ko-chip="${esc(x)}">${esc(x)}</button>`).join('');
  }
  function paintPeople() {
    q('[data-ko-people]').innerHTML = S.people.map((p, i) => `<div class="ko-person"><input data-ko-p="${i}" data-k="name" value="${esc(p.name)}" maxlength="40" aria-label="第 ${i + 1} 位的称呼" placeholder="称呼"><input data-ko-p="${i}" data-k="skills" value="${esc(p.skills)}" maxlength="300" aria-label="第 ${i + 1} 位擅长的事" placeholder="擅长什么"><button type="button" class="ko-x" data-ko-del="${i}" aria-label="移除第 ${i + 1} 位">移除</button></div>`).join('');
  }
  function paintFiles() {
    q('[data-ko-files]').innerHTML = S.files.map((x, i) => `<li><span>${esc(x.name)}</span><small>${(x.size / 1048576).toFixed(x.size > 1048576 ? 1 : 2)} MB</small><button type="button" class="ko-x" data-ko-rm="${i}" aria-label="移除 ${esc(x.name)}">移除</button></li>`).join('');
  }
  function addFiles(list) {
    err();
    for (const x of list) {
      if (x.size > KO_MAX) { err(`${x.name} 超过 50 MB，请压缩或拆分后再传`); continue; }
      if (S.files.length < 20 && !S.files.some(y => y.name === x.name && y.size === x.size)) S.files.push(x);
    }
    paintFiles();
  }
  function go(n) {
    if (n > 0 && !valid()) n = 0;
    S.step = n;
    f.querySelectorAll('[data-ko]').forEach(s => { s.hidden = +s.dataset.ko !== n; });
    f.querySelectorAll('[data-ko-go]').forEach(b => b.toggleAttribute('aria-current', +b.dataset.koGo === n));
    q('[data-ko-back]').hidden = n === 0; q('[data-ko-next]').hidden = n === 2; q('[data-ko-go-ai]').hidden = q('[data-ko-only]').hidden = n !== 2;
    if (n === 2 && team && !S.people.length && S.scene) { S.people = def().roles.slice(1).map(([name, skills]) => ({name, skills})); paintPeople(); }
  }
  function valid() {
    if (!f.name.value.trim()) { err(team ? '请填写团队名称' : '请填写项目名称'); f.name.focus(); return false; }
    if (!f.brief.value.trim()) { err('请用一两句话写下想完成什么，AI 需要据此分工'); f.brief.focus(); return false; }
    if (f.deadline.value && new Date(f.deadline.value) < new Date()) { err('截止时间要晚于现在'); f.deadline.focus(); return false; }
    err(); return true;
  }
  f.addEventListener('change', e => { if (e.target.name === 'scene') { S.scene = e.target.value; paintScene(); } if (e.target.type === 'file') { addFiles(e.target.files); e.target.value = ''; } });
  f.addEventListener('input', e => { const i = e.target.dataset.koP; if (i !== undefined) S.people[i][e.target.dataset.k] = e.target.value; });
  f.addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.koGo) go(+b.dataset.koGo);
    else if (b.hasAttribute('data-ko-next')) go(S.step + 1);
    else if (b.hasAttribute('data-ko-back')) { err(); go(S.step - 1); }
    else if (b.dataset.koChip) { const x = b.dataset.koChip, on = !S.mine.includes(x); S.mine = on ? [...S.mine, x] : S.mine.filter(y => y !== x); b.setAttribute('aria-pressed', on); }
    else if (b.hasAttribute('data-ko-add')) { S.people.push({name: '', skills: ''}); paintPeople(); q(`[data-ko-p="${S.people.length - 1}"]`).focus(); }
    else if (b.dataset.koDel) { S.people.splice(+b.dataset.koDel, 1); paintPeople(); }
    else if (b.dataset.koRm) { S.files.splice(+b.dataset.koRm, 1); paintFiles(); }
  });
  f.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.tagName === 'INPUT' && S.step < 2) { e.preventDefault(); go(S.step + 1); } });
  const drop = q('[data-ko-drop]');
  for (const t of ['dragenter', 'dragover']) drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('on'); });
  for (const t of ['dragleave', 'drop']) drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('on'); });
  drop.addEventListener('drop', e => addFiles(e.dataTransfer.files));
  f.onsubmit = async e => {
    e.preventDefault(); if (!valid()) return go(0);
    const ai = !e.submitter?.hasAttribute('data-ko-only'), btn = q('[data-ko-go-ai]'), label = btn.textContent;
    const buttons = [...f.querySelectorAll('.ko-foot button')]; buttons.forEach(b => { b.disabled = true; }); f.setAttribute('aria-busy', 'true');
    const step = t => { btn.textContent = t; };
    const people = S.people.filter(p => p.name.trim());
    const extra = f.my_skills.value.split(/[,，、]/).map(x => x.trim()).filter(Boolean);
    const payload = {name: f.name.value.trim(), kind: def().kind, brief: f.brief.value.trim(), deadline_ts: f.deadline.value ? new Date(f.deadline.value).getTime() / 1000 : null,
      my_skills: [...S.mine, ...extra].join('、'), roster: people,
      kickoff: {scene: S.scene, fields: [...f.querySelectorAll('[data-ko-f]')].map(x => ({label: x.dataset.koF, value: x.value.trim()})).filter(x => x.value)}};
    try { step('正在创建'); await submit(payload, {ai, files: S.files, step}); }
    catch (x) { err(x.message || '创建失败，请重试'); step(label); buttons.forEach(b => { b.disabled = false; }); f.removeAttribute('aria-busy'); }
  };
  if (S.scene) f.querySelector(`[name=scene][value=${S.scene}]`).checked = true;
  if (draft) { S.mine = (draft.skills || []).filter(x => typeof x === 'string'); f.my_skills.value = S.mine.filter(x => !def().skills.includes(x)).join('、').slice(0, 300); f.brief.value = String(draft.brief || '').slice(0, 300); }
  paintScene(); paintPeople(); go(0);
  return {focus: () => (S.scene ? f.brief : f.querySelector('[name=scene]')).focus({preventScroll: true})};
}

/* 建好之后：上传资料、发起分工，再进入工作台 */
async function koFinish({token, project, team, kind, paperId}, {ai, files, step}, goal) {
  const state = {team, project, kind, paperId, failed: files.length ? await koUpload(token, project, files, step) : []};
  if (ai) { step('AI 开始分工'); Object.assign(state, await koPlan(token, project, {kind, paperId, goal}).catch(() => ({error: '网络中断，没能开始分工'}))); }
  if (ai || state.failed.length) sessionStorage.setItem(KO_KEY, JSON.stringify(state));
}
async function kickoffTeam(payload, opt) {
  const r = await accountApi('teams', payload);
  await koFinish({token: r.token, project: 'default', team: r.team_id, kind: payload.kind, paperId: r.paper_id}, opt, payload.brief);
  localStorage.removeItem('tm_welcome_new'); sessionStorage.removeItem('ta_demo_draft');
  if (wlScene()) history.replaceState(null, '', location.pathname);
  enterToken(r.token);
}
async function kickoffProject(payload, opt) {
  const r = await api('/api/projects', payload);
  if (!r.ok) throw Error(r.error || '创建失败');
  if (payload.roster.length) await api('/api/team/planned', {members: payload.roster}).catch(() => {});
  await koFinish({token: TOKEN, project: r.project_id, team: ME.team_id, kind: payload.kind, paperId: r.paper_id}, opt, payload.brief);
  chooseProject(r.project_id);
}
function openKickoff(mode) {
  if (document.querySelector('#koDialog')) return;
  const d = document.createElement('dialog');
  d.className = 'usage-dialog ko-dialog'; d.id = 'koDialog'; d.setAttribute('aria-labelledby', 'koTitle');
  d.innerHTML = `<div class="dh"><h2 id="koTitle">${mode === 'team' ? '新建团队' : '在这个团队里新建项目'}</h2><button class="btn ghost" type="button" data-close>关闭</button></div><div data-host></div>`;
  document.body.append(d);
  const form = kickoffForm(d.querySelector('[data-host]'), {mode, submit: mode === 'team' ? kickoffTeam : kickoffProject});
  const busy = () => d.querySelector('[aria-busy]');
  d.querySelector('[data-close]').onclick = () => { if (!busy()) d.close(); };
  d.addEventListener('cancel', e => { if (busy()) e.preventDefault(); });
  d.addEventListener('close', () => d.remove());
  d.showModal(); form.focus();
}

/* ---------- 进入工作台后的分工进度：替代“添加第一项任务 / 邀请成员”弹窗 ---------- */
const KO_CAN_RETRY = {trial_available: '领取赠送额度后分工', connect: '连接 TokenPay 后分工'};
function koPanel() {
  let p = $('koPanel');
  if (!p) { p = document.createElement('section'); p.id = 'koPanel'; p.className = 'ko-panel'; p.setAttribute('aria-live', 'polite'); $('hub-main').before(p); }
  return p;
}
const koClear = () => { sessionStorage.removeItem(KO_KEY); $('koPanel')?.remove(); };
async function koInvite(id, btn) {
  const r = await api('/api/team/invitations', {member: id});
  if (!r.ok) return toast(r.error || '暂时不能生成邀请', 'bad');
  const link = `${location.origin}/app#invite=${encodeURIComponent(r.code)}`;
  try { await navigator.clipboard.writeText(link); btn.textContent = '邀请链接已复制'; }
  catch { prompt('复制这个专属邀请链接发给对方', link); }
}
async function kickoffResume() {
  let s; try { s = JSON.parse(sessionStorage.getItem(KO_KEY) || 'null'); } catch { s = null; }
  if (!s || s.team !== ME.team_id || s.project !== PROJECT_ID) return;
  const p = koPanel(), warn = s.failed?.length ? `<p class="bad">有 ${s.failed.length} 份资料没传上去：${s.failed.map(esc).join('、')}。可在「要求与资料」里重新上传。</p>` : '';
  const failedView = msg => {
    p.innerHTML = `<div><h2>团队已建好，还没有分工</h2><p>${esc(msg)}</p>${warn}</div><div class="row"><button class="btn" type="button" data-kp="retry">重新让 AI 分工</button><button class="btn ghost" type="button" data-kp="manual">自己添加任务</button><button class="btn ghost" type="button" data-kp="close">关闭</button></div>`;
  };
  p.onclick = e => {
    const b = e.target.closest('[data-kp]'); if (!b) return;
    if (b.dataset.kp === 'close') koClear();
    if (b.dataset.kp === 'manual') { koClear(); openHubNewTask(); }
    if (b.dataset.kp === 'tasks') { koClear(); workspaceSection(PROJECT_KIND === 'research' ? 'research-workspace' : 'project-tasks'); }
    if (b.dataset.kp === 'invite') withBtn(b, () => koInvite(+b.dataset.id, b));
    if (b.dataset.kp === 'retry') aiGate(() => withBtn(b, async () => {
      const r = await koPlan(TOKEN, PROJECT_ID, {kind: s.kind, paperId: s.paperId, goal: O?.brief});
      sessionStorage.setItem(KO_KEY, JSON.stringify(Object.assign(s, {error: '', job: null}, r))); kickoffResume();
    }));
  };
  if (!s.job) { if (s.error) return failedView(s.error); p.innerHTML = `<div>${warn}</div><div class="row"><button class="btn ghost" type="button" data-kp="close">知道了</button></div>`; return; }
  p.innerHTML = `<div><h2><i class="ko-spin" aria-hidden="true"></i>AI 正在分工</h2><p data-kp-stage>正在阅读你写的要求、资料和每个人的特长，通常需要 1 分钟左右。可以先看看别处，不会中断。</p>${warn}</div>`;
  const started = Date.now();
  while ($('koPanel') === p) {
    const r = await api('/api/jobs/' + s.job).catch(() => null), j = r?.job;
    if (r && r.ok === false && r.missing) return failedView('分工记录已失效，请重新发起');
    if (j?.state === 'done') break;
    if (j && j.state !== 'running') return failedView(j.result?.error || 'AI 暂时没有回应');
    const st = await api(`/api/jobs/${s.job}/stream?offset=0`).catch(() => null), el = p.querySelector('[data-kp-stage]');
    if (el && st?.stage) el.textContent = `${st.stage}　·　已用 ${Math.round((Date.now() - started) / 1000)} 秒`;
    await sleep(2500);
  }
  if ($('koPanel') !== p) return;
  FIRST = true; SIG = ''; await refresh().catch(() => {}); if (typeof humanViews !== 'undefined') await humanViews.loadHumans?.(true)?.catch?.(() => {});
  /* 页面自身的刷新可能正在途中而被跳过，这里直接读一次，避免数到旧数据 */
  const now = (await api('/api/overview').catch(() => null))?.overview || O;
  const all = [...(now?.tasks || []).filter(t => t.status !== 'cancelled'), ...(typeof HUMAN_TASKS !== 'undefined' ? HUMAN_TASKS.filter(t => t.status !== 'cancelled') : [])];
  const by = (now?.members || []).map(m => ({m, n: all.filter(t => t.assignee === m.id)})).filter(x => x.n.length || x.m.planned);
  sessionStorage.removeItem(KO_KEY);
  const research = PROJECT_KIND === 'research';
  p.innerHTML = `<div><h2>${research ? '分工方案已拟好，请确认' : `已分好 ${all.length} 项任务`}</h2><p>${research ? '在论文工作区核对章节、实验和人工任务，确认后开始执行。' : '每项都写明了分给谁和原因。不合适的可以直接改负责人，或点「重新安排」告诉 AI 怎么调整。'}</p>${warn}
    ${research && !by.length ? '' : `<ul class="ko-split">${by.map(({m, n}) => `<li><b>${esc(m.name)}</b><span>${n.length ? n.length + ' 项：' + esc(n.slice(0, 2).map(t => t.title).join('、')) + (n.length > 2 ? ' 等' : '') : '已留好位置，等待加入'}</span>${m.planned ? `<button type="button" class="btn ghost" data-kp="invite" data-id="${m.id}">复制 TA 的邀请</button>` : ''}</li>`).join('')}</ul>`}</div>
    <div class="row"><button class="btn" type="button" data-kp="tasks">${research ? '查看方案' : '查看任务'}</button><button class="btn ghost" type="button" data-kp="close">关闭</button></div>`;
}

/* ---------- 要求与资料：开工后随时补充，补完可以重新分工 ---------- */
async function openMaterials() {
  const r = await api('/api/kickoff'); if (!r.ok) return toast(r.error || '读取失败', 'bad');
  const d = document.createElement('dialog'), admin = ME.role === 'admin', def = KO_SCENES[r.scene] || KO_SCENES.other;
  d.className = 'usage-dialog ko-dialog'; d.setAttribute('aria-label', '要求与资料');
  const have = Object.fromEntries(r.fields.map(x => [x.label, x.value]));
  const fields = [...def.fields, ...r.fields.filter(x => !def.fields.some(y => y[0] === x.label)).map(x => [x.label, 'area', ''])];
  d.innerHTML = `<div class="dh"><h2>要求与资料</h2><button class="btn ghost" type="button" data-close>关闭</button></div>
    <p class="ko-tip">AI 分工、写初稿和回答问题时都会参考这里。</p>
    <form class="ko">${fields.map(([l, t, p]) => `<label class="ko-field"><span>${esc(l)}</span><textarea rows="${t === 'area' ? 3 : 1}" data-ko-f="${esc(l)}" placeholder="${esc(p)}" maxlength="6000" ${admin ? '' : 'readonly'}>${esc(have[l] || '')}</textarea></label>`).join('')}
    <div class="ko-drop"><input type="file" multiple id="koMore"><label for="koMore"><b>上传资料</b><span>${esc(def.files)}</span></label><ul data-list></ul></div>
    <p class="ko-error" role="alert"></p>
    <div class="ko-foot"><span class="ko-grow"></span>${admin ? '<button class="btn ghost" type="submit">保存</button><button class="btn" type="button" data-replan>保存并重新分工</button>' : ''}</div></form>`;
  document.body.append(d);
  const list = files => { d.querySelector('[data-list]').innerHTML = files.map(x => `<li><span>${esc(x.name)}</span><small>${x.readable ? 'AI 可阅读' : '仅供成员查看'}</small></li>`).join(''); };
  list(r.files);
  const err = m => { d.querySelector('.ko-error').textContent = m || ''; };
  const save = async () => {
    const j = await api('/api/kickoff', {scene: r.scene, fields: [...d.querySelectorAll('[data-ko-f]')].map(x => ({label: x.dataset.koF, value: x.value.trim()})).filter(x => x.value)});
    if (!j.ok) throw Error(j.error || '保存失败');
  };
  d.querySelector('#koMore').onchange = async e => {
    err('正在上传'); const bad = await koUpload(TOKEN, PROJECT_ID, [...e.target.files], err); e.target.value = '';
    err(bad.length ? '没传上去：' + bad.join('、') : ''); list((await api('/api/kickoff')).files || []);
  };
  d.querySelector('form').onsubmit = e => { e.preventDefault(); withBtn(e.submitter, async () => { try { await save(); d.close(); toast('已保存', 'ok'); } catch (x) { err(x.message); } }); };
  d.querySelector('[data-replan]')?.addEventListener('click', e => withBtn(e.currentTarget, async () => { try { await save(); d.close(); $(PROJECT_KIND === 'research' ? 'materialsBtn' : 'plan')?.scrollIntoView({block: 'center'}); if (PROJECT_KIND === 'research') workspaceSection('research-workspace'); else $('plan').click(); } catch (x) { err(x.message); } }));
  d.querySelector('[data-close]').onclick = () => d.close();
  d.addEventListener('close', () => d.remove());
  d.showModal();
}
$('materialsBtn')?.addEventListener('click', () => openMaterials().catch(e => toast(e.message, 'bad')));

/* ---------- 命令行登录确认 ---------- */
async function approveCli(code) {
  const d = document.createElement('dialog'); d.className = 'usage-dialog'; d.setAttribute('aria-label', '确认命令行登录');
  const r = await api('/api/cli/login/info', {code});
  d.innerHTML = r.ok ? `<div class="dh"><h2>允许这台电脑登录？</h2></div><p>「${esc(r.host)}」上的 teamctl 想以 <b>${esc(ME.name)}</b> 的身份加入团队「${esc(O?.project || '')}」。</p><p class="ko-code">${esc(code)}</p><p>只有终端里显示的代码与上面一致，并且是你本人刚刚运行的 <code>teamctl login</code>，才点允许。</p><p class="bad" role="alert"></p><div class="row"><button class="btn" type="button" data-ok>代码一致，允许</button><button class="btn ghost" type="button" data-close>不是我</button></div>`
    : `<div class="dh"><h2>不能完成登录</h2></div><p>${esc(r.error || '登录代码无效')}</p><div class="row"><button class="btn ghost" type="button" data-close>关闭</button></div>`;
  document.body.append(d); d.addEventListener('close', () => d.remove());
  d.querySelector('[data-close]').onclick = () => d.close();
  d.querySelector('[data-ok]')?.addEventListener('click', e => withBtn(e.currentTarget, async () => {
    const j = await api('/api/cli/login/approve', {code});
    if (!j.ok) { d.querySelector('[role=alert]').textContent = j.error || '确认失败'; return; }
    d.innerHTML = '<div class="dh"><h2>已登录</h2></div><p>可以回到终端继续了。</p><div class="row"><button class="btn" type="button">关闭</button></div>'; d.querySelector('button').onclick = () => d.close();
  }));
  d.showModal();
}
(function kickoffBoot() {
  const hit = location.hash.match(/^#cli=([A-Z0-9-]{8,9})$/i);
  if (hit) { sessionStorage.setItem('tm_cli', hit[1].toUpperCase()); history.replaceState(null, '', location.pathname + location.search); }
  localStorage.removeItem('tm_tour');   // 旧版会在刷新后自动弹出引导，改为只在用户点「新手引导」时打开
  if (!TOKEN) return;
  if (!ME || !O || $('app').hidden) return setTimeout(kickoffBoot, 300);
  const code = sessionStorage.getItem('tm_cli');
  if (code) { sessionStorage.removeItem('tm_cli'); approveCli(code).catch(e => toast(e.message, 'bad')); }
  kickoffResume().catch(e => toast(e.message || '读取分工进度失败', 'bad'));
})();
