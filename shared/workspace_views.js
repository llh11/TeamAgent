function focusWorkspaceSection(section) {
  const heading = [...section.querySelectorAll('h1,h2,h3')].find(el => el.getClientRects().length) || section;
  heading.tabIndex = -1;
  heading.dataset.workspaceFocus = section.id;
  heading.focus({preventScroll: true});
}

function workspaceSection(id, focus = true) {
  const section = document.getElementById(id);
  if (!section?.getClientRects().length) return false;
  if (focus) focusWorkspaceSection(section);
  section.scrollIntoView({block: 'start', behavior: 'instant'});
  return true;
}

function installWorkspaceNavigation(header, allowed) {
  const resize = () => document.documentElement.style.setProperty('--workspace-offset', Math.ceil(header.offsetHeight + 10) + 'px');
  new ResizeObserver(resize).observe(header);
  resize();
  function jump() {
    const id = location.hash.slice(1);
    if (allowed.includes(id)) {
      resize();
      workspaceSection(id, false);
    }
  }
  addEventListener('hashchange', jump);
  header.addEventListener('click', e => {
    const link = e.target.closest('[data-workspace-section]');
    if (!link || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const id = link.hash.slice(1);
    resize();
    if (allowed.includes(id) && workspaceSection(id)) {
      e.preventDefault();
      if (location.hash !== link.hash) {
        history.pushState(null, '', link.hash);
        dispatchEvent(new HashChangeEvent('hashchange'));
      }
    }
  });
  return jump;
}

const workspaceTodoKinds = new Set(['task_confirm', 'human_task', 'human_review', 'agent_result', 'upcoming',
  'issue', 'issue_confirm', 'paper_review', 'contract', 'agent_stuck']);

/* 待办计数：actionable 与首屏「需要我处理」（hub/tasks.py _my_todo_count）同口径，不含 upcoming */
function workspaceTodoCounts(items) {
  const list = (items || []).filter(item => workspaceTodoKinds.has(item.kind));
  const upcoming = list.filter(item => item.kind === 'upcoming').length;
  return {actionable: list.length - upcoming, upcoming, total: list.length};
}

/* 今天建议先做 → 待办：先按 key（项目:类型:编号）精确匹配，再按同项目同标题，最后才模糊匹配 */
function workspacePlanMatch(p, items) {
  if (!p) return null;
  const list = items || [];
  return (p.key && list.find(it => it.key === p.key)) ||
    list.find(it => it.title === p.title && (!p.project || it.project === p.project)) ||
    list.find(it => it.title && p.title && it.title.includes(p.title)) || null;
}

async function resolveWorkspaceTodo(item, scope, read) {
  if (!scope || item.team_id !== scope.team || item.member_id !== scope.member || item.project_id !== scope.project ||
      !workspaceTodoKinds.has(item.kind) || !Number.isSafeInteger(item.id) || item.id <= 0) {
    throw Error('当前账号或项目与这项待办不匹配');
  }
  const fresh = await read('/api/me/todo?target=' + encodeURIComponent(item.kind + ':' + item.id));
  if (fresh.team_id !== scope.team || fresh.me?.id !== scope.member || fresh.project_id !== scope.project ||
      fresh.item?.kind !== item.kind || fresh.item?.id !== item.id || fresh.item?.project_id !== scope.project ||
      fresh.item?.team_id !== scope.team || fresh.item?.member_id !== scope.member) {
    throw Error('当前账号或项目与这项待办不匹配');
  }
  return fresh.item;
}

function installWorkspaceTodo({scope, read, open, batch, notice, esc}) {
  const dialog = document.createElement('dialog');
  dialog.className = 'workspace-todo';
  dialog.setAttribute('aria-labelledby', 'workspace-todo-title');
  dialog.innerHTML = '<div class="workspace-todo-head"><h2 id="workspace-todo-title">我的待办</h2><button type="button" class="btn button ghost" data-todo-close>关闭</button></div><div data-todo-body></div>';
  document.body.appendChild(dialog);
  const body = dialog.querySelector('[data-todo-body]');
  let serial = 0, trigger;
  dialog.querySelector('[data-todo-close]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    if (!dialog.open) { serial++; trigger?.focus({preventScroll: true}); }
  });

  async function load() {
    const cursor = ++serial, context = scope();
    body.innerHTML = '<p role="status">正在读取我的待办…</p>';
    try {
      const data = await read('/api/me/todo');
      const current = scope();
      if (!dialog.open || cursor !== serial) return;
      if (!context || current?.team !== context.team || current.member !== context.member || current.project !== context.project ||
          data.team_id !== context.team || data.me?.id !== context.member || data.project_id !== context.project) {
        throw Error('工作区已切换，请重新打开我的待办');
      }
      const allItems = data.items.filter(item => workspaceTodoKinds.has(item.kind) &&
        item.team_id === context.team && item.member_id === context.member);
      const curItems = allItems.filter(item => item.project_id === context.project);
      /* 计数口径与首屏「需要我处理」一致：不含「即将到期」，后者单独标注 */
      const scopeLabel = list => { const c = workspaceTodoCounts(list); return c.actionable + (c.upcoming ? ` · 即将到期 ${c.upcoming}` : ''); };
      let scopeMode = 'current';
      let queryText = '', kindFilter = '', groupDupes = true, isComposing = false;

      const openOne = async item => {
        dialog.close();
        try { await open(item); }
        catch (error) { notice(error.message || '暂时无法打开待办'); }
      };

      const confirmations = curItems.filter(item => item.kind === 'task_confirm');
      const count = data.counts.total + data.counts.upcoming;
      const plan = data.plan?.items?.length ? `<section class="todo-plan" aria-label="今天建议先做"><h3>今天建议先做</h3><ol>${data.plan.items.map((x, idx) =>
        `<li><button type="button" class="btn button ghost" data-plan-idx="${idx}"><strong>${esc(x.title)}</strong><span>${esc([x.project, x.reason].filter(Boolean).join(' · '))}</span></button></li>`).join('')}</ol></section>` : '';
      const preps = data.twin?.preps?.length ? `<section class="todo-plan" aria-label="开工准备包"><h3>开工准备包</h3><ol>${data.twin.preps.map(x =>
        `<li><button type="button" class="btn button ghost" data-prep="${esc(x.project)}:${Number(x.task_id)}">任务 #${Number(x.task_id)} 的准备包</button></li>`).join('')}</ol></section>` : '';
      const kindNames = {task_confirm: '分工确认', human_task: '人员任务', human_review: '待审核', agent_result: 'Agent成果', issue: '待答复问题', issue_confirm: '问题确认', paper_review: '论文审核', contract: '前提约定', agent_stuck: '卡住任务', upcoming: '即将到期'};
      const allKinds = [...new Set(allItems.map(i => i.kind))];

      body.innerHTML = `<div class="hx-filters" role="tablist" aria-label="待办范围" style="margin-bottom:8px">
          <button type="button" role="tab" class="hx-chip on" aria-selected="true" data-todo-scope="current">当前项目（${scopeLabel(curItems)}）</button>
          <button type="button" role="tab" class="hx-chip" aria-selected="false" data-todo-scope="all">全团队（${scopeLabel(allItems)}）</button>
        </div>
        ${plan}${preps}${data.errors?.length ? '<p role="status">部分项目待办暂不可用。</p>' : ''}
        ${count > allItems.length ? `<p class="sub quiet">显示前 ${allItems.length} 项，共 ${count} 项。</p>` : ''}
        <div class="hx-bar" style="margin:8px 0">
          <input type="search" data-todo-q placeholder="按标题、项目或任务号搜索" value="" aria-label="搜索待办">
          ${allKinds.length > 1 ? `<select data-todo-kind aria-label="按类型筛选"><option value="">全部类型</option>${allKinds.map(k => `<option value="${esc(k)}">${esc(kindNames[k] || k)}</option>`).join('')}</select>` : ''}
          <label class="hx-inline"><input type="checkbox" data-todo-group checked> 合并同任务问题</label>
        </div>
        ${confirmations.length > 1 ? `<button type="button" class="btn button ghost" data-todo-batch>批量确认当前项目（${confirmations.length} 项）</button>` : ''}
        <div data-todo-list-host></div>`;

      const listHost = body.querySelector('[data-todo-list-host]');
      const updateScopeTabs = () => {
        body.querySelectorAll('[data-todo-scope]').forEach(btn => {
          const active = btn.dataset.todoScope === scopeMode;
          btn.classList.toggle('on', active);
          btn.setAttribute('aria-selected', String(active));
        });
      };

      const renderList = () => {
        updateScopeTabs();
        const base = scopeMode === 'current' ? curItems : allItems;
        const q = queryText.trim().toLowerCase();
        const filtered = base.filter(item => {
          if (kindFilter && item.kind !== kindFilter) return false;
          if (q && !`${item.title || ''} ${item.project || ''} ${item.label || ''} ${item.action || ''} #${item.id || ''}`.toLowerCase().includes(q)) return false;
          return true;
        });

        // Group repeated issues referencing the same task (#123) when groupDupes is on
        const renderEntries = [];
        const issueGroups = new Map();
        filtered.forEach(item => {
          const m = groupDupes && (item.kind === 'issue' || item.kind === 'issue_confirm') && String(item.title || '').match(/#(\d+)/);
          if (m) {
            const gkey = `${item.project_id}:${m[1]}`;
            if (!issueGroups.has(gkey)) {
              const grp = {isGroup: true, taskNo: m[1], project: item.project, items: []};
              issueGroups.set(gkey, grp);
              renderEntries.push(grp);
            }
            issueGroups.get(gkey).items.push(item);
          } else {
            renderEntries.push({isGroup: false, item});
          }
        });

        listHost.innerHTML = renderEntries.length ? '<ul class="workspace-todo-list">' + renderEntries.map(entry => {
          if (entry.isGroup && entry.items.length > 1) {
            return `<li><details class="todo-plan"><summary><strong>任务 #${esc(entry.taskNo)} 相关问题（${entry.items.length} 条）</strong> <span class="sub quiet">${esc(entry.project || '')}</span></summary><ul class="workspace-todo-list">${entry.items.map(it => {
              const idx = allItems.indexOf(it);
              return `<li><button type="button" class="btn button ghost" data-todo-item="${idx}"><strong>${esc(it.title)}</strong><span>${esc([it.label, it.overdue ? '已逾期' : ''].filter(Boolean).join(' · '))}</span><span>${esc(it.action)}</span></button></li>`;
            }).join('')}</ul></details></li>`;
          }
          const it = entry.isGroup ? entry.items[0] : entry.item;
          const idx = allItems.indexOf(it);
          return `<li><button type="button" class="btn button ghost" data-todo-item="${idx}"><strong>${esc(it.title)}</strong><span>${esc([it.project, it.label, it.overdue ? '已逾期' : ''].filter(Boolean).join(' · '))}</span><span>${esc(it.action)}</span></button></li>`;
        }).join('') + '</ul>' : (base.length ? '<p class="sub quiet">没有符合筛选条件的待办。</p>' : (scopeMode === 'current' && allItems.length ? `<p class="sub quiet">当前项目暂无待办，团队内其他项目共有 ${allItems.length} 项待办。<button type="button" class="hx-link" data-todo-scope-jump="all">查看全团队待办</button></p>` : '<p>暂无待办。</p>'));

        listHost.querySelector('[data-todo-scope-jump]')?.addEventListener('click', () => { scopeMode = 'all'; renderList(); });
        listHost.querySelectorAll('[data-todo-item]').forEach(button => button.onclick = () => openOne(allItems[Number(button.dataset.todoItem)]));
      };

      body.querySelectorAll('[data-todo-scope]').forEach(btn => btn.onclick = () => { scopeMode = btn.dataset.todoScope; renderList(); });
      const qInput = body.querySelector('[data-todo-q]');
      if (qInput) {
        qInput.addEventListener('compositionstart', () => { isComposing = true; });
        qInput.addEventListener('compositionend', () => { isComposing = false; queryText = qInput.value; renderList(); });
        qInput.addEventListener('input', e => { if (isComposing || e.isComposing) return; queryText = qInput.value; renderList(); });
      }
      body.querySelector('[data-todo-kind]')?.addEventListener('change', e => { kindFilter = e.target.value; renderList(); });
      body.querySelector('[data-todo-group]')?.addEventListener('change', e => { groupDupes = e.target.checked; renderList(); });
      body.querySelectorAll('[data-plan-idx]').forEach(btn => btn.onclick = async () => {
        const p = data.plan?.items?.[Number(btn.dataset.planIdx)];
        if (!p) return;
        const matched = workspacePlanMatch(p, allItems);
        if (matched) return openOne(matched);
        if (p.link && typeof location !== 'undefined' && /^\/app\?/.test(p.link) && location.pathname === '/app') { dialog.close(); location.assign(p.link); return; }
        notice('未在当前待办中找到对应项，请在下方列表查看');
      });
      body.querySelector('[data-todo-batch]')?.addEventListener('click', () => {
        body.innerHTML = `<form><h3>确认放行 ${confirmations.length} 项分工</h3>
          <p>项目 ${esc(confirmations[0].project)}。确认后，对应任务可按项目规则开始执行。</p>
          <ol class="workspace-todo-list">${confirmations.map(item => `<li>#${item.id} ${esc(item.title)}</li>`).join('')}</ol>
          <div class="workspace-todo-actions"><button type="submit" class="btn button primary">确认放行</button><button type="button" class="btn button ghost" data-back>返回待办</button></div>
          <p role="alert"></p></form>`;
        body.querySelector('[data-back]').onclick = load;
        body.querySelector('form').onsubmit = async e => {
          e.preventDefault();
          const button = e.target.querySelector('[type=submit]');
          if (button.disabled) return;
          button.disabled = true;
          try {
            const now = scope();
            if (now?.team !== context.team || now.member !== context.member || now.project !== context.project) throw Error('工作区已切换，请重新确认清单');
            const result = await batch(confirmations.map(item => item.id));
            notice(`已确认 ${result.confirmed} 项分工`, 'ok');
            if (dialog.open) await load();
          } catch (error) { e.target.querySelector('[role=alert]').textContent = error.message; }
          finally { button.disabled = false; }
        };
        body.querySelector('[data-back]').focus();
      });
      renderList();
    } catch (error) {
      if (!dialog.open || cursor !== serial) return;
      body.innerHTML = `<p role="alert">${esc(error.message || '暂时无法读取待办')}</p><button type="button" class="btn button ghost">重试</button>`;
      body.querySelector('button').onclick = load;
    }
  }
  document.addEventListener('click', e => {
    const button = e.target.closest('[data-workspace-todo]');
    if (!button || button.disabled || dialog.open) return;
    trigger = button;
    dialog.showModal();
    load();
  });
}

/* 第 08 步：与网页一致，按「任务视图 / 交付 / 团队设置」三组显示；原分页编号与深链接不变。 */
const TOOL_GROUPS = [['任务视图', ['activity', 'humans', 'orch', 'schedule']], ['交付', ['library', 'code', 'project-tools', 'engine', 'forge', 'memory']],
  ['团队设置', ['team', 'usage', 'connection', 'design', 'settings']]];
function toolGroupOf(id) { return (TOOL_GROUPS.find(([, ids]) => ids.includes(id)) || ['其他'])[0]; }
function toolGroupsHtml(tabs, tabHtml) {
  const groups = [...TOOL_GROUPS.map(([label]) => label), '其他'].map(label => [label, tabs.filter(t => toolGroupOf(t[0]) === label)]).filter(([, list]) => list.length);
  return groups.map(([label, list]) => `<div class="tool-group" role="presentation" data-tool-group="${label}"><span class="tool-group-label" aria-hidden="true">${label}</span>${list.map(tabHtml).join('')}</div>`).join('');
}
