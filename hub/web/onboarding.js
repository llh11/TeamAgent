/* 新用户欢迎页与新手引导。
   欢迎页：账号已登录但还没有团队时代替空仪表盘，引导创建或加入团队。
   新手引导：首次从欢迎页进入团队后自动开始；聚光框平滑移动到各区域，说明卡片跟随定位；
   支持上一步/下一步/跳过、键盘（←/→/Enter/Esc）、窄屏底部卡片和“减少动画”设置。可在“项目操作 → 新手引导”重新查看。 */
const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/* ---------- 欢迎页 ---------- */
function showWelcome() {
  const root = $('welcome');
  if (!root || TOKEN || !ACCOUNT) return;
  const fresh = localStorage.getItem('tm_welcome_new') === '1', teams = ACCOUNT_TEAMS || [];
  const invite = pendingInvite || '';
  $('who').textContent = ACCOUNT.name;
  // 登录流程和“团队与账号”分页都会调用：内容相同则不重绘，避免用户正在输入的内容被替换
  const sig = JSON.stringify([ACCOUNT.id, teams.map(t => t.id + t.name + t.role), invite, fresh]);
  if (!root.hidden && root.dataset.sig === sig) return;
  root.dataset.sig = sig;
  root.hidden = false;
  root.innerHTML = `<div class="wl-wrap">
    <div class="wl-hero">
      <svg class="wl-mark" viewBox="0 0 96 96" aria-hidden="true"><rect width="96" height="96" rx="25" fill="#18304F"/><path class="wl-draw" d="m45 27-9-1-18 18v9l14 14h9l14-14" stroke="#fff" stroke-width="8" stroke-linecap="round" stroke-linejoin="round" fill="none"/><path class="wl-draw d2" d="m51 69 9 1 18-18v-9L64 29h-9L41 43" stroke="#82AAFF" stroke-width="8" stroke-linecap="round" stroke-linejoin="round" fill="none"/><path class="wl-draw d3" d="m40 56 16-16" stroke="#fff" stroke-width="8" stroke-linecap="round"/><circle class="wl-dot" cx="77" cy="19" r="6" fill="#61DBC5"/></svg>
      <p class="wl-kicker">${fresh ? '注册成功' : '账号已登录'} · 还差一步就能开始协作</p>
      <h1 id="welcomeTitle">欢迎，${esc(ACCOUNT.name)}</h1>
      <p class="wl-lead">TeamAgent 由云端 AI 拆解和分配任务，每位成员电脑上的 Agent 自动执行；需要人完成的工作也能下发、审核和留痕。可以用来做软件开发，也可以多人协作写论文、跑实验。先创建或加入一个团队吧。</p>
    </div>
    <ol class="wl-steps" aria-label="开始使用的步骤">
      <li class="on"><b>1</b><span>创建或加入团队</span></li><li><b>2</b><span>确认模型</span></li><li><b>3</b><span>邀请成员</span></li><li><b>4</b><span>打开本地 Agent</span></li><li><b>5</b><span>AI 规划，开始协作</span></li>
    </ol>
    ${teams.length ? `<section class="wl-teams"><h2>你已加入的团队</h2><div>${teams.map(t => `<button type="button" class="wl-team" data-wl-team="${esc(t.id)}"><b>${esc(t.name)}</b><span>${t.role === 'admin' ? '管理员' : '成员'} · 进入团队 →</span></button>`).join('')}</div></section>` : ''}
    <div class="wl-cards">
      <form class="wl-card ${invite ? '' : 'primary'}" data-wl="create">
        <div class="wl-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg></div>
        <h2>创建团队</h2><p>你将成为团队所有者，可以邀请成员、让云端 AI 规划任务。</p>
        <label class="wl-field"><span>团队名称</span><input name="name" required maxlength="80" placeholder="例如：路演项目组" autocomplete="off"></label>
        <fieldset class="wl-kind"><legend>第一个项目做什么</legend>
          <label><input type="radio" name="kind" value="dev" ${defaultProjectKind()==='dev'?'checked':''}><span><b>开发项目</b><small>做网站、App、工具：AI 拆成并行的编程任务，各自的 Agent 写代码、自测、提交。</small></span></label>
          <label><input type="radio" name="kind" value="research" ${defaultProjectKind()==='research'?'checked':''}><span><b>科研 · 论文项目</b><small>写论文、开题报告或综述：Agent 可起草章节、执行实验和检索文献，负责人核改正文。</small></span></label>
        </fieldset>
        <label class="wl-field"><span>项目目标（可选，之后也能改）</span><textarea name="brief" rows="3" maxlength="4000" placeholder="例如：做一个校园二手交易小程序；或：研究时空图模型在交通流预测上的效果，投稿 IEEE TITS"></textarea></label>
        <button class="btn" type="submit">创建并进入</button>
      </form>
      <form class="wl-card ${invite ? 'primary' : ''}" data-wl="join">
        <div class="wl-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 14 21 3M15 3h6v6M19 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h5" /></svg></div>
        <h2>加入团队</h2><p>粘贴队友发来的邀请链接或邀请码，加入后即可看到团队任务。</p>
        <label class="wl-field"><span>邀请链接或邀请码</span><input name="code" required value="${esc(invite)}" placeholder="https://…/#invite=…" autocomplete="off"></label>
        <button class="btn ${invite ? '' : 'ghost'}" type="submit">加入团队</button>
      </form>
    </div>
    <p class="wl-error" role="alert"></p>
    <details class="wl-guide"><summary>上手说明：从创建团队到 Agent 开工</summary><ol>
      <li><b>创建或加入团队。</b>创建者成为团队所有者；队友用邀请链接加入。一个团队可以有多个项目，开发项目与科研项目互不干扰。</li>
    <li><b>确认模型。</b>在工具箱“设置”查看平台模型和可用额度，或由团队管理员配置自己的 OpenAI 兼容模型。</li>
      <li><b>邀请成员并填写技能。</b>在“团队与账号”生成邀请链接；成员的技能会被云端 AI 用来分配任务。只有一个人也能用。</li>
      <li><b>打开本地 Agent。</b>在“本地接入”下载 TeamAgent，解压后打开，用网站账号登录并选团队，再点“启动本机 Agent”。Agent 在线后才会领取任务；已有 Claude Code 的成员可以运行 <code>teamctl skill</code> 接入。</li>
    <li><b>AI 规划，开始协作。</b>开发项目点“云端AI规划”拆任务；科研项目在论文工作区点“告诉 AI 要做什么”。在任务清单查看进度，在“人员协同”处理人工事项。</li>
    </ol><p>进入团队后会有一段新手引导，工作台顶部的“上手清单”会显示还差哪一步，随时可以在“项目操作 → 新手引导”重新查看。</p></details>
    <p class="wl-foot"><span>${esc(ACCOUNT.username)}</span><button type="button" class="wl-link" data-wl-token>使用成员令牌进入</button><button type="button" class="wl-link" data-wl-logout>退出账号</button><button type="button" class="wl-link danger" data-wl-close>注销账号</button></p>
  </div>`;
  const error = msg => { root.querySelector('.wl-error').textContent = msg || ''; };
  const enter = token => { localStorage.setItem('tm_tour', 'pending'); localStorage.removeItem('tm_welcome_new'); enterToken(token); };
  root.querySelector('[data-wl="create"]').onsubmit = e => {
    e.preventDefault(); error();
    const f = e.target.elements;
    withBtn(e.submitter, async () => { try { enter((await accountApi('teams', {name: f.name.value, kind: f.kind.value, brief: f.brief.value})).token); } catch (x) { error(x.message); } });
  };
  root.querySelector('[data-wl="join"]').onsubmit = e => {
    e.preventDefault(); error();
    withBtn(e.submitter, async () => {
      try {
        let code = e.target.elements.code.value.trim();
        if (code.includes('#')) code = new URLSearchParams(code.split('#')[1]).get('invite') || '';
        const r = await accountApi('join', {code}); pendingInvite = ''; enter(r.token);
      } catch (x) { error(x.message); }
    });
  };
  root.querySelectorAll('[data-wl-team]').forEach(b => b.onclick = () => withBtn(b, async () => {
    try { enterToken((await accountApi('enter', {team_id: b.dataset.wlTeam})).token); } catch (x) { error(x.message); }
  }));
  root.querySelector('[data-wl-logout]').onclick = signOut;
  root.querySelector('[data-wl-close]').onclick = () => openCloseAccount();
  root.querySelector('[data-wl-token]').onclick = () => { showLogin(); authMode('token'); };
  const first = root.querySelector(invite ? '[data-wl="join"] button' : '[data-wl="create"] input');
  setTimeout(() => first?.focus({preventScroll: true}), reduceMotion() ? 0 : 450);
}

/* ---------- 新手引导 ---------- */
const TOUR = {i: 0, steps: [], root: null, prevTab: null, prevFocus: null, raf: 0};
function tourSteps() {
  const admin = ME?.role === 'admin', name = O?.project || '团队', team = name.length > 20 ? name.slice(0, 20) + '…' : name;
  const research = typeof PROJECT_KIND !== 'undefined' && PROJECT_KIND === 'research';
  const tab = id => () => { hubTab(id); return $('management-page'); };
  return [
    {center: true, kicker: '30 秒快速上手', title: `欢迎来到「${team}」`,
      body: '上手清单会显示当前模型和额度。团队管理员可在“设置”查看平台配置或接入团队自己的模型。'},
    {target: () => $('getting-started'), title: '上手清单（实时同步）',
      body: '每完成一步会自动打勾，点击右侧按钮直达对应操作。全部完成后可随时收起。'},
    ...(research
      ? [{target: () => $('research-workspace'), title: '论文工作区（AI 优先）',
          body: '告诉 AI 论文目标后，章节起草、代码、实验、制图与文献检索默认交给 Agent 自动完成；人只需把关方向、核改内容或在卡点时补充线下材料。'}]
      : [{target: () => document.querySelector('.task-panel'), title: '任务清单与智能调度',
          body: admin ? '填好项目目标后点「云端AI规划」，AI 会自动拆解并行任务、分配给在线 Agent，并在卡点或离线时自动调度接手。'
            : '分配给你的任务会显示在这里，启动本地 Agent 后会自动领取、编码、自测并提交。'}]),
    {target: () => document.querySelector('.conv'), title: '团队对话与提问',
      body: '发送前可选择团队、云端 AI 或成员的 Agent。需要持续跟进的事项可用“提问题”记录。'},
    {target: tab('connection'), title: '最关键一步：启动本地 Agent',
      body: '下载并打开 TeamAgent 桌面端，用网站账号登录并启动 Agent，它就会自动接单执行，并持续沉淀高价值经验。'},
    {center: true, kicker: '准备就绪', title: '开始协作吧',
      body: admin ? `打开本地 Agent，写下项目目标后点「${research ? '告诉 AI 要做什么' : '云端AI规划'}」。需要时可在“团队与账号”邀请队友。`
        : '打开本地 Agent 并启动后，分配给你的任务就会自动开始执行。随时可在「项目操作 → 新手引导」重新查看。',
      actions: [['connection', '立即接入本地 Agent'], ...(admin ? [['settings', '查看模型与赠送余额']] : [])]}
  ];
}
function startTour() {
  if (!ME || !O || TOUR.root) return;
  if (!$('getting-started') && !startTour.waited) { startTour.waited = true; return void gettingStarted().catch(() => {}).finally(() => startTour()); }   // 先渲染上手清单, 引导才能讲到它
  document.querySelector('.top .compact-menu[open]')?.removeAttribute('open');
  TOUR.steps = tourSteps(); TOUR.prevTab = localStorage.getItem('tm_tool'); TOUR.prevFocus = document.activeElement;
  const root = TOUR.root = document.createElement('div');
  root.className = 'tour'; root.setAttribute('role', 'dialog'); root.setAttribute('aria-modal', 'true'); root.setAttribute('aria-labelledby', 'tourTitle');
  root.innerHTML = `<div class="tour-block"></div><div class="tour-spot" aria-hidden="true"></div>
    <div class="tour-card" tabindex="-1"><div class="tour-progress"><i></i></div>
      <div class="tour-meta"><span class="tour-count"></span><button type="button" class="tour-skip">跳过引导</button></div>
      <p class="tour-kicker"></p><h3 id="tourTitle"></h3><p class="tour-body"></p><div class="tour-actions"></div>
      <div class="tour-foot"><div class="tour-dots"></div><button type="button" class="btn ghost tour-prev">上一步</button><button type="button" class="btn tour-next">下一步</button></div>
    </div>`;
  document.body.appendChild(root);
  root.querySelector('.tour-skip').onclick = () => endTour('skipped');
  root.querySelector('.tour-prev').onclick = () => tourGo(TOUR.i - 1);
  root.querySelector('.tour-next').onclick = () => TOUR.i >= TOUR.steps.length - 1 ? endTour('done') : tourGo(TOUR.i + 1);
  root.querySelector('.tour-block').onclick = () => root.querySelector('.tour-card').animate?.([{transform: 'scale(1)'}, {transform: 'scale(1.02)'}, {transform: 'scale(1)'}], {duration: reduceMotion() ? 0 : 220});
  document.addEventListener('keydown', tourKeys, true);
  addEventListener('resize', tourFollow); addEventListener('scroll', tourFollow, true);
  document.body.classList.add('touring');
  root.querySelector('.tour-card').focus({preventScroll: true});
  requestAnimationFrame(() => { root.classList.add('in'); tourGo(0); });
}
function tourKeys(e) {
  if (!TOUR.root) return;
  if (e.key === 'Escape') { e.preventDefault(); endTour('skipped'); }
  else if (e.key === 'ArrowRight' || (e.key === 'Enter' && e.target.tagName !== 'BUTTON')) { e.preventDefault(); TOUR.root.querySelector('.tour-next').click(); }
  else if (e.key === 'ArrowLeft' && TOUR.i > 0) { e.preventDefault(); tourGo(TOUR.i - 1); }
  else if (e.key === 'Tab') {  // 焦点留在说明卡片内
    const items = [...TOUR.root.querySelectorAll('.tour-card button:not([disabled])')];
    const i = items.indexOf(document.activeElement);
    if (e.shiftKey && i <= 0) { e.preventDefault(); items[items.length - 1].focus(); }
    else if (!e.shiftKey && i === items.length - 1) { e.preventDefault(); items[0].focus(); }
  }
}
function tourGo(i) {
  if (!TOUR.root || i < 0 || i >= TOUR.steps.length) return;
  const step = TOUR.steps[i], back = i < TOUR.i, root = TOUR.root, card = root.querySelector('.tour-card');
  TOUR.i = i;
  const target = step.center ? null : step.target();
  if (!step.center && !target) return tourGo(back ? i - 1 : i + 1);   // 当前界面没有该区域时跳过
  card.classList.add('swap');
  setTimeout(() => {
    root.classList.toggle('center', !!step.center);
    root.querySelector('.tour-count').textContent = `${i + 1} / ${TOUR.steps.length}`;
    root.querySelector('.tour-kicker').textContent = step.kicker || '';
    root.querySelector('#tourTitle').textContent = step.title;
    root.querySelector('.tour-body').textContent = step.body;
    root.querySelector('.tour-progress i').style.width = ((i + 1) / TOUR.steps.length * 100) + '%';
    root.querySelector('.tour-dots').innerHTML = TOUR.steps.map((_, k) => `<i class="${k === i ? 'on' : k < i ? 'done' : ''}"></i>`).join('');
    root.querySelector('.tour-actions').innerHTML = (step.actions || []).map(([id, label]) => `<button type="button" class="btn ghost" data-tour-go="${id}">${esc(label)}</button>`).join('');
    root.querySelectorAll('[data-tour-go]').forEach(b => b.onclick = () => { endTour('done', b.dataset.tourGo); });
    root.querySelector('.tour-prev').hidden = i === 0;
    root.querySelector('.tour-next').textContent = i === TOUR.steps.length - 1 ? '完成' : i === 0 ? '开始了解' : '下一步';
    TOUR.target = target;
    if (target) tourScroll(target);
    tourPlace();
    card.classList.remove('swap');
    root.querySelector('.tour-next').focus({preventScroll: true});
  }, reduceMotion() ? 0 : 160);
}
function tourHeader() { return document.querySelector('header.top')?.getBoundingClientRect().bottom || 60; }
function tourScroll(el) {
  if (el.closest('header.top')) return;   // 顶栏常驻可见，不需要滚动
  const card = TOUR.root.querySelector('.tour-card').offsetHeight || 240, r = el.getBoundingClientRect(), vh = innerHeight, header = tourHeader() + 12;
  const room = vh - header - card - 40;   // 目标与说明卡片上下排开时目标可用的高度
  const y = scrollY + r.top - header - Math.max(0, (room - r.height) / 2);
  if (Math.abs(r.top - header) > 4 && (r.top < header || r.bottom > header + room || r.height > room)) scrollTo({top: Math.max(0, y), behavior: reduceMotion() ? 'auto' : 'smooth'});
}
function tourFollow() { if (!TOUR.root) return; cancelAnimationFrame(TOUR.raf); TOUR.raf = requestAnimationFrame(tourPlace); }
function tourPlace() {
  const root = TOUR.root; if (!root) return;
  const spot = root.querySelector('.tour-spot'), card = root.querySelector('.tour-card');
  const vw = innerWidth, vh = innerHeight, narrow = vw < 700, w = Math.min(380, vw - 24);
  card.style.width = (narrow ? vw - 24 : w) + 'px';
  const ch = card.offsetHeight;
  if (!TOUR.target) {
    Object.assign(spot.style, {top: vh / 2 + 'px', left: vw / 2 + 'px', width: '0px', height: '0px'});
    Object.assign(card.style, {left: (vw - card.offsetWidth) / 2 + 'px', top: Math.max(12, (vh - ch) / 2) + 'px'});
    return;
  }
  const r = TOUR.target.getBoundingClientRect(), pad = 8, inHeader = !!TOUR.target.closest('header.top');
  const top = Math.max(inHeader ? 4 : tourHeader() + 2, r.top - pad);
  let bottom = Math.min(vh - 8, r.bottom + pad);
  // 区域太高放不下说明卡片时只框住上部，卡片排在下方，避免遮住目标
  if (narrow || (bottom + 14 + ch > vh - 12 && top - 14 - ch < 64)) bottom = Math.max(top + 60, Math.min(bottom, vh - ch - 34));
  Object.assign(spot.style, {top: top + 'px', left: Math.max(6, r.left - pad) + 'px', width: Math.min(vw - 12, r.width + pad * 2) + 'px', height: Math.max(0, bottom - top) + 'px'});
  let x, y;
  if (narrow) { x = 12; y = vh - ch - 12; }
  else {
    x = Math.min(Math.max(12, r.left), vw - w - 12);
    if (bottom + 14 + ch <= vh - 12) y = bottom + 14;
    else if (top - 14 - ch > 64) y = top - 14 - ch;
    else if (r.right + 16 + w < vw - 12) { x = r.right + 16; y = Math.min(Math.max(72, top), vh - ch - 12); }
    else if (r.left - 16 - w > 12) { x = r.left - 16 - w; y = Math.min(Math.max(72, top), vh - ch - 12); }
    else { x = vw - w - 24; y = vh - ch - 24; }
  }
  Object.assign(card.style, {left: x + 'px', top: y + 'px'});
}
function endTour(state, goTab) {
  const root = TOUR.root; if (!root) return;
  localStorage.setItem('tm_tour', state);
  removeEventListener('resize', tourFollow); removeEventListener('scroll', tourFollow, true); document.removeEventListener('keydown', tourKeys, true);
  root.classList.remove('in'); root.classList.add('out');
  document.body.classList.remove('touring');
  setTimeout(() => root.remove(), reduceMotion() ? 0 : 260);
  TOUR.root = null; TOUR.target = null;
  if (goTab) hubManage(goTab, true);
  else { hubTab(TOUR.prevTab || 'activity'); TOUR.prevFocus?.focus?.({preventScroll: true}); }
  if (state === 'done' && !goTab) toast('引导已完成，可随时在“项目操作”中重新查看', 'ok');
}
$('tourStart').onclick = () => { if (!O) return toast('团队数据加载完成后再查看引导', 'bad'); startTour(); };
/* 首次从欢迎页进入团队：仪表盘数据加载完成后自动开始 */
(function tourAuto() {
  if (localStorage.getItem('tm_tour') !== 'pending' || !TOKEN) return;
  if (!ME || !O || $('app').hidden) return setTimeout(tourAuto, 400);
  setTimeout(startTour, reduceMotion() ? 0 : 700);
})();

/* ---------- 上手清单 ----------
   工作台顶部列出开始协作前还差的几步，自动检测完成情况；全部完成后可以收起（按团队与项目记住）。 */
let GS_BUDGET = null, GS_BUDGET_AT = 0;
async function gettingStarted() {
  if (!TOKEN || !ME || !O) return;
  const key = 'tm_gs_' + (ME.team_id || 'legacy') + ':' + PROJECT_ID;
  let box = $('getting-started');
  if (localStorage.getItem(key) === 'hidden') { box?.remove(); return; }
  if (window.LAST_BUDGET) { GS_BUDGET = window.LAST_BUDGET; GS_BUDGET_AT = Date.now(); }
  else if (Date.now() - GS_BUDGET_AT > 30000) { GS_BUDGET_AT = Date.now(); try { GS_BUDGET = (await api('/api/budget')).budget; } catch (e) { /* 稍后重试 */ } }
  const admin = ME.role === 'admin', research = PROJECT_KIND === 'research', pf = GS_BUDGET?.platform;
  const gift = Number(GS_BUDGET?.gift_cny || 0), left = Number(GS_BUDGET?.left || 0);
  const model = !GS_BUDGET ? {done: false, text: '暂未读取到模型和额度状态'}
    : !pf ? {done: left > 0 || !GS_BUDGET.total, text: gift > 0 ? `团队余额 ¥${left.toFixed(2)}（含赠送 ¥${gift.toFixed(0)}）` : '在设置中查看当前模型和用量'}
    : pf.mode === 'own' ? {done: true, text: '使用团队自定义模型（可自由配置模型与价格）'}
    : pf.disabled ? {done: false, text: '平台模型未开通：请联系网站管理员，或在“设置”中填写团队自己的模型 Key'}
    : pf.quota - pf.spent > 0.01 ? {done: true, text: `平台模型已开通，可用额度 ¥${(pf.quota - pf.spent).toFixed(2)}`}
    : {done: false, text: '赠送额度已用完：请联系网站管理员追加，或在“设置”里填写团队自己的模型 Key'};
  const devices = O.members.some(m => m.device_online || m.online), executors = O.members.some(m => m.online);
  const planned = O.tasks.length > 0;   // 科研项目规划后, 章节写作与实验任务同样进入任务表
  const items = [
    ['model', model.done, '模型可用', model.text, admin ? ['settings', '打开设置'] : null],
    ['brief', !!(O.brief || '').trim(), '写下项目目标', research ? '研究问题、已有数据与实验、投稿要求；AI 规划与起草都会参考' : '想做成什么、给谁用、比赛或交付要求；云端 AI 据此拆任务', admin ? ['brief', '填写目标'] : null],
    ['team', O.members.length > 1, '邀请成员', '生成邀请链接发给队友，并填写成员技能；一个人也可以先开始', admin ? ['team', '邀请成员'] : null],
    ['agent', executors, '登录并启动本地 Agent', executors ? 'Agent 在线，可以领取任务' : devices ? '设备已连接，请在 TeamAgent 里点“启动团队 Agent”' : '在“本地接入”下载 TeamAgent，打开并登录', ['connection', '本地接入']],
    ['plan', planned, research ? '论文规划' : '云端 AI 规划', research ? '拆出章节写作、实验、检索与人工任务，并按截止时间排期' : '把目标拆成并行任务，按技能分配给各自的 Agent', admin ? ['plan', research ? '打开论文规划' : '云端AI规划'] : null]];
  const done = items.filter(x => x[1]).length;
  if (!box) { box = document.createElement('section'); box.id = 'getting-started'; box.className = 'gs-panel'; box.setAttribute('aria-label', '上手清单'); $('hub-main').before(box); }
  const sig = JSON.stringify([items.map(x => [x[0], x[1], x[3]]), admin]);
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.innerHTML = `<div class="gs-head"><b>上手清单</b><span>${done} / ${items.length} 已完成</span><div class="gs-bar"><i data-w="${done / items.length * 100}"></i></div>
      <button type="button" class="wl-link" data-gs-hide>${done === items.length ? '全部完成，收起' : '暂时收起'}</button></div>
    <ol>${items.map(([id, ok, title, text, act]) => `<li class="${ok ? 'ok' : ''}"><i aria-hidden="true">${ok ? '✓' : ''}</i><div><b>${esc(title)}</b><span>${esc(text)}</span></div>${!ok && act ? `<button type="button" class="btn ghost" data-gs="${act[0]}">${esc(act[1])}</button>` : ''}</li>`).join('')}</ol>`;
  box.querySelectorAll('[data-w]').forEach(i => { i.style.width = i.dataset.w + '%'; });
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-gs],[data-gs-hide]'); if (!b) return;
  if (b.hasAttribute('data-gs-hide')) { localStorage.setItem('tm_gs_' + (ME?.team_id || 'legacy') + ':' + PROJECT_ID, 'hidden'); $('getting-started')?.remove(); return; }
  const a = b.dataset.gs;
  if (a === 'plan') {
    if (PROJECT_KIND !== 'research') return $('plan').click();
    const workspace = $('research-workspace');
    workspace.scrollIntoView({block: 'start'});
    return withBtn(b, async () => {
      try {
        await paperViews.load(true);
        const action = workspace.querySelector('[data-px="show-proposal"], [data-px="plan"], [data-px="new"]');
        if (!action || action.disabled) return toast('当前论文工作区暂不能规划', 'bad');
        action.click();
      } catch (error) { toast(error.message, 'bad'); }
    });
  }
  if (a === 'brief') return openProjectSettings(true);
  hubManage(a);
});
setInterval(() => {
  if (document.hidden || !TOKEN || !ME || !O) return;
  const key = 'tm_gs_' + (ME.team_id || 'legacy') + ':' + PROJECT_ID;
  if (localStorage.getItem(key) !== 'hidden') gettingStarted().catch(() => {});
}, 20000);
