/* 规划监看: 轮询 /api/jobs/<id>/stream，显示阶段时间线、模型实时输出、速度和已解析任务数。依赖 app.js 里的 $ api esc toast。 */
let MON = {id: 0, off: 0, text: '', timer: null, resolve: null, t0: 0, lastChars: 0, lastTs: 0, speed: 0, fails: 0};
const KIND_NAME = {plan: 'AI 帮我拆任务', replan: '重新安排', dispatch: '重新安排'};
const fmtDur = s => { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };

function openMonitor(on) {
  $('mondrawer').classList.toggle('on', on); $('veil').classList.toggle('on', on);
  if (on) { $('drawer').classList.remove('on'); $('mydrawer').classList.remove('on'); }
}
$('monbtn').onclick = async () => {
  openMonitor(true);
  if (MON.id && MON.timer) return;           // 正在监看，不重置
  const r = await api('/api/jobs/latest?kind=plan,replan,dispatch');
  if (r.job_id) watchJob(r.job_id); else $('monsum').textContent = '还没有规划或调度记录。点「AI 帮我拆任务」开始。';
};
$('monclose').onclick = () => openMonitor(false);
$('veil').addEventListener('click', () => openMonitor(false));
document.addEventListener('keydown', e => { if (e.key === 'Escape') openMonitor(false); });

function renderMonitor(d) {
  const j = d.job, run = j.state === 'running', failed = j.state === 'failed';
  const start = j.created_at, end = run ? d.now : (j.finished_at || d.now);
  const pill = $('monstate');
  pill.textContent = run ? '进行中' : failed ? '失败' : '已完成';
  pill.className = 'pill ' + (run ? 'run' : failed ? 'bad' : 'ok');
  const kn = KIND_NAME[j.kind] || j.kind;
  $('monretry').hidden = !failed || !ME || ME.role !== 'admin' || !['plan','replan'].includes(j.kind);
  $('monretry').dataset.kind = j.kind;
  $('monsum').textContent = `${kn} #${j.id}`;
  $('montitle').textContent = j.kind === 'dispatch' ? '规划进度' : '规划进度';
  $('mon_el').textContent = fmtDur(end - start);
  $('mon_ch').textContent = d.chars.toLocaleString();
  $('mon_th').textContent = d.think_chars.toLocaleString();
  const now = performance.now();
  if (MON.lastTs && d.chars >= MON.lastChars && now > MON.lastTs) {
    const inst = (d.chars - MON.lastChars) / ((now - MON.lastTs) / 1000);
    MON.speed = MON.speed ? MON.speed * 0.6 + inst * 0.4 : inst;
  }
  MON.lastChars = d.chars; MON.lastTs = now;
  $('mon_sp').textContent = run ? Math.round(MON.speed) : '-';
  const full = MON.text;
  $('mon_tk').textContent = (full.match(/"key"\s*:/g) || []).length;

  const st = d.stages, endTs = j.finished_at || d.now;
  let h = st.map((s, i) => {
    const next = st[i + 1] ? st[i + 1].ts : endTs, last = i === st.length - 1;
    const cls = last ? (run ? 'cur' : failed ? 'err' : 'done') : 'done';
    return `<li class="${cls}"><span>${esc(s.stage)}${last && failed ? '（出错）' : ''}</span><time>${fmtDur(next - s.ts)}</time></li>`;
  }).join('');
  if (!st.length) h = run ? '<li class="cur"><span>排队中</span><time></time></li>' : '';
  $('mon_stages').innerHTML = h;

  const note = $('mon_note');
  if (failed) { note.textContent = '失败原因：' + ((j.result || {}).error || '未知'); note.className = 'monnote bad'; }
  else if (run && d.stage === '等待模型响应') {
    const wait = d.now - (st.length ? st[st.length - 1].ts : start);
    note.textContent = wait > 20 ? `已等待 ${Math.round(wait)} 秒还没收到内容：模型可能在先思考，或模型服务较慢。` : '';
    note.className = 'monnote sub';
  } else if (!run && j.state === 'done') { const r = j.result || {}; note.textContent = j.kind === 'dispatch' ? (r.note || r.summary || (typeof r.moved === 'number' ? `已调整 ${r.moved} 个任务` : 'AI 调度完成')) : `已生成 ${r.tasks != null ? r.tasks : 0} 个任务`; note.className = 'monnote sub'; }
  else { note.textContent = ''; note.className = 'monnote sub'; }

  const out = $('mon_out');
  if (full) {
    out.textContent = full;
    if ($('mon_follow').checked) out.scrollTop = out.scrollHeight;
  } else if (!run && failed) out.textContent = '（模型没有返回任何内容）';
}

/* 监看一个后台任务直到结束，返回最终 job，可替代 waitJob。
   被新的监看取代时：清掉旧定时器，并让旧 Promise 以 null 结束(调用方会退回 waitJob)，绝不悬挂。
   offset 一律用服务器返回的 next(Unicode 码点数)，不能用 JS 的 d.text.length(UTF-16 单元)。 */
function watchJob(jid) {
  if (MON.timer) clearTimeout(MON.timer);
  if (MON.resolve) { const old = MON.resolve; MON.resolve = null; old(null); }
  const mine = {id: jid, off: 0, text: '', timer: null, resolve: null, t0: Date.now(), lastChars: 0, lastTs: 0, speed: 0, fails: 0};
  MON = mine;
  $('mon_out').textContent = '等待模型输出…';
  return new Promise(resolve => {
    mine.resolve = resolve;
    const done = v => { if (mine.timer) { clearTimeout(mine.timer); mine.timer = null; } if (mine.resolve) { mine.resolve = null; resolve(v); } };
    const poll = async () => {
      mine.timer = null;
      if (MON !== mine) return done(null);   // 被新的监看取代
      let d;
      try { d = await api(`/api/jobs/${jid}/stream?offset=${mine.off}`); }
      catch (e) {
        if (MON !== mine) return done(null);
        if (e && e.status === 401) return done(null);
        if (++mine.fails >= 20) return done(null);          // 连续失败太久，交给调用方的 waitJob 兜底
        mine.timer = setTimeout(poll, 3000); return;
      }
      if (MON !== mine) return done(null);
      mine.fails = 0;
      if (!d.ok) return done(null);
      if (d.chars < mine.off) { mine.off = 0; mine.text = ''; }      // 服务端文本变短(被重置)，重新取
      else {
        mine.text += d.text;
        mine.off = typeof d.next === 'number' ? d.next : d.offset + [...d.text].length;   // 兜底也按码点数算
      }
      renderMonitor(d);
      if (d.job.state === 'running') mine.timer = setTimeout(poll, 1000);
      else done(d.job);
    };
    poll();
  });
}
