/* The experience network is an inline part of the engine, never another page. */
async function installNetwork(root,call,key){
 let host=root.querySelector('.experience-network');
 if(!host){host=document.createElement('section');host.className='experience-network';root.appendChild(host);}
 const valid=()=>root.isConnected&&root.dataset.networkKey===key;root.dataset.networkKey=key;
 const e=sourceEscape;
 function status(message){let target=host.querySelector('.network-result');if(!target){target=document.createElement('p');target.className='network-result';target.setAttribute('role','status');host.appendChild(target);}target.textContent=message;}
 async function load(){
  try{const d=await call('');if(!valid())return;
   host.innerHTML=`<div class="network-heading"><h3>跨团队经验网络</h3><span class="quiet sub">${d.counts.teams} 个贡献团队 · ${d.counts.listed??d.counts.strategies} 项已上架 · ${d.counts.reuse} 次复用${d.counts.favorable!=null?'（'+d.counts.favorable+' 次检查通过）':''}${d.publish_quality?' · 上架门槛：质量指数 ≥ '+d.publish_quality:''}</span></div><p class="quiet sub">已审核策略按需供 Agent 检索。导入本项目后仍需审核；连续两次复用检查失败会隔离。公开内容不含原始命令、输出与文件路径。</p><div class="network-editor"></div><label class="network-search">查找共享经验<input type="search" placeholder="按问题、方法或适用条件筛选" aria-label="查找共享经验"></label><div class="network-assets">${d.assets.map(a=>`<article class="network-asset" data-network-text="${e(JSON.stringify(a.strategy).toLowerCase())}"><div class="stack-line forge-line"><h3>${e(a.strategy.title)}</h3><span class="status ${a.state==='active'?'active':'blocked'}">${!a.contributors?'已撤回':a.state==='active'?'可供检索':'已隔离'}</span></div><p>${e(a.strategy.when)}</p><div class="quiet sub">${a.contributors} 个团队贡献 · ${a.evidence.length} 份检查摘要 · ${a.reuse.uses} 次复用 · ${a.reuse.failed||0} 次失败</div><details><summary>方法与来源</summary><dl><dt>前提</dt><dd>${e(a.strategy.preconditions)}</dd><dt>步骤</dt><dd><ol>${a.strategy.steps.map(s=>`<li>${e(s)}</li>`).join('')}</ol></dd><dt>验证</dt><dd>${e(a.strategy.validation)}</dd><dt>边界</dt><dd>${e(a.strategy.limits)}</dd><dt>贡献团队标识</dt><dd>${a.sources.map(e).join('、')}</dd></dl><p class="quiet sub">检查摘要由发布团队报告，需在当前任务重新验证。</p></details><div class="card-actions"><button class="btn button ghost" data-network-import="${a.id}" ${a.imported||!a.contributors||a.state!=='active'?'disabled':''}>${a.imported?'已导入当前项目':'导入本项目待审核'}</button>${a.mine&&d.can_publish?`<button class="btn button ghost" data-network-withdraw="${a.id}">撤回当前项目贡献</button>`:''}</div></article>`).join('')||'<p class="quiet sub">还没有共享经验。团队审核启用策略后，可审阅并发布到这里。</p>'}</div><p class="network-result" role="status"></p>`;
   host.querySelector('input[type=search]').oninput=e=>host.querySelectorAll('.network-asset').forEach(a=>a.hidden=!a.dataset.networkText.includes(e.target.value.toLowerCase()));
   host.querySelectorAll('[data-network-import],[data-network-withdraw]').forEach(b=>b.onclick=async()=>{b.disabled=true;try{await call('/'+(b.dataset.networkImport||b.dataset.networkWithdraw)+'/'+(b.dataset.networkImport?'import':'withdraw'),{});await load();}catch(err){host.querySelector('.network-result').textContent=err.message;b.disabled=false;}});
  }catch(err){if(valid())host.textContent='共享经验暂不可用：'+err.message;}
 }
 const ready=load();
 root.querySelectorAll('[data-network-share]').forEach(b=>b.onclick=async()=>{
  b.disabled=true;
  try{await ready;if(!host.querySelector('.network-editor'))await load();if(!valid())return;if(!host.querySelector('.network-editor'))throw Error('共享经验暂不可用，请稍后重试');const d=await call('/preview',{id:b.dataset.networkShare});if(!valid())return;
   const editor=host.querySelector('.network-editor');editor.innerHTML=`<form class="network-publish"><h3>审阅将向其他团队公开的内容</h3><p class="quiet sub">修改方法需回到项目重新验证。此处只发布已审核的原策略。</p><p class="quiet sub">${e(d.notice)} · ${d.evidence_count} 份检查摘要</p>${[['title','标题'],['when','适用问题'],['preconditions','适用前提'],['steps','方法步骤（每行一步）'],['validation','验证方法'],['limits','适用边界']].map(([k,label])=>`<label class="field lb">${label}<textarea name="${k}" readonly required rows="${k==='steps'?4:2}">${e(k==='steps'?d.strategy.steps.join('\n'):d.strategy[k])}</textarea></label>`).join('')}<label class="check-field"><input type="checkbox" name="confirmed" required>已检查内容，可以向本系统其他团队公开</label><div class="form-actions"><button type="button" class="btn button ghost" data-cancel>取消</button><button class="btn button primary" type="submit">发布共享经验</button></div><p class="bad" role="alert"></p></form>`;
   editor.querySelector('[data-cancel]').onclick=()=>editor.replaceChildren();
   editor.querySelector('form').onsubmit=async ev=>{ev.preventDefault();const f=ev.target,values=Object.fromEntries(new FormData(f)),submit=f.querySelector('[type=submit]');submit.disabled=true;
    try{const s={...d.strategy,...Object.fromEntries(['title','when','preconditions','validation','limits'].map(k=>[k,values[k]])),steps:values.steps.split('\n').map(x=>x.trim()).filter(Boolean)};await call('/publish',{id:b.dataset.networkShare,strategy:s,confirmed:f.elements.confirmed.checked});await load();host.querySelector('.network-result').textContent='已发布，其他团队 Agent 可按需检索。';}catch(err){f.querySelector('[role=alert]').textContent=err.message;submit.disabled=false;}};
   editor.scrollIntoView({block:'start'});
  }catch(err){if(valid())status(err.message);}finally{b.disabled=false;}
 });
 await ready;
}
