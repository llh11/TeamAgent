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
      const items = data.items.filter(item => workspaceTodoKinds.has(item.kind) &&
        item.team_id === context.team && item.member_id === context.member);
      const confirmations = items.filter(item => item.kind === 'task_confirm' && item.project_id === context.project);
      const count = data.counts.total + data.counts.upcoming;
      const plan = data.plan?.items?.length ? `<section class="todo-plan" aria-label="今天建议先做"><h3>今天建议先做</h3><ol>${data.plan.items.map(x =>
        `<li><strong>${esc(x.title)}</strong><span>${esc([x.project, x.reason].filter(Boolean).join(' · '))}</span></li>`).join('')}</ol></section>` : '';
      const preps = data.twin?.preps?.length ? `<section class="todo-plan" aria-label="开工准备包"><h3>开工准备包</h3><ol>${data.twin.preps.map(x =>
        `<li><button type="button" class="btn button ghost" data-prep="${esc(x.project)}:${Number(x.task_id)}">任务 #${Number(x.task_id)} 的准备包</button></li>`).join('')}</ol></section>` : '';
      body.innerHTML = `${plan}${preps}${data.errors?.length ? '<p role="status">部分项目待办暂不可用。</p>' : ''}
        ${count > items.length ? `<p class="sub quiet">显示前 ${items.length} 项，共 ${count} 项。</p>` : ''}
        ${confirmations.length > 1 ? `<button type="button" class="btn button ghost" data-todo-batch>批量确认当前项目（${confirmations.length} 项）</button>` : ''}
        ${items.length ? '<ul class="workspace-todo-list">' + items.map((item, i) => `<li><button type="button" class="btn button ghost" data-todo-item="${i}">
          <strong>${esc(item.title)}</strong><span>${esc([item.project, item.label, item.overdue ? '已逾期' : ''].filter(Boolean).join(' · '))}</span>
          <span>${esc(item.action)}</span></button></li>`).join('') + '</ul>' : '<p>暂无待办。</p>'}`;
      body.querySelectorAll('[data-todo-item]').forEach(button => button.onclick = async () => {
        const item = items[Number(button.dataset.todoItem)];
        dialog.close();
        try { await open(item); }
        catch (error) { notice(error.message || '暂时无法打开待办'); }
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
