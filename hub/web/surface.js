/* Product dual-line workspace differentiation (Dev vs Research vs Unified) — strictly lazy-loaded */
(function () {
  function detectSurface() {
    const q = new URLSearchParams(location.search).get('surface');
    if (q === 'dev' || q === 'research' || q === 'unified') return q;
    const h = (location.hostname || '').toLowerCase();
    if (h.startsWith('dev.')) return 'dev';
    if (h.startsWith('research.')) return 'research';
    return 'unified';
  }

  const SURFACE = detectSurface();
  window.TEAMAGENT_SURFACE = SURFACE;
  document.body.dataset.surface = SURFACE;

  const META = {
    dev: {
      brand: 'TeamAgent Dev',
      title: 'TeamAgent Dev · 研发协作版',
      kicker: 'TEAMAGENT DEV · 研发控制平面',
      headline: '多智能体并行编码，Git 记录与站内验收一体化。',
      copy: '连接 Claude Code / Cursor / Codex，按文件所有权与前提约定并行开发、外部状态同步与站内交付。',
      wsTitle: '研发协作工作台',
    },
    research: {
      brand: 'TeamAgent Research',
      title: 'TeamAgent Research · 科研协作版',
      kicker: 'TEAMAGENT RESEARCH · 课题组科研工作台',
      headline: '真实文献核验，多人防编造写作与可复现交付。',
      copy: '对接 Crossref/arXiv、逐句引用核验、实验快照哈希溯源，一键导出 LaTeX 与可复现容器包。',
      wsTitle: '科研协作工作台',
    },
    unified: {
      brand: 'TeamAgent',
      title: 'TeamAgent · 协作中台',
      kicker: 'TEAMAGENT WORKSPACE',
      headline: '让协作，持续进化。',
      copy: '连接团队、执行任务，积累下一次可用的经验。',
      wsTitle: '工作台',
    },
  }[SURFACE];

  document.title = META.title;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function applyBranding() {
    const kicker = document.querySelector('#login .login-kicker');
    const lh1 = document.querySelector('#login h1');
    const lcopy = document.querySelector('#login .login-copy');
    if (kicker) kicker.textContent = META.kicker;
    if (lh1) lh1.textContent = META.headline;
    if (lcopy) lcopy.textContent = META.copy;

    const wsTitle = document.getElementById('workspace-title');
    if (wsTitle && SURFACE !== 'unified') wsTitle.textContent = META.wsTitle;

    const header = document.querySelector('header.top');
    if (header && !document.getElementById('surfaceSwitcher')) {
      const sw = document.createElement('nav');
      sw.id = 'surfaceSwitcher';
      sw.className = 'surface-switcher';
      sw.setAttribute('aria-label', '产品线切换');
      const isOfficial = /(^|\.)teamagents\.top$/i.test(location.hostname || '');
      const hrefFor = s => isOfficial
        ? (s === 'unified' ? 'https://www.teamagents.top/app' : `https://${s}.teamagents.top/app`)
        : `${location.pathname}?surface=${s}`;
      sw.innerHTML =
        `<a href="${hrefFor('unified')}" ${SURFACE === 'unified' ? 'class="on" aria-current="page"' : ''}>总站</a>` +
        `<a href="${hrefFor('dev')}" ${SURFACE === 'dev' ? 'class="on" aria-current="page"' : ''}>研发版</a>` +
        `<a href="${hrefFor('research')}" ${SURFACE === 'research' ? 'class="on" aria-current="page"' : ''}>科研版</a>`;
      header.querySelector('.hub-logo')?.setAttribute('aria-label', 'TeamAgent 工作台');
      const brand = header.querySelector('.brand');
      if (brand && brand.nextSibling) header.insertBefore(sw, brand.nextSibling);
      else header.appendChild(sw);
    }

  }

  async function callApi(path, body) {
    if (typeof window.api === 'function') return window.api(path, body);
    const opts = body !== undefined
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), credentials: 'same-origin' }
      : { credentials: 'same-origin' };
    const r = await fetch(path, opts);
    return r.json();
  }

  function downloadBlob(name, content, type) {
    const blob = content instanceof Blob ? content : new Blob([content], { type: type || 'text/plain;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  async function downloadHubFile(path, name, method = 'GET') {
    if (!TOKEN) throw Error('请先进入团队');
    const response = await fetch(path, {method, headers: hubHeaders()});
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      throw Error(data?.error || `下载失败（${response.status}）`);
    }
    const content = await response.blob();
    downloadBlob(name, content, content.type);
  }

  function whenLoggedIn(fn) {
    const appEl = document.getElementById('app');
    if (!appEl) return;
    let done = false;
    const run = () => {
      if (done || appEl.hidden) return;
      done = true;
      fn();
    };
    run();
    if (!done) {
      const obs = new MutationObserver(() => {
        if (!appEl.hidden) { obs.disconnect(); run(); }
      });
      obs.observe(appEl, { attributes: true, attributeFilter: ['hidden'] });
    }
  }

  function renderRunners(rn) {
    const rEl = document.getElementById('sfRunners');
    if (!rEl) return;
    if (rn && rn.ok && rn.runners && rn.runners.length) {
      rEl.innerHTML = '<table class="sf-table"><thead><tr><th>节点</th><th>类型</th><th>空闲槽位</th><th>状态</th></tr></thead><tbody>' +
        rn.runners.map(x => `<tr><td>${esc(x.label)}</td><td>${x.kind === 'cloud' ? '云端托管' : '本地算力'}</td><td>${x.available_slots}/${x.max_slots}</td><td><span class="sf-pill ${x.online ? 'ok' : 'warn'}">${x.online ? '在线' : '离线'}</span></td></tr>`).join('') +
        '</tbody></table>';
    } else {
      rEl.textContent = rn?.ok ? '暂无登记的 Runner 节点。' : '未能读取 Runner 节点，请刷新重试。';
    }
  }

  function renderSkills(sk) {
    const sEl = document.getElementById('sfSkills');
    if (!sEl) return;
    if (sk && sk.ok && sk.skills && sk.skills.length) {
      sEl.innerHTML = '<table class="sf-table"><thead><tr><th>策略 / Skill</th><th>通过率</th><th>导出</th></tr></thead><tbody>' +
        sk.skills.slice(0, 6).map(x => `<tr><td>${esc(x.title)}</td><td>${Math.round((x.pass_rate || 0) * 100)}%</td><td><button type="button" class="btn ghost" data-sf-skill="${esc(x.id)}">下载 SKILL.md</button></td></tr>`).join('') +
        '</tbody></table>';
    } else {
      sEl.textContent = sk?.ok ? '暂无可导出的 Forge 策略。' : '未能读取 Forge 策略，请刷新重试。';
    }
  }

  document.addEventListener('click', e => {
    const button = e.target.closest('button[data-sf-skill]');
    if (!button) return;
    withBtn(button, async () => {
      try { await downloadHubFile(`/api/engine/skills/${encodeURIComponent(button.dataset.sfSkill)}/SKILL.md`, 'SKILL.md'); }
      catch (error) { toast(error.message, 'bad'); }
    });
  });

  function mountDevPanel() {
    const main = document.getElementById('hub-main');
    if (!main || document.getElementById('surface-dev-panel')) return;
    const sec = document.createElement('section');
    sec.id = 'surface-dev-panel';
    sec.className = 'panel surface-panel';
    sec.innerHTML = `
      <div class="surface-panel-head">
        <h2>TeamAgent Dev · 研发控制平面</h2>
        <div class="surface-tabs">
          <div class="surface-tabs" role="tablist" aria-label="研发控制平面">
            <button type="button" role="tab" aria-selected="true" class="on" data-sftab="git">Git 集成</button>
            <button type="button" role="tab" aria-selected="false" data-sftab="bus">MCP 2.0 &amp; A2A</button>
            <button type="button" role="tab" aria-selected="false" data-sftab="runners">Runner &amp; Skill</button>
          </div>
          <button type="button" id="sfRefreshBtn" title="刷新当前标签数据">刷新</button>
        </div>
      </div>
      <div class="sf-pane on" data-sfpane="git">
        <div class="sf-grid2">
          <div class="sf-mini">
            <h3>Git 仓库与外部状态同步</h3>
            <div class="sf-row">
              <select id="sfGitProv" aria-label="Git 平台"><option value="github">GitHub</option><option value="gitlab">GitLab</option><option value="gitee">Gitee</option></select>
              <input id="sfGitRepo" aria-label="仓库地址" placeholder="https://github.com/org/repo" style="flex:1;min-width:160px">
              <input id="sfGitBranch" aria-label="默认分支" placeholder="main" value="main" style="width:86px">
            </div>
            <div class="sf-row">
              <label class="sf-muted"><input type="checkbox" id="sfGitEn"> 接收 Webhook</label>
              <button type="button" class="btn ghost" id="sfGitSave" hidden>保存配置</button>
              <button type="button" class="btn ghost" id="sfGitBundle">导出 Git 快照</button>
            </div>
            <div class="sf-row" id="sfGitWebhookRow" hidden><label for="sfGitWebhook">Webhook 地址</label><input id="sfGitWebhook" readonly><button type="button" class="btn ghost" id="sfGitCopyWebhook">复制地址</button></div>
            <div class="sf-row"><button type="button" class="btn ghost" id="sfGitRotate" hidden>生成 Webhook 密钥</button><span id="sfGitStatus" class="sf-muted">正在读取同步状态…</span></div>
            <div class="sf-row" id="sfGitSecretRow" hidden><label for="sfGitSecret">本次生成的密钥</label><input id="sfGitSecret" readonly autocomplete="off" spellcheck="false" data-private><button type="button" class="btn ghost" id="sfGitCopySecret">复制密钥</button></div>
            <div id="sfGitMsg" class="sf-muted" role="status"></div>
            <p class="sf-muted">外部 Issue 和 PR 的状态在任务事件中可见，站内验收继续按 TeamAgent 的流程执行。</p>
          </div>
          <div class="sf-mini">
            <h3>任务分支命名建议</h3>
            <div id="sfWorktrees" class="sf-muted">等待加载…</div>
          </div>
        </div>
      </div>
      <div class="sf-pane" data-sfpane="bus">
        <div class="sf-row">
          <select id="sfMcpClient">
            <option value="claude_code">Claude Code</option>
            <option value="cursor">Cursor</option>
            <option value="codex">Codex CLI</option>
            <option value="windsurf">Windsurf</option>
            <option value="antigravity">Antigravity</option>
          </select>
          <button type="button" class="btn ghost" id="sfMcpCopy">复制配置</button>
          <a class="btn ghost" href="/.well-known/agent.json" target="_blank" rel="noopener">查看 A2A Agent Card</a>
        </div>
        <pre class="sf-code" id="sfMcpOut">切换到此标签自动加载 MCP 2.0 配置…</pre>
      </div>
      <div class="sf-pane" data-sfpane="runners">
        <div class="sf-grid2">
          <div class="sf-mini"><h3>Runner 节点清单</h3><p class="sf-muted">根据登记的节点查看可用算力。团队任务仍由已启动的 Agent 领取执行。</p><div id="sfRunners" class="sf-muted">等待加载…</div></div>
          <div class="sf-mini"><h3>Forge Skill 导出</h3><div id="sfSkills" class="sf-muted">等待加载…</div></div>
        </div>
      </div>`;
    const anchor = document.getElementById('project-tasks') || main.firstChild;
    main.insertBefore(sec, anchor);
    document.body.classList.add('has-surface-panel');

    const loaded = { git: false, bus: false, runners: false };
    let activeTab = 'git';
    let lastProjectKey = '';
    let mcpData = null;
    let gitConfig = null;
    let gitSaving = false;

    function applyGitConfig(config) {
      gitConfig = config;
      $('sfGitProv').value = config.provider || 'github';
      $('sfGitRepo').value = config.repo_url || '';
      $('sfGitBranch').value = config.default_branch || 'main';
      $('sfGitEn').checked = !!config.enabled;
      $('sfGitWebhookRow').hidden = !config.webhook_path;
      $('sfGitWebhook').value = config.webhook_path ? location.origin + config.webhook_path : '';
      $('sfGitStatus').textContent = config.enabled ? config.has_webhook_secret ? '已启用，密钥已配置' : '已启用，等待配置密钥' : '未启用';
      $('sfGitSave').hidden = $('sfGitRotate').hidden = ME?.role !== 'admin';
      $('sfGitBundle').textContent = ME?.role === 'admin' ? '导出 Git 修订包' : '导出 Git 快照';
      $('sfGitRotate').textContent = config.has_webhook_secret ? '轮换 Webhook 密钥' : '生成 Webhook 密钥';
      for (const id of ['sfGitProv', 'sfGitRepo', 'sfGitBranch', 'sfGitEn']) $(id).disabled = ME?.role !== 'admin';
    }

    async function saveGitConfig(button, rotate) {
      if (gitSaving) return;
      if (rotate && gitConfig?.has_webhook_secret && !confirm('轮换密钥会让旧密钥失效，继续轮换吗？')) return;
      gitSaving = true;
      const msg = $('sfGitMsg');
      const secondButton = $(rotate ? 'sfGitSave' : 'sfGitRotate');
      secondButton.disabled = true;
      $('sfGitSecret').value = '';
      $('sfGitSecretRow').hidden = true;
      await withBtn(button, async () => {
        try {
          const r = await callApi('/api/git/config', {
            provider: $('sfGitProv').value,
            repo_url: $('sfGitRepo').value.trim(),
            default_branch: $('sfGitBranch').value.trim() || 'main',
            enabled: $('sfGitEn').checked,
            ...(rotate ? {rotate_secret: true} : {}),
          });
          if (!r?.ok) throw Error(r?.error || '保存失败');
          applyGitConfig(r.config);
          if (r.config.webhook_secret) {
            $('sfGitSecret').value = r.config.webhook_secret;
            $('sfGitSecretRow').hidden = false;
          }
          msg.textContent = rotate ? '请复制新密钥并在 Git 平台更新。切换页面后需重新生成才能查看。' : '已保存 Git 配置。';
        } catch (error) { msg.textContent = error.message; }
        finally { gitSaving = false; secondButton.disabled = false; }
      });
    }

    function renderMcp() {
      const sel = document.getElementById('sfMcpClient').value;
      const out = document.getElementById('sfMcpOut');
      if (!mcpData || !mcpData.clients || !mcpData.clients[sel]) return;
      const c = mcpData.clients[sel];
      out.textContent = c.command ? `${c.command}\n\n${JSON.stringify(c.json, null, 2)}` : (c.toml || JSON.stringify(c.json, null, 2));
    }

    async function loadTab(tab, force) {
      if (loaded[tab] && !force) return;
      loaded[tab] = true;
      if (tab === 'git') {
        const [gcfg, wt] = await Promise.all([
          callApi('/api/git/config').catch(() => null),
          callApi('/api/git/worktrees').catch(() => null),
        ]);
        if (gcfg?.ok && gcfg.config) applyGitConfig(gcfg.config);
        else $('sfGitStatus').textContent = gcfg?.error || '读取 Git 配置失败，请刷新重试。';
        const wtEl = document.getElementById('sfWorktrees');
        if (wt && wt.ok && wt.worktrees && wt.worktrees.length) {
          wtEl.innerHTML = '<table class="sf-table"><thead><tr><th>任务</th><th>特性分支</th><th>状态</th></tr></thead><tbody>' +
            wt.worktrees.slice(0, 6).map(w => `<tr><td>#${w.task_id} ${esc(w.title.slice(0, 22))}</td><td><code>${esc(w.branch)}</code></td><td><span class="sf-pill">${esc(w.status)}</span></td></tr>`).join('') +
            '</tbody></table>';
        } else {
          wtEl.textContent = wt?.ok ? '暂无任务可生成分支名。' : '读取任务分支建议失败，请刷新重试。';
        }
      } else if (tab === 'bus') {
        const mcp = await callApi('/api/me/mcp-config').catch(() => null);
        if (mcp && mcp.ok) { mcpData = mcp; renderMcp(); }
      } else if (tab === 'runners') {
        const [rn, sk] = await Promise.all([
          callApi('/api/runners').catch(() => null),
          callApi('/api/engine/skills').catch(() => null),
        ]);
        renderRunners(rn);
        renderSkills(sk);
      }
    }

    sec.addEventListener('click', async e => {
      const tab = e.target.closest('[data-sftab]');
      if (tab) {
        activeTab = tab.dataset.sftab;
        sec.querySelectorAll('[data-sftab]').forEach(b => { b.classList.toggle('on', b === tab); b.setAttribute('aria-selected', b === tab ? 'true' : 'false'); });
        sec.querySelectorAll('[data-sfpane]').forEach(p => p.classList.toggle('on', p.dataset.sfpane === activeTab));
        loadTab(activeTab, false);
        return;
      }
      if (e.target.id === 'sfRefreshBtn') { loadTab(activeTab, true); return; }
      if (e.target.id === 'sfGitSave' || e.target.id === 'sfGitRotate') return saveGitConfig(e.target, e.target.id === 'sfGitRotate');
      if (e.target.id === 'sfGitBundle') {
        return withBtn(e.target, async () => {
          const msg = $('sfGitMsg');
          const history = ME?.role === 'admin' ? '?history=1' : '';
          try { await downloadHubFile('/api/git/export-bundle' + history, 'teamagent-workspace.bundle', 'POST'); msg.textContent = ''; }
          catch (error) { msg.textContent = error.message; }
        });
      }
      if (e.target.id === 'sfGitCopyWebhook' || e.target.id === 'sfGitCopySecret') {
        const field = $(e.target.id === 'sfGitCopyWebhook' ? 'sfGitWebhook' : 'sfGitSecret');
        if (copyText(field.value)) toast('已复制', 'ok');
        else { field.focus(); field.select(); }
      }
      if (e.target.id === 'sfMcpCopy') {
        if (!mcpData) { toast('MCP 配置尚未加载完成', 'bad'); return; }
        const text = document.getElementById('sfMcpOut').textContent;
        if (typeof copyText === 'function' ? copyText(text) : (navigator.clipboard && navigator.clipboard.writeText(text))) toast('MCP 配置已复制', 'ok');
        else toast('复制失败，请手动选中复制', 'bad');
      }
    });
    document.getElementById('sfMcpClient').addEventListener('change', renderMcp);
    window.refreshSurfacePanel = (pid) => {
      const key = (ME?.team_id || '') + ':' + (pid || PROJECT_ID || '');
      if (!key || key === lastProjectKey) return;
      lastProjectKey = key;
      loaded.git = loaded.bus = loaded.runners = false;
      $('sfGitBundle').textContent = ME?.role === 'admin' ? '导出 Git 修订包' : '导出 Git 快照';
      loadTab(activeTab, true);
    };
    whenLoggedIn(() => {
      $('sfGitBundle').textContent = ME?.role === 'admin' ? '导出 Git 修订包' : '导出 Git 快照';
      lastProjectKey = (ME?.team_id || '') + ':' + (PROJECT_ID || '');
      loadTab('git', false);
    });
  }

  function mountResearchPanel() {
    const main = document.getElementById('hub-main');
    if (!main || document.getElementById('surface-research-panel')) return;
    const sec = document.createElement('section');
    sec.id = 'surface-research-panel';
    sec.className = 'panel surface-panel';
    sec.innerHTML = `
      <div class="surface-panel-head">
        <h2>科研复现与算力</h2>
        <div class="surface-tabs">
          <div class="surface-tabs" role="tablist" aria-label="科研复现与算力">
            <button type="button" role="tab" aria-selected="true" class="on" data-sftab="repro">可复现容器包</button>
            <button type="button" role="tab" aria-selected="false" data-sftab="runners">算力节点</button>
            <button type="button" role="tab" aria-selected="false" data-sftab="skills">方法论 Skill</button>
          </div>
          <button type="button" id="sfRefreshBtn" title="刷新当前标签数据">刷新</button>
        </div>
      </div>
      <div class="sf-pane on" data-sfpane="repro">
        <div class="sf-row">
          <select id="sfPaperSel" aria-label="选择论文"><option value="">选择论文…</option></select>
          <button type="button" class="btn ghost" id="sfReproBtn">下载论文复现 ZIP</button>
        </div>
        <div id="sfReproStatus" class="sf-muted" role="status">包含论文关联脚本、资料、Dockerfile 和 SHA-256 清单。</div>
      </div>
      <div class="sf-pane" data-sfpane="runners"><div id="sfRunners" class="sf-muted">等待加载…</div></div>
      <div class="sf-pane" data-sfpane="skills"><div id="sfSkills" class="sf-muted">等待加载…</div></div>`;
    const rw = document.getElementById('research-workspace');
    if (rw) {
      main.insertBefore(sec, rw.nextSibling);
    } else {
      main.insertBefore(sec, main.firstChild);
    }
    sec.hidden = true;

    const loaded = { repro: false, runners: false, skills: false };
    let activeTab = 'repro';
    let lastProjectKey = '';

    async function loadTab(tab, force) {
      if (loaded[tab] && !force) return;
      loaded[tab] = true;
      if (tab === 'repro') {
        const ps = await callApi('/api/papers').catch(() => null);
        const sel = document.getElementById('sfPaperSel');
        if (ps && ps.ok && ps.papers && ps.papers.length) {
          const selected = sel.value;
          sel.innerHTML = '<option value="">选择论文…</option>' +
            ps.papers.map(p => `<option value="${p.id}">#${p.id} ${esc(p.title)}</option>`).join('');
          if ([...sel.options].some(option => option.value === selected)) sel.value = selected;
        } else {
          sel.innerHTML = '<option value="">当前项目尚无论文</option>';
        }
      } else if (tab === 'runners') {
        renderRunners(await callApi('/api/runners').catch(() => null));
      } else if (tab === 'skills') {
        renderSkills(await callApi('/api/engine/skills').catch(() => null));
      }
    }

    sec.addEventListener('click', async e => {
      const tab = e.target.closest('[data-sftab]');
      if (tab) {
        activeTab = tab.dataset.sftab;
        sec.querySelectorAll('[data-sftab]').forEach(b => { b.classList.toggle('on', b === tab); b.setAttribute('aria-selected', b === tab ? 'true' : 'false'); });
        sec.querySelectorAll('[data-sfpane]').forEach(p => p.classList.toggle('on', p.dataset.sfpane === activeTab));
        loadTab(activeTab, false);
        return;
      }
      if (e.target.id === 'sfRefreshBtn') { loadTab(activeTab, true); return; }
      if (e.target.id === 'sfReproBtn') {
        const paper = document.getElementById('sfPaperSel');
        const pid = paper.value;
        const status = document.getElementById('sfReproStatus');
        if (!pid) { status.textContent = '请先选择论文。'; return; }
        const button = e.target;
        button.disabled = true;
        paper.disabled = true;
        status.textContent = '正在整理所选论文的复现材料…';
        try {
          await downloadHubFile(`/api/papers/${pid}/repro-bundle?download=1`, `paper-${pid}-repro.zip`);
          status.textContent = '复现 ZIP 已开始下载。';
        } catch (error) {
          status.textContent = error.message || '下载失败，请重试。';
        } finally {
          button.disabled = false;
          paper.disabled = false;
        }
      }
    });
    window.refreshSurfacePanel = (pid, kind) => {
      const show = (kind || PROJECT_KIND) === 'research';
      sec.hidden = !show;
      document.body.classList.toggle('has-surface-panel', show);
      if (!show) return;
      const key = (ME?.team_id || '') + ':' + (pid || PROJECT_ID || '');
      if (!key || key === lastProjectKey) return;
      lastProjectKey = key;
      loaded.repro = loaded.runners = loaded.skills = false;
      loadTab(activeTab, true);
    };
    whenLoggedIn(() => window.refreshSurfacePanel(PROJECT_ID, PROJECT_KIND));
  }

  function init() {
    applyBranding();
    if (SURFACE === 'dev') mountDevPanel();
    else if (SURFACE === 'research') mountResearchPanel();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
