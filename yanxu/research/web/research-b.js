(function () {
  "use strict";
  var APP_URL = "https://tokendance.space/apps/01MA782FZH7PN4K0DD5RVR7CE6";
  var GATEWAY = "https://tokendance.space/gateway/v1";
  var apiKey = null;
  var codeVerifier = null;
  var privateMap = Object.create(null);
  var privateOriginal = "";
  var privateMasked = "";
  var latestResults = Object.create(null);
  var latestCardPayload = Object.create(null);
  var latestBundles = Object.create(null);
  var workspaceMode = "personal";
  var teamHubData = null;
  var curvePoints = [];
  var curveImage = null;
  var curveInited = false;
  var personalIdentity = { label: "本机访客", mode: "guest", logged_in: false };

  function $(id) { return document.getElementById(id); }
  function show(id, value) { var el = $(id); if (el) el.textContent = value; }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function setStatus(id, value, cls) {
    var el = $(id); if (!el) return;
    el.textContent = value; el.className = "inline-note" + (cls ? " " + cls : "");
  }
  function switchTab(id) {
    document.querySelectorAll(".section").forEach(function (s) { s.classList.toggle("active", s.id === "tab-" + id); });
    document.querySelectorAll(".tab").forEach(function (b) { b.classList.toggle("active", b.getAttribute("data-tab") === id); });
    if (id === "records") loadRecords();
    if (id === "team") loadTeamHub();
    if (id === "curve") { initCurve(); drawCurveCanvas(); }
  }
  function clientId() {
    try {
      var k = "yanxu_client_id", v = window.localStorage.getItem(k);
      if (!v) {
        v = "c" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
        window.localStorage.setItem(k, v);
      }
      return v;
    } catch (_) { return "local"; }
  }
  function downloadText(filename, text, mime) {
    var blob = new Blob([text], { type: (mime || "text/plain") + ";charset=utf-8" });
    var url = URL.createObjectURL(blob), a = document.createElement("a");
    a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1200);
  }
  function openHtml(html) {
    var blob = new Blob([html], { type: "text/html;charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var win = window.open(url, "_blank", "noopener,noreferrer");
    if (!win) downloadText("yanxu-card.html", html, "text/html");
    setTimeout(function () { URL.revokeObjectURL(url); }, 30000);
  }
  async function apiJson(url, options) {
    var res = await fetch(url, options || {}), body = await res.text(), data;
    try { data = JSON.parse(body); } catch (_) { data = { ok: false, error: "服务返回了无法读取的内容（HTTP " + res.status + "）" }; }
    if (!res.ok) data.ok = false;
    return data;
  }
  function displayResult(scene, data, outId) {
    latestResults[scene] = data;
    show(outId, JSON.stringify(data, null, 2));
    var actions = $(scene + "-actions");
    if (actions) actions.style.display = data && data.ok !== false ? "flex" : "none";
  }

  /* ---------------- 我的研究记录 ---------------- */
  async function loadRecords() {
    var r = await apiJson("/api/research-b/me/records", { headers: { "X-Yanxu-Client": clientId() } });
    var list = $("records-list"); if (!list) return;
    personalIdentity = { label: r.owner_label || r.owner || "本机访客", mode: r.mode || "guest", logged_in: !!r.logged_in };
    updateWorkspaceChip();
    $("records-owner").textContent = "记录归属：" + (r.owner_label || r.owner || "访客") + (r.logged_in ? "（已登录，" + (r.username || r.mode) + "）" : "（个人空间 · 本机标识）") + " · 共 " + ((r.records || []).length) + " 条";
    if (!r.records || !r.records.length) { list.innerHTML = '<p class="inline-note" style="margin-top:14px">还没有保存过记录。运行任意工具后点击“保存到我的研究记录”。</p>'; return; }
    list.innerHTML = r.records.slice().reverse().map(function (rec) {
      var detail = esc(JSON.stringify(rec.summary || {}));
      return '<div class="record"><div class="record-head"><h4>' + esc(rec.title) + '</h4><small>' + esc(rec.created_at) +
        '</small><button class="del" data-action="record-delete" data-id="' + esc(rec.id) + '">删除</button></div>' +
        '<small>' + esc(rec.scene) + ' · ' + detail.slice(0, 260) + '</small></div>';
    }).join("");
  }
  async function saveRecord(scene, title, summary) {
    var data = await apiJson("/api/research-b/me/records", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Yanxu-Client": clientId() },
      body: JSON.stringify({ title: title, scene: scene, summary: summary || {} }),
    });
    if (data.ok) { alert("已保存到“我的研究记录”。"); loadRecords(); }
    else alert(data.error || "保存失败");
  }

  /* ---------------- 一页案例卡按需渲染 ---------------- */
  async function renderCard(scene, body) {
    var btnText = "正在生成一页案例卡…";
    var t = $("toast"); if (t) t.textContent = btnText;
    try {
      var data = await apiJson("/api/research-b/card/render", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!data.ok) { alert(data.error || "渲染失败"); return; }
      latestCardPayload[scene] = data;
      openHtml(data.html);
    } catch (_) { alert("渲染服务暂时不可用，请稍后重试。"); }
  }

  /* ---------------- B02 文献 ---------------- */
  function renderCompareView(data) {
    var s = data.summary || {}, cite = data.citations || [], quant = data.quant_matrix || [];
    var html = '<div class="kpis" style="margin-top:8px">' +
      '<div class="kpi"><strong>' + esc(s.doc_count || 0) + ' 篇 / ' + esc(s.chunk_count || 0) + ' 锚点</strong><span>doc_anchor_lib 段落锚点</span></div>' +
      '<div class="kpi"><strong>' + esc(s.verified_count || 0) + ' 条已核实</strong><span>Crossref / arXiv 元数据核验</span></div>' +
      '<div class="kpi"><strong>' + esc(s.blocked_unverified_count || 0) + ' 条未核实被拦截</strong><span>不写入 BibTeX</span></div>' +
      '<div class="kpi"><strong>' + esc(s.total_tokens_est || 0) + ' tokens</strong><span>' + (s.within_1m_budget ? "1M 预算内" : "超过 1M") + '</span></div></div>';
    if (cite.length) {
      html += '<table class="res"><thead><tr><th>DOI / 锚点</th><th>核验状态</th><th>来源</th><th>说明</th></tr></thead><tbody>' +
        cite.map(function (c) {
          return '<tr><td>' + esc(c.doi) + '<br><small class="inline-note">' + esc(c.anchor_id) + '</small></td><td class="' +
            (c.status === "VERIFIED" ? "ok" : "warn") + '">' + esc(c.status) + '</td><td>' + esc(c.source) + '</td><td>' +
            esc((c.canonical && c.canonical.title) || c.reason || "") + '</td></tr>';
        }).join("") + '</tbody></table>';
    } else {
      html += '<p class="inline-note" style="margin-top:10px">未检测到 DOI。可在文本中写 DOI: 10.xxxx/... 进行核验。</p>';
    }
    if (quant.length) {
      html += '<table class="res"><thead><tr><th>指标</th><th>文献</th><th>锚点</th><th>数值</th><th>上下文</th></tr></thead><tbody>' +
        quant.slice(0, 20).map(function (q) {
          return '<tr><td>' + esc(q.metric) + '</td><td>' + esc(q.doc_id) + '</td><td>' + esc(q.anchor_id) + '</td><td>' + esc(q.value) + '</td><td>' + esc(q.context) + '</td></tr>';
        }).join("") + '</tbody></table>';
    }
    $("lit-view").innerHTML = html;
    $("lit-badge").textContent = "引擎：" + (data.engines_used || []).join("、");
  }
  async function runCompare(offline) {
    var files = Array.from(($("lit-files") || {}).files || []);
    var pasted = ($("lit-text").value || "").trim();
    if (!files.length && !pasted) { show("lit-out", "请先选择文献文件或粘贴需要整理的文本。"); return; }
    show("lit-out", "正在读取文献并核对引用…");
    try {
      var data;
      if (files.length) {
        var fd = new FormData(); files.forEach(function (f) { fd.append("files", f, f.name); });
        if (pasted) fd.append("text", pasted);
        fd.append("offline", offline ? "true" : "false");
        data = await apiJson("/api/research-b/run/compare", { method: "POST", body: fd });
      } else {
        data = await apiJson("/api/research-b/run/compare", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ docs: [{ filename: "pasted-research-text.md", content: pasted }], offline: !!offline }),
        });
      }
      if (data.ok) renderCompareView(data); else $("lit-view").innerHTML = "";
      displayResult("compare", data, "lit-out");
    } catch (_) { displayResult("compare", { ok: false, error: "服务暂时无法连接，请稍后重试。" }, "lit-out"); }
  }

  /* ---------------- B03 隐私 ---------------- */
  function escapeRegExp(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }
  function maskPrivateText(text, customTerms) {
    var source = text, entries = [], counters = Object.create(null);
    function add(kind, value) {
      if (!value) return "";
      if (privateMap[value]) return privateMap[value];
      counters[kind] = (counters[kind] || 0) + 1;
      var token = "<<" + kind + "_" + String(counters[kind]).padStart(3, "0") + ">>";
      privateMap[value] = token; entries.push([value, token]); return token;
    }
    var rules = [
      ["EMAIL", /[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi],
      ["ID", /\b\d{17}[\dXx]\b/g],
      ["PHONE", /(?<!\d)1[3-9]\d{9}(?!\d)/g],
      ["IP", /\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b/g],
    ];
    rules.forEach(function (rule) { source = source.replace(rule[1], function (v) { return add(rule[0], v); }); });
    customTerms.filter(Boolean).sort(function (a, b) { return b.length - a.length; }).forEach(function (term) {
      source = source.replace(new RegExp(escapeRegExp(term), "gi"), function (v) { return add("CUSTOM", v); });
    });
    return { masked: source, entries: entries };
  }
  function findUnmasked(text, customTerms) {
    var checks = [/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i, /\b\d{17}[\dXx]\b/, /(?<!\d)1[3-9]\d{9}(?!\d)/, /\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b/];
    for (var i = 0; i < checks.length; i++) if (checks[i].test(text)) return true;
    return customTerms.some(function (term) { return term && new RegExp(escapeRegExp(term), "i").test(text); });
  }
  function restoreLocally(masked) {
    var out = masked;
    Object.keys(privateMap).forEach(function (original) { out = out.split(privateMap[original]).join(original); });
    return out;
  }
  async function runPrivate() {
    var text = ($("private-text").value || "").trim();
    if (!text) { show("private-out", "请先填写研究文本。"); return; }
    var terms = ($("private-terms").value || "").split(/[,，\n]/).map(function (s) { return s.trim(); }).filter(Boolean);
    var a, b;
    try { a = JSON.parse($("run-a").value || '{"params":{"learning_rate":0.001,"epochs":10},"metrics":{"f1":0.81,"auc":0.86}}'); b = JSON.parse($("run-b").value || '{"params":{"learning_rate":0.003,"epochs":10},"metrics":{"f1":0.87,"auc":0.91}}'); }
    catch (_) { show("private-out", "实验参数格式不正确，请检查 A、B 两栏的 JSON。"); return; }
    privateMap = Object.create(null); privateOriginal = text;
    var masked = maskPrivateText(text, terms);
    privateMasked = masked.masked;
    if (findUnmasked(masked.masked, terms)) {
      show("private-out", "自动检查仍发现可能的个人标识或自定义词。请补充自定义词，或在本机删除这些内容后再试。原文没有发送。");
      setStatus("privacy-status", "尚有未替换内容，未发送", "warn"); return;
    }
    show("private-out", "浏览器已替换 " + masked.entries.length + " 处内容。只发送脱敏文本…\n\n脱敏预览\n" + masked.masked);
    setStatus("privacy-status", "检查通过，服务只收到脱敏文本", "ok");
    var result;
    try {
      result = await apiJson("/api/research-b/run/private", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: masked.masked, run_a: a, run_b: b, custom_terms: [] }),
      });
    } catch (_) { show("private-out", "科研服务暂时无法连接。原文仍只保留在当前页面，请稍后重试。"); return; }
    if (!result.ok) { show("private-out", JSON.stringify(result, null, 2)); return; }
    var cmp = result.compare || {};
    var view = {
      masked_text: masked.masked,
      local_replacements: masked.entries.map(function (pair) { return { placeholder: pair[1], local_only: true }; }),
      leak_audit: result.leak_audit || { checked_entities: masked.entries.length, leaked_count: 0, passed: true },
      raw_pii_uploaded: false,
      local_4b_probe: result.local_4b_probe || null,
      detector_used: result.detector_used,
      experiment_comparison: {
        changed_parameters: cmp.changed_parameters || [],
        isolation_valid: cmp.isolation_valid,
        parameter_changes: cmp.parameter_changes || {},
        metric_changes: cmp.metric_changes || {},
      },
      audit_log: "evidence/privacy_audit.jsonl",
      note: "还原映射只保存在当前页面内存，未发送给科研服务。关闭或刷新页面后映射会清除。",
    };
    var out = [];
    out.push("脱敏后文本（服务端仅收到此内容）:\n" + (result.masked_text || masked.masked));
    out.push("脱敏审计: 检查实体 " + ((result.leak_audit || {}).checked_entities || 0) + " 个 · 泄露 " + ((result.leak_audit || {}).leaked_count || 0) + " 处 · raw_pii_uploaded=false");
    out.push("检测模式: " + (result.detector_used || "") + (result.local_4b_probe ? " · 4B 探活 " + result.local_4b_probe.latency_ms + "ms → " + (result.local_4b_probe.reachable ? "可用" : "回退正则护栏") : ""));
    out.push("隔离改参: " + (cmp.isolation_valid ? "通过（仅改变 " + (cmp.changed_parameters || []).join(", ") + "）" : "注意：同时改变多个参数 " + JSON.stringify(cmp.changed_parameters || [])));
    Object.keys(cmp.parameter_changes || {}).forEach(function (k) { var d = cmp.parameter_changes[k]; out.push("  参数 " + k + ": " + d.before + " → " + d.after + " (Δ " + d.delta + ")"); });
    Object.keys(cmp.metric_changes || {}).forEach(function (k) { var d = cmp.metric_changes[k]; out.push("  指标 " + k + ": " + d.before + " → " + d.after + " (Δ " + d.delta + ", " + d.pct_change + "%)"); });
    latestCardPayload["private"] = { raw: result, view: view, masked: masked.masked, localEntries: masked.entries };
    displayResult("private", result, "private-out");
    show("private-out", out.join("\n") + "\n\n原始 JSON:\n" + JSON.stringify(result, null, 2));
  }

  /* ---------------- B04 数值核查 ---------------- */
  async function runAudit() {
    var text = ($("audit-text").value || "").trim();
    show("audit-out", "正在执行规则核查…");
    try {
      var payload = { paper_text: text, draft_comment: $("audit-draft").value || "" };
      if (!text) delete payload.paper_text;
      var data = await apiJson("/api/research-b/run/audit", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      if (data.ok) {
        var s = data.summary || {}, checks = data.checks || [];
        $("audit-view").innerHTML = '<div class="kpis" style="margin-top:8px">' +
          '<div class="kpi"><strong>' + esc(s.total_checks || checks.length) + ' 项规则</strong><span>numeric_audit_lib</span></div>' +
          '<div class="kpi"><strong>' + esc(s.flagged_count || 0) + ' 项可核查疑点</strong><span>高优 ' + esc(s.high_severity_count || 0) + ' 项</span></div>' +
          '<div class="kpi"><strong>' + esc(s.forbidden_hits_after == null ? 0 : s.forbidden_hits_after) + ' 个定罪词残留</strong><span>改写前 ' + esc(s.forbidden_hits_before == null ? "—" : s.forbidden_hits_before) + ' 个</span></div>' +
          '<div class="kpi"><strong>' + (s.neutrality_passed ? "中性门禁 PASS" : "需复核") + '</strong><span>客观数学差异表述</span></div></div>' +
          '<table class="res"><thead><tr><th>编号</th><th>规则</th><th>锚点</th><th>状态</th><th>期望</th><th>观测</th><th>中性建议</th></tr></thead><tbody>' +
          checks.map(function (c) {
            return '<tr><td>' + esc(c.check_id) + '</td><td>' + esc(c.rule) + '</td><td>' + esc(c.anchor_id) + '</td><td class="' +
              (c.status === "flagged" ? "warn" : "ok") + '">' + esc(c.status) + '</td><td>' + esc(c.expected) + '</td><td>' + esc(c.observed) + '</td><td>' + esc(c.neutral_note) + '</td></tr>';
          }).join("") + '</tbody></table>';
      } else { $("audit-view").innerHTML = ""; }
      displayResult("audit", data, "audit-out");
    } catch (_) { displayResult("audit", { ok: false, error: "服务暂时无法连接，请稍后重试。" }, "audit-out"); }
  }

  /* ---------------- B01 科研流程 ---------------- */
  function parseMatrixLines(text) {
    var rows = [];
    String(text || "").split(/\n+/).forEach(function (line) {
      line = line.trim(); if (!line) return;
      var nums = line.split(/[,\s，]+/).map(Number);
      if (nums.length && nums.every(function (n) { return isFinite(n); })) rows.push(nums);
    });
    return rows;
  }
  function parseJsonField(id, label) {
    var t = ($(id).value || "").trim(); if (!t) return null;
    try { return JSON.parse(t); } catch (_) { throw new Error(label + " 不是合法 JSON"); }
  }
  function renderWorkflowView(data) {
    var html = "";
    var cr = data.cronbach;
    if (cr && cr.ok !== false) {
      html += '<div class="kpis" style="margin-top:8px"><div class="kpi"><strong>α = ' + esc(cr.alpha == null ? "—" : cr.alpha) + '</strong><span>' + esc(cr.level || "") + '</span></div>' +
        '<div class="kpi"><strong>' + esc(cr.n) + ' 份样本 × ' + esc(cr.k) + ' 题</strong><span>总分均值 ' + esc(cr.mean_total) + '</span></div>' +
        '<div class="kpi"><strong>总分方差 ' + esc(cr.total_variance) + '</strong><span>题目方差和 ' + esc(cr.sum_item_variance) + '</span></div></div>';
      if (cr.items && cr.items.length) {
        html += '<table class="res"><thead><tr><th>题目</th><th>均值</th><th>方差</th><th>校正项总相关 CITC</th></tr></thead><tbody>' +
          cr.items.map(function (it) { return '<tr><td>Q' + esc(it.item) + '</td><td>' + esc(it.mean) + '</td><td>' + esc(it.variance) + '</td><td>' + esc(it.citc) + '</td></tr>'; }).join("") + '</tbody></table>';
      }
    }
    var tb = data.three_line_table;
    if (tb && tb.ok) {
      html += '<div class="output-title"><strong>顶刊三线表预览（可打印）</strong></div><div class="preview-box">' + tb.html + '</div>';
    }
    if (data.records && data.records.ok) {
      html += '<p class="inline-note" style="margin-top:10px">规范化记录：' + esc(data.records.row_count) + ' 行 × ' + esc(data.records.columns.length) + ' 列，可点击“下载规范化 CSV”。</p>';
    }
    if (data.integrity && data.integrity.ok) {
      html += '<table class="res"><thead><tr><th>输入语料</th><th>字节</th><th>SHA-256</th></tr></thead><tbody>' +
        data.integrity.files.map(function (f) { return '<tr><td>' + esc(f.name) + '</td><td>' + esc(f.bytes) + '</td><td style="word-break:break-all">' + esc(f.sha256) + '</td></tr>'; }).join("") + '</tbody></table>';
    }
    $("workflow-view").innerHTML = html;
  }
  async function runWorkflow() {
    var payload = {};
    var matrix = parseMatrixLines($("wf-matrix").value);
    if (matrix.length) payload.matrix = matrix;
    try {
      var table = parseJsonField("wf-table", "三线表定义"); if (table) payload.table = table;
      var records = parseJsonField("wf-records", "实验记录"); if (records) payload.records = records;
      var inputs = parseJsonField("wf-inputs", "SHA-256 输入语料"); if (inputs) payload.inputs = inputs;
    } catch (e) { show("workflow-out", e.message); return; }
    show("workflow-out", "正在运行 B01 流程…");
    try {
      var data = await apiJson("/api/research-b/run/workflow", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      if (data.ok) renderWorkflowView(data); else $("workflow-view").innerHTML = "";
      latestResults["workflow"] = data;
      show("workflow-out", JSON.stringify(data, null, 2));
      $("workflow-actions").style.display = data.ok ? "flex" : "none";
      setStatus("workflow-status", data.ok ? "B01 完成：Cronbach α / 三线表 / CSV / SHA-256 均由确定性算法复算。" : (data.error || "运行失败"), data.ok ? "ok" : "warn");
    } catch (_) { show("workflow-out", "服务暂时无法连接，请稍后重试。"); }
  }

  /* ---------------- B06 趣研实验室 ---------------- */
  async function runIgnobel() {
    var payload = {};
    var topic = ($("ig-topic").value || "").trim(); if (topic) payload.topic = topic;
    var xl = ($("ig-x").value || "").trim(); if (xl) payload.x_label = xl;
    var yl = ($("ig-y").value || "").trim(); if (yl) payload.y_label = yl;
    var pairsText = ($("ig-pairs").value || "").trim();
    if (pairsText) {
      var pairs = pairsText.split(/\n+/).map(function (l) { return l.split(/[,\s，]+/).map(Number); }).filter(function (p) { return p.length >= 2 && isFinite(p[0]) && isFinite(p[1]); });
      if (pairs.length) payload.pairs = pairs;
    }
    show("ignobel-out", "正在寻找临界点并准备论文…");
    try {
      var data = await apiJson("/api/research-b/run/ignobel", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      if (!data.ok) { show("ignobel-out", data.error || "运行失败"); $("ignobel-actions").style.display = "none"; return; }
      latestResults["ignobel"] = data;
      var st = data.stats || {}, th = st.threshold || {};
      $("ignobel-view").innerHTML = '<div class="kpis" style="margin-top:8px">' +
        '<div class="kpi"><strong>n = ' + esc(st.n) + '</strong><span>有效观测</span></div>' +
        '<div class="kpi"><strong>r = ' + esc(st.pearson_r) + ' / ρ = ' + esc(st.spearman_rho) + '</strong><span>Pearson / Spearman</span></div>' +
        '<div class="kpi"><strong>临界点 ≈ ' + esc(th.threshold) + '</strong><span>阶跃 R² ' + esc(th.step_r2) + '</span></div>' +
        '<div class="kpi"><strong>置换 p = ' + esc(th.permutation_p) + '</strong><span>2000 次 max-statistic 置换检验</span></div></div>' +
        '<div class="preview-box" style="white-space:pre-wrap"><code>' + esc(th.left_mean) + ' → ' + esc(th.right_mean) + '（效应 ' + esc(th.effect) + '）</code></div>';
      show("ignobel-out", data.paper_markdown || JSON.stringify(data, null, 2));
      $("ignobel-actions").style.display = "flex";
      setStatus("ignobel-status", "已完成：临界点与相关指标均由实际输入确定性重算。", "ok");
    } catch (_) { show("ignobel-out", "服务暂时无法连接，请稍后重试。"); }
  }

  /* ---------------- TokenDance AI 助手 ---------------- */
  function base64url(bytes) {
    var binary = ""; bytes.forEach(function (b) { binary += String.fromCharCode(b); });
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  async function authorize() {
    if (!window.isSecureContext || !window.crypto || !window.crypto.subtle) {
      setStatus("oauth-status", "连接已禁用：本网站需启用 HTTPS（或 localhost）后才能安全授权。", "error"); return;
    }
    var bytes = new Uint8Array(32); window.crypto.getRandomValues(bytes);
    codeVerifier = base64url(bytes);
    var digest = await window.crypto.subtle.digest("SHA-256", new TextEncoder().encode(codeVerifier));
    var challenge = base64url(new Uint8Array(digest));
    var q = new URLSearchParams({ code_challenge: challenge, code_challenge_method: "S256", app_url: APP_URL, key_name: "研序研究工作台" });
    window.open("https://tokendance.space/auth?" + q.toString(), "_blank", "noopener,noreferrer");
    setStatus("oauth-status", "请在 TokenDance 确认授权，然后把页面显示的授权码粘贴到这里。", "warn");
  }
  async function exchangeCode() {
    if (!window.isSecureContext) { setStatus("oauth-status", "当前连接不安全，请切换到 HTTPS 后再授权。", "error"); return; }
    var code = ($("auth-code").value || "").trim();
    if (!code || !codeVerifier) { setStatus("oauth-status", "请先开始授权，并粘贴本次授权码。", "warn"); return; }
    setStatus("oauth-status", "正在完成授权…", "warn");
    try {
      var res = await fetch("https://tokendance.space/portal/api/v1/auth/keys", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: code, code_verifier: codeVerifier, code_challenge_method: "S256" }),
      });
      var body = await res.json();
      if (!res.ok || !body.key) throw new Error(body.message || "授权码无效或已过期，请重新授权。");
      apiKey = body.key; codeVerifier = null; $("auth-code").value = "";
      setStatus("oauth-status", "已连接。Key 只保留在当前页面内存。", "ok");
      await loadModels();
    } catch (e) { setStatus("oauth-status", e.message || "授权失败，请重新开始。", "error"); }
  }
  async function loadModels() {
    if (!apiKey) return;
    try {
      var res = await fetch(GATEWAY + "/models", { headers: { Authorization: "Bearer " + apiKey, "X-App-URL": APP_URL } });
      var data = await res.json(), models = data.data || [], select = $("model-select");
      select.textContent = "";
      models.forEach(function (m) { var op = document.createElement("option"); op.value = m.id; op.textContent = m.name ? m.name + " (" + m.id + ")" : m.id; select.appendChild(op); });
      if (!models.length) { var op = document.createElement("option"); op.value = ""; op.textContent = "暂无可用模型"; select.appendChild(op); }
      setStatus("ai-status", models.length + " 个模型可用。模型请求会按 TokenDance 平台价格计费。", "ok");
    } catch (_) { setStatus("ai-status", "模型目录暂时无法读取，请检查连接后重试。", "warn"); }
  }
  function recoveryMessage(action, body) {
    if (action === "top_up_balance") return "TokenDance 余额不足。请到账户页面自行充值，到账后再重新发送。";
    if (action === "reauthorize_api_key") { apiKey = null; return "当前 API Key 已失效或被撤销。请重新授权。"; }
    if (action === "api_key_quota") return "当前 Key 的周期额度已用完。请等待额度刷新，或在 TokenDance 调整 Key 后重新授权。";
    return (body && (body.error && (body.error.message || body.error) || body.message)) || "模型请求失败，请检查模型选择、Key 状态和 TokenDance 服务状态。";
  }
  async function askAi() {
    if (!apiKey) { setStatus("ai-status", "请先连接 TokenDance。", "warn"); return; }
    var model = $("model-select").value, question = ($("ai-question").value || "").trim(), context = ($("ai-context").value || "").trim();
    if (!model || !question) { setStatus("ai-status", "请选择模型并填写研究问题。", "warn"); return; }
    show("ai-out", "正在请求模型…");
    try {
      var res = await fetch(GATEWAY + "/chat/completions", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer " + apiKey, "X-App-URL": APP_URL },
        body: JSON.stringify({ model: model, messages: [{ role: "user", content: question + (context ? "\n\n可用材料如下。请区分原文信息与推断，并指出不确定之处。\n" + context : "") }] }),
      });
      var body = await res.json();
      if (!res.ok) { var action = res.headers.get("TokenDance-Recovery-Action"); show("ai-out", recoveryMessage(action, body)); setStatus("ai-status", "请求未完成。", "warn"); return; }
      var msg = body.choices && body.choices[0] && body.choices[0].message && body.choices[0].message.content;
      show("ai-out", typeof msg === "string" ? msg : JSON.stringify(msg || body, null, 2));
      setStatus("ai-status", "已收到模型回复。请核对引用与事实，并留意账户用量。", "ok");
    } catch (_) { show("ai-out", "暂时无法连接 TokenDance。请稍后重试。"); }
  }


  /* ---------------- 个人 / 团队空间切换 ---------------- */
  function storedTeamToken() {
    try {
      return window.localStorage.getItem("tm_token") || window.localStorage.getItem("yanxu_team_token") || "";
    } catch (_) { return ""; }
  }
  function fillTeamToken() {
    var inp = $("team-token"); if (!inp) return "";
    if (!inp.value.trim()) { var t = storedTeamToken(); if (t) inp.value = t; }
    return inp.value.trim();
  }
  function updateWorkspaceChip() {
    var chip = $("workspace-chip"), detail = $("workspace-detail");
    if (chip) {
      if (workspaceMode === "team") {
        chip.textContent = "团队空间" + (teamHubData && teamHubData.team_name ? " · " + teamHubData.team_name : "");
        chip.classList.add("team");
      } else {
        chip.textContent = "个人空间 · " + (personalIdentity.label || "本机访客");
        chip.classList.remove("team");
      }
    }
    if (detail) {
      detail.textContent = workspaceMode === "team"
        ? "当前：团队空间" + (teamHubData && teamHubData.team_name ? "（" + teamHubData.team_name + "）" : "，正在读取团队数据") + "；成员/任务/论文来自协作底座真实数据库。"
        : "当前：个人空间（" + (personalIdentity.label || "本机访客") + "，" + (personalIdentity.logged_in ? "登录账号隔离" : "本机客户端标识隔离") + "）。点击上方按钮可切换到团队协同。";
    }
  }
  function toggleWorkspace() {
    workspaceMode = workspaceMode === "personal" ? "team" : "personal";
    updateWorkspaceChip();
    if (workspaceMode === "team") { switchTab("team"); loadTeamHub(); }
    else { switchTab("overview"); }
  }

  /* ---------------- 团队协同面板 ---------------- */
  function authHeaders(extra) {
    var h = extra || {};
    var token = fillTeamToken();
    if (token) h.Authorization = "Bearer " + token;
    return h;
  }
  function renderTeamHub(data) {
    teamHubData = data;
    var st = data.stats || {};
    $("team-source").textContent = "来源：" + (data.source || "unknown") + " · 团队：" + (data.team_name || "—") + (data.team_id ? " · ID " + String(data.team_id).slice(0, 8) + "…" : "") + " · 同步 " + (data.synced_at || "");
    $("team-kpis").innerHTML =
      '<div class="kpi"><strong>' + esc(st.members || 0) + ' 名成员</strong><span>当前在线 ' + esc(st.members_online || 0) + ' 人</span></div>' +
      '<div class="kpi"><strong>' + esc(st.tasks_done || 0) + ' / ' + esc(st.tasks_total || 0) + ' 任务完成</strong><span>进行中 ' + esc(st.tasks_doing || 0) + ' · 待审 ' + esc(st.tasks_review || 0) + '</span></div>' +
      '<div class="kpi"><strong>' + esc(st.papers || 0) + ' 篇论文</strong><span>章节 ' + esc(st.paper_sections_done || 0) + ' / ' + esc(st.paper_sections_total || 0) + ' · ' + esc(st.paper_words || 0) + ' 字</span></div>';
    var members = data.members || [];
    $("team-members").innerHTML = members.length ? '<table class="res"><thead><tr><th>成员</th><th>角色</th><th>在线</th><th>技能 / 简介</th></tr></thead><tbody>' +
      members.map(function (m) {
        return '<tr><td>' + esc(m.name) + '</td><td>' + esc(m.role_label || m.role) + '</td><td class="' + (m.online ? "ok" : "") + '">' + (m.online ? "在线" : "离线") + '</td><td>' + esc((m.skills || []).join("、") || m.desc || "") + '</td></tr>';
      }).join("") + '</tbody></table>' : '<p class="inline-note">暂无团队成员。</p>';
    var tasks = data.tasks || [], sel = $("team-task-id");
    $("team-tasks").innerHTML = tasks.length ? '<table class="res"><thead><tr><th>ID</th><th>任务</th><th>负责人</th><th>状态</th><th>进度</th><th>最新备注</th><th>操作</th></tr></thead><tbody>' +
      tasks.map(function (t) {
        var cls = t.status === "done" ? "ok" : (t.status === "blocked" ? "error" : (t.status === "doing" || t.status === "review" ? "warn" : ""));
        return '<tr><td>#' + esc(t.id) + '</td><td>' + esc(t.title) + '</td><td>' + esc(t.assignee_name || "未分配") + '</td><td class="' + cls + '">' + esc(t.status_label || t.status) + '</td><td>' + esc(t.progress || 0) + '%</td><td>' + esc(t.note || "") + '</td><td><button data-action="team-task-pick" data-id="' + esc(t.id) + '" data-status="' + esc(t.status) + '">选择</button></td></tr>';
      }).join("") + '</tbody></table>' : '<p class="inline-note">暂无任务。可在协作空间创建任务后点击刷新。</p>';
    if (sel) {
      sel.innerHTML = '<option value="">选择任务…</option>' + tasks.map(function (t) { return '<option value="' + esc(t.id) + '">#' + esc(t.id) + ' ' + esc(t.title) + '</option>'; }).join("");
    }
    var papers = data.papers || [];
    $("team-papers").innerHTML = papers.length ? papers.map(function (pp) {
      var pr = pp.progress || {};
      return '<div class="record"><div class="record-head"><h4>' + esc(pp.title) + '</h4><span class="badge">' + esc(pp.venue || pp.status || "进行中") + '</span><small style="margin-left:auto">章节 ' + esc(pr.done || 0) + '/' + esc(pr.total || 0) + ' · ' + esc(pr.words || 0) + ' 字</small></div>' +
        ((pp.sections || []).length ? '<table class="res"><thead><tr><th>章节</th><th>负责人</th><th>状态</th><th>字数</th></tr></thead><tbody>' + pp.sections.map(function (sec) {
          return '<tr><td>' + esc(sec.title) + '</td><td>' + esc(sec.owner) + '</td><td class="' + (sec.done ? "ok" : "warn") + '">' + esc(sec.status_label || sec.status) + '</td><td>' + esc(sec.words) + ' / ' + esc(sec.target_words) + '</td></tr>';
        }).join("") + '</tbody></table>' : '<p class="inline-note">尚无章节。</p>') + '</div>';
    }).join("") : '<p class="inline-note">暂无论文与章节记录。</p>';
    updateWorkspaceChip();
  }
  async function loadTeamHub() {
    updateWorkspaceChip();
    try {
      var token = fillTeamToken();
      var data = await apiJson("/api/research-b/team-hub", { headers: token ? { Authorization: "Bearer " + token } : {} });
      if (!data.ok) { $("team-source").textContent = data.error || "团队数据读取失败"; return; }
      renderTeamHub(data);
    } catch (_) { $("team-source").textContent = "团队数据暂时无法读取，请稍后重试。"; }
  }
  async function updateTeamTask() {
    var taskId = ($("team-task-id").value || "").trim(), status = $("team-task-status").value || "", note = ($("team-task-note").value || "").trim();
    var token = fillTeamToken();
    if (!taskId) { setStatus("team-update-status", "请先选择一个任务", "warn"); return; }
    if (!token) { setStatus("team-update-status", "需要团队成员令牌 tm_...（请登录 /app 或粘贴令牌）", "warn"); return; }
    setStatus("team-update-status", "正在回写任务…", "warn");
    try {
      var data = await apiJson("/api/research-b/team-hub/task-update", {
        method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
        body: JSON.stringify({ task_id: taskId, status: status, note: note }),
      });
      if (data.ok) { setStatus("team-update-status", "已回写任务 #" + taskId + " → " + status + "，正在刷新团队数据", "ok"); $("team-task-note").value = ""; loadTeamHub(); }
      else setStatus("team-update-status", data.error || "回写失败", "error");
    } catch (_) { setStatus("team-update-status", "回写服务暂时不可用", "error"); }
  }

  /* ---------------- B05 曲线寻峰（Canvas 取点 + 点列/CSV） ---------------- */
  function parseCurvePoints(text) {
    var out = [];
    String(text || "").split(/\n+/).forEach(function (line) {
      line = line.trim(); if (!line) return;
      var parts = line.split(/[,\t\s，]+/).map(Number);
      if (parts.length >= 2 && isFinite(parts[0]) && isFinite(parts[1])) out.push([parts[0], parts[1]]);
    });
    return out;
  }
  function parseCsvPoints(text) {
    var out = [];
    String(text || "").split(/\n+/).forEach(function (line, idx) {
      line = line.trim(); if (!line) return;
      var parts = line.split(/[,\t;]/).map(function (x) { return x.trim(); });
      if (idx === 0 && parts.length && isNaN(Number(parts[0]))) return;
      if (parts.length >= 2 && isFinite(Number(parts[0])) && isFinite(Number(parts[1]))) out.push([Number(parts[0]), Number(parts[1])]);
    });
    return out;
  }
  function curveBox() {
    if (curveImage) {
      var iw = curveImage.naturalWidth || curveImage.width, ih = curveImage.naturalHeight || curveImage.height;
      var scale = Math.min(520 / iw, 300 / ih);
      var w = iw * scale, h = ih * scale;
      return { x: (560 - w) / 2, y: 20 + (300 - h) / 2, w: w, h: h };
    }
    return { x: 48, y: 24, w: 484, h: 288 };
  }
  function drawCurveCanvas() {
    var c = $("curve-canvas"); if (!c || !c.getContext) return;
    var ctx = c.getContext("2d"), box = curveBox();
    ctx.clearRect(0, 0, c.width, c.height);
    ctx.fillStyle = "#07111d"; ctx.fillRect(0, 0, c.width, c.height);
    ctx.strokeStyle = "rgba(88,198,232,.16)"; ctx.lineWidth = 1;
    for (var i = 0; i <= 4; i++) {
      var yy = box.y + box.h * i / 4, xx = box.x + box.w * i / 4;
      ctx.beginPath(); ctx.moveTo(box.x, yy); ctx.lineTo(box.x + box.w, yy); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(xx, box.y); ctx.lineTo(xx, box.y + box.h); ctx.stroke();
    }
    if (curveImage) ctx.drawImage(curveImage, box.x, box.y, box.w, box.h);
    ctx.strokeStyle = "#58c6e8"; ctx.fillStyle = "#6cdaa3"; ctx.lineWidth = 2;
    curvePoints.forEach(function (pt, idx) {
      var px = box.x + Math.max(0, Math.min(100, pt[0])) / 100 * box.w;
      var py = box.y + box.h - Math.max(0, Math.min(100, pt[1])) / 100 * box.h;
      if (idx === 0) ctx.beginPath(); else ctx.lineTo(px, py);
      if (idx === 0) ctx.moveTo(px, py);
      ctx.fillRect(px - 3, py - 3, 6, 6);
    });
    if (curvePoints.length > 1) ctx.stroke();
    ctx.fillStyle = "#a8b6c9"; ctx.font = "12px system-ui";
    ctx.fillText("x →", box.x + box.w - 26, 18 + box.y + box.h + 10);
    ctx.fillText("y ↑", 8, box.y + 12);
    var note = $("curve-canvas-note");
    if (note) note.textContent = (curveImage ? "已载入截图（" + curveImage.naturalWidth + "×" + curveImage.naturalHeight + "），" : "未上传图片，使用空白坐标系，") + "点击画布添加点；当前 " + curvePoints.length + " 个点（坐标映射为 0–100）";
  }
  function syncCurveTextarea() {
    var ta = $("curve-points"); if (ta) ta.value = curvePoints.map(function (p) { return (+p[0].toFixed(2)) + "," + (+p[1].toFixed(2)); }).join("\n");
  }
  function initCurve() {
    if (curveInited) return; curveInited = true;
    var input = $("curve-image"), canvas = $("curve-canvas"), ta = $("curve-points");
    if (input) input.addEventListener("change", function () {
      var f = input.files && input.files[0]; if (!f) return;
      var reader = new FileReader();
      reader.onload = function () {
        var img = new Image();
        img.onload = function () { curveImage = img; drawCurveCanvas(); };
        img.src = reader.result;
      };
      reader.readAsDataURL(f);
    });
    if (canvas) canvas.addEventListener("click", function (ev) {
      var rect = canvas.getBoundingClientRect(), scaleX = canvas.width / rect.width, scaleY = canvas.height / rect.height;
      var px = (ev.clientX - rect.left) * scaleX, py = (ev.clientY - rect.top) * scaleY, box = curveBox();
      var nx = (px - box.x) / box.w * 100, ny = (box.y + box.h - py) / box.h * 100;
      if (nx < -2 || nx > 102 || ny < -2 || ny > 102) return;
      curvePoints.push([Math.max(0, Math.min(100, nx)), Math.max(0, Math.min(100, ny))]);
      syncCurveTextarea(); drawCurveCanvas();
    });
    if (ta) ta.addEventListener("input", function () { curvePoints = parseCurvePoints(ta.value); drawCurveCanvas(); });
    drawCurveCanvas();
  }
  function renderCurveView(data) {
    var s = data.summary || {};
    var peaks = data.peaks || [], troughs = data.troughs || [];
    $("curve-view").innerHTML = '<div class="kpis" style="margin-top:8px">' +
      '<div class="kpi"><strong>' + esc(s.peak_count || 0) + ' 个峰值 / ' + esc(s.trough_count || 0) + ' 个谷值</strong><span>' + esc(s.point_count || 0) + ' 个数据点</span></div>' +
      '<div class="kpi"><strong>R² = ' + esc(s.r2) + '</strong><span>线性斜率 ' + esc(s.linear_slope) + ' · 截距 ' + esc(s.linear_intercept) + '</span></div>' +
      '<div class="kpi"><strong>积分面积 ' + esc(s.area) + '</strong><span>梯形积分（按给定坐标）</span></div>' +
      '<div class="kpi"><strong>最高 (' + esc(s.highest_x) + ', ' + esc(s.highest_y) + ')</strong><span>最低 (' + esc(s.lowest_x) + ', ' + esc(s.lowest_y) + ')</span></div></div>' +
      ((peaks.length || troughs.length) ? '<table class="res"><thead><tr><th>类型</th><th>锚点</th><th>x</th><th>y</th><th>突出度</th></tr></thead><tbody>' +
        peaks.map(function (p) { return '<tr><td class="ok">峰值</td><td>' + esc(p.anchor) + '</td><td>' + esc(p.x) + '</td><td>' + esc(p.y) + '</td><td>' + esc(p.prominence) + '</td></tr>'; }).join("") +
        troughs.map(function (p) { return '<tr><td class="warn">谷值</td><td>' + esc(p.anchor) + '</td><td>' + esc(p.x) + '</td><td>' + esc(p.y) + '</td><td>' + esc(p.prominence) + '</td></tr>'; }).join("") + '</tbody></table>' : '') +
      '<p class="inline-note" style="margin-top:10px">' + esc(data.paper_note || "") + '</p>';
  }
  async function runCurve() {
    var points = parseCurvePoints(($("curve-points").value || "").trim());
    if (points.length < 3) points = parseCsvPoints(($("curve-csv").value || "").trim());
    if (points.length < 3) { show("curve-out", "至少需要 3 个有效点：请上传图片点击取点，或粘贴 x,y 点列 / CSV。"); return; }
    show("curve-out", "正在分析曲线…");
    try {
      var payload = { points: points, source: curveImage ? "image_pick" : ($("curve-csv").value.trim() && parseCurvePoints($("curve-points").value).length < 3 ? "csv_paste" : "numeric_series") };
      [["curve-xlabel", "x_label"], ["curve-ylabel", "y_label"], ["curve-xunit", "x_unit"], ["curve-yunit", "y_unit"]].forEach(function (pair) { var v = ($(pair[0]).value || "").trim(); if (v) payload[pair[1]] = v; });
      var data = await apiJson("/api/research-b/run/curve", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      if (data.ok) renderCurveView(data); else $("curve-view").innerHTML = "";
      latestResults["curve"] = data; latestCardPayload["curve"] = data;
      $("curve-actions").style.display = data.ok ? "flex" : "none";
      setStatus("curve-status", data.ok ? "B05 完成：" + points.length + " 个点，峰值/拟合/面积均由确定性算法复算。" : (data.error || "运行失败"), data.ok ? "ok" : "warn");
      show("curve-out", JSON.stringify(data, null, 2));
    } catch (_) { show("curve-out", "服务暂时无法连接，请稍后重试。"); }
  }

  /* ---------------- 服务端 AI 适配器与运行状态 ---------------- */
  function renderRuntime(runtime) {
    var box = $("runtime-view"); if (!box || !runtime) return;
    var edge = runtime.edge_4b || {}, cloud = runtime.cloud_llm || {}, mcp = runtime.mcp || {}, repro = runtime.repro || {};
    box.innerHTML = '<div style="line-height:1.9">' +
      '<div>端侧 4B：' + (edge.reachable ? '<span class="ok">可达</span> ' + esc(edge.url) : '<span class="warn">不可达</span> → 正则护栏回退（' + esc(edge.url || "未配置") + '）') + '</div>' +
      '<div>云端模型：' + (cloud.configured ? '<span class="ok">已配置</span> ' + esc(cloud.model || "") : '<span class="warn">未配置密钥</span> → 确定性回退（不冒充模型）') + '</div>' +
      '<div>MCP：' + esc(mcp.endpoint || "/mcp") + ' · ' + esc(mcp.auth_mode || "personal_mcp_token") + ' · 个人令牌在 /app 工具箱生成</div>' +
      '<div>复现校验：' + esc(repro.status || "not_run") + (repro.checked_at ? " · " + esc(repro.checked_at) : "") + '</div></div>';
  }
  async function checkServerAi() {
    try {
      var r = await apiJson("/api/research-b/ai/status");
      if (r.ok) {
        var cloud = r.cloud || {}, edge = r.edge_4b || {};
        setStatus("server-ai-status", (cloud.configured ? "云端模型已配置：" + (cloud.model || "") : "未配置云端密钥 → 本地确定性回退（不冒充模型生成）") + " · 端侧 4B：" + (edge.reachable ? "可达" : "不可达（正则护栏）"), cloud.configured ? "ok" : "warn");
      } else setStatus("server-ai-status", "适配器状态读取失败", "error");
    } catch (_) { setStatus("server-ai-status", "适配器状态暂时无法读取", "warn"); }
  }
  async function askServerAi() {
    var prompt = ($("server-ai-prompt").value || "").trim();
    if (!prompt) { setStatus("server-ai-status", "请先填写研究问题", "warn"); return; }
    show("server-ai-out", "正在请求服务端适配器…");
    try {
      var r = await apiJson("/api/research-b/ai/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt: prompt }) });
      if (!r.ok) { show("server-ai-out", "请求失败：" + (r.error || JSON.stringify(r))); setStatus("server-ai-status", "适配器请求失败", "error"); return; }
      show("server-ai-out", (r.mode === "live_adapter" ? "【云端模型 " + (r.model || "") + "】\n" : "【" + r.mode + " · 未调用云端模型】\n" + (r.notice || "") + "\n\n") + (r.reply || ""));
      setStatus("server-ai-status", r.mode === "live_adapter" ? "已收到云端模型回复，请核对引用与事实。" : "未配置云端密钥，已返回本地确定性建议（透明披露，不冒充模型）。", r.mode === "live_adapter" ? "ok" : "warn");
    } catch (_) { show("server-ai-out", "服务端适配器暂时不可用。"); }
  }

  function checkService() {
    apiJson("/api/research-b/status").then(function (r) {
      if (r.ok) {
        setStatus("service-status", "科研分析服务已连接（" + (r.project || "研序") + "）。", "ok");
        var plugins = r.plugins || [];
        show("plugin-status", "插件就绪 " + plugins.filter(function (p) { return p.ready; }).length + "/" + plugins.length + "：" + plugins.map(function (p) { return p.module + (p.mode === "real_plugin" ? "✓" : "（内置）"); }).join(" · "));
        if (r.runtime) renderRuntime(r.runtime);
        checkServerAi();
      } else setStatus("service-status", "科研分析服务未连接，请稍后重试。", "warn");
    }).catch(function () { setStatus("service-status", "科研分析服务未连接。", "warn"); });
    var secure = window.isSecureContext && !!(window.crypto && window.crypto.subtle);
    var warning = $("oauth-warning");
    if (warning) {
      warning.textContent = secure
        ? "授权使用 PKCE S256。确认页面会在 TokenDance 打开，授权码只需复制回此处。"
        : "安全连接未就绪：当前网站使用 HTTP。为保护 API Key，TokenDance 授权在此页面已停用，需先为网站配置 HTTPS。";
      if (!secure) warning.className = "notice error";
    }
    var button = $("authorize-button"); if (button && !secure) button.disabled = true;
  }

  document.addEventListener("click", function (ev) {
    var el = ev.target.closest("[data-tab], [data-action]"); if (!el) return;
    var tab = el.getAttribute("data-tab"); if (tab) { switchTab(tab); return; }
    var act = el.getAttribute("data-action");
    if (act === "run-compare") runCompare(false);
    else if (act === "run-compare-offline") runCompare(true);
    else if (act === "lit-card" && latestResults.compare) renderCard("compare", { scene: "compare", payload: latestResults.compare });
    else if (act === "lit-save" && latestResults.compare) saveRecord("compare", "文献整理与引文核验", latestResults.compare.summary || {});
    else if (act === "run-private") runPrivate();
    else if (act === "restore-private") {
      if (!privateOriginal) show("private-out", "当前页面没有可还原的脱敏文本。刷新页面后需要重新运行脱敏。");
      else show("private-out", "本机还原预览\n\n" + restoreLocally(privateMasked) + "\n\n该内容仅显示在本机页面，没有发送给分析服务。");
    } else if (act === "private-card" && latestCardPayload["private"]) renderCard("private", { scene: "private", payload: latestCardPayload["private"].raw });
    else if (act === "private-save" && latestResults.private) saveRecord("private", "隐私脱敏与实验对比", { leak_audit: latestResults.private.leak_audit, compare: latestResults.private.compare && { changed_parameters: latestResults.private.compare.changed_parameters, isolation_valid: latestResults.private.compare.isolation_valid } });
    else if (act === "run-audit") runAudit();
    else if (act === "audit-card" && latestResults.audit) renderCard("audit", { scene: "audit", payload: latestResults.audit });
    else if (act === "audit-save" && latestResults.audit) saveRecord("audit", "研究数据统计核查", latestResults.audit.summary || {});
    else if (act === "run-workflow") runWorkflow();
    else if (act === "workflow-download-csv") {
      var csv = latestResults.workflow && latestResults.workflow.records && latestResults.workflow.records.csv;
      if (csv) downloadText("yanxu-normalized-records.csv", csv, "text/csv"); else alert("请先运行 B01 流程并包含 records。");
    } else if (act === "workflow-save" && latestResults.workflow) saveRecord("workflow", "B01 日常科研流程", { cronbach: latestResults.workflow.cronbach && latestResults.workflow.cronbach.alpha, integrity: latestResults.workflow.integrity && latestResults.workflow.integrity.root });
    else if (act === "run-ignobel") runIgnobel();
    else if (act === "ignobel-card" && latestResults.ignobel) renderCard("ignobel", { scene: "ignobel", payload: { case_bundle: latestResults.ignobel.case_bundle } });
    else if (act === "ignobel-md" && latestResults.ignobel) downloadText("yanxu-ignobel-paper.md", latestResults.ignobel.paper_markdown || "", "text/markdown");
    else if (act === "ignobel-save" && latestResults.ignobel) saveRecord("ignobel", "B06 趣研实验室：" + (latestResults.ignobel.stats && latestResults.ignobel.stats.x_label || ""), latestResults.ignobel.stats || {});
    else if (act === "records-refresh") loadRecords();
    else if (act === "record-delete") {
      var id = el.getAttribute("data-id");
      apiJson("/api/research-b/me/records/" + encodeURIComponent(id) + "/delete", { method: "POST", headers: { "X-Yanxu-Client": clientId() } }).then(loadRecords);
    }
    else if (act === "workspace-toggle") toggleWorkspace();
    else if (act === "runtime-refresh") checkService();
    else if (act === "team-refresh") loadTeamHub();
    else if (act === "team-fill-token") { var ti = $("team-token"); if (ti) ti.value = storedTeamToken(); setStatus("team-update-status", ti && ti.value ? "已从浏览器 localStorage 读取团队令牌（仅显示在本页输入框）" : "浏览器中未找到 tm_token，请先在 /app 登录", ti && ti.value ? "ok" : "warn"); }
    else if (act === "team-task-pick") { var sid = $("team-task-id"); if (sid) sid.value = el.getAttribute("data-id") || ""; var sst = $("team-task-status"); if (sst && el.getAttribute("data-status")) sst.value = el.getAttribute("data-status"); setStatus("team-update-status", "已选择任务 #" + el.getAttribute("data-id") + "，修改状态和备注后点击回写", ""); }
    else if (act === "team-task-update") updateTeamTask();
    else if (act === "run-curve") runCurve();
    else if (act === "curve-clear") { curvePoints = []; var cta = $("curve-points"); if (cta) cta.value = ""; drawCurveCanvas(); }
    else if (act === "curve-sample") { curvePoints = [[0, 1], [1, 3], [2, 1.5], [3, 4], [4, 2], [5, 3.2], [6, 1.2]]; syncCurveTextarea(); drawCurveCanvas(); }
    else if (act === "curve-card" && latestResults.curve) renderCard("curve", { scene: "curve", payload: latestResults.curve });
    else if (act === "curve-save" && latestResults.curve) saveRecord("curve", "B05 曲线寻峰与回归", latestResults.curve.summary || {});
    else if (act === "server-ai-check") checkServerAi();
    else if (act === "server-ai-ask") askServerAi();
    else if (act === "authorize") authorize();
    else if (act === "exchange-code") exchangeCode();
    else if (act === "disconnect") { apiKey = null; codeVerifier = null; setStatus("oauth-status", "已断开，当前页面内存中的 Key 已清除。", ""); show("model-select", ""); }
    else if (act === "ask-ai") askAi();
  });
  document.addEventListener("DOMContentLoaded", function () { checkService(); loadRecords(); updateWorkspaceChip(); });
})();
