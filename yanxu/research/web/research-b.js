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
    $("records-owner").textContent = "记录归属：" + (r.owner || "—") + " · 共 " + ((r.records || []).length) + " 条";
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

  function checkService() {
    apiJson("/api/research-b/status").then(function (r) {
      if (r.ok) {
        setStatus("service-status", "科研分析服务已连接（" + (r.project || "研序") + "）。", "ok");
        var plugins = r.plugins || [];
        show("plugin-status", "插件就绪 " + plugins.filter(function (p) { return p.ready; }).length + "/" + plugins.length + "：" + plugins.map(function (p) { return p.module + (p.mode === "real_plugin" ? "✓" : "（内置）"); }).join(" · "));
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
    else if (act === "authorize") authorize();
    else if (act === "exchange-code") exchangeCode();
    else if (act === "disconnect") { apiKey = null; codeVerifier = null; setStatus("oauth-status", "已断开，当前页面内存中的 Key 已清除。", ""); show("model-select", ""); }
    else if (act === "ask-ai") askAi();
  });
  document.addEventListener("DOMContentLoaded", function () { checkService(); loadRecords(); });
})();
