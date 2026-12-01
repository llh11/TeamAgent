/* Team calendar editor, using the configured vision/multimodal model directly for schedule images. */
const weekdays = {mon:'周一', tue:'周二', wed:'周三', thu:'周四', fri:'周五', sat:'周六', sun:'周日'};
let scheduleView = null, schedulePoll = null, scheduleLoad = 0, scheduleEditRev = 0;
const scheduleStatus = message => { $('scheduleStatus').textContent = message; };
const scheduleDate = new Intl.DateTimeFormat('zh-CN', {
  timeZone:'Asia/Shanghai', year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', hour12:false
});
const scheduleTime = ts => scheduleDate.format(ts * 1000);
function scheduleCaption(task, now = serverNow()) {
  if (task.schedule_issue) return task.schedule_issue;
  if (!task.planned_start || !task.planned_end) return '';
  const label = task.status === 'todo' && now >= task.planned_end ? '时段已过' : '计划';
  return `${label} ${scheduleTime(task.planned_start)} 至 ${scheduleTime(task.planned_end)}`;
}
function scheduleLabel(task) {
  const text = scheduleCaption(task);
  return text ? `<span class="schedule-slot${task.schedule_issue || text.startsWith('时段已过') ? ' bad' : ''}">${esc(text)}</span>` : '';
}

function addScheduleRule(rule = {day:'mon', start:'09:00', end:'10:00', kind:'free'}) {
  const list = $('scheduleRules');
  if (list.children.length >= 100) { scheduleStatus('最多 100 个时段'); return; }
  const row = document.createElement('div');
  row.className = 'schedule-rule';
  row.innerHTML = `<label>日期 <select data-rule-day>
    ${Object.entries(weekdays).map(([k, name]) => `<option value="${k}">${name} · 每周</option>`).join('')}
    <option value="date">指定日期</option></select></label>
    <input aria-label="具体日期" data-rule-date type="date">
    <label>从 <input data-rule-start type="time" required></label>
    <label>到 <input data-rule-end type="text" inputmode="text" maxlength="5" pattern="[0-9]{2}:[0-9]{2}" placeholder="18:00" required></label>
    <select data-rule-kind aria-label="时段状态"><option value="free">可用</option><option value="busy">忙碌</option></select>
    <button class="btn ghost" type="button">移除</button>`;
  const day = row.querySelector('[data-rule-day]'), date = row.querySelector('[data-rule-date]');
  day.value = Object.hasOwn(weekdays, rule.day) ? rule.day : 'date';
  date.value = day.value === 'date' ? rule.day : $('scheduleReference').value;
  const showDate = () => { date.hidden = day.value !== 'date'; date.required = !date.hidden; };
  day.onchange = showDate;
  showDate();
  row.querySelector('[data-rule-start]').value = rule.start;
  row.querySelector('[data-rule-end]').value = rule.end;
  row.querySelector('[data-rule-kind]').value = rule.kind;
  row.querySelector('button').onclick = () => { row.remove(); scheduleEditRev++; };
  list.append(row);
}

function editSchedule(data) {
  $('scheduleDefault').value = data.default_available ? 'free' : 'busy';
  $('scheduleRules').replaceChildren();
  data.rules.forEach(addScheduleRule);
  $('scheduleNotes').replaceChildren(...(data.notes || []).map(note => {
    const li = document.createElement('li'); li.textContent = note; return li;
  }));
}

const scheduleTarget = () => $('scheduleMember').value;
const schedulePath = (tail, member = scheduleTarget()) => '/api/schedules' + tail + (member ? '?member=' + encodeURIComponent(member) : '');
function stopSchedulePoll() { clearTimeout(schedulePoll); schedulePoll = null; }
function openInitialSchedule() {
  if (!scheduleLoad) openSchedule();
}
async function openSchedule() {
  stopSchedulePoll();
  const key = ++scheduleLoad, member = scheduleTarget();
  $('scheduleEditor').inert = true; $('scheduleImport').inert = true;
  try {
    const r = await api(schedulePath('', member));
    if (key !== scheduleLoad) return;
    if (!r.ok) throw new Error(r.error);
    scheduleView = r;
    $('scheduleMemberLabel').hidden = !r.admin;
    $('scheduleMember').replaceChildren(...r.members.map(m => new Option(m.id === r.me ? m.name + '（我）' : m.name, m.id, false, m.id === +(member || r.me))));
    $('scheduleApply').hidden = !r.admin || PROJECT_KIND === 'research';
    $('scheduleVision').hidden = !r.admin;
    $('scheduleVisionModel').value = r.vision_model || '';
    $('scheduleReference').value ||= r.today;
    $('scheduleSaved').textContent = r.updated ? '已保存于 ' + scheduleTime(r.updated) : '尚未设置日程';
    editSchedule(r.calendar);
    scheduleEditRev = 0;
    scheduleStatus('');
    $('scheduleEditor').inert = false; $('scheduleImport').inert = false;
    showImport(r.draft, key, scheduleEditRev);
  } catch (err) { if (key === scheduleLoad) scheduleStatus(err.message); }
}

function showImport(draft, key, startRev = scheduleEditRev) {
  if (!draft) return;
  const btn = $('scheduleImport').querySelector('button');
  btn.disabled = draft.state === 'running';
  if (draft.state === 'done') {
    if (scheduleEditRev !== startRev) {
      if (!confirm('等待 AI 提取期间你已手工修改了日程。是否用 AI 提取的草稿覆盖当前未保存的修改？')) {
        scheduleStatus('已保留你的手工修改；如需应用 AI 草稿，请重新点击「AI 提取时段」。');
        return;
      }
    }
    editSchedule(draft.result);
    scheduleEditRev++;
    scheduleStatus('已载入 AI 提取的草稿，请核对起止时间，再确认保存。草稿会替换当前时段。');
  } else if (draft.state === 'failed') {
    scheduleStatus(draft.result.error);
  } else {
    scheduleStatus('AI 正在提取时段…');
    schedulePoll = setTimeout(async () => {
      if (key !== scheduleLoad || !$('manage-schedule').open) return;
      try {
        const r = await api(schedulePath(''));
        if (key !== scheduleLoad) return;
        if (!r.ok || !r.draft) { btn.disabled = false; scheduleStatus(r.error || '已结束本次提取'); return; }
        showImport(r.draft, key, startRev);
      } catch (err) {
        btn.disabled = false; scheduleStatus(err.message);
      }
    }, 1300);
  }
}

$('scheduleMember').onchange = () => {
  $('scheduleText').value = ''; $('scheduleImage').value = '';
  $('scheduleImport').querySelector('button').disabled = false;
  openSchedule();
};
$('scheduleEditor').addEventListener('input', () => { scheduleEditRev++; });
$('scheduleEditor').addEventListener('change', () => { scheduleEditRev++; });
$('scheduleAdd').onclick = () => { addScheduleRule(); scheduleEditRev++; };
$('scheduleRestore').onclick = () => {
  if (scheduleView) { editSchedule(scheduleView.calendar); scheduleEditRev++; scheduleStatus('已恢复已保存的时段'); }
};
$('scheduleText').addEventListener('paste', event => {
  const img = [...(event.clipboardData?.files || [])].find(f => /^image\/(png|jpeg|webp)$/.test(f.type));
  if (!img) return;
  event.preventDefault();
  const files = new DataTransfer(); files.items.add(img); $('scheduleImage').files = files.files;
});
$('scheduleImport').onsubmit = async e => {
  e.preventDefault();
  const btn = e.submitter, key = scheduleLoad, startRev = scheduleEditRev;
  const form = new FormData(e.target), image = $('scheduleImage').files[0], path = schedulePath('/import');
  if (!String(form.get('text')).trim() && !image) { scheduleStatus('请输入文字或上传日程图片'); return; }
  if (image?.size > 4 * 1024 * 1024) { scheduleStatus('日程图片最大 4 MB'); return; }
  try {
    await withBtn(btn, async () => {
      if (key !== scheduleLoad) return;
      const response = await fetch(path, {method:'POST', headers:{Authorization:'Bearer ' + TOKEN, 'X-Project-ID':PROJECT_ID}, body:form});
      const txt = await response.text();
      let r = null;
      try { r = txt ? JSON.parse(txt) : null; } catch (_) {}
      if (!response.ok || !r?.ok) throw new Error(r?.error || ('日程导入失败 (' + response.status + ')'));
    });
    if (key === scheduleLoad) showImport({state:'running'}, key, startRev);
  } catch (err) { if (key === scheduleLoad) scheduleStatus(err.message); }
};
$('scheduleEditor').onsubmit = e => {
  e.preventDefault();
  const key = scheduleLoad;
  withBtn(e.submitter, async () => {
    const rules = [...$('scheduleRules').children].map(row => {
      const value = k => row.querySelector('[data-rule-' + k + ']').value;
      return {day:value('day') === 'date' ? value('date') : value('day'), start:value('start'), end:value('end'), kind:value('kind')};
    });
    try {
      const r = await api(schedulePath(''), {rules, default_available:$('scheduleDefault').value === 'free', expected:scheduleView.updated});
      if (!r.ok) throw new Error(r.error);
      if (key === scheduleLoad) { await openSchedule(); scheduleStatus('日程已保存。下一次 AI 规划或手动重排将采用这些时段。'); }
    } catch (err) { if (key === scheduleLoad) scheduleStatus(err.message); }
  });
};
$('scheduleVisionForm').onsubmit = e => {
  e.preventDefault();
  withBtn(e.submitter, async () => {
    try {
      const model = $('scheduleVisionModel').value.trim(), r = await api('/api/schedules/settings', {model});
      if (!r.ok) throw new Error(r.error);
      scheduleView.vision_model = model;
      scheduleStatus(model ? '已保存图片模型' : '已保存，留空时将直接使用默认/规划模型解读图片');
    } catch (err) { scheduleStatus(err.message); }
  });
};
$('scheduleApply').onclick = e => withBtn(e.currentTarget, async () => {
  try {
    const r = await api('/api/schedules/apply', {});
    if (!r.ok) throw new Error(r.error);
    scheduleStatus(r.uses_calendar ? `已排期 ${r.scheduled} 项，${r.conflict_count} 项需要调整。可在任务清单查看起止时间和冲突。`
      : '当前团队没有已确认的日程，已恢复按原规则领取任务。');
    $('scheduleNotes').replaceChildren(...r.conflicts.map(t => {
      const li = document.createElement('li'); li.textContent = t.title + ' · ' + t.issue; return li;
    }));
    await refresh();
  } catch (err) { scheduleStatus(err.message); }
});
