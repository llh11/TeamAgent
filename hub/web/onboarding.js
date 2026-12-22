/* 新用户欢迎页与新手引导。
   欢迎页：账号已登录但还没有团队时代替空仪表盘，引导创建或加入团队。
   新手引导：首次从欢迎页进入团队后自动开始；聚光框平滑移动到各区域，说明卡片跟随定位；
   支持上一步/下一步/跳过、键盘（←/→/Enter/Esc）、窄屏底部卡片和“减少动画”设置。可在“项目操作 → 新手引导”重新查看。 */
const FIRST_STEPS_KEY = 'tm_first_steps';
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
    ${teams.length ? `<section class="wl-teams"><h2>你已加入的团队</h2><div>${teams.map(t => `<button type="button" class="wl-team" data-wl-team="${esc(t.id)}"><b>${esc(t.name)}</b><span>${t.role === 'admin' ? '管理员' : '成员'} · 进入团队 →</span></button>`).join('')}</div></section>` : ''}
    ${invite ? '' : `<section class="wl-templates" aria-label="场景模板"><h2>从一个场景开始</h2><div class="row">${Object.entries(WL_TEMPLATES).map(([k, t]) => `<button type="button" class="btn ghost" data-wl-tpl="${k}">${esc(t.label)}</button>`).join('')}</div></section>`}
    <div class="wl-cards">
      <form class="wl-card ${invite ? '' : 'primary'}" data-wl="create">
        <div class="wl-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg></div>
        <h2>创建团队</h2><p>你将成为团队所有者，可以邀请成员、让云端 AI 规划任务。</p>
        <label class="wl-field"><span>团队名称</span><input name="name" required maxlength="80" placeholder="例如：路演项目组" autocomplete="off"></label>
        <fieldset class="wl-kind"><legend>第一个项目做什么</legend>
          <label><input type="radio" name="kind" value="general" ${defaultProjectKind()==='general'?'checked':''}><span><b>通用项目</b><small>办活动、写方案、写报告、做调研：AI 帮你拆任务，人和 AI 一起完成。</small></span></label>
          <label><input type="radio" name="kind" value="dev" ${defaultProjectKind()==='dev'?'checked':''}><span><b>研发项目</b><small>做网站、App、工具：AI 拆成并行的编程任务，各自的 Agent 写代码、自测、提交。</small></span></label>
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
    <p class="wl-foot"><span>${esc(ACCOUNT.username)}</span><button type="button" class="wl-link" data-wl-token>其他登录方式</button><button type="button" class="wl-link" data-wl-logout>退出登录</button><button type="button" class="wl-link danger" data-wl-close>注销账号</button></p>
  </div>`;
  const error = msg => { root.querySelector('.wl-error').textContent = msg || ''; };
  const enter = token => { localStorage.setItem('tm_tour', 'pending'); localStorage.removeItem('tm_welcome_new'); enterToken(token); };
  let picked = '';
  root.querySelectorAll('[data-wl-tpl]').forEach(b => b.onclick = () => {   // 第 09 段：模板预填项目名、类型和目标
    const t = WL_TEMPLATES[picked = b.dataset.wlTpl], f = root.querySelector('[data-wl="create"]').elements;
    f.name.value = t.name; f.brief.value = t.brief;
    const k = root.querySelector(`[data-wl="create"] input[name=kind][value=${t.kind}]`); if (k) k.checked = true;
    f.name.focus();
  });
  const created = r => { localStorage.setItem(FIRST_STEPS_KEY, r.team_id); if (picked) localStorage.setItem(TPL_KEY, JSON.stringify({team: r.team_id, tpl: picked})); enter(r.token); };   // 第 07 段：建好团队直接进入，不弹模型账户表单
  root.querySelector('[data-wl="create"]').onsubmit = e => {
    e.preventDefault(); error();
    const f = e.target.elements;
    withBtn(e.submitter, async () => { try { created(await accountApi('teams', {name: f.name.value, kind: f.kind.value, brief: f.brief.value})); } catch (x) { error(x.message); } });
  };
  root.querySelector('[data-wl="join"]').onsubmit = e => {
    e.preventDefault(); error();
    withBtn(e.submitter, async () => {
      try {
        let code = e.target.elements.code.value.trim();
        if (code.includes('?')) code = new URLSearchParams(code.split('?')[1].split('#')[0]).get('invite') || code;
        if (code.includes('#')) code = new URLSearchParams(code.split('#')[1]).get('invite') || code;
        const r = await accountApi('join', {code}); keepInvite('');
        if (r.token) enter(r.token);
        else if (r.team_id) enter((await accountApi('enter', {team_id: r.team_id})).token);
      } catch (x) { error(x.message); }
    });
  };
  root.querySelectorAll('[data-wl-team]').forEach(b => b.onclick = () => withBtn(b, async () => {
    try { enterToken((await accountApi('enter', {team_id: b.dataset.wlTeam})).token); } catch (x) { error(x.message); }
  }));
  root.querySelector('[data-wl-logout]').onclick = signOut;
  root.querySelector('[data-wl-close]').onclick = () => openCloseAccount();
  root.querySelector('[data-wl-token]').onclick = () => { showLogin(); authMode('token'); };
  /* 第 04 段：有邀请上下文时只走加入确认，不显示「创建团队」卡片和另一套上手说明 */
  if (invite) {
    root.querySelector('[data-wl="create"]')?.remove();
    root.querySelector('.wl-steps')?.remove();
    root.querySelector('.wl-guide')?.remove();
    const join = root.querySelector('[data-wl="join"]');
    join.querySelector('.wl-field').hidden = true;
    join.querySelector('h2').textContent = '加入团队';
    join.querySelector('p').textContent = '正在读取邀请信息…';
    join.querySelector('button').textContent = '确认加入';
    fetch('/api/invitations/preview?' + new URLSearchParams({code: invite}), {credentials: 'same-origin'})
      .then(r => r.json()).then(p => {
        const who = p.inviter ? esc(p.inviter) + ' ' : '';
        if (p.ok && p.already_member) {
          join.querySelector('p').textContent = '你已在这个团队里，正在进入…';
          withBtn(join.querySelector('button'), async () => {
            try { const r = await accountApi('enter', {team_id: p.team_id}); keepInvite(''); enterToken(r.token); } catch (x) { error(x.message); }
          });
          return;
        }
        if (!p.ok) {
          join.querySelector('h2').textContent = '邀请链接用不了';
          join.querySelector('p').innerHTML = esc(p.error || '邀请链接无效') + (p.inviter ? `<br>邀请人：${esc(p.inviter)}` : '');
          join.querySelector('button').hidden = true;
          join.insertAdjacentHTML('beforeend', '<button type="button" class="btn ghost" data-wl-noinvite>不用邀请，自己创建团队</button>');
          join.querySelector('[data-wl-noinvite]').onclick = () => { keepInvite(''); root.dataset.sig = ''; showWelcome(); };
          return;
        }
        join.querySelector('h2').textContent = `加入「${p.team_name || '团队'}」`;
        join.querySelector('p').innerHTML = `${who}邀请你加入「${esc(p.team_name || '团队')}」${p.member_count ? ` · 现有 ${p.member_count} 名成员` : ''}`;
      }).catch(() => { join.querySelector('p').textContent = '读取邀请信息失败，可以直接点「确认加入」重试'; });
  }
  const first = root.querySelector(invite ? '[data-wl="join"] button' : '[data-wl="create"] input');
  setTimeout(() => first?.focus({preventScroll: true}), reduceMotion() ? 0 : 450);
}

/* ---------- 新手引导 ---------- */
const TOUR_STEP_KEY = 'ta:onboard';
const tourStepKey = () => `${TOUR_STEP_KEY}:${ME?.team_id || ''}:${ME?.id || ''}:${PROJECT_ID || ''}`;
const TOUR = {
  i: 0, steps: [], root: null, prevTab: null, prevFocus: null, raf: 0,
  resume() {
    const n = Number(localStorage.getItem(tourStepKey()));
    return Number.isInteger(n) && n > 0 ? n : 0;
  },
};
function tourSteps() {
  const admin = ME?.role === 'admin', research = typeof PROJECT_KIND !== 'undefined' && PROJECT_KIND === 'research';
  const at = (...list) => () => list.map(sel => document.querySelector(sel)).find(el => el?.getClientRects().length) || null;
  /* 固定 8 步，按一个项目从开始到交付的顺序讲；只定位常驻元素，找不到时居中显示，不切换页面 */
  return [
    {center: true, title: 'TeamAgent 能帮团队做什么',
      body: '写下目标，AI 把它拆成任务，按每个人的特长分工。能自动完成的交给 AI，需要判断的交给人，最后由人验收。',
      flow: ['写下目标', 'AI 分工', '人和 AI 执行', '验收交付']},
    {target: at('.project-bar'), title: '团队和项目',
      body: '在这里切换。一个团队可以同时做多个项目，任务、资料和对话各自分开。',
      points: ['团队：一起做事的人', '项目：一件要交付的事，例如一篇论文或一个网站']},
    {target: at('#materialsBtn', '.task-panel'), title: '先把要求和资料放进来',
      body: 'AI 分工、写作和回答问题时都会读这里的内容，写得越具体，结果越准。',
      points: ['题目、评分标准、截止时间', 'Word、PDF、Excel、PPT 等文件']},
    {target: research ? at('[data-px=plan]', '#research-workspace') : at('#plan', '#newTask', '.task-panel'), title: admin ? '让 AI 拆任务、分工' : '任务从哪里来',
      body: admin ? 'AI 根据目标、资料和成员特长，给出每项任务、负责人和先后顺序。不合适可以随时改。' : '负责人分工后，你的任务会出现在这里。你也可以自己新建一项。',
      points: admin ? ['还没加入的队友也能先登记，AI 会给他们留好任务'] : []},
    {target: at('#cols'), title: '看清每项任务的进展',
      body: '每行是一项任务：谁负责、做到哪一步、在等什么。点标题可以看说明、验收标准和操作。',
      points: ['AI 执行：由成员电脑上的 AI 完成', '人完成：需要你动手，做完后提交成果']},
    {target: at('#conversation'), title: '和队友、AI 一起讨论',
      body: '消息默认发给团队。把发送对象换成「云端 AI」，可以直接问项目进展或让它出主意。',
      points: ['遇到卡点时点「提问题」，会一直跟进到解决']},
    {target: at(research ? '#research-workspace' : '#delivery'), title: research ? '在论文工作区写作和定稿' : '在这里验收和取用成果',
      body: research ? '章节、文献、数据和图表都在这里。AI 可以先写初稿，核实和定稿由人完成。' : '文件、代码和团队经验都集中在成果区，可以预览、下载，也能查看每次提交。',
      points: ['AI 交付的内容，需要负责人审核通过才算完成']},
    {center: true, title: '可以开始了',
      body: '分工、讨论和验收用网页就够了。想让 AI 在你的电脑上写代码、跑实验，再安装电脑端。',
      points: ['以后可在「项目操作 → 新手引导」重新查看'],
      actions: [...(admin ? [['team', '邀请队友']] : []), ['connection', '连接我的电脑']]},
  ];
}
function startTour() {
  if (!ME || !O || TOUR.root || document.querySelector('dialog[open]')) return;
  document.querySelector('.top .compact-menu[open]')?.removeAttribute('open');
  TOUR.steps = tourSteps();
  const resumeAt = Math.min(TOUR.resume(), TOUR.steps.length - 1);
  localStorage.setItem('tm_tour', 'pending');
  TOUR.prevTab = localStorage.getItem('tm_task_view'); TOUR.prevFocus = document.activeElement;
  const root = TOUR.root = document.createElement('div');
  root.className = 'tour'; root.setAttribute('role', 'dialog'); root.setAttribute('aria-modal', 'true'); root.setAttribute('aria-labelledby', 'tourTitle');
  root.innerHTML = `<div class="tour-block"></div><div class="tour-spot" aria-hidden="true"></div>
    <div class="tour-card" tabindex="-1"><div class="tour-progress"><i></i></div>
      <div class="tour-meta"><span class="tour-count"></span><button type="button" class="tour-skip">跳过引导</button></div>
      <p class="tour-kicker"></p><h3 id="tourTitle"></h3><p class="tour-body"></p><div class="tour-extra"></div><div class="tour-actions"></div>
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
  requestAnimationFrame(() => { root.classList.add('in'); tourGo(resumeAt); });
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
  const step = TOUR.steps[i], root = TOUR.root, card = root.querySelector('.tour-card');
  TOUR.i = i;
  localStorage.setItem(tourStepKey(), String(i));
  document.dispatchEvent(new CustomEvent('tour:checkpoint', {detail: {step: i, total: TOUR.steps.length}}));
  const target = step.center ? null : step.target();
  const centered = step.center || !target;   // 第 09 段：找不到目标时居中显示，不跳过
  card.classList.add('swap');
  setTimeout(() => {
    root.classList.toggle('center', centered);
    root.querySelector('.tour-count').textContent = `${i + 1} / ${TOUR.steps.length}`;
    root.querySelector('.tour-kicker').textContent = step.kicker || '';
    root.querySelector('#tourTitle').textContent = step.title;
    root.querySelector('.tour-body').textContent = step.body;
    root.querySelector('.tour-extra').innerHTML = (step.flow ? `<ol class="tour-flow">${step.flow.map(x => `<li>${esc(x)}</li>`).join('')}</ol>` : '') +
      (step.points?.length ? `<ul class="tour-points">${step.points.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : '');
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
  localStorage.removeItem(tourStepKey());
  document.dispatchEvent(new CustomEvent('tour:checkpoint', {detail: {step: 0, total: TOUR.steps.length, state}}));
  removeEventListener('resize', tourFollow); removeEventListener('scroll', tourFollow, true); document.removeEventListener('keydown', tourKeys, true);
  root.classList.remove('in'); root.classList.add('out');
  document.body.classList.remove('touring');
  setTimeout(() => root.remove(), reduceMotion() ? 0 : 260);
  TOUR.root = null; TOUR.target = null;
  if (goTab) hubManage(goTab, true);
  else TOUR.prevFocus?.focus?.({preventScroll: true});   // 第 09 段：结束时不切换页面
  if (state === 'done' && !goTab) toast('引导已完成，可随时在“项目操作”中重新查看', 'ok');
}
$('tourStart').onclick = async () => {
  if (!O) return toast('团队数据加载完成后再查看引导', 'bad');
  localStorage.removeItem(gettingStartedKey());
  await gettingStarted();
  startTour();
};
/* 首次从欢迎页进入团队：仪表盘数据加载完成且没有弹窗遮挡时再自动开始引导 */
(function tourAuto() {
  if (localStorage.getItem('tm_tour') !== 'pending' || !TOKEN) return;
  if (!ME || !O || $('app').hidden || $('teamSetup')?.open || $('firstSteps')?.open || document.querySelector('dialog[open]')
      || localStorage.getItem(FIRST_STEPS_KEY) === ME.team_id) {
    return setTimeout(tourAuto, 500);
  }
  setTimeout(startTour, reduceMotion() ? 0 : 700);
})();

/* The checklist uses the current overview and budget already loaded by the dashboard. */
const gettingStartedKey = () => 'tm_gs_' + ME.team_id + ':' + PROJECT_ID;
async function gettingStarted() {
  if (!TOKEN || !ME?.team_id || !O) return;
  const closed = localStorage.getItem(gettingStartedKey()) === 'hidden';
  const admin = ME.role === 'admin', research = PROJECT_KIND === 'research';
  const budget = window.LAST_BUDGET, platform = budget?.platform;
  const modelReady = budget && (platform ? platform.mode === 'own' || !platform.disabled && platform.quota - platform.spent > 0.01 : budget.left > 0 || !budget.total);
  const devices = O.members.some(m => m.device_online || m.online), executors = O.members.some(m => m.online);
  const items = [
    ...(admin ? [
      {done: !!O.brief?.trim(), title:'填写项目目标', note: research ? '写下研究问题和预期成果' : '写下要实现的结果', action:'brief', button:'填写目标'},
      {done: modelReady, title:'确认模型可用', note:'查看团队模型和可用额度', action:'settings', button:'打开设置'},
      {done: O.tasks.length > 0, title:research?'规划论文与实验':'规划任务', note:'确认分工和验收标准', action:'plan', button:research?'前往论文':'前往任务'},
    ] : []),
    {done: executors, title: '打开电脑端（需要 AI 写代码或跑实验时）', note: devices ? '电脑端已连接，点「开始接单」后就能执行' : '只做人工任务可以跳过这一步', action:'download', button:'下载电脑端'},   // 第 08 段
  ];
  const done=items.filter(item=>item.done).length, next=items.find(item=>!item.done);
  if (!next) { $('getting-started')?.remove(); return; }   // 全部完成后整行消失
  let box = $('getting-started');
  if (!box) { box = document.createElement('section'); box.id = 'getting-started'; box.className = 'gs-panel workspace-anchor'; box.setAttribute('aria-label', '上手清单'); $('hub-main').before(box); }
  const invite=admin&&O.members.length===1;
  const signature=JSON.stringify([closed, done, items.length, next, invite, ME.team_id, PROJECT_ID]);
  if(box.dataset.sig===signature)return;
  box.dataset.sig=signature;
  box.innerHTML=`<div class="gs-head"><b>上手清单</b><span>${done} / ${items.length} 已完成</span>
    ${closed ? '' : `<div class="gs-next"><b>下一步 · ${esc(next.title)}</b><span>${esc(next.note)}</span><button type="button" class="btn ghost" data-gs="${next.action}">${next.button}</button></div>`}
    ${!closed&&invite?'<button type="button" class="wl-link" data-gs="team">邀请成员（可选）</button>':''}
    <button type="button" class="wl-link" data-gs-toggle aria-expanded="${!closed}">${closed?'展开上手清单':'收起'}</button></div>`;
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-gs],[data-gs-toggle]'); if (!b) return;
  if (b.hasAttribute('data-gs-toggle')) {
    if (localStorage.getItem(gettingStartedKey()) === 'hidden') localStorage.removeItem(gettingStartedKey());
    else localStorage.setItem(gettingStartedKey(), 'hidden');
    await gettingStarted();
    document.querySelector('[data-gs-toggle]')?.focus({preventScroll:true});
    return;
  }
  const action = b.dataset.gs;
  if (action === 'plan') return workspaceSection(PROJECT_KIND==='research'?'research-workspace':'project-tasks');
  if (action === 'brief') return openProjectSettings(true);
  if (action === 'download') { window.open('/download/teamagent/windows', '_blank', 'noopener'); return; }   // 第 08 段
  hubManage(action);
});
setInterval(() => { if(!document.hidden) gettingStarted().catch(() => {}); }, 20000);

/* ---------- 我的 AI 额度：赠送额度 + 本人的 TokenPay ----------
   费用跟人走：谁发起 AI 就用谁的额度。每位成员都能打开，不需要管理员权限。 */
const WALLET_BACK = {connected: '已连接 TokenPay，赠送额度用完后会自动使用。', denied: '你取消了授权，可以重新连接。',
  expired: '授权已超过 10 分钟，请重新连接。', failed: '没有完成连接，请重试；多次失败请稍后再试。'};
const WALLET_PERIOD = {month: '每月', week: '每周', day: '每天', total: '总额'};
const yuan2 = v => '¥' + Number(v || 0).toFixed(2);
async function openWallet({error = '', note = ''} = {}) {
  const dlg = $('walletDialog'); if (!dlg || !TOKEN) return;
  $('walletError').textContent = error; $('walletNote').textContent = note;
  if (!dlg.open) dlg.showModal();
  await loadWallet();
}
async function loadWallet() {
  const r = await api('/api/model-account');
  if (!r?.ok) { $('walletError').textContent = r?.error || '暂时读取不到额度，请稍后重试'; return; }
  const linked = !!r.tokenpay, usable = !!r.can_connect;
  $('walletCredit').textContent = r.need_account ? '你还没有用账号登录。绑定账号后可以使用赠送额度和 TokenPay。'
    : r.trial_expired ? '赠送额度已到期。'
    : r.trial_limit > 0 && r.trial_remaining <= 0 ? `赠送额度已用完（共 ${yuan2(r.trial_limit)}）。`
    : r.trial_limit > 0 ? `赠送额度剩余 ${yuan2(r.trial_remaining)}（共 ${yuan2(r.trial_limit)}），不过期，任何 AI 功能和 Agent 任务都能用。`
    : r.trial_available ? `你有一份 ${yuan2(r.trial_amount)} 的赠送额度可以领取。` : '你目前没有赠送额度。';
  $('walletClaimRow').hidden = !r.trial_available;
  for (const id of ['walletTopup', 'walletRefresh', 'walletDisconnect', 'walletTopupRow']) $(id).hidden = !linked;
  $('walletPoints').hidden = linked;
  $('walletOpts').hidden = !usable;
  $('walletConnect').hidden = !usable;
  $('walletConnect').textContent = linked ? '重新授权' : '连接 TokenPay';
  $('walletConnect').classList.toggle('ghost', linked);
  $('walletState').textContent = linked ? '已连接，正在读取余额…' : r.payer === 'credit' ? '建议提前连接：赠送额度用完后自动切换，进行中的任务不会中断。' : '连接后即可使用 AI。';
  if (!linked) return;
  const s = await api('/api/tokenpay/status');
  if (!s?.ok || !s.connected) { $('walletState').textContent = s?.error || '暂时读取不到 TokenPay 状态'; return; }
  const limit = s.limit ? `${WALLET_PERIOD[s.quota_period] || ''}限额 ${yuan2(s.limit)}` : '未设限额';
  $('walletState').textContent = [`已连接${s.key_tail ? `（Key 末四位 ${s.key_tail}）` : ''}`, s.balance != null ? `余额 ${yuan2(s.balance)}` : '', limit].filter(Boolean).join(' · ') + '。';
  if (s.error) $('walletError').textContent = s.error;
}
async function loadModelAccountBar() {
  const bar = $('modelAccountBar'); if (!bar || !TOKEN) return;
  const r = await api('/api/model-account');
  if (!r?.ok) { bar.hidden = true; return; }
  const until = r.grace_until ? new Date(r.grace_until * 1000).toLocaleDateString('zh-CN') : '';
  let text = '';
  if (r.banner) {
    text = {connect: `${r.message}。人工任务、对话和上传照常可用。`,
      wait: '你还没有绑定账号，暂时不能使用 AI。绑定账号后可以领取赠送额度；建任务、对话和上传照常可用。',
      grace: `请在 ${until} 前绑定账号，到期后将停止使用平台模型。`}[r.banner] || '';
  } else if (r.mode === 'platform_trial' && r.trial_limit > 0) {
    const left = Math.max(0, Number(r.trial_remaining ?? (r.trial_limit - (r.trial_spent || 0))));
    if (left / r.trial_limit <= 0.2) text = `赠送额度即将用完（剩余约 ¥${left.toFixed(2)}）。提前连接 TokenPay，用完后自动切换，任务不会中断。`;
  }
  if (!text) { bar.hidden = true; return; }
  $('modelAccountText').textContent = text;
  $('modelAccountConnect').hidden = !r.can_connect;
  bar.hidden = false;
}
if ($('walletDialog')) {
  $('walletClose').onclick = () => $('walletDialog').close();
  $('modelAccountConnect').onclick = () => openWallet().catch(() => {});
  $('s_wallet')?.addEventListener('click', () => openWallet().catch(() => {}));
  $('walletRefresh').onclick = e => withBtn(e.currentTarget, () => { $('walletError').textContent = ''; return loadWallet(); });
  $('walletClaim').onclick = e => withBtn(e.currentTarget, async () => {
    const r = await api('/api/model-account/platform-trial', {});
    $('walletError').textContent = r?.ok ? '' : r?.error || '暂时无法领取赠送额度';
    if (r?.ok) { toast('赠送额度已到账', 'ok'); await loadWallet(); loadModelAccountBar().catch(() => {}); }
  });
  $('walletConnect').onclick = e => withBtn(e.currentTarget, async () => {
    const raw = $('walletLimit').value.trim();
    const r = await api('/api/tokenpay/authorize', {limit: raw === '' ? null : Number(raw), quota_period: $('walletPeriod').value});
    if (!r?.ok) { $('walletError').textContent = r?.error || '无法发起授权，请稍后重试'; return; }
    $('walletError').textContent = '';
    $('walletNote').textContent = '正在前往 TokenDance 确认授权，10 分钟内有效…';
    location.href = r.url;
  });
  $('walletTopup').onclick = e => withBtn(e.currentTarget, async () => {
    const amount = Number($('walletAmount').value);
    if (!Number.isInteger(amount) || amount < 1 || amount > 100000) { $('walletError').textContent = '充值金额须为 1 至 100000 的整数'; return; }
    const win = window.open('', '_blank');
    const r = await api('/api/tokenpay/topup', {amount});
    if (!r?.ok) { win?.close(); $('walletError').textContent = r?.error || '创建充值会话失败'; return; }
    if (win) win.location = r.payment_url; else location.href = r.payment_url;
    $('walletError').textContent = '';
    $('walletNote').textContent = '已打开支付页面，付款完成后点「刷新余额」。';
  });
  $('walletDisconnect').onclick = e => withBtn(e.currentTarget, async () => {
    if (!confirm('断开后，赠送额度用完就不能再使用 AI。确定断开 TokenPay？')) return;
    const r = await api('/api/tokenpay/disconnect', {});
    $('walletError').textContent = r?.ok ? '' : r?.error || '断开失败，请重试';
    if (r?.ok) { $('walletNote').textContent = '已断开。如需彻底作废授权，请到 TokenDance 的「API 密钥」页删除对应的 Key。'; await loadWallet(); loadModelAccountBar().catch(() => {}); }
  });
}
(function walletAuto() {
  if (!TOKEN) return;
  if (!ME || $('app').hidden) return setTimeout(walletAuto, 400);
  const q = new URLSearchParams(location.search), st = q.get('tokenpay');
  if (WALLET_BACK[st] || location.hash === '#tokenpay') {
    q.delete('tokenpay');
    history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : ''));
    openWallet(st === 'connected' ? {note: WALLET_BACK[st]} : {error: WALLET_BACK[st] || ''}).catch(() => {});
  } else if (localStorage.getItem(FIRST_STEPS_KEY) === ME.team_id) {
    showFirstSteps();
  }
  seedTemplateTasks().catch(() => {});
  localStorage.removeItem('tm_team_setup');
  loadModelAccountBar().catch(() => {});
})();


/* ---------- 第 07 段：建团队后的第一步，以及第一次使用 AI 功能时的说明卡 ---------- */
async function showFirstSteps() {
  localStorage.removeItem(FIRST_STEPS_KEY);
  if (document.getElementById('firstSteps')) return;
  const r = await api('/api/model-account').catch(() => null);
  const trialOn = r?.ok && r.payer === 'credit';
  const amount = trialOn ? `${Number(r.trial_remaining).toFixed(2)} 元` : '';
  const d = document.createElement('dialog');
  d.className = 'usage-dialog team-setup-dialog'; d.id = 'firstSteps';
  d.innerHTML = trialOn
    ? `<div class="dh"><h2>团队建好了 · 可以直接使用 AI</h2></div><p>你有 ${amount} 赠送额度，不用配置 API Key，拆任务、AI 对话和 Agent 任务都能用。成员各用自己的额度，互不占用。</p><p class="sub">建议现在连接 TokenPay：额度用完后自动切换，任务不会中断。</p>
       <div class="row"><button class="btn" type="button" data-fs="task">添加第一项任务</button><button class="btn ghost" type="button" data-fs="wallet">连接 TokenPay</button><button class="btn ghost" type="button" data-fs="invite">邀请成员</button><button class="btn ghost" type="button" data-fs="close">直接进入</button></div>`
    : `<div class="dh"><h2>团队建好了</h2></div><p>先添加一项任务，或者邀请成员一起来。需要时随时可以开启 AI 协作。</p>
       <div class="row"><button class="btn" type="button" data-fs="task">添加第一项任务</button><button class="btn ghost" type="button" data-fs="invite">邀请成员</button><button class="btn ghost" type="button" data-fs="close">先随便看看</button></div>`;
  document.body.appendChild(d); d.showModal();
  const finish = () => { d.close(); d.remove(); };
  d.querySelector('[data-fs=close]').onclick = finish;
  d.querySelector('[data-fs=wallet]')?.addEventListener('click', () => { finish(); openWallet().catch(() => {}); });
  d.querySelector('[data-fs=task]').onclick = () => { finish(); if (typeof openHubNewTask === 'function') openHubNewTask(); };
  d.querySelector('[data-fs=invite]').onclick = () => { finish(); if (typeof hubManage === 'function') hubManage('team'); };
}
/* 所有 AI 入口先经过这里：本人有可用额度时直接执行 next；否则说明怎么开始使用 */
async function aiGate(next) {
  const r = await api('/api/model-account');
  if (!r?.ok || !r.blocked) return next();
  if (TOUR.root) endTour('skipped');
  const d = document.createElement('dialog');
  d.className = 'usage-dialog team-setup-dialog'; d.id = 'aiGate';
  d.innerHTML = r.trial_available
    ? `<div class="dh"><h2>开始使用 AI</h2></div><p>你有一份 ${Number(r.trial_amount).toFixed(0)} 元赠送额度可以领取，拆任务、AI 对话和 Agent 任务都能用，不过期。</p>
       <p class="bad" data-err role="alert"></p><div class="row"><button class="btn" type="button" data-g="claim">领取并继续</button><button class="btn ghost" type="button" data-g="close">先不用</button></div>`
    : `<div class="dh"><h2>${r.can_connect ? '连接 TokenPay 后继续' : '暂时不能使用 AI'}</h2></div><p>${esc(r.message)}。</p>
       <div class="row">${r.can_connect ? '<button class="btn" type="button" data-g="connect">连接 TokenPay</button>' : ''}<button class="btn ghost" type="button" data-g="close">知道了</button></div>`;
  document.body.appendChild(d); d.showModal();
  const done = () => { d.close(); d.remove(); };
  d.querySelector('[data-g=close]').onclick = done;
  d.querySelector('[data-g=connect]')?.addEventListener('click', () => { done(); openWallet().catch(() => {}); });
  d.querySelector('[data-g=claim]')?.addEventListener('click', e => withBtn(e.currentTarget, async () => {
    const c = await api('/api/model-account/platform-trial', {});
    if (!c?.ok) { d.querySelector('[data-err]').textContent = c?.error || '暂时无法领取赠送额度'; return; }
    done(); loadModelAccountBar().catch(() => {}); toast('赠送额度已到账', 'ok'); next();
  }));
}
window.aiGate = aiGate;


/* ---------- 第 09 段：欢迎页场景模板（静态示例任务，不调用模型） ---------- */
const TPL_KEY = 'tm_template_tasks';
const WL_TEMPLATES = {
  event: {label: '筹备一次活动', name: '活动筹备组', kind: 'general', brief: '筹备一次社团活动：确定时间地点、发布通知、准备物料，活动当天顺利进行。',
    tasks: [['确定活动时间和地点', '时间地点已确认并发到团队对话'], ['写活动通知', '通知包含时间、地点和报名方式'], ['准备物料清单', '列出物料、数量和负责人'], ['活动后总结', '写明参与人数和改进建议']]},
  doc: {label: '写一份方案或报告', name: '方案写作组', kind: 'general', brief: '完成一份方案或报告：确定提纲、分工写作、汇总定稿。',
    tasks: [['确定提纲', '提纲列出各章节和负责人'], ['收集资料', '资料上传到资料库并注明来源'], ['撰写初稿', '各章节初稿完成'], ['汇总定稿', '全文通读一遍，格式统一']]},
  web: {label: '做一个网页或小工具', name: '小工具开发组', kind: 'dev', brief: '做一个简单的网页或小工具：确定需求、做出页面、测试上线。',
    tasks: [['整理需求', '写清要做哪些功能', 'human'], ['画页面草图', '主要页面有草图', 'human'], ['完成第一版', '能在浏览器里打开使用', 'agent'], ['测试并修改', '列出的问题都已处理', 'agent']]},
};
async function seedTemplateTasks() {
  let m; try { m = JSON.parse(localStorage.getItem(TPL_KEY) || 'null'); } catch (_) { m = null; }
  if (!m || !ME || m.team !== ME.team_id) return;
  localStorage.removeItem(TPL_KEY);
  for (const item of (WL_TEMPLATES[m.tpl]?.tasks || [])) {
    const [title, criteria, mode] = item;
    if (mode === 'agent') {
      await api('/api/tasks', {title, accept: criteria, detail: '模板示例任务：打开电脑端后 AI 会自动领取执行，也可点任务改为人工完成。'}).catch(() => {});
    } else {
      await api('/api/human/tasks', {title, criteria, detail: '模板示例任务：可以直接点「让 AI 做」让网页 AI 起草初稿，或自己完成后点「提交成果」。', execution_mode: 'human'}).catch(() => {});
    }
  }
  SIG = ''; refresh().catch(() => {});
}
