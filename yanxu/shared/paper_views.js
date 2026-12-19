/* 科研 · 论文项目：网页与本地 Studio 共用的渲染与交互。
   AI 优先：章节默认“AI 起草 · 人核改”，写作任务进入原有任务清单，由负责人的本地 Agent 起草并推送；尚无人工版本时初稿直接成为正文，
   人改过之后 AI 的新稿作为建议。负责人也可以改为人写 · AI 辅助或人工撰写。
   编辑须持有租约锁（打开编辑器时获取、每 45 秒续约、关闭时释放），保存校验版本号，冲突时显示对方版本供合并。
   io.get(path) / io.post(path, body)：hub 接口路径，失败抛出 Error（err.data 为响应体）；io.waitJob(id)；io.toast(msg, kind)；
   io.me() 返回 {id, role}；io.isOpen('papers')；io.badge(id, n)；io.saveText(name, text) 可选，缺省时导出到资料库并 io.download(asset)。
   动态文本一律经过 hxEsc()（human_views.js）。 */
const PX_MODE = {ai: 'AI 起草 · 人核改', assist: '人写 · AI 辅助', human: '人工撰写'};
const PX_MODE_HINT = {ai: '默认方式。负责人的本地 Agent 依据写作要点、实验结果和已核实文献起草，初稿直接进入正文；负责人核改，审核人终审。',
  assist: '作者撰写，AI 润色语言、按批注修订和给出审读意见；AI 的改写作为建议逐条采纳。',
  human: '作者独立撰写，AI 不生成或改写正文，只给审读意见。适合致谢、作者贡献声明等必须本人写的内容。'};
const PX_STATUS = {todo: '待开始', writing: '撰写中', review: '待审核', rework: '退回修改', done: '已定稿'};
const PX_SUG = {draft: 'AI 起草', polish: 'AI 润色', review: 'AI 审读', revise: 'AI 按批注修订', edit: '成员修改建议', agent: 'Agent 草稿'};
const PX_SUG_STATE = {running: '生成中', ready: '待处理', accepted: '已采纳', dismissed: '已忽略', failed: '失败'};
const PX_ORIGIN = {human: '人工', ai: 'AI 起草/采纳', agent: 'Agent 起草/采纳', restore: '恢复历史版本'};
const PX_WTYPE = {code: '代码', data: '数据准备', experiment: '实验', analysis: '数据分析', figure: '图表', search: '文献检索', human: '人工工作'};
const PX_SRC = {manual: '手动', crossref: 'Crossref', arxiv: 'arXiv', agent: 'Agent 检索'};
const pxDur = s => { if (s == null) return '—'; const a = Math.abs(s), t = a >= 86400 ? (a / 86400).toFixed(1) + ' 天' : Math.round(a / 3600) + ' 小时'; return s < 0 ? '超出 ' + t : '富余 ' + t; };
const PX_KINDS = {paper: '期刊/会议论文', proposal: '开题报告/基金申请', review: '文献综述', report: '研究报告', thesis: '学位论文'};
const PX_REVIEW_KIND = {logic: '逻辑', evidence: '证据', citation: '引用', consistency: '一致性', clarity: '表达', structure: '结构',
  terminology: '术语', contradiction: '矛盾', claim: '断言缺依据', duplicate: '重复', research_question: '研究问题与假设', data: '数据核验',
  reproducibility: '复现检查', other: '其他'};
Object.assign(typeof HX_AUDIT === 'object' ? HX_AUDIT : {}, {'paper.create': '新建论文', 'paper.edit': '论文设置', 'paper.section': '新增章节', 'paper.section.edit': '章节设置',
  'paper.section.delete': '删除章节', 'paper.unlock': '解除编辑锁', 'paper.save': '保存正文', 'paper.submit': '提交审核', 'paper.review': '章节审核',
  'paper.reopen': '重新打开', 'paper.ai': '请求 AI', 'paper.ai.done': 'AI 完成', 'paper.suggest': '提交建议', 'paper.accept': '采纳建议',
  'paper.refs': '添加文献', 'paper.refs.delete': '删除文献', 'paper.plan': 'AI 规划', 'paper.rebalance': 'AI 调度', 'paper.proposal.apply': '确认提案',
  'paper.proposal.discard': '放弃提案', 'paper.check': '统稿审读'});

/* 按行对比，返回 [{t:'='|'-'|'+', s}]。用于建议与正文、历史版本的差异显示。 */
function pxDiff(a, b) {
  const A = String(a || '').split('\n'), B = String(b || '').split('\n');
  if (A.length * B.length > 400000) return [...A.map(s => ({t: '-', s})), ...B.map(s => ({t: '+', s}))];
  const n = A.length, m = B.length, L = Array.from({length: n + 1}, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = []; let i = 0, j = 0;
  while (i < n && j < m) { if (A[i] === B[j]) { out.push({t: '=', s: A[i]}); i++; j++; } else if (L[i + 1][j] >= L[i][j + 1]) out.push({t: '-', s: A[i++]}); else out.push({t: '+', s: B[j++]}); }
  while (i < n) out.push({t: '-', s: A[i++]}); while (j < m) out.push({t: '+', s: B[j++]});
  return out;
}
const pxDiffHtml = (a, b) => `<div class="px-diff">${pxDiff(a, b).map(x => `<div class="d${x.t === '=' ? 'e' : x.t === '-' ? 'd' : 'a'}">${x.t === '=' ? ' ' : x.t} ${hxEsc(x.s) || '&nbsp;'}</div>`).join('')}</div>`;
const pxWords = s => (String(s || '').match(/[一-鿿]/g) || []).length + (String(s || '').match(/[A-Za-z0-9]+(?:['\-][A-Za-z0-9]+)*/g) || []).length;
const pxLocal = ts => { if (!ts) return ''; const d = new Date(ts * 1000), p = n => String(n).padStart(2, '0'); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };
const pxTs = v => v ? new Date(v).getTime() / 1000 : null;

function installPaperViews(root, io) {
  const S = {workOpen: !!localStorage.getItem('tm_px_work'), list: null, pid: +localStorage.getItem('tm_px_paper') || 0, data: null, sig: '', alive: true, ed: null};
  let dialog = document.querySelector('dialog.px-dialog');
  if (!dialog) { dialog = document.createElement('dialog'); dialog.className = 'hx-dialog px-dialog wide'; document.body.appendChild(dialog); }
  dialog.addEventListener('close', () => { closeEditor(); dialog.innerHTML = ''; });
  const me = () => io.me() || {};
  const editing = () => root?.contains(document.activeElement) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
  async function busy(btn, fn) { if (btn) btn.disabled = true; try { return await fn(); } finally { if (btn) btn.disabled = false; } }
  function modal(title, body, wide = true) {
    closeEditor();
    dialog.oncancel = null;
    dialog.onclick = null;
    dialog.classList.remove('px-manuscript');
    dialog.classList.toggle('wide', !!wide);
    dialog.innerHTML = `<div class="hx-dh"><h2>${hxEsc(title)}</h2><button class="${HX_GHOST}" type="button" data-px-close>关闭</button></div>${body}`;
    dialog.querySelector('[data-px-close]').onclick = () => dialog.close();
    if (!dialog.open) dialog.showModal();
    return dialog;
  }
  const memberOpts = (sel, blank) => `${blank ? `<option value="">${hxEsc(blank)}</option>` : ''}${(S.data?.members || []).map(m => `<option value="${m.id}" ${m.id === sel ? 'selected' : ''}>${hxEsc(m.name)}${m.load ? ` · 在写 ${m.load.sections} 章` : ''}${m.skills ? ' · ' + hxEsc(m.skills.slice(0, 20)) : ''}</option>`).join('')}`;
  const modeOpts = (sel, pol) => Object.entries(PX_MODE).map(([k, v]) => `<option value="${k}" ${k === sel ? 'selected' : ''} ${pol && ((k === 'ai' && !pol.draft) || (k === 'assist' && !pol.polish && !pol.review)) ? 'disabled' : ''}>${v}</option>`).join('');
  const modeChip = m => `<span class="px-mode m-${hxEsc(m)}">${hxEsc(PX_MODE[m] || m)}</span>`;
  const state = s => `<span class="hx-state px-st-${hxEsc(s)}">${hxEsc(PX_STATUS[s] || s)}</span>`;
  const jobPanel = attr => `<section class="px-job" ${attr} hidden aria-label="AI 作业进度"><div class="hx-line"><b data-job-stage role="status"></b><span class="hx-muted" data-job-elapsed></span></div><div data-job-counters></div><div data-job-timeline></div></section>`;
  const jobFormat = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 1});
  const jobNumber = n => Number.isFinite(n) ? jobFormat.format(n) : '—';

  async function watchPaperJob(id, box) {
    if (!box || !id) return null;
    box.hidden = false;
    box.dataset.jobId = String(id);
    const current = () => S.alive && box.isConnected && box.dataset.jobId === String(id);
    const stage = box.querySelector('[data-job-stage]');
    stage.textContent = '等待作业状态…';
    let failures = 0;
    while (current()) {
      try {
        const r = await io.get(`/api/jobs/${id}/stream`);
        if (!current()) return null;
        failures = 0;
        const running = r.job.state === 'running';
        const failed = r.job.state === 'failed' || r.job.result?.state === 'failed';
        const calls = r.model_calls || [], active = calls.at(-1);
        const phase = active?.state === 'running' ? {waiting: '等待模型响应', reasoning: '模型推理中', output: '正在生成'}[active.phase] : '';
        const title = running ? [r.stage || '正在排队', phase].filter(Boolean).join(' · ') : failed ? 'AI 作业失败' : 'AI 作业完成';
        if (stage.textContent !== title) stage.textContent = title;
        box.dataset.runState = running ? 'running' : failed ? 'failed' : 'done';
        box.querySelector('[data-job-elapsed]').textContent = `耗时 ${jobNumber(Math.max(0, (r.job.finished_at || r.now) - r.job.created_at))} 秒`;
        const usage = (key) => {
          const known = calls.filter(c => Number.isFinite(c[key]));
          if (!known.length) return running ? '等待回传' : '未回传';
          return jobNumber(known.reduce((n, c) => n + c[key], 0)) + (known.length < calls.length ? '（部分）' : '');
        };
        const rate = active?.state === 'running' && r.now - r.updated <= 4
          ? Number.isFinite(active.tokens_per_second) ? [jobNumber(active.tokens_per_second) + ' Token/s', '实时生成速度']
            : Number.isFinite(active.chars_per_second) ? [jobNumber(active.chars_per_second) + ' 字符/秒', '流式速度'] : null
          : Number.isFinite(active?.average_tokens_per_second) ? [jobNumber(active.average_tokens_per_second) + ' Token/s', '最近一次请求平均'] : null;
        const stats = [['输入 Token', usage('input_tokens')], ['输出 Token', usage('output_tokens')], ['推理 Token', usage('reasoning_tokens')]];
        if (running && active?.state === 'running' && !Number.isFinite(active.output_tokens)) stats.push(['当前生成字符', jobNumber((active.output_chars || 0) + (active.reasoning_chars || 0))]);
        if (rate) stats.push([rate[1], rate[0]]);
        const counters = box.querySelector('[data-job-counters]');
        const values = `${active?.model ? `<p class="hx-muted">模型 ${hxEsc(active.model)}</p>` : ''}<dl class="px-job-metrics">${stats.map(([k,v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`;
        if (counters.innerHTML !== values) counters.innerHTML = values;
        const byStage = new Map(calls.map(c => [c.label, c]));
        const items = (r.stages || []).map((s, i, all) => {
          const c = byStage.get(s.stage);
          const figures = c && [Number.isFinite(c.elapsed) ? jobNumber(c.elapsed) + ' 秒' : '',
            Number.isFinite(c.output_tokens) ? '输出 ' + jobNumber(c.output_tokens) + ' Token' : '',
            Number.isFinite(c.reasoning_tokens) ? '推理 ' + jobNumber(c.reasoning_tokens) + ' Token' : '', c.state === 'failed' ? '调用失败' : ''].filter(Boolean);
          return `<li${running && i === all.length - 1 ? ' aria-current="step"' : ''}>${hxEsc(s.stage)}${figures?.length ? `<small class="hx-muted">${figures.join(' · ')}</small>` : ''}</li>`;
        });
        const timeline = box.querySelector('[data-job-timeline]');
        const steps = `${items.length ? `<details><summary>执行步骤（${items.length}）</summary><ol>${items.join('')}</ol></details>` : ''}${failed && r.job.result?.error ? `<p class="hx-bad">${hxEsc(r.job.result.error)}</p>` : ''}`;
        if (timeline._steps !== steps) {
          const expanded = timeline.querySelector('details')?.open;
          timeline.innerHTML = steps; timeline._steps = steps;
          if (expanded && timeline.querySelector('details')) timeline.querySelector('details').open = true;
        }
        if (!running) return r.job;
      } catch (err) {
        if (!current()) return null;
        stage.textContent = '进度连接中断，正在重试';
        if (++failures >= 6) { stage.textContent = '暂时无法读取进度，请重新打开查看'; return null; }
      }
      await new Promise(resolve => setTimeout(resolve, 1100));
    }
    return null;
  }

  /* ---------- 列表与总览 ---------- */
  async function load(force) {
    if (!root || !me().id) return;
    io.changed?.();
    let list, data = null, work = null;
    try {
      list = await io.get('/api/papers');
      io.badge('papers', list.counts.mine + list.counts.review);
      if (!list.papers.some(p => p.id === S.pid)) S.pid = list.papers[0]?.id || 0;
      const pid = S.pid;
      if (pid) [data, work] = await Promise.all([io.get('/api/papers/' + pid), io.get(`/api/papers/${pid}/work`)]);
      if (pid !== S.pid) return;
    } catch (e) { if (force) root.innerHTML = `<p class="hx-bad">${hxEsc(e.message || '暂时无法读取论文')}</p>`; return; }
    const sig = JSON.stringify([list, data, work]); if (!force && sig === S.sig) return;
    S.sig = sig; S.list = list; S.data = data; S.work = work;
    if (force || (io.isOpen('papers') && !editing())) render();
  }
  function render() {
    const L = S.list; if (!L || !root) return;
    const d = S.data, p = d?.paper;
    const sel = L.papers.length ? `<label class="px-pick"><span class="hx-muted">论文</span><select data-px-paper aria-label="选择论文">${L.papers.map(x => `<option value="${x.id}" ${x.id === S.pid ? 'selected' : ''}>${hxEsc(x.title)}${x.status === 'archived' ? '（已归档）' : ''} · ${x.stats.done}/${x.stats.sections} 章定稿</option>`).join('')}</select></label>` : '';
    const head = `<div class="hx-head">${sel}<span class="hx-grow"></span>
      ${p?.proposal ? `<button class="${HX_BTN}" data-px="show-proposal">查看待确认提案</button>` : ''}
      ${d?.can_manage && !p?.proposal ? `<button class="${HX_BTN}" data-px="plan" ${d.active ? '' : 'disabled'}>${p?.plan_state === 'running' ? '查看规划进度' : '规划论文与实验'}</button>` : ''}
      ${p ? `<button class="${HX_GHOST}" data-px="manuscript" ${d.sections.length ? '' : 'disabled'}>打开文档</button>
        <button class="${HX_GHOST}" data-px="download" title="选择 Markdown、LaTeX、BibTeX 或初稿包">下载稿件</button>
        <details class="compact-menu px-menu"><summary>更多</summary><div class="menu-items">
          <details><summary>论文与协作</summary>
            <button class="${HX_GHOST}" data-px="new" ${L.active ? '' : 'disabled'}>新建论文</button>
            ${d.can_manage ? `<button class="${HX_GHOST}" data-px="settings">论文设置与 AI 权限</button><button class="${HX_GHOST}" data-px="rebalance" ${d.active ? '' : 'disabled'}>检查调度卡点</button>` : ''}
            <button class="${HX_GHOST}" data-px="gates">人工前置事项</button></details>
          <details><summary>质量与投稿</summary>
            <button class="${HX_GHOST}" data-px="check" ${p.ai_policy.review && d.ai_ready && p.review?.state !== 'running' ? '' : 'disabled'}>AI 统稿审读</button>
            <button class="${HX_GHOST}" data-px="statement">AI 使用声明</button><button class="${HX_GHOST}" data-px="simreport">全文查重报告</button>
            ${d.can_manage ? `<button class="${HX_GHOST}" data-px="presubmit">投稿前检查</button>` : ''}</details>
          <details><summary>正式交付</summary>
            <button class="${HX_GHOST}" data-px="package" title="交付材料、冻结快照、复跑进度与复现包">科研交付</button></details>
        </div></details>` : `<button class="${HX_BTN}" data-px="new" ${L.active ? '' : 'disabled'}>新建论文</button>`}</div>`;
    const note = L.active ? '' : '<p class="hx-bad hx-note">当前项目已暂停或结束，只能查看。</p>';
    if (!p) { root.innerHTML = head + note + `<div class="hx-empty">还没有论文。点“新建论文”套用章节模板，再交给 AI 规划章节、实验与分工。</div>`; return; }
    const st = d.stats, pol = p.ai_policy;
    const secs = d.sections || [];
    const withTarget = secs.filter(x => Number(x.target_words) > 0);
    const targetedWords = withTarget.reduce((acc, x) => acc + Number(x.words || 0), 0);
    const untargetedCount = secs.length - withTarget.length;
    const wordsBadge = st.target
      ? (untargetedCount > 0
        ? `<span><b>${st.words}</b> 字<span class="hx-muted">（已设目标 ${withTarget.length} 章：${targetedWords} / ${st.target}）</span></span>`
        : `<span><b>${st.words}</b> / ${st.target} 字</span>`)
      : `<span><b>${st.words}</b> 字</span>`;
    const bar = `<div class="px-overview"><div><b>${hxEsc(p.title)}</b><span class="hx-muted">${hxEsc(p.kind_label)}${p.venue ? ' · ' + hxEsc(p.venue) : ''}${p.deadline_ts ? ' · 截止 ' + hxTime(p.deadline_ts) : ''}</span></div>
      <div class="px-stats"><span><b>${st.done}</b>/${st.sections} 章定稿</span><span><b>${st.review}</b> 章待审</span>${wordsBadge}
      <span>${Object.entries(st.modes).filter(([, n]) => n).map(([k, n]) => `${PX_MODE[k]} ${n}`).join(' · ') || '尚无章节'}</span>
      <span class="hx-muted">AI 权限：${[pol.draft && '起草', pol.polish && '润色', pol.review && '审读'].filter(Boolean).join('、') || '全部关闭'}</span></div>
      <div class="meter px-meter"><i data-pct="${st.pct}"></i></div></div>`;
    const paperKey = String(p.id);
    const menuSelector = '.px-menu, .px-menu .menu-items > details';
    const expanded = root.dataset.pxRenderedPaper === paperKey
      ? [...root.querySelectorAll(menuSelector)].map(menu => menu.open) : [];
    root.innerHTML = head + note + bar + proposalView(d) + sectionsView(d) + workView(d, S.work) + checkView(p) + refsView(d, S.work);
    root.dataset.pxRenderedPaper = paperKey;
    root.querySelectorAll(menuSelector).forEach((menu, index) => { if (expanded[index]) menu.open = true; });
    /* 本地 Studio 的内容安全策略禁止内联 style 属性, 进度宽度通过 CSSOM 设置 */
    root.querySelectorAll('[data-pct]').forEach(e => { e.style.width = Math.max(0, Math.min(100, +e.dataset.pct || 0)) + '%'; });
    const check = root.querySelector('[data-paper-check]');
    if (check && p.review.job_id) watchPaperJob(p.review.job_id, check).then(j => {
      if (j?.state === 'done' && p.review?.state === 'running' && check.isConnected) load(true);
    });
  }
  function sectionsView(d) {
    const rows = d.sections.map((s, i) => {
      const flags = [s.lock ? `<span class="px-flag lock">${s.lock.mine ? '我正在编辑' : hxEsc(s.lock.name) + ' 编辑中'}</span>` : '',
        s.work_total ? `<span class="px-flag ${s.work_done < s.work_total ? 'lock' : ''}" title="支撑本章的代码、实验与人工工作">工作 ${s.work_done}/${s.work_total}</span>` : '',
        s.unverified_refs?.length ? `<span class="px-flag warn">待核实文献 ${s.unverified_refs.length}</span>` : '',
        s.suggestions ? `<span class="px-flag">建议 ${s.suggestions}</span>` : '', s.comments ? `<span class="px-flag">批注 ${s.comments}</span>` : '',
        s.placeholders ? `<span class="px-flag warn">待补 ${s.placeholders}</span>` : '', s.missing_refs.length ? `<span class="px-flag warn">缺文献 ${s.missing_refs.length}</span>` : '',
        s.overdue ? '<span class="px-flag bad">已逾期</span>' : '', s.stalled ? '<span class="px-flag warn">停滞</span>' : ''].join('');
      const mine = s.owner === d.me;
      const writing = S.work?.items.find(x => x.category === 'writing' && !x.missing && x.sections.includes(s.id));
      const block = writing?.block ? writing : null;
      const drafting = writing && !writing.done && !s.words && s.mode === 'ai';
      const draftStatus = drafting ? writing.cloud_state === 'running' ? '云端 AI 起草中'
        : writing.cloud_state === 'failed' ? '云端失败 · 待接手' : writing.status === 'doing' ? 'Agent 起草中'
        : writing.status === 'blocked' ? '起草受阻' : '等待起草' : '';
      const checklist = block ? `<details class="px-block"><summary>板块清单 · ${1 + block.block_steps.length} 项</summary><ol>${block.block_steps.map(x => `<li>${hxEsc(x.title)}<div class="hx-muted">${hxEsc(x.accept)}</div></li>`).join('')}<li>章节正文与依据</li></ol><code>${hxEsc(block.prefix)}</code></details>` : '';
      return `<tr class="${mine ? 'mine' : ''}"><td class="hx-muted">${i + 1}</td><td><button class="hx-link px-title" data-px="open" data-id="${s.id}" title="${s.can_edit && !drafting && ['todo', 'writing', 'rework'].includes(s.status) ? '打开并编辑本章' : '打开查看本章'}">${hxEsc(s.title)}</button><span class="px-access ${s.can_edit && !drafting && ['todo', 'writing', 'rework'].includes(s.status) ? 'edit' : ''}">${s.can_edit && !drafting && ['todo', 'writing', 'rework'].includes(s.status) ? '可编辑' : '查看'}</span>${s.core ? '<span class="px-core" title="核心科研内容，负责人与审核人重点核对">核心</span>' : ''}
        ${s.brief ? `<div class="hx-muted px-brief">${hxEsc(s.brief.slice(0, 90))}</div>` : ''}<div class="px-flags">${flags}</div>${checklist}</td>
        <td>${modeChip(s.mode)}</td><td>${hxEsc(s.owner_name)}<div class="hx-muted">审 ${hxEsc(s.reviewer_name)}</div></td><td>${draftStatus ? `<span class="hx-state">${draftStatus}</span>` : writing?.done && s.words && s.mode === 'ai' && s.status === 'writing' ? '<span class="hx-state">待核改</span>' : state(s.status)}</td>
        <td class="px-num">${s.words}${s.target_words ? `<span class="hx-muted"> / ${s.target_words}</span>` : ''}</td><td class="hx-muted">${s.schedule_issue
          ? `<span class="hx-bad">${hxEsc(s.schedule_issue)}</span>` : s.planned_start ? hxTime(s.planned_start) + ' 至 ' + hxTime(s.planned_end) : s.due_ts ? hxTime(s.due_ts) : '—'}</td>
        <td><div class="hx-ops">${block?.done ? `<button class="${HX_GHOST}" data-px="block-package" data-id="${block.id}">下载板块成品</button>` : ''}${s.can_review ? `<button class="${HX_BTN}" data-px="review" data-id="${s.id}">审核</button>` : ''}</div></td></tr>`;
    }).join('');
    return `<div class="hx-scroll"><table class="hx-tbl px-sections"><thead><tr><th>#</th><th>章节</th><th>写作方式</th><th>负责人</th><th>状态</th><th>字数</th><th>截止</th><th>审核与成品</th></tr></thead>
      <tbody>${rows || `<tr><td colspan="8" class="hx-muted">还没有章节。${d.can_manage ? '可以手动添加，或点“AI 规划分工”。' : '等待论文发起人安排章节。'}</td></tr>`}</tbody></table></div>
      ${d.can_manage && d.active ? `<form class="px-add" data-px-form="add"><input name="title" placeholder="新增章节标题" maxlength="200" required aria-label="新增章节标题"><select name="mode" aria-label="写作方式">${modeOpts(d.paper.ai_policy.draft ? 'ai' : 'assist', d.paper.ai_policy)}</select>
        <select name="owner" aria-label="负责人">${memberOpts(null, '按技能与负担自动分配')}</select><button class="${HX_GHOST}">添加章节</button></form>` : ''}`;
  }
  function workView(d, W) {
    if (!W) return '';
    const sc = W.schedule, secTitle = Object.fromEntries(d.sections.map(s => [s.id, s.title])), linkTitle = Object.fromEntries(W.items.map(l => ['L' + l.id, l.title.replace(/^\[论文[^\]]*\] /, '')]));
    const depText = l => l.link_deps.map(k => k[0] === 'S' ? '章节「' + (secTitle[+k.slice(1)] || k) + '」' : linkTitle[k] || k).join('、');
    const row = l => `<tr class="${l.critical && !l.done ? 'px-crit' : ''}"><td><b>${hxEsc(l.title.replace(/^\[论文[^\]]*\] /, ''))}</b>${l.critical && !l.done ? '<span class="px-flag bad">关键路径</span>' : ''}
        <div class="hx-muted">${hxEsc(l.type_label)}${l.executor === 'human' && l.reason ? ' · ' + hxEsc(l.reason) : ''}${l.link_deps.length ? ' · 依赖 ' + hxEsc(depText(l)) : ''}${l.gate_wait?.length ? ' · 等待前置事项 ' + l.gate_wait.map(id => '#' + id).join('、') : ''}</div>
        ${l.outputs?.length ? `<div class="px-flags">${l.outputs.slice(0, 6).map(o => `<button class="hx-link px-out" data-px="out" data-path="${hxEsc(o)}">${hxEsc(o.slice(l.prefix.length))}</button>`).join('')}${l.outputs.length > 6 ? `<span class="hx-muted">等 ${l.outputs.length} 个</span>` : ''}</div>` : ''}</td>
      <td><span class="px-exec ${l.executor}">${l.executor === 'agent' ? 'Agent 执行' : '人完成'}</span><div class="hx-muted">${hxEsc(l.assignee_name || '')}</div></td>
      <td><span class="hx-state">${hxEsc(l.status_label)}</span>${l.executor === 'agent' && !l.done ? `<div class="hx-muted">${l.progress}%</div>` : ''}${l.note && !l.done ? `<div class="hx-muted px-brief">${hxEsc(l.note.slice(0, 60))}</div>` : ''}</td>
      <td class="hx-muted">${l.schedule_issue ? `<span class="hx-bad">${hxEsc(l.schedule_issue)}</span>` : l.planned_start
        ? hxTime(l.planned_start) + ' 至 ' + hxTime(l.planned_end) : l.plan_due ? hxTime(l.plan_due) : '—'}
        <div>${l.done ? '已完成' : l.planned_start || l.schedule_issue ? '' : hxEsc(pxDur(l.slack))}</div></td>
      <td class="hx-muted">${l.sections.map(x => hxEsc(secTitle[x] || '')).join('、') || '—'}</td>
      <td>${l.outputs?.some(o => o.endsWith('.bib')) ? l.outputs.filter(o => o.endsWith('.bib')).map(o => `<button class="${HX_GHOST}" data-px="import-bib" data-path="${hxEsc(o)}">导入文献</button>`).join('') : ''}${d.can_manage ? `<button class="${HX_GHOST}" data-px="unlink" data-id="${l.id}" title="任务本身保留在任务清单或人员协同中">解除关联</button>` : ''}</td></tr>`;
    const agent = W.items.filter(l => l.executor === 'agent'), human = W.items.filter(l => l.executor === 'human');
    const done = W.items.filter(l => l.done).length;
    const plan = sc.deadline ? `截止 <b>${hxTime(sc.deadline)}</b> · 统稿与审核预留至 ${hxTime(sc.end)} · 按依赖预计 <b class="${sc.feasible ? '' : 'hx-bad'}">${hxTime(sc.finish)}</b> 完成`
      : `未设截止时间 · 按依赖预计 <b>${hxTime(sc.finish)}</b> 完成（在论文设置中填写截止时间后可倒排计划）`;
    return `<details class="px-work" ${S.workOpen ? 'open' : ''}><summary><b>执行明细</b> <span class="hx-muted">${done}/${W.items.length} 项完成</span></summary>
      <div class="px-sched ${sc.feasible ? '' : 'bad'}">${plan}${sc.feasible ? '' : `<div class="hx-bad">按当前工时排不进截止时间：${sc.late.slice(0, 5).map(hxEsc).join('、')}${sc.late.length > 5 ? ' 等' : ''}。可以压缩范围、增加人手或调整截止时间。</div>`}
        ${sc.deadline && sc.critical?.length ? `<div class="hx-muted">没有富余时间的工作：${sc.critical.slice(0, 8).map(hxEsc).join('、')}${sc.critical.length > 8 ? ' 等' : ''}</div>` : ''}${sc.overloaded?.length ? `<div class="hx-bad">人工工时超出可用时间：${sc.overloaded.map(o => `${hxEsc((d.members.find(m => m.id === o.member) || {}).name || '')} ${o.hours} 小时 / 可用约 ${o.available} 小时`).join('；')}</div>` : ''}</div>
      ${W.items.length ? `<div class="hx-scroll"><table class="hx-tbl px-worktbl"><thead><tr><th>工作项</th><th>执行</th><th>状态</th><th>计划完成</th><th>支撑章节</th><th></th></tr></thead><tbody>
        ${agent.length ? `<tr><th colspan="6">Agent 执行 · 代码 / 实验 / 分析 / 绘图 / 检索</th></tr>${agent.map(row).join('')}` : ''}${human.length ? `<tr><th colspan="6">必须由人完成</th></tr>${human.map(row).join('')}` : ''}</tbody></table></div>`
        : '<p class="hx-muted">还没有工作项。点“AI 规划分工”会同时拆分实验、代码、检索与人工工作，也可以手动添加。</p>'}
      <div class="hx-actions">${d.can_manage && d.active ? `<button class="${HX_GHOST}" data-px="work-add">添加工作项</button><button class="${HX_GHOST}" data-px="schedule" ${sc.deadline || sc.uses_calendar ? '' : 'disabled title="先填写截止时间或保存成员日程"'}>${sc.uses_calendar ? '按成员日程排期' : '按截止时间排期'}</button>` : ''}
        <button class="${HX_GHOST}" data-px="search">检索文献</button></div></details>`;
  }
  function proposalView(d) {
    const pr = d.paper.proposal; if (!pr) return '';
    const can = d.can_manage;
    const secRows = (pr.sections || []).map((r, i) => `<tr data-i="${i}"><td><input type="checkbox" name="inc" ${r.include !== false ? 'checked' : ''} ${can ? '' : 'disabled'} aria-label="采用"></td>
      <td><b>${hxEsc(r.title)}</b>${r.core ? '<span class="px-core">核心</span>' : ''}<div class="hx-muted px-brief">${hxEsc(r.brief.slice(0, 120))}</div>${r.reason ? `<div class="hx-muted">${hxEsc(r.reason)}</div>` : ''}</td>
      <td><select name="mode" ${can ? '' : 'disabled'}>${modeOpts(r.mode, d.paper.ai_policy)}</select></td><td><select name="owner" ${can ? '' : 'disabled'}>${memberOpts(r.owner)}</select></td>
      <td><select name="reviewer" ${can ? '' : 'disabled'}>${memberOpts(r.reviewer)}</select></td><td class="hx-muted">${r.target_words || '—'}${r.due_days ? ` · ${r.due_days} 天` : ''}${r.deps.length ? ' · 依赖 ' + r.deps.map(k => hxEsc((pr.sections.find(x => x.key === k) || {}).title || k)).join('、') : ''}</td></tr>`).join('');
    const htRows = (pr.human_tasks || []).map((t, i) => `<tr data-h="${i}"><td><input type="checkbox" name="inc" ${t.include !== false ? 'checked' : ''} ${can ? '' : 'disabled'} aria-label="采用"></td>
      <td><b>${hxEsc(t.title)}</b><div class="hx-muted">${t.criteria.map(hxEsc).join('；')}</div></td><td colspan="2"><select name="assignee" ${can ? '' : 'disabled'}>${memberOpts(t.assignee, '按技能自动分配')}</select></td><td colspan="2" class="hx-muted">${hxEsc(t.role)} · ${t.due_hours} 小时</td></tr>`).join('');
    const mvRows = (pr.moves || []).map((m, i) => `<tr data-m="${i}"><td><input type="checkbox" name="inc" ${m.include !== false ? 'checked' : ''} ${can ? '' : 'disabled'} aria-label="采用"></td>
      <td><b>${hxEsc(m.title)}</b><div class="hx-muted">${hxEsc(m.reason)}</div></td><td>${hxEsc(m.from_name)} →</td><td colspan="3"><select name="owner" ${can ? '' : 'disabled'}>${memberOpts(m.owner)}</select></td></tr>`).join('');
    const secName = k => (pr.sections || []).find(x => x.key === k)?.title || (pr.existing || {})[k] || (pr.work || []).find(x => x.key === k)?.title || k;
    const wkRows = (pr.work || []).map((w, i) => `<tr data-w="${i}"><td><input type="checkbox" name="inc" ${w.include !== false ? 'checked' : ''} ${can ? '' : 'disabled'} aria-label="采用"></td>
      <td><b>${hxEsc(w.title)}</b> <span class="px-flag">${hxEsc(PX_WTYPE[w.type] || w.type)}</span><div class="hx-muted px-brief">${hxEsc(w.detail.slice(0, 180))}</div><details><summary>材料、交付与验收</summary><div class="hx-pre">${hxEsc(w.detail)}
${hxEsc(w.accept || w.criteria?.join("；") || "")}</div></details>
        ${w.executor === 'human' ? `<div class="hx-muted">需要人做：${hxEsc(w.why_human)}</div>` : ''}${w.deps.length ? `<div class="hx-muted">依赖 ${w.deps.map(k => hxEsc(secName(k))).join('、')}</div>` : ''}</td>
      <td><select name="executor" ${can ? '' : 'disabled'} data-orig="${w.executor}"><option value="agent" ${w.executor === 'agent' ? 'selected' : ''}>Agent 执行</option><option value="human" ${w.executor === 'human' ? 'selected' : ''}>人完成</option></select></td>
      <td>${pr.compact && w.executor === 'agent' && w.sections.length === 1 ? '<div class="hx-muted">专属工作随板块负责人</div>' : ''}<select name="assignee" ${can ? '' : 'disabled'}>${memberOpts(w.assignee)}</select></td><td class="hx-muted">${w.est_hours} 小时</td>
      <td class="hx-muted">${w.sections.map(k => hxEsc(secName(k))).join('、') || '—'}</td></tr>`).join('');
    const title = pr.kind === 'plan' ? 'AI 分工提案' : (pr.source === 'ai' ? 'AI 调度提案' : '规则调度提案');
    return `<section class="px-proposal" tabindex="-1" aria-label="待确认提案"><div class="hx-line"><b>${title} · 待确认</b><span class="hx-muted">${hxTime(pr.created)}</span></div>
      <p class="hx-muted">${pr.notes ? hxEsc(pr.notes.replace(/[。.]?$/, '。')) : ''}提案确认前不会改动任何章节或任务。可以逐项调整写作方式、负责人与审核人，或取消勾选不采用的项。核心章节如改为 AI 起草，确认时需要再次确认。</p>
      ${secRows || htRows || mvRows || wkRows ? `<div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>采用</th><th>内容</th><th>写作方式</th><th>负责人</th><th>审核人</th><th>说明</th></tr></thead><tbody>${secRows}${wkRows ? `<tr><th colspan="6">科研工作分解（Agent 执行的进入任务清单，人完成的进入人员协同）</th></tr>${wkRows}` : ''}${htRows ? `<tr><th colspan="6">需要由人完成的科研任务（进入人员协同）</th></tr>${htRows}` : ''}${mvRows}</tbody></table></div>` : '<p class="hx-muted">当前无需新增章节或额外工作。</p>'}
      ${can ? `<div class="hx-actions"><button class="${HX_BTN}" data-px="apply" ${secRows || htRows || mvRows || wkRows || pr.kind === 'plan' ? '' : 'disabled'}>确认并交给 Agent</button><button class="${HX_GHOST}" data-px="discard">放弃提案</button></div>` : ''}</section>`;
  }
  function checkView(p) {
    const r = p.review; if (!r) return '';
    const job = r.job_id ? jobPanel('data-paper-check') : '';
    if (r.state === 'running') return `<section class="px-check"><b>AI 统稿审读进行中</b>${job}</section>`;
    if (r.state === 'failed') return `<section class="px-check"><b>AI 统稿审读失败</b>${job}<p class="hx-bad">${hxEsc(r.error)}</p></section>`;
    return `<details class="px-check" open><summary><b>AI 统稿审读 · ${r.items.length} 条意见</b> <span class="hx-muted">${hxTime(r.ts)} · 仅供参考，由各章负责人判断是否修改</span></summary>
      ${job}<p>${hxEsc(r.summary)}</p><ul class="px-items">${r.items.map(i => `<li><span class="px-flag">${hxEsc(PX_REVIEW_KIND[i.kind] || i.kind)}</span> <b>${hxEsc(i.section)}</b> ${hxEsc(i.comment)}${i.evidence ? `<p class="hx-muted">证据或缺口　${hxEsc(i.evidence)}</p>` : ''}${i.verify ? `<p>核验动作　${hxEsc(i.verify)}</p>` : ''}</li>`).join('')}</ul></details>`;
  }
  function refsView(d, W) {
    const refs = d.refs, sr = W?.search;
    const search = sr ? `<div class="px-search"><div class="hx-line"><b>最近一次检索</b><span class="hx-muted">${hxTime(sr.created)} · ${sr.queries.map(hxEsc).join('；')}</span></div>
      ${sr.state === 'running' ? '<p class="hx-muted">检索中…</p>' : sr.state === 'failed' ? `<p class="hx-bad">${hxEsc(sr.error)}</p>` : `${sr.error ? `<p class="hx-muted">${hxEsc(sr.error)}</p>` : ''}
      <p class="hx-muted">条目来自 Crossref 与 arXiv 数据库，AI 只做相关性排序。勾选后加入文献库。</p>
      <form data-px-form="search-add" data-id="${sr.id}">${sr.results.map((x, i) => `<label class="px-cand"><input type="checkbox" name="i" value="${i}" ${x.in_library ? 'disabled' : ''}>
        <span><b>${hxEsc(x.title)}</b> <span class="px-flag">${hxEsc(PX_SRC[x.source])}</span>${x.score != null ? ` <span class="px-flag ${x.score >= 70 ? 'lock' : ''}">相关 ${x.score}</span>` : ''}${x.in_library ? ' <span class="hx-muted">已在库中</span>' : ''}
        <small>${hxEsc(x.authors.slice(0, 120))} · ${hxEsc(x.venue)} ${hxEsc(x.year)}${x.doi ? ' · DOI ' + hxEsc(x.doi) : ''}${x.reason ? ' · ' + hxEsc(x.reason) : ''}</small>${x.abstract ? `<small class="hx-muted">${hxEsc(x.abstract.slice(0, 220))}…</small>` : ''}</span></label>`).join('') || '<p class="hx-muted">没有检索到结果，换个检索词试试。</p>'}
      ${sr.results.length ? `<div class="hx-actions"><button class="${HX_GHOST}">加入所选文献</button></div>` : ''}</form>`}</div>` : '';
    const unverifiedCount = refs.filter(r => !r.verified).length;
    return `<details class="px-refs" ${S.refsOpen ? 'open' : ''}><summary><b>文献库 · ${refs.length} 条</b> <span class="hx-muted">正文用 [@key] 引用；AI 只能引用这里的文献</span></summary>
      ${unverifiedCount ? `<div class="hx-actions px-cand-tip"><button class="${HX_GHOST}" data-px="ref-verify-all">一键核实全部待核实文献（${unverifiedCount} 条）</button></div>` : ''}
      <div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>key</th><th>文献</th><th>引用</th><th></th></tr></thead><tbody>${refs.map(r => `<tr><td><code>${hxEsc(r.key)}</code></td>
        <td>${hxEsc(r.authors)}${r.authors ? '. ' : ''}<b>${hxEsc(r.title)}</b>${r.venue ? '. ' + hxEsc(r.venue) : ''}${r.year ? ', ' + hxEsc(r.year) : ''}${r.doi ? ` · DOI ${hxEsc(r.doi)}` : ''}</td>
        <td>${r.used ? '已引用' : '<span class="hx-muted">未引用</span>'}<div><span class="px-flag ${r.verified ? '' : 'warn'}">${hxEsc(PX_SRC[r.source] || '手动')}${r.verified ? '' : ' · 待核实'}</span></div></td>
        <td><div class="hx-ops">${r.verified ? '' : `<button class="${HX_BTN}" data-px="ref-verify" data-id="${r.id}" title="确认条目真实存在、信息无误且与本文相关">核实</button>`}${r.used ? '' : `<button class="${HX_GHOST}" data-px="ref-del" data-id="${r.id}">删除</button>`}</div></td></tr>`).join('') || '<tr><td colspan="4" class="hx-muted">还没有文献</td></tr>'}</tbody></table></div>
      ${search}<form class="px-search-q" data-px-form="search"><input name="query" maxlength="200" placeholder="英文检索词，留空由 AI 根据论文目标生成" aria-label="检索词"><button class="${HX_GHOST}">检索 Crossref / arXiv</button></form>
      <form class="px-refform" data-px-form="refs"><div class="hx-row"><label class="hx-lb">题目<input name="title" maxlength="500"></label><label class="hx-lb">作者<input name="authors" placeholder="Zhang, San and Li, Si"></label></div>
        <div class="hx-row"><label class="hx-lb">年份<input name="year" maxlength="10"></label><label class="hx-lb">期刊/会议<input name="venue"></label><label class="hx-lb">DOI<input name="doi"></label><label class="hx-lb">key（可选）<input name="key" maxlength="60" placeholder="自动生成"></label></div>
        <label class="hx-lb">摘要（可选，供引用核验参考）<textarea name="abstract" rows="2" placeholder="可选：粘贴论文摘要"></textarea></label>
        <label class="hx-lb">或粘贴 BibTeX（可多条）<textarea name="bibtex" rows="3" placeholder="@article{key, title={...}, author={...}, year={2024}}"></textarea></label>
        <div class="hx-actions"><button class="${HX_GHOST}">加入文献库</button></div></form></details>`;
  }

  root?.addEventListener('change', e => {
    if (e.target.matches('[data-px-paper]')) { S.pid = +e.target.value; localStorage.setItem('tm_px_paper', S.pid); load(true); }
  });
  root?.addEventListener('toggle', e => { if (e.target.classList?.contains('px-refs')) S.refsOpen = e.target.open;
    if (e.target.classList?.contains('px-work')) { S.workOpen = e.target.open; localStorage.setItem('tm_px_work', S.workOpen ? '1' : ''); } }, true);
  root?.addEventListener('submit', async e => {
    const f = e.target.closest('[data-px-form]'); if (!f) return; e.preventDefault();
    const fd = Object.fromEntries(new FormData(f));
    try {
      await busy(f.querySelector('button'), async () => {
        if (f.dataset.pxForm === 'add') {
          await io.post(`/api/papers/${S.pid}/sections`, {title: fd.title, mode: fd.mode, owner: fd.owner ? +fd.owner : null});
          io.toast(fd.mode === 'ai' ? '已添加章节，并派发 AI 起草任务' : '已添加章节', 'ok');
        }
        if (f.dataset.pxForm === 'search') { await runSearch({query: fd.query}); }
        if (f.dataset.pxForm === 'search-add') { const items = [...f.querySelectorAll('[name=i]:checked')].map(x => +x.value); const r = await io.post(`/api/papers/search/${f.dataset.id}/add`, {items}); io.toast(`已加入 ${r.added.length} 条文献`, 'ok'); S.refsOpen = true; }
        if (f.dataset.pxForm === 'refs') { const r = await io.post(`/api/papers/${S.pid}/refs`, fd.bibtex?.trim() ? {bibtex: fd.bibtex} : fd); io.toast(`已加入 ${r.added.length} 条文献` + (r.skipped.length ? `，跳过 ${r.skipped.length} 条` : ''), 'ok'); S.refsOpen = true; }
      });
      await load(true);
    } catch (err) { io.toast(err.message, 'bad'); }
  });
  root?.addEventListener('click', async e => {
    const b = e.target.closest('[data-px]'); if (!b) return;
    const act = b.dataset.px, id = +b.dataset.id;
    try {
      if (act === 'open') await openEditor(id);
      if (act === 'section') await sectionSettings(id);
      if (act === 'review') await reviewSection(id);
      if (act === 'new') paperForm(null);
      if (act === 'settings') paperForm(S.data.paper);
      if (act === 'manuscript' && S.data.sections.length) await busy(b, () => openEditor(S.data.sections[0].id));
      if (act === 'block-package') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/package/block/${id}`, {}); await io.download(r.asset); });
      if (act === 'draft-package') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/package/generate`, {}); await io.download(r.asset); });
      if (act === 'package') await busy(b, () => packageView(S.pid));
      if (act === 'download') downloadDialog();
      if (act === 'gates') await busy(b, () => hxOpenGates(io, modal, {paper: S.pid, members: S.data.members, refresh: () => load(true)}));
      if (act === 'plan') plan();
      if (act === 'show-proposal') revealProposal();
      if (act === 'rebalance') await busy(b, rebalance);
      if (act === 'apply') await busy(b, applyProposal);
      if (act === 'discard') { if (confirm('放弃这份提案？章节与任务不会改动。')) { await io.post(`/api/papers/${S.pid}/proposal`, {discard: true}); await load(true); } }
      if (act === 'check') await busy(b, async () => {
        const current = S.data.paper;
        const r = await io.post(`/api/papers/${S.pid}/check`, {});
        if (S.data.paper === current) { current.review = {state: 'running', job_id: r.job_id}; render(); }
      });
      if (act === 'statement') await showStatement();
      if (act === 'simreport') { const x = await io.get(`/api/papers/${S.pid}/similarity`);
        modal('全文查重报告', `<p class="hx-muted">${hxEsc(x.note)}</p><div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>章节</th><th>相似覆盖</th><th>需处理</th><th>主要相似来源</th></tr></thead><tbody>${x.sections.map(c => `<tr><td>${hxEsc(c.title)}</td><td>${c.overall}%</td><td>${c.blocking ? `<span class="px-flag bad">${c.blocking}</span>` : '—'}</td><td class="hx-muted">${c.top.map(i => `${hxEsc(i.source)} ${Math.round(i.ratio * 100)}%`).join('；') || '—'}</td></tr>`).join('') || '<tr><td colspan="4" class="hx-muted">还没有正文</td></tr>'}</tbody></table></div>`); }
      if (act === 'presubmit') { const lim = prompt('官方查重的总文字复制比上限（%）', '15'); if (lim) { const x = await io.post(`/api/papers/${S.pid}/presubmit`, {limit: +lim}); io.toast(x.created ? `已生成 ${x.created} 项投稿前人工任务` : '投稿前检查任务已存在', 'ok'); await load(true); } }
      if (act === 'export') await busy(b, () => exportPaper(b.dataset.fmt));
      if (act === 'export-save') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/export`, {fmt: 'md', save: true}); io.toast(`已保存到资料库“论文”目录：${r.name}`, 'ok'); });
      if (act === 'ref-verify') { await io.post(`/api/papers/refs/${id}/verify`, {}); S.refsOpen = true; await load(true); }
      if (act === 'ref-verify-all') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/refs/verify-all`, {}); io.toast(`已一键核实 ${r.verified} 条文献`, 'ok'); S.refsOpen = true; await load(true); });
      if (act === 'work-add') workForm();
      if (act === 'schedule') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/schedule`, {}); await load(true); io.toast(r.schedule.feasible ? '已更新排期' : '已更新排期，部分工作仍需调整', r.schedule.feasible ? 'ok' : 'bad'); });
      if (act === 'search') { S.refsOpen = true; render(); root.querySelector('.px-search-q input')?.focus(); root.querySelector('.px-refs')?.scrollIntoView({block: 'start'}); }
      if (act === 'out') await previewOutput(b.dataset.path);
      if (act === 'import-bib') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/import-refs`, {path: b.dataset.path}); io.toast(`导入 ${r.added.length}/${r.total} 条，标为待核实，核实后才能引用`, 'ok'); S.refsOpen = true; await load(true); });
      if (act === 'unlink') { if (confirm('解除这项工作与论文的关联？任务本身保留在任务清单或人员协同中。')) { await io.post(`/api/papers/links/${id}/delete`, {}); await load(true); } }
      if (act === 'ref-del') { if (confirm('删除这条文献？')) { await io.post(`/api/papers/refs/${id}/delete`, {}); S.refsOpen = true; await load(true); } }
    } catch (err) { io.toast(err.message, 'bad'); }
    b.closest('details.px-menu')?.removeAttribute('open');
  });

  /* ---------- 下载稿件：一个入口，下一步选格式 ---------- */
  function downloadDialog() {
    const p = S.data?.paper; if (!p) return;
    const opts = [['md', 'Markdown 正文（.md）', '全部章节合成一份，适合继续编辑或转换。'],
      ['tex', 'LaTeX 正文（.tex）', '按论文模板生成，配合 BibTeX 编译。'],
      ['bib', '参考文献（.bib）', '仅导出文献库中已收录的条目。'],
      ['draft', '初稿包（.zip）', '正文、图表与参考文献打包，适合内部传阅或交导师审阅。'],
      ['library', '保存到资料库', '把 Markdown 正文存入资料库“论文”目录，团队成员可在资料库下载。']];
    const dlg = modal('下载稿件', `<form class="hx-form px-download"><p class="hx-muted">当前论文：<b>${hxEsc(p.title)}</b>。下载的是各章节当前正文，不需要先冻结。</p>
      <fieldset class="px-formats"><legend>选择格式</legend>${opts.map(([k, label, hint], i) => `<label class="px-format"><input type="radio" name="fmt" value="${k}" ${i ? '' : 'checked'}><span><b>${label}</b><small>${hint}</small></span></label>`).join('')}</fieldset>
      <div class="hx-actions"><button type="submit" class="${HX_BTN}">下载</button><button type="button" class="${HX_GHOST}" data-dl-package>正式提交或复现？打开科研交付</button></div>
      <p class="hx-bad" role="alert" data-err></p></form>`, false);
    const form = dlg.querySelector('form'), err = form.querySelector('[data-err]');
    form.querySelector('[data-dl-package]').onclick = () => packageView(S.pid).catch(e => { err.textContent = e.message; });
    form.onsubmit = e => {
      e.preventDefault();
      const fmt = form.elements.fmt.value, pid = S.pid;
      return busy(e.submitter, async () => {
        err.textContent = '';
        try {
          if (fmt === 'draft') { const r = await io.post(`/api/papers/${pid}/package/generate`, {}); await io.download(r.asset); }
          else if (fmt === 'library') { const r = await io.post(`/api/papers/${pid}/export`, {fmt: 'md', save: true}); io.toast(`已保存到资料库“论文”目录：${r.name}`, 'ok'); }
          else await exportPaper(fmt);
          if (dlg.open) dlg.close();
        } catch (x) { err.textContent = (x.message || '下载失败') + '。可以换一种格式重试。'; }
      });
    };
  }

  /* ---------- 论文、规划与提案 ---------- */
  async function packageView(pid) {
    const path = `/api/papers/${pid}/package`;
    const data = await io.get(path);
    if (!S.alive || S.pid !== pid) return;
    const {settings, writable} = data;
    const milestone = {topic: settings.topic_due, checkpoint: settings.checkpoint_due};
    const materials = data.items.filter(i => !i.checkpoint);
    const itemView = i => {
      const latest = i.versions[0];
      const versions = i.versions.map(v => `<li><b>v${v.version}</b> ${v.asset_id ?
        `<button type="button" class="hx-link" data-pkg-download="${v.asset_id}" data-name="${hxEsc(v.name)}">${hxEsc(v.name)}</button>` :
        `<a href="${hxEsc(v.url)}" target="_blank" rel="noopener noreferrer">代码仓库链接</a>`}
        <span class="hx-muted">${hxEsc(v.member_name)} · ${hxTime(v.created)}${v.sha ? ' · SHA-256 ' + hxEsc(v.sha.slice(0, 12)) : ''}</span>
        ${v.note ? `<p class="hx-muted">${hxEsc(v.note)}</p>` : ''}</li>`).join('');
      return `<article class="hx-task px-package-item"><div class="hx-line"><b>${hxEsc(i.label)}</b><span class="hx-state">${latest ? `已提交 · v${latest.version}` : '待提交'}</span></div>
        ${milestone[i.key] ? `<span class="hx-muted">截止 ${hxTime(milestone[i.key])}${latest && latest.created > milestone[i.key] ? ' · 晚于截止' : ''}</span>` : ''}
        ${versions ? `<details><summary>提交记录（${i.versions.length}）</summary><ul>${versions}</ul></details>` : ''}
        ${writable ? `<button type="button" class="${HX_GHOST}" data-pkg-item="${i.key}">${latest ? '提交新版本' : '提交'}</button>` : ''}</article>`;
    };
    const snap = data.snapshot;
    const ready = data.readiness;
    const rs = data.repro_status || {};
    const stagePill = (okFlag, label) => `<span class="hx-state ${okFlag ? 'px-st-done' : ''}">${okFlag ? '✓ ' : '○ '}${label}</span>`;
    const reproHtml = `<div class="px-sched" data-repro-stages><b>复现验收阶段（${hxEsc(rs.stage_label || '待冻结材料')}）</b>：${stagePill(rs.materials_frozen, '材料已冻结')} ${stagePill(rs.experiment_runnable, '实验可运行')} ${stagePill(rs.internal_repro_passed, '组内复跑通过')}${rs.external_verifications?.length ? ` · <span class="hx-muted">外部验证 ${rs.external_verifications.length} 条</span>` : ''}${rs.stale_snapshot ? '<p class="hx-bad">章节已在冻结后修订，旧快照已过期；请完成重新审核后重新冻结新版本。</p>' : ''}</div>`;
    const readyHtml = !data.frozen && ready && !ready.ready
      ? `<div class="px-warn"><b>正式冻结前需补齐：</b><ul>${(ready.problems || []).map(p => `<li>${hxEsc(p)}</li>`).join('')}</ul>${ready.next_step ? `<p class="hx-muted">下一步：${hxEsc(ready.next_step)}</p>` : ''}</div>`
      : '';
    const snapHtml = snap ? `<p class="px-lockok">已生成正式快照 v${snap.version} · SHA-256 ${hxEsc((snap.digest || '').slice(0, 12))}</p>` : '';
    const paperTitle = (S.list?.papers || []).find(x => x.id === pid)?.title || S.data?.paper?.title || '';
    const reproHtml2 = io.repro ? `<div class="px-sched" data-repro-bundle><b>复现包</b>：${snap ? `对应正式快照 v${snap.version}` : '尚未冻结，按当前已验收的代码与资料生成'} · 含脚本、资料、Dockerfile 与 SHA-256 清单
        <button type="button" class="${HX_GHOST}" data-pkg-repro>下载复现包</button></div>` : '';
    const dlg = modal('科研交付', `<div class="hx-form px-package">
      <p><b>${hxEsc(paperTitle)}</b></p>
      <p class="hx-muted">已提交 ${materials.filter(i => i.versions.length).length} / ${materials.length} 项${data.frozen ? ' · 已冻结' : settings.freeze_at ? ' · 冻结时间 ' + hxTime(settings.freeze_at) : ''}${!writable && !data.frozen ? ' · 只读' : ''}</p>
      ${reproHtml}${snapHtml}${reproHtml2}${readyHtml}
      <h3>九项交付物</h3><div class="px-package-grid">${materials.map(itemView).join('')}</div>
      <h3>过程节点</h3><div class="px-package-grid">${data.items.filter(i => i.checkpoint).map(itemView).join('')}</div>
      ${data.can_manage && writable ? `<details><summary>设置截止时间与冻结</summary><form class="hx-form" data-pkg-settings>
        <div class="hx-row"><label class="hx-lb">选题备案截止<input name="topic_due" type="datetime-local" value="${pxLocal(settings.topic_due)}"></label>
        <label class="hx-lb">过程检查点截止<input name="checkpoint_due" type="datetime-local" value="${pxLocal(settings.checkpoint_due)}"></label>
        <label class="hx-lb">交付包冻结时间<input name="freeze_at" type="datetime-local" value="${pxLocal(settings.freeze_at)}"></label></div>
        <div class="hx-actions"><button class="${HX_BTN}" type="submit">保存时间</button><button class="${HX_GHOST}" type="button" data-pkg-freeze>立即冻结</button></div>
      </form></details>` : ''}<p class="hx-bad" data-err role="alert"></p></div>`);
    const report = e => {
      const error = dlg.querySelector('[data-err]');
      if (!error) return;
      const next = e.data?.next_step ? ` 下一步：${e.data.next_step}` : '';
      error.textContent = (e.message || '操作失败') + next;
    };
    for (const b of dlg.querySelectorAll('[data-pkg-download]')) b.onclick = () => busy(b,
      () => io.download({id: +b.dataset.pkgDownload, name: b.dataset.name})).catch(report);
    const reproBtn = dlg.querySelector('[data-pkg-repro]');
    if (reproBtn) reproBtn.onclick = () => busy(reproBtn, () => io.repro(pid)).catch(report);
    for (const b of dlg.querySelectorAll('[data-pkg-item]')) b.onclick = () => packageForm(pid, data.items.find(i => i.key === b.dataset.pkgItem));
    const form = dlg.querySelector('[data-pkg-settings]');
    if (!form) return;
    const save = (b, changes) => busy(b, async () => { await io.post(path + '/settings', changes); if (dlg.open) await packageView(pid); }).catch(report);
    form.onsubmit = e => {
      e.preventDefault();
      return save(e.submitter, Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, pxTs(v)])));
    };
    form.querySelector('[data-pkg-freeze]').onclick = e => {
      if (confirm('冻结后交付包将变为只读。确认冻结？')) return save(e.currentTarget, {freeze: true});
    };
  }

  function packageForm(pid, item) {
    const dlg = modal(item.label, `<form class="hx-form"><label class="hx-lb">附件（${item.extensions.join('、')}）<input type="file" name="file" accept="${item.extensions.join(',')}" ${item.link ? '' : 'required'}></label>
      ${item.link ? '<label class="hx-lb">或填写代码仓库链接<input name="url" type="url" maxlength="1000"></label>' : ''}
      <label class="hx-lb">版本说明<textarea name="note" maxlength="1000" rows="2"></textarea></label>
      <div class="hx-actions"><button type="button" class="${HX_GHOST}" data-pkg-back>返回交付包</button><button type="submit" class="${HX_BTN}">提交</button></div>
      <p class="hx-bad" data-err role="alert"></p></form>`, false);
    const form = dlg.querySelector('form'), f = form.elements, error = form.querySelector('[data-err]');
    let asset = null;
    f.file.onchange = () => { asset = null; };
    form.querySelector('[data-pkg-back]').onclick = () => packageView(pid).catch(e => { error.textContent = e.message; });
    form.onsubmit = e => {
      e.preventDefault();
      return busy(e.submitter, async () => {
        const file = f.file.files[0], url = f.url?.value.trim() || '';
        try {
          if (Boolean(file) === Boolean(url)) throw Error('请提供一个附件或代码仓库链接');
          if (file && !item.extensions.some(ext => file.name.toLowerCase().endsWith(ext))) throw Error('附件格式不符合此交付项');
          if (file && !asset) [asset] = await io.upload([file], {scope: 'project', folder: `科研交付包/#${pid}`, note: item.label});
          if (!dlg.open || !form.isConnected || S.pid !== pid) return;
          const r = await io.post(`/api/papers/${pid}/package`, {item: item.key, asset_id: asset?.id, url, note: f.note.value});
          io.toast(`已提交 ${item.label} v${r.version}`, 'ok');
          if (dlg.open && form.isConnected) await packageView(pid);
        } catch (e) { error.textContent = e.message; }
      });
    };
  }

  function paperForm(p) {
    const pol = p?.ai_policy || {draft: true, polish: true, review: true};
    const dlg = modal(p ? '论文设置与 AI 权限' : '新建论文', `<form class="hx-form">
      <label class="hx-lb">题目<input name="title" required maxlength="200" value="${hxEsc(p?.title || '')}"></label>
      <div class="hx-row"><label class="hx-lb">类型<select name="kind">${Object.entries(PX_KINDS).map(([k, v]) => `<option value="${k}" ${k === (p?.kind || 'paper') ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
        <label class="hx-lb">语言<select name="lang"><option value="zh">中文</option><option value="en" ${p?.lang === 'en' ? 'selected' : ''}>英文</option></select></label>
        <label class="hx-lb">引用格式<select name="cite_style"><option value="numeric">顺序编码 [1]</option><option value="author-year" ${p?.cite_style === 'author-year' ? 'selected' : ''}>著者-出版年</option></select></label></div>
      <div class="hx-row"><label class="hx-lb">投稿目标<input name="venue" maxlength="200" value="${hxEsc(p?.venue || '')}" placeholder="期刊、会议或基金项目"></label><label class="hx-lb">截止时间<input name="deadline" type="datetime-local" value="${pxLocal(p?.deadline_ts)}"></label></div>
      <label class="hx-lb">作者署名<input name="authors" maxlength="500" value="${hxEsc(p?.authors || '')}"></label>
      <label class="hx-lb">研究目标与要求<textarea name="goal" rows="4" maxlength="6000" placeholder="研究问题、已有数据与实验、投稿要求。AI 规划与起草会参考这里">${hxEsc(p?.goal || '')}</textarea></label>
      <fieldset class="px-policy"><legend>允许 AI 参与的方式（各章负责人只能在此范围内选择）</legend>
        <label class="hx-inline"><input type="checkbox" name="draft" ${pol.draft ? 'checked' : ''}> AI 起草初稿（负责人核改后才能提交）</label>
        <label class="hx-inline"><input type="checkbox" name="polish" ${pol.polish ? 'checked' : ''}> AI 润色语言</label>
        <label class="hx-inline"><input type="checkbox" name="review" ${pol.review ? 'checked' : ''}> AI 审读意见与统稿检查</label></fieldset>
      ${p ? `<label class="hx-inline"><input type="checkbox" name="archived" ${p.status === 'archived' ? 'checked' : ''}> 归档这篇论文</label>` : `<label class="hx-lb">章节模板<select name="template"><option value="draft">简洁初稿</option><option value="full">完整章节</option><option value="">空白</option></select></label>`}
      <div class="hx-actions"><button class="${HX_BTN}">${p ? '保存' : '创建'}</button></div><p class="hx-bad" data-err></p></form>`, false);
    dlg.querySelector('form').onsubmit = async e => {
      e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)), err = dlg.querySelector('[data-err]');
      const body = {title: f.title, kind: f.kind, lang: f.lang, cite_style: f.cite_style, venue: f.venue, authors: f.authors, goal: f.goal, deadline_ts: pxTs(f.deadline),
        ai_policy: {draft: !!f.draft, polish: !!f.polish, review: !!f.review}};
      if (p) body.status = f.archived ? 'archived' : 'active'; else body.template = f.template || false;
      await busy(e.target.querySelector('button'), async () => {
        try { const r = await io.post(p ? '/api/papers/' + p.id : '/api/papers', body); if (!p) { S.pid = r.paper_id; localStorage.setItem('tm_px_paper', S.pid); } dialog.close(); io.toast(p ? '已保存' : '已创建论文', 'ok'); await load(true); }
        catch (x) { err.textContent = x.message; }
      });
    };
  }
  function revealProposal() {
    const box = root.querySelector('.px-proposal');
    if (!box) return false;
    box.focus({preventScroll: true});
    box.scrollIntoView({block: 'start'});
    return true;
  }

  function planForm() {
    const paper = S.data.paper;
    const pid = paper.id;
    const dlg = modal('规划论文与实验', `<form class="hx-form">
      <label class="hx-lb">本次目标<textarea name="goal" rows="4" maxlength="4000" placeholder="例如：用资料库里的数据和两篇公开来源，写一份简短的中文初稿；缺的数据注明，不做额外实验。"></textarea></label>
      <details><summary>规划选项</summary><label class="hx-lb">操作<select name="mode"><option value="draft">自动推进初稿</option><option value="preview">先确认初稿方案</option><option value="adjust">调整章节负责人</option><option value="extended">完整研究规划</option></select></label></details>
      <div class="hx-actions"><button type="submit" class="${HX_BTN}">交给 AI</button></div>${jobPanel('data-px-run')}<p class="hx-muted" data-st role="status"></p></form>`, false);
    const form = dlg.querySelector('form');
    const status = form.querySelector('[data-st]');
    const current = () => S.pid === pid && dlg.open && form.isConnected;
    const present = async result => {
      await load(true);
      if (!current()) return;
      if (result?.applied) {
        if (result.problems?.length) {
          status.className = 'hx-bad';
          status.textContent = result.problems.join('；');
        } else {
          dlg.close();
          io.toast('已安排起草，可在论文工作区查看进度', 'ok');
        }
        return;
      }
      if (!S.data?.paper?.proposal) { status.textContent = result?.error || '没有需要调整的事项。'; return; }
      dlg.close();
      requestAnimationFrame(revealProposal);
      io.toast('提案已生成，可以逐项确认', 'ok');
    };
    const follow = async id => {
      const j = await watchPaperJob(id, form.querySelector('[data-px-run]'));
      if (j?.state === 'done' && current()) await present(j.result);
    };
    const generate = form.querySelector('[type=submit]');
    form.onsubmit = e => {
      e.preventDefault();
      return busy(generate, async () => {
        status.textContent = '';
        try {
          const fd = new FormData(form);
          const mode = fd.get('mode');
          const r = await io.post(`/api/papers/${pid}/${mode === 'adjust' ? 'rebalance' : 'plan'}`, {goal: fd.get('goal'), mode, autostart: mode === 'draft'});
          if (!current()) return;
          if (r.proposal_ready || !r.job_id) await present(r.result);
          else await follow(r.job_id);
        } catch (err) { status.className = 'hx-bad'; status.textContent = err.message; }
      });
    };
    dlg.addEventListener('close', () => { if (S.pid === pid) load(true); }, {once: true});
    if (paper.plan_state === 'running') busy(generate, () => follow(paper.plan_job)).catch(err => io.toast(err.message, 'bad'));
  }
  async function rebalance() {
    const r = await io.post(`/api/papers/${S.pid}/triage`, {});
    const waiting = (r.waiting || []).map(x => `#${x.task} ${x.reason}`).slice(0, 3).join('；');
    const moved = (r.moves || []).length, released = (r.released || []).length;
    const parts = [];
    if (moved) parts.push(`已改派 ${moved} 项`);
    if (released) parts.push(`解除 ${released} 项失效排期`);
    io.toast(parts.length ? parts.join('，') : '没有可重配的任务', 'ok');
    if (waiting) modal('仍需处理的卡点', `<p class="hx-muted">${hxEsc(waiting)}</p>`);
    await load(true);
  }
  async function applyProposal() {
    const box = root.querySelector('.px-proposal'), pr = S.data.paper.proposal;
    const val = (tr, n) => tr.querySelector(`[name="${n}"]`);
    const sections = [...box.querySelectorAll('tr[data-i]')].map(tr => ({include: val(tr, 'inc').checked, mode: val(tr, 'mode').value, owner: +val(tr, 'owner').value, reviewer: +val(tr, 'reviewer').value}));
    const human_tasks = [...box.querySelectorAll('tr[data-h]')].map(tr => ({include: val(tr, 'inc').checked, assignee: val(tr, 'assignee').value ? +val(tr, 'assignee').value : null}));
    const moves = [...box.querySelectorAll('tr[data-m]')].map(tr => ({include: val(tr, 'inc').checked, owner: +val(tr, 'owner').value}));
    const work = [...box.querySelectorAll('tr[data-w]')].map(tr => ({include: val(tr, 'inc').checked, executor: val(tr, 'executor').value, assignee: +val(tr, 'assignee').value}));
    const toAgent = work.map((w, i) => w.include && w.executor === 'agent' && pr.work[i].executor === 'human' ? pr.work[i].title : null).filter(Boolean);
    if (toAgent.length && !confirm(`以下工作原本判定需要由人完成，确认改为 Agent 执行？\n${toAgent.join('\n')}\nAgent 只能处理代码、公开或已提供的数据；不能代替实地采集、受试者、审批和研究判断。`)) return;
    work.forEach((w, i) => { if (w.include && w.executor === 'agent' && pr.work[i].executor === 'human') w.confirm_agent = true; });
    const r = await io.post(`/api/papers/${S.pid}/proposal`, {created: pr.created, sections, human_tasks, moves, work});
    io.toast(`已采用：${r.sections.length} 个章节，${(r.work || []).length} 个工作项，${r.human_tasks.length} 项人员任务，改派 ${r.moves.length} 章` + (r.problems.length ? `；${r.problems.length} 项未采用` : ''), r.problems.length ? 'bad' : 'ok');
    if (r.problems.length) alert(r.problems.join('\n'));
    await load(true);
  }
  async function showStatement() {
    const r = await io.get(`/api/papers/${S.pid}/statement`);
    const dlg = modal('AI 使用声明', `<p class="hx-muted">根据每章的写作方式和实际采纳记录生成，可直接放入论文或投稿系统。导出时默认附在文末。</p>
      <pre class="hx-pre" data-text>${hxEsc(r.text)}</pre><div class="hx-actions"><button class="${HX_GHOST}" data-copy>复制</button></div>
      <div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>章节</th><th>写作方式</th><th>负责人</th><th>AI 参与</th><th>与 AI 草稿相似度</th><th>状态</th></tr></thead><tbody>
      ${r.rows.map(x => `<tr><td>${hxEsc(x.section)}${x.core ? '<span class="px-core">核心</span>' : ''}</td><td>${hxEsc(x.mode)}</td><td>${hxEsc(x.owner)}</td><td>${hxEsc([...x.ai_used, x.ai_review ? `审读 ${x.ai_review} 次` : ''].filter(Boolean).join('、') || '无')}</td><td>${x.draft_similarity == null ? '—' : x.draft_similarity + '%'}</td><td>${hxEsc(x.status)}</td></tr>`).join('')}</tbody></table></div>`);
    dlg.querySelector('[data-copy]').onclick = () => navigator.clipboard?.writeText(r.text).then(() => io.toast('已复制', 'ok'), () => io.toast('复制失败，请手动选择文本', 'bad'));
  }
  async function exportPaper(fmt) {
    if (io.saveText) { const r = await io.get(`/api/papers/${S.pid}/export?fmt=${fmt}`); io.saveText(r.name, r.text); return; }
    const r = await io.post(`/api/papers/${S.pid}/export`, {fmt, save: true}); await io.download(r.asset);
  }

  async function runSearch(body) {
    io.toast('正在检索 Crossref 与 arXiv…', 'ok');
    const r = await io.post(`/api/papers/${S.pid}/search`, body);
    const j = await io.waitJob(r.job_id); S.refsOpen = true; await load(true);
    if (j.state === 'failed') io.toast(j.result?.error || '检索失败', 'bad');
  }
  async function previewOutput(path, insert) {
    const r = await io.get(`/api/papers/${S.pid}/output?path=${encodeURIComponent(path)}`);
    const box = modal(path.split('/').pop(), `<p class="hx-muted">${hxEsc(path)} · 第 ${r.rev} 版</p>${r.image ? `<img class="hx-preview" src="${r.image}" alt="${hxEsc(path)}">` : `<pre class="hx-pre">${hxEsc(r.text)}</pre>${r.truncated ? '<p class="hx-muted">只显示前 60000 字节</p>' : ''}`}
      ${insert ? `<div class="hx-actions"><button class="${HX_BTN}" data-ins>插入到正文光标处</button><button class="${HX_GHOST}" data-back>返回</button></div>` : ''}`);
    if (insert) { box.querySelector('[data-ins]').onclick = insert; box.querySelector('[data-back]').onclick = insert.back; }
  }
  function workForm() {
    const d = S.data, W = S.work;
    const dlg = modal('添加工作项', `<form class="hx-form"><p class="hx-muted">Agent 执行的工作进入任务清单，由负责成员的本地 Agent 在独立目录 paper/p${S.pid}/… 中完成，产出推送到共享代码；人完成的工作进入人员协同，按验收标准审核。</p>
      <div class="hx-row"><label class="hx-lb">类型<select name="type">${Object.entries(PX_WTYPE).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
        <label class="hx-lb">执行<select name="executor"><option value="agent">Agent 执行</option><option value="human">人完成</option></select></label>
        <label class="hx-lb">负责成员<select name="assignee">${memberOpts(null, '按技能自动分配')}</select></label><label class="hx-lb">预计工时（小时）<input name="est_hours" type="number" min="0.25" max="80" step="0.25" value="2"></label></div>
      <label class="hx-lb">标题<input name="title" required maxlength="120" placeholder="例如：在 PEMS04 上运行消融实验（去掉自适应邻接矩阵）"></label>
      <label class="hx-lb">说明<textarea name="detail" rows="4" maxlength="3500" placeholder="数据集、对比方法、指标、运行命令、期望输出文件"></textarea></label>
      <label class="hx-lb" data-for="agent">验收方法<input name="accept" maxlength="600" placeholder="留空则要求 README 写明命令并生成 results.json"></label>
      <label class="hx-lb" data-for="human" hidden>验收标准（每行一条）<textarea name="criteria" rows="3"></textarea></label>
      ${d.sections.length ? `<details class="hx-pick" open><summary>支撑的章节（结果会出现在这些章节的“结果”页）</summary>${d.sections.map(s => `<label><input type="checkbox" name="sec" value="${s.id}"> ${hxEsc(s.title)}</label>`).join('')}</details>` : ''}
      ${W?.items.length ? `<details class="hx-pick"><summary>前置工作（完成后才开始）</summary>${W.items.filter(l => !l.missing).map(l => `<label><input type="checkbox" name="dep" value="L${l.id}"> ${hxEsc(l.title.replace(/^\[论文[^\]]*\] /, ''))} <small class="hx-muted">${l.executor === 'agent' ? 'Agent' : '人'}</small></label>`).join('')}</details>` : ''}
      <label class="hx-inline px-confirm" hidden><input type="checkbox" name="confirm_agent"> <span data-hint></span></label>
      <div class="hx-actions"><button class="${HX_BTN}">添加</button></div><p class="hx-bad" data-err></p></form>`, false);
    const f = dlg.querySelector('form');
    const sync = () => { const human = f.type.value === 'human' || f.executor.value === 'human'; if (f.type.value === 'human') f.executor.value = 'human';
      f.querySelector('[data-for=agent]').hidden = human; f.querySelector('[data-for=human]').hidden = !human; };
    f.addEventListener('change', sync); sync();
    f.onsubmit = async e => {
      e.preventDefault(); const fd = new FormData(f), err = dlg.querySelector('[data-err]');
      const body = {type: fd.get('type'), executor: fd.get('executor'), assignee: fd.get('assignee') ? +fd.get('assignee') : null, est_hours: +fd.get('est_hours') || 2,
        title: fd.get('title'), detail: fd.get('detail'), accept: fd.get('accept'), criteria: fd.get('criteria'), sections: fd.getAll('sec').map(Number), dep_links: fd.getAll('dep'),
        confirm_agent: !!fd.get('confirm_agent')};
      await busy(f.querySelector('button'), async () => {
        try { await io.post(`/api/papers/${S.pid}/work`, body); dialog.close(); io.toast('已添加工作项', 'ok'); await load(true); }
        catch (x) { if (x.data?.human_hint) { const c = f.querySelector('.px-confirm'); c.hidden = false; c.querySelector('[data-hint]').textContent = x.data.human_hint + '。如果只是处理已有数据、Agent 可以完成，请勾选确认后再添加；否则请把执行改为“人完成”。'; } err.textContent = x.message; }
      });
    };
  }

  /* ---------- 章节设置与审核 ---------- */
  async function sectionSettings(sid) {
    const d = S.data, s = d.sections.find(x => x.id === sid), manage = d.can_manage, pol = d.paper.ai_policy;
    let assets = [];
    try { assets = (await io.get('/api/assets')).assets.filter(a => a.previewable && !/\.(png|jpe?g|gif|webp)$/i.test(a.name)); } catch (e) { /* 资料库不可用时只隐藏资料选择 */ }
    const dlg = modal('章节设置', `<form class="hx-form">
      <label class="hx-lb">标题<input name="title" required maxlength="200" value="${hxEsc(s.title)}"></label>
      <label class="hx-lb">写作要点<textarea name="brief" rows="3" maxlength="4000" placeholder="本章回答什么问题、需要哪些数据与文献">${hxEsc(s.brief)}</textarea></label>
      <fieldset class="px-modes"><legend>写作方式（由负责人决定）</legend>${Object.entries(PX_MODE).map(([k, v]) => {
        const off = (k === 'ai' && !pol.draft) || (k === 'assist' && !pol.polish && !pol.review);
        return `<label class="px-modeopt ${off ? 'off' : ''}"><input type="radio" name="mode" value="${k}" ${s.mode === k ? 'checked' : ''} ${off ? 'disabled' : ''}><span><b>${v}</b><small>${PX_MODE_HINT[k]}${off ? '（论文 AI 设置未允许）' : ''}</small></span></label>`;
      }).join('')}</fieldset>
      ${manage ? `<label class="hx-inline"><input type="checkbox" name="core" ${s.core ? 'checked' : ''}> 核心科研内容（研究问题、方法、数据与结果、结论），提醒负责人与审核人重点核对</label>
        <div class="hx-row"><label class="hx-lb">负责人<select name="owner">${memberOpts(s.owner)}</select></label><label class="hx-lb">审核人<select name="reviewer">${memberOpts(s.reviewer)}</select></label></div>` : ''}
      <div class="hx-row"><label class="hx-lb">目标字数<input name="target_words" type="number" min="0" max="50000" value="${s.target_words || ''}"></label>${manage ? `<label class="hx-lb">截止<input name="due" type="datetime-local" value="${pxLocal(s.due_ts)}"></label><label class="hx-lb">排序<input name="ord" type="number" step="any" value="${s.ord}"></label>` : ''}</div>
      ${manage && d.sections.length > 1 ? `<details class="hx-pick"><summary>依赖章节（AI 起草时作为上下文，${s.deps.length} 个）</summary>${d.sections.filter(x => x.id !== sid).map(x => `<label><input type="checkbox" name="dep" value="${x.id}" ${s.deps.includes(x.id) ? 'checked' : ''}> ${hxEsc(x.title)}</label>`).join('')}</details>` : ''}
      ${assets.length ? `<details class="hx-pick"><summary>参考资料（资料库中的文本文件，AI 起草与审读时读取摘录，已选 ${s.materials.length} 个）</summary>${assets.map(a => `<label><input type="checkbox" name="mat" value="${a.id}" ${s.materials.includes(a.id) ? 'checked' : ''}> ${hxEsc(a.name)} <small class="hx-muted">${hxEsc(a.folder || '')}</small></label>`).join('')}</details>` : ''}
      <div class="hx-actions"><button class="${HX_BTN}">保存</button>${manage ? `<span class="hx-grow"></span><button type="button" class="${HX_GHOST}" data-del>删除章节</button>` : ''}</div><p class="hx-bad" data-err></p></form>`, false);
    const form = dlg.querySelector('form');
    form.onsubmit = async e => {
      e.preventDefault(); const fd = new FormData(form), err = dlg.querySelector('[data-err]');
      const body = {title: fd.get('title'), brief: fd.get('brief'), mode: fd.get('mode'), target_words: +fd.get('target_words') || 0,
        materials: fd.getAll('mat').map(Number)};
      if (!assets.length) delete body.materials;
      if (manage) Object.assign(body, {core: !!fd.get('core'), owner: +fd.get('owner'), reviewer: +fd.get('reviewer'), due_ts: pxTs(fd.get('due')), ord: +fd.get('ord'), deps: fd.getAll('dep').map(Number)});
      await busy(form.querySelector('button'), async () => { try { await io.post('/api/papers/sections/' + sid, body); dialog.close(); io.toast('已保存', 'ok'); await load(true); } catch (x) { err.textContent = x.message; } });
    };
    form.querySelector('[data-del]')?.addEventListener('click', async () => {
      if (!confirm(`删除章节「${s.title}」？`)) return;
      try { await io.post(`/api/papers/sections/${sid}/delete`, {confirm: true}); dialog.close(); await load(true); } catch (x) { dlg.querySelector('[data-err]').textContent = x.message; }
    });
  }
  async function reviewSection(sid) {
    const r = await io.get('/api/papers/sections/' + sid), s = r.section;
    if (!s.can_review) throw Error('该章节已处理或你已没有审核权限');
    const reviewRev = s.rev;
    const ai = r.revisions.filter(x => x.origin === 'ai' || x.origin === 'agent').length;
    const dlg = modal('审核章节：' + s.title, `<div class="hx-meta"><span>负责人 <b>${hxEsc(s.owner_name)}</b></span><span>${modeChip(s.mode)}</span><span>第 ${reviewRev} 版 · ${s.words} 字</span>${ai ? `<span class="hx-ai warn">采纳过 ${ai} 次 AI/Agent 内容，负责人已声明逐句核对</span>` : ''}</div>
      ${s.brief ? `<p class="hx-muted">写作要点：${hxEsc(s.brief.replace(/^写作要点[：:]\s*/, ''))}</p>` : ''}<div class="px-read">${renderManuscriptText(s.content)}</div>
      <form class="hx-form"><label class="hx-lb">审核意见（退回时必填）<textarea name="comment" rows="3" maxlength="2000"></textarea></label>
      <div class="hx-actions"><button class="${HX_BTN}" value="approve">通过定稿（第 ${reviewRev} 版）</button><button class="${HX_GHOST}" value="rework">退回修改</button></div><p class="hx-bad" data-err role="alert"></p><div class="px-conflict" data-rev-conflict hidden></div></form>`);
    dlg.querySelector('form').onsubmit = async e => {
      e.preventDefault(); const decision = e.submitter?.value || 'approve';
      const errBox = dlg.querySelector('[data-err]'), cfBox = dlg.querySelector('[data-rev-conflict]');
      errBox.textContent = ''; cfBox.hidden = true;
      try {
        const comment = new FormData(e.target).get('comment');
        if (window.TeamAgentWorkspace) await window.TeamAgentWorkspace.reviewSection(io.post, Number(sid), reviewRev, decision, comment);
        else await io.post(`/api/papers/sections/${sid}/review`, {decision, rev: reviewRev, comment});
        dialog.close(); io.toast(decision === 'approve' ? `已定稿（第 ${reviewRev} 版）` : `已退回（第 ${reviewRev} 版）`, 'ok'); await load(true);
      } catch (x) {
        const next = x.data?.next_step ? ` 下一步：${x.data.next_step}` : '';
        errBox.textContent = (x.message || '审核失败') + next;
        if (x.data?.conflict) {
          cfBox.hidden = false;
          cfBox.innerHTML = `<p class="hx-muted">版本冲突：你正在审阅第 ${reviewRev} 版，服务端最新为第 ${hxEsc(String(x.data.conflict.current_rev))} 版。请刷新后重新核对正文再提交审核。</p>
            <div class="hx-actions"><button type="button" class="${HX_BTN}" data-review-refresh>刷新并核对最新版本</button></div>`;
          cfBox.querySelector('[data-review-refresh]').onclick = () => reviewSection(sid).catch(err => io.toast(err.message, 'bad'));
        }
      }
    };
  }

  /* ---------- 编辑器：租约锁、版本、建议、批注与历史 ---------- */
  function _renderLatexFormula(tex) {
    const sym = {
      '\\alpha': 'α', '\\beta': 'β', '\\gamma': 'γ', '\\delta': 'δ', '\\epsilon': 'ε', '\\varepsilon': 'ε',
      '\\theta': 'θ', '\\lambda': 'λ', '\\mu': 'μ', '\\pi': 'π', '\\sigma': 'σ', '\\tau': 'τ', '\\phi': 'φ', '\\omega': 'ω',
      '\\Gamma': 'Γ', '\\Delta': 'Δ', '\\Theta': 'Θ', '\\Lambda': 'Λ', '\\Sigma': 'Σ', '\\Phi': 'Φ', '\\Omega': 'Ω',
      '\\sum': '∑', '\\prod': '∏', '\\int': '∫', '\\infty': '∞', '\\partial': '∂', '\\nabla': '∇',
      '\\le': '≤', '\\leq': '≤', '\\ge': '≥', '\\geq': '≥', '\\neq': '≠', '\\approx': '≈', '\\equiv': '≡',
      '\\pm': '±', '\\times': '×', '\\cdot': '·', '\\div': '÷', '\\in': '∈', '\\notin': '∉', '\\subset': '⊂', '\\subseteq': '⊆',
      '\\cup': '∪', '\\cap': '∩', '\\forall': '∀', '\\exists': '∃', '\\to': '→', '\\rightarrow': '→', '\\Rightarrow': '⇒',
      '\\leftrightarrow': '↔', '\\ldots': '…', '\\cdots': '⋯', '\\dots': '…', '\\top': '⊤', '\\bot': '⊥',
    };
    let s = hxEsc(tex.trim());
    for (let pass = 0; pass < 3; pass++) {
      s = s.replace(/\\(?:text|mathrm|mathbf|mathit|mathcal|mathbb|operatorname)\{([^{}]+)\}/g, '<span class="px-m-rm">$1</span>');
      s = s.replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, '<span class="px-m-frac"><span class="px-m-num">$1</span><span class="px-m-den">$2</span></span>');
      s = s.replace(/\\sqrt\{([^{}]+)\}/g, '√(<span class="px-m-rad">$1</span>)');
      s = s.replace(/\^\{([^{}]+)\}/g, '<sup>$1</sup>');
      s = s.replace(/_\{([^{}]+)\}/g, '<sub>$1</sub>');
    }
    s = s.replace(/\\(?:left|right)([()\[\]|{}])/g, '$1');
    s = s.replace(/\\([a-zA-Z]+)/g, m => sym[m] || m);
    s = s.replace(/\^([a-zA-Z0-9])/g, '<sup>$1</sup>');
    s = s.replace(/_([a-zA-Z0-9])/g, '<sub>$1</sub>');
    return s;
  }
  function renderManuscriptText(text) {
    if (!text?.trim()) return '<p class="hx-muted">暂无正文</p>';
    const blocks = [];
    const stash = html => { const idx = blocks.length; blocks.push(html); return `@@PX_TOK_${idx}@@`; };
    const codeStash = [];
    const saveCode = m => { const idx = codeStash.length; codeStash.push(m); return `@@PX_CODE_${idx}@@`; };
    let src = String(text);
    // 先保护围栏代码块与行内代码，防止代码中的 $HOME 等被误解析为公式
    src = src.replace(/```[\s\S]*?```/g, saveCode).replace(/`[^`\n]+`/g, saveCode);
    src = src.replace(/\$\$([\s\S]+?)\$\$/g, (_, f) => stash(`<div class="px-math-block" role="math" aria-label="${hxEsc(f.trim())}">${_renderLatexFormula(f)}</div>`));
    src = src.replace(/(?<!\$)\$([^\n$]+?)\$(?!\$)/g, (_, f) => stash(`<span class="px-math-inline" role="math" aria-label="${hxEsc(f.trim())}">${_renderLatexFormula(f)}</span>`));
    src = src.replace(/@@PX_CODE_(\d+)@@/g, (_, i) => codeStash[Number(i)] || '');
    let html = typeof chatMarkdown === 'function' ? chatMarkdown(src) : `<p>${hxEsc(src).replace(/\n/g, '<br>')}</p>`;
    html = html.replace(/\[@([A-Za-z0-9_.:-]+)\]/g, (_, key) => `<cite class="px-cite" data-cite="${hxEsc(key)}" title="文献引用：${hxEsc(key)}">[${hxEsc(key)}]</cite>`);
    html = html.replace(/【待补[：:]([^】]+)】/g, (_, msg) => `<mark class="px-todo-mark">【待补：${msg}】</mark>`);
    html = html.replace(/@@PX_TOK_(\d+)@@/g, (_, i) => blocks[Number(i)] || '');
    return html;
  }

  function makeManuscript(dlg, doc, sid, editable) {
    dlg.classList.add('px-manuscript');
    const editor = dlg.querySelector('.px-editor');
    const main = editor.querySelector('.px-main');
    const active = document.createDocumentFragment();
    for (let next = dlg.querySelector('.px-edmeta'); next && next !== editor; ) {
      const node = next; next = node.nextElementSibling; active.append(node);
    }
    active.append(...main.childNodes);
    editor.insertAdjacentHTML('afterbegin', `<nav class="px-doc-nav" aria-label="文档目录"><b>目录</b>${doc.sections.map(s =>
      `<button type="button" data-doc-jump="${s.id}" ${s.id === sid ? 'aria-current="location"' : ''}>${hxEsc(s.title)}</button>`).join('')}</nav>`);
    main.classList.add('px-doc-page');
    main.innerHTML = doc.sections.map(s => `<section class="px-doc-section${s.id === sid ? ' current' : ''}" data-doc-section="${s.id}">
      <div class="px-doc-heading"><h3>${hxEsc(s.title)}</h3>${s.id === sid ? '' : `<button type="button" class="${HX_GHOST}" data-doc-edit="${s.id}">进入本节</button>`}</div>
      ${s.id === sid ? '' : `<div class="px-doc-prose">${renderManuscriptText(s.content)}</div>`}</section>`).join('');
    const focus = main.querySelector('.current');
    if (!focus) { main.append(active); return; }
    focus.append(active);
    const ta = focus.querySelector('[data-text]');
    ta.insertAdjacentHTML('beforebegin', `<div class="px-doc-toolbar" aria-label="正文排版">
      ${editable ? '<button type="button" data-doc-format="bold" title="粗体"><b>粗体</b></button><button type="button" data-doc-format="heading">小标题</button><button type="button" data-doc-format="list">列表</button>' : ''}
      <button type="button" data-doc-preview aria-pressed="false">预览正文</button></div>`);
    ta.insertAdjacentHTML('afterend', '<div class="px-doc-prose" data-doc-preview-pane hidden></div>');
    requestAnimationFrame(() => { if (focus.isConnected && dlg.open) focus.scrollIntoView({block: 'start'}); });
  }

  function toggleManuscriptPreview(button, dlg, textarea) {
    const pane = dlg.querySelector('[data-doc-preview-pane]');
    const show = pane.hidden;
    if (show) pane.innerHTML = renderManuscriptText(textarea.value);
    pane.hidden = !show;
    textarea.hidden = show;
    button.setAttribute('aria-pressed', String(show));
    button.textContent = show ? '返回正文' : '预览正文';
    for (const tool of dlg.querySelectorAll('[data-doc-format]')) tool.disabled = show;
  }

  function formatManuscript(ta, kind) {
    if (ta.readOnly || ta.hidden) return;
    const start = ta.selectionStart, end = ta.selectionEnd;
    const selected = ta.value.slice(start, end);
    const line = start > 0 && ta.value[start - 1] !== '\n' ? '\n' : '';
    const formatted = kind === 'bold' ? `**${selected || '正文'}**` :
      kind === 'heading' ? `${line}### ${selected || '小标题'}` : `${line}${(selected || '条目').split('\n').map(x => '- ' + x).join('\n')}`;
    ta.setRangeText(formatted, start, end, 'end');
    ta.dispatchEvent(new Event('input', {bubbles: true}));
    ta.focus();
  }

  function closeEditor() {
    const ed = S.ed; if (!ed) return; S.ed = null;
    clearInterval(ed.timer);
    if (ed.locked) return io.post(`/api/papers/sections/${ed.sid}/lock`, {release: true}).catch(() => {});
  }
  async function openEditor(sid, tab, editWhileDrafting = false) {
    const r = await (window.TeamAgentWorkspace ? window.TeamAgentWorkspace.paperSection(io.get, Number(sid)) : io.get('/api/papers/sections/' + sid));
    const s = r.section, p = r.paper, pol = p.ai_policy;
    const doc = await io.get(`/api/papers/${s.paper_id}/manuscript`);
    await closeEditor();
    const openState = ['todo', 'writing', 'rework'].includes(s.status);
    const writing = r.work.find(w => w.category === 'writing' && !w.done);
    const drafting = openState && s.mode === 'ai' && pol.draft && !s.words && !!writing;
    const draftFailed = drafting && writing.cloud_state === 'failed';
    let locked = false, holder = '';
    if (s.can_edit && openState && (!drafting || editWhileDrafting)) {
      try { await io.post(`/api/papers/sections/${sid}/lock`, {}); locked = true; } catch (err) { holder = err.message; }
    }
    const canWrite = locked;
    const ready = r.suggestions.filter(x => x.state === 'ready' || x.state === 'running').length;
    const openComments = r.comments.filter(c => !c.resolved).length;
    const aiBtns = [s.mode === 'ai' && pol.draft && !drafting ? ['draft', s.words ? '让 AI 重新起草' : 'AI 起草初稿'] : null,
      s.mode !== 'human' && pol.polish && openComments ? ['revise', `按 ${openComments} 条批注让 AI 修订`] : null,
      s.words && s.mode !== 'human' && pol.polish ? ['polish', 'AI 润色'] : null,
      s.words && pol.review ? ['review', 'AI 审读意见'] : null].filter(Boolean);
    const dlg = modal(doc.title, `<div class="hx-meta px-edmeta">${modeChip(s.mode)}${state(s.status)}<span>负责人 <b>${hxEsc(s.owner_name)}</b></span><span>审核 <b>${hxEsc(s.reviewer_name)}</b></span>
        <span data-rev>第 ${s.rev} 版</span><span data-words>${s.words} 字${s.target_words ? ' / ' + s.target_words : ''}</span>${s.core ? '<span class="px-core">核心</span>' : ''}
        <span class="${canWrite ? 'px-lockok' : 'hx-muted'}">${canWrite ? '已锁定，仅你可编辑' : holder ? hxEsc(holder) : s.can_edit ? '章节' + hxEsc(PX_STATUS[s.status]) + '，只读' : '只读 · 可提修改建议或批注'}</span>${s.can_edit ? `<button type="button" class="${HX_GHOST} px-edset" data-ed="settings">章节设置</button>` : ''}</div>
      ${drafting ? `<div class="px-sched">${draftFailed ? hxEsc(writing.note || '云端起草失败，等待本地 Agent 接手') : '已安排自动起草，完成后可在这里核改。'}
        ${s.can_edit && !editWhileDrafting ? `<button class="${HX_GHOST}" data-ed="write-now">手动编辑</button>` : ''}</div>` : ''}
      ${s.brief ? `<p class="hx-muted px-edbrief">写作要点：${hxEsc(s.brief.replace(/^写作要点[：:]\s*/, ''))}</p>` : ''}${r.deps.length ? `<p class="hx-muted">依赖：${r.deps.map(x => `${hxEsc(x.title)}（${hxEsc(x.status_label)}）`).join('、')}</p>` : ''}
      <div class="px-editor"><div class="px-main">
        <textarea class="px-text" data-text spellcheck="false" ${canWrite ? '' : 'readonly'} aria-label="正文" placeholder="${canWrite ? '支持 Markdown 与公式 $...$；用 [@key] 引用文献库条目；缺少的数据写【待补：…】' : ''}">${hxEsc(s.content)}</textarea>
        <div class="px-conflict" data-conflict hidden></div>
        <div class="hx-actions">${canWrite ? `<button class="${HX_BTN}" data-ed="save">保存 <small>Ctrl+S</small></button><button class="${HX_GHOST}" data-ed="submit">提交审核</button>` : ''}
          ${!s.can_edit && s.status !== 'done' ? `<button class="${HX_GHOST}" data-ed="suggest">作为修改建议提交</button>` : ''}
          ${s.can_edit && s.status === 'done' ? `<button class="${HX_GHOST}" data-ed="reopen">重新打开</button>` : ''}
          ${!canWrite && s.can_edit && r.can_manage && s.lock && !s.lock.mine ? `<button class="${HX_GHOST}" data-ed="unlock">解除编辑锁</button>` : ''}
          <span class="hx-grow"></span><span class="hx-muted" data-status></span></div>
        ${s.unverified_refs.length ? `<p class="hx-bad">引用了待核实的文献：${s.unverified_refs.map(hxEsc).join('、')}，核实后才能提交</p>` : ''}${s.stale_results.length ? '<p class="hx-bad">插入的结果已更新，请在“结果”页重新插入</p>' : ''}
        ${s.missing_refs.length ? `<p class="hx-bad">文献库中没有：${s.missing_refs.map(hxEsc).join('、')}</p>` : ''}</div>
      <aside class="px-side">${jobPanel('data-px-run')}<div class="hx-filters" role="tablist">${[['ai', 'AI 助手'], ['qa', '质量'], ['res', `结果 ${r.outputs.length || ''}`], ['sug', `建议 ${ready || ''}`], ['com', `批注 ${r.comments.filter(c => !c.resolved).length || ''}`], ['rev', '历史'], ['log', '记录']].map(([k, v]) => `<button type="button" class="hx-chip" data-tab="${k}">${v}</button>`).join('')}</div>
        <div data-pane="ai"><p class="hx-muted">${hxEsc(PX_MODE_HINT[s.mode])}</p>
          ${s.can_edit && aiBtns.length && r.ai_ready ? `<label class="hx-lb">额外要求（可选）<textarea data-instr rows="2" maxlength="1000" placeholder="例如：突出与 DCRNN 的区别；控制在 800 字"></textarea></label>
            <div class="hx-actions">${aiBtns.map(([k, v]) => `<button class="${HX_GHOST}" data-ai="${k}" ${openState || k === 'review' ? '' : 'disabled'}>${v}</button>`).join('')}</div>
            <div class="hx-actions"><button class="${HX_GHOST}" data-ed="search">检索本章相关文献</button></div>
            <p class="hx-muted">章节尚无人工版本时，AI 初稿直接成为正文；之后的 AI 改写出现在“建议”页，由你检查后采纳。AI 只引用已核实的文献、只用实际运行的结果，缺少的数据标为【待补】，系统会提示新出现或被改动的数字与引用。</p>`
            : `<p class="hx-muted">${drafting ? '初稿就绪后可在正文中核改。' : !r.ai_ready ? '尚未配置模型。' : !s.can_edit ? '只有负责人可以请求 AI 处理本章。' : '当前没有可用的 AI 操作。'}</p>`}</div>
        <div data-pane="sug" hidden>${r.suggestions.map(x => sugCard(x, s, canWrite)).join('') || '<p class="hx-muted">还没有建议。</p>'}</div>
        <div data-pane="com" hidden><form data-comment><label class="hx-lb">批注<textarea name="text" rows="2" maxlength="2000" required></textarea></label><input type="hidden" name="quote"><div class="hx-actions"><button class="${HX_GHOST}">添加批注</button><span class="hx-muted">先在正文选中文字可附上引文</span></div></form>
          <div data-com-list>${r.comments.map(c => `<div class="px-com ${c.resolved ? 'done' : ''}"><div class="hx-line"><b>${hxEsc(c.member_name)}</b><span class="hx-muted">${hxTime(c.created)}</span></div>${c.quote ? `<blockquote>${hxEsc(c.quote)}</blockquote>` : ''}<p>${hxEsc(c.text)}</p>${c.resolved ? '<span class="hx-muted">已处理</span>' : `<button class="${HX_GHOST}" data-resolve="${c.id}">标记已处理</button>`}</div>`).join('')}</div></div>
        <div data-pane="res" hidden>
          ${r.work.length ? `<p class="hx-muted">支撑本章的工作</p>${r.work.map(w => `<div class="px-wk"><span class="px-exec ${w.executor}">${w.executor === 'agent' ? 'Agent' : '人'}</span> ${hxEsc(w.title.replace(/^\[论文[^\]]*\] /, ''))} <span class="hx-state">${hxEsc(w.status_label)}</span></div>`).join('')}` : '<p class="hx-muted">还没有关联到本章的代码、实验或人工工作。论文发起人可以在“科研工作分解”中添加。</p>'}
          ${s.stale_results.length ? `<div class="px-warn">以下插入的结果已更新或删除，请重新插入：${s.stale_results.map(x => hxEsc(x.path.split('/').pop())).join('、')}</div>` : ''}
          <p class="hx-muted">论文工作目录中的产出（由 Agent 实际运行生成）。插入后正文带来源标记，结果更新时会提示。</p>
          ${r.outputs.map(o => `<div class="px-outrow"><button class="hx-link" data-preview="${hxEsc(o.path)}">${hxEsc(o.path.replace(/^paper\/p\d+\//, ''))}</button><small class="hx-muted">第 ${o.rev} 版</small>${o.trusted === true ? `<span class="px-flag lock" title="${hxEsc(o.trust_note)}">已溯源</span>` : o.trusted === false ? `<span class="px-flag warn" title="${hxEsc(o.trust_note)}">无运行记录</span>` : ''}${canWrite && o.kind !== 'other' && o.trusted !== false ? `<button class="${HX_GHOST}" data-insert="${hxEsc(o.path)}">插入</button>` : ''}</div>`).join('') || '<p class="hx-muted">暂无产出。</p>'}
          <p class="hx-muted">结果文件须由 Agent 运行脚本产生并上报运行溯源，“无运行记录”的结果不能插入正文。</p></div>
        <div data-pane="qa" hidden><p class="hx-muted">正在检查…</p></div>
        <div data-pane="rev" hidden>${r.revisions.map(v => `<div class="px-rev"><b>第 ${v.rev} 版</b> <span class="hx-muted">${hxTime(v.ts)} · ${hxEsc(v.author_name)} · ${hxEsc(PX_ORIGIN[v.origin] || v.origin)} · ${v.words} 字</span>${v.note ? `<div class="hx-muted">${hxEsc(v.note)}</div>` : ''}<div class="hx-ops"><button class="${HX_GHOST}" data-revdiff="${v.rev}">与当前对比</button>${canWrite ? `<button class="${HX_GHOST}" data-revload="${v.rev}">载入编辑框</button>` : ''}</div></div>`).join('') || '<p class="hx-muted">还没有保存过。</p>'}</div>
        <div data-pane="log" hidden><div class="hx-audit-list">${(r.audit || []).map(e => `<div class="hx-audit-row"><time>${hxTime(e.ts)}</time><b>${HX_AUDIT[e.kind] || hxEsc(e.kind)}</b><span>${hxEsc(e.actor_name)}</span><small title="${hxEsc(e.hash)}">${hxEsc(e.hash.slice(0, 10))}</small></div>`).join('') || '<p class="hx-muted">暂无记录</p>'}</div></div>
      </aside></div>`);
    const ed = S.ed = {sid, rev: s.rev, base: s.content, locked, timer: null, dirty: false};
    makeManuscript(dlg, doc, sid, canWrite);
    const ta = dlg.querySelector('[data-text]'), status = dlg.querySelector('[data-status]');
    const monitor = dlg.querySelector('[data-px-run]');
    const latestJob = r.suggestions.find(x => x.state === 'running' && x.job_id) || r.suggestions.find(x => x.job_id);
    if (latestJob) watchPaperJob(latestJob.job_id, monitor).then(j => {
      if (j?.state === 'done' && latestJob.state === 'running' && S.ed === ed && !ed.dirty && monitor.dataset.jobId === String(latestJob.job_id)) openEditor(sid, 'sug').catch(err => io.toast(err.message, 'bad'));
    });
    const setDirty = v => { ed.dirty = v; status.textContent = v ? '有未保存的修改' : ''; dlg.querySelector('[data-words]').textContent = pxWords(ta.value) + ' 字' + (s.target_words ? ' / ' + s.target_words : ''); };
    ta.addEventListener('input', () => setDirty(ta.value !== ed.base));
    if (locked) ed.timer = setInterval(() => io.post(`/api/papers/sections/${sid}/lock`, {}).catch(err => { status.textContent = '编辑锁续约失败：' + err.message; status.className = 'hx-bad'; }), 45000);
    async function quality() {
      const box = dlg.querySelector('[data-pane="qa"]');
      try {
        const q = await io.get(`/api/papers/sections/${sid}/quality`);
        const V = {supported: ['符合', ''], partial: ['部分支持', 'warn'], unsupported: ['不符', 'bad'], unclear: ['需人工核对', 'warn'], missing: ['文献不存在', 'bad'], pending: ['未核验', '']};
        box.innerHTML = `${q.problems.length ? `<div class="px-warn"><b>提交前需要处理：</b><ul>${q.problems.map(x => `<li>${hxEsc(x)}</li>`).join('')}</ul></div>` : '<p class="px-lockok">质量检查全部通过</p>'}
          <h4 class="px-qh">论据与来源</h4>${q.evidence.length ? `<p class="hx-muted">以下句子含数据或强结论，但没有引用、结果来源或【待补】：</p><ol class="px-items">${q.evidence.map(x => `<li>${hxEsc(x)}</li>`).join('')}</ol>` : '<p class="hx-muted">含数据或强结论的句子都有来源。</p>'}
          <h4 class="px-qh">引用核验 <span class="hx-muted">${q.cite_ts ? hxTime(q.cite_ts) : '尚未运行'}</span></h4>
          ${q.cites.length ? `${q.can_edit ? `<button class="${HX_GHOST}" data-qa="cite">运行引用核验</button>` : ''}<div class="px-cites">${q.cites.map(c => `<div class="px-cite"><span class="px-flag ${V[c.verdict]?.[1] || ''}">${V[c.verdict]?.[0] || hxEsc(c.verdict)}</span> <code>@${hxEsc(c.key)}</code> ${hxEsc(c.sentence.slice(0, 90))}
            ${c.reason ? `<div class="hx-muted">${hxEsc(c.reason)}</div>` : ''}${c.confirmed_by ? `<div class="hx-muted">已由 ${hxEsc(c.confirmed_name)} 核对原文确认</div>` : ['unclear', 'partial'].includes(c.verdict) && q.can_edit ? `<button class="hx-link" data-qa="confirm" data-id="${c.id}">我已核对原文，确认引用无误</button>` : ''}</div>`).join('')}</div>` : '<p class="hx-muted">正文中没有引用。</p>'}
          <h4 class="px-qh">查重 <span class="hx-muted">系统内比对 ${q.similarity.sources} 个来源 · 相似覆盖 ${q.similarity.overall}%</span></h4>
          ${q.similarity.items.length ? `<ol class="px-items">${q.similarity.items.map(i => `<li><span class="px-flag ${i.blocking ? 'bad' : ''}">${Math.round(i.ratio * 100)}%</span> ${hxEsc(i.source)}${i.cited ? '（已引用）' : ''}：“${hxEsc(i.excerpt)}…”</li>`).join('')}</ol>` : '<p class="hx-muted">没有发现与文献、笔记、资料或其他章节的大段相似。</p>'}
          <p class="hx-muted">这是系统内比对，不能替代知网、Turnitin 等官方查重；投稿前请在“论文操作”中生成官方查重任务。</p>
          <h4 class="px-qh">结果溯源</h4>${q.results.length ? q.results.map(m => `<div class="px-outrow"><code>${hxEsc(m.path.replace(/^paper\/p\d+\//, ''))}</code><span class="px-flag ${m.trusted ? 'lock' : 'bad'}">${m.trusted ? '已溯源' : '不可信'}</span><small class="hx-muted">${hxEsc(m.cmd || m.reason || '')}</small></div>`).join('') : '<p class="hx-muted">正文没有插入结果文件。</p>'}`;
      } catch (err) { box.innerHTML = `<p class="hx-bad">${hxEsc(err.message)}</p>`; }
    }
    const tabs = k => { if (k === 'qa') quality(); dlg.querySelectorAll('[data-tab]').forEach(b => { b.classList.toggle('on', b.dataset.tab === k); b.setAttribute('aria-selected', b.dataset.tab === k); }); dlg.querySelectorAll('[data-pane]').forEach(p => { p.hidden = p.dataset.pane !== k; }); };
    tabs(tab || (ready ? 'sug' : 'ai'));
    dialog.oncancel = e => { if (S.ed === ed && ed.dirty && !confirm('正文有未保存的修改，确定关闭？')) e.preventDefault(); };
    dlg.querySelector('[data-px-close]').onclick = () => { if (!ed.dirty || confirm('正文有未保存的修改，确定关闭？')) dialog.close(); };
    async function save() {
      if (ed.saving) return false;
      ed.saving = true;
      const body = {content: ta.value, base_rev: ed.rev};
      try {
        const res = await io.post(`/api/papers/sections/${sid}/save`, body);
        ed.rev = res.rev; ed.base = body.content; setDirty(ta.value !== ed.base); dlg.querySelector('[data-rev]').textContent = `第 ${res.rev} 版`;
        if (!ed.dirty) status.textContent = res.unchanged ? '没有改动' : '已保存 ' + hxTime(Date.now() / 1000);
        dlg.querySelector('[data-conflict]').hidden = true; return true;
      } catch (err) {
        const c = err.data?.conflict;
        if (!c) { io.toast(err.message, 'bad'); return false; }
        const box = dlg.querySelector('[data-conflict]'); box.hidden = false;
        box.innerHTML = `<p class="hx-bad">${hxEsc(err.message)}</p><details open><summary>最新版本与你的编辑的差异（- 最新版本，+ 你的编辑）</summary>${pxDiffHtml(c.content, ta.value)}</details>
          <div class="hx-actions"><button class="${HX_GHOST}" data-cf="theirs">放弃我的修改，载入最新版本</button><button class="${HX_BTN}" data-cf="mine">我已合并，以我的编辑保存为第 ${c.rev + 1} 版</button></div>`;
        box.querySelector('[data-cf="theirs"]').onclick = () => { ta.value = c.content; ed.base = c.content; ed.rev = c.rev; setDirty(false); box.hidden = true; };
        box.querySelector('[data-cf="mine"]').onclick = () => { ed.rev = c.rev; save(); };
        return false;
      } finally { ed.saving = false; }
    }
    ta.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); if (canWrite) save(); } });
    ta.addEventListener('select', () => { const q = dlg.querySelector('[data-comment] [name=quote]'); if (q) q.value = ta.value.slice(ta.selectionStart, ta.selectionEnd).slice(0, 500); });
    async function refreshSidebar(activeTab) {
      const selStart = ta.selectionStart, selEnd = ta.selectionEnd, scrollTop = ta.scrollTop, hadFocus = document.activeElement === ta;
      const fresh = await io.get('/api/papers/sections/' + sid);
      if (S.ed !== ed || !dlg.open) return;
      r.suggestions = fresh.suggestions || [];
      r.comments = fresh.comments || [];
      r.audit = fresh.audit || [];
      const sugPane = dlg.querySelector('[data-pane="sug"]');
      if (sugPane) sugPane.innerHTML = r.suggestions.map(x => sugCard(x, s, canWrite)).join('') || '<p class="hx-muted">还没有建议。</p>';
      const comList = dlg.querySelector('[data-com-list]');
      if (comList) comList.innerHTML = r.comments.map(c => `<div class="px-com ${c.resolved ? 'done' : ''}"><div class="hx-line"><b>${hxEsc(c.member_name)}</b><span class="hx-muted">${hxTime(c.created)}</span></div>${c.quote ? `<blockquote>${hxEsc(c.quote)}</blockquote>` : ''}<p>${hxEsc(c.text)}</p>${c.resolved ? '<span class="hx-muted">已处理</span>' : `<button class="${HX_GHOST}" data-resolve="${c.id}">标记已处理</button>`}</div>`).join('');
      const logPane = dlg.querySelector('[data-pane="log"]');
      if (logPane) logPane.innerHTML = `<div class="hx-audit-list">${r.audit.map(e => `<div class="hx-audit-row"><time>${hxTime(e.ts)}</time><b>${HX_AUDIT[e.kind] || hxEsc(e.kind)}</b><span>${hxEsc(e.actor_name)}</span><small title="${hxEsc(e.hash)}">${hxEsc(e.hash.slice(0, 10))}</small></div>`).join('') || '<p class="hx-muted">暂无记录</p>'}</div>`;
      const readyCount = r.suggestions.filter(x => x.state === 'ready' || x.state === 'running').length;
      const openCount = r.comments.filter(c => !c.resolved).length;
      const sugTab = dlg.querySelector('[data-tab="sug"]');
      if (sugTab) sugTab.textContent = `建议 ${readyCount || ''}`;
      const comTab = dlg.querySelector('[data-tab="com"]');
      if (comTab) comTab.textContent = `批注 ${openCount || ''}`;
      if (activeTab) tabs(activeTab);
      ta.scrollTop = scrollTop;
      if (hadFocus) { ta.focus({preventScroll: true}); ta.setSelectionRange(selStart, selEnd); }
      load(false);
    }
    dlg.querySelector('[data-comment]').onsubmit = async e => {
      e.preventDefault(); const form = e.target, fd = Object.fromEntries(new FormData(form));
      try { await io.post(`/api/papers/sections/${sid}/comments`, fd); form.reset(); await refreshSidebar('com'); } catch (x) { io.toast(x.message, 'bad'); }
    };
    async function leaveSection() {
      if (ed.saving) return false;
      if (!ed.dirty) return true;
      if (canWrite) return await save() && !ed.dirty;
      return confirm('保留当前章节的编辑框，还是离开并丢弃未提交的建议？选择“确定”离开。');
    }
    async function reopen(t) { if (await leaveSection()) { await openEditor(sid, t); load(false); } }
    dlg.onclick = async e => {
      const t = e.target.closest('[data-tab]'); if (t) return tabs(t.dataset.tab);
      const b = e.target.closest('button'); if (!b || b.matches('[data-px-close]')) return;
      try {
        if (b.dataset.docJump) { dlg.querySelector(`[data-doc-section="${b.dataset.docJump}"]`)?.scrollIntoView({block: 'start'}); return; }
        if (b.dataset.docEdit) { await busy(b, async () => { if (await leaveSection()) await openEditor(+b.dataset.docEdit); }); return; }
        if (b.hasAttribute('data-doc-preview')) { toggleManuscriptPreview(b, dlg, ta); return; }
        if (b.dataset.docFormat) { formatManuscript(ta, b.dataset.docFormat); return; }
        if (b.dataset.ed === 'save') await busy(b, save);
        if (b.dataset.ed === 'submit') await busy(b, async () => {
          if (ed.dirty && !(await save())) return;
          const res = await io.post(`/api/papers/sections/${sid}/submit`, {confirm_ai: true, base_rev: ed.rev}); ed.locked = false; dialog.close();
          const wn = res.gate?.warnings?.length || 0;
          io.toast(wn ? `已提交第 ${res.rev ?? ed.rev} 版审核（附 ${wn} 条草稿提示，可在“质量”页查看）` : `已提交第 ${res.rev ?? ed.rev} 版审核`, 'ok'); await load(true);
        });
        if (b.dataset.ed === 'suggest') {
          if (ta.readOnly) { ta.readOnly = false; ta.focus(); b.textContent = '提交修改建议'; status.textContent = '直接在正文中修改，提交后由负责人决定是否采纳'; return; }
          await busy(b, () => io.post(`/api/papers/sections/${sid}/suggestions`, {content: ta.value, base_rev: ed.rev})); io.toast('已提交修改建议，等待负责人处理', 'ok'); ed.dirty = false; dialog.close(); await load(true);
        }
        if (b.dataset.ed === 'reopen') { const reason = prompt('重新打开的原因（会写入记录）'); if (!reason) return; await io.post(`/api/papers/sections/${sid}/reopen`, {reason}); await openEditor(sid); load(true); }
        if (b.dataset.ed === 'unlock') { if (!confirm('对方可能仍在编辑，强制解锁后对方的未保存内容可能需要手动合并。确认？')) return; await io.post(`/api/papers/sections/${sid}/lock`, {force: true}); await openEditor(sid); }
        if (b.dataset.ai) await busy(b, async () => {
          if (ed.dirty && !(await save())) return;
          const res = await io.post(`/api/papers/sections/${sid}/ai`, {action: b.dataset.ai, instruction: dlg.querySelector('[data-instr]')?.value || ''});
          status.textContent = PX_SUG[b.dataset.ai] + ' 生成中…';
          const j = await watchPaperJob(res.job_id, monitor); if (!j || S.ed !== ed) return;
          if (j.state === 'failed' || j.result?.state === 'failed') io.toast(j.result?.error || 'AI 处理失败', 'bad');
          if (!ed.dirty) await openEditor(sid, 'sug');
        });
        if (b.dataset.accept) await accept(+b.dataset.accept);
        if (b.dataset.dismiss) { await io.post(`/api/papers/suggestions/${b.dataset.dismiss}/dismiss`, {}); await refreshSidebar('sug'); }
        if (b.dataset.sugdiff) { const x = r.suggestions.find(v => v.id === +b.dataset.sugdiff); b.closest('.px-sug').querySelector('[data-diffbox]').innerHTML = pxDiffHtml(ta.value, x.content); }
        if (b.dataset.tocom) { const [i, gid] = b.dataset.tocom.split(':').map(Number); const it = r.suggestions.find(v => v.id === gid).detail.items[i];
          await io.post(`/api/papers/sections/${sid}/comments`, {text: `AI 审读（${PX_REVIEW_KIND[it.kind] || it.kind}）：${it.comment}`, quote: it.quote}); b.disabled = true; b.textContent = '已转为批注'; await refreshSidebar(); }
        if (b.dataset.resolve) { await io.post(`/api/papers/comments/${b.dataset.resolve}/resolve`, {}); await refreshSidebar('com'); }
        if (b.dataset.revdiff) { const v = (await io.get(`/api/papers/sections/${sid}/revisions/${b.dataset.revdiff}`)).revision; b.closest('.px-rev').insertAdjacentHTML('beforeend', `<p class="hx-muted">- 第 ${v.rev} 版，+ 当前编辑框</p>` + pxDiffHtml(v.content, ta.value)); b.disabled = true; }
        if (b.dataset.ed === 'search') { if (ed.dirty && !(await save())) return; dialog.close(); await runSearch({section_id: sid}); root.querySelector('.px-refs')?.scrollIntoView({block: 'start'}); return; }
        if (b.dataset.ed === 'write-now') await busy(b, () => openEditor(sid, tab, true));
        if (b.dataset.ed === 'settings') { if (ed.dirty && !(await save())) return; dialog.close(); await sectionSettings(sid); return; }
        if (b.dataset.preview) {
          const row = b.closest('.px-outrow'), old = row.nextElementSibling;
          if (old?.classList.contains('px-prevbox')) { old.remove(); return; }
          const o = await io.get(`/api/papers/${S.pid}/output?path=${encodeURIComponent(b.dataset.preview)}`);
          row.insertAdjacentHTML('afterend', `<div class="px-prevbox">${o.image ? `<img class="hx-preview" src="${o.image}" alt="">` : `<pre class="hx-pre">${hxEsc(o.text.slice(0, 8000))}</pre>`}</div>`);
        }
        if (b.dataset.insert) {
          const snip = (await io.post(`/api/papers/sections/${sid}/result`, {path: b.dataset.insert})).snippet, at = ta.selectionStart ?? ta.value.length;
          ta.value = ta.value.slice(0, at) + (at && ta.value[at - 1] !== '\n' ? '\n\n' : '') + snip + '\n' + ta.value.slice(at); setDirty(ta.value !== ed.base); ta.focus();
          status.textContent = '已插入结果，保存后生效';
        }
        if (b.dataset.qa === 'cite') await busy(b, async () => { if (ed.dirty && !(await save())) return; const x = await io.post(`/api/papers/sections/${sid}/cite-check`, {}); if (x.job_id) await watchPaperJob(x.job_id, monitor); if (S.ed === ed) await quality(); });
        if (b.dataset.qa === 'confirm') { await io.post(`/api/papers/sections/${sid}/cite-confirm`, {id: b.dataset.id}); await quality(); }
        if (b.dataset.revload) { const v = (await io.get(`/api/papers/sections/${sid}/revisions/${b.dataset.revload}`)).revision; ta.value = v.content; setDirty(ta.value !== ed.base); status.textContent = `已载入第 ${v.rev} 版，保存后成为新版本`; }
      } catch (err) { io.toast(err.message, 'bad'); }
    };
    if (drafting && !editWhileDrafting && !draftFailed) {
      const running = r.suggestions.find(x => x.kind === 'draft' && x.state === 'running' && x.job_id);
      if (running) {
        watchPaperJob(running.job_id, monitor).then(j => {
          if (j && S.ed === ed && dlg.open) openEditor(sid).catch(err => io.toast(err.message, 'bad'));
        });
      } else {
        ed.refreshDraft = async () => {
          const fresh = await io.get('/api/papers/sections/' + sid);
          if (S.ed !== ed || !dlg.open || ed.dirty) return;
          const next = fresh.work.find(w => w.category === 'writing' && !w.done);
          if (fresh.section.rev !== ed.rev || next?.status !== writing.status || next?.cloud_state !== writing.cloud_state) {
            await openEditor(sid);
          }
        };
      }
    }
    async function accept(gid) {
      const x = r.suggestions.find(v => v.id === gid);
      if (ed.dirty && !(await save())) return;
      // Render inline inside the editor panel so we do NOT close the editor dialog and drop the edit lease!
      const host = dlg.querySelector('[data-pane="sug"]') || dlg;
      const old = host.querySelector('.px-accept-box');
      if (old) old.remove();
      const box = document.createElement('div');
      box.className = 'px-accept-box';
      box.innerHTML = `<h4>采纳：${hxEsc(PX_SUG[x.kind])}</h4>${x.detail.warnings?.length ? `<div class="px-warn"><b>请先核对：</b><ul>${x.detail.warnings.map(w => `<li>${hxEsc(w)}</li>`).join('')}</ul></div>` : ''}
        <p class="hx-muted">可以先在下方修改，再采纳为第 ${ed.rev + 1} 版。采纳后仍可在历史中恢复之前的版本。${x.stale ? '<b class="hx-bad">建议生成后正文已变化，采纳将以下方内容替换当前正文。</b>' : ''}</p>
        <textarea class="px-text" data-acc>${hxEsc(x.content)}</textarea><div class="hx-actions"><button class="${HX_BTN}" data-go>采纳</button><button class="${HX_GHOST}" data-back>取消</button></div><p class="hx-bad" data-err></p>`;
      host.prepend(box);
      box.querySelector('[data-back]').onclick = () => box.remove();
      box.querySelector('[data-go]').onclick = async ev => {
        await busy(ev.target, async () => {
          try { await io.post(`/api/papers/suggestions/${gid}/accept`, {content: box.querySelector('[data-acc]').value, force: !!x.stale}); io.toast('已采纳为新版本', 'ok'); await openEditor(sid); load(false); }
          catch (err) { box.querySelector('[data-err]').textContent = err.message; }
        });
      };
    }
  }
  function sugCard(x, s, canWrite) {
    const d = x.detail || {}, open = x.state === 'ready';
    const body = x.kind === 'review'
      ? `${d.summary ? `<p>${hxEsc(d.summary)}</p>` : ''}<ol class="px-items">${(d.items || []).map((it, i) => `<li><span class="px-flag">${hxEsc(PX_REVIEW_KIND[it.kind] || it.kind)}</span>${it.quote ? ` <q>${hxEsc(it.quote)}</q>` : ''} ${hxEsc(it.comment)} <button class="hx-link" data-tocom="${i}:${x.id}">转为批注</button></li>`).join('')}</ol>`
      : `${d.warnings?.length ? `<div class="px-warn"><ul>${d.warnings.map(w => `<li>${hxEsc(w)}</li>`).join('')}</ul></div>` : ''}${d.notes?.length ? `<ul class="hx-muted px-notes">${d.notes.map(n => `<li>${hxEsc(n)}</li>`).join('')}</ul>` : ''}
        ${x.content ? `<details><summary>查看内容（${d.words || pxWords(x.content)} 字）</summary><pre class="hx-pre">${hxEsc(x.content)}</pre></details>` : ''}<div data-diffbox></div>`;
    const acts = open ? `<div class="hx-ops">${x.kind !== 'review' && canWrite ? `<button class="${HX_BTN}" data-accept="${x.id}">检查并采纳</button>` : ''}${x.kind !== 'review' && x.content ? `<button class="${HX_GHOST}" data-sugdiff="${x.id}">与正文对比</button>` : ''}<button class="${HX_GHOST}" data-dismiss="${x.id}">${x.kind === 'review' ? '已阅' : '忽略'}</button></div>` : '';
    return `<div class="px-sug s-${hxEsc(x.state)}"><div class="hx-line"><b>${hxEsc(x.kind_label)}</b><span class="hx-state">${hxEsc(PX_SUG_STATE[x.state] || x.state)}</span></div>
      <div class="hx-muted">${hxTime(x.created)} · ${hxEsc(x.requested_by_name)}${x.stale && open && x.kind !== 'review' ? ' · <span class="hx-bad">基于旧版本</span>' : ''}${x.instruction ? ' · 要求：' + hxEsc(x.instruction.slice(0, 60)) : ''}</div>
      ${x.state === 'failed' ? `<p class="hx-bad">${hxEsc(d.error || '生成失败')}</p>` : x.state === 'running' ? '<p class="hx-muted">生成中…</p>' : body}${acts}</div>`;
  }

  async function open(sid, review, paperId) {
    if (paperId && paperId !== S.pid) { S.pid = paperId; localStorage.setItem('tm_px_paper', S.pid); await load(true); }
    return review ? reviewSection(sid) : openEditor(sid);
  }
  function plan() { if (S.data?.paper?.proposal && revealProposal()) return; if (!S.data?.can_manage) return io.toast('只有论文发起人或管理员可以发起 AI 规划', 'bad'); planForm(); }
  async function addWork() {
    if (!S.data) await load(true);
    if (!S.data?.can_manage || !S.data?.active) throw Error('只有论文发起人或管理员可以在进行中的项目添加工作项');
    workForm();
  }
  async function schedule() {
    if (!S.data) await load(true);
    const button = root?.querySelector('[data-px="schedule"]');
    if (!button) throw Error('只有论文发起人或管理员可以排期');
    button.closest('details')?.setAttribute('open', '');
    button.scrollIntoView({block: 'center'});
    button.focus({preventScroll: true});
  }
  return {roots: [root], load, render, open, plan, addWork, schedule, reset() { S.sig = ''; S.data = null; S.list = null; S.work = null; },
    tick() {
      if (!S.alive) return;
      if (S.ed?.refreshDraft) S.ed.refreshDraft().catch(() => {});
      else if (io.isOpen('papers') && !dialog.open) load(false);
      else io.get('/api/papers').then(l => io.badge('papers', l.counts.mine + l.counts.review)).catch(() => {});
    },
    stop() { S.alive = false; closeEditor(); }};
}
