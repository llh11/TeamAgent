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
      ? `新团队可领取 ${Math.round(t.amount)} 元 AI 体验额度${t.days ? `（${Math.round(t.days)} 天内有效）` : ''}，不用 AI 也能正常分工和验收。`
      : '不用 AI 也能正常分工和验收；需要 AI 时连接自己的模型账户即可。';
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
    const sibs = [...el.parentElement.children].filter(x => x.classList.contains('reveal'));
    el.style.transitionDelay = Math.min(sibs.indexOf(el), 5) * 90 + 'ms';
    el.classList.add('in'); setTimeout(() => { el.style.transitionDelay = ''; }, 1600);
    el.querySelectorAll('[data-count]').forEach(count);
    if (el.id === 'stage') startBoard();
    if (el.classList.contains('term')) startTerm();
  };
  const io = new IntersectionObserver(es => es.forEach(e => {
    if (e.isIntersecting) revealEl(e.target);
  }), {threshold: .05, rootMargin: '0px'});
  $$('.reveal').forEach(el => io.observe(el));
  const revealAboveFold = () => $$('.reveal:not(.in)').forEach(el => {
    if (el.getBoundingClientRect().top < innerHeight + 40) revealEl(el);
  });

  /* 产品窗口：随滚动由倾斜变平；主张段落：随滚动逐字点亮 */
  const board = $('#board'), words = $('#words');
  const chars = [...words.textContent].map(ch => { const s = document.createElement('span'); s.textContent = ch; return s; });
  words.textContent = ''; chars.forEach(s => words.append(s));
  let ticking = false;
  const onFrame = () => {
    ticking = false;
    revealAboveFold();
    const vh = innerHeight, br = board.getBoundingClientRect();
    if (innerWidth <= 760) {
      board.style.transform = 'none';
    } else {
      const k = Math.min(1, Math.max(0, (vh - br.top) / (vh * .75)));
      board.style.setProperty('--tilt', (18 * (1 - k)).toFixed(2) + 'deg');
      board.style.transform = `rotateX(var(--tilt)) scale(${(.96 + .04 * k).toFixed(4)})`;
    }
    const wr = words.getBoundingClientRect(), p = Math.min(1, Math.max(0, (vh * .85 - wr.top) / (wr.height + vh * .35)));
    const n = Math.round(p * chars.length);
    chars.forEach((c, i) => c.classList.toggle('lit', i < n));
  };
  if (calm) { chars.forEach(c => c.classList.add('lit')); revealAboveFold(); }
  else {
    const schedule = () => { if (!ticking) { ticking = true; requestAnimationFrame(onFrame); } };
    addEventListener('scroll', schedule, {passive: true});
    addEventListener('resize', schedule, {passive: true});
    addEventListener('load', schedule, {once: true});
    addEventListener('hashchange', () => setTimeout(schedule, 60));
    addEventListener('keydown', e => { if (e.key === 'End' || e.key === 'PageDown') setTimeout(schedule, 80); });
    onFrame();
  }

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

  /* 卡片光斑跟随鼠标 */
  $$('.card').forEach(c => c.addEventListener('pointermove', e => {
    const r = c.getBoundingClientRect();
    c.style.setProperty('--mx', e.clientX - r.left + 'px'); c.style.setProperty('--my', e.clientY - r.top + 'px');
  }));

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
      ['经验库', '命中已验证策略「迁移脚本幂等校验」，耗时缩短 62%'],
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
      ['p', '$ '], ['c', 'teamctl skill', 1], ['n'],
      ['o', '技能已安装: ~/teamwork/.claude/skills/teamctl/SKILL.md'], ['n'], ['n'],
      ['p', '> '], ['c', '/teamctl 领任务开工', 1], ['n'],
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
      /* 第 09 段：以「筹备一次活动」为例：布置任务 → 成员提交 → 负责人验收 */
      {t: '注册账号', d: '点「免费创建团队」，填写用户名、昵称和至少 10 位密码。按提示完成图形验证、邮箱验证，阅读并同意协议后注册。', url: '/app',
        ui: `<div class="pv-tabs"><span>账号登录</span><span class="on">注册账号</span></div><div class="pv-h">1　账号资料</div><div class="pv-sub">用户名、昵称和至少 10 位密码</div><div class="pv-h">2　安全验证</div><div class="pv-sub">图形验证码、邮箱和邮件中的 6 位数字</div><span class="pv-btn">注册账号</span>`},
      {t: '创建团队', d: '选「筹备一次活动」模板，团队和几项示例任务一起建好。你是团队负责人。', url: '/app · 欢迎',
        ui: `<div class="pv-h">欢迎来到 TeamAgent</div><div class="pv-f"><label>团队名称</label><div class="pv-in" data-type="社团迎新晚会筹备组"></div></div><div class="pv-row"><span class="pv-btn">创建并进入</span><span class="pv-btn ghost">加入团队</span></div>`},
      {t: '布置任务', d: '在任务列表点「新建任务」，写清要做什么、谁来做、什么时候交。也可以点「AI 帮我拆任务」。', url: '/app · 任务',
        ui: `<img src="/s/img/home.png" alt="TeamAgent 工作台任务与对话实景" style="width:100%;border-radius:8px;border:1px solid rgba(15,23,42,.12);display:block;margin-bottom:8px">${task('林 订场地并确认时间', '截止 周五', 0, '待开始')}${task('周 写活动通知', '截止 周四', 0, '待开始')}`},
      {t: '邀请成员', d: '在「团队设置 → 成员与邀请」点「生成邀请链接」发给成员。每个链接 7 天有效、限一人使用。', url: '/app · 成员与邀请',
        ui: `<div class="pv-h">邀请成员</div><div class="pv-f"><label>邀请链接（7 天有效，限一人使用）</label><div class="pv-in" data-type="https://www.teamagents.top/#invite=Kq7v…x2Fd"></div></div><div class="pv-row"><span class="pv-btn">复制</span><span class="pv-sub">已邀请 3 人 · 2 人已加入</span></div>`},
      {t: '成员提交成果', d: '成员在「我的待办」里打开任务，写说明、传附件，点「提交成果」。', url: '/app · 我的待办',
        ui: `${task('周 写活动通知', '已提交 · 1 个附件', 100, '待审核')}${task('林 订场地并确认时间', '进行中', 60, '进行中')}`},
      {t: '负责人验收', d: '逐条核对验收标准，通过或退回修改。进度条实时更新。', url: '/app · 审核',
        ui: `${task('周 写活动通知', '验收 2/2 通过', 100, '已完成')}<div class="pv-row"><span class="pv-btn">通过</span><span class="pv-btn ghost">退回修改</span></div>`},
    ],
    member: [
      {t: '打开邀请链接', d: '点开管理员发来的链接，注册或登录账号后即加入团队。拿到成员登录码时，选择「成员登录码」进入。', url: '/#invite=…',
        ui: `<div class="pv-h">你被邀请加入「校园二手交易平台」</div><div class="pv-sub">登录或注册账号后自动加入，邀请链接限一人使用。</div><div class="pv-row"><span class="pv-btn">注册并加入</span><span class="pv-btn ghost">已有账号，登录</span></div>`},
      {t: '查看待办', d: '打开「我的待办」，找到分配给你的工作，核对要求和截止时间。', url: '/app · 我的待办',
        ui: '<div class="pv-h">我的待办</div><div class="pv-sub">整理报名通知　·　待提交</div><span class="pv-btn">查看任务</span>'},
      {t: '提交成果', d: '填写完成说明，按要求附上材料，提交给负责人验收。日常协作只需浏览器。', url:'/app · 任务',
        ui: '<div class="pv-h">提交成果</div><div class="pv-sub">招募通知已核对时间、地点与人数。</div><span class="pv-btn">提交成果</span>'},
      {t: '需要 AI 写代码时再装电脑端', d: '只做人工任务可以跳过。需要时在上手清单点「下载电脑端」，双击 TeamAgent.exe，用网站账号登录并选择团队。', url: '/app · 下载电脑端',
        ui: `<div class="pv-h">下载电脑端</div><span class="pv-btn">下载电脑端</span><div class="pv-term">${T('o', '打开 TeamAgent.exe')}\n${T('g', '登录后选择你的团队')}</div>`},
      {t: '启动 TeamAgent 电脑端', d: '双击桌面上的 TeamAgent 图标，登录后选择团队，点击「开始接单」。电脑端在线后，AI 开始协助执行。', url: 'TeamAgent 电脑端',
        ui: `<img class="pv-icon" src="/s/brand.svg" alt=""><div class="pv-h">TeamAgent 电脑端</div><div class="pv-sub">只在你的电脑上运行，登录信息不离开本机。</div><div class="pv-row"><span class="pv-btn">开始接单</span><span class="pv-ok">电脑端在线 · 可接任务</span></div>`},
      {t: '自动开工，按需协同', d: 'AI 助手自动领任务、写代码、自测、提交并汇报进度。需要你本人处理的事，会以人员任务或问题卡片出现在团队对话里。', url: 'TeamAgent · 任务',
        ui: `${task('许 发布与聊天页', 'web/pages/chat/', 72, '进行中')}<div class="pv-term">${T('o', '写入 web/pages/chat/index.vue (+214)')}\n${T('o', 'npm run test')}  ${T('g', '✓ 12 passed')}\n${T('o', 'push --task 7')}  ${T('g', '✓ accepted 3 files')}</div><div class="pv-ok">问题 #12 已由 林 的 AI 助手答复</div>`},
    ],
    claude: [
      {t: '先完成成员安装', d: '按“我被邀请加入”的前两步安装客户端，得到 <code>teamctl</code> 命令和已登录的工作目录。', url: '~/teamwork',
        ui: `<div class="pv-term">${T('p', '$ ')}teamctl status\n${T('o', '团队：校园二手交易平台  ·  我：许（成员）')}\n${T('o', '任务 9 个：已完成 3 · 进行中 4 · 待开始 2')}\n${T('o', '额度：¥12.40 / ¥50.00')}</div>`},
      {t: '安装 Claude Code 技能', d: '在终端运行 <code>teamctl skill</code> 装到工作目录；加 <code>--global</code> 则所有项目都能用。安装程序也会自动执行这一步。', url: '~/teamwork',
        ui: `<div class="pv-term">${T('p', '$ ')}teamctl skill\n${T('g', '技能已安装: ~/teamwork/.claude/skills/teamctl/SKILL.md')}\n${T('o', '在 Claude Code 里输入 /teamctl，或直接说「领任务开工」即可使用。')}</div>`},
      {t: '让 Claude 领任务开工', d: '在工作目录打开 Claude Code，输入 <code>/teamctl</code> 或“领任务开工”。它会按规范领取任务、只改自己的文件、自测、提交并汇报。', url: '~/teamwork — Claude Code',
        ui: `<div class="pv-term">${T('p', '&gt; ')}/teamctl 领任务开工\n${T('o', '● teamctl next → #7 发布与聊天页')}\n${T('o', '● 写入 web/pages/chat/ · 自测通过')}\n${T('o', '● teamctl push --task 7')}  ${T('g', '✓ r131')}\n${T('o', '● teamctl done 7')}  ${T('g', '✓ 验收 4/4')}</div>`},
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
    if (!calm && guideSeen) timer = setTimeout(() => { if (!guide.classList.contains('paused')) show(cur + 1, true); else show(cur, true); }, DUR);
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

  /* ---------- 滚动进度、光标光斑、磁吸按钮、卡片倾斜 ---------- */
  const bar = $('#progress');
  const prog = () => { const h = document.documentElement.scrollHeight - innerHeight; bar.style.transform = `scaleX(${h > 0 ? scrollY / h : 0})`; };
  addEventListener('scroll', prog, {passive: true}); prog();
  const fine = matchMedia('(pointer: fine)').matches;
  if (fine && !calm) {
    const spot = $('#spot');
    addEventListener('pointermove', e => { spot.classList.add('on'); spot.style.transform = `translate3d(${e.clientX}px,${e.clientY}px,0)`; }, {passive: true});
    document.addEventListener('pointerleave', () => spot.classList.remove('on'));
    $$('.btn-primary, .btn-lg').forEach(b => {
      b.addEventListener('pointermove', e => { const r = b.getBoundingClientRect(); b.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * .18}px,${(e.clientY - r.top - r.height / 2) * .28}px)`; });
      b.addEventListener('pointerleave', () => { b.style.transform = ''; });
    });
    $$('.card, .t-item, .pg').forEach(c => {
      c.classList.add('tilt');
      c.addEventListener('pointermove', e => { const r = c.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
        c.style.transform = `perspective(900px) rotateX(${(-y * 5).toFixed(2)}deg) rotateY(${(x * 6).toFixed(2)}deg) translateZ(0)`; });
      c.addEventListener('pointerleave', () => { c.style.transform = ''; });
    });
  }
})();
