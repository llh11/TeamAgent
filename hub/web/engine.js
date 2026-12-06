/* Forge registry uses the active team's project and the existing role checks. */
const forgeDialog=document.getElementById('manage-engine-body');forgeDialog.className='forge-inline';
let forgeData=null;
const forgeLabels={candidate:'待验证',active:'可供检索',quarantined:'已隔离',checks_passed:'命令检查通过',failed:'检查失败',incomplete:'证据未完备',record:'采集运行',gate:'质量门槛',review:'审核调控',recall:'检索引用',reuse_result:'复用结果',quarantine:'失败隔离',submission:'团队提交',policy:'引擎设置'};
function forgeAsset(a){const s=a.strategy,g=a.gate;return `<article class="forge-asset"><div class="forge-line"><b>${esc(s.title)}</b><span class="forge-state ${esc(a.state)}">${forgeLabels[a.state]}</span></div><p>${esc(s.when)}</p><div class="sub">${esc(s.platform)} · ${esc(s.intent)} · 证据完整度 ${g.score}/100 · ${g.successful_runs} 次完成检查 · ${a.reuse.uses} 次引用</div>${forgeAssetMeta(a)}<details><summary>查看策略与运行证据</summary><dl><dt>适用前提</dt><dd>${esc(s.preconditions)}</dd><dt>有序步骤</dt><dd><ol>${s.steps.map(x=>`<li>${esc(x)}</li>`).join('')}</ol></dd><dt>重验方法</dt><dd>${esc(s.validation)}</dd><dt>边界</dt><dd>${esc(s.limits)}</dd></dl><div class="sub">SHA-256 · ${esc(a.id)}</div>${a.evidence.slice(0,8).map(e=>`<div class="forge-evidence"><b>${forgeLabels[e.outcome]}</b> · ${esc(e.environment)}<div class="sub">${esc(e.task)} · 运行 ${esc(e.run_id)} · ${Math.round(e.duration)} 秒 / ${e.model_calls} 次模型调用</div>${e.checks.map(c=>`<pre>${esc(c.command)}\n退出码 ${c.exit} · ${esc(c.excerpt)}</pre>`).join('')||'<p>未记录命令检查</p>'}</div>`).join('')}<p class="sub">${g.reasons.map(esc).join('；')||'已达到本产品的证据完整度门槛。'}</p></details><div class="forge-line forge-actions">${forgeData.can_review?`<button class="btn ghost" data-forge-review="${a.id}" data-state="${a.state==='active'?'quarantined':'active'}" ${a.state!=='active'&&!g.eligible?'disabled':''}>${a.state==='active'?'隔离停用':'审核启用'}</button>`:''}${forgeData.can_review&&a.state==='active'?`<button class="btn ghost" data-network-share="${a.id}">发布跨团队经验</button>`:''}<button class="btn ghost" data-forge-export="${a.id}">导出证据包</button></div></article>`;}
function downloadForge(value,name){const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=name+'.forge.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
async function showForge(){
 const project=PROJECT_ID;
 if(!forgeDialog.innerHTML)forgeDialog.innerHTML='<p>正在加载引擎…</p>';
 try{const [d,net]=await Promise.all([api('/api/engine'),(featureOn('network')?api('/api/engine/network').catch(()=>null):null)]);if(project!==PROJECT_ID)return;if(!d.ok)throw Error(d.error||'引擎暂不可用');forgeData=d;const n=d.counts;const network=net?.ok?{gate:net.publish_quality,listed:net.counts.listed}:null;
 forgeDialog.innerHTML=`<div class="dh"><div><div class="sub">TEAMAGENT · FORGE ${esc(d.version)}</div><h2>Forge 协进引擎</h2></div><button class="btn ghost" data-forge-close>关闭</button></div><details class="engine-about"><summary>引擎说明与统计</summary><p class="sub">团队证据由客户端报告，服务器未独立执行其中的命令。完整度评分不代表成功概率；引用后的任务结果不证明策略带来了提升。</p><p class="sub">策略 ${n.strategies} · 可供检索 ${n.active} · 运行证据 ${n.evidence} · 复用记录 ${n.reuse}</p></details>${forgeInsights(d,{contribution:d.contribution,pointsNote:d.points_note,network})}${d.can_review?`<form id="forge-policy" class="forge-controls"><label><input type="checkbox" name="enabled" ${d.policy.enabled?'checked':''}>启用项目引擎</label><label>复用方向 <select name="mode"><option value="balanced" ${d.policy.mode==='balanced'?'selected':''}>均衡</option><option value="repair" ${d.policy.mode==='repair'?'selected':''}>仅修复</option></select></label><button class="btn ghost">保存调控</button></form>`:`<p class="sub">项目引擎${d.policy.enabled?'已启用':'已停用'} · ${d.policy.mode==='repair'?'仅修复':'均衡模式'}；所有者和管理员可审核与隔离。</p>`}<form id="forge-search" class="forge-search"><input name="q" aria-label="检索引擎策略" placeholder="输入任务或错误，检索已启用策略" maxlength="1000"><button class="btn ghost">检索</button></form><div id="forge-results" aria-live="polite"></div><h3>项目策略与证据</h3><div class="forge-grid">${d.assets.length?d.assets.map(forgeAsset).join(''):'<div class="forge-empty">尚无策略资产。启动本地 Agent 完成任务后，证据默认保存本机；提交团队候选后在此审核。</div>'}</div><details class="forge-events"><summary>演进事件 · ${d.audit.events} 条 · 哈希链${d.audit.ok?'校验通过':'异常'}</summary><p class="sub">哈希链用于检查记录一致性，并非第三方签名或不可篡改证明。</p>${d.events.map(e=>`<div class="forge-event"><time>${new Date(e.ts*1000).toLocaleString()}</time><b>${forgeLabels[e.kind]||esc(e.kind)}</b><small>${esc(e.asset.slice(0,12))}</small><details><summary>详情</summary>${readableFields(e.body)}</details></div>`).join('')||'<p class="sub">尚无演进事件</p>'}</details>`;
 forgeDialog.querySelector('.dh')?.remove();
 forgeDialog.querySelectorAll('[data-forge-review]').forEach(b=>b.onclick=async()=>{b.disabled=true;try{const r=await api('/api/engine/strategies/'+b.dataset.forgeReview+'/review',{state:b.dataset.state});if(!r.ok)throw Error(r.error);await showForge();}catch(e){toast(e.message,'bad');}finally{b.disabled=false;}});
 forgeDialog.querySelectorAll('[data-forge-export]').forEach(b=>b.onclick=async()=>{try{const r=await api('/api/engine/strategies/'+b.dataset.forgeExport+'/bundle');if(!r.ok)throw Error(r.error);downloadForge(r.bundle,b.dataset.forgeExport.slice(0,12));}catch(e){toast(e.message,'bad');}});
 forgeDialog.querySelector('#forge-policy')?.addEventListener('submit',async e=>{e.preventDefault();try{const r=await api('/api/engine/policy',{enabled:e.target.elements.enabled.checked,mode:e.target.elements.mode.value});if(!r.ok)throw Error(r.error);await showForge();}catch(err){toast(err.message,'bad');}});
 installEngineViews(forgeDialog,d,{remote:true,key:'web:'+PROJECT_ID});
 if(featureOn('network'))installNetwork(forgeDialog,async(path,body)=>{const r=await api('/api/engine/network'+path,body);if(!r.ok)throw Error(r.error);return r;},'web:'+PROJECT_ID);
 forgeDialog.querySelector('#forge-search').onsubmit=async e=>{e.preventDefault();try{const r=await api('/api/engine/search?q='+encodeURIComponent(e.target.elements.q.value));if(!r.ok)throw Error(r.error);forgeDialog.querySelector('#forge-results').innerHTML=(r.matches||[]).map(x=>`<p><b>${esc(x.strategy.title)}</b> <span class="forge-state ${esc(x.state||'')}">${esc({team_library:'团队经验库',network:'跨团队网络',commons:'跨团队网络'}[x.source]||'当前项目')} · ${esc(forgeLabels[x.state]||'待核对')}</span><br><span class="sub">${esc(x.reason||'')}</span></p>`).join('')||'<p class="sub">暂无符合条件的已启用策略</p>';}catch(err){toast(err.message,'bad');}};
 }catch(e){forgeDialog.innerHTML=`<div class="dh"><h2>Forge 协进引擎</h2><button class="btn ghost" data-forge-close>关闭</button></div><p class="bad">${esc(e.message)}</p>`;forgeDialog.querySelector('.dh')?.remove();}
}

/* 评测、Skill 导出与团队试用版本属于协进引擎：从 Runner 页移到这里，按角色展开。运行节点与作业仍在 Runner 页。 */
const forgeEvalHost=document.createElement('details');forgeEvalHost.id='forge-eval';forgeEvalHost.className='engine-eval';forgeEvalHost.dataset.feature='forge';forgeEvalHost.hidden=true;
forgeEvalHost.innerHTML=`<summary>评测、Skill 导出与试用版本</summary>
 <div class="sf-mini"><h3>Skill 导出</h3><div data-sf-skills class="sf-muted">展开后加载…</div></div>
 <div class="sf-mini"><h3>Forge 配对评测</h3><div class="sf-row"><button type="button" class="btn ghost" id="sfForgeRun">运行 12 样例配对评测 (ON/OFF)</button><span id="sfForgeEvalMsg" class="sf-muted" role="status"></span></div><div data-sf-forge-eval class="sf-muted"></div></div>
 <div class="sf-mini" id="sfForgeTrial"><h3>团队试用版本</h3><div id="sfForgeReleases" class="sf-muted"></div>
  <form id="sfForgeApprove" class="hx-form" hidden><label>真实盲测批次编号<input name="batch_id" required maxlength="120"></label>
   <label>适用场景与边界<textarea name="applicability" required minlength="10" maxlength="500"></textarea></label>
   <button class="btn ghost">人工批准试用</button><p data-status role="status"></p></form></div>`;
/* 由 workspace.js 在挂载协进引擎分页后放入 */
async function forgeEvalGet(path){const r=await api(path);if(!r.ok)throw Error(r.error||'读取失败');return r;}
async function forgeEvalFile(path,name){const res=await fetch(path,{headers:hubHeaders()});if(!res.ok){const d=await res.json().catch(()=>null);throw Error(d?.error||`下载失败（${res.status}）`);}const url=URL.createObjectURL(await res.blob()),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
async function loadForgeEval(){
 if(!forgeEvalHost.open||!ME)return;
 const project=PROJECT_ID,admin=ME.role==='admin';
 forgeEvalHost.querySelector('#sfForgeApprove').hidden=!admin;
 const [rel,sk,fe]=await Promise.all([forgeEvalGet('/api/engine/releases').catch(()=>null),forgeEvalGet('/api/engine/skills').catch(()=>null),forgeEvalGet('/api/engine/eval/batches').catch(()=>null)]);
 if(project!==PROJECT_ID)return;
 const releases=rel?.releases;
 forgeEvalHost.querySelector('#sfForgeReleases').innerHTML=releases?.length?releases.map(item=>`<p><strong>${esc(item.version)}</strong> · ${esc(item.applicability)} <button type="button" class="btn ghost" data-forge-download="${esc(item.id)}">下载 SKILL.md</button>${admin?` <button type="button" class="btn ghost" data-forge-rollback="${esc(item.id)}">撤回试用</button>`:''}</p>`).join(''):(rel?'暂无已批准的真实盲测试用版本。':'无法读取试用版本。');
 const sEl=forgeEvalHost.querySelector('[data-sf-skills]');
 sEl.innerHTML=sk?.skills?.length?'<table class="sf-table"><thead><tr><th>策略 / Skill</th><th>通过率</th><th>导出</th></tr></thead><tbody>'+sk.skills.slice(0,6).map(x=>`<tr><td>${esc(x.title)}</td><td>${Math.round((x.pass_rate||0)*100)}%</td><td><button type="button" class="btn ghost" data-sf-skill="${esc(x.id)}">下载 SKILL.md</button></td></tr>`).join('')+'</tbody></table>':esc(sk?'暂无可导出的 Forge 策略。':'未能读取 Forge 策略，请重试。');
 const batches=fe?.batches||[],feBox=forgeEvalHost.querySelector('[data-sf-forge-eval]');
 feBox.innerHTML=batches.length?'<table class="sf-table"><thead><tr><th>批次</th><th>策略/样本版本</th><th>结论</th><th>治理状态</th></tr></thead><tbody>'+batches.slice(0,5).map(b=>`<tr><td><code>${esc(b.id)}</code></td><td>${esc(b.strategy_id)}@${esc(b.strategy_version)} / ${esc(b.sample_version)}</td><td><span class="sf-pill">${esc(b.verdict)}</span> <span class="sf-muted">内置样例验算，不作为准入依据</span></td><td>${esc(b.governance_state)}</td></tr>`).join('')+'</tbody></table>':esc(fe?'尚未运行 Forge 配对评测批次（含 6 调优 + 6 盲测受控样例）。':'未能读取评测批次。');
}
forgeEvalHost.addEventListener('toggle',()=>{if(forgeEvalHost.open&&featureOn('forge'))loadForgeEval();});
forgeEvalHost.addEventListener('click',e=>{
 const b=e.target.closest('button');if(!b||!forgeEvalHost.contains(b))return;
 if(b.dataset.sfSkill)return withBtn(b,()=>forgeEvalFile(`/api/engine/skills/${encodeURIComponent(b.dataset.sfSkill)}/SKILL.md`,'SKILL.md').catch(err=>toast(err.message,'bad')));
 const rid=b.dataset.forgeDownload||b.dataset.forgeRollback;
 if(rid){const path='/api/engine/releases/'+encodeURIComponent(rid);
  return withBtn(b,async()=>{try{if(b.dataset.forgeDownload)await forgeEvalFile(path+'/SKILL.md','SKILL.md');
   else if(confirm('撤回后，该版本的 Skill 与 MCP Prompt 将立即停止分发。')){const r=await api(path+'/rollback',{});if(!r.ok)throw Error(r.error||'撤回失败');await loadForgeEval();}}catch(err){toast(err.message,'bad');}});}
 if(b.id==='sfForgeRun')return withBtn(b,async()=>{const msg=forgeEvalHost.querySelector('#sfForgeEvalMsg');
  const r=await api('/api/engine/eval/batches',{strategy_id:'strat-pilot-csv-chart-lock',strategy_version:'v1.0',order_mode:'alternating',seed:42});
  msg.textContent=r.ok?`已完成 ${r.batch_id}：${r.summary?.verdict}（内置样例验算，不作为准入依据；盲测通过率 ON ${r.summary?.blind?.forge_on?.pass_rate} vs OFF ${r.summary?.blind?.forge_off?.pass_rate}）`:(r.error||'配对评测执行失败');
  if(r.ok)await loadForgeEval();});
});
forgeEvalHost.querySelector('#sfForgeApprove').addEventListener('submit',async e=>{
 e.preventDefault();const f=e.target,status=f.querySelector('[data-status]'),v=Object.fromEntries(new FormData(f));
 await withBtn(e.submitter||f.querySelector('button'),async()=>{const r=await api('/api/engine/releases',{batch_id:v.batch_id,applicability:v.applicability});status.textContent=r.ok?'已保存':(r.error||'保存失败');if(r.ok){f.reset();await loadForgeEval();}});
});
