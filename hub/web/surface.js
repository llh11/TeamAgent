/* Unified workspace with project-kind driven Dev vs Research differentiation (lazy-loaded) */
(function () {
  function detectEntrySurface() {
    const params = new URLSearchParams(location.search);
    const q = params.get('kind') || params.get('surface');
    if (q === 'dev' || q === 'research') {
      try { sessionStorage.setItem('tm_entry_kind', q); } catch (_) {}
      return q;
    }
    if (q === 'unified') return 'unified';
    const h = (location.hostname || '').toLowerCase();
    if (h.startsWith('dev.')) return 'dev';
    if (h.startsWith('research.')) return 'research';
    try {
      const saved = sessionStorage.getItem('tm_entry_kind');
      if (saved === 'dev' || saved === 'research') return saved;
    } catch (_) {}
    return 'unified';
  }

  const ENTRY_SURFACE = detectEntrySurface();
  window.TEAMAGENT_SURFACE = ENTRY_SURFACE;
  document.body.dataset.surface = ENTRY_SURFACE;

  const LOGIN_META = {
    dev: {
      title: 'TeamAgent · 研发协作工作台',
      kicker: 'TEAMAGENT · 研发协作',
      headline: '多个 AI 并行编码，Git 记录与站内验收一体化。',
      copy: '连接 Claude Code / Cursor / Codex，按文件所有权与前提约定并行开发、外部状态同步与站内交付。',
    },
    research: {
      title: 'TeamAgent · 科研协作工作台',
      kicker: 'TEAMAGENT · 科研协作',
      headline: '真实文献核验，多人协同写作与可复现交付。',
      copy: '对接 Crossref / arXiv、逐句引用核验、实验快照哈希溯源，按需导出 LaTeX 与可复现交付包。',
    },
    unified: {
      title: 'TeamAgent · 协作中台',
      kicker: 'TEAMAGENT WORKSPACE',
      headline: '让协作，持续进化。',
      copy: '连接团队、执行任务，积累下一次可用的经验。',
    },
  }[ENTRY_SURFACE];

  document.title = LOGIN_META.title;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function applyBranding() {
    const kicker = document.querySelector('#login .login-kicker');
    const lh1 = document.querySelector('#login h1');
    const lcopy = document.querySelector('#login .login-copy');
    if (kicker) kicker.textContent = LOGIN_META.kicker;
    if (lh1) lh1.textContent = LOGIN_META.headline;
    if (lcopy) lcopy.textContent = LOGIN_META.copy;

    const header = document.querySelector('header.top');
    if (header && !document.getElementById('projectKindBadge')) {
      const badge = document.createElement('span');
      badge.id = 'projectKindBadge';
      badge.className = 'project-kind-badge';
      badge.hidden = true;
      const brand = header.querySelector('.brand');
      if (brand && brand.nextSibling) header.insertBefore(badge, brand.nextSibling);
      else header.appendChild(badge);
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
    const response = await fetch(path, { method, headers: hubHeaders() });
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      throw Error(data?.error || `下载失败（${response.status}）`);
    }
    const content = await response.blob();
    downloadBlob(name, content, content.type);
  }

  function renderRunners(root, rn) {
    const rEl = root.querySelector('[data-sf-runners]');
    if (!rEl) return;
    if (rn && rn.ok && rn.runners && rn.runners.length) {
      const isAdm = typeof ME !== 'undefined' && ME?.role === 'admin';
      rEl.innerHTML = '<table class="sf-table"><thead><tr><th>节点（推荐候选）</th><th>类型/位置</th><th>路由与成本</th><th>状态与运维</th></tr></thead><tbody>' +
        rn.runners.map(x => {
          const stLabel = x.paused ? '已暂停' : (x.disabled ? '已停用接单' : (x.online ? '在线 · 可接单' : '离线'));
          const costTxt = x.max_cost_cny > 0 ? `¥${x.spent_cost_cny}/${x.max_cost_cny}` : '无上限';
          const btns = isAdm
            ? ` ${x.paused || x.disabled ? `<button type="button" class="btn ghost" data-rn-ctrl="${esc(x.id)}" data-rn-act="resume">恢复</button>` : `<button type="button" class="btn ghost" data-rn-ctrl="${esc(x.id)}" data-rn-act="pause">暂停</button> <button type="button" class="btn ghost" data-rn-ctrl="${esc(x.id)}" data-rn-act="disable">停用</button>`}`
            : '';
          return `<tr><td>${esc(x.label)}${x.ops_owner ? `<div class="sf-muted">运维:${esc(x.ops_owner)}</div>` : ''}</td><td>${x.kind === 'cloud' ? '受管云端' : '本地算力'} · ${esc(x.data_location || '')}</td><td>${esc(x.model_route || '')} · ${costTxt} · 槽位 ${x.available_slots}/${x.max_slots}</td><td><span class="sf-pill ${x.online && x.accepting_jobs ? 'ok' : 'warn'}">${stLabel}</span>${btns}</td></tr>`;
        }).join('') +
        '</tbody></table>';
    } else {
      rEl.textContent = rn?.ok ? '暂无登记的托管执行器节点。' : '未能读取托管执行器节点，请刷新重试。';
    }
    const jEl = root.querySelector('[data-sf-runner-jobs]');
    if (jEl && rn && rn._jobs) {
      const jobs = rn._jobs;
      jEl.innerHTML = jobs.length
        ? '<table class="sf-table"><thead><tr><th>作业</th><th>任务</th><th>执行状态</th><th>实际运行位置 / 路由</th><th>操作</th></tr></thead><tbody>' +
          jobs.slice(0, 8).map(j => `<tr><td>#${j.id}</td><td>#${j.task_id}</td><td><span class="sf-pill ${j.dispatch_state === 'assigned_and_running' ? 'ok' : ''}">${esc(j.dispatch_label)}</span></td><td>${esc(j.actual_location || j.mode)}${j.model_route ? ' · ' + esc(j.model_route) : ''}${j.exit_code != null ? ' · exit ' + j.exit_code : ''}</td><td>${j.dispatch_state === 'assigned_and_running' ? `<button type="button" class="btn ghost" data-rj-stop="${j.id}">停止</button>` : ''}</td></tr>`).join('') +
          '</tbody></table>'
        : '<span class="sf-muted">当前无已分配并执行的托管执行器作业（节点列表仅代表「推荐」候选）。</span>';
    }
  }

  let devCtrl = null;
  let researchCtrl = null;
  let openedBacklink = false;

  function ensureDevPanel() {
    if (devCtrl) return devCtrl;
    const main = document.getElementById('project-tools-body');
    if (!main) return null;
    const sec = document.createElement('section');
    sec.id = 'surface-dev-panel';
    sec.className = 'panel surface-panel';
    sec.hidden = true;
    sec.innerHTML = `
      <div class="surface-panel-head">
        <h2>研发控制平面 · Git / A2A / 算力</h2>
        <div class="surface-tabs">
          <div class="surface-tabs" role="tablist" aria-label="研发控制平面">
            <button type="button" role="tab" aria-selected="true" class="on" data-sftab="git">Git 集成</button>
            <button type="button" role="tab" aria-selected="false" data-sftab="bus">A2A 调试</button>
            <button type="button" role="tab" aria-selected="false" data-sftab="runners" data-feature="runners" hidden>托管执行器节点与作业</button>
            <button type="button" role="tab" aria-selected="false" data-sftab="pilot" data-feature="pilot" hidden>试点测量</button>
          </div>
          <button type="button" data-sf-refresh title="刷新当前标签数据">刷新</button>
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
            </div>
            <div class="sf-row" id="sfGitWriteOptions" hidden>
              <label><input type="checkbox" id="sfGitWrite"> 人工终审后写回外部平台</label>
              <input id="sfGitToken" type="password" autocomplete="off" data-private aria-label="外部平台最小权限访问密钥" placeholder="外部评论访问密牌">
              <input id="sfGitApiBase" type="url" aria-label="自托管平台 API 地址" placeholder="自托管 API 地址（可留空）">
              <label><input type="checkbox" id="sfGitClearToken"> 清除已保存访问密钥</label>
            </div>
            <div class="sf-row">
              <button type="button" class="btn ghost" id="sfGitSave" hidden>保存配置</button>
              <button type="button" class="btn ghost" id="sfGitDisconnect" hidden>解除接入</button>
              <button type="button" class="btn ghost" id="sfGitBundle">导出 Git 快照</button>
              <button type="button" class="btn ghost" id="sfGitExportDel">导出交付记录</button>
            </div>
            <div class="sf-row" id="sfGitWebhookRow" hidden><label for="sfGitWebhook">Webhook 地址</label><input id="sfGitWebhook" readonly><button type="button" class="btn ghost" id="sfGitCopyWebhook">复制地址</button></div>
            <div class="sf-row"><button type="button" class="btn ghost" id="sfGitRotate" hidden>生成 Webhook 密钥</button><span id="sfGitStatus" class="sf-muted">正在读取同步状态…</span></div>
            <div class="sf-row" id="sfGitSecretRow" hidden><label for="sfGitSecret">本次生成的密钥</label><input id="sfGitSecret" readonly autocomplete="off" spellcheck="false" data-private><button type="button" class="btn ghost" id="sfGitCopySecret">复制密钥</button></div>
            <div id="sfGitMsg" class="sf-muted" role="status"></div>
            <p class="sf-muted">外部 Issue、PR/MR 与 CI 作为可追溯证据保留，站内任务是否完成，按验收标准和人工终审决定。</p>
          </div>
          <div class="sf-mini">
            <h3>任务分支与外部关联</h3>
            <div id="sfWorktrees" class="sf-muted">等待加载…</div>
            <div id="sfGitLinks" class="sf-muted" style="margin-top:10px"></div>
            <div id="sfGitDeliveries" class="sf-muted" style="margin-top:8px"></div>
            <details>
              <summary>从外部 Issue 创建任务</summary>
              <form id="sfGitIssueForm" class="hx-form">
                <label>Issue 链接<input name="url" type="url" required></label>
                <label>Issue 编号<input name="key" required></label>
                <label>任务标题<input name="title" maxlength="120" required></label>
                <label>执行负责人<select name="assignee"><option value="">当前成员</option></select></label>
                <label>拥有路径（每行一项）<textarea name="owns" rows="2"></textarea></label>
                <label>必验项（每行一项）<textarea name="accept" rows="3" required></textarea></label>
                <button class="btn ghost">绑定并创建任务</button>
                <p data-status role="status"></p>
              </form>
            </details>
          </div>
        </div>
        <section id="sfGitLedger" class="sf-mini" hidden aria-live="polite"></section>
      </div>
      <div class="sf-pane" data-sfpane="bus">
        <div class="sf-row">
          <span class="sf-muted">选择客户端、生成个人授权、复制配置和检查连接都在一个位置完成。</span>
          <button type="button" class="btn" data-open-access>下载电脑端</button>
          <a class="btn ghost" data-feature="a2a" hidden href="/.well-known/agent-card.json" target="_blank" rel="noopener">查看 A2A 1.0 Agent Card</a>
        </div>
        <div id="sfMcpMeta" class="sf-muted" style="margin:6px 0"></div>
        <div id="sfMcpIdemWrap" hidden style="margin-top:8px">
          <div class="sf-row" style="justify-content:space-between;align-items:center">
            <strong>幂等调用示例 (idempotency_key)</strong>
            <button type="button" class="btn ghost" id="sfMcpCopyIdem">复制调用示例</button>
          </div>
          <pre class="sf-code" id="sfMcpIdem"></pre>
        </div>
      </div>
      <div class="sf-pane" data-sfpane="runners">
        <div class="sf-mini"><h3>托管执行器节点（推荐）与作业（已分配并执行）</h3><p class="sf-muted">节点列表仅表示「推荐」候选；实际领取后在下表显示「已分配并执行」。经验库评测、Skill 导出与试用版本在「经验库」页。</p><div data-sf-runners class="sf-muted">等待加载…</div><div class="sf-row" style="margin-top:8px"><button type="button" class="btn ghost" id="sfRjRecover">扫描并恢复中断作业</button></div><div data-sf-runner-jobs class="sf-muted" style="margin-top:6px"></div></div>
      </div>
      <div class="sf-pane" data-sfpane="pilot">
        <div class="sf-row">
          <select id="sfPilotSource" aria-label="试点统计口径">
            <option value="real_pilot">正式试点视图（仅已授权 real_pilot）</option>
            <option value="synthetic_demo">统计口径验算 / 演练视图（synthetic_demo）</option>
          </select>
          <button type="button" class="btn ghost" id="sfPilotSeed" hidden>载入合成演练样例</button>
          <button type="button" class="btn ghost" id="sfPilotCsv" hidden>导出试点 CSV</button>
          <button type="button" class="btn ghost" id="sfPilotMd" hidden>导出试点报告 (MD)</button>
          <span id="sfPilotMsg" class="sf-muted" role="status"></span>
        </div>
        <div id="sfPilotOut" class="sf-muted" style="margin-top:8px">切换到此标签加载试点测量指标…</div>
        <details id="sfPilotConfig" hidden>
          <summary>分组与统计规则</summary>
          <form id="sfPilotForm" class="hx-form">
            <label>对照组任务标签<input name="baseline_tag" required></label>
            <label>实验组任务标签<input name="teamagent_tag" required></label>
            <label>每组最少合格样本<input name="min_sample_per_arm" type="number" min="1" required></label>
            <label>截尾规则<select name="censoring_rule">
              <option value="none">保留所有样本</option>
              <option value="exclude_open_over_14d">截尾超期未完成样本</option>
              <option value="exclude_open_over_14d_or_prestart_cancelled">截尾超期未完成与开工前取消样本</option>
            </select></label>
            <label>未完成样本截止天数<input name="censoring_max_open_days" type="number" min="1" required></label>
            <label>异常归因（每行一项）<textarea name="anomaly_categories" rows="4"></textarea></label>
            <label><input name="authorize_git_deliveries" type="checkbox"> 已获授权，将本项目 Git 交付纳入实验组</label>
            <button class="btn ghost">保存试点规则</button>
            <p data-status role="status"></p>
          </form>
        </details>
        <details id="sfPilotRecord" hidden>
          <summary>录入已授权试点样本</summary>
          <form id="sfPilotRecordForm" class="hx-form">
            <label>分组<select name="task_tag" required></select></label>
            <label>试点方向<select name="track"><option value="dev">研发</option><option value="research">科研</option></select></label>
            <label>任务标识<input name="task_ref" maxlength="80" required></label>
            <label>团队标识<input name="team_label" maxlength="80"></label>
            <label>当前结果<select name="outcome"><option value="">进行中</option><option value="qualified">合格交付</option><option value="failed">失败</option><option value="prestart_cancelled">开工前取消</option></select></label>
            <label>异常归因<input name="failure_reason" maxlength="120" list="sfPilotAnomalies"></label>
            <datalist id="sfPilotAnomalies"></datalist>
            <div class="sf-grid2">
              ${[['confirmed_at', '确认时间'], ['approved_at', '人审通过时间'], ['delivered_at', '交付时间']].map(([key, label]) =>
                `<label>${label}<input name="${key}" type="datetime-local"></label>`).join('')}
              ${[['first_pass', '首次通过'], ['rework_within_14d', '14 天内返工'], ['repro_passed', '独立复跑通过']].map(([key, label]) =>
                `<label>${label}<select name="${key}"><option value="">待采集</option><option value="true">是</option><option value="false">否</option></select></label>`).join('')}
              ${[['model_cost_cny', '模型（元）'], ['compute_cost_cny', '算力（元）'], ['human_review_min', '人工复核（分钟）'],
                  ['wait_min', '等待（分钟）'], ['rollback_min', '返工（分钟）']].map(([key, label]) =>
                `<label>${label}<input name="${key}" type="number" min="0" step="any"></label>`).join('')}
            </div>
            <label><input name="authorized" type="checkbox" required> 已获授权将此样本纳入正式试点</label>
            <button class="btn ghost">保存样本</button>
            <p data-status role="status"></p>
          </form>
        </details>
      </div>`;
    main.appendChild(sec);

    const loaded = { git: false, bus: false, runners: false };
    let activeTab = 'git';
    let lastProjectKey = '';
    let mcpData = null;
    let gitConfig = null;
    let gitSaving = false;
    let ledgerRequest = 0;
    const lines = value => value.split('\n').map(line => line.trim()).filter(Boolean);
    const externalLink = (url, label) => /^https?:\/\//i.test(url || '')
      ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label || url)}</a>`
      : esc(label || '未关联');
    const costFields = {
      model_cost_cny: ['模型', '元'], compute_cost_cny: ['算力', '元'],
      human_review_min: ['人工复核', '分钟'], wait_min: ['等待', '分钟'], rollback_min: ['返工', '分钟'],
      human_cost_cny: ['工时折算', '元'], total_cost_cny: ['已知成本合计', '元'],
    };
    const ciLabel = {none: '无 CI 证据', pending: '等待 CI', success: '通过', failure: '失败'};
    const writebackLabel = {recorded_local: '已记录在站内', writing: '回写中', written_external: '已回写', write_failed: '回写失败'};

    async function openLedger(id) {
      const box = $('sfGitLedger');
      const seq = ++ledgerRequest;
      box.hidden = false;
      box.textContent = '读取交付核对单…';
      try {
        const r = await callApi(`/api/git/tasks/${id}/ledger`);
        if (seq !== ledgerRequest) return;
        if (!r?.ok) throw Error(r?.error || '读取失败');
        const l = r.ledger, h = l.human_signoff, s = h.signoff, c = l.cost_breakdown;
        const measure = (key, unit) => c[key] == null ? '待采集' : `${esc(c[key])} ${unit}`;
        const retry = ME?.role === 'admin' && h.writeback_retryable && h.backlink?.url && gitConfig?.allow_external_write;
        const canSign = !h.signed_off && l.task.assignee !== ME?.id && ['review', 'done'].includes(l.task.status);
        box.innerHTML = `
          <h3>交付核对单 · #${id} ${esc(l.task.title)} <button type="button" class="btn ghost" data-task-detail="agent:${Number(id)}">任务详情</button></h3>
          <div class="sf-grid2">
            <div>
              <p><strong>原始 Issue</strong> ${externalLink(l.issue.url, l.issue.key)} ${esc(l.issue.state)}</p>
              <p><strong>代码修订</strong> ${externalLink(l.revision.pr_url, l.revision.pr_key)} <code>${esc(l.revision.branch)}</code> <code>${esc(l.revision.head_sha || '未同步')}</code></p>
              <details><summary>站内文件修订（${l.revision.files.length}）</summary><ul>${l.revision.files.map(f => `<li>${esc(f.path)} · r${esc(f.rev)} · <code>${esc(f.sha)}</code></li>`).join('')}</ul></details>
              <p><strong>CI</strong> ${esc(ciLabel[l.ci_evidence.status] || l.ci_evidence.status)}</p>
              <ul>${l.ci_evidence.checks.map(x => `<li>${externalLink(x.url, x.name || x.key)} · ${esc(x.state)}</li>`).join('')}</ul>
              <details><summary>本轮测试证据（${l.ci_evidence.verification.length}）</summary><ul>${l.ci_evidence.verification.map(x => `<li><code>${esc(x.command)}</code> · 退出码 ${esc(x.exit)} · <code>${esc(x.output_sha256)}</code></li>`).join('')}</ul></details>
              <p><strong>人审</strong> ${s ? `${esc(s.by_name)} · ${esc(new Date(s.at * 1000).toLocaleString())} · ${esc(s.note)}` : '待签核'} ${esc(h.review_summary)}</p>
              ${h.revision_changed ? `<p>上次签核修订 <code>${esc(h.signed_head_sha || '未关联')}</code> · 当前修订待复核</p>` : ''}
              ${h.review_changed ? '<p>站内验收凭据已变更，当前成果待签核</p>' : ''}
              <ul>${l.task.accept_items.map(item => `<li>${esc(item.text)}</li>`).join('')}</ul>
              <p><strong>外部回写</strong> ${esc(writebackLabel[h.backlink?.status] || '待签核')} ${esc(h.backlink?.error || '')}</p>
              <ul>${(h.backlink?.targets || []).map(x => `<li>${externalLink(x.url)} · ${esc(writebackLabel[x.status] || '待回写')}${x.attempts ? ` · ${esc(x.attempts)} 次` : ''}</li>`).join('')}</ul>
              ${retry ? `<button class="btn ghost" data-ledger-retry="${Number(h.record_id)}" data-ledger-task="${id}">重试回写</button>` : ''}
            </div>
            <div><h4>全成本明细</h4><dl>${Object.entries(costFields).map(([key, [label, unit]]) => `<div><dt>${label}</dt><dd>${measure(key, unit)}</dd></div>`).join('')}</dl>
              ${canSign ? `<form id="sfGitSignoff" class="hx-form" data-task="${id}" data-head-sha="${esc(l.revision.head_sha)}">
                <label>签核备注<input name="note" maxlength="300"></label>
                ${Object.entries(costFields).slice(0, 5).map(([key, [label, unit]]) => `<label>${label}（${unit}）<input name="${key}" type="number" min="0" step="any" placeholder="${c[key] ?? '待采集'}"></label>`).join('')}
                <label><input name="require_ci_pass" type="checkbox" ${l.revision.head_sha ? 'checked' : ''}> 要求当前提交 CI 全部通过</label>
                <button class="btn ghost">人工终审签核</button>
              </form>` : ''}
            </div>
          </div><p data-ledger-status role="status"></p>`;
        box.scrollIntoView({block: 'start'});
      } catch (error) {
        if (seq === ledgerRequest) box.textContent = error.message;
      }
    }

    /* 第 26 步：外部仓库为主。令牌只写不读，只显示末四位；同步与历史迁移只有管理员能操作（服务端判断）。 */
    function gitExternalBox(config) {
      let box = $('sfGitExternalBox');
      if (!box) {
        box = document.createElement('div');
        box.id = 'sfGitExternalBox';
        $('sfGitWriteOptions').after(box);
      }
      const admin = ME?.role === 'admin';
      box.innerHTML = `<label class="check-field"><input type="checkbox" id="sfGitExternal" ${config.external_mode ? 'checked' : ''} ${admin ? '' : 'disabled'}> 外部仓库为主：每个任务推到对应分支，验收通过后自动创建 PR / MR</label>
        <div class="f"><label class="lb" for="sfGitUser">推送用户名（Gitee 需要；GitHub、GitLab 可留空）</label><input id="sfGitUser" value="${esc(config.external_username || '')}" ${admin ? '' : 'disabled'}></div>
        <p class="sub">访问密钥：${config.has_external_token ? '已配置（末四位 ' + esc(config.external_token_tail) + '）' : '未配置'}。没有开启时继续使用内置仓库，行为不变。</p>
        ${admin && config.external_mode ? '<div class="row"><button type="button" class="btn ghost" id="sfGitSyncNow">立即同步</button><button type="button" class="btn ghost" id="sfGitMigrate">把内置仓库历史推到外部仓库</button></div>' : ''}
        <p class="sub" role="status" id="sfGitExtMsg"></p>`;
      $('sfGitSyncNow')?.addEventListener('click', async () => {
        const r = await callApi('/api/git/external/sync', {});
        $('sfGitExtMsg').textContent = r?.ok ? `已推送 ${r.pushed || 0} 个任务分支，创建 ${r.prs || 0} 个 PR/MR${r.errors ? `，${r.errors} 个失败（请检查访问密钥权限）` : ''}` : (r?.error || '同步失败，请稍后再试');
      });
      $('sfGitMigrate')?.addEventListener('click', async () => {
        if (!confirm('把内置仓库的全部历史推到外部仓库？远端默认分支已有内容时推到 teamagent/history 分支。可以重复执行。')) return;
        const r = await callApi('/api/git/external/migrate', {});
        $('sfGitExtMsg').textContent = r?.ok ? `已推送 ${r.revisions} 个修订到分支 ${r.branch}` : (r?.error || '迁移失败，请稍后再试');
      });
    }

    function applyGitConfig(config) {
      gitConfig = config;
      $('sfGitProv').value = config.provider || 'github';
      $('sfGitRepo').value = config.repo_url || '';
      $('sfGitBranch').value = config.default_branch || 'main';
      $('sfGitEn').checked = !!config.enabled;
      $('sfGitWriteOptions').hidden = ME?.role !== 'admin';
      $('sfGitWrite').checked = !!config.allow_external_write;
      $('sfGitToken').value = '';
      $('sfGitToken').placeholder = config.has_external_token ? '已配置 · 输入新访问密钥可替换' : '外部评论访问密牌';
      $('sfGitApiBase').value = config.external_api_base || '';
      $('sfGitClearToken').checked = false;
      $('sfGitWebhookRow').hidden = !config.webhook_path;
      $('sfGitWebhook').value = config.webhook_path ? location.origin + config.webhook_path : '';
      $('sfGitStatus').textContent = config.enabled ? (config.has_webhook_secret ? '已启用，密钥已配置' : '已启用，等待配置密钥') : (config.disconnected_at ? '已解除接入（历史记录仍可读）' : '未启用');
      $('sfGitSave').hidden = $('sfGitRotate').hidden = ME?.role !== 'admin';
      $('sfGitDisconnect').hidden = ME?.role !== 'admin' || !config.enabled;
      $('sfGitBundle').textContent = ME?.role === 'admin' ? '导出 Git 修订包' : '导出 Git 快照';
      $('sfGitRotate').textContent = config.has_webhook_secret ? '轮换 Webhook 密钥' : '生成 Webhook 密钥';
      gitExternalBox(config);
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
            allow_external_write: $('sfGitWrite').checked,
            external_api_base: $('sfGitApiBase').value.trim(),
            ...($('sfGitExternal') ? {external_mode: $('sfGitExternal').checked, external_username: $('sfGitUser').value.trim()} : {}),
            ...($('sfGitClearToken').checked ? {external_token: ''} :
                $('sfGitToken').value.trim() ? {external_token: $('sfGitToken').value.trim()} : {}),
            ...(rotate ? { rotate_secret: true } : {}),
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
      const meta = document.getElementById('sfMcpMeta');
      const idemWrap = document.getElementById('sfMcpIdemWrap');
      const idemEl = document.getElementById('sfMcpIdem');
      if (!mcpData) return;
      if (meta) {
        const mcpVers = (mcpData.protocols || []).join(', ');
        const a2aVers = (mcpData.a2a_protocols || ['0.2']).join(', ');
        const steps = (mcpData.workflow_steps || []).join(' → ');
        meta.textContent = `MCP 兼容版本: ${mcpVers} · A2A 版本: ${a2aVers}` + (steps ? ` · 推荐联调动作: ${steps}` : '');
      }
      if (idemWrap && idemEl) {
        idemWrap.hidden = !mcpData.idempotency_example;
        idemEl.textContent = mcpData.idempotency_example ? JSON.stringify(mcpData.idempotency_example, null, 2) : '';
      }
    }

    async function loadTab(tab, force) {
      if (loaded[tab] && !force) return;
      if (!featureOn(tab)) return;   // 模块未启用：不发请求
      loaded[tab] = true;
      if (tab === 'git') {
        const [gcfg, wt, linksRes, delRes] = await Promise.all([
          callApi('/api/git/config').catch(() => null),
          callApi('/api/git/worktrees').catch(() => null),
          callApi('/api/git/links').catch(() => null),
          ME?.role === 'admin' ? callApi('/api/git/deliveries').catch(() => null) : Promise.resolve(null),
        ]);
        if (gcfg?.ok && gcfg.config) applyGitConfig(gcfg.config);
        else $('sfGitStatus').textContent = gcfg?.error || '读取 Git 配置失败，请刷新重试。';
        const wtEl = document.getElementById('sfWorktrees');
        const assignee = $('sfGitIssueForm').elements.assignee;
        assignee.replaceChildren(new Option('当前成员', ''), ...(wt?.assignees || [])
          .filter(m => m.id !== ME?.id).map(m => new Option(m.name, m.id)));
        if (wt && wt.ok && wt.worktrees && wt.worktrees.length) {
          wtEl.innerHTML = '<table class="sf-table"><thead><tr><th>任务</th><th>特性分支</th><th>状态</th></tr></thead><tbody>' +
            wt.worktrees.map(w => `<tr><td><button class="btn ghost" data-ledger-task="${Number(w.task_id)}">#${w.task_id} ${esc(w.title)}</button></td><td><code>${esc(w.branch)}</code></td><td><span class="sf-pill">${esc(w.status)}</span></td></tr>`).join('') +
            '</tbody></table>';
        } else {
          wtEl.textContent = wt?.ok ? '暂无任务可生成分支名。' : '读取任务分支建议失败，请刷新重试。';
        }
        const lnEl = document.getElementById('sfGitLinks');
        if (lnEl) {
          const rows = linksRes?.ok ? (linksRes.links || []) : [];
          lnEl.innerHTML = rows.length
            ? '<table class="sf-table"><thead><tr><th>外部标识</th><th>类型</th><th>任务</th><th>状态/提交</th></tr></thead><tbody>' +
              rows.slice(0, 8).map(l => `<tr><td>${l.url ? `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.external_key || l.remote_id.slice(0, 10))}</a>` : esc(l.external_key || l.remote_id.slice(0, 10))}</td><td>${esc(l.kind)}</td><td>#${l.task_id}</td><td><span class="sf-pill">${esc(l.state)}</span>${l.head_sha ? ' <code>' + esc(l.head_sha.slice(0, 7)) + '</code>' : ''}</td></tr>`).join('') +
              '</tbody></table>'
            : '<span class="sf-muted">暂无外部关联记录。</span>';
        }
        const dlEl = document.getElementById('sfGitDeliveries');
        if (dlEl && delRes?.ok) {
          const failed = (delRes.deliveries || []).filter(d => d.status === 'failed');
          dlEl.innerHTML = failed.length
            ? failed.slice(0, 5).map(d => `<div class="sf-row"><span class="sf-muted">投递失败 ${esc(d.delivery_id.slice(0, 16))}：${esc(d.error || '')}</span><button type="button" class="btn ghost" data-git-retry="${esc(d.delivery_id)}">重试</button></div>`).join('')
            : '';
        }
      } else if (tab === 'bus') {
        const mcp = await callApi('/api/me/mcp-config').catch(() => null);
        if (mcp && mcp.ok) { mcpData = mcp; renderMcp(); }
      } else if (tab === 'runners') {
        const [rn, rj] = await Promise.all([
          callApi('/api/runners').catch(() => null),
          (window.TeamAgentWorkspace ? window.TeamAgentWorkspace.runnerJobs(callApi) : callApi('/api/runners/jobs')).catch(() => null),
        ]);
        if (rn) rn._jobs = rj?.ok ? (rj.jobs || []) : [];
        renderRunners(sec, rn);
      } else if (tab === 'pilot') {
        const isAdm = ME?.role === 'admin';
        const projectKey = lastProjectKey;
        $('sfPilotConfig').hidden = !isAdm;
        const srcMode = $('sfPilotSource')?.value || 'real_pilot';
        const config = await callApi('/api/pilot/config').catch(() => null);
        if (projectKey !== lastProjectKey) return;
        $('sfPilotRecord').hidden = !config?.ok || srcMode !== 'real_pilot';
        if (config?.ok) {
          const sample = $('sfPilotRecordForm').elements;
          sample.task_tag.replaceChildren(new Option(`对照组 · ${config.config.baseline_tag}`, config.config.baseline_tag),
            new Option(`实验组 · ${config.config.teamagent_tag}`, config.config.teamagent_tag));
          $('sfPilotAnomalies').replaceChildren(...config.config.anomaly_categories.map(category => new Option(category, category)));
          if (isAdm) {
            const f = $('sfPilotForm').elements;
            for (const [key, value] of Object.entries(config.config)) {
              const field = f.namedItem(key);
              if (!field) continue;
              if (field.type === 'checkbox') field.checked = Boolean(value);
              else field.value = Array.isArray(value) ? value.join('\n') : value;
            }
          }
        }
        for (const id of ['sfPilotSeed', 'sfPilotCsv', 'sfPilotMd']) if ($(id)) $(id).hidden = !isAdm;
        const r = await callApi('/api/pilot/metrics?source=' + encodeURIComponent(srcMode)).catch(() => null);
        if (projectKey !== lastProjectKey || srcMode !== $('sfPilotSource').value) return;
        const box = $('sfPilotOut');
        if (r?.ok && r.report) {
          const rep = r.report, ta = rep.teamagent, ba = rep.baseline, cov = rep.coverage, cmp = rep.comparison;
          box.innerHTML = `<p><b>当前视图：</b>${srcMode === 'real_pilot' ? '正式试点（仅已授权真实记录）' : '演练/口径验算（不计入正式结论）'} · <b>扩点建议：</b>${esc(cmp.expand_decision || '')}</p>` +
            `<p><b>数据覆盖：</b>已授权真实试点 ${cov.real_pilot_records} 条（${esc(cov.real_pilot_status)}） · 未授权真实 ${cov.unauthorized_real_records || 0} 条 · 合成演练 ${cov.synthetic_demo_records} 条 · ${esc(cov.conclusion_scope)}</p>` +
            `<table class="sf-table"><thead><tr><th>指标</th><th>对照流程</th><th>TeamAgent</th><th>分子/分母与缺失</th></tr></thead><tbody>` +
            `<tr><td>每周独立可复核交付团队数（主指标）</td><td>${ba.weekly_independent_teams.value}</td><td><b>${ta.weekly_independent_teams.value}</b>（二次交付 ${ta.weekly_independent_teams.second_delivery_team_count}）</td><td>${ta.weekly_independent_teams.numerator}/${ta.weekly_independent_teams.denominator}</td></tr>` +
            `<tr><td>首次通过率</td><td>${ba.first_pass_rate.value ?? '—'}</td><td>${ta.first_pass_rate.value ?? '—'}</td><td>${ta.first_pass_rate.numerator}/${ta.first_pass_rate.denominator}（缺失 ${ta.first_pass_rate.missing_count}）</td></tr>` +
            `<tr><td>确认到人审通过均值（小时）</td><td>${ba.confirm_to_approve_hours.mean ?? '—'}</td><td>${ta.confirm_to_approve_hours.mean ?? '—'}${cmp.cycle_improvement_pct != null ? `（改善 ${cmp.cycle_improvement_pct}%）` : ''}</td><td>${ta.confirm_to_approve_hours.denominator} 项（缺失 ${ta.confirm_to_approve_hours.missing_count}）</td></tr>` +
            `<tr><td>14 天内返工率</td><td>${ba.rework_14d_rate.value ?? '—'}</td><td>${ta.rework_14d_rate.value ?? '—'}</td><td>${ta.rework_14d_rate.numerator}/${ta.rework_14d_rate.denominator}（缺失 ${ta.rework_14d_rate.missing_count}）</td></tr>` +
            `<tr><td>科研复跑通过数</td><td>${ba.research_repro_passed.value}</td><td>${ta.research_repro_passed.value}</td><td>${ta.research_repro_passed.numerator}/${ta.research_repro_passed.denominator}</td></tr>` +
            `<tr><td>每份合格成果总成本（CNY）</td><td>${ba.cost_per_qualified_cny.value ?? '—'}</td><td>${ta.cost_per_qualified_cny.value ?? '—'}${cmp.unit_cost_reduction_pct != null ? `（降低 ${cmp.unit_cost_reduction_pct}%）` : ''}</td><td>¥${ta.cost_per_qualified_cny.numerator}/${ta.cost_per_qualified_cny.denominator}（缺失成本 ${ta.cost_per_qualified_cny.missing_count}）</td></tr>` +
            `</tbody></table>`;
        } else {
          box.textContent = r?.error || '读取试点测量指标失败。';
        }
      }
    }

    sec.addEventListener('click', async e => {
      if (e.target.closest('[data-open-access]')) { hubManage('connection'); return; }
      const tab = e.target.closest('[data-sftab]');
      if (tab) {
        activeTab = tab.dataset.sftab;
        sec.querySelectorAll('[data-sftab]').forEach(b => { b.classList.toggle('on', b === tab); b.setAttribute('aria-selected', b === tab ? 'true' : 'false'); });
        sec.querySelectorAll('[data-sfpane]').forEach(p => p.classList.toggle('on', p.dataset.sfpane === activeTab));
        loadTab(activeTab, false);
        return;
      }
      if (e.target.hasAttribute('data-sf-refresh')) { loadTab(activeTab, true); return; }
      if (e.target.id === 'sfGitSave' || e.target.id === 'sfGitRotate') return saveGitConfig(e.target, e.target.id === 'sfGitRotate');
      if (e.target.id === 'sfGitDisconnect') {
        if (!confirm('确认解除 Git 接入？解除后不再接收新 Webhook，但历史关联与交付记录保留可读。')) return;
        return withBtn(e.target, async () => {
          const r = await callApi('/api/git/disconnect', {});
          if (r?.ok) { applyGitConfig(r.config); $('sfGitMsg').textContent = '已解除接入，历史关联与交付记录保留可读。'; }
          else $('sfGitMsg').textContent = r?.error || '解除接入失败';
        });
      }
      if (e.target.id === 'sfGitExportDel') {
        return withBtn(e.target, async () => {
          try { await downloadHubFile('/api/git/deliveries/export?fmt=md', 'git-deliveries.md', 'GET'); $('sfGitMsg').textContent = ''; }
          catch (error) { $('sfGitMsg').textContent = error.message; }
        });
      }
      if (e.target.dataset.gitRetry) {
        const did = e.target.dataset.gitRetry;
        return withBtn(e.target, async () => {
          const r = await callApi('/api/git/deliveries/' + encodeURIComponent(did) + '/retry', {});
          $('sfGitMsg').textContent = r?.ok ? '投递已重试成功。' : (r?.error || '重试失败');
          loadTab('git', true);
        });
      }
      if (e.target.id === 'sfGitBundle') {
        return withBtn(e.target, async () => {
          const msg = $('sfGitMsg');
          const history = ME?.role === 'admin' ? '?history=1' : '';
          try { await downloadHubFile('/api/git/export-bundle' + history, 'teamagent-workspace.bundle', 'POST'); msg.textContent = ''; }
          catch (error) { msg.textContent = error.message; }
        });
      }
      if (e.target.id === 'sfRjRecover') {
        return withBtn(e.target, async () => {
          const r = await callApi('/api/runners/jobs/recover', {});
          toast(r?.ok ? `已恢复 ${r.count} 个中断作业` : (r?.error || '恢复失败'), r?.ok ? 'ok' : 'bad');
          loadTab('runners', true);
        });
      }
      if (e.target.dataset.rnCtrl) {
        const rid = e.target.dataset.rnCtrl, act = e.target.dataset.rnAct;
        return withBtn(e.target, async () => {
          const r = await callApi('/api/runners/' + encodeURIComponent(rid) + '/control', { action: act });
          toast(r?.ok ? `节点 ${rid} 已更新为 ${r.runner?.status}` : (r?.error || '操作失败'), r?.ok ? 'ok' : 'bad');
          loadTab('runners', true);
        });
      }
      if (e.target.dataset.rjStop) {
        const jid = e.target.dataset.rjStop;
        return withBtn(e.target, async () => {
          const r = await callApi('/api/runners/jobs/' + encodeURIComponent(jid) + '/stop', {});
          toast(r?.ok ? '作业已人工停止' : (r?.error || '停止失败'), r?.ok ? 'ok' : 'bad');
          loadTab('runners', true);
        });
      }
      if (e.target.id === 'sfPilotSeed') {
        return withBtn(e.target, async () => {
          const r = await callApi('/api/pilot/seed-synthetic', {});
          $('sfPilotMsg').textContent = r?.ok ? `已载入 ${r.inserted} 条合成演练记录（source=synthetic_demo）。` : (r?.error || '载入失败');
          loadTab('pilot', true);
        });
      }
      if (e.target.id === 'sfPilotCsv' || e.target.id === 'sfPilotMd') {
        const isCsv = e.target.id === 'sfPilotCsv';
        return withBtn(e.target, async () => {
          try { await downloadHubFile('/api/pilot/export?fmt=' + (isCsv ? 'csv' : 'md'), isCsv ? 'pilot-records.csv' : 'pilot-report.md', 'GET'); }
          catch (err) { $('sfPilotMsg').textContent = err.message; }
        });
      }
      if (e.target.id === 'sfGitCopyWebhook' || e.target.id === 'sfGitCopySecret') {
        const field = $(e.target.id === 'sfGitCopyWebhook' ? 'sfGitWebhook' : 'sfGitSecret');
        if (copyText(field.value)) toast('已复制', 'ok');
        else { field.focus(); field.select(); }
      }
      if (e.target.id === 'sfMcpCopyIdem') {
        const text = ($('sfMcpIdem').textContent || '').trim();
        if (!text) { toast('调用示例为空', 'bad'); return; }
        if (copyText(text)) toast('调用示例已复制', 'ok');
        else toast('复制失败，请手动选中复制', 'bad');
      }
    });
    sec.addEventListener('click', async e => {
      const b = e.target.closest('[data-ledger-task]');
      if (!b) return;
      if (!b.dataset.ledgerRetry) return openLedger(Number(b.dataset.ledgerTask));
      await withBtn(b, async () => {
        try {
          const r = await callApi(`/api/git/deliveries/${b.dataset.ledgerRetry}/retry-writeback`, {});
          if (!r?.ok) throw Error(r?.error || '回写失败');
          await openLedger(Number(b.dataset.ledgerTask));
        } catch (error) { $('sfGitLedger').querySelector('[data-ledger-status]').textContent = error.message; }
      });
    });
    sec.addEventListener('submit', async e => {
      const f = e.target, values = Object.fromEntries(new FormData(f));
      let path, body;
      if (f.id === 'sfGitIssueForm') {
        path = '/api/git/issues/bind-task';
        body = {issue_url: values.url, issue_key: values.key, title: values.title,
          ...(values.assignee ? {assignee: Number(values.assignee)} : {}),
          owns: lines(values.owns), accept_items: lines(values.accept).map((text, i) => ({id: `req-${i + 1}`, text, kind: 'check', required: true}))};
      } else if (f.id === 'sfPilotForm') {
        path = '/api/pilot/config';
        body = {...values, anomaly_categories: lines(values.anomaly_categories),
          authorize_git_deliveries: values.authorize_git_deliveries === 'on'};
      } else if (f.id === 'sfPilotRecordForm') {
        path = '/api/pilot/records';
        body = {
          task_tag: values.task_tag, track: values.track, task_ref: values.task_ref, dedup_key: values.task_ref,
          team_label: values.team_label, authorized: values.authorized === 'on', qualified: values.outcome === 'qualified',
          failure_reason: values.outcome === 'prestart_cancelled' ? values.outcome : values.failure_reason.trim() ||
            (values.outcome === 'failed' ? 'unclassified_failure' : ''),
        };
        for (const key of ['confirmed_at', 'approved_at', 'delivered_at']) {
          if (values[key]) body[key] = new Date(values[key]).getTime() / 1000;
        }
        for (const key of ['first_pass', 'rework_within_14d', 'repro_passed']) {
          if (values[key]) body[key] = values[key] === 'true';
        }
        for (const key of Object.keys(costFields).slice(0, 5)) {
          if (values[key] !== '') body[key] = Number(values[key]);
        }
      } else if (f.id === 'sfGitSignoff') {
        path = `/api/git/tasks/${f.dataset.task}/signoff`;
        body = {note: values.note, head_sha: f.dataset.headSha, require_ci_pass: values.require_ci_pass === 'on'};
        for (const key of Object.keys(costFields).slice(0, 5)) if (values[key] !== '') body[key] = Number(values[key]);
      } else return;
      e.preventDefault();
      const status = f.querySelector('[data-status]') || $('sfGitLedger').querySelector('[data-ledger-status]');
      await withBtn(e.submitter || f.querySelector('button'), async () => {
        try {
          const r = await callApi(path, body);
          if (!r?.ok) throw Error(r?.error || '保存失败');
          status.textContent = '已保存';
          if (f.id === 'sfPilotRecordForm') f.reset();
          if (r.task_id) { f.reset(); f.closest('details').open = false; await openLedger(r.task_id); loadTab('git', true); }
          else if (r.record_id) await openLedger(Number(f.dataset.task));
          else loadTab('pilot', true);
        } catch (error) { status.textContent = error.message; }
      });
    });
    document.getElementById('sfPilotSource')?.addEventListener('change', () => loadTab('pilot', true));

    devCtrl = {
      el: sec,
      sync(projectKey, pilotOnly = false) {
        sec.hidden = false;
        if (!projectKey || projectKey === lastProjectKey) return;
        lastProjectKey = projectKey;
        sec.querySelector('h2').textContent = pilotOnly ? '科研试点测量' : '研发控制平面 · Git / A2A / 算力';
        sec.querySelector('[role="tablist"]').hidden = pilotOnly;
        activeTab = pilotOnly ? 'pilot' : activeTab;
        if (!pilotOnly && !featureOn(activeTab)) activeTab = 'git';   // 模块关闭后回到 Git 集成
        sec.querySelectorAll('[data-sftab]').forEach(tab => {
          const selected = tab.dataset.sftab === activeTab;
          tab.classList.toggle('on', selected);
          tab.setAttribute('aria-selected', String(selected));
        });
        sec.querySelectorAll('[data-sfpane]').forEach(pane => pane.classList.toggle('on', pane.dataset.sfpane === activeTab));
        $('sfPilotRecord').hidden = true;
        $('sfPilotRecordForm').reset();
        ++ledgerRequest;
        $('sfGitLedger').hidden = true;
        const link = new URLSearchParams(location.search);
        if (!pilotOnly && !openedBacklink && /^\d+$/.test(link.get('ledger') || '') &&
            link.get('team') === ME?.team_id && link.get('project') === PROJECT_ID) {
          openedBacklink = true;
          openLedger(Number(link.get('ledger')));
        }
        loaded.git = loaded.bus = loaded.runners = false;
        $('sfGitBundle').textContent = ME?.role === 'admin' ? '导出 Git 修订包' : '导出 Git 快照';
        loadTab(activeTab, true);
      },
      hide() { sec.hidden = true; },
    };
    return devCtrl;
  }

  function ensureResearchPanel() {
    if (researchCtrl) return researchCtrl;
    const main = document.getElementById('project-tools-body');
    if (!main) return null;
    const sec = document.createElement('section');
    sec.id = 'surface-research-panel';
    sec.className = 'panel surface-panel';
    sec.hidden = true;
    sec.innerHTML = `
      <div class="surface-panel-head">
        <h2>科研复现与算力</h2>
        <div class="surface-tabs">
          <div class="surface-tabs" role="tablist" aria-label="科研复现与算力">
            <button type="button" role="tab" aria-selected="true" class="on" data-sftab="repro">可复现容器包</button>
            <button type="button" role="tab" aria-selected="false" data-sftab="runners" data-feature="runners" hidden>算力节点</button>
          </div>
          <button type="button" data-sf-refresh title="刷新当前标签数据">刷新</button>
        </div>
      </div>
      <div class="sf-pane on" data-sfpane="repro">
        <div class="sf-row">
          <select id="sfPaperSel" aria-label="选择论文"><option value="">选择论文…</option></select>
          <button type="button" class="btn ghost" id="sfReproBtn">下载论文复现 ZIP</button>
        </div>
        <div id="sfReproStatus" class="sf-muted" role="status">包含论文关联脚本、资料、Dockerfile 和 SHA-256 清单。</div>
      </div>
      <div class="sf-pane" data-sfpane="runners"><div data-sf-runners class="sf-muted">等待加载…</div></div>
`;
    main.prepend(sec);

    const loaded = { repro: false, runners: false, skills: false };
    let activeTab = 'repro';
    let lastProjectKey = '';

    async function loadTab(tab, force) {
      if (loaded[tab] && !force) return;
      if (!featureOn(tab)) return;   // 模块未启用：不发请求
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
        renderRunners(sec, await callApi('/api/runners').catch(() => null));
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
      if (e.target.hasAttribute('data-sf-refresh')) { loadTab(activeTab, true); return; }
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

    researchCtrl = {
      el: sec,
      sync(projectKey) {
        sec.hidden = false;
        if (!projectKey || projectKey === lastProjectKey) return;
        lastProjectKey = projectKey;
        loaded.repro = loaded.runners = loaded.skills = false;
        if (!featureOn(activeTab)) {   // 算力模块关闭后回到复现容器包
          activeTab = 'repro';
          sec.querySelectorAll('[data-sftab]').forEach(b => { b.classList.toggle('on', b.dataset.sftab === 'repro'); b.setAttribute('aria-selected', String(b.dataset.sftab === 'repro')); });
          sec.querySelectorAll('[data-sfpane]').forEach(p => p.classList.toggle('on', p.dataset.sfpane === 'repro'));
        }
        loadTab(activeTab, true);
      },
      hide() { sec.hidden = true; },
    };
    return researchCtrl;
  }

  window.refreshSurfacePanel = (pid, kind) => {
    const rawKind = kind === 'research' ? 'research' : kind === 'general' ? 'general' : 'dev';
    const k = rawKind === 'research' ? 'research' : 'dev';
    document.body.dataset.kind = k;
    const paperLink = document.getElementById('workspace-paper-link');
    if (paperLink) paperLink.hidden = k !== 'research';
    const tools = document.getElementById('delivery-tools-tab');
    if (tools) {
      const showTools = k === 'research' || featureOn('runners') || featureOn('pilot') || featureOn('a2a');
      tools.hidden = !showTools;
      tools.textContent = k === 'research'
        ? ['论文复现', featureOn('runners') && '算力', featureOn('pilot') && '试点'].filter(Boolean).join('、').replace(/、([^、]+)$/, '与$1')
        : ['接入', featureOn('runners') && '算力'].filter(Boolean).join('、').replace(/、([^、]+)$/, '与$1');
    }
    const engTab = document.querySelector('[data-delivery-tab="engine"]');
    if (engTab) engTab.hidden = !featureOn('forge');
    const badge = document.getElementById('projectKindBadge');
    if (badge) {
      badge.hidden = false;
      badge.textContent = rawKind === 'research' ? '科研项目' : rawKind === 'general' ? '通用项目' : '研发项目';
    }
    const taskTitle = document.getElementById('project-tasks-title');
    if (taskTitle) {
      taskTitle.textContent = k === 'research' ? '任务与人工待办' : '任务';
    }
    document.title = rawKind === 'research' ? 'TeamAgent · 科研项目工作台' : rawKind === 'general' ? 'TeamAgent · 通用项目工作台' : 'TeamAgent · 研发项目工作台';

    const tool = document.getElementById('manage-project-tools');
    const link = new URLSearchParams(location.search);
    const ledger = k === 'dev' && /^\d+$/.test(link.get('ledger') || '') &&
      link.get('team') === ME?.team_id && link.get('project') === pid;
    const oldSection = ['#surface-dev-panel','#surface-research-panel'].includes(location.hash);
    if (!tool.open && (ledger && !openedBacklink || oldSection && !tool.dataset.legacyLink)) {
      if (oldSection) tool.dataset.legacyLink = '1';
      hubManage('project-tools');
    }
    if (!tool.open) return;
    /* 功能开关变化时也重新同步面板（关闭的模块回到默认标签） */
    const projectKey = (ME?.team_id || '') + ':' + (pid || PROJECT_ID || '') + ':' + featureSignature();
    if (k === 'research') {
      ensureResearchPanel()?.sync(projectKey);
    } else {
      researchCtrl?.hide();
    }
    if (k === 'research' && !featureOn('pilot')) devCtrl?.hide();
    else ensureDevPanel()?.sync(projectKey, k === 'research');
  };

  function init() {
    applyBranding();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
