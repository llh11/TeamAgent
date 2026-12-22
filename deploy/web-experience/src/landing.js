/* TeamAgent 宣传页交互：协作网络画布、进场动画、计数、工作台与终端演示。无外部依赖。 */
/* 旧链接兼容：邀请链接 /#invite=… 直接进入工作台（不再支持把令牌放在链接里登录） */
(function () {
  var h = location.hash;
  if (/(?:^#|[#&])invite=/.test(h)) location.replace('/app' + h);
})();
(() => {
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches||navigator.connection?.saveData===true;
  const limited = (navigator.hardwareConcurrency || 8)<=4 || innerWidth<650;
  document.documentElement.classList.add('ta-loaded');
  let warmed=false;
  function warm(ev){
    if(warmed||navigator.connection?.saveData||!ev.target.closest?.('a[href^="/app"]')||!/^\/app(?:\?|$)/.test(ev.target.closest('a').getAttribute('href')))return;
    warmed=true;
    const link=document.createElement('link');
    link.rel='prefetch';link.as='document';link.href=ev.target.closest('a').href;
    document.head.append(link);
  }
  document.addEventListener('pointerover',warm,{passive:true});
  document.addEventListener('focusin',warm);

  /* 已登录的访客：入口改成“进入我的工作台” */
  if ((()=>{try{return localStorage.getItem('tm_token') || localStorage.getItem('tm_entry')==='account'}catch{return false}})())
    $$('[data-enter]').forEach(a => { a.firstChild.textContent = a.classList.contains('btn-sm') ? '我的工作台' : '进入我的工作台'; });

  /* 第 09 段：体验额度说明按站点配置动态显示，接口失败时不显示 */
  fetch('/api/site/trial', {credentials: 'same-origin'}).then(r => r.json()).then(t => {
    const el = $('#trialLine'); if (!el || !t || !t.ok) return;
    el.textContent = t.enabled && !t.capped
      ? `新用户注册即送 ${Math.round(t.amount)} 元 AI 额度，不过期，Agent 任务也能用。`
      : '不用 AI 也能正常分工和验收；需要 AI 时连接自己的 TokenPay 即可。';
    el.hidden = false;
  }).catch(() => {});

  /* 导航滚动态 */
  const nav = $('#nav'), onScroll = () => nav.classList.toggle('scrolled', scrollY > 24);
  addEventListener('scroll', onScroll, {passive: true}); onScroll();

  /* 进场 + 计数 */
  let boardOn = false, termOn = false;
  const count = el => {
    const end = +el.dataset.count, suf = el.dataset.suffix || '', t0 = performance.now(), dur = 1400;
    if (calm || !end) { el.textContent = end + suf; return; }
    const step = t => { const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3); el.textContent = Math.round(end * e) + suf; if (k < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  };
  const revealEl = el => {
    if (el.classList.contains('in')) return;
    io.unobserve(el);
    el.classList.add('in');
    el.querySelectorAll('[data-count]').forEach(count);
    if (el.id === 'stage') startBoard();
    if (el.classList.contains('term')) startTerm();
  };
  const io = new IntersectionObserver(es => es.forEach(e => {
    if (e.isIntersecting) revealEl(e.target);
  }), {threshold: .05, rootMargin: '0px'});
  $$('.reveal').forEach(el => io.observe(el));

  /* 实时统计：访问量、访客、注册账号与团队数，每分钟刷新 */
  const fmt = n => Math.round(n).toLocaleString('zh-CN'), shown = new WeakMap();
  const roll = (el, to) => {
    const from = shown.get(el) || 0; shown.set(el, to);
    if (calm || from === to) { el.textContent = fmt(to); return; }
    const t0 = performance.now(), dur = from ? 900 : 1600;
    const step = t => { const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 4); el.textContent = fmt(from + (to - from) * e); if (k < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  };
  const loadStats = async () => {
    try {
      const r = await fetch('/api/public/stats', {cache: 'no-store'}), d = await r.json();
      if (!d.ok) return;
      $$('[data-k]').forEach(el => { if (typeof d[el.dataset.k] === 'number') roll(el, d[el.dataset.k]); });
      $('#liveLine').hidden = false;
      $('#statsAt').textContent = new Date(d.updated * 1000).toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit'});
    } catch (_) { /* 统计不可用时保持隐藏，不影响页面 */ }
  };
  loadStats(); setInterval(()=>{if(!document.hidden&&navigator.onLine)loadStats()},60000);

  /* 复制命令 */
  $$('[data-copy]').forEach(b => b.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); } catch (_) {
      const t = document.createElement('textarea'); t.value = b.dataset.copy; document.body.append(t); t.select(); document.execCommand('copy'); t.remove();
    }
    b.textContent = '已复制'; b.classList.add('done'); setTimeout(() => { b.textContent = '复制'; b.classList.remove('done'); }, 1600);
  }));

  /* ---------- 协作网络画布：中心云端节点与成员节点之间流动的任务包 ---------- */
  const cv = $('#net'), ctx = cv.getContext('2d');
  let W = 0, H = 0, nodes = [], packets = [], dpr = 1, mouse = {x: -1e4, y: -1e4};
  const COLORS = ['200,212,240', '157,184,255', '97,219,197', '200,212,240'];
  function layout() {
    dpr = Math.min(devicePixelRatio || 1, limited?1.25:2);
    const r = cv.getBoundingClientRect(); W = r.width; H = r.height;
    cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.round(Math.min(56, W * H / 30000));
    nodes = Array.from({length: n}, (_, i) => ({
      x: Math.random() * W, y: Math.random() * H, vx: (Math.random() - .5) * .22, vy: (Math.random() - .5) * .22,
      r: i < 6 ? 3.2 : 1.2 + Math.random() * 1.4, hub: i < 6, c: COLORS[i % 4]
    }));
  }
  let lastFrame=0;
  function frame(time=0) {
    if(running&&(document.hidden||document.getElementById('visit18')?.open||time-lastFrame<(limited?32:15))){
      requestAnimationFrame(frame);return;
    }
    lastFrame=time;
    ctx.clearRect(0, 0, W, H);
    const L = 150;
    for (const a of nodes) {
      a.x += a.vx; a.y += a.vy;
      if (a.x < 0 || a.x > W) a.vx *= -1; if (a.y < 0 || a.y > H) a.vy *= -1;
      const dx = a.x - mouse.x, dy = a.y - mouse.y, d = Math.hypot(dx, dy);
      if (d < 120) { a.x += dx / d * .6; a.y += dy / d * .6; }
    }
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i], b = nodes[j], d = Math.hypot(a.x - b.x, a.y - b.y);
      if (d > L) continue;
      ctx.strokeStyle = `rgba(190,205,240,${(1 - d / L) * (a.hub || b.hub ? .22 : .08)})`; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      if ((a.hub || b.hub) && packets.length < 26 && Math.random() < .004) packets.push({a, b, t: 0, c: a.c});
    }
    for (const n of nodes) {
      if (n.hub) { const g = ctx.createRadialGradient(n.x, n.y, 0, n.x, n.y, 18); g.addColorStop(0, `rgba(${n.c},.45)`); g.addColorStop(1, `rgba(${n.c},0)`); ctx.fillStyle = g; ctx.beginPath(); ctx.arc(n.x, n.y, 18, 0, 7); ctx.fill(); }
      ctx.fillStyle = `rgba(${n.c},${n.hub ? .9 : .4})`; ctx.beginPath(); ctx.arc(n.x, n.y, n.r, 0, 7); ctx.fill();
    }
    packets = packets.filter(p => {
      p.t += .012; if (p.t >= 1 || Math.hypot(p.a.x - p.b.x, p.a.y - p.b.y) > L) return false;
      const x = p.a.x + (p.b.x - p.a.x) * p.t, y = p.a.y + (p.b.y - p.a.y) * p.t;
      ctx.fillStyle = `rgba(${p.c},.95)`; ctx.shadowColor = `rgba(${p.c},1)`; ctx.shadowBlur = 10;
      ctx.beginPath(); ctx.arc(x, y, 2.2, 0, 7); ctx.fill(); ctx.shadowBlur = 0; return true;
    });
    if (running) requestAnimationFrame(frame);
  }
  let running = false;
  layout(); addEventListener('resize', () => { clearTimeout(layout.t); layout.t = setTimeout(layout, 150); });
  cv.parentElement.addEventListener('pointermove', e => { const r = cv.getBoundingClientRect(); mouse = {x: e.clientX - r.left, y: e.clientY - r.top}; });
  cv.parentElement.addEventListener('pointerleave', () => { mouse = {x: -1e4, y: -1e4}; });
  if (calm) { frame(); } else {
    new IntersectionObserver(([e]) => { const was = running; running = e.isIntersecting; if (running && !was) requestAnimationFrame(frame); }).observe(cv);
  }

  /* ---------- 工作台演示 ---------- */
  function startBoard() {
    if (boardOn) return; boardOn = true;
    const items = $$('#boardTasks li'), bars = items.map(li => li.querySelector('.bar i'));
    const pct = $('#mPct'), cost = $('#mCost'), log = $('#boardLog'), clock = $('#boardClock');
    const vals = items.map(li => +li.dataset.p * .55);
    const paint = () => {
      bars.forEach((b, i) => { b.style.width = vals[i] + '%'; });
      pct.textContent = Math.round(vals.reduce((s, v) => s + v, 0) / vals.length);
      items.forEach((li, i) => { const em = li.querySelector('em'); if (vals[i] >= 100) { em.textContent = '已完成'; em.className = 'ok'; } });
    };
    requestAnimationFrame(paint);
    const lines = [
      ['主动感知', '周 的数据模型已验收，自动唤醒 许 的联调任务 #7'],
      ['负责人确认', '陈 补充了商品详情交互边界，交由本地 Agent 精细执行'],
      ['团队记忆', '命中历史决策「金额统一用分」，避免跨端返工'],
      ['林 的 Agent', '写入 backend/orders/api.py · 自测 4/4 通过'],
      ['经验库', '找到上次用过的「迁移脚本幂等校验」，直接复用'],
      ['主动提醒', '前置审批已通过，已自动推送至相关成员待办'],
      ['陈 的 Agent', '答复问题 #12 · 已同步写入团队共享记忆'],
      ['自愈调度', '预计完成时间按实测速度动态校准为 01:52']
    ];
    let li = 0, c = 3.12, sec = 2 * 3600 + 47 * 60 + 13;
    const push = () => {
      const [who, what] = lines[li++ % lines.length], d = document.createElement('div');
      d.innerHTML = `<b>${who}</b>${what}`; log.append(d); while (log.children.length > 4) log.firstChild.remove();
    };
    push(); push(); push();
    if (calm) return;
    setInterval(() => {
      vals.forEach((v, i) => { if (v < 100) vals[i] = Math.min(100, v + Math.random() * 7); });
      if (vals.every(v => v >= 100)) vals.forEach((_, i) => { vals[i] = 20 + Math.random() * 30; items[i].querySelector('em').textContent = '进行中'; items[i].querySelector('em').className = ''; });
      c += Math.random() * .18; cost.textContent = c.toFixed(2); paint(); push();
    }, 2200);
    setInterval(() => { sec = Math.max(0, sec - 1); const h = sec / 3600 | 0, m = sec / 60 % 60 | 0, s = sec % 60; clock.textContent = `剩余 ${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`; }, 1000);
  }

  /* ---------- 终端演示 ---------- */
  function startTerm() {
    if (termOn) return; termOn = true;
    const el = $('#term');
    const script = [
      ['p', '$ '], ['c', 'teamctl setup', 1], ['n'],
      ['o', '已写入 .claude/skills/teamctl/SKILL.md（Claude Code）'], ['n'], ['n'],
      ['p', '> '], ['c', '领任务开工', 1], ['n'],
      ['b', '● '], ['o', 'teamctl next'], ['n'],
      ['o', '  #7 前端 · 发布与聊天页   owns: web/pages/chat/'], ['n'],
      ['b', '● '], ['o', '写入 web/pages/chat/index.vue (+214)'], ['n'],
      ['b', '● '], ['o', 'npm run test  '], ['g', '✓ 12 passed'], ['n'],
      ['b', '● '], ['o', 'teamctl push --task 7 -m "聊天页与消息列表"'], ['n'],
      ['g', '  ✓ accepted 3 files · r131'], ['n'],
      ['b', '● '], ['o', 'teamctl done 7 --note "验收 4/4 通过"'], ['n'],
      ['y', '  → 下一个任务 #9 已就绪'], ['n']
    ];
    const render = parts => { el.innerHTML = parts.map(([k, t]) => k === 'n' ? '\n' : `<span class="${k}">${t.replace(/&/g, '&amp;').replace(/</g, '&lt;')}</span>`).join('') + '<span class="cur"></span>'; };
    if (calm) { render(script); return; }
    let i = 0, ch = 0, out = [];
    const tick = () => {
      if (i >= script.length) { setTimeout(() => { i = 0; ch = 0; out = []; tick(); }, 5200); return; }
      const [k, t, typed] = script[i];
      if (typed) {
        ch++; out[i] = [k, t.slice(0, ch)]; render(out);
        if (ch < t.length) return setTimeout(tick, 55 + Math.random() * 60);
        ch = 0; i++; return setTimeout(tick, 420);
      }
      out[i] = [k, t || '']; i++; render(out); setTimeout(tick, k === 'n' ? 90 : 160);
    };
    tick();
  }

  /* ---------- 快速上手：按角色分步引导，右侧同步展示界面示意 ---------- */
  const T = (k, s) => `<span class="${k}">${s}</span>`;
  const task = (t, own, w, st) => `<div class="pv-task"><span class="av">${t[0]}</span><div><p>${t.slice(2)}</p><small>${own}</small><div class="bar"><i style="--w:${w}%"></i></div></div><em class="${st === '已完成' ? 'ok' : ''}">${st}</em></div>`;
  const GUIDE = {
    admin: [
      {t: '写下要做的事', d: '选一个场景，写目标、要求和截止时间，把题目、数据、模板一起上传。', url: '/app · 新建团队',
        ui: `<div class="pv-tabs"><span class="on">数学建模</span><span>软件研发</span><span>活动筹备</span></div><div class="pv-f"><label>想完成什么</label><div class="pv-in" data-type="三天内完成共享单车调度题，提交论文和代码"></div></div><div class="pv-sub">赛题.pdf · 骑行数据.xlsx 已上传</div>`},
      {t: '写清谁擅长什么', d: '点选自己的特长，再登记队友。队友还没注册也没关系，AI 会给他们留好任务。', url: '/app · 谁来做',
        ui: `<div class="pv-h">我擅长</div><div class="pv-sub">数学建模、优化算法</div><div class="pv-h">还有谁一起</div><div class="pv-sub">编程手：Python、数据处理</div><div class="pv-sub">论文手：论文写作、LaTeX</div>`},
      {t: 'AI 分工', d: 'AI 读完资料，按特长拆任务并写明原因和验收标准。不合适可以直接改负责人。', url: '/app · 任务',
        ui: `${task('你 建立调度模型', '擅长数学建模', 0, '待开始')}${task('编 清洗数据并求解', '擅长 Python', 0, '待开始')}${task('论 撰写论文初稿', '擅长论文写作', 0, '待开始')}`},
      {t: '邀请队友接手', d: '把专属邀请发给队友，对方加入后直接看到留给自己的任务。', url: '/app · 成员与邀请',
        ui: `<div class="pv-h">编程手</div><div class="pv-row"><span class="pv-btn">复制 TA 的邀请</span><span class="pv-sub">待加入 · 已留 1 项任务</span></div>`},
      {t: '验收成果', d: '逐条核对标准，通过或退回修改，AI 的产出也要过这一关。', url: '/app · 审核',
        ui: `${task('论 撰写论文初稿', '待验收 · 1 个附件', 100, '待审核')}<div class="pv-row"><span class="pv-btn">通过</span><span class="pv-btn ghost">退回修改</span></div>`},
    ],
    member: [
      {t: '打开邀请链接', d: '点开管理员发来的链接，注册或登录账号后即加入团队。拿到成员登录码时，选择「成员登录码」进入。', url: '/#invite=…',
        ui: `<div class="pv-h">你被邀请加入「校园二手交易平台」</div><div class="pv-sub">登录或注册账号后自动加入，邀请链接限一人使用。</div><div class="pv-row"><span class="pv-btn">注册并加入</span><span class="pv-btn ghost">已有账号，登录</span></div>`},
      {t: '查看待办', d: '打开「我的待办」，找到分配给你的工作，核对要求和截止时间。', url: '/app · 我的待办',
        ui: '<div class="pv-h">我的待办</div><div class="pv-sub">整理报名通知　·　待提交</div><span class="pv-btn">查看任务</span>'},
      {t: '提交成果', d: '填写完成说明，按要求附上材料，提交给负责人验收。日常协作只需浏览器。', url:'/app · 任务',
        ui: '<div class="pv-h">提交成果</div><div class="pv-sub">招募通知已核对时间、地点与人数。</div><span class="pv-btn">提交成果</span>'},
      {t: '需要 AI 写代码时再连接电脑', d: '只做人工任务可以跳过。Windows 双击 TeamAgent.exe 登录，macOS 和 Linux 用一行命令安装 teamctl。', url: '/connect',
        ui: `<div class="pv-h">连接我的电脑</div><div class="pv-term">${T('p', '$ ')}teamctl login\n${T('g', '已在浏览器确认，登录成功')}</div>`},
    ],
    claude: [
      {t: '安装并登录', d: 'Windows 桌面端自带 <code>teamctl</code>；macOS 和 Linux 用一行命令安装。登录在浏览器里确认，不用复制登录码。', url: '终端',
        ui: `<div class="pv-term">${T('p', '$ ')}teamctl login\n${T('o', '请在浏览器确认登录，核对代码：KRTM-7XQ4')}\n${T('g', '登录成功')}</div>`},
      {t: '教会你的 Agent', d: '<code>teamctl setup</code> 自动识别 Claude Code、Codex、Gemini CLI、Cursor 等，写入同一份协作规范。', url: '终端',
        ui: `<div class="pv-term">${T('p', '$ ')}teamctl setup\n${T('g', '已写入 .claude/skills/teamctl/SKILL.md（Claude Code）')}\n${T('g', '已写入 AGENTS.md（Codex、Cursor）')}</div>`},
      {t: '领任务开工', d: '运行 <code>teamctl run</code> 持续接单，或在 Agent 里说「领任务开工」自己盯着做。', url: '终端',
        ui: `<div class="pv-term">${T('p', '$ ')}teamctl run --agent claude\n${T('o', '#7 聊天页与消息列表 → claude')}\n${T('o', '已提交 3 个文件')}\n${T('g', '#7 已提交，等待审核')}</div>`},
    ],
  };
  const guide = $('.guide'), stepsEl = $('#steps'), pvBody = $('#pvBody'), pvUrl = $('#pvUrl');
  let role = 'admin', cur = 0, timer = null, typeTimer = null, guideSeen = false;
  const DUR = 6500;
  const typeIn = () => {
    clearTimeout(typeTimer);
    const els = [...pvBody.querySelectorAll('[data-type]')];
    if (calm) { els.forEach(e => { e.textContent = e.dataset.type; }); return; }
    let i = 0, ch = 0;
    const step = () => {
      const e = els[i]; if (!e) return;
      e.classList.add('typing'); e.textContent = e.dataset.type.slice(0, ++ch);
      if (ch >= e.dataset.type.length) { e.classList.remove('typing'); i++; ch = 0; typeTimer = setTimeout(step, 260); }
      else typeTimer = setTimeout(step, 22 + Math.random() * 30);
    };
    typeTimer = setTimeout(step, 380);
  };
  const show = (i, auto) => {
    const list = GUIDE[role]; cur = (i + list.length) % list.length;
    [...stepsEl.children].forEach((li, k) => { li.classList.toggle('on', k === cur); li.setAttribute('aria-current', k === cur ? 'step' : 'false'); });
    const s = list[cur];
    pvUrl.textContent = s.url.startsWith('/') ? location.host + s.url : s.url;
    pvBody.innerHTML = s.ui; typeIn();
    const tick = stepsEl.children[cur].querySelector('.tick'); tick.style.animation = 'none'; void tick.offsetWidth; tick.style.animation = '';
    clearTimeout(timer);
  };
  const setRole = r => {
    role = r;
    $$('.role').forEach(b => { const on = b.dataset.role === r; b.classList.toggle('on', on); b.setAttribute('aria-selected', on); });
    stepsEl.innerHTML = GUIDE[r].map(s => `<li tabindex="0" style="--dur:${DUR}ms"><b>${s.t}</b><p>${s.d}</p><span class="tick"></span></li>`).join('');
    show(0);
  };
  $$('.role').forEach(b => b.addEventListener('click', () => setRole(b.dataset.role)));
  stepsEl.addEventListener('click', e => { const li = e.target.closest('li'); if (li) show([...stepsEl.children].indexOf(li)); });
  stepsEl.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { const li = e.target.closest('li'); if (li) { e.preventDefault(); show([...stepsEl.children].indexOf(li)); } } });
  guide.addEventListener('pointerenter', () => guide.classList.add('paused'));
  guide.addEventListener('pointerleave', () => { guide.classList.remove('paused'); show(cur); });
  new IntersectionObserver(([e]) => { if (e.isIntersecting && !guideSeen) { guideSeen = true; show(cur); } }, {threshold: .3}).observe(guide);
  setRole('admin');

})();
