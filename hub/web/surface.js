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
      headline: '多智能体并行编码，Git 与 PR 门禁一体化控制。',
      copy: '连接 Claude Code / Cursor / Codex，按目录锁与 Worktree 并行开发、沙箱自测与自动化合并。',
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
      sw.innerHTML =
        `<a href="https://www.teamagents.top/app" class="${SURFACE === 'unified' ? 'on' : ''}">总站</a>` +
        `<a href="https://dev.teamagents.top/app" class="${SURFACE === 'dev' ? 'on' : ''}">研发版</a>` +
        `<a href="https://research.teamagents.top/app" class="${SURFACE === 'research' ? 'on' : ''}">科研版</a>`;
      const brand = header.querySelector('.brand');
      if (brand && brand.nextSibling) header.insertBefore(sw, brand.nextSibling);
      else header.appendChild(sw);
    }

    if (SURFACE === 'research') {
      document.querySelectorAll('select[name="kind"], #projectKind').forEach(el => {
        if (el.value !== 'research') el.value = 'research';
      });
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
      rEl.textContent = '尚未注册托管 Runner（可通过 /api/runners/register 接入云端或本地 GPU 节点）。';
    }
  }

  function renderSkills(sk) {
    const sEl = document.getElementById('sfSkills');
    if (!sEl) return;
    if (sk && sk.ok && sk.skills && sk.skills.length) {
      sEl.innerHTML = '<table class="sf-table"><thead><tr><th>策略 / Skill</th><th>通过率</th><th>导出</th></tr></thead><tbody>' +
        sk.skills.slice(0, 6).map(x => `<tr><td>${esc(x.title)}</td><td>${Math.round((x.pass_rate || 0) * 100)}%</td><td><a href="${esc(x.skill_md_url)}" target="_blank" rel="noopener">SKILL.md</a></td></tr>`).join('') +
        '</tbody></table>';
    } else {
      sEl.textContent = '暂无已验证可导出的 Forge 策略，完成任务沉淀经验后将自动上架。';
    }
  }

  function mountDevPanel() {
    const main = document.getElementById('hub-main');
    if (!main || document.getElementById('surface-dev-panel')) return;
    const sec = document.createElement('section');
    sec.id = 'surface-dev-panel';
    sec.className = 'panel surface-panel';
    sec.innerHTML = `
      <div class="surface-panel-head">
        <h2>TeamAgent Dev · 研发控制平面</h2>
        <div class="surface-tabs" role="tablist">
          <button type="button" class="on" data-sftab="git">Git Worktree &amp; PR</button>
          <button type="button" data-sftab="bus">MCP 2.0 &amp; A2A</button>
          <button type="button" data-sftab="runners">Runner &amp; Skill</button>
          <button type="button" id="sfRefreshBtn" title="刷新当前标签数据">刷新</button>
        </div>
      </div>
      <div class="sf-pane on" data-sfpane="git">
        <div class="sf-grid2">
          <div class="sf-mini">
            <h3>Git 仓库与 Webhook 双向同步</h3>
            <div class="sf-row">
              <select id="sfGitProv"><option value="github">GitHub</option><option value="gitlab">GitLab</option><option value="gitee">Gitee</option></select>
              <input id="sfGitRepo" placeholder="https://github.com/org/repo" style="flex:1;min-width:160px">
              <input id="sfGitBranch" placeholder="main" value="main" style="width:86px">
            </div>
            <div class="sf-row">
              <label class="sf-muted"><input type="checkbox" id="sfGitEn"> 启用 Webhook 双向同步</label>
              <button type="button" class="btn ghost" id="sfGitSave">保存配置</button>
              <button type="button" class="btn ghost" id="sfGitBundle">导出 Git Bundle</button>
            </div>
            <div id="sfGitMsg" class="sf-muted"></div>
          </div>
          <div class="sf-mini">
            <h3>任务特性分支（Worktree 隔离）</h3>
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
          <div class="sf-mini"><h3>云边混合 Runner 节点</h3><div id="sfRunners" class="sf-muted">等待加载…</div></div>
          <div class="sf-mini"><h3>Forge 3.0 组织 Skill 市场</h3><div id="sfSkills" class="sf-muted">等待加载…</div></div>
        </div>
      </div>`;
    const anchor = document.getElementById('project-tasks') || main.firstChild;
    main.insertBefore(sec, anchor);

    const loaded = { git: false, bus: false, runners: false };
    let activeTab = 'git';
    let mcpData = null;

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
        if (gcfg && gcfg.ok && gcfg.config) {
          document.getElementById('sfGitProv').value = gcfg.config.provider || 'github';
          document.getElementById('sfGitRepo').value = gcfg.config.repo_url || '';
          document.getElementById('sfGitBranch').value = gcfg.config.default_branch || 'main';
          document.getElementById('sfGitEn').checked = !!gcfg.config.enabled;
        }
        const wtEl = document.getElementById('sfWorktrees');
        if (wt && wt.ok && wt.worktrees && wt.worktrees.length) {
          wtEl.innerHTML = '<table class="sf-table"><thead><tr><th>任务</th><th>特性分支</th><th>状态</th></tr></thead><tbody>' +
            wt.worktrees.slice(0, 6).map(w => `<tr><td>#${w.task_id} ${esc(w.title.slice(0, 22))}</td><td><code>${esc(w.branch)}</code></td><td><span class="sf-pill">${esc(w.status)}</span></td></tr>`).join('') +
            '</tbody></table>';
        } else {
          wtEl.textContent = '暂无任务分支，创建任务后自动分配独立 Worktree 分支。';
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
        sec.querySelectorAll('[data-sftab]').forEach(b => b.classList.toggle('on', b === tab));
        sec.querySelectorAll('[data-sfpane]').forEach(p => p.classList.toggle('on', p.dataset.sfpane === activeTab));
        loadTab(activeTab, false);
        return;
      }
      if (e.target.id === 'sfRefreshBtn') { loadTab(activeTab, true); return; }
      if (e.target.id === 'sfGitSave') {
        const msg = document.getElementById('sfGitMsg');
        const r = await callApi('/api/git/config', {
          provider: document.getElementById('sfGitProv').value,
          repo_url: document.getElementById('sfGitRepo').value.trim(),
          default_branch: document.getElementById('sfGitBranch').value.trim() || 'main',
          enabled: document.getElementById('sfGitEn').checked,
        });
        msg.textContent = r && r.ok ? '已保存 Git 同步配置。' : ((r && r.error) || '保存失败（需管理员权限）');
      }
      if (e.target.id === 'sfGitBundle') {
        const r = await fetch('/api/git/export-bundle', { method: 'POST', credentials: 'same-origin' });
        if (r.ok) downloadBlob('teamagent-workspace.bundle', await r.blob(), 'application/octet-stream');
        else document.getElementById('sfGitMsg').textContent = '暂无可导出文件或导出失败';
      }
      if (e.target.id === 'sfMcpCopy') {
        const text = document.getElementById('sfMcpOut').textContent;
        if (navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {});
      }
    });
    document.getElementById('sfMcpClient').addEventListener('change', renderMcp);
    whenLoggedIn(() => loadTab('git', false));
  }

  function mountResearchPanel() {
    const main = document.getElementById('hub-main');
    if (!main || document.getElementById('surface-research-panel')) return;
    const sec = document.createElement('section');
    sec.id = 'surface-research-panel';
    sec.className = 'panel surface-panel';
    sec.innerHTML = `
      <div class="surface-panel-head">
        <h2>TeamAgent Research · 科研可复现与算力控制台</h2>
        <div class="surface-tabs" role="tablist">
          <button type="button" class="on" data-sftab="repro">可复现容器包</button>
          <button type="button" data-sftab="runners">GPU / 检索算力</button>
          <button type="button" data-sftab="skills">方法论 Skill</button>
          <button type="button" id="sfRefreshBtn" title="刷新当前标签数据">刷新</button>
        </div>
      </div>
      <div class="sf-pane on" data-sfpane="repro">
        <div class="sf-row">
          <select id="sfPaperSel" style="min-width:220px"><option value="">选择论文…</option></select>
          <button type="button" class="btn ghost" id="sfReproBtn">生成可复现容器包</button>
          <button type="button" class="btn ghost" id="sfReproDl" hidden>下载 Dockerfile</button>
          <button type="button" class="btn ghost" id="sfManifestDl" hidden>下载 repro-manifest.json</button>
        </div>
        <div id="sfReproStatus" class="sf-muted">自动打包实验脚本 SHA-256、数据资产指纹与 Python 依赖锁。</div>
        <pre class="sf-code" id="sfReproPreview" hidden></pre>
      </div>
      <div class="sf-pane" data-sfpane="runners"><div id="sfRunners" class="sf-muted">等待加载…</div></div>
      <div class="sf-pane" data-sfpane="skills"><div id="sfSkills" class="sf-muted">等待加载…</div></div>`;
    const rw = document.getElementById('research-workspace');
    if (rw) {
      rw.hidden = false;
      main.insertBefore(sec, rw.nextSibling);
    } else {
      main.insertBefore(sec, main.firstChild);
    }

    const loaded = { repro: false, runners: false, skills: false };
    let activeTab = 'repro';
    let lastRepro = null;

    async function loadTab(tab, force) {
      if (loaded[tab] && !force) return;
      loaded[tab] = true;
      if (tab === 'repro') {
        const ps = await callApi('/api/papers').catch(() => null);
        const sel = document.getElementById('sfPaperSel');
        if (ps && ps.ok && ps.papers && ps.papers.length) {
          sel.innerHTML = ps.papers.map(p => `<option value="${p.id}">#${p.id} ${esc(p.title)}</option>`).join('');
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
        sec.querySelectorAll('[data-sftab]').forEach(b => b.classList.toggle('on', b === tab));
        sec.querySelectorAll('[data-sfpane]').forEach(p => p.classList.toggle('on', p.dataset.sfpane === activeTab));
        loadTab(activeTab, false);
        return;
      }
      if (e.target.id === 'sfRefreshBtn') { loadTab(activeTab, true); return; }
      if (e.target.id === 'sfReproBtn') {
        const pid = document.getElementById('sfPaperSel').value;
        const st = document.getElementById('sfReproStatus');
        if (!pid) { st.textContent = '请先在上方论文工作区创建论文。'; return; }
        st.textContent = '正在计算脚本与数据指纹…';
        const r = await callApi(`/api/papers/${pid}/repro-bundle`);
        if (r && r.ok) {
          lastRepro = r;
          st.textContent = `已生成可复现包（Manifest SHA-256: ${r.manifest_sha256.slice(0, 16)}…，含 ${r.manifest.code_files.length} 个脚本 / ${r.manifest.data_assets.length} 个数据资产）`;
          const pre = document.getElementById('sfReproPreview');
          pre.textContent = r.dockerfile;
          pre.hidden = false;
          document.getElementById('sfReproDl').hidden = false;
          document.getElementById('sfManifestDl').hidden = false;
        } else {
          st.textContent = (r && r.error) || '生成失败';
        }
      }
      if (e.target.id === 'sfReproDl' && lastRepro) downloadBlob('Dockerfile', lastRepro.dockerfile, 'text/plain');
      if (e.target.id === 'sfManifestDl' && lastRepro) downloadBlob('repro-manifest.json', JSON.stringify(lastRepro.manifest, null, 2), 'application/json');
    });
    whenLoggedIn(() => loadTab('repro', false));
  }

  function init() {
    applyBranding();
    if (SURFACE === 'dev') mountDevPanel();
    else if (SURFACE === 'research') mountResearchPanel();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
