/* Common, escaped rendering for both clients. Highlight.js is bundled offline. */
function sourceEscape(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function renderSource(path,text){
 const ext=String(path).split('.').pop().toLowerCase();
 const languages={js:'javascript',cjs:'javascript',mjs:'javascript',jsx:'javascript',ts:'typescript',tsx:'typescript',py:'python',html:'xml',htm:'xml',svg:'xml',xml:'xml',css:'css',json:'json',yaml:'yaml',yml:'yaml',md:'markdown',sh:'bash',bat:'dos',ps1:'powershell',sql:'sql',php:'php',c:'c',h:'c',cpp:'cpp',java:'java',go:'go',rs:'rust',ini:'ini',toml:'ini',txt:'plaintext'};
 const language=languages[ext],safe=sourceEscape(text);
 if(!language||typeof hljs==='undefined'||!hljs.getLanguage(language))return safe;
 try{return hljs.highlight(String(text),{language,ignoreIllegals:true}).value;}catch{return safe;}
}
function readableFields(value,depth=0){
 if(typeof value==='string'){try{value=JSON.parse(value);}catch{return `<p>${sourceEscape(value)}</p>`;}}
 const labels={cny_per_unit:'人民币换算汇率',weekdays:'适用星期',effective_from:'生效日期',effective_to:'结束日期',below_cny:'额度阈值（元）',model:'模型',state:'状态',mode:'方向',enabled:'已启用',auto_share:'自动分享',context_chars:'检索字数',reason:'原因',reasons:'依据',score:'完整度',eligible:'达到门槛',successful_runs:'通过检查的运行',run_id:'运行编号',outcome:'检查结果',task:'任务',environment:'环境',duration:'用时（秒）',model_calls:'模型调用次数',checks:'检查',exit:'退出码',command:'命令',excerpt:'输出摘要',strategy_id:'策略编号',event:'事件',id:'编号',asset:'策略',actor:'操作者',validation:'重验方法',reuse_id:'引用编号',uses:'引用次数',status:'状态',input:'输入',output:'输出',cache_read:'缓存读取',cache_write:'缓存写入',in_cny:'输入单价',out_cny:'输出单价',cache_read_cny:'缓存读取单价',cache_write_cny:'缓存写入单价',periods:'计费时段',default:'默认',rules:'价格规则',name:'名称',start:'开始',end:'结束',timezone:'时区',price:'单价',input_per_million:'输入单价 / 百万',output_per_million:'输出单价 / 百万',start_hour:'开始时间',end_hour:'结束时间',currency:'币种',from:'开始',to:'结束',multiplier:'倍率'};
 const words={true:'是',false:'否',active:'已启用',candidate:'待验证',quarantined:'已隔离',balanced:'均衡',repair:'仅修复',checks_passed:'检查通过',incomplete:'记录未完备',failed:'检查失败'};
 if(value===null||value===undefined)return '<span>未设置</span>';
 if(typeof value!=='object'||depth>6)return sourceEscape(words[String(value)]||String(value));
 if(Array.isArray(value))return value.length?`<ul class="readable-list">${value.map(v=>`<li>${readableFields(v,depth+1)}</li>`).join('')}</ul>`:'<span>无</span>';
 return `<dl class="readable-fields">${Object.entries(value).map(([k,v])=>`<dt>${sourceEscape(labels[k]||k)}</dt><dd>${readableFields(v,depth+1)}</dd>`).join('')}</dl>`;
}

/* Shared presentation of strategy, execution evidence and evolution history. */
const enginePresentation=new Map();
document.addEventListener('click',e=>{
 document.querySelectorAll('.compact-menu[open]').forEach(d=>{
  if(!d.contains(e.target)||e.target.closest('.menu-items button'))d.open=false;
 });
});
document.addEventListener('keydown',e=>{
 if(e.key!=='Escape')return;
 const menu=document.activeElement?.closest('.compact-menu[open]')||document.querySelector('.compact-menu[open]');
 if(menu){e.preventDefault();menu.open=false;menu.querySelector('summary').focus();}
});
let coordTab='people';
document.addEventListener('click',e=>{const b=e.target.closest('[data-coord-tab]');if(!b)return;coordTab=b.dataset.coordTab;const card=b.closest('.coord-card');
 card.querySelectorAll('[data-coord-tab]').forEach(x=>{const on=x===b;x.setAttribute('aria-selected',String(on));x.tabIndex=on?0:-1;});
 card.querySelector('#coord-roster').hidden=coordTab!=='people';card.querySelector('#coord-mail').hidden=coordTab!=='record';});
document.addEventListener('keydown',e=>{const b=e.target.closest?.('[data-coord-tab]');if(!b||!['ArrowLeft','ArrowRight'].includes(e.key))return;e.preventDefault();
 const next=b.closest('.coord-tabs').querySelector(`[data-coord-tab="${b.dataset.coordTab==='people'?'record':'people'}"]`);next.focus();next.click();});
function coordinationOverview(nodes,messages,{members=[],manage=false,me=null,active=true,offline=false,statusElsewhere=false}={}){
 const e=sourceEscape;
 const list=members.length?members:[...new Map(nodes.map(n=>[n.member_id,{id:n.member_id,name:n.member}])).values()];
 const rows=list.map(m=>{
  const devices=nodes.filter(n=>Number(n.member_id)===Number(m.id)),online=active&&(m.online??devices.some(n=>n.agent_online));
  const paused=m.agent?.state==='paused'||devices.some(n=>n.agent_state==='paused');
  const connected=m.device_online||devices.some(n=>n.online);
  const status=!active?'项目未启用':online?'Agent 可接单':m.agent?.state==='draining'?'Agent 正在收尾':paused?'Agent 已暂停':'Agent 未启动';
  /* 网页任务清单的成员分组条已经说明设备离线与 Agent 未启动，这里只保留状态点，不重复文字 */
  const quiet=statusElsewhere&&active&&!online&&!paused&&m.agent?.state!=='draining';
  return `<article class="coord-member" data-member="${e(m.id)}"><div class="coord-person"><b>${e(m.name)}</b><span class="coord-device-state">${quiet?'':`设备${connected?'在线':'离线'} · `}${m.running??devices.reduce((n,d)=>n+(d.children||[]).filter(c=>c.status==='doing').length,0)} 项执行中</span></div><span class="coord-agent-state ${online?'ready':''}"${quiet?` aria-label="${e(status)}"`:''}>${quiet?'':status}</span>${manage||Number(me)===Number(m.id)?`<button type="button" class="button btn ghost coord-control" data-coord-control="${e(m.id)}" data-paused="${!paused}" ${!active||offline?'disabled title="当前项目未启用或本机离线"':''}>${paused?'允许接单':'暂停接单'}</button>`:''}<div class="coord-devices"${devices.length>1?` title="${e(devices.map(n=>(n.name||'本地设备')+(n.online?' · 设备在线':' · 设备离线')).join('、'))}"`:''}>${devices.slice(0,1).map(n=>`<span class="coord-device"><span class="device-indicator ${n.online?'connected':''}"></span>${e(n.name||'本地设备')}${quiet?'':`<small>${n.online?'设备在线':'设备离线'} / ${!active?'项目未启用':n.agent_online?'Agent 就绪':n.agent_state==='paused'?'Agent 暂停':'Agent 未启动'}</small>`}</span>`).join('')+(devices.length>1?`<span class="coord-device-more">+${devices.length-1} 台</span>`:'')||'<span class="sub quiet">尚无设备连接；在本地端连接团队后显示。</span>'}</div></article>`;
 }).join('');
 const mail=messages.slice().reverse().map(m=>`<article class="coord-message"><div><b>${e(m.sender_name)} → ${e(list.find(x=>Number(x.id)===Number(m.recipient))?.name||m.recipient)}</b><time>${m.ts?new Date(m.ts*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):''}</time></div><span class="coord-message-kind">${e({question:'提问',answer:'回复',handoff:'交接',experience:'经验'}[m.topic]||'协作')} · ${m.origin==='agent'?'Agent 自主':'人工资料'}${m.task_id?' · 任务 #'+e(m.task_id):''}</span><p>${e(m.text)}</p></article>`).join('');
 /* 成员与执行器、协作记录合并为一张卡片，用分页切换，默认显示成员；轮询重绘后保持当前分页 */
 const tab=coordTab==='record'?'record':'people';
 return `<p class="coord-explanation">设备在线表示已连接，Agent 可接单表示当前项目执行器已就绪。Agent 按需自主提问、回复与交接。</p><div class="coord-workspace"><section class="panel coord-card"><div class="coord-tabs" role="tablist" aria-label="成员与协作记录"><button type="button" role="tab" id="coord-tab-people" aria-controls="coord-roster" data-coord-tab="people" aria-selected="${tab==='people'}" tabindex="${tab==='people'?0:-1}">成员与执行器 <span>${list.filter(m=>active&&(m.online??nodes.some(n=>Number(n.member_id)===Number(m.id)&&n.agent_online))).length} / ${list.length} 可接单</span></button><button type="button" role="tab" id="coord-tab-record" aria-controls="coord-mail" data-coord-tab="record" aria-selected="${tab==='record'}" tabindex="${tab==='record'?0:-1}">协作记录 <span>${messages.length} 条</span></button></div><div class="coord-roster scroll-region" id="coord-roster" role="tabpanel" aria-labelledby="coord-tab-people" ${tab==='people'?'':'hidden'}>${rows||'<p class="coord-empty">暂无团队成员，连接团队后查看。</p>'}</div><div class="coord-mail scroll-region" id="coord-mail" role="tabpanel" aria-labelledby="coord-tab-record" ${tab==='record'?'':'hidden'}>${mail||'<p class="coord-empty">暂无协作记录。Agent 工作时会按需交流，无需人员代发消息。</p>'}</div></section></div>`;
}
function installEngineViews(root,data,{remote=false,key='default'}={}){
 const q=s=>root.querySelector(s),safe=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const grid=q('.forge-grid,.forge-cards');if(!grid)return;
 const assets=data.assets||[],history=q('.forge-events,.forge-event-panel'),search=q('#forge-search,#forge-query'),results=q('#forge-results,#forge-query-results'),heading=q('.section-label')||grid.previousElementSibling;
 const policy=q('#forge-policy,#forge-settings');
 if(heading?.matches('.section-label,h3'))heading.remove();
 if(policy){const details=document.createElement('details');details.className='engine-settings';details.dataset.disclosure='engine-settings';details.innerHTML='<summary>经验库设置</summary>';policy.before(details);details.appendChild(policy);policy.classList.remove('panel');}
 const count=id=>id==='all'?assets.length:assets.filter(a=>a.state===id).length;
 const filters=document.createElement('label');filters.className='engine-filters';filters.innerHTML='<span>策略状态</span><select aria-label="策略状态">'+[['active','可供检索'],['candidate','待验证'],['quarantined','已隔离'],['all','全部']].map(([id,label])=>`<option value="${id}">${label}（${count(id)}）</option>`).join('')+'</select>';grid.before(filters);
 const available=document.createElement('h3');available.className='engine-available';available.textContent='可用策略';filters.before(available);
 /* 查找经验放在最前；统计、流程说明默认收起，审核、设置、评测与发布按角色在下方展开 */
 if(search){const find=document.createElement('section');find.className='engine-find';find.setAttribute('aria-labelledby','engine-find-title');
  find.innerHTML='<h3 id="engine-find-title">查找经验</h3><p class="sub quiet">在当前项目和团队已启用的经验中查找。结果显示来源与核对状态，只作参考，需按当前任务重新验证。</p>';
  root.prepend(find);find.appendChild(search);if(results)find.appendChild(results);}
 const insights=q('.forge-insights');
 if(insights&&!insights.closest('details.engine-stats')){const wrap=document.createElement('details');wrap.className='engine-stats';wrap.dataset.disclosure='engine-stats';wrap.innerHTML='<summary>运行证据、准入与复用统计</summary>';insights.before(wrap);wrap.appendChild(insights);}
 const display=enginePresentation.get(key)||{filter:'active'};const select=filters.querySelector('select');select.value=display.filter;
 const blank=document.createElement('p');blank.className='quiet sub';blank.textContent='此状态下暂无策略。';grid.after(blank);
 function update(){let visible=0;[...grid.children].forEach((card,i)=>{card.hidden=!!assets[i]&&select.value!=='all'&&assets[i].state!==select.value;if(!card.hidden)visible++;});blank.hidden=visible>0;enginePresentation.set(key,{filter:select.value});}
 select.onchange=update;update();
 // Each strategy already contains its execution evidence; keep history in place.
 if(history){history.hidden=false;history.id='engine-history';const d=history.matches('details')?history:history.querySelector('details');if(d)d.dataset.disclosure='engine-history';}
}
/* Forge 2.0 evolution pipeline views, shared by the hub page and the local Studio. */
function forgeInsights(d,{contribution=null,pointsNote='',network=null}={}){
 const e=sourceEscape,i=d.insights;if(!i)return '';
 const f=i.funnel,eff=i.effect,pct=(a,b)=>b?Math.round(a/b*100):0;
 const qualities=(d.assets||[]).map(a=>a.quality?.index).filter(x=>x!=null).sort((a,b)=>a-b),median=qualities.length?qualities[Math.floor(qualities.length/2)]:'—';
 const reuse=(d.assets||[]).reduce((n,a)=>n+(a.reuse?.uses||0),0),favorable=(d.assets||[]).reduce((n,a)=>n+(a.reuse?.favorable||0),0);
 const tile=(n,label,sub,tone)=>`<div class="forge-stat ${tone}"><b>${e(n)}</b><span>${e(label)}</span><small>${e(sub)}</small></div>`;
 const steps=[['采集轨迹','命令退出码、改动、耗时与调用逐次落盘',f.runs+' 次运行'],['定位进化点','哪一步由失败转为通过、解决了哪个信号',f.located+' 次定位'],
  ['收敛成策略','同类经历归为一族；失败做法记为反模式',f.converged+' / '+f.strategies+' 条收敛'],['准入 ⚑','完整度 ≥ 80 且两次不同运行通过；团队另需审核',f.admitted+' 条可检索'],
  ['跨团队上架 ⚑',network?'质量指数 ≥ '+network.gate+' 且管理员审阅后发布':'质量指数达标并审阅后发布到经验网络',network?network.listed+' 条已上架':'需团队审核后发布']];
 const bar=(label,t,tone)=>`<div class="forge-bar ${tone}"><span>${label}</span><progress class="forge-track" value="${t.rate??0}" max="100" aria-label="${label}检查通过率"></progress><b>${t.rate==null?'—':t.rate+'%'}</b><small>${t.passed}/${t.runs} 通过 · ${t.failed} 失败</small></div>`;
 return `<section class="forge-insights" aria-label="进化流水线">
 <div class="forge-stats">${tile(f.runs,'运行证据',f.located+' 次定位到进化点','blue')}${tile(f.admitted+' / '+f.strategies,'已准入策略','准入率 '+pct(f.admitted,f.strategies)+'%','green')}${tile(reuse,'复用次数',favorable+' 次复用后检查通过','amber')}${tile(median,'质量指数中位','经验缺口 '+i.gaps.length+' 个','rose')}</div>
 <ol class="forge-pipeline">${steps.map(([t,s,n],k)=>`<li class="${k>=3?'gate':''}"><b>${k+1} ${t}</b><span>${s}</span><em>${e(n)}</em></li>`).join('')}</ol>
 <p class="forge-note">两道闸门 = 证据完整度与两次通过 + 质量指数${network?' ≥ '+network.gate:''}；成败都记录，失败经验成为反模式，避免重复踩坑。${e(i.quality_note)}</p>
 <div class="forge-two"><article class="forge-effect"><h4>效果对照 · 正面与反面一起看</h4>${bar('引用了策略',eff.with_reference,'with')}${bar('未引用策略',eff.without_reference,'without')}<p class="forge-note">${e(eff.note)}</p></article>
 <article class="forge-gaps"><h4>经验缺口 · 失败过、尚无准入策略解决的信号</h4>${i.gaps.length?'<ul>'+i.gaps.map(g=>`<li><code>${e(g.signal)}</code><span>${g.failures} 次失败${g.task?' · '+e(g.task):''}</span></li>`).join('')+'</ul>':'<p class="forge-note">暂无未解决的失败信号。</p>'}<p class="forge-note">填补缺口的准入策略为作者计入贡献积分。</p></article></div>
 ${i.families.length?`<div class="forge-families"><h4>策略族 · 相似经历收敛</h4>${i.families.map(x=>`<div><b>${x.size} 条相似策略 · ${x.passed} 次通过</b><span>${x.signals.map(s=>`<code>${e(s)}</code>`).join('')}</span>${x.anti_patterns.length?`<small>反模式：${x.anti_patterns.map(e).join('；')}</small>`:''}</div>`).join('')}</div>`:''}
 ${contribution?`<div class="forge-board"><h4>贡献积分</h4>${contribution.length?'<ol>'+contribution.map(r=>`<li><b>${e(r.name)}</b><span>${r.points} 分</span><small>准入 ${r.admitted} · 他人复用通过 ${r.reused} · 填补缺口 ${r.gaps}</small></li>`).join('')+'</ol>':'<p class="forge-note">策略准入或被他人复用后出现在这里。</p>'}<p class="forge-note">${e(pointsNote)}</p></div>`:''}
 </section>`;
}
function forgeAssetMeta(a){
 const e=sourceEscape,q=a.quality,st=a.stages||{},s=a.strategy||{};if(!q)return '';
 const turn=(a.evidence||[]).map(x=>x.turning_point).find(Boolean),radius=(a.evidence||[]).map(x=>x.blast_radius).find(Boolean);
 const list=(label,items,tone)=>items?.length?`<div class="forge-list ${tone}"><span>${label}</span><ul>${items.map(x=>`<li>${e(x)}</li>`).join('')}</ul></div>`:'';
 return `<div class="forge-meta"><div class="forge-meta-line"><span class="forge-q" title="${e(Object.entries(q.components).map(([k,v])=>({completeness:'完整度',observed:'观察通过率',adoption:'复用采纳',compactness:'体积',structure:'结构'}[k]+' '+v)).join(' · ')+'。'+q.note)}">质量 ${q.index}</span>
 <ol class="forge-steps">${[['collected','采集'],['located','定位'],['converged','收敛'],['admitted','准入']].map(([k,l])=>`<li class="${st[k]?'on':''}">${l}</li>`).join('')}</ol>
 <span class="forge-size">约 ${q.tokens} token${q.tokens>500?' · 超出 500 预算':''}</span>${a.family_size>1?`<span class="forge-size">同族 ${a.family_size} 条</span>`:''}</div>
 ${(a.signals||[]).length?`<div class="forge-signals">${a.signals.slice(0,8).map(x=>`<code>${e(x)}</code>`).join('')}</div>`:''}
 ${list('约束',s.guards,'guard')}${list('反模式',s.anti_patterns,'anti')}
 ${turn||radius||a.models?.length?`<p class="forge-note">${turn?'进化点：第 '+e(turn.step)+' 步'+(turn.method?' · '+e(turn.method):'')+(turn.resolved?.length?' · 解决 '+turn.resolved.map(e).join('、'):'')+'。':''}${radius?' 影响范围：'+radius.files+' 个文件 / '+radius.dirs+' 个目录。':''}${a.models?.length?' 通过检查的模型：'+a.models.map(e).join('、')+'。':''}</p>`:''}</div>`;
}
;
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
;
/* Forge registry uses the active team's project and the existing role checks. */
const forgeDialog=document.getElementById('manage-engine-body');forgeDialog.className='forge-inline';
let forgeData=null;
const forgeLabels={candidate:'待验证',active:'可供检索',quarantined:'已隔离',checks_passed:'命令检查通过',failed:'检查失败',incomplete:'证据未完备',record:'采集运行',gate:'质量门槛',review:'审核调控',recall:'检索引用',reuse_result:'复用结果',quarantine:'失败隔离',submission:'团队提交',policy:'经验库设置'};
function forgeAsset(a){const s=a.strategy,g=a.gate;return `<article class="forge-asset"><div class="forge-line"><b>${esc(s.title)}</b><span class="forge-state ${esc(a.state)}">${forgeLabels[a.state]}</span></div><p>${esc(s.when)}</p><div class="sub">${esc(s.platform)} · ${esc(s.intent)} · 证据完整度 ${g.score}/100 · ${g.successful_runs} 次完成检查 · ${a.reuse.uses} 次引用</div>${forgeAssetMeta(a)}<details><summary>查看策略与运行证据</summary><dl><dt>适用前提</dt><dd>${esc(s.preconditions)}</dd><dt>有序步骤</dt><dd><ol>${s.steps.map(x=>`<li>${esc(x)}</li>`).join('')}</ol></dd><dt>重验方法</dt><dd>${esc(s.validation)}</dd><dt>边界</dt><dd>${esc(s.limits)}</dd></dl><div class="sub">SHA-256 · ${esc(a.id)}</div>${a.evidence.slice(0,8).map(e=>`<div class="forge-evidence"><b>${forgeLabels[e.outcome]}</b> · ${esc(e.environment)}<div class="sub">${esc(e.task)} · 运行 ${esc(e.run_id)} · ${Math.round(e.duration)} 秒 / ${e.model_calls} 次模型调用</div>${e.checks.map(c=>`<pre>${esc(c.command)}\n退出码 ${c.exit} · ${esc(c.excerpt)}</pre>`).join('')||'<p>未记录命令检查</p>'}</div>`).join('')}<p class="sub">${g.reasons.map(esc).join('；')||'已达到本产品的证据完整度门槛。'}</p></details><div class="forge-line forge-actions">${forgeData.can_review?`<button class="btn ghost" data-forge-review="${a.id}" data-state="${a.state==='active'?'quarantined':'active'}" ${a.state!=='active'&&!g.eligible?'disabled':''}>${a.state==='active'?'隔离停用':'审核启用'}</button>`:''}${forgeData.can_review&&a.state==='active'?`<button class="btn ghost" data-network-share="${a.id}">发布跨团队经验</button>`:''}<button class="btn ghost" data-forge-export="${a.id}">导出证据包</button></div></article>`;}
function downloadForge(value,name){const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=name+'.forge.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
async function showForge(){
 const project=PROJECT_ID;
 if(!forgeDialog.innerHTML)forgeDialog.innerHTML='<p>正在加载经验库…</p>';
 try{const [d,net]=await Promise.all([api('/api/engine'),(featureOn('network')?api('/api/engine/network').catch(()=>null):null)]);if(project!==PROJECT_ID)return;if(!d.ok)throw Error(d.error||'经验库暂不可用');forgeData=d;const n=d.counts;const network=net?.ok?{gate:net.publish_quality,listed:net.counts.listed}:null;
 forgeDialog.innerHTML=`<div class="dh"><div><div class="sub">TEAMAGENT · 经验库 ${esc(d.version)}</div><h2>经验库</h2></div><button class="btn ghost" data-forge-close>关闭</button></div><details class="engine-about"><summary>经验库说明与统计</summary><p class="sub">团队证据由客户端报告，服务器未独立执行其中的命令。完整度评分不代表成功概率；引用后的任务结果不证明策略带来了提升。</p><p class="sub">策略 ${n.strategies} · 可供检索 ${n.active} · 运行证据 ${n.evidence} · 复用记录 ${n.reuse}</p></details>${forgeInsights(d,{contribution:d.contribution,pointsNote:d.points_note,network})}${d.can_review?`<form id="forge-policy" class="forge-controls"><label><input type="checkbox" name="enabled" ${d.policy.enabled?'checked':''}>启用项目经验库</label><label>复用方向 <select name="mode"><option value="balanced" ${d.policy.mode==='balanced'?'selected':''}>均衡</option><option value="repair" ${d.policy.mode==='repair'?'selected':''}>仅修复</option></select></label><button class="btn ghost">保存调控</button></form>`:`<p class="sub">项目经验库${d.policy.enabled?'已启用':'已停用'} · ${d.policy.mode==='repair'?'仅修复':'均衡模式'}；所有者和管理员可审核与隔离。</p>`}<form id="forge-search" class="forge-search"><input name="q" aria-label="检索经验库策略" placeholder="输入任务或错误，检索已启用策略" maxlength="1000"><button class="btn ghost">检索</button></form><div id="forge-results" aria-live="polite"></div><h3>项目策略与证据</h3><div class="forge-grid">${d.assets.length?d.assets.map(forgeAsset).join(''):'<div class="forge-empty">尚无策略资产。启动本地 Agent 完成任务后，证据默认保存本机；提交团队候选后在此审核。</div>'}</div><details class="forge-events"><summary>演进事件 · ${d.audit.events} 条 · 哈希链${d.audit.ok?'校验通过':'异常'}</summary><p class="sub">哈希链用于检查记录一致性，并非第三方签名或不可篡改证明。</p>${d.events.map(e=>`<div class="forge-event"><time>${new Date(e.ts*1000).toLocaleString()}</time><b>${forgeLabels[e.kind]||esc(e.kind)}</b><small>${esc(e.asset.slice(0,12))}</small><details><summary>详情</summary>${readableFields(e.body)}</details></div>`).join('')||'<p class="sub">尚无演进事件</p>'}</details>`;
 forgeDialog.querySelector('.dh')?.remove();
 forgeDialog.querySelectorAll('[data-forge-review]').forEach(b=>b.onclick=async()=>{b.disabled=true;try{const r=await api('/api/engine/strategies/'+b.dataset.forgeReview+'/review',{state:b.dataset.state});if(!r.ok)throw Error(r.error);await showForge();}catch(e){toast(e.message,'bad');}finally{b.disabled=false;}});
 forgeDialog.querySelectorAll('[data-forge-export]').forEach(b=>b.onclick=async()=>{try{const r=await api('/api/engine/strategies/'+b.dataset.forgeExport+'/bundle');if(!r.ok)throw Error(r.error);downloadForge(r.bundle,b.dataset.forgeExport.slice(0,12));}catch(e){toast(e.message,'bad');}});
 forgeDialog.querySelector('#forge-policy')?.addEventListener('submit',async e=>{e.preventDefault();try{const r=await api('/api/engine/policy',{enabled:e.target.elements.enabled.checked,mode:e.target.elements.mode.value});if(!r.ok)throw Error(r.error);await showForge();}catch(err){toast(err.message,'bad');}});
 installEngineViews(forgeDialog,d,{remote:true,key:'web:'+PROJECT_ID});
 if(featureOn('network'))installNetwork(forgeDialog,async(path,body)=>{const r=await api('/api/engine/network'+path,body);if(!r.ok)throw Error(r.error);return r;},'web:'+PROJECT_ID);
 forgeDialog.querySelector('#forge-search').onsubmit=async e=>{e.preventDefault();try{const r=await api('/api/engine/search?q='+encodeURIComponent(e.target.elements.q.value));if(!r.ok)throw Error(r.error);forgeDialog.querySelector('#forge-results').innerHTML=(r.matches||[]).map(x=>`<p><b>${esc(x.strategy.title)}</b> <span class="forge-state ${esc(x.state||'')}">${esc({team_library:'团队经验库',network:'跨团队网络',commons:'跨团队网络'}[x.source]||'当前项目')} · ${esc(forgeLabels[x.state]||'待核对')}</span><br><span class="sub">${esc(x.reason||'')}</span></p>`).join('')||'<p class="sub">暂无符合条件的已启用策略</p>';}catch(err){toast(err.message,'bad');}};
 }catch(e){forgeDialog.innerHTML=`<div class="dh"><h2>经验库</h2><button class="btn ghost" data-forge-close>关闭</button></div><p class="bad">${esc(e.message)}</p>`;forgeDialog.querySelector('.dh')?.remove();}
}

/* 评测、Skill 导出与团队试用版本属于协进经验库：从 Runner 页移到这里，按角色展开。运行节点与作业仍在 Runner 页。 */
const forgeEvalHost=document.createElement('details');forgeEvalHost.id='forge-eval';forgeEvalHost.className='engine-eval';forgeEvalHost.dataset.feature='forge';forgeEvalHost.hidden=true;
forgeEvalHost.innerHTML=`<summary>评测、Skill 导出与试用版本</summary>
 <div class="sf-mini"><h3>Skill 导出</h3><div data-sf-skills class="sf-muted">展开后加载…</div></div>
 <div class="sf-mini"><h3>经验库配对评测</h3><div class="sf-row"><button type="button" class="btn ghost" id="sfForgeRun">运行 12 样例配对评测 (ON/OFF)</button><span id="sfForgeEvalMsg" class="sf-muted" role="status"></span></div><div data-sf-forge-eval class="sf-muted"></div></div>
 <div class="sf-mini" id="sfForgeTrial"><h3>团队试用版本</h3><div id="sfForgeReleases" class="sf-muted"></div>
  <form id="sfForgeApprove" class="hx-form" hidden><label>真实盲测批次编号<input name="batch_id" required maxlength="120"></label>
   <label>适用场景与边界<textarea name="applicability" required minlength="10" maxlength="500"></textarea></label>
   <button class="btn ghost">人工批准试用</button><p data-status role="status"></p></form></div>`;
/* 由 workspace.js 在挂载协进经验库分页后放入 */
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
 sEl.innerHTML=sk?.skills?.length?'<table class="sf-table"><thead><tr><th>策略 / Skill</th><th>通过率</th><th>导出</th></tr></thead><tbody>'+sk.skills.slice(0,6).map(x=>`<tr><td>${esc(x.title)}</td><td>${Math.round((x.pass_rate||0)*100)}%</td><td><button type="button" class="btn ghost" data-sf-skill="${esc(x.id)}">下载 SKILL.md</button></td></tr>`).join('')+'</tbody></table>':esc(sk?'暂无可导出的经验库策略。':'未能读取经验库策略，请重试。');
 const batches=fe?.batches||[],feBox=forgeEvalHost.querySelector('[data-sf-forge-eval]');
 feBox.innerHTML=batches.length?'<table class="sf-table"><thead><tr><th>批次</th><th>策略/样本版本</th><th>结论</th><th>治理状态</th></tr></thead><tbody>'+batches.slice(0,5).map(b=>`<tr><td><code>${esc(b.id)}</code></td><td>${esc(b.strategy_id)}@${esc(b.strategy_version)} / ${esc(b.sample_version)}</td><td><span class="sf-pill">${esc(b.verdict)}</span> <span class="sf-muted">内置样例验算，不作为准入依据</span></td><td>${esc(b.governance_state)}</td></tr>`).join('')+'</tbody></table>':esc(fe?'尚未运行经验库配对评测批次（含 6 调优 + 6 盲测受控样例）。':'未能读取评测批次。');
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
;
/* 第 08 步：导航收口。任务视图在任务面板内切换，交付物集中到交付面板，团队级配置集中到团队设置页。
   原有分页编号（manage-xxx）保留为挂载容器，旧链接与原有 toggle 加载逻辑继续可用。 */
const management=document.createElement('section');management.id='management-page';   // 未归入新位置的分页的后备容器，不加入页面
const hubMain=document.getElementById('hub-main');
const taskPanel=document.getElementById('project-tasks');
const conversation=document.getElementById('conversation');
const coordination=document.getElementById('coordination-page');
const researchWorkspace=$('research-workspace');
const deliveryPanel=document.getElementById('delivery');
const teamSettings=document.getElementById('team-settings');
const taskHost=document.getElementById('task-view-host'),deliveryHost=document.getElementById('delivery-host'),tsHost=document.getElementById('ts-host');
conversation.before(taskPanel);
conversation.after(coordination);
coordination.after(researchWorkspace);
researchWorkspace.after(deliveryPanel);
const contentNav=document.createElement('nav');
contentNav.className='content-nav workspace-nav';contentNav.setAttribute('aria-label','工作台内容');
contentNav.innerHTML='<button type="button" data-workspace-todo>我的待办</button>';
const workspaceSections=[['任务','project-tasks'],['对话','conversation'],['论文','research-workspace'],['成果','delivery']];
for(const [label,target] of workspaceSections){
 const link=document.createElement('a');
 link.textContent=label;link.href='#'+target;
 link.dataset.workspaceSection='';
 if(target==='research-workspace'){link.hidden=true;link.id='workspace-paper-link';}
 $(target).classList.add('workspace-anchor');
 contentNav.appendChild(link);
}
const workspaceHeader=document.querySelector('#app .top');
workspaceHeader.appendChild(contentNav);
const restoreWorkspaceLink=installWorkspaceNavigation(workspaceHeader,[...workspaceSections.map(([,id])=>id),'coordination-page']);
/* 旧分页 → [区域, 分组]。区域：task 任务视图，delivery 交付，settings 团队设置 */
const PLACES={activity:['task','activity'],humans:['task','humans'],orch:['task','orch'],schedule:['task','schedule'],
 library:['delivery','library'],code:['delivery','code'],'project-tools':['delivery','project-tools'],engine:['delivery','engine'],
 team:['settings','members'],settings:['settings','model'],usage:['settings','usage'],connection:['settings','connection'],notify:['settings','notify']};
const TS_GROUPS={members:'team',model:'settings',usage:'usage',connection:'connection',notify:'notify',features:'settings',project:'settings'};
const TS_ADMIN=new Set(['model','features','project']);
const SETTING_CARDS={model:['set-model','set-budget'],features:['set-features'],project:['set-project']};
function mountManagement(id,title,body,admin=false){
 const d=document.createElement('details');d.id='manage-'+id;d.className='management-section place-section'+(admin?' adm':'');
 const heading=document.createElement('summary');heading.id={team:'teambtn',usage:'usagebtn',connection:'mybtn',settings:'setbtn',engine:'project-engine',humans:'manage-humans-title',papers:'manage-papers-title',library:'manage-library-title'}[id]||'manage-'+id+'-title';heading.textContent=title;
 d.appendChild(heading);
 const content=document.getElementById(body);d.appendChild(content);
 const area=PLACES[id]?.[0];(area==='task'?taskHost:area==='delivery'?deliveryHost:area==='settings'?tsHost:management).appendChild(d);
 content.querySelector(':scope>.dh')?.setAttribute('hidden','');content.classList.add('inline-tool');return d;
}
const activity=document.querySelector('.task-timeline');activity.classList.add('work-activity','management-section','place-section');activity.id='manage-activity';activity.querySelector('summary').textContent='执行时间轴与动态';
activity.appendChild(document.getElementById('pane-logs'));activity.appendChild(document.querySelector('#hub-main>.side'));
taskHost.appendChild(activity);
mountManagement('humans','人员任务','humanBody');
mountManagement('orch','依赖图','orchBody');
mountManagement('schedule','成员日程','scheduleBody');
mountManagement('library','资料库','libraryBody');
mountManagement('code','代码与 Git','pane-code');
mountManagement('engine','经验库','manage-engine-body').appendChild(forgeEvalHost);
const projectToolsBody=document.createElement('div');
projectToolsBody.id='project-tools-body';
deliveryHost.appendChild(projectToolsBody);
mountManagement('project-tools','接入与算力','project-tools-body');
mountManagement('team','账号与团队','teamDialog');
mountManagement('usage','用量与费用','usageDialog');
mountManagement('connection','外部工具接入','mydrawer');
document.getElementById('manage-connection').addEventListener('toggle', e => {
 if(!e.target.open)showMcpSecret();
});
mountManagement('settings','团队配置','drawer',true);
const isAdmin=()=>ME?.role==='admin';
const appRoot=()=>document.getElementById('app');
function openPlace(host,id){
 host.querySelectorAll(':scope>details').forEach(x=>{const on=x.id==='manage-'+id;if(x.open!==on)x.open=on;x.classList.toggle('place-on',on);});
}
function markTabs(selector,attr,value){
 document.querySelectorAll(selector).forEach(b=>{const on=b.getAttribute(attr)===value;b.classList.toggle('on',on);if(b.matches('a')){if(on)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');}else{b.setAttribute('aria-selected',on);b.tabIndex=on?0:-1;}});
}
let taskView='list',deliveryTab='',tsGroup='';
function showTaskView(view,initial=false){
 const tab=document.querySelector(`[data-task-view="${view}"]`);
 if(view!=='list'&&(!PLACES[view]||!tab||tab.hidden))view='list';
 taskView=view;
 document.getElementById('cols').hidden=view!=='list';taskHost.hidden=view==='list';
 openPlace(taskHost,view==='list'?'':view);
 markTabs('[data-task-view]','data-task-view',view);
 if(!initial&&TOKEN)localStorage.setItem('tm_task_view',view);
}
function showDelivery(tab,initial=false){
 const tabs=[...document.querySelectorAll('[data-delivery-tab]')].filter(b=>!b.hidden);
 if(!tabs.some(b=>b.dataset.deliveryTab===tab))tab=tabs[0]?.dataset.deliveryTab||'library';
 deliveryTab=tab;openPlace(deliveryHost,tab);markTabs('[data-delivery-tab]','data-delivery-tab',tab);
 if(!initial&&TOKEN)localStorage.setItem('tm_delivery_tab',tab);
}
function showSettingsGroup(group){
 if(!TS_GROUPS[group]||(TS_ADMIN.has(group)&&!isAdmin()))group='members';
 if(!TOKEN&&group!=='members'){toast('请先在“账号与团队”中创建或加入团队，再使用该功能','bad');group='members';}
 tsGroup=group;const id=TS_GROUPS[group];
 openPlace(tsHost,id);
 if(id==='settings'){const cards=SETTING_CARDS[group];document.querySelectorAll('#drawer .set-card').forEach(c=>{c.hidden=!cards.includes(c.id);});}
 markTabs('[data-ts-group]','data-ts-group',group);
}
function enterSettings(group,push=true){
 if(appRoot().hidden)return;
 appRoot().dataset.page='settings';teamSettings.hidden=false;showSettingsGroup(group);
 const hash='#team-settings/'+tsGroup;if(push&&location.hash!==hash)history.pushState(null,'',hash);
 window.scrollTo({top:0,behavior:'instant'});siteViews.show('team-settings');
}
function leaveSettings(push=true){
 if(appRoot().dataset.page!=='settings')return;
 delete appRoot().dataset.page;teamSettings.hidden=true;openPlace(tsHost,'');
 if(push&&location.hash.startsWith('#team-settings'))history.pushState(null,'','#project-tasks');
}
/* 打开某个旧分页：落到对应区域，返回承载它的元素 */
function hubTab(id,initial=false){
 if(!TOKEN&&appRoot().hidden)return null;   // 登录页显示中：不恢复，避免触发需要登录的加载
 const place=PLACES[id];if(!place){leaveSettings();showTaskView('list',initial);return taskPanel;}
 const [area,group]=place;
 if(!TOKEN&&area!=='settings'){toast('请先在“账号与团队”中创建或加入团队，再使用该功能','bad');enterSettings('members');return teamSettings;}
 if(area==='settings'){enterSettings(group);return teamSettings;}
 leaveSettings();
 if(area==='task'){showTaskView(group,initial);if(!initial)workspaceSection('project-tasks',false);return taskPanel;}
 showDelivery(group,initial);if(!initial)workspaceSection('delivery',false);return deliveryPanel;
}
function restoreHubTab(){
 showTaskView(localStorage.getItem('tm_task_view')||'list',true);
 showDelivery(localStorage.getItem('tm_delivery_tab')||'library',true);
 routeHash(true);
}
/* 地址：#team-settings[/分组] 打开团队设置；旧的 #manage-xxx 与 #management-page 改写到新位置 */
function routeHash(initial=false){
 const h=location.hash.slice(1);
 if(h==='team-settings'||h.startsWith('team-settings/')){enterSettings(h.split('/')[1]||'members',false);return true;}
 const legacy=h==='management-page'?'activity':h.startsWith('manage-')?h.slice(7):'';
 if(legacy&&PLACES[legacy]){
  const [area,group]=PLACES[legacy];
  if(area==='settings'){history.replaceState(null,'','#team-settings/'+group);enterSettings(group,false);}
  else{const target=area==='task'?'project-tasks':'delivery';history.replaceState(null,'','#'+target);hubTab(legacy,true);workspaceSection(target,false);}
  return true;
 }
 leaveSettings(false);return false;
}
addEventListener('hashchange',()=>{if(!appRoot().hidden&&!routeHash())restoreWorkspaceLink();});   // 从团队设置页回到工作台后再定位到目标面板
document.addEventListener('click',e=>{
 const tv=e.target.closest('[data-task-view]');if(tv){showTaskView(tv.dataset.taskView);return;}
 const dt=e.target.closest('[data-delivery-tab]');if(dt){showDelivery(dt.dataset.deliveryTab);return;}
 if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
 const g=e.target.closest('[data-ts-group]');if(g){e.preventDefault();enterSettings(g.dataset.tsGroup);return;}
 if(e.target.closest('[data-team-settings]')){e.preventDefault();enterSettings(tsGroup||'members');return;}
 if(e.target.closest('[data-team-settings-back]')){e.preventDefault();leaveSettings();window.scrollTo({top:0,behavior:'instant'});}
});
document.addEventListener('keydown',e=>{
 const tab=e.target.closest?.('.place-tabs [role=tab]');if(!tab||!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
 const tabs=[...tab.parentElement.querySelectorAll('[role=tab]')].filter(b=>!b.hidden&&b.getClientRects().length),i=tabs.indexOf(tab);if(i<0)return;e.preventDefault();
 const next=tabs[e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length];next.focus();next.click();
});
function hubView(view){
 appRoot().dataset.area='work';
 if(view==='manage')hubTab('activity');else{leaveSettings();window.scrollTo({top:0,behavior:'instant'});}
}
function hubManage(id,open=true){
 const d=document.getElementById('manage-'+id);if(!d)return;
 if(open){hubTab(id);return;}
 const area=PLACES[id]?.[0];
 if(area==='settings')leaveSettings();
 else if(area==='task'&&taskView===id)showTaskView('list');
}
let paperProject='';
function loadPaperTools(){
 if(!ME)return;const key=TOKEN+':'+PROJECT_ID;if(key===paperProject)return;paperProject=key;
 if(document.getElementById('manage-code')?.open)loadTree();
 if(document.getElementById('manage-engine')?.open)showForge();
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-hub-view]');if(b){e.preventDefault();hubView(b.dataset.hubView);}});
document.addEventListener('toggle',e=>{const t=e.target;if(!t.open||!t.classList?.contains('place-section'))return;const id=t.id;if(id==='manage-team'&&(!TOKEN||ME))openTeams();if(id==='manage-schedule'&&ME)openSchedule();if(id==='manage-connection'||id==='manage-usage'&&ME)loadMine();if(id==='manage-settings')loadSettings();if(id==='manage-code'&&ME)loadTree();if(id==='manage-engine'&&ME)showForge();if(id==='manage-project-tools'&&ME)window.refreshSurfacePanel?.(PROJECT_ID,PROJECT_KIND);},true);

const hubTodoScope=()=>ME && ({team:ME.team_id,member:ME.id,project:PROJECT_ID});
async function hubTodoRead(path, body){
 const r=await api(path,body);
 if(!r.ok)throw Error(r.error||'暂时无法读取待办');
 return r;
}
const pendingTodoKey='tm_workspace_todo';
async function openHubTodo(item,state=hubTodoScope()){
 if(!state||item.team_id!==state.team||item.member_id!==state.member)throw Error('当前账号与这项待办不匹配');
 if(item.project_id!==state.project){
  if(!projectData?.projects.some(project=>project.id===item.project_id))await refreshProjects();
  if(!projectData?.projects.some(project=>project.id===item.project_id&&project.state==='active'))throw Error('该项目已结束或不可用');
  sessionStorage.setItem(pendingTodoKey,JSON.stringify(item));
  chooseProject(item.project_id);
  return;
 }
 const target=await resolveWorkspaceTodo(item,state,hubTodoRead), id=target.id;
 switch(target.kind){
  case 'task_confirm': {
    const task=O.tasks.find(row=>row.id===id);
    if(!task)throw Error('任务暂未同步，请稍后重试');
    hubTab('list');workspaceSection('project-tasks',false);
    return openTaskConfirmation(task);
  }
  case 'human_task': case 'human_review': case 'agent_result': case 'upcoming':
    return humanViews.openTodo(target.kind,id);
  case 'issue': case 'issue_confirm':
    workspaceSection('conversation',false);
    return issueViews.detail(id);
  case 'paper_review':
    if(PROJECT_KIND!=='research')throw Error('当前项目未启用论文工作区');
    workspaceSection('research-workspace',false);
    return paperViews.open(id,true);
  case 'contract':
    hubManage('orch');
    return orchViews.open(id);
  case 'agent_stuck': {
    hubManage('activity');
    timelineTask=id;timelineDetail();
    const detailEl=$('timeline-task');
    if(detailEl){
      detailEl.classList.add('workspace-anchor');
      detailEl.closest('details')?.setAttribute('open','');
      workspaceSection('timeline-task');
      requestAnimationFrame(()=>detailEl.scrollIntoView({behavior:'smooth',block:'center'}));
    }
    break;
  }
 }
}
function resumeHubTodo(){
 const raw=sessionStorage.getItem(pendingTodoKey);
 if(!raw)return;
 sessionStorage.removeItem(pendingTodoKey);
 try{
  const item=JSON.parse(raw);
  if(item.project_id!==PROJECT_ID)throw Error('无法进入这项待办所属的项目');
  openHubTodo(item).catch(error=>toast(error.message,'bad'));
 }catch(error){toast(error.message,'bad');}
}
installWorkspaceTodo({scope:hubTodoScope,read:hubTodoRead,open:openHubTodo,notice:(message,kind)=>toast(message,kind||'bad'),esc,
 async batch(ids){
  const r=await hubTodoRead('/api/tasks/confirm-mine',{task_ids:ids});
  SIG='';refresh().catch(()=>{});
  return r;
 }});
hubView('work');
;
/* Team calendar editor, using the configured vision/multimodal model directly for schedule images. */
const weekdays = {mon:'周一', tue:'周二', wed:'周三', thu:'周四', fri:'周五', sat:'周六', sun:'周日'};
let scheduleView = null, schedulePoll = null, scheduleLoad = 0, scheduleEditRev = 0;
let scheduleDraftKey = '', scheduleLocal = null, scheduleImportResult = null, scheduleImportPoll = 0;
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
  row.querySelector('button').onclick = () => { row.remove(); saveScheduleEdit(); };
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
function readScheduleEditor() {
  const rules = [...$('scheduleRules').children].map(row => {
    const value = k => row.querySelector('[data-rule-' + k + ']').value;
    return {day:value('day') === 'date' ? value('date') : value('day'), start:value('start'), end:value('end'), kind:value('kind')};
  });
  return {rules, default_available:$('scheduleDefault').value === 'free'};
}
function writeScheduleLocal() {
  const d = scheduleLocal;
  writeWorkspaceDraft(scheduleDraftKey, d && (d.calendar || d.text || d.image || d.reference !== scheduleView?.today) ? d : null);
}
function saveScheduleEdit() {
  if (!scheduleView || !scheduleLocal) return;
  scheduleEditRev++;
  scheduleLocal.expected = scheduleLocal.calendar ? scheduleLocal.expected : scheduleView.updated;
  scheduleLocal.calendar = {...readScheduleEditor(), notes:[...$('scheduleNotes').children].map(li => li.textContent)};
  writeScheduleLocal();
}
function saveScheduleImportInput() {
  if (!scheduleLocal) return;
  scheduleLocal.text = $('scheduleText').value;
  scheduleLocal.reference = $('scheduleReference').value;
  writeScheduleLocal();
}
function showScheduleImageHint() {
  $('scheduleImageHint').textContent = scheduleLocal?.image && !$('scheduleImage').files.length ?
    '草稿原有日程图片，请重新选择文件。' : '';
}
function stopSchedulePoll() { clearTimeout(schedulePoll); schedulePoll = null; scheduleImportPoll++; }
function openInitialSchedule() {
  if (!scheduleLoad) openSchedule();
}
async function openSchedule({protectImport = false} = {}) {
  stopSchedulePoll();
  const key = ++scheduleLoad, member = scheduleTarget(), scope = workspaceDraftScope();
  scheduleView = scheduleLocal = scheduleImportResult = null;
  scheduleDraftKey = '';
  $('scheduleUseImport').hidden = true;
  $('scheduleImage').value = '';
  $('scheduleText').value = '';
  $('scheduleReference').value = '';
  $('scheduleRules').replaceChildren();
  $('scheduleNotes').replaceChildren();
  $('scheduleSaved').textContent = '';
  showScheduleImageHint();
  scheduleStatus('正在读取成员日程…');
  $('scheduleEditor').inert = true; $('scheduleImport').inert = true;
  try {
    const r = await api(schedulePath('', member));
    if (key !== scheduleLoad || scope !== workspaceDraftScope()) return;
    if (!r.ok) throw new Error(r.error);
    scheduleView = r;
    scheduleDraftKey = scope ? scope + 'schedule/' + (member || r.me) : '';
    scheduleLocal = readWorkspaceDraft(scheduleDraftKey) || {text:'', reference:r.today, image:false};
    $('scheduleMemberLabel').hidden = !r.admin;
    $('scheduleMember').replaceChildren(...r.members.map(m => new Option(m.id === r.me ? m.name + '（我）' : m.name, m.id, false, m.id === +(member || r.me))));
    $('scheduleApply').hidden = !r.admin || PROJECT_KIND === 'research';
    $('scheduleVision').hidden = !r.admin;
    $('scheduleVisionModel').value = r.vision_model || '';
    $('scheduleReference').value = scheduleLocal.reference ?? r.today;
    $('scheduleText').value = scheduleLocal.text || '';
    showScheduleImageHint();
    $('scheduleSaved').textContent = r.updated ? '已保存于 ' + scheduleTime(r.updated) : '尚未设置日程';
    editSchedule(scheduleLocal.calendar || r.calendar);
    const restored = scheduleLocal.calendar || scheduleLocal.text || scheduleLocal.image;
    scheduleStatus(restored ? '已恢复本机未保存的日程草稿。' : '');
    $('scheduleEditor').inert = false; $('scheduleImport').inert = false;
    $('scheduleImport').querySelector('button').disabled = false;
    showImport(r.draft, key, scheduleEditRev, protectImport || !!scheduleLocal.calendar);
  } catch (err) { if (key === scheduleLoad) scheduleStatus(err.message); }
}

function showImport(draft, key, startRev = scheduleEditRev, protectDraft = false) {
  if (!draft) return;
  const btn = $('scheduleImport').querySelector('button');
  btn.disabled = draft.state === 'running';
  if (draft.state === 'done') {
    scheduleImportResult = draft.result;
    if (protectDraft || scheduleEditRev !== startRev) {
      $('scheduleUseImport').hidden = false;
      scheduleStatus('AI 已提取时段，当前未保存的修改已保留。');
      return;
    }
    applyScheduleImport();
  } else if (draft.state === 'failed') {
    scheduleStatus(draft.result.error);
  } else {
    scheduleStatus('AI 正在提取时段…');
    const path = schedulePath(''), poll = ++scheduleImportPoll;
    schedulePoll = setTimeout(async () => {
      if (key !== scheduleLoad || poll !== scheduleImportPoll || !$('manage-schedule').open) return;
      try {
        const r = await api(path);
        if (key !== scheduleLoad || poll !== scheduleImportPoll) return;
        if (!r.ok || !r.draft) { btn.disabled = false; scheduleStatus(r.error || '已结束本次提取'); return; }
        showImport(r.draft, key, startRev, protectDraft);
      } catch (err) {
        if (key === scheduleLoad && poll === scheduleImportPoll) { btn.disabled = false; scheduleStatus(err.message); }
      }
    }, 1300);
  }
}

function applyScheduleImport() {
  editSchedule(scheduleImportResult);
  saveScheduleEdit();
  $('scheduleUseImport').hidden = true;
  scheduleStatus('已载入 AI 提取的草稿，请核对起止时间，再保存。');
}
$('scheduleUseImport').onclick = () => {
  if (scheduleImportResult && confirm('用 AI 提取的时段替换当前未保存的时段？')) applyScheduleImport();
};
$('scheduleMember').onchange = () => openSchedule();
$('scheduleEditor').addEventListener('input', saveScheduleEdit);
$('scheduleEditor').addEventListener('change', saveScheduleEdit);
$('scheduleAdd').onclick = () => { addScheduleRule(); saveScheduleEdit(); };
$('scheduleRestore').onclick = () => {
  if (!scheduleView || (scheduleLocal.calendar && !confirm('放弃未保存的时段并载入最新已保存日程？'))) return;
  scheduleLocal.calendar = null;
  writeScheduleLocal();
  openSchedule({protectImport:true});
};
$('scheduleText').addEventListener('input', saveScheduleImportInput);
$('scheduleReference').addEventListener('input', saveScheduleImportInput);
$('scheduleImage').addEventListener('change', () => {
  if (!scheduleLocal) return;
  scheduleLocal.image = !!$('scheduleImage').files.length;
  writeScheduleLocal();
  showScheduleImageHint();
});
$('scheduleText').addEventListener('paste', event => {
  const img = [...(event.clipboardData?.files || [])].find(f => /^image\/(png|jpeg|webp)$/.test(f.type));
  if (!img) return;
  event.preventDefault();
  const files = new DataTransfer(); files.items.add(img); $('scheduleImage').files = files.files;
  $('scheduleImage').dispatchEvent(new Event('change'));
});
$('scheduleImport').onsubmit = async e => {
  e.preventDefault();
  const btn = e.submitter, key = scheduleLoad, startRev = scheduleEditRev, protectDraft = !!scheduleLocal?.calendar;
  const form = new FormData(e.target), image = $('scheduleImage').files[0], path = schedulePath('/import');
  if (!String(form.get('text')).trim() && !image) { scheduleStatus('请输入文字或上传日程图片'); return; }
  if (image?.size > 4 * 1024 * 1024) { scheduleStatus('日程图片最大 4 MB'); return; }
  $('scheduleUseImport').hidden = true;
  try {
    await withBtn(btn, async () => {
      if (key !== scheduleLoad) return;
      const response = await fetch(path, {method:'POST', headers:{Authorization:'Bearer ' + TOKEN, 'X-Project-ID':PROJECT_ID}, body:form});
      const txt = await response.text();
      let r = null;
      try { r = txt ? JSON.parse(txt) : null; } catch (_) {}
      if (!response.ok || !r?.ok) throw new Error(r?.error || ('日程导入失败 (' + response.status + ')'));
    });
    if (key === scheduleLoad) showImport({state:'running'}, key, startRev, protectDraft);
  } catch (err) { if (key === scheduleLoad) scheduleStatus(err.message); }
};
$('scheduleEditor').onsubmit = e => {
  e.preventDefault();
  const key = scheduleDraftKey, path = schedulePath(''), submitted = readScheduleEditor();
  const snapshot = JSON.stringify(scheduleLocal?.calendar);
  const expected = scheduleLocal?.calendar ? scheduleLocal.expected : scheduleView?.updated;
  if (!scheduleView) return;
  withBtn(e.submitter, async () => {
    try {
      const r = await api(path, {...submitted, expected});
      if (!r.ok) throw new Error(r.error);
      const current = key === scheduleDraftKey, draft = current ? scheduleLocal : readWorkspaceDraft(key);
      if (draft) {
        if (JSON.stringify(draft.calendar) === snapshot) draft.calendar = null;
        draft.expected = r.updated;
        if (!current) writeWorkspaceDraft(key, draft);
      }
      if (current) {
        stopSchedulePoll();
        scheduleView.updated = r.updated;
        scheduleView.calendar = submitted;
        $('scheduleSaved').textContent = r.updated ? '已保存于 ' + scheduleTime(r.updated) : '尚未设置日程';
        $('scheduleUseImport').hidden = true;
        $('scheduleImport').querySelector('button').disabled = false;
        writeScheduleLocal();
        scheduleStatus(draft?.calendar ? '上一次提交已保存，之后的修改仍保留在草稿中。' : '日程已保存。');
      }
    } catch (err) { if (key === scheduleDraftKey) scheduleStatus(err.message); }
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
$('scheduleApply').onclick = () => openHubPlanAdjust('schedule');
;
/* Project navigation and management use the same permissions as the local app. */
let projectData=null,projectSig='';
const projectStates={active:'进行中',paused:'已暂停',completed:'已完成',archived:'已归档'};
const projectKinds={dev:'开发项目',research:'科研 · 论文项目'};
const defaultProjectKind=()=>{try{const k=sessionStorage.getItem('tm_entry_kind');if(k==='general'||k==='dev'||k==='research')return k;}catch(_){}return document.body.dataset.surface==='research'?'research':'general';};
const kindSelect=k=>`<label class="lb">项目性质<select name="kind">${Object.entries(projectKinds).map(([v,l])=>`<option value="${v}" ${k===v?'selected':''}>${l}</option>`).join('')}</select></label><p class="sub">开发项目的任务清单展示编程任务；科研项目展示论文的章节写作、实验与人工事项。两类项目共用调度、Agent 执行、经验库与共享代码。</p>`;
const briefField=(value='')=>`<label class="lb">项目目标<textarea name="brief" maxlength="10000">${esc(value)}</textarea></label>`;
const projectDialog=document.createElement('dialog');projectDialog.className='usage-dialog project-dialog';document.body.appendChild(projectDialog);
const projectBar=document.createElement('div');projectBar.className='project-bar';
document.querySelector('header.top .grow').before(projectBar);
function showProjectGoalForPlanning(){
 const plan=$('plan');
 openProjectGoalForm($('project-goal-form'),()=>plan,'btn',async body=>{
  const r=await api('/api/admin/plan',body);
  if(!r.ok)throw Error(r.error||'未能确认目标保存，请重试');
  return r;
 },(r,goal)=>{
  if(O)O.brief=goal;
  toast('项目目标已保存，规划已提交','ok');
  withBtn(plan,()=>watchProjectPlan(r)).catch(err=>toast(err.message||'读取规划进度失败','bad'));
 });
}
function chooseProject(id){
 localStorage.setItem('tm_project_'+TOKEN,id);
 const url=new URL(location.href);
 if(url.searchParams.has('ledger')){
  for(const key of ['ledger','team','project'])url.searchParams.delete(key);
  location.assign(url.href);
 }else location.reload();
}
function projectModal(title,body){projectDialog.innerHTML=`<div class="dh"><h2 id="project-dialog-title">${esc(title)}</h2><button class="btn ghost" data-close>关闭</button></div>${body}`;projectDialog.setAttribute('aria-labelledby','project-dialog-title');projectDialog.querySelector('[data-close]').onclick=()=>projectDialog.close();projectDialog.showModal();}
async function openProjectSettings(focusBrief=false){
 if(ME?.role!=='admin'||projectDialog.open)return;
 try{
  if(!projectData)await refreshProjects();
  const p=projectData?.projects.find(p=>p.id===PROJECT_ID);
  if(!p)throw Error('项目资料暂未加载，请稍后重试');
  projectModal('项目参数',`<form id="project-edit"><label class="lb">名称<input name="name" value="${esc(p.name)}" required maxlength="80"></label><label class="lb">项目状态<select name="state">${Object.entries(projectStates).map(([k,v])=>`<option value="${k}" ${p.state===k?'selected':''}>${v}</option>`).join('')}</select></label><label class="lb">优先级（1最高）<input name="priority" type="number" min="1" max="10" value="${p.priority}"></label>${kindSelect(p.kind||'dev')}${briefField(O?.brief)}<label class="lb">所有者要求<textarea name="instructions" maxlength="4000">${esc(p.instructions)}</textarea></label><p class="sub">暂停、完成和归档会停止该项目继续执行。自动模式在当前任务保存结束后按优先级选择可工作项目。</p><button class="btn">保存参数</button><p class="bad" data-error role="alert"></p></form>`);
  const form=$('project-edit');
  const initial=new FormData(form);
  if(focusBrief)form.elements.brief.focus();
  form.onsubmit=e=>{e.preventDefault();withBtn(e.submitter,async()=>{
   try{
    const changes=Object.fromEntries([...new FormData(form)].filter(([key,value])=>initial.get(key)!==value));
    if(!Object.keys(changes).length){projectDialog.close();return;}
    const j=await api('/api/projects/'+p.id,changes);
    if(!j.ok)throw Error(j.error||'保存失败');
    projectDialog.close();projectSig='';await refresh();await refreshProjects();await gettingStarted();
   }catch(err){if(projectDialog.open)form.querySelector('[data-error]').textContent=err.message;else toast(err.message,'bad');}
  });};
 }catch(err){toast(err.message,'bad');}
}
async function refreshProjects(){
 if(!TOKEN||!ME||projectDialog.open||document.querySelector('.top .compact-menu[open]')||(projectBar.contains(document.activeElement)&&document.activeElement?.tagName==='SELECT'))return;
 const r=await api('/api/projects');if(!r.ok)return;projectData=r;
 const signature=JSON.stringify([r.current,r.projects,r.team_name,r.owner_id,r.can_manage,ME.id]);loadPaperTools();if(signature===projectSig)return;projectSig=signature;
 const current=r.projects.find(p=>p.id===PROJECT_ID);
 projectBar.innerHTML=`<b>${esc(r.team_name)}</b><label class="team-picker-label" hidden>团队 <select id="team-picker" aria-label="切换团队"></select></label><label>项目分区 <select id="project-picker" aria-label="项目分区">${r.projects.map(p=>`<option value="${esc(p.id)}" ${p.id===PROJECT_ID?'selected':''}>${esc(p.name)}</option>`).join('')}</select></label><span class="sub">${ME.id===r.owner_id?'团队所有者':ME.role==='admin'?'团队管理员':'团队成员'}</span>`;
 renderTeamSwitcher();
 $('project-management-actions').innerHTML=r.can_manage?'<button class="btn ghost" id="new-team-project">新建项目</button><button class="btn ghost" id="edit-team-project">项目参数</button>':'';
 $('project-picker').onchange=e=>chooseProject(e.target.value);
 /* 项目名只在顶栏出现一次：长名称由下拉框截断，悬停显示全名与状态 */
 if(current)$('project-picker').title=`${current.name} · ${projectStates[current.state]} · 优先级 ${current.priority}`;
 const forgeButton=$('project-engine');forgeButton.onclick=null;forgeButton.disabled=false;
 $('new-team-project')?.addEventListener('click',()=>{
  projectModal('新建团队项目',`<form id="project-new"><label class="lb">项目名称<input name="name" required maxlength="80"></label>${kindSelect(defaultProjectKind())}${briefField()}<label class="lb">项目要求<textarea name="instructions" maxlength="4000"></textarea></label><button class="btn">创建项目</button><p class="bad" data-error role="alert"></p></form>`);
  $('project-new').onsubmit=e=>{e.preventDefault();withBtn(e.submitter,async()=>{try{const j=await api('/api/projects',Object.fromEntries(new FormData(e.target)));if(j.ok)chooseProject(j.project_id);else projectDialog.querySelector('[data-error]').textContent=j.error||'创建失败';}catch(err){projectDialog.querySelector('[data-error]').textContent=err.message||'创建失败';}});};
 });
 $('edit-team-project')?.addEventListener('click',()=>openProjectSettings());
 if($('app').dataset.area==='work')showProjectAgents();
}
let coordinationRequest=0;
async function showProjectAgents(){
 const request=++coordinationRequest,root=$('coordination-page');
 if(!root)return;
 try{
 const cachedState=PROJECT_STATE||projectData?.projects.find(p=>p.id===PROJECT_ID)?.state;
 const rosterRequest=O?.members&&cachedState?Promise.resolve({ok:true,overview:O,project_state:{state:cachedState}}):api('/api/overview');
 const [roster,mail,devices]=await Promise.all([rosterRequest,api('/api/agents/messages?audit=1'),api('/api/agents')]);
 if(request!==coordinationRequest)return;
 if(!roster.ok||!mail.ok||!devices.ok)throw Error('暂时无法读取协作状态，请稍后刷新。');
 const scroll=root.querySelector('.coord-mail')?.scrollTop||0,rosterScroll=root.querySelector('.coord-roster')?.scrollTop||0,focus=root.contains(document.activeElement)?document.activeElement?.dataset.coordControl:null;
 const nodes = devices.nodes || [], msgs = mail.messages || [];
 const hasOnline = nodes.some(n => n.online) || (roster.overview.members || []).some(m => m.online);
 if (!hasOnline && !msgs.length) { root.hidden = true; root.innerHTML = ''; return; }
 root.hidden = false;
 root.innerHTML=coordinationOverview(nodes,msgs,{members:roster.overview.members,manage:projectData?.can_manage,me:ME.id,active:(roster.project_state?.state||'active')==='active',statusElsewhere:true});
 const mailEl=root.querySelector('.coord-mail'); if(mailEl) mailEl.scrollTop=scroll;
 const rosterEl=root.querySelector('.coord-roster'); if(rosterEl) rosterEl.scrollTop=rosterScroll;
 if(focus)root.querySelector(`[data-coord-control="${focus}"]`)?.focus({preventScroll:true});
 root.querySelectorAll('[data-coord-control]').forEach(b=>b.onclick=async()=>{
  b.disabled=true;try{const j=await api('/api/agents/control',{member_id:Number(b.dataset.coordControl),paused:b.dataset.paused==='true'});if(!j.ok)throw Error(j.error);await showProjectAgents();}catch(e){toast(e.message,'bad');b.disabled=false;}
 });
 }catch(e){if(request===coordinationRequest){root.textContent=e.message;}}
}
setInterval(()=>{if(TOKEN&&ME&&$('app').dataset.area==='work'&&!document.hidden)showProjectAgents();},20000);
setInterval(()=>{if(!document.hidden)refreshProjects().catch(()=>{});},20000);
;
/* 人员协同与团队资料库：网页与本地 Studio 共用的渲染与交互。
   AI 下发并按技能分配人员任务；提交须逐条自检并满足附件要求；AI 预审仅供参考，由审核人终审。
   网络、上传下载、提示与分页状态由各端通过 io 注入：
   io.get(path) / io.post(path, body) 使用 hub 接口路径，失败时抛出 Error；
   io.upload(files, fields) 返回资产数组；io.download(asset)；io.image(id) 返回可显示的图片地址；
   io.waitJob(id)；io.toast(msg, kind)；io.me() 返回 {id, role}；io.isOpen('humans'|'library')；io.badge(id, n)。
   动态文本一律经过 hxEsc()。 */
const hxEsc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const hxTime = ts => ts ? new Date(ts * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false}) : '—';
const hxSize = n => n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
const HX_SOURCE = {ai: '云端AI下发', agent: 'Agent 转交', manual: '手动创建', paper: '论文规划'};
const HX_VERDICT = {pass: '符合', fail: '不符合', unclear: '无法判断'};
const HX_DECISION = {approve: '通过', rework: '退回修改', reject: '驳回'};
const HX_ASSET_STATE = {shared: '已共享', pending: '审核中', approved: '审核通过', superseded: '旧版本'};
const HX_SUB_STATE = {pending: '待审核', approved: '已通过', rework: '退回修改', rejected: '已驳回', superseded: '已由人工成果替换'};
const HX_AUDIT = {'task.create': '创建任务', 'task.plan': 'AI 下发', 'task.edit': '调整任务', 'task.start': '开始执行', 'task.submit': '提交成果', 'task.precheck': 'AI 预审', 'task.review': '审核结论',
  'task.agent': '交给 Agent 代办', 'task.agent_result': 'Agent 成果上传', 'task.agent_cancel': '取消 Agent 代办',
  'contract.propose': '提出前提约定', 'contract.amend': '修订前提约定', 'contract.agree': '确认前提约定', 'contract.reject': '拒绝前提约定', 'contract.withdraw': '撤回前提约定',
  'asset.upload': '上传文件', 'asset.edit': '修改文件', 'asset.delete': '删除文件', 'asset.distribute': '分发文件', 'asset.download': '下载文件', 'asset.ack': '确认签收',
  'issue.create': '提出问题', 'issue.resolve': '问题已解决', 'issue.reopen': '问题退回', 'issue.close': '问题关闭', 'issue.withdraw': '撤回问题', 'issue.forward': '问题转交', 'issue.comment': '问题补充', 'issue.triage': '问题分流'};
const HX_CLOSED = ['approved', 'rejected', 'cancelled'];
const HX_BTN = 'btn button primary', HX_GHOST = 'btn button ghost';
/* 自定义文件选择：按钮 + 已选文件名，支持拖放；原生输入框保留在按钮下方供键盘与读屏使用 */
const hxFilePick = (name, hint) => `<label class="hx-filepick" data-hint="${hxEsc(hint)}"><input type="file" name="${name}" multiple><span class="hx-file-btn"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 11V3M4.5 6.5 8 3l3.5 3.5M3 13h10" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>选择文件</span><span class="hx-file-names">${hxEsc(hint)}</span></label>`;
function hxPickUpdate(input) {
  const box = input.closest('.hx-filepick'), files = [...input.files], names = box.querySelector('.hx-file-names');
  box.classList.toggle('has', files.length > 0);
  names.textContent = files.length ? `已选 ${files.length} 个：` + files.slice(0, 3).map(f => `${f.name}（${hxSize(f.size)}）`).join('、') + (files.length > 3 ? ` 等` : '') : box.dataset.hint;
  names.title = files.map(f => f.name).join('、');
}
function hxPickInstall(root) {
  if (!root || root.__hxPick) return; root.__hxPick = true;
  root.addEventListener('change', e => { if (e.target.matches('.hx-filepick input')) hxPickUpdate(e.target); });
  root.addEventListener('dragover', e => { const b = e.target.closest?.('.hx-filepick'); if (b) { e.preventDefault(); b.classList.add('drag'); } });
  root.addEventListener('dragleave', e => e.target.closest?.('.hx-filepick')?.classList.remove('drag'));
  root.addEventListener('drop', e => { const b = e.target.closest?.('.hx-filepick'); if (!b || !e.dataTransfer?.files.length) return; e.preventDefault(); b.classList.remove('drag'); const input = b.querySelector('input'); input.files = e.dataTransfer.files; hxPickUpdate(input); });
}

async function hxOpenGates(io, modal, {paper, members, refresh}) {
  const path = '/api/human/gates';
  const data = await io.get(path + (paper ? '?paper_id=' + paper : ''));
  const formats = Object.entries(data.templates).map(([k, t]) => `<option value="${k}">${hxEsc(t.title)}</option>`).join('');
  const options = members.map(m => `<option value="${m.id}">${hxEsc(m.name)}</option>`).join('');
  const picks = (kind, label) => `<label class="hx-lb">${label}<select name="${kind}" multiple size="4">${data.candidates[kind].map(t => `<option value="${t.id}">#${t.id} ${hxEsc(t.title)}</option>`).join('')}</select></label>`;
  const tasks = ids => ids.map(id => '#' + id).join('、');
  const rows = data.gates.map(t => `<article class="hx-task"><div class="hx-line"><b>#${t.id} ${hxEsc(t.title)}</b><span class="hx-state">${hxEsc(t.status_label)}</span></div>
    <div class="hx-meta"><span>${hxEsc(t.scope_label)}</span><span>负责人 ${hxEsc(t.assignee_name)}</span>${t.blocks_agent.length ? `<span>Agent 任务 ${tasks(t.blocks_agent)}</span>` : ''}${t.blocks_human.length ? `<span>人员任务 ${tasks(t.blocks_human)}</span>` : ''}</div>
    ${t.open && data.can_create ? `<button type="button" class="${HX_GHOST}" data-gate-cancel="${t.id}">取消前置事项</button>` : ''}</article>`).join('');
  const dlg = modal('人工前置事项', `<div class="hx-form"><p class="hx-muted">在人提交并通过审核前，所选任务保持等待。已开工的任务继续执行。</p>
    ${rows || '<p class="hx-muted">还没有前置事项。</p>'}
    ${data.can_create && data.active ? `<details><summary>新建前置事项</summary><form class="hx-form">
      <label class="hx-lb">模板<select name="template"><option value="">自定义</option>${formats}</select></label>
      <label class="hx-lb">标题<input name="title" required maxlength="120"></label>
      <label class="hx-lb">验收标准（每行一条）<textarea name="criteria" required rows="4"></textarea></label>
      <div class="hx-row"><label class="hx-lb">负责人<select name="assignee"><option value="">自动分配</option>${options}</select></label>
      <label class="hx-lb">审核人<select name="reviewer"><option value="">自动分配</option>${options}</select></label></div>
      <div class="hx-row"><label class="hx-lb">最低附件数量<input name="need_files" type="number" min="0" max="10" value="0"></label>
      <label class="hx-lb">预计工时（分钟）<input name="est_min" type="number" min="0" max="10080" value="60"></label>
      <label class="hx-lb">截止时间<input name="due" type="datetime-local"></label></div>
      <label class="hx-lb">阻塞范围<select name="scope">${Object.entries(data.scopes).map(([k, title]) => `<option value="${k}">${hxEsc(title)}</option>`).join('')}</select></label>
      <div class="hx-row" data-gate-picks hidden>${picks('agent', 'Agent 任务')}${picks('human', '人员任务')}</div>
      <div class="hx-actions"><button type="submit" class="${HX_BTN}">创建前置事项</button></div></form></details>` : ''}
    <p class="hx-bad" data-err role="alert"></p></div>`, true);
  const err = dlg.querySelector('[data-err]');
  const apply = async (btn, action) => {
    btn.disabled = true;
    try { await action(); await refresh(); if (dlg.open) await hxOpenGates(io, modal, {paper, members, refresh}); }
    catch (e) { err.textContent = e.message; }
    finally { btn.disabled = false; }
  };
  for (const btn of dlg.querySelectorAll('[data-gate-cancel]')) btn.onclick = () => {
    if (confirm('取消后，等待这项确认的任务将被放行。继续取消？')) return apply(btn, () => io.post(`${path}/${btn.dataset.gateCancel}/cancel`, {}));
  };
  const form = dlg.querySelector('form');
  if (!form) return;
  const f = form.elements;
  f.template.onchange = () => {
    const t = data.templates[f.template.value];
    f.title.value = t?.title || ''; f.criteria.value = t?.criteria.join('\n') || '';
    f.need_files.value = t?.need_files ?? 0; f.est_min.value = t?.est_min ?? 60;
  };
  const updatePicks = () => { form.querySelector('[data-gate-picks]').hidden = f.scope.value !== 'some'; };
  f.scope.onchange = updatePicks; updatePicks();
  const selected = input => Array.from(input.selectedOptions, o => +o.value);
  form.onsubmit = e => {
    e.preventDefault();
    return apply(form.querySelector('[type=submit]'), () => io.post(path, { ...(paper ? {paper_id: paper} : {}),
      template: f.template.value, title: f.title.value, criteria: f.criteria.value, need_files: +f.need_files.value,
      est_min: +f.est_min.value, due_ts: f.due.value ? new Date(f.due.value).getTime() / 1000 : null,
      assignee: f.assignee.value || null, reviewer: f.reviewer.value || null, scope: f.scope.value,
      blocks: selected(f.agent), blocks_human: selected(f.human)}));
  };
}

function installHumanViews(hxRoot, libRoot, io) {
  const S = {data: null, sig: '', filter: localStorage.getItem('tm_hx_filter') || 'mine', lib: null, inbox: null, audit: null, auditOpen: false, auditAt: 0,
    libQuery: '', libFolder: '', libHistory: false, alive: true};
  let dialog = document.querySelector('dialog.hx-dialog:not(.px-dialog)');
  if (!dialog) { dialog = document.createElement('dialog'); dialog.className = 'hx-dialog'; document.body.appendChild(dialog); dialog.addEventListener('close', () => { if (!dialog.open) dialog.innerHTML = ''; }); }
  const me = () => io.me() || {};
  const editing = root => root?.contains(document.activeElement) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
  async function busy(btn, fn) { btn.disabled = true; try { return await fn(); } finally { btn.disabled = false; } }
  function modal(title, body, wide) {
    dialog.classList.toggle('wide', !!wide);
    dialog.innerHTML = `<div class="hx-dh"><h2>${hxEsc(title)}</h2><button class="${HX_GHOST}" type="button" data-hx-close>关闭</button></div>${body}`;
    dialog.querySelector('[data-hx-close]').onclick = () => dialog.close();
    if (!dialog.open) dialog.showModal();
    return dialog;
  }
  const fileChip = a => `<span class="hx-file"><button class="hx-link" type="button" data-hx-download="${a.id}" data-name="${hxEsc(a.name)}">${hxEsc(a.name)}</button><small>${hxSize(a.size)} · v${a.version} · SHA ${hxEsc(a.sha.slice(0, 10))}</small></span>`;
  const memberOptions = (sel, auto) => `${auto ? `<option value="">${hxEsc(auto)}</option>` : ''}${(S.data?.members || []).map(m => `<option value="${m.id}" ${m.id === sel ? 'selected' : ''}>${hxEsc(m.name)}${m.skills ? ' · ' + hxEsc(m.skills.slice(0, 24)) : ''} · 待办 ${m.open}</option>`).join('')}`;
  const auditRow = e => `<div class="hx-audit-row"><time>${hxTime(e.ts)}</time><b>${HX_AUDIT[e.kind] || hxEsc(e.kind)}</b><span>${hxEsc(e.actor_name)} · ${hxEsc(e.target)}</span><small title="${hxEsc(e.hash)}">${hxEsc(e.hash.slice(0, 10))}</small></div>`;
  async function onDownload(e) {
    const d = e.target.closest('[data-hx-download]'); if (!d) return; e.preventDefault();
    try { await io.download({id: +d.dataset.hxDownload, name: d.dataset.name}); } catch (err) { io.toast(err.message, 'bad'); }
  }

  /* ---------- 人员协同 ---------- */
  function visible(t) {
    if (S.filter === 'mine') return t.assignee === S.data.me && !HX_CLOSED.includes(t.status);
    if (S.filter === 'review') return t.can_review;
    if (S.filter === 'open') return !HX_CLOSED.includes(t.status);
    return true;
  }
  function aiLine(s) {
    const ai = s?.ai || {};
    if (ai.state === 'running') return '<span class="hx-ai">AI 预审进行中</span>';
    if (ai.state === 'done') { const bad = ai.items.filter(i => i.verdict !== 'pass').length; return `<span class="hx-ai ${ai.suggest === 'approve' ? 'good' : 'warn'}">AI 预审：${bad ? bad + ' 项需核对' : '各项符合'} · 仅供参考</span>`; }
    if (ai.state === 'failed') return '<span class="hx-ai warn">AI 预审失败，请人工核对</span>';
    return ai.state === 'off' ? '<span class="hx-ai">未配置模型，人工审核</span>' : '';
  }
  /* 两条并行的提交通道：人工上传，或交给负责人的 Agent 代办（完成后自动上传，可选自动提交审核）。人工成果优先，可替换待审的 Agent 成果。 */
  const agentPending = t => t.status === 'submitted' && t.latest?.origin === 'agent' && t.latest?.state === 'pending';
  const canSubmit = t => ['todo', 'doing', 'rework'].includes(t.status) || agentPending(t);
  function agentLine(t) {
    if (!t.agent_state) return '';
    const files = (t.agent_asset_rows || []).map(a => `<button class="hx-link" type="button" data-hx-download="${a.id}" data-name="${hxEsc(a.name)}">${hxEsc(a.name)}</button>`).join('、');
    const tail = t.agent_state === 'running' ? `（Agent 任务 #${t.agent_task}${t.agent_auto ? '，完成后自动提交审核' : '，完成后作为候选附件'}）；人工上传照常可用`
      : t.agent_state === 'done' ? (files ? '：' + files : '') : t.agent_note ? '：' + hxEsc(t.agent_note) : '';
    return `<div class="hx-meta hx-agent st-${hxEsc(t.agent_state)}"><span>${hxEsc(t.agent_state_label)}${tail}</span></div>`;
  }
  function card(t) {
    const mine = t.assignee === S.data.me, s = t.latest, closed = HX_CLOSED.includes(t.status);
    const gates = t.gate_wait || [], upstream = t.waiting_on || [];
    const waiting = gates.length || upstream.length;
    const manage = (mine || S.data.admin) && !closed && d_active();
    const adopt = mine && t.agent_state === 'done' && (t.agent_asset_rows || []).length && ['todo', 'doing', 'rework'].includes(t.status);
    const actions = [
      mine && d_active() && !waiting && ['todo', 'rework'].includes(t.status) ? `<button class="${HX_GHOST}" data-hx="start" data-id="${t.id}">开始执行</button>` : '',
      adopt && d_active() && !waiting ? `<button class="${HX_BTN}" data-hx="adopt" data-id="${t.id}">采用 Agent 成果提交</button>` : '',
      mine && d_active() && !waiting && canSubmit(t) ? `<button class="${adopt ? HX_GHOST : HX_BTN}" data-hx="submit" data-id="${t.id}">${agentPending(t) ? '人工提交（替换 Agent 成果）' : '人工提交成果'}</button>` : '',
      manage && !waiting && t.agent_state !== 'running' && ['todo', 'rework'].includes(t.status) ? `<button class="${HX_GHOST}" data-hx="web-ai" data-id="${t.id}">AI 在网页里完成</button>` : '',   /* 第 08 段 */
      manage && !t.human_only && !waiting && t.agent_state !== 'running' && ['todo', 'doing', 'rework'].includes(t.status) ? `<button class="${HX_GHOST}" data-hx="agent" data-id="${t.id}">${t.agent_state ? '重新交给 Agent' : '交给 Agent 执行'}</button>` : '',
      manage && t.agent_state === 'running' ? `<button class="${HX_GHOST}" data-hx="agent-cancel" data-id="${t.id}">取消 Agent 代办</button>` : '',
      t.can_review ? `<button class="${HX_BTN}" data-hx="review" data-id="${t.id}">审核成果</button>` : '',
      `<button class="${HX_GHOST}" data-hx="detail" data-id="${t.id}">详情与审计</button>`].join('');
    const due = t.due_ts ? `<span class="${t.due_ts < Date.now() / 1000 && !closed ? 'hx-bad' : ''}">截止 ${hxTime(t.due_ts)}</span>` : '';
    return `<article class="hx-task st-${hxEsc(t.status)}"><div class="hx-line"><b><span class="hx-muted">#${t.id}</span> ${hxEsc(t.title)}</b><span class="hx-state st-${hxEsc(t.status)}">${hxEsc(t.status_label)}</span></div>
      ${t.gate ? '<p class="hx-muted">前置事项 · 人工确认</p>' : ''}${gates.length ? `<p class="hx-muted">等待前置事项 ${gates.map(id => '#' + id).join('、')}</p>` : ''}
      ${upstream.length ? `<p class="hx-muted">等待上游任务：${upstream.map(item => `${item.kind === 'human' ? '人员任务' : 'Agent 任务'} #${hxEsc(item.id)}${item.status === 'cancelled' ? '（已取消）' : item.status === 'missing' ? '（找不到）' : ''}`).join('、')}</p>` : ''}
      <div class="hx-meta"><span>负责人 <b>${hxEsc(t.assignee_name)}</b></span><span>审核人 <b>${hxEsc(t.reviewer_name)}</b></span>${t.role ? `<span>${hxEsc(t.role)}</span>` : ''}${due}<span>${HX_SOURCE[t.source] || ''}${t.source_task ? ' · Agent 任务 #' + t.source_task : ''}</span>${t.rounds ? `<span>第 ${t.rounds} 轮提交</span>` : ''}</div>
      ${t.reason ? `<div class="hx-muted hx-reason">分配依据：${hxEsc(t.reason)}</div>` : ''}
      <details class="hx-crit"><summary>验收标准 ${t.criteria.length} 条${t.need_files ? ` · 至少 ${t.need_files} 个附件` : ''}${t.deliverable ? ' · ' + hxEsc(t.deliverable.slice(0, 40)) : ''}</summary><ol>${t.criteria.map(c => `<li>${hxEsc(c)}</li>`).join('')}</ol>${t.detail ? `<p class="hx-muted">${hxEsc(t.detail)}</p>` : ''}</details>
      ${s && t.status === 'submitted' ? `<div class="hx-meta">${hxTime(s.ts)} ${s.origin === 'agent' ? 'Agent 代办自动提交' : '提交'} · ${s.assets.length} 个附件 ${aiLine(s)}</div>` : ''}${s && t.status === 'rework' ? '<div class="hx-meta hx-bad">审核退回，请按详情中的审核意见修改后重新提交</div>' : ''}
      ${agentLine(t)}<div class="hx-actions">${actions}</div></article>`;
  }
  const d_active = () => S.data?.active !== false;
  function agent(t) {
    const dlg = modal('交给 Agent 执行 · #' + t.id + ' ' + t.title, `<form class="hx-form">
      <p class="hx-muted">由 ${hxEsc(t.assignee_name)} 的本地 Agent 按验收标准完成（PPT、Word、表格会用脚本生成文件；代码会实现并自测），完成后成果自动上传到资料库“成果/#${t.id}/Agent”。期间人工上传照常可用，两边互不影响；人工提交的成果优先，可以替换待审的 Agent 成果。</p>
      <label class="hx-lb">补充说明（可选）<textarea name="note" rows="3" maxlength="1500" placeholder="例如：PPT 12 页以内，沿用资料库里的品牌模板；Word 按公司公文格式"></textarea></label>
      <label class="hx-lb">成果目录（可选，代码任务可填项目目录，每行一个）<textarea name="owns" rows="2" placeholder="默认 deliver/h${t.id}/"></textarea></label>
      <label class="hx-check-line"><input type="checkbox" name="auto" checked> Agent 完成后自动提交并由独立审核 Agent 核验（人工上传仍可随时覆盖）</label>
      <div class="hx-actions"><button class="${HX_BTN}">交给 Agent</button></div><p class="hx-bad" data-err></p></form>`);
    const form = dlg.querySelector('form');
    form.onsubmit = async e => {
      e.preventDefault();
      await busy(form.querySelector('button'), async () => {
        try {
          const owns = form.elements.owns.value.split('\n').map(x => x.trim()).filter(Boolean);
          const auto = form.elements.auto.checked;
          const r = await io.post(`/api/human/tasks/${t.id}/agent`, {note: form.elements.note.value, auto_submit: auto, independent_review: auto, ...(owns.length ? {owns} : {})});
          dialog.close(); io.toast(`已交给 Agent（任务 #${r.agent_task}），人工上传仍可随时提交`, 'ok'); await loadHumans(true);
        } catch (x) { form.querySelector('[data-err]').textContent = x.message; }
      });
    };
  }
  function render() {
    const d = S.data; if (!d || !hxRoot) return;
    const open = d.tasks.filter(t => !HX_CLOSED.includes(t.status)).length;
    const chips = [['mine', `我的任务 ${d.counts.mine}`], ['review', `待我审核 ${d.counts.review}`], ['open', `进行中 ${open}`], ['all', `全部 ${d.tasks.length}`]];
    const chain = S.audit?.chain;
    hxRoot.innerHTML = `<div class="hx-head"><div class="hx-filters" role="group" aria-label="筛选人员任务">${chips.map(([k, v]) => `<button type="button" class="hx-chip ${S.filter === k ? 'on' : ''}" data-hx-filter="${k}" aria-pressed="${S.filter === k}">${v}</button>`).join('')}</div><span class="hx-grow"></span>
      ${d.admin ? `<button class="${HX_BTN}" data-hx="plan" ${d.active ? '' : 'disabled'} title="把一个目标交给 AI 拆成人员任务和 Agent 代办">分派人员任务</button>` : ''}<button class="${HX_GHOST}" data-hx="gates">前置事项</button><button class="${HX_GHOST}" data-hx="create" ${d.active ? '' : 'disabled'}>${d.admin ? '新建任务' : '发起协助请求'}</button></div>
      <p class="hx-muted hx-note">需要由人完成的工作在这里下发、执行和审核。提交前须逐条自检并满足附件要求；AI 预审只作参考，结论以审核人为准，审核人不能审核自己的成果。${d.active ? '' : '<b class="hx-bad">当前项目已暂停或结束，只能查看和完成审核。</b>'}</p>
      <div class="hx-list">${d.tasks.filter(visible).map(card).join('') || `<div class="hx-empty">${S.filter === 'mine' ? '暂时没有分配给你的人员任务' : S.filter === 'review' ? '没有等待你审核的成果' : '还没有人员任务'}</div>`}</div>
      <details class="hx-audit" ${S.auditOpen ? 'open' : ''}><summary>审计记录${chain ? ` · ${chain.count} 条 · 哈希链${chain.ok ? '校验通过' : `在第 ${chain.broken_at} 条异常`}` : ''}</summary>
        <p class="hx-muted">任务、提交、审核和文件操作逐条记录，每条串联上一条的哈希，用于发现记录被改动；这不是第三方签名。</p><div class="hx-audit-list">${(S.audit?.entries || []).slice(0, 80).map(auditRow).join('') || '<p class="hx-muted">展开后加载</p>'}</div></details>`;
  }
  async function loadHumans(force) {
    if (!hxRoot || !me().id) return;
    let r;
    try { r = await io.get('/api/human/tasks'); } catch (e) { if (force) hxRoot.innerHTML = `<p class="hx-bad">${hxEsc(e.message || '暂时无法读取人员任务')}</p>`; return; }
    io.badge('humans', r.counts.mine + r.counts.review);
    const sig = JSON.stringify(r); if (!force && sig === S.sig) return;
    S.sig = sig; S.data = r;
    if (force || (io.isOpen('humans') && !editing(hxRoot))) render();
  }
  async function loadAudit() { S.audit = await io.get('/api/human/audit?limit=200'); S.auditOpen = true; render(); }

  hxRoot?.addEventListener('click', async e => {
    const f = e.target.closest('[data-hx-filter]'); if (f) { S.filter = f.dataset.hxFilter; localStorage.setItem('tm_hx_filter', S.filter); render(); return; }
    if (e.target.closest('[data-hx-download]')) return onDownload(e);
    const b = e.target.closest('[data-hx]'); if (!b) return;
    const t = S.data.tasks.find(t => t.id === +b.dataset.id);
    try {
      if (b.dataset.hx === 'start') { await busy(b, () => io.post(`/api/human/tasks/${t.id}/start`, {})); io.toast('已开始', 'ok'); await loadHumans(true); }
      if (b.dataset.hx === 'submit') await submit(t);
      if (b.dataset.hx === 'adopt') await submit(t, true);
      if (b.dataset.hx === 'web-ai') { await busy(b, () => io.post(`/api/human/tasks/${t.id}/web-ai`, {})); io.toast('AI 正在网页里完成，稍后进入审核', 'ok'); await loadHumans(true); }   // 第 08 段
      if (b.dataset.hx === 'agent') agent(t);
      if (b.dataset.hx === 'agent-cancel') { if (!confirm('取消 Agent 代办？执行器会在下一次校验任务状态时停止，已上传的文件保留。')) return; await busy(b, () => io.post(`/api/human/tasks/${t.id}/agent`, {cancel: true})); io.toast('已取消 Agent 代办', 'ok'); await loadHumans(true); }
      if (b.dataset.hx === 'review') await review(t.id);
      if (b.dataset.hx === 'detail') await detail(t.id);
      if (b.dataset.hx === 'create') create();
      if (b.dataset.hx === 'gates') await busy(b, () => hxOpenGates(io, modal, {members: S.data.members, refresh: () => loadHumans(true)}));
      if (b.dataset.hx === 'plan') plan();
    } catch (err) { io.toast(err.message, 'bad'); }
  });
  hxRoot?.addEventListener('toggle', e => {
    if (!e.target.classList?.contains('hx-audit')) return;
    S.auditOpen = e.target.open;
    if (e.target.open && Date.now() - S.auditAt > 5000) { S.auditAt = Date.now(); loadAudit().catch(err => io.toast(err.message, 'bad')); }
  }, true);
  dialog.onclick = onDownload;
  hxPickInstall(dialog); hxPickInstall(libRoot);

  function plan() {
    const dlg = modal('分派人员任务', `<form class="hx-form"><p class="hx-muted">说清楚你要的成果，AI 会拆成人员任务并分派。AI 优先接手能做的工作，确实缺资料或需要本人参与时才安排人工任务。</p>
      <label class="hx-lb">目标与要求<textarea name="goal" rows="6" maxlength="4000" required placeholder="例如：把已有访谈记录整理成一份两页简报，注明数据出处，缺失的内容留待补充。"></textarea></label>
      <div class="hx-actions"><button class="${HX_BTN}">开始下发</button></div><p class="hx-bad" data-err></p></form>`);
    dlg.querySelector('form').onsubmit = async e => {
      e.preventDefault(); const p = dlg.querySelector('[data-err]');
      await busy(e.target.querySelector('button'), async () => {
        try {
          const r = await io.post('/api/human/plan', {goal: e.target.elements.goal.value});
          p.className = 'hx-muted'; p.textContent = '云端 AI 正在拆解与分配…';
          const j = await io.waitJob(r.job_id);
          if (j.state !== 'done') throw Error((j.result || {}).error || 'AI 下发失败');
          dialog.close(); io.toast(`已安排 ${j.result.tasks} 项工作`, 'ok'); S.filter = 'open'; await loadHumans(true);
        } catch (err) { p.className = 'hx-bad'; p.textContent = err.message; }
      });
    };
  }

  function create(prefill) {
    if (io.newTask) return io.newTask(prefill);
    return openNewTask({io, members: S.data.members, me: {id: S.data.me, role: S.data.admin ? 'admin' : 'member'}, admin: S.data.admin,
      research: true, prefill, done(r) { io.toast(r.task?.agent_task ? 'Agent 已自动接手，并会提交独立审核' : `已分配给 ${r.task?.assignee_name || '负责人'}`, 'ok'); S.filter = 'open'; loadHumans(true); }});
  }

  async function submit(t, adopt) {
    if (!S.lib) await loadLibrary(true).catch(() => {});
    let reworkBanner = '';
    if (t.status === 'rework') {
      try {
        const detail = await io.get(`/api/human/tasks/${t.id}`);
        const subs = detail?.submissions || [];
        const last = subs.find(s => (s.reviews || []).length) || subs[0];
        if (last) {
          const revs = last.reviews || [];
          const rev = revs.slice().reverse().find(r => r.decision === 'rework' || r.decision === 'reject') || revs[revs.length - 1] || null;
          const failed = (rev?.items || []).filter(i => i.pass === false);
          reworkBanner = `<section class="px-warn" aria-label="退回修改意见"><b>上次审核退回意见${rev?.reviewer_name ? `（${hxEsc(rev.reviewer_name)}${rev.ts ? ' · ' + hxTime(rev.ts) : ''}）` : ''}</b>
            ${rev?.comment ? `<p style="margin:4px 0">${hxEsc(rev.comment)}</p>` : ''}
            ${failed.length ? `<ul>${failed.map(i => `<li>${hxEsc(i.item || '')}${i.note ? '：' + hxEsc(i.note) : ''}</li>`).join('')}</ul>` : ''}
            ${last.note ? `<details style="margin-top:4px"><summary>查看上次提交说明（${hxTime(last.ts)}）</summary><p class="hx-text">${hxEsc(last.note)}</p></details>` : ''}</section>`;
        }
      } catch (_) {}
    }
    const draftScope = [S.data?.team_id || '', S.data?.project_id || (typeof PROJECT_ID !== 'undefined' ? PROJECT_ID : '') || 'default'].join(':');
    const draftKey = `ta_human_submit_draft:${draftScope}:${t.id}`;
    let draft = null;
    try { const raw = localStorage.getItem(draftKey); if (raw) draft = JSON.parse(raw); } catch (_) {}
    const initNote = (draft && typeof draft.note === 'string' && draft.note.length) ? draft.note : (adopt ? '采用 Agent 代办成果，已人工核对。' + (t.agent_note || '') : '');
    const agentRows = t.agent_asset_rows || [], agentIds = new Set(agentRows.map(a => a.id));
    const mine = (S.lib?.assets || []).filter(a => a.owner === me().id && ['shared', 'approved'].includes(a.state) && !agentIds.has(a.id)).slice(0, 30);
    const dlg = modal((adopt ? '采用 Agent 成果提交 · #' : '提交成果 · #') + t.id + ' ' + t.title, `<form class="hx-form">
      ${reworkBanner}
      ${draft?.note ? `<p class="hx-muted" data-draft-banner>已自动恢复上次未提交的草稿。<button type="button" class="hx-link" data-clear-draft>清空草稿</button></p>` : ''}
      ${agentPending(t) ? '<p class="hx-muted">当前待审的是 Agent 代办自动提交的成果；人工提交后将替换它进入审核，Agent 成果仍保留在资料库。</p>' : ''}
      <label class="hx-lb">成果说明（做了什么、结果在哪里、如何核对）<textarea name="note" rows="4" required minlength="10" maxlength="6000">${hxEsc(initNote)}</textarea></label>
      ${agentRows.length ? `<h3>Agent 代办成果</h3><div class="hx-pick hx-agent-pick">${agentRows.map(a => `<label><input type="checkbox" data-asset="${a.id}" ${adopt ? 'checked' : ''}> ${hxEsc(a.name)} <small class="hx-muted">v${a.version} · ${hxSize(a.size)}</small></label>`).join('')}<p class="hx-muted">请先下载核对 Agent 成果，再逐条自检；可与人工上传的文件一起提交。</p></div>` : ''}
      <h3>逐条自检</h3><div class="hx-checks">${t.criteria.map((c, i) => {
        const dc = draft?.checks?.[i];
        return `<div class="hx-check"><label><input type="checkbox" data-check="${i}" ${dc?.done ? 'checked' : ''}> ${hxEsc(c)}</label><input data-evidence="${i}" maxlength="500" value="${hxEsc(dc?.evidence || '')}" placeholder="核对依据，例如：见附件第 2 页 / 链接"></div>`;
      }).join('')}</div>
      <h3>附件${t.need_files ? `（至少 ${t.need_files} 个）` : '（可选）'}</h3>
      <div class="hx-lb">上传新文件${hxFilePick('files', '未选择文件，可拖放到这里')}</div>
      ${mine.length ? `<details class="hx-pick"><summary>从资料库选择我上传的文件</summary>${mine.map(a => `<label><input type="checkbox" data-asset="${a.id}"> ${hxEsc(a.name)} <small class="hx-muted">v${a.version} · ${hxSize(a.size)}</small></label>`).join('')}</details>` : ''}
      <p class="hx-muted">文字说明与自检项会自动保存在本机草稿；新上传文件先作为私有草稿，送审成功后进入审核记录和资料库。</p>
      <p class="hx-muted" data-file-status role="status"></p>
      <div class="hx-actions"><button type="submit" class="${HX_BTN}">提交审核</button></div><p class="hx-bad" data-err role="alert"></p></form>`);
    const form = dlg.querySelector('form');
    const saveDraft = () => {
      try {
        const d = {
          note: form.elements.note.value,
          checks: t.criteria.map((_, i) => ({
            done: !!form.querySelector(`[data-check="${i}"]`)?.checked,
            evidence: form.querySelector(`[data-evidence="${i}"]`)?.value || '',
          })),
        };
        if (d.note.trim() || d.checks.some(c => c.done || c.evidence.trim())) localStorage.setItem(draftKey, JSON.stringify(d));
        else localStorage.removeItem(draftKey);
      } catch (_) {}
    };
    form.addEventListener('input', saveDraft);
    form.addEventListener('change', saveDraft);
    form.querySelector('[data-clear-draft]')?.addEventListener('click', () => {
      try { localStorage.removeItem(draftKey); } catch (_) {}
      form.elements.note.value = '';
      form.querySelectorAll('[data-check]').forEach(el => { el.checked = false; });
      form.querySelectorAll('[data-evidence]').forEach(el => { el.value = ''; });
      form.querySelector('[data-draft-banner]')?.remove();
    });
    const button = form.querySelector('[type=submit]'), status = form.querySelector('[data-file-status]');
    const uploaded = new Map(), requestId = workspaceRequestId(), path = `/api/human/tasks/${t.id}/submit`;
    form.onsubmit = async e => {
      e.preventDefault(); const err = form.querySelector('[data-err]'); err.textContent = '';
      if (button.disabled) return;
      const note = form.elements.note.value.trim();
      const checks = t.criteria.map((_, i) => ({done: form.querySelector(`[data-check="${i}"]`).checked, evidence: form.querySelector(`[data-evidence="${i}"]`).value}));
      const files = [...form.elements.files.files];
      const ids = new Set([...form.querySelectorAll('[data-asset]:checked')].map(x => +x.dataset.asset));
      const count = ids.size + files.length;
      if ([...note].length < 10) { err.textContent = '成果说明至少 10 个字'; form.elements.note.focus(); return; }
      const unchecked = checks.findIndex(c => !c.done);
      if (unchecked >= 0) { err.textContent = '请逐条确认全部验收标准'; form.querySelector(`[data-check="${unchecked}"]`).focus(); return; }
      if (count < t.need_files || count > 30) {
        err.textContent = count > 30 ? '一次送审最多 30 个附件' : `请选择至少 ${t.need_files} 个附件，当前 ${count} 个`;
        form.elements.files.focus();
        return;
      }
      const tooLarge = files.find(file => file.size > 50 * 1048576);
      if (tooLarge) { err.textContent = `${tooLarge.name} 超过单个文件 50 MB 的上限`; return; }
      let submitting = false;
      await busy(button, async () => {
        try {
          for (const file of files) {
            if (!uploaded.has(file)) {
              status.textContent = `正在上传「${file.name}」到提交草稿…`;
              const [asset] = await io.upload([file], {draft_task: t.id});
              uploaded.set(file, asset.id);
            }
            ids.add(uploaded.get(file));
          }
          if (ids.size < t.need_files) throw Error(`去重后有 ${ids.size} 个附件，请补足 ${t.need_files} 个`);
          submitting = true;
          status.textContent = '正在确认送审结果…';
          await io.post(path, {note, checks, assets: [...ids], request_id: requestId});
          try { localStorage.removeItem(draftKey); } catch (_) {}
        } catch (x) {
          const saved = files.filter(file => uploaded.has(file));
          const next = !submitting ? '请检查附件后重试。' : x.status >= 400 && x.status < 500 ?
            '送审未通过，请处理下方提示后重试。' : '送审结果尚未确认，请重试确认。';
          status.textContent = (saved.length ? `已上传 ${saved.length} 个草稿文件，重试会复用这些文件。 ` : '') + next;
          err.innerHTML = hxEsc(x.message).replace(/；/g, '<br>');
          return;
        }
        S.lib = null;
        if (form.isConnected) dialog.close();
        io.toast('已提交，等待审核', 'ok');
        loadHumans(true).catch(() => {});
      });
    };
  }

  function submissionBlock(s) {
    const ai = s.ai || {}, aiItems = ai.state === 'done' ? ai.items : [];
    return `<section class="hx-sub"><div class="hx-line"><b>${hxEsc(s.member_name)}${s.origin === 'agent' ? ' 的 Agent 代办' : ''} · ${hxTime(s.ts)} 提交</b><span class="hx-state st-${s.state === 'pending' ? 'submitted' : hxEsc(s.state)}">${HX_SUB_STATE[s.state] || hxEsc(s.state)}</span></div>
      <p class="hx-text">${hxEsc(s.note)}</p>
      <div class="hx-files">${(s.asset_rows || []).map(fileChip).join('') || '<span class="hx-muted">无附件</span>'}</div>
      <div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>验收标准</th><th>负责人自检</th><th>AI 预审（参考）</th></tr></thead><tbody>${s.checks.map((c, i) => `<tr><td>${hxEsc(c.item)}</td><td>${c.done ? '已确认' : '未确认'}${c.evidence ? `<div class="hx-muted">${hxEsc(c.evidence)}</div>` : ''}</td><td>${aiItems[i] ? `<span class="hx-v ${aiItems[i].verdict}">${HX_VERDICT[aiItems[i].verdict]}</span><div class="hx-muted">${hxEsc(aiItems[i].reason)}</div>` : '—'}</td></tr>`).join('')}</tbody></table></div>
      ${ai.state === 'done' ? `<p class="hx-muted">AI 预审结论：${ai.suggest === 'approve' ? '建议通过' : '建议退回或重点核对'}。${hxEsc(ai.summary || '')}${ai.risks?.length ? '<br>风险：' + ai.risks.map(hxEsc).join('；') : ''}</p>` : ai.state === 'running' ? '<p class="hx-muted">AI 预审进行中，可稍后刷新查看。</p>' : ai.state === 'failed' ? `<p class="hx-muted">AI 预审失败：${hxEsc(ai.error || '')}</p>` : '<p class="hx-muted">未进行 AI 预审。</p>'}
      ${(s.reviews || []).map(r => `<div class="hx-review"><b>${hxEsc(r.reviewer_name)} · ${HX_DECISION[r.decision]}</b> <span class="hx-muted">${hxTime(r.ts)}</span>${r.comment ? `<p>${hxEsc(r.comment)}</p>` : ''}${r.items.filter(i => !i.pass).length ? `<div class="hx-muted">未达标：${r.items.filter(i => !i.pass).map(i => hxEsc(i.item) + (i.note ? '（' + hxEsc(i.note) + '）' : '')).join('；')}</div>` : ''}</div>`).join('')}</section>`;
  }

  async function detail(id, data, fromTodo = false) {
    const r = data || await io.get('/api/human/tasks/' + id);
    const t = r.task, closed = HX_CLOSED.includes(t.status);
    const nextHint = {
      todo: '完成任务并提交成果（也可交给网页 AI 起草）',
      doing: '完成后提交成果等待审核',
      rework: '根据退回意见修改后重新提交',
      submitted: `等待 ${t.reviewer_name || '审核人'} 审核`,
      done: '已通过审核',
      cancelled: '已取消',
    }[t.status] || '';
    const canSubmit = t.assignee === me().id && ['todo', 'doing', 'rework'].includes(t.status);
    const canWebAi = (t.assignee === me().id || S.data?.admin) && ['todo', 'rework'].includes(t.status);
    const dlg = modal('#' + t.id + ' ' + t.title, `<div class="hx-meta"><span class="hx-state st-${hxEsc(t.status)}">${hxEsc(t.status_label)}</span><span>负责人 <b>${hxEsc(t.assignee_name)}</b></span><span>审核人 <b>${hxEsc(t.reviewer_name)}</b></span>${nextHint ? `<span>下一步：<b>${hxEsc(nextHint)}</b></span>` : ''}<span>${HX_SOURCE[t.source] || ''}</span><span>创建 ${hxTime(t.created)}</span>${t.due_ts ? `<span>截止 ${hxTime(t.due_ts)}</span>` : ''}</div>
      ${t.detail ? `<p class="hx-text">${hxEsc(t.detail)}</p>` : ''}${t.deliverable ? `<p class="hx-muted">交付物：${hxEsc(t.deliverable)}</p>` : ''}${t.reason ? `<p class="hx-muted">分配依据：${hxEsc(t.reason)}</p>` : ''}
      ${canSubmit || canWebAi ? `<div class="hx-actions">${canSubmit ? `<button type="button" class="${HX_BTN}" data-todo-submit>提交成果</button>` : ''}${canWebAi ? `<button type="button" class="${HX_GHOST}" data-detail-webai>AI 在网页里完成</button>` : ''}</div>` : ''}
      <h3>验收标准</h3><ol class="hx-ol">${t.criteria.map(c => `<li>${hxEsc(c)}</li>`).join('')}</ol>
      ${S.data?.admin && !closed ? `<details class="hx-admin"><summary>调整负责人与审核人</summary><form class="hx-form hx-row" data-edit><label class="hx-lb">负责人<select name="assignee">${memberOptions(t.assignee)}</select></label><label class="hx-lb">审核人<select name="reviewer">${memberOptions(t.reviewer)}</select></label><div class="hx-actions"><button class="${HX_GHOST}">保存</button><button class="${HX_GHOST}" type="button" data-cancel>取消任务</button></div></form></details>` : ''}
      <h3>提交与审核记录</h3>${r.submissions.map(submissionBlock).join('') || '<p class="hx-muted">尚未提交</p>'}
      <h3>审计记录</h3><div class="hx-audit-list">${r.audit.map(auditRow).join('')}</div>`, true);
    dlg.querySelector('[data-todo-submit]')?.addEventListener('click', async () => { await submit(t); });   // 第 10 段：不用先点开始
    dlg.querySelector('[data-detail-webai]')?.addEventListener('click', e => {
      const go = () => busy(e.currentTarget, async () => {
        try {
          await io.post('/api/human/tasks/' + id + '/web-ai', {});
          dialog.close();
          io.toast('已交给网页 AI 执行，完成后会进入审核', 'ok');
          await loadHumans(true);
        } catch (error) { io.toast(error.message || '暂时无法启动网页 AI', 'bad'); }
      });
      if (typeof window.aiGate === 'function') window.aiGate(go); else go();
    });
    dlg.querySelector('[data-todo-start]')?.addEventListener('click', e => busy(e.currentTarget, async () => {
      try {
        await io.post('/api/human/tasks/' + id + '/start', {});
        dialog.close();
        io.toast('已开始执行', 'ok');
        await loadHumans(true);
      } catch (error) { io.toast(error.message, 'bad'); }
    }));
    dlg.querySelector('[data-edit]')?.addEventListener('submit', async e => { e.preventDefault(); try { await io.post('/api/human/tasks/' + id, {assignee: +e.target.assignee.value, reviewer: +e.target.reviewer.value}); io.toast('已调整', 'ok'); await loadHumans(true); await detail(id); } catch (x) { io.toast(x.message, 'bad'); } });
    dlg.querySelector('[data-cancel]')?.addEventListener('click', async () => { if (!confirm('确定取消这个人员任务？')) return; try { await io.post('/api/human/tasks/' + id, {status: 'cancelled'}); dialog.close(); await loadHumans(true); } catch (x) { io.toast(x.message, 'bad'); } });
  }

  async function review(id) {
    const r = await io.get('/api/human/tasks/' + id);
    const t = r.task, s = r.submissions[0];
    if (!s || s.state !== 'pending' || !t.can_review) throw Error('该成果已处理或你已没有审核权限');
    const ai = s.ai?.state === 'done' ? s.ai.items : [];
    const dlg = modal('审核成果 · #' + t.id + ' ' + t.title, `${submissionBlock(s)}
      <form class="hx-form"><h3>逐条审核</h3><p class="hx-muted">请自行核对附件与说明后逐条判断，AI 预审结果不会自动勾选。</p>
      <div class="hx-checks">${t.criteria.map((c, i) => `<div class="hx-check"><label><input type="checkbox" data-pass="${i}"> 达标：${hxEsc(c)}${ai[i] ? ` <small class="hx-v ${ai[i].verdict}">AI：${HX_VERDICT[ai[i].verdict]}</small>` : ''}</label><input data-note="${i}" maxlength="300" placeholder="说明（未达标时写明问题）"></div>`).join('')}</div>
      <label class="hx-lb">审核意见（退回或驳回时必填）<textarea name="comment" rows="3" maxlength="2000"></textarea></label>
      <label class="hx-inline"><input type="checkbox" name="share_team"> 通过后把附件共享到全团队资料库</label>
      <div class="hx-actions">${s.ai?.state && s.ai.state !== 'running' && S.data?.ai_ready ? `<button class="${HX_GHOST}" type="button" data-recheck>重新 AI 预审</button>` : ''}<span class="hx-grow"></span><button class="${HX_GHOST}" type="button" data-decision="reject">驳回</button><button class="${HX_GHOST}" type="button" data-decision="rework">退回修改</button><button class="${HX_BTN}" type="button" data-decision="approve">通过</button></div><p class="hx-bad" data-err></p></form>`, true);
    const form = dlg.querySelector('form');
    form.querySelectorAll('[data-decision]').forEach(b => b.onclick = () => busy(b, async () => {
      const items = t.criteria.map((_, i) => ({pass: form.querySelector(`[data-pass="${i}"]`).checked, note: form.querySelector(`[data-note="${i}"]`).value}));
      try {
        await io.post(`/api/human/submissions/${s.id}/review`, {decision: b.dataset.decision, items, comment: form.elements.comment.value, share_team: form.elements.share_team.checked});
        dialog.close(); io.toast('审核结论已记录', 'ok'); S.lib = null; await loadHumans(true);
      } catch (x) { form.querySelector('[data-err]').textContent = x.message; }
    }));
    form.querySelector('[data-recheck]')?.addEventListener('click', e => busy(e.currentTarget, async () => {
      try { const j = await io.post(`/api/human/submissions/${s.id}/precheck`, {}); await io.waitJob(j.job_id); await review(id); } catch (x) { io.toast(x.message, 'bad'); }
    }));
  }

  /* ---------- 资料库 ---------- */
  async function loadLibrary(quiet) {
    if (!libRoot || !me().id) return;
    const q = new URLSearchParams({q: S.libQuery, folder: S.libFolder, history: S.libHistory ? '1' : '0'});
    const [r, inbox] = await Promise.all([io.get('/api/assets?' + q), io.get('/api/assets/inbox').catch(() => null)]);
    S.lib = r; S.inbox = inbox; io.badge('library', inbox?.unread || 0);
    if (!quiet && !editing(libRoot)) renderLibrary();
  }
  function libRow(a) {
    const manage = a.owner === S.lib.me || S.lib.admin, receipts = a.receipts || [];
    const ops = [`<button class="${HX_GHOST}" data-hx-download="${a.id}" data-name="${hxEsc(a.name)}">下载</button>`,
      a.previewable ? `<button class="${HX_GHOST}" data-lib="preview" data-id="${a.id}">预览</button>` : '',
      ...(manage && a.state !== 'superseded' ? [a.state !== 'pending' ? `<button class="${HX_GHOST}" data-lib="version" data-id="${a.id}">新版本</button>` : '',
        ['shared', 'approved'].includes(a.state) ? `<button class="${HX_GHOST}" data-lib="send" data-id="${a.id}">分发</button>` : '',
        `<button class="${HX_GHOST}" data-lib="edit" data-id="${a.id}">设置</button>`,
        !a.task_id || S.lib.admin ? `<button class="${HX_GHOST}" data-lib="delete" data-id="${a.id}">删除</button>` : ''] : [])].join('');
    return `<tr><td><b class="hx-name">${hxEsc(a.name)}</b>${a.folder ? `<div class="hx-muted">${hxEsc(a.folder)}</div>` : ''}${a.tags ? `<div class="hx-muted">#${hxEsc(a.tags)}</div>` : ''}${a.note ? `<div class="hx-muted">${hxEsc(a.note)}</div>` : ''}</td>
      <td>${a.scope === 'team' ? '全团队' : '本项目'}</td><td>v${a.version}</td><td>${hxSize(a.size)}</td><td>${hxEsc(a.owner_name)}<div class="hx-muted">${hxTime(a.created)}</div></td>
      <td><span class="hx-state as-${hxEsc(a.state)}">${HX_ASSET_STATE[a.state] || hxEsc(a.state)}</span>${receipts.length ? `<div class="hx-muted">已签收 ${receipts.filter(x => x.read).length}/${receipts.length}</div>` : ''}<div class="hx-muted">下载 ${a.downloads}</div></td>
      <td><div class="hx-ops">${ops}</div></td></tr>`;
  }
  function renderLibrary() {
    const r = S.lib, inbox = S.inbox; if (!r || !libRoot) return;
    libRoot.innerHTML = `<form class="hx-upload" data-upload>${hxFilePick('files', '未选择文件，可拖放到这里')}<select name="scope" aria-label="共享范围"><option value="project">本项目可见</option><option value="team">全团队共享</option></select><input name="folder" list="hx-folders" placeholder="目录（可选）" maxlength="80"><datalist id="hx-folders">${r.folders.map(f => `<option value="${hxEsc(f)}">`).join('')}</datalist><input name="tags" placeholder="标签" maxlength="200"><input name="note" placeholder="说明" maxlength="500"><button class="${HX_BTN}">上传</button></form>
      <p class="hx-muted">单个文件不超过 ${r.max_file_mb} MB；相同内容只保存一份。已用 ${hxSize(r.used || 0)} / ${r.quota_mb} MB。审核中的成果附件锁定为证据，通过后才能分发。</p>
      ${inbox?.items?.length ? `<section class="hx-inbox"><h3>分发给我的 ${inbox.unread ? `<span class="hx-bd">${inbox.unread} 未读</span>` : ''}</h3>${inbox.items.slice(0, 12).map(i => `<div class="hx-in ${i.read ? '' : 'unread'}"><b>${hxEsc(i.name)}</b><span class="hx-muted">${hxEsc(i.sender_name || '')} · ${hxTime(i.sent)}${i.note ? ' · ' + hxEsc(i.note) : ''}</span><span class="hx-grow"></span><button class="${HX_GHOST}" data-hx-download="${i.asset_id}" data-name="${hxEsc(i.name)}">下载</button>${i.read ? '<span class="hx-muted">已签收</span>' : `<button class="${HX_GHOST}" data-lib="ack" data-id="${i.asset_id}">确认签收</button>`}</div>`).join('')}</section>` : ''}
      <div class="hx-bar"><input data-q type="search" placeholder="搜索文件名、标签、说明" value="${hxEsc(S.libQuery)}" aria-label="搜索资料"><select data-folder aria-label="目录"><option value="">全部目录</option>${r.folders.map(f => `<option ${f === S.libFolder ? 'selected' : ''}>${hxEsc(f)}</option>`).join('')}</select><label class="hx-inline"><input type="checkbox" data-history ${S.libHistory ? 'checked' : ''}> 显示历史版本</label></div>
      <div class="hx-scroll"><table class="hx-tbl hx-lib"><thead><tr><th>文件</th><th>范围</th><th>版本</th><th>大小</th><th>上传</th><th>状态</th><th>操作</th></tr></thead><tbody>${r.assets.map(libRow).join('') || ((S.libQuery || S.libFolder) ? `<tr><td colspan="7" class="hx-muted">没有符合条件的文件。<button type="button" class="hx-link" data-lib-clear>清空搜索与筛选</button></td></tr>` : '<tr><td colspan="7" class="hx-muted">还没有文件</td></tr>')}</tbody></table></div>
      <input type="file" data-version-file hidden>`;
  }
  libRoot?.addEventListener('submit', async e => {
    if (!e.target.matches('[data-upload]')) return; e.preventDefault(); const f = e.target.elements;
    if (!f.files.files.length) return io.toast('请先选择要上传的文件', 'bad');
    await busy(e.target.querySelector('button'), async () => {
      try { const a = await io.upload(f.files.files, {scope: f.scope.value, folder: f.folder.value, tags: f.tags.value, note: f.note.value}); io.toast(`已上传 ${a.length} 个文件`, 'ok'); await loadLibrary(); }
      catch (x) { io.toast(x.message, 'bad'); }
    });
  });
  let searchTimer = 0;
  libRoot?.addEventListener('input', e => {
    if (!e.target.matches('[data-q]')) return; clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => { S.libQuery = e.target.value; await loadLibrary(true); const pos = e.target.selectionStart; renderLibrary(); const q = libRoot.querySelector('[data-q]'); q.focus(); q.setSelectionRange(pos, pos); }, 300);
  });
  libRoot?.addEventListener('click', async e => {
    if (e.target.closest('[data-lib-clear]')) {
      S.libQuery = ''; S.libFolder = '';
      await loadLibrary();
      return;
    }
  });
  libRoot?.addEventListener('change', async e => {
    try {
      if (e.target.matches('[data-folder]')) { S.libFolder = e.target.value; await loadLibrary(); }
      if (e.target.matches('[data-history]')) { S.libHistory = e.target.checked; await loadLibrary(); }
      if (e.target.matches('[data-version-file]') && e.target.files.length) { await io.upload(e.target.files, {replace: e.target.dataset.id}); io.toast('已上传新版本', 'ok'); await loadLibrary(); }
    } catch (x) { io.toast(x.message, 'bad'); }
  });
  libRoot?.addEventListener('click', async e => {
    if (e.target.closest('[data-hx-download]')) return onDownload(e);
    const b = e.target.closest('[data-lib]'); if (!b) return;
    const id = +b.dataset.id, a = S.lib.assets.find(a => a.id === id);
    try {
      if (b.dataset.lib === 'ack') { await io.post(`/api/assets/${id}/ack`, {}); await loadLibrary(); }
      if (b.dataset.lib === 'version') { const input = libRoot.querySelector('[data-version-file]'); input.dataset.id = id; input.value = ''; input.click(); }
      if (b.dataset.lib === 'delete') { if (!confirm(`删除 ${a.name}？删除记录会保留在审计中。`)) return; await io.post(`/api/assets/${id}/delete`, {}); io.toast('已删除', 'ok'); await loadLibrary(); }
      if (b.dataset.lib === 'preview') await preview(a);
      if (b.dataset.lib === 'edit') editAsset(a);
      if (b.dataset.lib === 'send') await send(a);
    } catch (x) { io.toast(x.message, 'bad'); }
  });
  async function preview(a) {
    if (a.mime.startsWith('image/')) {
      const url = await io.image(a.id);
      modal(a.name, `<img class="hx-preview" src="${hxEsc(url)}" alt="${hxEsc(a.name)}">`, true);
      if (url.startsWith('blob:')) dialog.addEventListener('close', () => URL.revokeObjectURL(url), {once: true});
    } else {
      const r = await io.get(`/api/assets/${a.id}/text`);
      modal(a.name, `<pre class="hx-pre" tabindex="0">${hxEsc(r.text)}</pre>${r.truncated ? '<p class="hx-muted">仅显示前 60 KB，完整内容请下载。</p>' : ''}`, true);
    }
  }
  function editAsset(a) {
    const dlg = modal('文件设置 · ' + a.name, `<form class="hx-form"><label class="hx-lb">共享范围<select name="scope"><option value="project" ${a.scope === 'project' ? 'selected' : ''}>本项目可见</option><option value="team" ${a.scope === 'team' ? 'selected' : ''}>全团队共享</option></select></label><label class="hx-lb">目录<input name="folder" value="${hxEsc(a.folder)}" maxlength="80"></label><label class="hx-lb">标签<input name="tags" value="${hxEsc(a.tags)}" maxlength="200"></label><label class="hx-lb">说明<input name="note" value="${hxEsc(a.note)}" maxlength="500"></label><div class="hx-actions"><button class="${HX_BTN}">保存</button></div><p class="hx-bad" data-err></p></form>`);
    dlg.querySelector('form').onsubmit = async e => { e.preventDefault(); try { await io.post('/api/assets/' + a.id, Object.fromEntries(new FormData(e.target))); dialog.close(); await loadLibrary(); } catch (x) { dlg.querySelector('[data-err]').textContent = x.message; } };
  }
  async function send(a) {
    if (!S.data) await loadHumans(true);
    const others = (S.data?.members || []).filter(m => m.id !== S.data.me), got = Object.fromEntries((a.receipts || []).map(r => [r.member, r.read]));
    const dlg = modal('分发 · ' + a.name, `<form class="hx-form"><p class="hx-muted">接收人会在资料库“分发给我的”看到这份文件，下载或确认后记为已签收。</p><div class="hx-pick">${others.map(m => `<label><input type="checkbox" name="m" value="${m.id}"> ${hxEsc(m.name)} ${m.name in got ? `<small class="hx-muted">${got[m.name] ? '已签收' : '未签收'}</small>` : ''}</label>`).join('')}</div><label class="hx-inline"><input type="checkbox" name="all"> 发给全体成员</label><label class="hx-lb">附言<input name="note" maxlength="300"></label><div class="hx-actions"><button class="${HX_BTN}">分发</button></div><p class="hx-bad" data-err></p></form>`);
    dlg.querySelector('form').onsubmit = async e => {
      e.preventDefault(); const f = e.target;
      try { const r = await io.post(`/api/assets/${a.id}/distribute`, {members: [...f.querySelectorAll('[name=m]:checked')].map(x => +x.value), all: f.elements.all.checked, note: f.elements.note.value}); dialog.close(); io.toast(`已分发给 ${r.sent} 人`, 'ok'); await loadLibrary(); }
      catch (x) { dlg.querySelector('[data-err]').textContent = x.message; }
    };
  }

  /* 后台刷新：只更新计数；分页打开且没有对话框、没有正在输入时同步内容 */
  async function tick() {
    if (!S.alive || dialog.open || document.hidden) return;
    await loadHumans().catch(() => {});
    if (io.isOpen('library')) await loadLibrary(editing(libRoot)).catch(() => {});
    else io.get('/api/assets/inbox').then(r => io.badge('library', r.unread)).catch(() => {});
  }
  async function openTodo(kind, id) {
    if (kind === 'human_review') return review(id);
    const r = await io.get('/api/human/tasks/' + id);
    if (r.task.assignee !== me().id || !canSubmit(r.task)) throw Error('该人员任务已处理或你已没有处理权限');
    if (kind === 'agent_result' || (kind === 'human_task' && r.task.status !== 'todo')) return submit(r.task, kind === 'agent_result');
    return detail(id, r, kind === 'human_task');
  }
  return {loadHumans, loadLibrary, renderHumans: render, renderLibrary, openTodo, create, gates: () => hxOpenGates(io, modal, {members: S.data?.members || [], refresh: () => loadHumans(true)}), detail: id => detail(id), filter(k) { S.filter = k; render(); }, tick, stop() { S.alive = false; }, roots: [hxRoot, libRoot]};
}
;
/* 网页端接入人员协同与资料库：共用渲染在 human-views.js，这里提供带令牌的请求、文件传输和工具箱分页状态。
   文件上传/下载通过带令牌的 fetch，不把令牌放进链接。 */
const hubHeaders = () => ({Authorization: 'Bearer ' + TOKEN, 'X-Project-ID': PROJECT_ID});
async function hubFile(id, inline) {
  const r = await fetch('/api/assets/' + id + '/file' + (inline ? '?inline=1' : ''), {headers: hubHeaders()});
  if (!r.ok) { let j = null; try { j = await r.json(); } catch (e) { /* 非 JSON */ } throw Error(j?.error || '下载失败 (' + r.status + ')'); }
  return r.blob();
}
const hubAssetIO = {
  async upload(files, fields) {
    const big = [...files].find(f => f.size > 50 * 1048576); if (big) throw Error(`${big.name} 超过单个文件 50 MB 的上限`);
    const fd = new FormData(); for (const f of files) fd.append('file', f);
    for (const [k, v] of Object.entries(fields || {})) if (v !== undefined && v !== null) fd.append(k, v);
    const r = await fetch('/api/assets', {method: 'POST', headers: hubHeaders(), body: fd});
    let j = null; try { j = await r.json(); } catch (e) { /* 非 JSON */ }
    if (!j?.ok) throw Error(j?.error || '上传失败 (' + r.status + ')');
    return j.assets;
  },
  async download(a) { const url = URL.createObjectURL(await hubFile(a.id)); const el = document.createElement('a'); el.href = url; el.download = a.name; el.click(); setTimeout(() => URL.revokeObjectURL(url), 2000); },
  async image(id) { return URL.createObjectURL(await hubFile(id, true)); }
};
const humanViews = installHumanViews($('humanBody'), $('libraryBody'), {
  ...hubAssetIO,
  async get(path) { const r = await api(path); if (!r.ok) throw Error(r.error || '读取失败'); return r; },
  async post(path, body) { const r = await api(path, body); if (!r.ok) throw Object.assign(Error(r.error || '操作失败'), {status:r._status}); return r; },
  waitJob: id => waitJob(id),
  newTask: pre => openHubNewTask(pre),
  toast: (msg, kind) => toast(msg, kind || ''),
  me: () => ME,
  isOpen: id => !!$('manage-' + id)?.open,
  badge(id, n) {
    const b = document.querySelector(`[data-place="${id}"]`); if (!b) return;
    let s = b.querySelector('.hx-bd'); if (!n) { s?.remove(); return; }
    if (!s) { s = document.createElement('span'); s.className = 'hx-bd'; b.appendChild(s); } s.textContent = n;
  }});
document.addEventListener('toggle', e => {
  if (!e.target.open) return;
  if (e.target.id === 'manage-humans') humanViews.loadHumans(true).catch(() => {});
  if (e.target.id === 'manage-library') humanViews.loadLibrary().catch(err => toast(err.message, 'bad'));
}, true);
setInterval(() => { if (TOKEN && ME && !document.hidden) humanViews.tick(); }, 15000);
let _humanBooted = false;
function humanBoot() {
  if (_humanBooted || !TOKEN || !ME) return;
  _humanBooted = true;
  humanViews.loadHumans(true).catch(() => {});
  if ($('manage-library')?.open) humanViews.loadLibrary().catch(() => {});
}
document.addEventListener('teamagent:ready', humanBoot);
if (TOKEN && ME) humanBoot();
;
/* 任务编排：网页与本地 Studio 共用。Agent 任务与人员任务放在同一张依赖图里，按批次展示可并行、按前提约定先行、串行等待与进行中；
   标出关键路径和串行链，管理前提约定（提出、确认、拒绝、撤回、修订）。
   io.get(path) / io.post(path, body) 使用 hub 接口路径，失败抛出 Error；io.toast(msg, kind)；io.isOpen()；io.changed?.()。动态文本一律经过 oxEsc()。 */
const oxEsc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const OX_MODE = {parallel: '可并行', contract: '按约定先行', serial: '串行等待', running: '进行中', done: '已完成'};
const OX_STATE = {proposed: '待确认', agreed: '已生效', fulfilled: '已兑现', rejected: '已拒绝', withdrawn: '已撤回'};
const oxMin = m => m == null ? '—' : m >= 90 ? (m / 60).toFixed(1) + ' 小时' : Math.round(m) + ' 分钟';
const oxTime = ts => ts ? new Date(ts * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false}) : '';

function installOrchViews(root, io) {
  const S = {data: null, me: null, admin: false, sig: '', alive: true};
  let dialog = document.querySelector('dialog.ox-dialog');
  if (!dialog) { dialog = document.createElement('dialog'); dialog.className = 'hx-dialog ox-dialog'; document.body.appendChild(dialog); dialog.addEventListener('close', () => { dialog.innerHTML = ''; }); }
  const node = k => S.data?.nodes.find(n => n.key === k);
  const label = k => { const n = node(k); return n ? (n.kind === 'agent' ? '#' + n.id + ' ' : '人员·') + n.title : k; };
  const chip = n => `<button type="button" data-task-detail="${n.kind}:${n.id}" class="ox-chip m-${oxEsc(n.mode)}${n.critical || n.on_path ? ' crit' : ''}" title="${oxEsc(OX_MODE[n.mode] || n.mode)} · ${oxEsc(n.assignee_name)} · 约 ${oxMin(n.dur)}${n.slack != null ? ' · 富余 ' + oxMin(n.slack) : ''}${n.blocked_by.length ? ' · 等待 ' + n.blocked_by.map(label).join('、') : ''}${n.unlocked_by.length ? ' · 按约定先行 ' + n.unlocked_by.map(label).join('、') : ''}">
    <i class="ox-k">${n.kind === 'agent' ? 'AI' : '人'}</i><b>${n.kind === 'agent' ? '#' + n.id : ''} ${oxEsc(n.title.slice(0, 26))}</b><small>${oxEsc(n.assignee_name)} · ${oxEsc(n.recommended_strategy === 'single_executor' && n.mode === 'parallel' ? '单执行者' : OX_MODE[n.mode] || n.mode)}${n.critical || n.on_path ? ' · 关键' : ''}</small>${n.dispatch_rationale ? `<small>${oxEsc(n.dispatch_rationale)}</small>` : ''}</button>`;
  function canDecide(c) { const up = node(c.upstream); return S.admin || (up && up.assignee === S.me); }
  function contractRow(c) {
    const live = ['proposed', 'agreed'].includes(c.state);
    const acts = [
      live && c.state === 'proposed' && canDecide(c) ? `<button class="btn button primary" data-ox="agree" data-id="${c.id}">确认</button>` : '',
      live && canDecide(c) ? `<button class="btn button ghost" data-ox="reject" data-id="${c.id}">拒绝</button>` : '',
      live && (S.admin || c.created_by === S.me) ? `<button class="btn button ghost" data-ox="withdraw" data-id="${c.id}">撤回</button>` : '',
      live ? `<button class="btn button ghost" data-ox="amend" data-id="${c.id}">修订</button>` : ''].join('');
    return `<article class="ox-contract st-${oxEsc(c.state)}"><div class="ox-line"><b>${oxEsc(c.title)}</b><span class="ox-state st-${oxEsc(c.state)}">${oxEsc(c.state_label)}${c.by_default ? ' · 默认生效' : ''}</span></div>
      <div class="ox-meta"><span>上游 ${oxEsc(label(c.upstream))}</span><span>v${c.version}</span><span>${oxEsc(c.creator)}提出</span>${c.state === 'proposed' && c.default_ts && !c.effective ? `<span>${oxTime(c.default_ts)} 起默认生效</span>` : ''}${c.consumers?.length ? `<span>下游 ${c.consumers.map(label).map(oxEsc).join('、')}</span>` : ''}</div>
      <p class="ox-body">${oxEsc(c.body)}</p>${c.assumptions?.length ? `<ul class="ox-assume">${c.assumptions.map(a => `<li>${oxEsc(a)}</li>`).join('')}</ul>` : ''}${c.note ? `<p class="ox-meta">备注：${oxEsc(c.note)}</p>` : ''}
      ${acts ? `<div class="ox-actions">${acts}</div>` : ''}</article>`;
  }
  function render() {
    const d = S.data; if (!d || !root) return;
    const c = d.counts, live = d.contracts.filter(x => ['proposed', 'agreed'].includes(x.state)), old = d.contracts.filter(x => !['proposed', 'agreed'].includes(x.state));
    const waves = d.waves.map(w => `<section class="ox-wave"><h4>第 ${w.wave} 批 <small>${w.keys.length} 项</small></h4><div class="ox-chips">${w.keys.map(node).filter(Boolean).map(chip).join('')}</div></section>`).join('');
    root.innerHTML = `<div class="ox-head"><div class="ox-stats">
        <span class="m-parallel"><b>${d.parallel_eligible_count ?? c.parallel}</b>符合并行条件</span><span class="m-contract"><b>${c.contract}</b>按约定先行</span><span class="m-serial"><b>${c.serial}</b>串行等待</span><span class="m-running"><b>${c.running}</b>进行中</span>
        <span class="ox-path"><b>${oxMin(d.makespan)}</b>关键路径${d.gain > 0 ? `<small>全串行需 ${oxMin(d.makespan_serial)}，约定已省 ${oxMin(d.gain)}</small>` : ''}</span></div>
        <span class="ox-grow"></span><button class="btn button ghost" data-ox="new">写前提约定</button></div>
      <p class="ox-note">批次按依赖排列。默认按单执行者分派，同批内满足并行条件的任务可同时分派。按约定先行的任务须在上游完成后复核。</p>
      ${d.suggestions.length ? `<section class="ox-sugs"><h3>编排建议</h3>${d.suggestions.map((s, i) => `<div class="ox-sug lv-${oxEsc(s.level)}"><span>${oxEsc(s.text)}</span>${s.kind === 'contract' ? `<button class="btn button ghost" data-ox="suggest" data-i="${i}">为上游写约定</button>` : s.kind === 'confirm' && s.contract ? `<button class="btn button ghost" data-ox="focus" data-id="${s.contract}">查看</button>` : ''}</div>`).join('')}</section>` : ''}
      <section class="ox-waves"><h3>执行批次</h3>${waves || '<p class="ox-note">没有未完成的任务。</p>'}</section>
      ${d.chains.length ? `<section><h3>串行链</h3>${d.chains.map(ch => `<div class="ox-chain"><span>${ch.keys.map(label).map(oxEsc).join(' → ')}</span><small>${ch.length} 项 · 约 ${oxMin(ch.minutes)} · 交接 ${ch.handoffs} 次 · ${ch.members.map(oxEsc).join('、')}</small></div>`).join('')}</section>` : ''}
      <section class="ox-contracts"><h3>前提约定 <small>${live.length} 份生效或待确认</small></h3>${live.map(contractRow).join('') || '<p class="ox-note">还没有前提约定。为被依赖的任务写下接口、文件、字段或数据格式，下游即可先行开工。</p>'}
      ${old.length ? `<details><summary>已兑现、拒绝或撤回的约定 ${old.length}</summary>${old.slice(0, 40).map(contractRow).join('')}</details>` : ''}</section>`;
  }
  function editor(preset) {
    const ups = (S.data?.nodes || []).filter(n => n.mode !== 'done');
    const sel = preset?.upstream || (preset?.target ? (preset.target.kind === 'agent' ? 'a' : 'h') + preset.target.id : '');
    dialog.innerHTML = `<div class="hx-dh"><h2>${preset?.id ? '修订前提约定' : '写前提约定'}</h2><button class="btn button ghost" type="button" data-close>关闭</button></div>
      <form class="hx-form"><p class="hx-muted">写下下游可以直接依赖的内容：接口路径与字段、文件与函数签名、数据格式、默认方案。上游负责人本人或管理员提出的约定立即生效；其他人提出的需要上游负责人确认，到默认生效时间无人拒绝即自动生效。</p>
      <label class="hx-lb">上游任务<select name="up" required>${ups.map(n => `<option value="${n.key}" ${n.key === sel ? 'selected' : ''}>${oxEsc(label(n.key))} · ${oxEsc(n.assignee_name)}</option>`).join('')}</select></label>
      <label class="hx-lb">标题（可选）<input name="title" maxlength="120" value="${oxEsc(preset?.title || '')}"></label>
      <label class="hx-lb">约定内容<textarea name="body" rows="5" required minlength="10" maxlength="4000" placeholder="例如：GET /api/items 返回 [{id:int,name:str}]；下游先用 mock/items.json">${oxEsc(preset?.body || '')}</textarea></label>
      <label class="hx-lb">假设（每行一条，可选）<textarea name="assume" rows="3">${oxEsc((preset?.assumptions || []).join('\n'))}</textarea></label>
      <label class="hx-lb">无人确认时多久后默认生效（小时，0 表示必须确认）<input name="hours" type="number" min="0" max="72" step="0.5" placeholder="Agent 任务 0.5，人员任务 4"></label>
      <div class="hx-actions"><button class="btn button primary">${preset?.id ? '发布新版本' : '发布约定'}</button></div><p class="hx-bad" data-err></p></form>`;
    dialog.querySelector('[data-close]').onclick = () => dialog.close();
    const form = dialog.querySelector('form');
    form.onsubmit = async e => {
      e.preventDefault(); const f = form.elements, k = f.up.value;
      try {
        const r = await io.post('/api/contracts', {kind: k[0] === 'a' ? 'agent' : 'human', task_id: +k.slice(1), title: f.title.value, body: f.body.value,
          assumptions: f.assume.value.split('\n').map(x => x.trim()).filter(Boolean), ...(f.hours.value !== '' ? {default_hours: +f.hours.value} : {})});
        dialog.close(); io.toast(r.contract.effective ? '约定已生效，下游可按约定先行开工' : '约定已提出，等待上游负责人确认', 'ok'); await load(true); io.changed?.();
      } catch (x) { form.querySelector('[data-err]').textContent = x.message; }
    };
    if (!dialog.open) dialog.showModal();
  }
  root?.addEventListener('click', async e => {
    const b = e.target.closest('[data-ox]'); if (!b) return;
    const id = +b.dataset.id, c = S.data?.contracts.find(x => x.id === id);
    try {
      if (b.dataset.ox === 'new') return editor();
      if (b.dataset.ox === 'suggest') return editor(S.data.suggestions[+b.dataset.i]);
      if (b.dataset.ox === 'amend') return editor(c);
      if (b.dataset.ox === 'focus') return root.querySelector(`[data-ox="agree"][data-id="${id}"]`)?.closest('.ox-contract')?.scrollIntoView({block: 'center'});
      let note = '';
      if (b.dataset.ox === 'reject') { note = prompt('拒绝原因（会告诉提出人，便于修订）') || ''; if (!note.trim()) return; }
      if (b.dataset.ox === 'withdraw' && !confirm('撤回这份约定？已按约定开工的任务继续执行。')) return;
      b.disabled = true;
      await io.post(`/api/contracts/${id}/${b.dataset.ox}`, {note});
      io.toast({agree: '已确认，下游可按约定先行', reject: '已拒绝', withdraw: '已撤回'}[b.dataset.ox], 'ok'); await load(true); io.changed?.();
    } catch (x) { io.toast(x.message, 'bad'); b.disabled = false; }
  });
  let pendingLoad;
  async function fetchOrchestration(force) {
    if (!root) return;
    let r;
    try { r = await io.get('/api/orchestration'); } catch (e) { if (force) root.innerHTML = `<p class="hx-bad">${oxEsc(e.message || '暂时无法读取任务编排')}</p>`; return; }
    S.me = r.me; S.admin = r.admin;
    const sig = JSON.stringify([r.orchestration.nodes, r.orchestration.contracts, r.orchestration.suggestions]);
    S.data = r.orchestration;
    if (force || sig !== S.sig) { S.sig = sig; if (!root.contains(document.activeElement)) render(); }
  }
  function load(force) {
    if (!pendingLoad) pendingLoad = fetchOrchestration(force).finally(() => { pendingLoad = null; });
    return pendingLoad;
  }
  async function open(id) {
    await load(true);
    const button = root.querySelector(`[data-ox="agree"][data-id="${id}"]`);
    if (!button) throw Error('该约定已处理或你已没有确认权限');
    button.closest('.ox-contract').scrollIntoView({block: 'center'});
    button.focus({preventScroll: true});
  }
  return {roots: [root], open, load, tick() { if (S.alive && io.isOpen()) load(false); }, stop() { S.alive = false; }, edit: editor};
}
;
/* 网页端接入任务编排：共用渲染在 orchestration-views.js，这里提供带令牌的请求和工具箱分页状态。 */
const orchViews = installOrchViews(document.getElementById('orchBody'), {
  async get(path) {
    if (path === '/api/orchestration' && window.TeamAgentWorkspace) return window.TeamAgentWorkspace.orchestration(api);
    const r = await api(path); if (!r.ok) throw Error(r.error || '读取失败'); return r;
  },
  async post(path, body) { const r = await api(path, body); if (!r.ok) throw Error(r.error || '操作失败'); return r; },
  toast: (msg, kind) => toast(msg, kind || ''),
  isOpen: () => !!document.getElementById('manage-orch')?.open,
  changed: () => refresh().catch(() => {})});
document.addEventListener('toggle', e => {
  if (e.target.open && e.target.id === 'manage-orch') orchViews.load(true).catch(() => {});
}, true);
setInterval(() => { if (TOKEN && ME && !document.hidden) orchViews.tick(); }, 15000);
;
/* 科研 · 论文项目：网页与本地 Studio 共用的渲染与交互。
   AI 优先：章节默认“AI 起草 · 人核改”，写作任务进入原有任务清单，由负责人的本地 Agent 起草并推送；尚无人工版本时初稿直接成为正文，
   人改过之后 AI 的新稿作为建议。负责人也可以改为人写 · AI 辅助或人工撰写。
   编辑须持有租约锁（打开编辑器时获取、每 45 秒续约、关闭时释放），保存校验版本号，冲突时显示对方版本供合并。
   io.get(path) / io.post(path, body)：hub 接口路径，失败抛出 Error（err.data 为响应体）；io.waitJob(id)；io.toast(msg, kind)；
   io.me() 返回 {id, role}；io.isOpen('papers')；io.badge(id, n)；io.saveText(name, text) 可选，缺省时导出到资料库并 io.download(asset)。
   动态文本一律经过 hxEsc()（human_views.js）。 */
const PX_MODE = {ai: 'AI 起草 · 人核改', assist: '人写 · AI 辅助', human: '人工撰写'};
const PX_MODE_HINT = {ai: '默认方式。负责人的本地 Agent 依据写作要点、实验结果和已核实文献起草，初稿直接进入正文；负责人核改，审核人终审。',
  assist: '作者撰写，AI 润色语言、按批注修订和给出审读意见；AI 的改写作为建议逐条采纳。',
  human: '作者独立撰写，AI 不生成或改写正文，只给审读意见。适合致谢、作者贡献声明等必须本人写的内容。'};
const PX_STATUS = {todo: '待开始', writing: '撰写中', review: '待审核', rework: '退回修改', done: '已定稿'};
const PX_SUG = {draft: 'AI 起草', polish: 'AI 润色', review: 'AI 审读', revise: 'AI 按批注修订', edit: '成员修改建议', agent: 'Agent 草稿'};
const PX_SUG_STATE = {running: '生成中', ready: '待处理', accepted: '已采纳', dismissed: '已忽略', failed: '失败'};
const PX_ORIGIN = {human: '人工', ai: 'AI 起草/采纳', agent: 'Agent 起草/采纳', restore: '恢复历史版本'};
const PX_WTYPE = {code: '代码', data: '数据准备', experiment: '实验', analysis: '数据分析', figure: '图表', search: '文献检索', human: '人工工作'};
const PX_SRC = {manual: '手动', crossref: 'Crossref', arxiv: 'arXiv', agent: 'Agent 检索'};
const pxDur = s => { if (s == null) return '—'; const a = Math.abs(s), t = a >= 86400 ? (a / 86400).toFixed(1) + ' 天' : Math.round(a / 3600) + ' 小时'; return s < 0 ? '超出 ' + t : '富余 ' + t; };
const PX_KINDS = {paper: '期刊/会议论文', proposal: '开题报告/基金申请', review: '文献综述', report: '研究报告', thesis: '学位论文'};
const PX_REVIEW_KIND = {logic: '逻辑', evidence: '证据', citation: '引用', consistency: '一致性', clarity: '表达', structure: '结构',
  terminology: '术语', contradiction: '矛盾', claim: '断言缺依据', duplicate: '重复', research_question: '研究问题与假设', data: '数据核验',
  reproducibility: '复现检查', other: '其他'};
Object.assign(typeof HX_AUDIT === 'object' ? HX_AUDIT : {}, {'paper.create': '新建论文', 'paper.edit': '论文设置', 'paper.section': '新增章节', 'paper.section.edit': '章节设置',
  'paper.section.delete': '删除章节', 'paper.unlock': '解除编辑锁', 'paper.save': '保存正文', 'paper.submit': '提交审核', 'paper.review': '章节审核',
  'paper.reopen': '重新打开', 'paper.ai': '请求 AI', 'paper.ai.done': 'AI 完成', 'paper.suggest': '提交建议', 'paper.accept': '采纳建议',
  'paper.refs': '添加文献', 'paper.refs.delete': '删除文献', 'paper.plan': 'AI 规划', 'paper.rebalance': 'AI 调度', 'paper.proposal.apply': '确认提案',
  'paper.proposal.discard': '放弃提案', 'paper.check': '统稿审读'});

/* 按行对比，返回 [{t:'='|'-'|'+', s}]。用于建议与正文、历史版本的差异显示。 */
function pxDiff(a, b) {
  const A = String(a || '').split('\n'), B = String(b || '').split('\n');
  if (A.length * B.length > 400000) return [...A.map(s => ({t: '-', s})), ...B.map(s => ({t: '+', s}))];
  const n = A.length, m = B.length, L = Array.from({length: n + 1}, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = []; let i = 0, j = 0;
  while (i < n && j < m) { if (A[i] === B[j]) { out.push({t: '=', s: A[i]}); i++; j++; } else if (L[i + 1][j] >= L[i][j + 1]) out.push({t: '-', s: A[i++]}); else out.push({t: '+', s: B[j++]}); }
  while (i < n) out.push({t: '-', s: A[i++]}); while (j < m) out.push({t: '+', s: B[j++]});
  return out;
}
const pxDiffHtml = (a, b) => `<div class="px-diff">${pxDiff(a, b).map(x => `<div class="d${x.t === '=' ? 'e' : x.t === '-' ? 'd' : 'a'}">${x.t === '=' ? ' ' : x.t} ${hxEsc(x.s) || '&nbsp;'}</div>`).join('')}</div>`;
const pxWords = s => (String(s || '').match(/[一-鿿]/g) || []).length + (String(s || '').match(/[A-Za-z0-9]+(?:['\-][A-Za-z0-9]+)*/g) || []).length;
const pxLocal = ts => { if (!ts) return ''; const d = new Date(ts * 1000), p = n => String(n).padStart(2, '0'); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };
const pxTs = v => v ? new Date(v).getTime() / 1000 : null;

function installPaperViews(root, io) {
  const S = {workOpen: !!localStorage.getItem('tm_px_work'), list: null, pid: +localStorage.getItem('tm_px_paper') || 0, data: null, sig: '', alive: true, ed: null};
  let dialog = document.querySelector('dialog.px-dialog');
  if (!dialog) { dialog = document.createElement('dialog'); dialog.className = 'hx-dialog px-dialog wide'; document.body.appendChild(dialog); }
  dialog.addEventListener('close', () => { closeEditor(); dialog.innerHTML = ''; });
  const me = () => io.me() || {};
  const editing = () => root?.contains(document.activeElement) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
  async function busy(btn, fn) { if (btn) btn.disabled = true; try { return await fn(); } finally { if (btn) btn.disabled = false; } }
  function modal(title, body, wide = true) {
    closeEditor();
    dialog.oncancel = null;
    dialog.onclick = null;
    dialog.classList.remove('px-manuscript');
    dialog.classList.toggle('wide', !!wide);
    dialog.innerHTML = `<div class="hx-dh"><h2>${hxEsc(title)}</h2><button class="${HX_GHOST}" type="button" data-px-close>关闭</button></div>${body}`;
    dialog.querySelector('[data-px-close]').onclick = () => dialog.close();
    if (!dialog.open) dialog.showModal();
    return dialog;
  }
  const memberOpts = (sel, blank) => `${blank ? `<option value="">${hxEsc(blank)}</option>` : ''}${(S.data?.members || []).map(m => `<option value="${m.id}" ${m.id === sel ? 'selected' : ''}>${hxEsc(m.name)}${m.load ? ` · 在写 ${m.load.sections} 章` : ''}${m.skills ? ' · ' + hxEsc(m.skills.slice(0, 20)) : ''}</option>`).join('')}`;
  const modeOpts = (sel, pol) => Object.entries(PX_MODE).map(([k, v]) => `<option value="${k}" ${k === sel ? 'selected' : ''} ${pol && ((k === 'ai' && !pol.draft) || (k === 'assist' && !pol.polish && !pol.review)) ? 'disabled' : ''}>${v}</option>`).join('');
  const modeChip = m => `<span class="px-mode m-${hxEsc(m)}">${hxEsc(PX_MODE[m] || m)}</span>`;
  const state = s => `<span class="hx-state px-st-${hxEsc(s)}">${hxEsc(PX_STATUS[s] || s)}</span>`;
  const jobPanel = attr => `<section class="px-job" ${attr} hidden aria-label="AI 作业进度"><div class="hx-line"><b data-job-stage role="status"></b><span class="hx-muted" data-job-elapsed></span></div><div data-job-counters></div><div data-job-timeline></div></section>`;
  const jobFormat = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 1});
  const jobNumber = n => Number.isFinite(n) ? jobFormat.format(n) : '—';

  async function watchPaperJob(id, box) {
    if (!box || !id) return null;
    box.hidden = false;
    box.dataset.jobId = String(id);
    const current = () => S.alive && box.isConnected && box.dataset.jobId === String(id);
    const stage = box.querySelector('[data-job-stage]');
    stage.textContent = '等待作业状态…';
    let failures = 0;
    while (current()) {
      try {
        const r = await io.get(`/api/jobs/${id}/stream`);
        if (!current()) return null;
        failures = 0;
        const running = r.job.state === 'running';
        const failed = r.job.state === 'failed' || r.job.result?.state === 'failed';
        const calls = r.model_calls || [], active = calls.at(-1);
        const phase = active?.state === 'running' ? {waiting: '等待模型响应', reasoning: '模型推理中', output: '正在生成'}[active.phase] : '';
        const title = running ? [r.stage || '正在排队', phase].filter(Boolean).join(' · ') : failed ? 'AI 作业失败' : 'AI 作业完成';
        if (stage.textContent !== title) stage.textContent = title;
        box.dataset.runState = running ? 'running' : failed ? 'failed' : 'done';
        box.querySelector('[data-job-elapsed]').textContent = `耗时 ${jobNumber(Math.max(0, (r.job.finished_at || r.now) - r.job.created_at))} 秒`;
        const usage = (key) => {
          const known = calls.filter(c => Number.isFinite(c[key]));
          if (!known.length) return running ? '等待回传' : '未回传';
          return jobNumber(known.reduce((n, c) => n + c[key], 0)) + (known.length < calls.length ? '（部分）' : '');
        };
        const rate = active?.state === 'running' && r.now - r.updated <= 4
          ? Number.isFinite(active.tokens_per_second) ? [jobNumber(active.tokens_per_second) + ' Token/s', '实时生成速度']
            : Number.isFinite(active.chars_per_second) ? [jobNumber(active.chars_per_second) + ' 字符/秒', '流式速度'] : null
          : Number.isFinite(active?.average_tokens_per_second) ? [jobNumber(active.average_tokens_per_second) + ' Token/s', '最近一次请求平均'] : null;
        const stats = [['输入 Token', usage('input_tokens')], ['输出 Token', usage('output_tokens')], ['推理 Token', usage('reasoning_tokens')]];
        if (running && active?.state === 'running' && !Number.isFinite(active.output_tokens)) stats.push(['当前生成字符', jobNumber((active.output_chars || 0) + (active.reasoning_chars || 0))]);
        if (rate) stats.push([rate[1], rate[0]]);
        const counters = box.querySelector('[data-job-counters]');
        const values = `${active?.model ? `<p class="hx-muted">模型 ${hxEsc(active.model)}</p>` : ''}<dl class="px-job-metrics">${stats.map(([k,v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`;
        if (counters.innerHTML !== values) counters.innerHTML = values;
        const byStage = new Map(calls.map(c => [c.label, c]));
        const items = (r.stages || []).map((s, i, all) => {
          const c = byStage.get(s.stage);
          const figures = c && [Number.isFinite(c.elapsed) ? jobNumber(c.elapsed) + ' 秒' : '',
            Number.isFinite(c.output_tokens) ? '输出 ' + jobNumber(c.output_tokens) + ' Token' : '',
            Number.isFinite(c.reasoning_tokens) ? '推理 ' + jobNumber(c.reasoning_tokens) + ' Token' : '', c.state === 'failed' ? '调用失败' : ''].filter(Boolean);
          return `<li${running && i === all.length - 1 ? ' aria-current="step"' : ''}>${hxEsc(s.stage)}${figures?.length ? `<small class="hx-muted">${figures.join(' · ')}</small>` : ''}</li>`;
        });
        const timeline = box.querySelector('[data-job-timeline]');
        const steps = `${items.length ? `<details><summary>执行步骤（${items.length}）</summary><ol>${items.join('')}</ol></details>` : ''}${failed && r.job.result?.error ? `<p class="hx-bad">${hxEsc(r.job.result.error)}</p>` : ''}`;
        if (timeline._steps !== steps) {
          const expanded = timeline.querySelector('details')?.open;
          timeline.innerHTML = steps; timeline._steps = steps;
          if (expanded && timeline.querySelector('details')) timeline.querySelector('details').open = true;
        }
        if (!running) return r.job;
      } catch (err) {
        if (!current()) return null;
        stage.textContent = '进度连接中断，正在重试';
        if (++failures >= 6) { stage.textContent = '暂时无法读取进度，请重新打开查看'; return null; }
      }
      await new Promise(resolve => setTimeout(resolve, 1100));
    }
    return null;
  }

  /* ---------- 列表与总览 ---------- */
  async function load(force) {
    if (!root || !me().id) return;
    io.changed?.();
    let list, data = null, work = null;
    try {
      list = await io.get('/api/papers');
      io.badge('papers', list.counts.mine + list.counts.review);
      if (!list.papers.some(p => p.id === S.pid)) S.pid = list.papers[0]?.id || 0;
      const pid = S.pid;
      if (pid) [data, work] = await Promise.all([io.get('/api/papers/' + pid), io.get(`/api/papers/${pid}/work`)]);
      if (pid !== S.pid) return;
    } catch (e) { if (force) root.innerHTML = `<p class="hx-bad">${hxEsc(e.message || '暂时无法读取论文')}</p>`; return; }
    const sig = JSON.stringify([list, data, work]); if (!force && sig === S.sig) return;
    S.sig = sig; S.list = list; S.data = data; S.work = work;
    if (force || (io.isOpen('papers') && !editing())) render();
  }
  function render() {
    const L = S.list; if (!L || !root) return;
    const d = S.data, p = d?.paper;
    const sel = L.papers.length ? `<label class="px-pick"><span class="hx-muted">论文</span><select data-px-paper aria-label="选择论文">${L.papers.map(x => `<option value="${x.id}" ${x.id === S.pid ? 'selected' : ''}>${hxEsc(x.title)}${x.status === 'archived' ? '（已归档）' : ''} · ${x.stats.done}/${x.stats.sections} 章定稿</option>`).join('')}</select></label>` : '';
    const head = `<div class="hx-head">${sel}<span class="hx-grow"></span>
      ${p?.proposal ? `<button class="${HX_BTN}" data-px="show-proposal">查看待确认提案</button>` : ''}
      ${d?.can_manage && !p?.proposal ? `<button class="${HX_BTN}" data-px="plan" ${d.active ? '' : 'disabled'}>${p?.plan_state === 'running' ? '查看规划进度' : '规划论文与实验'}</button>` : ''}
      ${p ? `<button class="${HX_GHOST}" data-px="manuscript" ${d.sections.length ? '' : 'disabled'}>打开文档</button>
        <button class="${HX_GHOST}" data-px="download" title="选择 Markdown、LaTeX、BibTeX 或初稿包">下载稿件</button>
        <details class="compact-menu px-menu"><summary>更多</summary><div class="menu-items">
          <details><summary>论文与协作</summary>
            <button class="${HX_GHOST}" data-px="new" ${L.active ? '' : 'disabled'}>新建论文</button>
            ${d.can_manage ? `<button class="${HX_GHOST}" data-px="settings">论文设置与 AI 权限</button><button class="${HX_GHOST}" data-px="rebalance" ${d.active ? '' : 'disabled'}>检查调度卡点</button>` : ''}
            <button class="${HX_GHOST}" data-px="gates">人工前置事项</button></details>
          <details><summary>质量与投稿</summary>
            <button class="${HX_GHOST}" data-px="check" ${p.ai_policy.review && d.ai_ready && p.review?.state !== 'running' ? '' : 'disabled'}>AI 统稿审读</button>
            <button class="${HX_GHOST}" data-px="statement">AI 使用声明</button><button class="${HX_GHOST}" data-px="simreport">全文查重报告</button>
            ${d.can_manage ? `<button class="${HX_GHOST}" data-px="presubmit">投稿前检查</button>` : ''}</details>
          <details><summary>正式交付</summary>
            <button class="${HX_GHOST}" data-px="package" title="交付材料、冻结快照、复跑进度与复现包">科研交付</button></details>
        </div></details>` : `<button class="${HX_BTN}" data-px="new" ${L.active ? '' : 'disabled'}>新建论文</button>`}</div>`;
    const note = L.active ? '' : '<p class="hx-bad hx-note">当前项目已暂停或结束，只能查看。</p>';
    if (!p) { root.innerHTML = head + note + `<div class="hx-empty">还没有论文。点“新建论文”套用章节模板，再交给 AI 规划章节、实验与分工。</div>`; return; }
    const st = d.stats, pol = p.ai_policy;
    const secs = d.sections || [];
    const withTarget = secs.filter(x => Number(x.target_words) > 0);
    const targetedWords = withTarget.reduce((acc, x) => acc + Number(x.words || 0), 0);
    const untargetedCount = secs.length - withTarget.length;
    const wordsBadge = st.target
      ? (untargetedCount > 0
        ? `<span><b>${st.words}</b> 字<span class="hx-muted">（已设目标 ${withTarget.length} 章：${targetedWords} / ${st.target}）</span></span>`
        : `<span><b>${st.words}</b> / ${st.target} 字</span>`)
      : `<span><b>${st.words}</b> 字</span>`;
    const bar = `<div class="px-overview"><div><b>${hxEsc(p.title)}</b><span class="hx-muted">${hxEsc(p.kind_label)}${p.venue ? ' · ' + hxEsc(p.venue) : ''}${p.deadline_ts ? ' · 截止 ' + hxTime(p.deadline_ts) : ''}</span></div>
      <div class="px-stats"><span><b>${st.done}</b>/${st.sections} 章定稿</span><span><b>${st.review}</b> 章待审</span>${wordsBadge}
      <span>${Object.entries(st.modes).filter(([, n]) => n).map(([k, n]) => `${PX_MODE[k]} ${n}`).join(' · ') || '尚无章节'}</span>
      <span class="hx-muted">AI 权限：${[pol.draft && '起草', pol.polish && '润色', pol.review && '审读'].filter(Boolean).join('、') || '全部关闭'}</span></div>
      <div class="meter px-meter"><i data-pct="${st.pct}"></i></div></div>`;
    const paperKey = String(p.id);
    const menuSelector = '.px-menu, .px-menu .menu-items > details';
    const expanded = root.dataset.pxRenderedPaper === paperKey
      ? [...root.querySelectorAll(menuSelector)].map(menu => menu.open) : [];
    root.innerHTML = head + note + bar + proposalView(d) + sectionsView(d) + workView(d, S.work) + checkView(p) + refsView(d, S.work);
    root.dataset.pxRenderedPaper = paperKey;
    root.querySelectorAll(menuSelector).forEach((menu, index) => { if (expanded[index]) menu.open = true; });
    /* 本地 Studio 的内容安全策略禁止内联 style 属性, 进度宽度通过 CSSOM 设置 */
    root.querySelectorAll('[data-pct]').forEach(e => { e.style.width = Math.max(0, Math.min(100, +e.dataset.pct || 0)) + '%'; });
    const check = root.querySelector('[data-paper-check]');
    if (check && p.review.job_id) watchPaperJob(p.review.job_id, check).then(j => {
      if (j?.state === 'done' && p.review?.state === 'running' && check.isConnected) load(true);
    });
  }
  function sectionsView(d) {
    const rows = d.sections.map((s, i) => {
      const flags = [s.lock ? `<span class="px-flag lock">${s.lock.mine ? '我正在编辑' : hxEsc(s.lock.name) + ' 编辑中'}</span>` : '',
        s.work_total ? `<span class="px-flag ${s.work_done < s.work_total ? 'lock' : ''}" title="支撑本章的代码、实验与人工工作">工作 ${s.work_done}/${s.work_total}</span>` : '',
        s.unverified_refs?.length ? `<span class="px-flag warn">待核实文献 ${s.unverified_refs.length}</span>` : '',
        s.suggestions ? `<span class="px-flag">建议 ${s.suggestions}</span>` : '', s.comments ? `<span class="px-flag">批注 ${s.comments}</span>` : '',
        s.placeholders ? `<span class="px-flag warn">待补 ${s.placeholders}</span>` : '', s.missing_refs.length ? `<span class="px-flag warn">缺文献 ${s.missing_refs.length}</span>` : '',
        s.overdue ? '<span class="px-flag bad">已逾期</span>' : '', s.stalled ? '<span class="px-flag warn">停滞</span>' : ''].join('');
      const mine = s.owner === d.me;
      const writing = S.work?.items.find(x => x.category === 'writing' && !x.missing && x.sections.includes(s.id));
      const block = writing?.block ? writing : null;
      const drafting = writing && !writing.done && !s.words && s.mode === 'ai';
      const draftStatus = drafting ? writing.cloud_state === 'running' ? '云端 AI 起草中'
        : writing.cloud_state === 'failed' ? '云端失败 · 待接手' : writing.status === 'doing' ? 'Agent 起草中'
        : writing.status === 'blocked' ? '起草受阻' : '等待起草' : '';
      const checklist = block ? `<details class="px-block"><summary>板块清单 · ${1 + block.block_steps.length} 项</summary><ol>${block.block_steps.map(x => `<li>${hxEsc(x.title)}<div class="hx-muted">${hxEsc(x.accept)}</div></li>`).join('')}<li>章节正文与依据</li></ol><code>${hxEsc(block.prefix)}</code></details>` : '';
      return `<tr class="${mine ? 'mine' : ''}"><td class="hx-muted">${i + 1}</td><td><button class="hx-link px-title" data-px="open" data-id="${s.id}" title="${s.can_edit && !drafting && ['todo', 'writing', 'rework'].includes(s.status) ? '打开并编辑本章' : '打开查看本章'}">${hxEsc(s.title)}</button><span class="px-access ${s.can_edit && !drafting && ['todo', 'writing', 'rework'].includes(s.status) ? 'edit' : ''}">${s.can_edit && !drafting && ['todo', 'writing', 'rework'].includes(s.status) ? '可编辑' : '查看'}</span>${s.core ? '<span class="px-core" title="核心科研内容，负责人与审核人重点核对">核心</span>' : ''}
        ${s.brief ? `<div class="hx-muted px-brief">${hxEsc(s.brief.slice(0, 90))}</div>` : ''}<div class="px-flags">${flags}</div>${checklist}</td>
        <td>${modeChip(s.mode)}</td><td>${hxEsc(s.owner_name)}<div class="hx-muted">审 ${hxEsc(s.reviewer_name)}</div></td><td>${draftStatus ? `<span class="hx-state">${draftStatus}</span>` : writing?.done && s.words && s.mode === 'ai' && s.status === 'writing' ? '<span class="hx-state">待核改</span>' : state(s.status)}</td>
        <td class="px-num">${s.words}${s.target_words ? `<span class="hx-muted"> / ${s.target_words}</span>` : ''}</td><td class="hx-muted">${s.schedule_issue
          ? `<span class="hx-bad">${hxEsc(s.schedule_issue)}</span>` : s.planned_start ? hxTime(s.planned_start) + ' 至 ' + hxTime(s.planned_end) : s.due_ts ? hxTime(s.due_ts) : '—'}</td>
        <td><div class="hx-ops">${block?.done ? `<button class="${HX_GHOST}" data-px="block-package" data-id="${block.id}">下载板块成品</button>` : ''}${s.can_review ? `<button class="${HX_BTN}" data-px="review" data-id="${s.id}">审核</button>` : ''}</div></td></tr>`;
    }).join('');
    return `<div class="hx-scroll"><table class="hx-tbl px-sections"><thead><tr><th>#</th><th>章节</th><th>写作方式</th><th>负责人</th><th>状态</th><th>字数</th><th>截止</th><th>审核与成品</th></tr></thead>
      <tbody>${rows || `<tr><td colspan="8" class="hx-muted">还没有章节。${d.can_manage ? '可以手动添加，或点“AI 规划分工”。' : '等待论文发起人安排章节。'}</td></tr>`}</tbody></table></div>
      ${d.can_manage && d.active ? `<form class="px-add" data-px-form="add"><input name="title" placeholder="新增章节标题" maxlength="200" required aria-label="新增章节标题"><select name="mode" aria-label="写作方式">${modeOpts(d.paper.ai_policy.draft ? 'ai' : 'assist', d.paper.ai_policy)}</select>
        <select name="owner" aria-label="负责人">${memberOpts(null, '按技能与负担自动分配')}</select><button class="${HX_GHOST}">添加章节</button></form>` : ''}`;
  }
  function workView(d, W) {
    if (!W) return '';
    const sc = W.schedule, secTitle = Object.fromEntries(d.sections.map(s => [s.id, s.title])), linkTitle = Object.fromEntries(W.items.map(l => ['L' + l.id, l.title.replace(/^\[论文[^\]]*\] /, '')]));
    const depText = l => l.link_deps.map(k => k[0] === 'S' ? '章节「' + (secTitle[+k.slice(1)] || k) + '」' : linkTitle[k] || k).join('、');
    const row = l => `<tr class="${l.critical && !l.done ? 'px-crit' : ''}"><td><b>${hxEsc(l.title.replace(/^\[论文[^\]]*\] /, ''))}</b>${l.critical && !l.done ? '<span class="px-flag bad">关键路径</span>' : ''}
        <div class="hx-muted">${hxEsc(l.type_label)}${l.executor === 'human' && l.reason ? ' · ' + hxEsc(l.reason) : ''}${l.link_deps.length ? ' · 依赖 ' + hxEsc(depText(l)) : ''}${l.gate_wait?.length ? ' · 等待前置事项 ' + l.gate_wait.map(id => '#' + id).join('、') : ''}</div>
        ${l.outputs?.length ? `<div class="px-flags">${l.outputs.slice(0, 6).map(o => `<button class="hx-link px-out" data-px="out" data-path="${hxEsc(o)}">${hxEsc(o.slice(l.prefix.length))}</button>`).join('')}${l.outputs.length > 6 ? `<span class="hx-muted">等 ${l.outputs.length} 个</span>` : ''}</div>` : ''}</td>
      <td><span class="px-exec ${l.executor}">${l.executor === 'agent' ? 'Agent 执行' : '人完成'}</span><div class="hx-muted">${hxEsc(l.assignee_name || '')}</div></td>
      <td><span class="hx-state">${hxEsc(l.status_label)}</span>${l.executor === 'agent' && !l.done ? `<div class="hx-muted">${l.progress}%</div>` : ''}${l.note && !l.done ? `<div class="hx-muted px-brief">${hxEsc(l.note.slice(0, 60))}</div>` : ''}</td>
      <td class="hx-muted">${l.schedule_issue ? `<span class="hx-bad">${hxEsc(l.schedule_issue)}</span>` : l.planned_start
        ? hxTime(l.planned_start) + ' 至 ' + hxTime(l.planned_end) : l.plan_due ? hxTime(l.plan_due) : '—'}
        <div>${l.done ? '已完成' : l.planned_start || l.schedule_issue ? '' : hxEsc(pxDur(l.slack))}</div></td>
      <td class="hx-muted">${l.sections.map(x => hxEsc(secTitle[x] || '')).join('、') || '—'}</td>
      <td>${l.outputs?.some(o => o.endsWith('.bib')) ? l.outputs.filter(o => o.endsWith('.bib')).map(o => `<button class="${HX_GHOST}" data-px="import-bib" data-path="${hxEsc(o)}">导入文献</button>`).join('') : ''}${d.can_manage ? `<button class="${HX_GHOST}" data-px="unlink" data-id="${l.id}" title="任务本身保留在任务清单或人员协同中">解除关联</button>` : ''}</td></tr>`;
    const agent = W.items.filter(l => l.executor === 'agent'), human = W.items.filter(l => l.executor === 'human');
    const done = W.items.filter(l => l.done).length;
    const plan = sc.deadline ? `截止 <b>${hxTime(sc.deadline)}</b> · 统稿与审核预留至 ${hxTime(sc.end)} · 按依赖预计 <b class="${sc.feasible ? '' : 'hx-bad'}">${hxTime(sc.finish)}</b> 完成`
      : `未设截止时间 · 按依赖预计 <b>${hxTime(sc.finish)}</b> 完成（在论文设置中填写截止时间后可倒排计划）`;
    return `<details class="px-work" ${S.workOpen ? 'open' : ''}><summary><b>执行明细</b> <span class="hx-muted">${done}/${W.items.length} 项完成</span></summary>
      <div class="px-sched ${sc.feasible ? '' : 'bad'}">${plan}${sc.feasible ? '' : `<div class="hx-bad">按当前工时排不进截止时间：${sc.late.slice(0, 5).map(hxEsc).join('、')}${sc.late.length > 5 ? ' 等' : ''}。可以压缩范围、增加人手或调整截止时间。</div>`}
        ${sc.deadline && sc.critical?.length ? `<div class="hx-muted">没有富余时间的工作：${sc.critical.slice(0, 8).map(hxEsc).join('、')}${sc.critical.length > 8 ? ' 等' : ''}</div>` : ''}${sc.overloaded?.length ? `<div class="hx-bad">人工工时超出可用时间：${sc.overloaded.map(o => `${hxEsc((d.members.find(m => m.id === o.member) || {}).name || '')} ${o.hours} 小时 / 可用约 ${o.available} 小时`).join('；')}</div>` : ''}</div>
      ${W.items.length ? `<div class="hx-scroll"><table class="hx-tbl px-worktbl"><thead><tr><th>工作项</th><th>执行</th><th>状态</th><th>计划完成</th><th>支撑章节</th><th></th></tr></thead><tbody>
        ${agent.length ? `<tr><th colspan="6">Agent 执行 · 代码 / 实验 / 分析 / 绘图 / 检索</th></tr>${agent.map(row).join('')}` : ''}${human.length ? `<tr><th colspan="6">必须由人完成</th></tr>${human.map(row).join('')}` : ''}</tbody></table></div>`
        : '<p class="hx-muted">还没有工作项。点“AI 规划分工”会同时拆分实验、代码、检索与人工工作，也可以手动添加。</p>'}
      <div class="hx-actions">${d.can_manage && d.active ? `<button class="${HX_GHOST}" data-px="work-add">添加工作项</button><button class="${HX_GHOST}" data-px="schedule" ${sc.deadline || sc.uses_calendar ? '' : 'disabled title="先填写截止时间或保存成员日程"'}>${sc.uses_calendar ? '按成员日程排期' : '按截止时间排期'}</button>` : ''}
        <button class="${HX_GHOST}" data-px="search">检索文献</button></div></details>`;
  }
  function proposalView(d) {
    const pr = d.paper.proposal; if (!pr) return '';
    const can = d.can_manage;
    const secRows = (pr.sections || []).map((r, i) => `<tr data-i="${i}"><td><input type="checkbox" name="inc" ${r.include !== false ? 'checked' : ''} ${can ? '' : 'disabled'} aria-label="采用"></td>
      <td><b>${hxEsc(r.title)}</b>${r.core ? '<span class="px-core">核心</span>' : ''}<div class="hx-muted px-brief">${hxEsc(r.brief.slice(0, 120))}</div>${r.reason ? `<div class="hx-muted">${hxEsc(r.reason)}</div>` : ''}</td>
      <td><select name="mode" ${can ? '' : 'disabled'}>${modeOpts(r.mode, d.paper.ai_policy)}</select></td><td><select name="owner" ${can ? '' : 'disabled'}>${memberOpts(r.owner)}</select></td>
      <td><select name="reviewer" ${can ? '' : 'disabled'}>${memberOpts(r.reviewer)}</select></td><td class="hx-muted">${r.target_words || '—'}${r.due_days ? ` · ${r.due_days} 天` : ''}${r.deps.length ? ' · 依赖 ' + r.deps.map(k => hxEsc((pr.sections.find(x => x.key === k) || {}).title || k)).join('、') : ''}</td></tr>`).join('');
    const htRows = (pr.human_tasks || []).map((t, i) => `<tr data-h="${i}"><td><input type="checkbox" name="inc" ${t.include !== false ? 'checked' : ''} ${can ? '' : 'disabled'} aria-label="采用"></td>
      <td><b>${hxEsc(t.title)}</b><div class="hx-muted">${t.criteria.map(hxEsc).join('；')}</div></td><td colspan="2"><select name="assignee" ${can ? '' : 'disabled'}>${memberOpts(t.assignee, '按技能自动分配')}</select></td><td colspan="2" class="hx-muted">${hxEsc(t.role)} · ${t.due_hours} 小时</td></tr>`).join('');
    const mvRows = (pr.moves || []).map((m, i) => `<tr data-m="${i}"><td><input type="checkbox" name="inc" ${m.include !== false ? 'checked' : ''} ${can ? '' : 'disabled'} aria-label="采用"></td>
      <td><b>${hxEsc(m.title)}</b><div class="hx-muted">${hxEsc(m.reason)}</div></td><td>${hxEsc(m.from_name)} →</td><td colspan="3"><select name="owner" ${can ? '' : 'disabled'}>${memberOpts(m.owner)}</select></td></tr>`).join('');
    const secName = k => (pr.sections || []).find(x => x.key === k)?.title || (pr.existing || {})[k] || (pr.work || []).find(x => x.key === k)?.title || k;
    const wkRows = (pr.work || []).map((w, i) => `<tr data-w="${i}"><td><input type="checkbox" name="inc" ${w.include !== false ? 'checked' : ''} ${can ? '' : 'disabled'} aria-label="采用"></td>
      <td><b>${hxEsc(w.title)}</b> <span class="px-flag">${hxEsc(PX_WTYPE[w.type] || w.type)}</span><div class="hx-muted px-brief">${hxEsc(w.detail.slice(0, 180))}</div><details><summary>材料、交付与验收</summary><div class="hx-pre">${hxEsc(w.detail)}
${hxEsc(w.accept || w.criteria?.join("；") || "")}</div></details>
        ${w.executor === 'human' ? `<div class="hx-muted">需要人做：${hxEsc(w.why_human)}</div>` : ''}${w.deps.length ? `<div class="hx-muted">依赖 ${w.deps.map(k => hxEsc(secName(k))).join('、')}</div>` : ''}</td>
      <td><select name="executor" ${can ? '' : 'disabled'} data-orig="${w.executor}"><option value="agent" ${w.executor === 'agent' ? 'selected' : ''}>Agent 执行</option><option value="human" ${w.executor === 'human' ? 'selected' : ''}>人完成</option></select></td>
      <td>${pr.compact && w.executor === 'agent' && w.sections.length === 1 ? '<div class="hx-muted">专属工作随板块负责人</div>' : ''}<select name="assignee" ${can ? '' : 'disabled'}>${memberOpts(w.assignee)}</select></td><td class="hx-muted">${w.est_hours} 小时</td>
      <td class="hx-muted">${w.sections.map(k => hxEsc(secName(k))).join('、') || '—'}</td></tr>`).join('');
    const title = pr.kind === 'plan' ? 'AI 分工提案' : (pr.source === 'ai' ? 'AI 调度提案' : '规则调度提案');
    return `<section class="px-proposal" tabindex="-1" aria-label="待确认提案"><div class="hx-line"><b>${title} · 待确认</b><span class="hx-muted">${hxTime(pr.created)}</span></div>
      <p class="hx-muted">${pr.notes ? hxEsc(pr.notes.replace(/[。.]?$/, '。')) : ''}提案确认前不会改动任何章节或任务。可以逐项调整写作方式、负责人与审核人，或取消勾选不采用的项。核心章节如改为 AI 起草，确认时需要再次确认。</p>
      ${secRows || htRows || mvRows || wkRows ? `<div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>采用</th><th>内容</th><th>写作方式</th><th>负责人</th><th>审核人</th><th>说明</th></tr></thead><tbody>${secRows}${wkRows ? `<tr><th colspan="6">科研工作分解（Agent 执行的进入任务清单，人完成的进入人员协同）</th></tr>${wkRows}` : ''}${htRows ? `<tr><th colspan="6">需要由人完成的科研任务（进入人员协同）</th></tr>${htRows}` : ''}${mvRows}</tbody></table></div>` : '<p class="hx-muted">当前无需新增章节或额外工作。</p>'}
      ${can ? `<div class="hx-actions"><button class="${HX_BTN}" data-px="apply" ${secRows || htRows || mvRows || wkRows || pr.kind === 'plan' ? '' : 'disabled'}>确认并交给 Agent</button><button class="${HX_GHOST}" data-px="discard">放弃提案</button></div>` : ''}</section>`;
  }
  function checkView(p) {
    const r = p.review; if (!r) return '';
    const job = r.job_id ? jobPanel('data-paper-check') : '';
    if (r.state === 'running') return `<section class="px-check"><b>AI 统稿审读进行中</b>${job}</section>`;
    if (r.state === 'failed') return `<section class="px-check"><b>AI 统稿审读失败</b>${job}<p class="hx-bad">${hxEsc(r.error)}</p></section>`;
    return `<details class="px-check" open><summary><b>AI 统稿审读 · ${r.items.length} 条意见</b> <span class="hx-muted">${hxTime(r.ts)} · 仅供参考，由各章负责人判断是否修改</span></summary>
      ${job}<p>${hxEsc(r.summary)}</p><ul class="px-items">${r.items.map(i => `<li><span class="px-flag">${hxEsc(PX_REVIEW_KIND[i.kind] || i.kind)}</span> <b>${hxEsc(i.section)}</b> ${hxEsc(i.comment)}${i.evidence ? `<p class="hx-muted">证据或缺口　${hxEsc(i.evidence)}</p>` : ''}${i.verify ? `<p>核验动作　${hxEsc(i.verify)}</p>` : ''}</li>`).join('')}</ul></details>`;
  }
  function refsView(d, W) {
    const refs = d.refs, sr = W?.search;
    const search = sr ? `<div class="px-search"><div class="hx-line"><b>最近一次检索</b><span class="hx-muted">${hxTime(sr.created)} · ${sr.queries.map(hxEsc).join('；')}</span></div>
      ${sr.state === 'running' ? '<p class="hx-muted">检索中…</p>' : sr.state === 'failed' ? `<p class="hx-bad">${hxEsc(sr.error)}</p>` : `${sr.error ? `<p class="hx-muted">${hxEsc(sr.error)}</p>` : ''}
      <p class="hx-muted">条目来自 Crossref 与 arXiv 数据库，AI 只做相关性排序。勾选后加入文献库。</p>
      <form data-px-form="search-add" data-id="${sr.id}">${sr.results.map((x, i) => `<label class="px-cand"><input type="checkbox" name="i" value="${i}" ${x.in_library ? 'disabled' : ''}>
        <span><b>${hxEsc(x.title)}</b> <span class="px-flag">${hxEsc(PX_SRC[x.source])}</span>${x.score != null ? ` <span class="px-flag ${x.score >= 70 ? 'lock' : ''}">相关 ${x.score}</span>` : ''}${x.in_library ? ' <span class="hx-muted">已在库中</span>' : ''}
        <small>${hxEsc(x.authors.slice(0, 120))} · ${hxEsc(x.venue)} ${hxEsc(x.year)}${x.doi ? ' · DOI ' + hxEsc(x.doi) : ''}${x.reason ? ' · ' + hxEsc(x.reason) : ''}</small>${x.abstract ? `<small class="hx-muted">${hxEsc(x.abstract.slice(0, 220))}…</small>` : ''}</span></label>`).join('') || '<p class="hx-muted">没有检索到结果，换个检索词试试。</p>'}
      ${sr.results.length ? `<div class="hx-actions"><button class="${HX_GHOST}">加入所选文献</button></div>` : ''}</form>`}</div>` : '';
    const unverifiedCount = refs.filter(r => !r.verified).length;
    return `<details class="px-refs" ${S.refsOpen ? 'open' : ''}><summary><b>文献库 · ${refs.length} 条</b> <span class="hx-muted">正文用 [@key] 引用；AI 只能引用这里的文献</span></summary>
      ${unverifiedCount ? `<div class="hx-actions px-cand-tip"><button class="${HX_GHOST}" data-px="ref-verify-all">一键核实全部待核实文献（${unverifiedCount} 条）</button></div>` : ''}
      <div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>key</th><th>文献</th><th>引用</th><th></th></tr></thead><tbody>${refs.map(r => `<tr><td><code>${hxEsc(r.key)}</code></td>
        <td>${hxEsc(r.authors)}${r.authors ? '. ' : ''}<b>${hxEsc(r.title)}</b>${r.venue ? '. ' + hxEsc(r.venue) : ''}${r.year ? ', ' + hxEsc(r.year) : ''}${r.doi ? ` · DOI ${hxEsc(r.doi)}` : ''}</td>
        <td>${r.used ? '已引用' : '<span class="hx-muted">未引用</span>'}<div><span class="px-flag ${r.verified ? '' : 'warn'}">${hxEsc(PX_SRC[r.source] || '手动')}${r.verified ? '' : ' · 待核实'}</span></div></td>
        <td><div class="hx-ops">${r.verified ? '' : `<button class="${HX_BTN}" data-px="ref-verify" data-id="${r.id}" title="确认条目真实存在、信息无误且与本文相关">核实</button>`}${r.used ? '' : `<button class="${HX_GHOST}" data-px="ref-del" data-id="${r.id}">删除</button>`}</div></td></tr>`).join('') || '<tr><td colspan="4" class="hx-muted">还没有文献</td></tr>'}</tbody></table></div>
      ${search}<form class="px-search-q" data-px-form="search"><input name="query" maxlength="200" placeholder="英文检索词，留空由 AI 根据论文目标生成" aria-label="检索词"><button class="${HX_GHOST}">检索 Crossref / arXiv</button></form>
      <form class="px-refform" data-px-form="refs"><div class="hx-row"><label class="hx-lb">题目<input name="title" maxlength="500"></label><label class="hx-lb">作者<input name="authors" placeholder="Zhang, San and Li, Si"></label></div>
        <div class="hx-row"><label class="hx-lb">年份<input name="year" maxlength="10"></label><label class="hx-lb">期刊/会议<input name="venue"></label><label class="hx-lb">DOI<input name="doi"></label><label class="hx-lb">key（可选）<input name="key" maxlength="60" placeholder="自动生成"></label></div>
        <label class="hx-lb">摘要（可选，供引用核验参考）<textarea name="abstract" rows="2" placeholder="可选：粘贴论文摘要"></textarea></label>
        <label class="hx-lb">或粘贴 BibTeX（可多条）<textarea name="bibtex" rows="3" placeholder="@article{key, title={...}, author={...}, year={2024}}"></textarea></label>
        <div class="hx-actions"><button class="${HX_GHOST}">加入文献库</button></div></form></details>`;
  }

  root?.addEventListener('change', e => {
    if (e.target.matches('[data-px-paper]')) { S.pid = +e.target.value; localStorage.setItem('tm_px_paper', S.pid); load(true); }
  });
  root?.addEventListener('toggle', e => { if (e.target.classList?.contains('px-refs')) S.refsOpen = e.target.open;
    if (e.target.classList?.contains('px-work')) { S.workOpen = e.target.open; localStorage.setItem('tm_px_work', S.workOpen ? '1' : ''); } }, true);
  root?.addEventListener('submit', async e => {
    const f = e.target.closest('[data-px-form]'); if (!f) return; e.preventDefault();
    const fd = Object.fromEntries(new FormData(f));
    try {
      await busy(f.querySelector('button'), async () => {
        if (f.dataset.pxForm === 'add') {
          await io.post(`/api/papers/${S.pid}/sections`, {title: fd.title, mode: fd.mode, owner: fd.owner ? +fd.owner : null});
          io.toast(fd.mode === 'ai' ? '已添加章节，并派发 AI 起草任务' : '已添加章节', 'ok');
        }
        if (f.dataset.pxForm === 'search') { await runSearch({query: fd.query}); }
        if (f.dataset.pxForm === 'search-add') { const items = [...f.querySelectorAll('[name=i]:checked')].map(x => +x.value); const r = await io.post(`/api/papers/search/${f.dataset.id}/add`, {items}); io.toast(`已加入 ${r.added.length} 条文献`, 'ok'); S.refsOpen = true; }
        if (f.dataset.pxForm === 'refs') { const r = await io.post(`/api/papers/${S.pid}/refs`, fd.bibtex?.trim() ? {bibtex: fd.bibtex} : fd); io.toast(`已加入 ${r.added.length} 条文献` + (r.skipped.length ? `，跳过 ${r.skipped.length} 条` : ''), 'ok'); S.refsOpen = true; }
      });
      await load(true);
    } catch (err) { io.toast(err.message, 'bad'); }
  });
  root?.addEventListener('click', async e => {
    const b = e.target.closest('[data-px]'); if (!b) return;
    const act = b.dataset.px, id = +b.dataset.id;
    try {
      if (act === 'open') await openEditor(id);
      if (act === 'section') await sectionSettings(id);
      if (act === 'review') await reviewSection(id);
      if (act === 'new') paperForm(null);
      if (act === 'settings') paperForm(S.data.paper);
      if (act === 'manuscript' && S.data.sections.length) await busy(b, () => openEditor(S.data.sections[0].id));
      if (act === 'block-package') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/package/block/${id}`, {}); await io.download(r.asset); });
      if (act === 'draft-package') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/package/generate`, {}); await io.download(r.asset); });
      if (act === 'package') await busy(b, () => packageView(S.pid));
      if (act === 'download') downloadDialog();
      if (act === 'gates') await busy(b, () => hxOpenGates(io, modal, {paper: S.pid, members: S.data.members, refresh: () => load(true)}));
      if (act === 'plan') plan();
      if (act === 'show-proposal') revealProposal();
      if (act === 'rebalance') await busy(b, rebalance);
      if (act === 'apply') await busy(b, applyProposal);
      if (act === 'discard') { if (confirm('放弃这份提案？章节与任务不会改动。')) { await io.post(`/api/papers/${S.pid}/proposal`, {discard: true}); await load(true); } }
      if (act === 'check') await busy(b, async () => {
        const current = S.data.paper;
        const r = await io.post(`/api/papers/${S.pid}/check`, {});
        if (S.data.paper === current) { current.review = {state: 'running', job_id: r.job_id}; render(); }
      });
      if (act === 'statement') await showStatement();
      if (act === 'simreport') { const x = await io.get(`/api/papers/${S.pid}/similarity`);
        modal('全文查重报告', `<p class="hx-muted">${hxEsc(x.note)}</p><div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>章节</th><th>相似覆盖</th><th>需处理</th><th>主要相似来源</th></tr></thead><tbody>${x.sections.map(c => `<tr><td>${hxEsc(c.title)}</td><td>${c.overall}%</td><td>${c.blocking ? `<span class="px-flag bad">${c.blocking}</span>` : '—'}</td><td class="hx-muted">${c.top.map(i => `${hxEsc(i.source)} ${Math.round(i.ratio * 100)}%`).join('；') || '—'}</td></tr>`).join('') || '<tr><td colspan="4" class="hx-muted">还没有正文</td></tr>'}</tbody></table></div>`); }
      if (act === 'presubmit') { const lim = prompt('官方查重的总文字复制比上限（%）', '15'); if (lim) { const x = await io.post(`/api/papers/${S.pid}/presubmit`, {limit: +lim}); io.toast(x.created ? `已生成 ${x.created} 项投稿前人工任务` : '投稿前检查任务已存在', 'ok'); await load(true); } }
      if (act === 'export') await busy(b, () => exportPaper(b.dataset.fmt));
      if (act === 'export-save') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/export`, {fmt: 'md', save: true}); io.toast(`已保存到资料库“论文”目录：${r.name}`, 'ok'); });
      if (act === 'ref-verify') { await io.post(`/api/papers/refs/${id}/verify`, {}); S.refsOpen = true; await load(true); }
      if (act === 'ref-verify-all') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/refs/verify-all`, {}); io.toast(`已一键核实 ${r.verified} 条文献`, 'ok'); S.refsOpen = true; await load(true); });
      if (act === 'work-add') workForm();
      if (act === 'schedule') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/schedule`, {}); await load(true); io.toast(r.schedule.feasible ? '已更新排期' : '已更新排期，部分工作仍需调整', r.schedule.feasible ? 'ok' : 'bad'); });
      if (act === 'search') { S.refsOpen = true; render(); root.querySelector('.px-search-q input')?.focus(); root.querySelector('.px-refs')?.scrollIntoView({block: 'start'}); }
      if (act === 'out') await previewOutput(b.dataset.path);
      if (act === 'import-bib') await busy(b, async () => { const r = await io.post(`/api/papers/${S.pid}/import-refs`, {path: b.dataset.path}); io.toast(`导入 ${r.added.length}/${r.total} 条，标为待核实，核实后才能引用`, 'ok'); S.refsOpen = true; await load(true); });
      if (act === 'unlink') { if (confirm('解除这项工作与论文的关联？任务本身保留在任务清单或人员协同中。')) { await io.post(`/api/papers/links/${id}/delete`, {}); await load(true); } }
      if (act === 'ref-del') { if (confirm('删除这条文献？')) { await io.post(`/api/papers/refs/${id}/delete`, {}); S.refsOpen = true; await load(true); } }
    } catch (err) { io.toast(err.message, 'bad'); }
    b.closest('details.px-menu')?.removeAttribute('open');
  });

  /* ---------- 下载稿件：一个入口，下一步选格式 ---------- */
  function downloadDialog() {
    const p = S.data?.paper; if (!p) return;
    const opts = [['md', 'Markdown 正文（.md）', '全部章节合成一份，适合继续编辑或转换。'],
      ['tex', 'LaTeX 正文（.tex）', '按论文模板生成，配合 BibTeX 编译。'],
      ['bib', '参考文献（.bib）', '仅导出文献库中已收录的条目。'],
      ['draft', '初稿包（.zip）', '正文、图表与参考文献打包，适合内部传阅或交导师审阅。'],
      ['library', '保存到资料库', '把 Markdown 正文存入资料库“论文”目录，团队成员可在资料库下载。']];
    const dlg = modal('下载稿件', `<form class="hx-form px-download"><p class="hx-muted">当前论文：<b>${hxEsc(p.title)}</b>。下载的是各章节当前正文，不需要先冻结。</p>
      <fieldset class="px-formats"><legend>选择格式</legend>${opts.map(([k, label, hint], i) => `<label class="px-format"><input type="radio" name="fmt" value="${k}" ${i ? '' : 'checked'}><span><b>${label}</b><small>${hint}</small></span></label>`).join('')}</fieldset>
      <div class="hx-actions"><button type="submit" class="${HX_BTN}">下载</button><button type="button" class="${HX_GHOST}" data-dl-package>正式提交或复现？打开科研交付</button></div>
      <p class="hx-bad" role="alert" data-err></p></form>`, false);
    const form = dlg.querySelector('form'), err = form.querySelector('[data-err]');
    form.querySelector('[data-dl-package]').onclick = () => packageView(S.pid).catch(e => { err.textContent = e.message; });
    form.onsubmit = e => {
      e.preventDefault();
      const fmt = form.elements.fmt.value, pid = S.pid;
      return busy(e.submitter, async () => {
        err.textContent = '';
        try {
          if (fmt === 'draft') { const r = await io.post(`/api/papers/${pid}/package/generate`, {}); await io.download(r.asset); }
          else if (fmt === 'library') { const r = await io.post(`/api/papers/${pid}/export`, {fmt: 'md', save: true}); io.toast(`已保存到资料库“论文”目录：${r.name}`, 'ok'); }
          else await exportPaper(fmt);
          if (dlg.open) dlg.close();
        } catch (x) { err.textContent = (x.message || '下载失败') + '。可以换一种格式重试。'; }
      });
    };
  }

  /* ---------- 论文、规划与提案 ---------- */
  async function packageView(pid) {
    const path = `/api/papers/${pid}/package`;
    const data = await io.get(path);
    if (!S.alive || S.pid !== pid) return;
    const {settings, writable} = data;
    const milestone = {topic: settings.topic_due, checkpoint: settings.checkpoint_due};
    const materials = data.items.filter(i => !i.checkpoint);
    const itemView = i => {
      const latest = i.versions[0];
      const versions = i.versions.map(v => `<li><b>v${v.version}</b> ${v.asset_id ?
        `<button type="button" class="hx-link" data-pkg-download="${v.asset_id}" data-name="${hxEsc(v.name)}">${hxEsc(v.name)}</button>` :
        `<a href="${hxEsc(v.url)}" target="_blank" rel="noopener noreferrer">代码仓库链接</a>`}
        <span class="hx-muted">${hxEsc(v.member_name)} · ${hxTime(v.created)}${v.sha ? ' · SHA-256 ' + hxEsc(v.sha.slice(0, 12)) : ''}</span>
        ${v.note ? `<p class="hx-muted">${hxEsc(v.note)}</p>` : ''}</li>`).join('');
      return `<article class="hx-task px-package-item"><div class="hx-line"><b>${hxEsc(i.label)}</b><span class="hx-state">${latest ? `已提交 · v${latest.version}` : '待提交'}</span></div>
        ${milestone[i.key] ? `<span class="hx-muted">截止 ${hxTime(milestone[i.key])}${latest && latest.created > milestone[i.key] ? ' · 晚于截止' : ''}</span>` : ''}
        ${versions ? `<details><summary>提交记录（${i.versions.length}）</summary><ul>${versions}</ul></details>` : ''}
        ${writable ? `<button type="button" class="${HX_GHOST}" data-pkg-item="${i.key}">${latest ? '提交新版本' : '提交'}</button>` : ''}</article>`;
    };
    const snap = data.snapshot;
    const ready = data.readiness;
    const rs = data.repro_status || {};
    const stagePill = (okFlag, label) => `<span class="hx-state ${okFlag ? 'px-st-done' : ''}">${okFlag ? '✓ ' : '○ '}${label}</span>`;
    const reproHtml = `<div class="px-sched" data-repro-stages><b>复现验收阶段（${hxEsc(rs.stage_label || '待冻结材料')}）</b>：${stagePill(rs.materials_frozen, '材料已冻结')} ${stagePill(rs.experiment_runnable, '实验可运行')} ${stagePill(rs.internal_repro_passed, '组内复跑通过')}${rs.external_verifications?.length ? ` · <span class="hx-muted">外部验证 ${rs.external_verifications.length} 条</span>` : ''}${rs.stale_snapshot ? '<p class="hx-bad">章节已在冻结后修订，旧快照已过期；请完成重新审核后重新冻结新版本。</p>' : ''}</div>`;
    const readyHtml = !data.frozen && ready && !ready.ready
      ? `<div class="px-warn"><b>正式冻结前需补齐：</b><ul>${(ready.problems || []).map(p => `<li>${hxEsc(p)}</li>`).join('')}</ul>${ready.next_step ? `<p class="hx-muted">下一步：${hxEsc(ready.next_step)}</p>` : ''}</div>`
      : '';
    const snapHtml = snap ? `<p class="px-lockok">已生成正式快照 v${snap.version} · SHA-256 ${hxEsc((snap.digest || '').slice(0, 12))}</p>` : '';
    const paperTitle = (S.list?.papers || []).find(x => x.id === pid)?.title || S.data?.paper?.title || '';
    const reproHtml2 = io.repro ? `<div class="px-sched" data-repro-bundle><b>复现包</b>：${snap ? `对应正式快照 v${snap.version}` : '尚未冻结，按当前已验收的代码与资料生成'} · 含脚本、资料、Dockerfile 与 SHA-256 清单
        <button type="button" class="${HX_GHOST}" data-pkg-repro>下载复现包</button></div>` : '';
    const dlg = modal('科研交付', `<div class="hx-form px-package">
      <p><b>${hxEsc(paperTitle)}</b></p>
      <p class="hx-muted">已提交 ${materials.filter(i => i.versions.length).length} / ${materials.length} 项${data.frozen ? ' · 已冻结' : settings.freeze_at ? ' · 冻结时间 ' + hxTime(settings.freeze_at) : ''}${!writable && !data.frozen ? ' · 只读' : ''}</p>
      ${reproHtml}${snapHtml}${reproHtml2}${readyHtml}
      <h3>九项交付物</h3><div class="px-package-grid">${materials.map(itemView).join('')}</div>
      <h3>过程节点</h3><div class="px-package-grid">${data.items.filter(i => i.checkpoint).map(itemView).join('')}</div>
      ${data.can_manage && writable ? `<details><summary>设置截止时间与冻结</summary><form class="hx-form" data-pkg-settings>
        <div class="hx-row"><label class="hx-lb">选题备案截止<input name="topic_due" type="datetime-local" value="${pxLocal(settings.topic_due)}"></label>
        <label class="hx-lb">过程检查点截止<input name="checkpoint_due" type="datetime-local" value="${pxLocal(settings.checkpoint_due)}"></label>
        <label class="hx-lb">交付包冻结时间<input name="freeze_at" type="datetime-local" value="${pxLocal(settings.freeze_at)}"></label></div>
        <div class="hx-actions"><button class="${HX_BTN}" type="submit">保存时间</button><button class="${HX_GHOST}" type="button" data-pkg-freeze>立即冻结</button></div>
      </form></details>` : ''}<p class="hx-bad" data-err role="alert"></p></div>`);
    const report = e => {
      const error = dlg.querySelector('[data-err]');
      if (!error) return;
      const next = e.data?.next_step ? ` 下一步：${e.data.next_step}` : '';
      error.textContent = (e.message || '操作失败') + next;
    };
    for (const b of dlg.querySelectorAll('[data-pkg-download]')) b.onclick = () => busy(b,
      () => io.download({id: +b.dataset.pkgDownload, name: b.dataset.name})).catch(report);
    const reproBtn = dlg.querySelector('[data-pkg-repro]');
    if (reproBtn) reproBtn.onclick = () => busy(reproBtn, () => io.repro(pid)).catch(report);
    for (const b of dlg.querySelectorAll('[data-pkg-item]')) b.onclick = () => packageForm(pid, data.items.find(i => i.key === b.dataset.pkgItem));
    const form = dlg.querySelector('[data-pkg-settings]');
    if (!form) return;
    const save = (b, changes) => busy(b, async () => { await io.post(path + '/settings', changes); if (dlg.open) await packageView(pid); }).catch(report);
    form.onsubmit = e => {
      e.preventDefault();
      return save(e.submitter, Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, pxTs(v)])));
    };
    form.querySelector('[data-pkg-freeze]').onclick = e => {
      if (confirm('冻结后交付包将变为只读。确认冻结？')) return save(e.currentTarget, {freeze: true});
    };
  }

  function packageForm(pid, item) {
    const dlg = modal(item.label, `<form class="hx-form"><label class="hx-lb">附件（${item.extensions.join('、')}）<input type="file" name="file" accept="${item.extensions.join(',')}" ${item.link ? '' : 'required'}></label>
      ${item.link ? '<label class="hx-lb">或填写代码仓库链接<input name="url" type="url" maxlength="1000"></label>' : ''}
      <label class="hx-lb">版本说明<textarea name="note" maxlength="1000" rows="2"></textarea></label>
      <div class="hx-actions"><button type="button" class="${HX_GHOST}" data-pkg-back>返回交付包</button><button type="submit" class="${HX_BTN}">提交</button></div>
      <p class="hx-bad" data-err role="alert"></p></form>`, false);
    const form = dlg.querySelector('form'), f = form.elements, error = form.querySelector('[data-err]');
    let asset = null;
    f.file.onchange = () => { asset = null; };
    form.querySelector('[data-pkg-back]').onclick = () => packageView(pid).catch(e => { error.textContent = e.message; });
    form.onsubmit = e => {
      e.preventDefault();
      return busy(e.submitter, async () => {
        const file = f.file.files[0], url = f.url?.value.trim() || '';
        try {
          if (Boolean(file) === Boolean(url)) throw Error('请提供一个附件或代码仓库链接');
          if (file && !item.extensions.some(ext => file.name.toLowerCase().endsWith(ext))) throw Error('附件格式不符合此交付项');
          if (file && !asset) [asset] = await io.upload([file], {scope: 'project', folder: `科研交付包/#${pid}`, note: item.label});
          if (!dlg.open || !form.isConnected || S.pid !== pid) return;
          const r = await io.post(`/api/papers/${pid}/package`, {item: item.key, asset_id: asset?.id, url, note: f.note.value});
          io.toast(`已提交 ${item.label} v${r.version}`, 'ok');
          if (dlg.open && form.isConnected) await packageView(pid);
        } catch (e) { error.textContent = e.message; }
      });
    };
  }

  function paperForm(p) {
    const pol = p?.ai_policy || {draft: true, polish: true, review: true};
    const dlg = modal(p ? '论文设置与 AI 权限' : '新建论文', `<form class="hx-form">
      <label class="hx-lb">题目<input name="title" required maxlength="200" value="${hxEsc(p?.title || '')}"></label>
      <div class="hx-row"><label class="hx-lb">类型<select name="kind">${Object.entries(PX_KINDS).map(([k, v]) => `<option value="${k}" ${k === (p?.kind || 'paper') ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
        <label class="hx-lb">语言<select name="lang"><option value="zh">中文</option><option value="en" ${p?.lang === 'en' ? 'selected' : ''}>英文</option></select></label>
        <label class="hx-lb">引用格式<select name="cite_style"><option value="numeric">顺序编码 [1]</option><option value="author-year" ${p?.cite_style === 'author-year' ? 'selected' : ''}>著者-出版年</option></select></label></div>
      <div class="hx-row"><label class="hx-lb">投稿目标<input name="venue" maxlength="200" value="${hxEsc(p?.venue || '')}" placeholder="期刊、会议或基金项目"></label><label class="hx-lb">截止时间<input name="deadline" type="datetime-local" value="${pxLocal(p?.deadline_ts)}"></label></div>
      <label class="hx-lb">作者署名<input name="authors" maxlength="500" value="${hxEsc(p?.authors || '')}"></label>
      <label class="hx-lb">研究目标与要求<textarea name="goal" rows="4" maxlength="6000" placeholder="研究问题、已有数据与实验、投稿要求。AI 规划与起草会参考这里">${hxEsc(p?.goal || '')}</textarea></label>
      <fieldset class="px-policy"><legend>允许 AI 参与的方式（各章负责人只能在此范围内选择）</legend>
        <label class="hx-inline"><input type="checkbox" name="draft" ${pol.draft ? 'checked' : ''}> AI 起草初稿（负责人核改后才能提交）</label>
        <label class="hx-inline"><input type="checkbox" name="polish" ${pol.polish ? 'checked' : ''}> AI 润色语言</label>
        <label class="hx-inline"><input type="checkbox" name="review" ${pol.review ? 'checked' : ''}> AI 审读意见与统稿检查</label></fieldset>
      ${p ? `<label class="hx-inline"><input type="checkbox" name="archived" ${p.status === 'archived' ? 'checked' : ''}> 归档这篇论文</label>` : `<label class="hx-lb">章节模板<select name="template"><option value="draft">简洁初稿</option><option value="full">完整章节</option><option value="">空白</option></select></label>`}
      <div class="hx-actions"><button class="${HX_BTN}">${p ? '保存' : '创建'}</button></div><p class="hx-bad" data-err></p></form>`, false);
    dlg.querySelector('form').onsubmit = async e => {
      e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)), err = dlg.querySelector('[data-err]');
      const body = {title: f.title, kind: f.kind, lang: f.lang, cite_style: f.cite_style, venue: f.venue, authors: f.authors, goal: f.goal, deadline_ts: pxTs(f.deadline),
        ai_policy: {draft: !!f.draft, polish: !!f.polish, review: !!f.review}};
      if (p) body.status = f.archived ? 'archived' : 'active'; else body.template = f.template || false;
      await busy(e.target.querySelector('button'), async () => {
        try { const r = await io.post(p ? '/api/papers/' + p.id : '/api/papers', body); if (!p) { S.pid = r.paper_id; localStorage.setItem('tm_px_paper', S.pid); } dialog.close(); io.toast(p ? '已保存' : '已创建论文', 'ok'); await load(true); }
        catch (x) { err.textContent = x.message; }
      });
    };
  }
  function revealProposal() {
    const box = root.querySelector('.px-proposal');
    if (!box) return false;
    box.focus({preventScroll: true});
    box.scrollIntoView({block: 'start'});
    return true;
  }

  function planForm() {
    const paper = S.data.paper;
    const pid = paper.id;
    const dlg = modal('规划论文与实验', `<form class="hx-form">
      <label class="hx-lb">本次目标<textarea name="goal" rows="4" maxlength="4000" placeholder="例如：用资料库里的数据和两篇公开来源，写一份简短的中文初稿；缺的数据注明，不做额外实验。"></textarea></label>
      <details><summary>规划选项</summary><label class="hx-lb">操作<select name="mode"><option value="draft">自动推进初稿</option><option value="preview">先确认初稿方案</option><option value="adjust">调整章节负责人</option><option value="extended">完整研究规划</option></select></label></details>
      <div class="hx-actions"><button type="submit" class="${HX_BTN}">交给 AI</button></div>${jobPanel('data-px-run')}<p class="hx-muted" data-st role="status"></p></form>`, false);
    const form = dlg.querySelector('form');
    const status = form.querySelector('[data-st]');
    const current = () => S.pid === pid && dlg.open && form.isConnected;
    const present = async result => {
      await load(true);
      if (!current()) return;
      if (result?.applied) {
        if (result.problems?.length) {
          status.className = 'hx-bad';
          status.textContent = result.problems.join('；');
        } else {
          dlg.close();
          io.toast('已安排起草，可在论文工作区查看进度', 'ok');
        }
        return;
      }
      if (!S.data?.paper?.proposal) { status.textContent = result?.error || '没有需要调整的事项。'; return; }
      dlg.close();
      requestAnimationFrame(revealProposal);
      io.toast('提案已生成，可以逐项确认', 'ok');
    };
    const follow = async id => {
      const j = await watchPaperJob(id, form.querySelector('[data-px-run]'));
      if (j?.state === 'done' && current()) await present(j.result);
    };
    const generate = form.querySelector('[type=submit]');
    form.onsubmit = e => {
      e.preventDefault();
      return busy(generate, async () => {
        status.textContent = '';
        try {
          const fd = new FormData(form);
          const mode = fd.get('mode');
          const r = await io.post(`/api/papers/${pid}/${mode === 'adjust' ? 'rebalance' : 'plan'}`, {goal: fd.get('goal'), mode, autostart: mode === 'draft'});
          if (!current()) return;
          if (r.proposal_ready || !r.job_id) await present(r.result);
          else await follow(r.job_id);
        } catch (err) { status.className = 'hx-bad'; status.textContent = err.message; }
      });
    };
    dlg.addEventListener('close', () => { if (S.pid === pid) load(true); }, {once: true});
    if (paper.plan_state === 'running') busy(generate, () => follow(paper.plan_job)).catch(err => io.toast(err.message, 'bad'));
  }
  async function rebalance() {
    const r = await io.post(`/api/papers/${S.pid}/triage`, {});
    const waiting = (r.waiting || []).map(x => `#${x.task} ${x.reason}`).slice(0, 3).join('；');
    const moved = (r.moves || []).length, released = (r.released || []).length;
    const parts = [];
    if (moved) parts.push(`已改派 ${moved} 项`);
    if (released) parts.push(`解除 ${released} 项失效排期`);
    io.toast(parts.length ? parts.join('，') : '没有可重配的任务', 'ok');
    if (waiting) modal('仍需处理的卡点', `<p class="hx-muted">${hxEsc(waiting)}</p>`);
    await load(true);
  }
  async function applyProposal() {
    const box = root.querySelector('.px-proposal'), pr = S.data.paper.proposal;
    const val = (tr, n) => tr.querySelector(`[name="${n}"]`);
    const sections = [...box.querySelectorAll('tr[data-i]')].map(tr => ({include: val(tr, 'inc').checked, mode: val(tr, 'mode').value, owner: +val(tr, 'owner').value, reviewer: +val(tr, 'reviewer').value}));
    const human_tasks = [...box.querySelectorAll('tr[data-h]')].map(tr => ({include: val(tr, 'inc').checked, assignee: val(tr, 'assignee').value ? +val(tr, 'assignee').value : null}));
    const moves = [...box.querySelectorAll('tr[data-m]')].map(tr => ({include: val(tr, 'inc').checked, owner: +val(tr, 'owner').value}));
    const work = [...box.querySelectorAll('tr[data-w]')].map(tr => ({include: val(tr, 'inc').checked, executor: val(tr, 'executor').value, assignee: +val(tr, 'assignee').value}));
    const toAgent = work.map((w, i) => w.include && w.executor === 'agent' && pr.work[i].executor === 'human' ? pr.work[i].title : null).filter(Boolean);
    if (toAgent.length && !confirm(`以下工作原本判定需要由人完成，确认改为 Agent 执行？\n${toAgent.join('\n')}\nAgent 只能处理代码、公开或已提供的数据；不能代替实地采集、受试者、审批和研究判断。`)) return;
    work.forEach((w, i) => { if (w.include && w.executor === 'agent' && pr.work[i].executor === 'human') w.confirm_agent = true; });
    const r = await io.post(`/api/papers/${S.pid}/proposal`, {created: pr.created, sections, human_tasks, moves, work});
    io.toast(`已采用：${r.sections.length} 个章节，${(r.work || []).length} 个工作项，${r.human_tasks.length} 项人员任务，改派 ${r.moves.length} 章` + (r.problems.length ? `；${r.problems.length} 项未采用` : ''), r.problems.length ? 'bad' : 'ok');
    if (r.problems.length) alert(r.problems.join('\n'));
    await load(true);
  }
  async function showStatement() {
    const r = await io.get(`/api/papers/${S.pid}/statement`);
    const dlg = modal('AI 使用声明', `<p class="hx-muted">根据每章的写作方式和实际采纳记录生成，可直接放入论文或投稿系统。导出时默认附在文末。</p>
      <pre class="hx-pre" data-text>${hxEsc(r.text)}</pre><div class="hx-actions"><button class="${HX_GHOST}" data-copy>复制</button></div>
      <div class="hx-scroll"><table class="hx-tbl"><thead><tr><th>章节</th><th>写作方式</th><th>负责人</th><th>AI 参与</th><th>与 AI 草稿相似度</th><th>状态</th></tr></thead><tbody>
      ${r.rows.map(x => `<tr><td>${hxEsc(x.section)}${x.core ? '<span class="px-core">核心</span>' : ''}</td><td>${hxEsc(x.mode)}</td><td>${hxEsc(x.owner)}</td><td>${hxEsc([...x.ai_used, x.ai_review ? `审读 ${x.ai_review} 次` : ''].filter(Boolean).join('、') || '无')}</td><td>${x.draft_similarity == null ? '—' : x.draft_similarity + '%'}</td><td>${hxEsc(x.status)}</td></tr>`).join('')}</tbody></table></div>`);
    dlg.querySelector('[data-copy]').onclick = () => navigator.clipboard?.writeText(r.text).then(() => io.toast('已复制', 'ok'), () => io.toast('复制失败，请手动选择文本', 'bad'));
  }
  async function exportPaper(fmt) {
    if (io.saveText) { const r = await io.get(`/api/papers/${S.pid}/export?fmt=${fmt}`); io.saveText(r.name, r.text); return; }
    const r = await io.post(`/api/papers/${S.pid}/export`, {fmt, save: true}); await io.download(r.asset);
  }

  async function runSearch(body) {
    io.toast('正在检索 Crossref 与 arXiv…', 'ok');
    const r = await io.post(`/api/papers/${S.pid}/search`, body);
    const j = await io.waitJob(r.job_id); S.refsOpen = true; await load(true);
    if (j.state === 'failed') io.toast(j.result?.error || '检索失败', 'bad');
  }
  async function previewOutput(path, insert) {
    const r = await io.get(`/api/papers/${S.pid}/output?path=${encodeURIComponent(path)}`);
    const box = modal(path.split('/').pop(), `<p class="hx-muted">${hxEsc(path)} · 第 ${r.rev} 版</p>${r.image ? `<img class="hx-preview" src="${r.image}" alt="${hxEsc(path)}">` : `<pre class="hx-pre">${hxEsc(r.text)}</pre>${r.truncated ? '<p class="hx-muted">只显示前 60000 字节</p>' : ''}`}
      ${insert ? `<div class="hx-actions"><button class="${HX_BTN}" data-ins>插入到正文光标处</button><button class="${HX_GHOST}" data-back>返回</button></div>` : ''}`);
    if (insert) { box.querySelector('[data-ins]').onclick = insert; box.querySelector('[data-back]').onclick = insert.back; }
  }
  function workForm() {
    const d = S.data, W = S.work;
    const dlg = modal('添加工作项', `<form class="hx-form"><p class="hx-muted">Agent 执行的工作进入任务清单，由负责成员的本地 Agent 在独立目录 paper/p${S.pid}/… 中完成，产出推送到共享代码；人完成的工作进入人员协同，按验收标准审核。</p>
      <div class="hx-row"><label class="hx-lb">类型<select name="type">${Object.entries(PX_WTYPE).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
        <label class="hx-lb">执行<select name="executor"><option value="agent">Agent 执行</option><option value="human">人完成</option></select></label>
        <label class="hx-lb">负责成员<select name="assignee">${memberOpts(null, '按技能自动分配')}</select></label><label class="hx-lb">预计工时（小时）<input name="est_hours" type="number" min="0.25" max="80" step="0.25" value="2"></label></div>
      <label class="hx-lb">标题<input name="title" required maxlength="120" placeholder="例如：在 PEMS04 上运行消融实验（去掉自适应邻接矩阵）"></label>
      <label class="hx-lb">说明<textarea name="detail" rows="4" maxlength="3500" placeholder="数据集、对比方法、指标、运行命令、期望输出文件"></textarea></label>
      <label class="hx-lb" data-for="agent">验收方法<input name="accept" maxlength="600" placeholder="留空则要求 README 写明命令并生成 results.json"></label>
      <label class="hx-lb" data-for="human" hidden>验收标准（每行一条）<textarea name="criteria" rows="3"></textarea></label>
      ${d.sections.length ? `<details class="hx-pick" open><summary>支撑的章节（结果会出现在这些章节的“结果”页）</summary>${d.sections.map(s => `<label><input type="checkbox" name="sec" value="${s.id}"> ${hxEsc(s.title)}</label>`).join('')}</details>` : ''}
      ${W?.items.length ? `<details class="hx-pick"><summary>前置工作（完成后才开始）</summary>${W.items.filter(l => !l.missing).map(l => `<label><input type="checkbox" name="dep" value="L${l.id}"> ${hxEsc(l.title.replace(/^\[论文[^\]]*\] /, ''))} <small class="hx-muted">${l.executor === 'agent' ? 'Agent' : '人'}</small></label>`).join('')}</details>` : ''}
      <label class="hx-inline px-confirm" hidden><input type="checkbox" name="confirm_agent"> <span data-hint></span></label>
      <div class="hx-actions"><button class="${HX_BTN}">添加</button></div><p class="hx-bad" data-err></p></form>`, false);
    const f = dlg.querySelector('form');
    const sync = () => { const human = f.type.value === 'human' || f.executor.value === 'human'; if (f.type.value === 'human') f.executor.value = 'human';
      f.querySelector('[data-for=agent]').hidden = human; f.querySelector('[data-for=human]').hidden = !human; };
    f.addEventListener('change', sync); sync();
    f.onsubmit = async e => {
      e.preventDefault(); const fd = new FormData(f), err = dlg.querySelector('[data-err]');
      const body = {type: fd.get('type'), executor: fd.get('executor'), assignee: fd.get('assignee') ? +fd.get('assignee') : null, est_hours: +fd.get('est_hours') || 2,
        title: fd.get('title'), detail: fd.get('detail'), accept: fd.get('accept'), criteria: fd.get('criteria'), sections: fd.getAll('sec').map(Number), dep_links: fd.getAll('dep'),
        confirm_agent: !!fd.get('confirm_agent')};
      await busy(f.querySelector('button'), async () => {
        try { await io.post(`/api/papers/${S.pid}/work`, body); dialog.close(); io.toast('已添加工作项', 'ok'); await load(true); }
        catch (x) { if (x.data?.human_hint) { const c = f.querySelector('.px-confirm'); c.hidden = false; c.querySelector('[data-hint]').textContent = x.data.human_hint + '。如果只是处理已有数据、Agent 可以完成，请勾选确认后再添加；否则请把执行改为“人完成”。'; } err.textContent = x.message; }
      });
    };
  }

  /* ---------- 章节设置与审核 ---------- */
  async function sectionSettings(sid) {
    const d = S.data, s = d.sections.find(x => x.id === sid), manage = d.can_manage, pol = d.paper.ai_policy;
    let assets = [];
    try { assets = (await io.get('/api/assets')).assets.filter(a => a.previewable && !/\.(png|jpe?g|gif|webp)$/i.test(a.name)); } catch (e) { /* 资料库不可用时只隐藏资料选择 */ }
    const dlg = modal('章节设置', `<form class="hx-form">
      <label class="hx-lb">标题<input name="title" required maxlength="200" value="${hxEsc(s.title)}"></label>
      <label class="hx-lb">写作要点<textarea name="brief" rows="3" maxlength="4000" placeholder="本章回答什么问题、需要哪些数据与文献">${hxEsc(s.brief)}</textarea></label>
      <fieldset class="px-modes"><legend>写作方式（由负责人决定）</legend>${Object.entries(PX_MODE).map(([k, v]) => {
        const off = (k === 'ai' && !pol.draft) || (k === 'assist' && !pol.polish && !pol.review);
        return `<label class="px-modeopt ${off ? 'off' : ''}"><input type="radio" name="mode" value="${k}" ${s.mode === k ? 'checked' : ''} ${off ? 'disabled' : ''}><span><b>${v}</b><small>${PX_MODE_HINT[k]}${off ? '（论文 AI 设置未允许）' : ''}</small></span></label>`;
      }).join('')}</fieldset>
      ${manage ? `<label class="hx-inline"><input type="checkbox" name="core" ${s.core ? 'checked' : ''}> 核心科研内容（研究问题、方法、数据与结果、结论），提醒负责人与审核人重点核对</label>
        <div class="hx-row"><label class="hx-lb">负责人<select name="owner">${memberOpts(s.owner)}</select></label><label class="hx-lb">审核人<select name="reviewer">${memberOpts(s.reviewer)}</select></label></div>` : ''}
      <div class="hx-row"><label class="hx-lb">目标字数<input name="target_words" type="number" min="0" max="50000" value="${s.target_words || ''}"></label>${manage ? `<label class="hx-lb">截止<input name="due" type="datetime-local" value="${pxLocal(s.due_ts)}"></label><label class="hx-lb">排序<input name="ord" type="number" step="any" value="${s.ord}"></label>` : ''}</div>
      ${manage && d.sections.length > 1 ? `<details class="hx-pick"><summary>依赖章节（AI 起草时作为上下文，${s.deps.length} 个）</summary>${d.sections.filter(x => x.id !== sid).map(x => `<label><input type="checkbox" name="dep" value="${x.id}" ${s.deps.includes(x.id) ? 'checked' : ''}> ${hxEsc(x.title)}</label>`).join('')}</details>` : ''}
      ${assets.length ? `<details class="hx-pick"><summary>参考资料（资料库中的文本文件，AI 起草与审读时读取摘录，已选 ${s.materials.length} 个）</summary>${assets.map(a => `<label><input type="checkbox" name="mat" value="${a.id}" ${s.materials.includes(a.id) ? 'checked' : ''}> ${hxEsc(a.name)} <small class="hx-muted">${hxEsc(a.folder || '')}</small></label>`).join('')}</details>` : ''}
      <div class="hx-actions"><button class="${HX_BTN}">保存</button>${manage ? `<span class="hx-grow"></span><button type="button" class="${HX_GHOST}" data-del>删除章节</button>` : ''}</div><p class="hx-bad" data-err></p></form>`, false);
    const form = dlg.querySelector('form');
    form.onsubmit = async e => {
      e.preventDefault(); const fd = new FormData(form), err = dlg.querySelector('[data-err]');
      const body = {title: fd.get('title'), brief: fd.get('brief'), mode: fd.get('mode'), target_words: +fd.get('target_words') || 0,
        materials: fd.getAll('mat').map(Number)};
      if (!assets.length) delete body.materials;
      if (manage) Object.assign(body, {core: !!fd.get('core'), owner: +fd.get('owner'), reviewer: +fd.get('reviewer'), due_ts: pxTs(fd.get('due')), ord: +fd.get('ord'), deps: fd.getAll('dep').map(Number)});
      await busy(form.querySelector('button'), async () => { try { await io.post('/api/papers/sections/' + sid, body); dialog.close(); io.toast('已保存', 'ok'); await load(true); } catch (x) { err.textContent = x.message; } });
    };
    form.querySelector('[data-del]')?.addEventListener('click', async () => {
      if (!confirm(`删除章节「${s.title}」？`)) return;
      try { await io.post(`/api/papers/sections/${sid}/delete`, {confirm: true}); dialog.close(); await load(true); } catch (x) { dlg.querySelector('[data-err]').textContent = x.message; }
    });
  }
  async function reviewSection(sid) {
    const r = await io.get('/api/papers/sections/' + sid), s = r.section;
    if (!s.can_review) throw Error('该章节已处理或你已没有审核权限');
    const reviewRev = s.rev;
    const ai = r.revisions.filter(x => x.origin === 'ai' || x.origin === 'agent').length;
    const dlg = modal('审核章节：' + s.title, `<div class="hx-meta"><span>负责人 <b>${hxEsc(s.owner_name)}</b></span><span>${modeChip(s.mode)}</span><span>第 ${reviewRev} 版 · ${s.words} 字</span>${ai ? `<span class="hx-ai warn">采纳过 ${ai} 次 AI/Agent 内容，负责人已声明逐句核对</span>` : ''}</div>
      ${s.brief ? `<p class="hx-muted">写作要点：${hxEsc(s.brief.replace(/^写作要点[：:]\s*/, ''))}</p>` : ''}<div class="px-read">${renderManuscriptText(s.content)}</div>
      <form class="hx-form"><label class="hx-lb">审核意见（退回时必填）<textarea name="comment" rows="3" maxlength="2000"></textarea></label>
      <div class="hx-actions"><button class="${HX_BTN}" value="approve">通过定稿（第 ${reviewRev} 版）</button><button class="${HX_GHOST}" value="rework">退回修改</button></div><p class="hx-bad" data-err role="alert"></p><div class="px-conflict" data-rev-conflict hidden></div></form>`);
    dlg.querySelector('form').onsubmit = async e => {
      e.preventDefault(); const decision = e.submitter?.value || 'approve';
      const errBox = dlg.querySelector('[data-err]'), cfBox = dlg.querySelector('[data-rev-conflict]');
      errBox.textContent = ''; cfBox.hidden = true;
      try {
        const comment = new FormData(e.target).get('comment');
        if (window.TeamAgentWorkspace) await window.TeamAgentWorkspace.reviewSection(io.post, Number(sid), reviewRev, decision, comment);
        else await io.post(`/api/papers/sections/${sid}/review`, {decision, rev: reviewRev, comment});
        dialog.close(); io.toast(decision === 'approve' ? `已定稿（第 ${reviewRev} 版）` : `已退回（第 ${reviewRev} 版）`, 'ok'); await load(true);
      } catch (x) {
        const next = x.data?.next_step ? ` 下一步：${x.data.next_step}` : '';
        errBox.textContent = (x.message || '审核失败') + next;
        if (x.data?.conflict) {
          cfBox.hidden = false;
          cfBox.innerHTML = `<p class="hx-muted">版本冲突：你正在审阅第 ${reviewRev} 版，服务端最新为第 ${hxEsc(String(x.data.conflict.current_rev))} 版。请刷新后重新核对正文再提交审核。</p>
            <div class="hx-actions"><button type="button" class="${HX_BTN}" data-review-refresh>刷新并核对最新版本</button></div>`;
          cfBox.querySelector('[data-review-refresh]').onclick = () => reviewSection(sid).catch(err => io.toast(err.message, 'bad'));
        }
      }
    };
  }

  /* ---------- 编辑器：租约锁、版本、建议、批注与历史 ---------- */
  function _renderLatexFormula(tex) {
    const sym = {
      '\\alpha': 'α', '\\beta': 'β', '\\gamma': 'γ', '\\delta': 'δ', '\\epsilon': 'ε', '\\varepsilon': 'ε',
      '\\theta': 'θ', '\\lambda': 'λ', '\\mu': 'μ', '\\pi': 'π', '\\sigma': 'σ', '\\tau': 'τ', '\\phi': 'φ', '\\omega': 'ω',
      '\\Gamma': 'Γ', '\\Delta': 'Δ', '\\Theta': 'Θ', '\\Lambda': 'Λ', '\\Sigma': 'Σ', '\\Phi': 'Φ', '\\Omega': 'Ω',
      '\\sum': '∑', '\\prod': '∏', '\\int': '∫', '\\infty': '∞', '\\partial': '∂', '\\nabla': '∇',
      '\\le': '≤', '\\leq': '≤', '\\ge': '≥', '\\geq': '≥', '\\neq': '≠', '\\approx': '≈', '\\equiv': '≡',
      '\\pm': '±', '\\times': '×', '\\cdot': '·', '\\div': '÷', '\\in': '∈', '\\notin': '∉', '\\subset': '⊂', '\\subseteq': '⊆',
      '\\cup': '∪', '\\cap': '∩', '\\forall': '∀', '\\exists': '∃', '\\to': '→', '\\rightarrow': '→', '\\Rightarrow': '⇒',
      '\\leftrightarrow': '↔', '\\ldots': '…', '\\cdots': '⋯', '\\dots': '…', '\\top': '⊤', '\\bot': '⊥',
    };
    let s = hxEsc(tex.trim());
    for (let pass = 0; pass < 3; pass++) {
      s = s.replace(/\\(?:text|mathrm|mathbf|mathit|mathcal|mathbb|operatorname)\{([^{}]+)\}/g, '<span class="px-m-rm">$1</span>');
      s = s.replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, '<span class="px-m-frac"><span class="px-m-num">$1</span><span class="px-m-den">$2</span></span>');
      s = s.replace(/\\sqrt\{([^{}]+)\}/g, '√(<span class="px-m-rad">$1</span>)');
      s = s.replace(/\^\{([^{}]+)\}/g, '<sup>$1</sup>');
      s = s.replace(/_\{([^{}]+)\}/g, '<sub>$1</sub>');
    }
    s = s.replace(/\\(?:left|right)([()\[\]|{}])/g, '$1');
    s = s.replace(/\\([a-zA-Z]+)/g, m => sym[m] || m);
    s = s.replace(/\^([a-zA-Z0-9])/g, '<sup>$1</sup>');
    s = s.replace(/_([a-zA-Z0-9])/g, '<sub>$1</sub>');
    return s;
  }
  function renderManuscriptText(text) {
    if (!text?.trim()) return '<p class="hx-muted">暂无正文</p>';
    const blocks = [];
    const stash = html => { const idx = blocks.length; blocks.push(html); return `@@PX_TOK_${idx}@@`; };
    const codeStash = [];
    const saveCode = m => { const idx = codeStash.length; codeStash.push(m); return `@@PX_CODE_${idx}@@`; };
    let src = String(text);
    // 先保护围栏代码块与行内代码，防止代码中的 $HOME 等被误解析为公式
    src = src.replace(/```[\s\S]*?```/g, saveCode).replace(/`[^`\n]+`/g, saveCode);
    src = src.replace(/\$\$([\s\S]+?)\$\$/g, (_, f) => stash(`<div class="px-math-block" role="math" aria-label="${hxEsc(f.trim())}">${_renderLatexFormula(f)}</div>`));
    src = src.replace(/(?<!\$)\$([^\n$]+?)\$(?!\$)/g, (_, f) => stash(`<span class="px-math-inline" role="math" aria-label="${hxEsc(f.trim())}">${_renderLatexFormula(f)}</span>`));
    src = src.replace(/@@PX_CODE_(\d+)@@/g, (_, i) => codeStash[Number(i)] || '');
    let html = typeof chatMarkdown === 'function' ? chatMarkdown(src) : `<p>${hxEsc(src).replace(/\n/g, '<br>')}</p>`;
    html = html.replace(/\[@([A-Za-z0-9_.:-]+)\]/g, (_, key) => `<cite class="px-cite" data-cite="${hxEsc(key)}" title="文献引用：${hxEsc(key)}">[${hxEsc(key)}]</cite>`);
    html = html.replace(/【待补[：:]([^】]+)】/g, (_, msg) => `<mark class="px-todo-mark">【待补：${msg}】</mark>`);
    html = html.replace(/@@PX_TOK_(\d+)@@/g, (_, i) => blocks[Number(i)] || '');
    return html;
  }

  function makeManuscript(dlg, doc, sid, editable) {
    dlg.classList.add('px-manuscript');
    const editor = dlg.querySelector('.px-editor');
    const main = editor.querySelector('.px-main');
    const active = document.createDocumentFragment();
    for (let next = dlg.querySelector('.px-edmeta'); next && next !== editor; ) {
      const node = next; next = node.nextElementSibling; active.append(node);
    }
    active.append(...main.childNodes);
    editor.insertAdjacentHTML('afterbegin', `<nav class="px-doc-nav" aria-label="文档目录"><b>目录</b>${doc.sections.map(s =>
      `<button type="button" data-doc-jump="${s.id}" ${s.id === sid ? 'aria-current="location"' : ''}>${hxEsc(s.title)}</button>`).join('')}</nav>`);
    main.classList.add('px-doc-page');
    main.innerHTML = doc.sections.map(s => `<section class="px-doc-section${s.id === sid ? ' current' : ''}" data-doc-section="${s.id}">
      <div class="px-doc-heading"><h3>${hxEsc(s.title)}</h3>${s.id === sid ? '' : `<button type="button" class="${HX_GHOST}" data-doc-edit="${s.id}">进入本节</button>`}</div>
      ${s.id === sid ? '' : `<div class="px-doc-prose">${renderManuscriptText(s.content)}</div>`}</section>`).join('');
    const focus = main.querySelector('.current');
    if (!focus) { main.append(active); return; }
    focus.append(active);
    const ta = focus.querySelector('[data-text]');
    ta.insertAdjacentHTML('beforebegin', `<div class="px-doc-toolbar" aria-label="正文排版">
      ${editable ? '<button type="button" data-doc-format="bold" title="粗体"><b>粗体</b></button><button type="button" data-doc-format="heading">小标题</button><button type="button" data-doc-format="list">列表</button>' : ''}
      <button type="button" data-doc-preview aria-pressed="false">预览正文</button></div>`);
    ta.insertAdjacentHTML('afterend', '<div class="px-doc-prose" data-doc-preview-pane hidden></div>');
    requestAnimationFrame(() => { if (focus.isConnected && dlg.open) focus.scrollIntoView({block: 'start'}); });
  }

  function toggleManuscriptPreview(button, dlg, textarea) {
    const pane = dlg.querySelector('[data-doc-preview-pane]');
    const show = pane.hidden;
    if (show) pane.innerHTML = renderManuscriptText(textarea.value);
    pane.hidden = !show;
    textarea.hidden = show;
    button.setAttribute('aria-pressed', String(show));
    button.textContent = show ? '返回正文' : '预览正文';
    for (const tool of dlg.querySelectorAll('[data-doc-format]')) tool.disabled = show;
  }

  function formatManuscript(ta, kind) {
    if (ta.readOnly || ta.hidden) return;
    const start = ta.selectionStart, end = ta.selectionEnd;
    const selected = ta.value.slice(start, end);
    const line = start > 0 && ta.value[start - 1] !== '\n' ? '\n' : '';
    const formatted = kind === 'bold' ? `**${selected || '正文'}**` :
      kind === 'heading' ? `${line}### ${selected || '小标题'}` : `${line}${(selected || '条目').split('\n').map(x => '- ' + x).join('\n')}`;
    ta.setRangeText(formatted, start, end, 'end');
    ta.dispatchEvent(new Event('input', {bubbles: true}));
    ta.focus();
  }

  function closeEditor() {
    const ed = S.ed; if (!ed) return; S.ed = null;
    clearInterval(ed.timer);
    if (ed.locked) return io.post(`/api/papers/sections/${ed.sid}/lock`, {release: true}).catch(() => {});
  }
  async function openEditor(sid, tab, editWhileDrafting = false) {
    const r = await (window.TeamAgentWorkspace ? window.TeamAgentWorkspace.paperSection(io.get, Number(sid)) : io.get('/api/papers/sections/' + sid));
    const s = r.section, p = r.paper, pol = p.ai_policy;
    const doc = await io.get(`/api/papers/${s.paper_id}/manuscript`);
    await closeEditor();
    const openState = ['todo', 'writing', 'rework'].includes(s.status);
    const writing = r.work.find(w => w.category === 'writing' && !w.done);
    const drafting = openState && s.mode === 'ai' && pol.draft && !s.words && !!writing;
    const draftFailed = drafting && writing.cloud_state === 'failed';
    let locked = false, holder = '';
    if (s.can_edit && openState && (!drafting || editWhileDrafting)) {
      try { await io.post(`/api/papers/sections/${sid}/lock`, {}); locked = true; } catch (err) { holder = err.message; }
    }
    const canWrite = locked;
    const ready = r.suggestions.filter(x => x.state === 'ready' || x.state === 'running').length;
    const openComments = r.comments.filter(c => !c.resolved).length;
    const aiBtns = [s.mode === 'ai' && pol.draft && !drafting ? ['draft', s.words ? '让 AI 重新起草' : 'AI 起草初稿'] : null,
      s.mode !== 'human' && pol.polish && openComments ? ['revise', `按 ${openComments} 条批注让 AI 修订`] : null,
      s.words && s.mode !== 'human' && pol.polish ? ['polish', 'AI 润色'] : null,
      s.words && pol.review ? ['review', 'AI 审读意见'] : null].filter(Boolean);
    const dlg = modal(doc.title, `<div class="hx-meta px-edmeta">${modeChip(s.mode)}${state(s.status)}<span>负责人 <b>${hxEsc(s.owner_name)}</b></span><span>审核 <b>${hxEsc(s.reviewer_name)}</b></span>
        <span data-rev>第 ${s.rev} 版</span><span data-words>${s.words} 字${s.target_words ? ' / ' + s.target_words : ''}</span>${s.core ? '<span class="px-core">核心</span>' : ''}
        <span class="${canWrite ? 'px-lockok' : 'hx-muted'}">${canWrite ? '已锁定，仅你可编辑' : holder ? hxEsc(holder) : s.can_edit ? '章节' + hxEsc(PX_STATUS[s.status]) + '，只读' : '只读 · 可提修改建议或批注'}</span>${s.can_edit ? `<button type="button" class="${HX_GHOST} px-edset" data-ed="settings">章节设置</button>` : ''}</div>
      ${drafting ? `<div class="px-sched">${draftFailed ? hxEsc(writing.note || '云端起草失败，等待本地 Agent 接手') : '已安排自动起草，完成后可在这里核改。'}
        ${s.can_edit && !editWhileDrafting ? `<button class="${HX_GHOST}" data-ed="write-now">手动编辑</button>` : ''}</div>` : ''}
      ${s.brief ? `<p class="hx-muted px-edbrief">写作要点：${hxEsc(s.brief.replace(/^写作要点[：:]\s*/, ''))}</p>` : ''}${r.deps.length ? `<p class="hx-muted">依赖：${r.deps.map(x => `${hxEsc(x.title)}（${hxEsc(x.status_label)}）`).join('、')}</p>` : ''}
      <div class="px-editor"><div class="px-main">
        <textarea class="px-text" data-text spellcheck="false" ${canWrite ? '' : 'readonly'} aria-label="正文" placeholder="${canWrite ? '支持 Markdown 与公式 $...$；用 [@key] 引用文献库条目；缺少的数据写【待补：…】' : ''}">${hxEsc(s.content)}</textarea>
        <div class="px-conflict" data-conflict hidden></div>
        <div class="hx-actions">${canWrite ? `<button class="${HX_BTN}" data-ed="save">保存 <small>Ctrl+S</small></button><button class="${HX_GHOST}" data-ed="submit">提交审核</button>` : ''}
          ${!s.can_edit && s.status !== 'done' ? `<button class="${HX_GHOST}" data-ed="suggest">作为修改建议提交</button>` : ''}
          ${s.can_edit && s.status === 'done' ? `<button class="${HX_GHOST}" data-ed="reopen">重新打开</button>` : ''}
          ${!canWrite && s.can_edit && r.can_manage && s.lock && !s.lock.mine ? `<button class="${HX_GHOST}" data-ed="unlock">解除编辑锁</button>` : ''}
          <span class="hx-grow"></span><span class="hx-muted" data-status></span></div>
        ${s.unverified_refs.length ? `<p class="hx-bad">引用了待核实的文献：${s.unverified_refs.map(hxEsc).join('、')}，核实后才能提交</p>` : ''}${s.stale_results.length ? '<p class="hx-bad">插入的结果已更新，请在“结果”页重新插入</p>' : ''}
        ${s.missing_refs.length ? `<p class="hx-bad">文献库中没有：${s.missing_refs.map(hxEsc).join('、')}</p>` : ''}</div>
      <aside class="px-side">${jobPanel('data-px-run')}<div class="hx-filters" role="tablist">${[['ai', 'AI 助手'], ['qa', '质量'], ['res', `结果 ${r.outputs.length || ''}`], ['sug', `建议 ${ready || ''}`], ['com', `批注 ${r.comments.filter(c => !c.resolved).length || ''}`], ['rev', '历史'], ['log', '记录']].map(([k, v]) => `<button type="button" class="hx-chip" data-tab="${k}">${v}</button>`).join('')}</div>
        <div data-pane="ai"><p class="hx-muted">${hxEsc(PX_MODE_HINT[s.mode])}</p>
          ${s.can_edit && aiBtns.length && r.ai_ready ? `<label class="hx-lb">额外要求（可选）<textarea data-instr rows="2" maxlength="1000" placeholder="例如：突出与 DCRNN 的区别；控制在 800 字"></textarea></label>
            <div class="hx-actions">${aiBtns.map(([k, v]) => `<button class="${HX_GHOST}" data-ai="${k}" ${openState || k === 'review' ? '' : 'disabled'}>${v}</button>`).join('')}</div>
            <div class="hx-actions"><button class="${HX_GHOST}" data-ed="search">检索本章相关文献</button></div>
            <p class="hx-muted">章节尚无人工版本时，AI 初稿直接成为正文；之后的 AI 改写出现在“建议”页，由你检查后采纳。AI 只引用已核实的文献、只用实际运行的结果，缺少的数据标为【待补】，系统会提示新出现或被改动的数字与引用。</p>`
            : `<p class="hx-muted">${drafting ? '初稿就绪后可在正文中核改。' : !r.ai_ready ? '尚未配置模型。' : !s.can_edit ? '只有负责人可以请求 AI 处理本章。' : '当前没有可用的 AI 操作。'}</p>`}</div>
        <div data-pane="sug" hidden>${r.suggestions.map(x => sugCard(x, s, canWrite)).join('') || '<p class="hx-muted">还没有建议。</p>'}</div>
        <div data-pane="com" hidden><form data-comment><label class="hx-lb">批注<textarea name="text" rows="2" maxlength="2000" required></textarea></label><input type="hidden" name="quote"><div class="hx-actions"><button class="${HX_GHOST}">添加批注</button><span class="hx-muted">先在正文选中文字可附上引文</span></div></form>
          <div data-com-list>${r.comments.map(c => `<div class="px-com ${c.resolved ? 'done' : ''}"><div class="hx-line"><b>${hxEsc(c.member_name)}</b><span class="hx-muted">${hxTime(c.created)}</span></div>${c.quote ? `<blockquote>${hxEsc(c.quote)}</blockquote>` : ''}<p>${hxEsc(c.text)}</p>${c.resolved ? '<span class="hx-muted">已处理</span>' : `<button class="${HX_GHOST}" data-resolve="${c.id}">标记已处理</button>`}</div>`).join('')}</div></div>
        <div data-pane="res" hidden>
          ${r.work.length ? `<p class="hx-muted">支撑本章的工作</p>${r.work.map(w => `<div class="px-wk"><span class="px-exec ${w.executor}">${w.executor === 'agent' ? 'Agent' : '人'}</span> ${hxEsc(w.title.replace(/^\[论文[^\]]*\] /, ''))} <span class="hx-state">${hxEsc(w.status_label)}</span></div>`).join('')}` : '<p class="hx-muted">还没有关联到本章的代码、实验或人工工作。论文发起人可以在“科研工作分解”中添加。</p>'}
          ${s.stale_results.length ? `<div class="px-warn">以下插入的结果已更新或删除，请重新插入：${s.stale_results.map(x => hxEsc(x.path.split('/').pop())).join('、')}</div>` : ''}
          <p class="hx-muted">论文工作目录中的产出（由 Agent 实际运行生成）。插入后正文带来源标记，结果更新时会提示。</p>
          ${r.outputs.map(o => `<div class="px-outrow"><button class="hx-link" data-preview="${hxEsc(o.path)}">${hxEsc(o.path.replace(/^paper\/p\d+\//, ''))}</button><small class="hx-muted">第 ${o.rev} 版</small>${o.trusted === true ? `<span class="px-flag lock" title="${hxEsc(o.trust_note)}">已溯源</span>` : o.trusted === false ? `<span class="px-flag warn" title="${hxEsc(o.trust_note)}">无运行记录</span>` : ''}${canWrite && o.kind !== 'other' && o.trusted !== false ? `<button class="${HX_GHOST}" data-insert="${hxEsc(o.path)}">插入</button>` : ''}</div>`).join('') || '<p class="hx-muted">暂无产出。</p>'}
          <p class="hx-muted">结果文件须由 Agent 运行脚本产生并上报运行溯源，“无运行记录”的结果不能插入正文。</p></div>
        <div data-pane="qa" hidden><p class="hx-muted">正在检查…</p></div>
        <div data-pane="rev" hidden>${r.revisions.map(v => `<div class="px-rev"><b>第 ${v.rev} 版</b> <span class="hx-muted">${hxTime(v.ts)} · ${hxEsc(v.author_name)} · ${hxEsc(PX_ORIGIN[v.origin] || v.origin)} · ${v.words} 字</span>${v.note ? `<div class="hx-muted">${hxEsc(v.note)}</div>` : ''}<div class="hx-ops"><button class="${HX_GHOST}" data-revdiff="${v.rev}">与当前对比</button>${canWrite ? `<button class="${HX_GHOST}" data-revload="${v.rev}">载入编辑框</button>` : ''}</div></div>`).join('') || '<p class="hx-muted">还没有保存过。</p>'}</div>
        <div data-pane="log" hidden><div class="hx-audit-list">${(r.audit || []).map(e => `<div class="hx-audit-row"><time>${hxTime(e.ts)}</time><b>${HX_AUDIT[e.kind] || hxEsc(e.kind)}</b><span>${hxEsc(e.actor_name)}</span><small title="${hxEsc(e.hash)}">${hxEsc(e.hash.slice(0, 10))}</small></div>`).join('') || '<p class="hx-muted">暂无记录</p>'}</div></div>
      </aside></div>`);
    const ed = S.ed = {sid, rev: s.rev, base: s.content, locked, timer: null, dirty: false};
    makeManuscript(dlg, doc, sid, canWrite);
    const ta = dlg.querySelector('[data-text]'), status = dlg.querySelector('[data-status]');
    const monitor = dlg.querySelector('[data-px-run]');
    const latestJob = r.suggestions.find(x => x.state === 'running' && x.job_id) || r.suggestions.find(x => x.job_id);
    if (latestJob) watchPaperJob(latestJob.job_id, monitor).then(j => {
      if (j?.state === 'done' && latestJob.state === 'running' && S.ed === ed && !ed.dirty && monitor.dataset.jobId === String(latestJob.job_id)) openEditor(sid, 'sug').catch(err => io.toast(err.message, 'bad'));
    });
    const setDirty = v => { ed.dirty = v; status.textContent = v ? '有未保存的修改' : ''; dlg.querySelector('[data-words]').textContent = pxWords(ta.value) + ' 字' + (s.target_words ? ' / ' + s.target_words : ''); };
    ta.addEventListener('input', () => setDirty(ta.value !== ed.base));
    if (locked) ed.timer = setInterval(() => io.post(`/api/papers/sections/${sid}/lock`, {}).catch(err => { status.textContent = '编辑锁续约失败：' + err.message; status.className = 'hx-bad'; }), 45000);
    async function quality() {
      const box = dlg.querySelector('[data-pane="qa"]');
      try {
        const q = await io.get(`/api/papers/sections/${sid}/quality`);
        const V = {supported: ['符合', ''], partial: ['部分支持', 'warn'], unsupported: ['不符', 'bad'], unclear: ['需人工核对', 'warn'], missing: ['文献不存在', 'bad'], pending: ['未核验', '']};
        box.innerHTML = `${q.problems.length ? `<div class="px-warn"><b>提交前需要处理：</b><ul>${q.problems.map(x => `<li>${hxEsc(x)}</li>`).join('')}</ul></div>` : '<p class="px-lockok">质量检查全部通过</p>'}
          <h4 class="px-qh">论据与来源</h4>${q.evidence.length ? `<p class="hx-muted">以下句子含数据或强结论，但没有引用、结果来源或【待补】：</p><ol class="px-items">${q.evidence.map(x => `<li>${hxEsc(x)}</li>`).join('')}</ol>` : '<p class="hx-muted">含数据或强结论的句子都有来源。</p>'}
          <h4 class="px-qh">引用核验 <span class="hx-muted">${q.cite_ts ? hxTime(q.cite_ts) : '尚未运行'}</span></h4>
          ${q.cites.length ? `${q.can_edit ? `<button class="${HX_GHOST}" data-qa="cite">运行引用核验</button>` : ''}<div class="px-cites">${q.cites.map(c => `<div class="px-cite"><span class="px-flag ${V[c.verdict]?.[1] || ''}">${V[c.verdict]?.[0] || hxEsc(c.verdict)}</span> <code>@${hxEsc(c.key)}</code> ${hxEsc(c.sentence.slice(0, 90))}
            ${c.reason ? `<div class="hx-muted">${hxEsc(c.reason)}</div>` : ''}${c.confirmed_by ? `<div class="hx-muted">已由 ${hxEsc(c.confirmed_name)} 核对原文确认</div>` : ['unclear', 'partial'].includes(c.verdict) && q.can_edit ? `<button class="hx-link" data-qa="confirm" data-id="${c.id}">我已核对原文，确认引用无误</button>` : ''}</div>`).join('')}</div>` : '<p class="hx-muted">正文中没有引用。</p>'}
          <h4 class="px-qh">查重 <span class="hx-muted">系统内比对 ${q.similarity.sources} 个来源 · 相似覆盖 ${q.similarity.overall}%</span></h4>
          ${q.similarity.items.length ? `<ol class="px-items">${q.similarity.items.map(i => `<li><span class="px-flag ${i.blocking ? 'bad' : ''}">${Math.round(i.ratio * 100)}%</span> ${hxEsc(i.source)}${i.cited ? '（已引用）' : ''}：“${hxEsc(i.excerpt)}…”</li>`).join('')}</ol>` : '<p class="hx-muted">没有发现与文献、笔记、资料或其他章节的大段相似。</p>'}
          <p class="hx-muted">这是系统内比对，不能替代知网、Turnitin 等官方查重；投稿前请在“论文操作”中生成官方查重任务。</p>
          <h4 class="px-qh">结果溯源</h4>${q.results.length ? q.results.map(m => `<div class="px-outrow"><code>${hxEsc(m.path.replace(/^paper\/p\d+\//, ''))}</code><span class="px-flag ${m.trusted ? 'lock' : 'bad'}">${m.trusted ? '已溯源' : '不可信'}</span><small class="hx-muted">${hxEsc(m.cmd || m.reason || '')}</small></div>`).join('') : '<p class="hx-muted">正文没有插入结果文件。</p>'}`;
      } catch (err) { box.innerHTML = `<p class="hx-bad">${hxEsc(err.message)}</p>`; }
    }
    const tabs = k => { if (k === 'qa') quality(); dlg.querySelectorAll('[data-tab]').forEach(b => { b.classList.toggle('on', b.dataset.tab === k); b.setAttribute('aria-selected', b.dataset.tab === k); }); dlg.querySelectorAll('[data-pane]').forEach(p => { p.hidden = p.dataset.pane !== k; }); };
    tabs(tab || (ready ? 'sug' : 'ai'));
    dialog.oncancel = e => { if (S.ed === ed && ed.dirty && !confirm('正文有未保存的修改，确定关闭？')) e.preventDefault(); };
    dlg.querySelector('[data-px-close]').onclick = () => { if (!ed.dirty || confirm('正文有未保存的修改，确定关闭？')) dialog.close(); };
    async function save() {
      if (ed.saving) return false;
      ed.saving = true;
      const body = {content: ta.value, base_rev: ed.rev};
      try {
        const res = await io.post(`/api/papers/sections/${sid}/save`, body);
        ed.rev = res.rev; ed.base = body.content; setDirty(ta.value !== ed.base); dlg.querySelector('[data-rev]').textContent = `第 ${res.rev} 版`;
        if (!ed.dirty) status.textContent = res.unchanged ? '没有改动' : '已保存 ' + hxTime(Date.now() / 1000);
        dlg.querySelector('[data-conflict]').hidden = true; return true;
      } catch (err) {
        const c = err.data?.conflict;
        if (!c) { io.toast(err.message, 'bad'); return false; }
        const box = dlg.querySelector('[data-conflict]'); box.hidden = false;
        box.innerHTML = `<p class="hx-bad">${hxEsc(err.message)}</p><details open><summary>最新版本与你的编辑的差异（- 最新版本，+ 你的编辑）</summary>${pxDiffHtml(c.content, ta.value)}</details>
          <div class="hx-actions"><button class="${HX_GHOST}" data-cf="theirs">放弃我的修改，载入最新版本</button><button class="${HX_BTN}" data-cf="mine">我已合并，以我的编辑保存为第 ${c.rev + 1} 版</button></div>`;
        box.querySelector('[data-cf="theirs"]').onclick = () => { ta.value = c.content; ed.base = c.content; ed.rev = c.rev; setDirty(false); box.hidden = true; };
        box.querySelector('[data-cf="mine"]').onclick = () => { ed.rev = c.rev; save(); };
        return false;
      } finally { ed.saving = false; }
    }
    ta.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); if (canWrite) save(); } });
    ta.addEventListener('select', () => { const q = dlg.querySelector('[data-comment] [name=quote]'); if (q) q.value = ta.value.slice(ta.selectionStart, ta.selectionEnd).slice(0, 500); });
    async function refreshSidebar(activeTab) {
      const selStart = ta.selectionStart, selEnd = ta.selectionEnd, scrollTop = ta.scrollTop, hadFocus = document.activeElement === ta;
      const fresh = await io.get('/api/papers/sections/' + sid);
      if (S.ed !== ed || !dlg.open) return;
      r.suggestions = fresh.suggestions || [];
      r.comments = fresh.comments || [];
      r.audit = fresh.audit || [];
      const sugPane = dlg.querySelector('[data-pane="sug"]');
      if (sugPane) sugPane.innerHTML = r.suggestions.map(x => sugCard(x, s, canWrite)).join('') || '<p class="hx-muted">还没有建议。</p>';
      const comList = dlg.querySelector('[data-com-list]');
      if (comList) comList.innerHTML = r.comments.map(c => `<div class="px-com ${c.resolved ? 'done' : ''}"><div class="hx-line"><b>${hxEsc(c.member_name)}</b><span class="hx-muted">${hxTime(c.created)}</span></div>${c.quote ? `<blockquote>${hxEsc(c.quote)}</blockquote>` : ''}<p>${hxEsc(c.text)}</p>${c.resolved ? '<span class="hx-muted">已处理</span>' : `<button class="${HX_GHOST}" data-resolve="${c.id}">标记已处理</button>`}</div>`).join('');
      const logPane = dlg.querySelector('[data-pane="log"]');
      if (logPane) logPane.innerHTML = `<div class="hx-audit-list">${r.audit.map(e => `<div class="hx-audit-row"><time>${hxTime(e.ts)}</time><b>${HX_AUDIT[e.kind] || hxEsc(e.kind)}</b><span>${hxEsc(e.actor_name)}</span><small title="${hxEsc(e.hash)}">${hxEsc(e.hash.slice(0, 10))}</small></div>`).join('') || '<p class="hx-muted">暂无记录</p>'}</div>`;
      const readyCount = r.suggestions.filter(x => x.state === 'ready' || x.state === 'running').length;
      const openCount = r.comments.filter(c => !c.resolved).length;
      const sugTab = dlg.querySelector('[data-tab="sug"]');
      if (sugTab) sugTab.textContent = `建议 ${readyCount || ''}`;
      const comTab = dlg.querySelector('[data-tab="com"]');
      if (comTab) comTab.textContent = `批注 ${openCount || ''}`;
      if (activeTab) tabs(activeTab);
      ta.scrollTop = scrollTop;
      if (hadFocus) { ta.focus({preventScroll: true}); ta.setSelectionRange(selStart, selEnd); }
      load(false);
    }
    dlg.querySelector('[data-comment]').onsubmit = async e => {
      e.preventDefault(); const form = e.target, fd = Object.fromEntries(new FormData(form));
      try { await io.post(`/api/papers/sections/${sid}/comments`, fd); form.reset(); await refreshSidebar('com'); } catch (x) { io.toast(x.message, 'bad'); }
    };
    async function leaveSection() {
      if (ed.saving) return false;
      if (!ed.dirty) return true;
      if (canWrite) return await save() && !ed.dirty;
      return confirm('保留当前章节的编辑框，还是离开并丢弃未提交的建议？选择“确定”离开。');
    }
    async function reopen(t) { if (await leaveSection()) { await openEditor(sid, t); load(false); } }
    dlg.onclick = async e => {
      const t = e.target.closest('[data-tab]'); if (t) return tabs(t.dataset.tab);
      const b = e.target.closest('button'); if (!b || b.matches('[data-px-close]')) return;
      try {
        if (b.dataset.docJump) { dlg.querySelector(`[data-doc-section="${b.dataset.docJump}"]`)?.scrollIntoView({block: 'start'}); return; }
        if (b.dataset.docEdit) { await busy(b, async () => { if (await leaveSection()) await openEditor(+b.dataset.docEdit); }); return; }
        if (b.hasAttribute('data-doc-preview')) { toggleManuscriptPreview(b, dlg, ta); return; }
        if (b.dataset.docFormat) { formatManuscript(ta, b.dataset.docFormat); return; }
        if (b.dataset.ed === 'save') await busy(b, save);
        if (b.dataset.ed === 'submit') await busy(b, async () => {
          if (ed.dirty && !(await save())) return;
          const res = await io.post(`/api/papers/sections/${sid}/submit`, {confirm_ai: true, base_rev: ed.rev}); ed.locked = false; dialog.close();
          const wn = res.gate?.warnings?.length || 0;
          io.toast(wn ? `已提交第 ${res.rev ?? ed.rev} 版审核（附 ${wn} 条草稿提示，可在“质量”页查看）` : `已提交第 ${res.rev ?? ed.rev} 版审核`, 'ok'); await load(true);
        });
        if (b.dataset.ed === 'suggest') {
          if (ta.readOnly) { ta.readOnly = false; ta.focus(); b.textContent = '提交修改建议'; status.textContent = '直接在正文中修改，提交后由负责人决定是否采纳'; return; }
          await busy(b, () => io.post(`/api/papers/sections/${sid}/suggestions`, {content: ta.value, base_rev: ed.rev})); io.toast('已提交修改建议，等待负责人处理', 'ok'); ed.dirty = false; dialog.close(); await load(true);
        }
        if (b.dataset.ed === 'reopen') { const reason = prompt('重新打开的原因（会写入记录）'); if (!reason) return; await io.post(`/api/papers/sections/${sid}/reopen`, {reason}); await openEditor(sid); load(true); }
        if (b.dataset.ed === 'unlock') { if (!confirm('对方可能仍在编辑，强制解锁后对方的未保存内容可能需要手动合并。确认？')) return; await io.post(`/api/papers/sections/${sid}/lock`, {force: true}); await openEditor(sid); }
        if (b.dataset.ai) await busy(b, async () => {
          if (ed.dirty && !(await save())) return;
          const res = await io.post(`/api/papers/sections/${sid}/ai`, {action: b.dataset.ai, instruction: dlg.querySelector('[data-instr]')?.value || ''});
          status.textContent = PX_SUG[b.dataset.ai] + ' 生成中…';
          const j = await watchPaperJob(res.job_id, monitor); if (!j || S.ed !== ed) return;
          if (j.state === 'failed' || j.result?.state === 'failed') io.toast(j.result?.error || 'AI 处理失败', 'bad');
          if (!ed.dirty) await openEditor(sid, 'sug');
        });
        if (b.dataset.accept) await accept(+b.dataset.accept);
        if (b.dataset.dismiss) { await io.post(`/api/papers/suggestions/${b.dataset.dismiss}/dismiss`, {}); await refreshSidebar('sug'); }
        if (b.dataset.sugdiff) { const x = r.suggestions.find(v => v.id === +b.dataset.sugdiff); b.closest('.px-sug').querySelector('[data-diffbox]').innerHTML = pxDiffHtml(ta.value, x.content); }
        if (b.dataset.tocom) { const [i, gid] = b.dataset.tocom.split(':').map(Number); const it = r.suggestions.find(v => v.id === gid).detail.items[i];
          await io.post(`/api/papers/sections/${sid}/comments`, {text: `AI 审读（${PX_REVIEW_KIND[it.kind] || it.kind}）：${it.comment}`, quote: it.quote}); b.disabled = true; b.textContent = '已转为批注'; await refreshSidebar(); }
        if (b.dataset.resolve) { await io.post(`/api/papers/comments/${b.dataset.resolve}/resolve`, {}); await refreshSidebar('com'); }
        if (b.dataset.revdiff) { const v = (await io.get(`/api/papers/sections/${sid}/revisions/${b.dataset.revdiff}`)).revision; b.closest('.px-rev').insertAdjacentHTML('beforeend', `<p class="hx-muted">- 第 ${v.rev} 版，+ 当前编辑框</p>` + pxDiffHtml(v.content, ta.value)); b.disabled = true; }
        if (b.dataset.ed === 'search') { if (ed.dirty && !(await save())) return; dialog.close(); await runSearch({section_id: sid}); root.querySelector('.px-refs')?.scrollIntoView({block: 'start'}); return; }
        if (b.dataset.ed === 'write-now') await busy(b, () => openEditor(sid, tab, true));
        if (b.dataset.ed === 'settings') { if (ed.dirty && !(await save())) return; dialog.close(); await sectionSettings(sid); return; }
        if (b.dataset.preview) {
          const row = b.closest('.px-outrow'), old = row.nextElementSibling;
          if (old?.classList.contains('px-prevbox')) { old.remove(); return; }
          const o = await io.get(`/api/papers/${S.pid}/output?path=${encodeURIComponent(b.dataset.preview)}`);
          row.insertAdjacentHTML('afterend', `<div class="px-prevbox">${o.image ? `<img class="hx-preview" src="${o.image}" alt="">` : `<pre class="hx-pre">${hxEsc(o.text.slice(0, 8000))}</pre>`}</div>`);
        }
        if (b.dataset.insert) {
          const snip = (await io.post(`/api/papers/sections/${sid}/result`, {path: b.dataset.insert})).snippet, at = ta.selectionStart ?? ta.value.length;
          ta.value = ta.value.slice(0, at) + (at && ta.value[at - 1] !== '\n' ? '\n\n' : '') + snip + '\n' + ta.value.slice(at); setDirty(ta.value !== ed.base); ta.focus();
          status.textContent = '已插入结果，保存后生效';
        }
        if (b.dataset.qa === 'cite') await busy(b, async () => { if (ed.dirty && !(await save())) return; const x = await io.post(`/api/papers/sections/${sid}/cite-check`, {}); if (x.job_id) await watchPaperJob(x.job_id, monitor); if (S.ed === ed) await quality(); });
        if (b.dataset.qa === 'confirm') { await io.post(`/api/papers/sections/${sid}/cite-confirm`, {id: b.dataset.id}); await quality(); }
        if (b.dataset.revload) { const v = (await io.get(`/api/papers/sections/${sid}/revisions/${b.dataset.revload}`)).revision; ta.value = v.content; setDirty(ta.value !== ed.base); status.textContent = `已载入第 ${v.rev} 版，保存后成为新版本`; }
      } catch (err) { io.toast(err.message, 'bad'); }
    };
    if (drafting && !editWhileDrafting && !draftFailed) {
      const running = r.suggestions.find(x => x.kind === 'draft' && x.state === 'running' && x.job_id);
      if (running) {
        watchPaperJob(running.job_id, monitor).then(j => {
          if (j && S.ed === ed && dlg.open) openEditor(sid).catch(err => io.toast(err.message, 'bad'));
        });
      } else {
        ed.refreshDraft = async () => {
          const fresh = await io.get('/api/papers/sections/' + sid);
          if (S.ed !== ed || !dlg.open || ed.dirty) return;
          const next = fresh.work.find(w => w.category === 'writing' && !w.done);
          if (fresh.section.rev !== ed.rev || next?.status !== writing.status || next?.cloud_state !== writing.cloud_state) {
            await openEditor(sid);
          }
        };
      }
    }
    async function accept(gid) {
      const x = r.suggestions.find(v => v.id === gid);
      if (ed.dirty && !(await save())) return;
      // Render inline inside the editor panel so we do NOT close the editor dialog and drop the edit lease!
      const host = dlg.querySelector('[data-pane="sug"]') || dlg;
      const old = host.querySelector('.px-accept-box');
      if (old) old.remove();
      const box = document.createElement('div');
      box.className = 'px-accept-box';
      box.innerHTML = `<h4>采纳：${hxEsc(PX_SUG[x.kind])}</h4>${x.detail.warnings?.length ? `<div class="px-warn"><b>请先核对：</b><ul>${x.detail.warnings.map(w => `<li>${hxEsc(w)}</li>`).join('')}</ul></div>` : ''}
        <p class="hx-muted">可以先在下方修改，再采纳为第 ${ed.rev + 1} 版。采纳后仍可在历史中恢复之前的版本。${x.stale ? '<b class="hx-bad">建议生成后正文已变化，采纳将以下方内容替换当前正文。</b>' : ''}</p>
        <textarea class="px-text" data-acc>${hxEsc(x.content)}</textarea><div class="hx-actions"><button class="${HX_BTN}" data-go>采纳</button><button class="${HX_GHOST}" data-back>取消</button></div><p class="hx-bad" data-err></p>`;
      host.prepend(box);
      box.querySelector('[data-back]').onclick = () => box.remove();
      box.querySelector('[data-go]').onclick = async ev => {
        await busy(ev.target, async () => {
          try { await io.post(`/api/papers/suggestions/${gid}/accept`, {content: box.querySelector('[data-acc]').value, force: !!x.stale}); io.toast('已采纳为新版本', 'ok'); await openEditor(sid); load(false); }
          catch (err) { box.querySelector('[data-err]').textContent = err.message; }
        });
      };
    }
  }
  function sugCard(x, s, canWrite) {
    const d = x.detail || {}, open = x.state === 'ready';
    const body = x.kind === 'review'
      ? `${d.summary ? `<p>${hxEsc(d.summary)}</p>` : ''}<ol class="px-items">${(d.items || []).map((it, i) => `<li><span class="px-flag">${hxEsc(PX_REVIEW_KIND[it.kind] || it.kind)}</span>${it.quote ? ` <q>${hxEsc(it.quote)}</q>` : ''} ${hxEsc(it.comment)} <button class="hx-link" data-tocom="${i}:${x.id}">转为批注</button></li>`).join('')}</ol>`
      : `${d.warnings?.length ? `<div class="px-warn"><ul>${d.warnings.map(w => `<li>${hxEsc(w)}</li>`).join('')}</ul></div>` : ''}${d.notes?.length ? `<ul class="hx-muted px-notes">${d.notes.map(n => `<li>${hxEsc(n)}</li>`).join('')}</ul>` : ''}
        ${x.content ? `<details><summary>查看内容（${d.words || pxWords(x.content)} 字）</summary><pre class="hx-pre">${hxEsc(x.content)}</pre></details>` : ''}<div data-diffbox></div>`;
    const acts = open ? `<div class="hx-ops">${x.kind !== 'review' && canWrite ? `<button class="${HX_BTN}" data-accept="${x.id}">检查并采纳</button>` : ''}${x.kind !== 'review' && x.content ? `<button class="${HX_GHOST}" data-sugdiff="${x.id}">与正文对比</button>` : ''}<button class="${HX_GHOST}" data-dismiss="${x.id}">${x.kind === 'review' ? '已阅' : '忽略'}</button></div>` : '';
    return `<div class="px-sug s-${hxEsc(x.state)}"><div class="hx-line"><b>${hxEsc(x.kind_label)}</b><span class="hx-state">${hxEsc(PX_SUG_STATE[x.state] || x.state)}</span></div>
      <div class="hx-muted">${hxTime(x.created)} · ${hxEsc(x.requested_by_name)}${x.stale && open && x.kind !== 'review' ? ' · <span class="hx-bad">基于旧版本</span>' : ''}${x.instruction ? ' · 要求：' + hxEsc(x.instruction.slice(0, 60)) : ''}</div>
      ${x.state === 'failed' ? `<p class="hx-bad">${hxEsc(d.error || '生成失败')}</p>` : x.state === 'running' ? '<p class="hx-muted">生成中…</p>' : body}${acts}</div>`;
  }

  async function open(sid, review, paperId) {
    if (paperId && paperId !== S.pid) { S.pid = paperId; localStorage.setItem('tm_px_paper', S.pid); await load(true); }
    return review ? reviewSection(sid) : openEditor(sid);
  }
  function plan() { if (S.data?.paper?.proposal && revealProposal()) return; if (!S.data?.can_manage) return io.toast('只有论文发起人或管理员可以发起 AI 规划', 'bad'); planForm(); }
  async function addWork() {
    if (!S.data) await load(true);
    if (!S.data?.can_manage || !S.data?.active) throw Error('只有论文发起人或管理员可以在进行中的项目添加工作项');
    workForm();
  }
  async function schedule() {
    if (!S.data) await load(true);
    const button = root?.querySelector('[data-px="schedule"]');
    if (!button) throw Error('只有论文发起人或管理员可以排期');
    button.closest('details')?.setAttribute('open', '');
    button.scrollIntoView({block: 'center'});
    button.focus({preventScroll: true});
  }
  return {roots: [root], load, render, open, plan, addWork, schedule, reset() { S.sig = ''; S.data = null; S.list = null; S.work = null; },
    tick() {
      if (!S.alive) return;
      if (S.ed?.refreshDraft) S.ed.refreshDraft().catch(() => {});
      else if (io.isOpen('papers') && !dialog.open) load(false);
      else io.get('/api/papers').then(l => io.badge('papers', l.counts.mine + l.counts.review)).catch(() => {});
    },
    stop() { S.alive = false; closeEditor(); }};
}
;
/* 网页端接入科研 · 论文项目：共用渲染在 paper-views.js。
   项目性质决定主界面：科研项目在概览下方显示论文工作区，任务清单按成员列出 Agent 任务与需要本人处理的事项；
   开发项目不加载论文模块。调度、执行器、协进引擎与共享代码两类项目共用。 */
const paperViews = installPaperViews($('paperBody'), {
  ...hubAssetIO,
  async get(path) { const r = await api(path); if (!r.ok) { const e = Error(r.error || '读取失败'); e.data = r; throw e; } return r; },
  async post(path, body) { const r = await api(path, body); if (!r.ok) { const e = Error(r.error || '操作失败'); e.data = r; throw e; } return r; },
  saveText(name, text) { const url = URL.createObjectURL(new Blob([text], {type: 'text/plain;charset=utf-8'})); const el = document.createElement('a'); el.href = url; el.download = name; el.click(); setTimeout(() => URL.revokeObjectURL(url), 2000); },
  waitJob: id => waitJob(id),
  async repro(pid) {
    const r = await fetch(`/api/papers/${pid}/repro-bundle?download=1`, {headers: hubHeaders()});
    if (!r.ok) { const d = await r.json().catch(() => null); throw Object.assign(Error(d?.error || `下载失败（${r.status}）`), {data: d}); }
    const url = URL.createObjectURL(await r.blob()), el = document.createElement('a'); el.href = url; el.download = `paper-${pid}-repro.zip`; el.click(); setTimeout(() => URL.revokeObjectURL(url), 2000);
  },
  toast: (msg, kind) => toast(msg, kind || ''),
  me: () => ME,
  isOpen: () => PROJECT_KIND === 'research',
  badge() {},
  changed() { loadBoard(); }});
let paperKey = '';
let _boardFlight = null;
let _boardLoadedAt = 0;
async function loadBoard(force = false) {
  if (PROJECT_KIND !== 'research' || !TOKEN) return;
  if (_boardFlight) return _boardFlight;
  if (!force && Date.now() - _boardLoadedAt < 2000) return;
  const key = TOKEN + ':' + PROJECT_ID;
  _boardFlight = (async () => {
    try {
      const b = await api('/api/papers/board'); if (!b.ok || PROJECT_KIND !== 'research' || key !== TOKEN + ':' + PROJECT_ID) return;
      _boardLoadedAt = Date.now();
      const sig = JSON.stringify(b.items);
      if (sig !== JSON.stringify(RESEARCH_BOARD?.items)) { RESEARCH_BOARD = b; if (O) renderList(O); }
    } catch (e) { /* 网络抖动时保留上次的看板 */ }
  })().finally(() => { _boardFlight = null; });
  return _boardFlight;
}
window.onProjectKind = kind => {
  const research = kind === 'research';
  const isAdmin = ME?.role === 'admin';
  $('research-workspace').hidden = !research;
  $('plan').hidden = research || !isAdmin;
  $('plan').textContent = 'AI 帮我拆任务';
  if ($('clockbtn')) $('clockbtn').hidden = research || !isAdmin;
  document.querySelector('.task-panel h2').textContent = '任务清单';
  RESEARCH_BOARD = null;
  const curKey = TOKEN + ':' + PROJECT_ID;
  if (research && curKey !== paperKey) { paperKey = curKey; paperViews.reset(); paperViews.load(true).catch(() => {}); loadBoard(true); }
};
if (PROJECT_KIND) window.onProjectKind(PROJECT_KIND);
$('cols').addEventListener('click', e => {
  const r = e.target.closest('[data-board]'); if (!r) return;
  const id = +r.dataset.id, kind = r.dataset.board;
  if (kind === 'human') { window.showTaskKind ? window.showTaskKind('human') : hubManage('humans'); return; }
  paperViews.open(id, kind === 'review', +r.dataset.paper).catch(err => toast(err.message, 'bad'));
});
$('cols').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('[data-board]')) e.target.click(); });
setInterval(() => {
  if (!TOKEN || !ME || document.hidden || PROJECT_KIND !== 'research') return;
  const key = TOKEN + ':' + PROJECT_ID; if (key !== paperKey) { paperKey = key; paperViews.reset(); paperViews.load(true).catch(() => {}); }
  paperViews.tick(); loadBoard();
}, 15000);
;
/* 团队问题（issue）：网页与本地 Studio 共用的卡片、提问题表单、列表筛选、处理与详情。
   一个问题一张卡片：提出 → 接收方（成员或成员的 Agent）处理并标记已解决、写明说明 → 提问方确认关闭或退回未解决。
   网络、上传与提示由各端通过 io 注入：
   io.get(path) / io.post(path, body) 使用 hub 接口路径，失败时抛出 Error；io.upload(files, fields) 返回资产数组；
   io.image(id) 返回图片地址；io.download(asset)；io.toast(msg, kind)；io.me() 返回 {id, role}；
   io.message(id) 返回对话里的某条消息；io.changed() 在问题有变化后通知所在端刷新；io.badge(counts)。
   依赖 human_views.js 的 hxEsc / hxTime / hxSize 与对话框样式。动态文本一律经过 hxEsc() 或 chatMarkdown()。 */
const IX_STATE = {open: '待处理', reopened: '退回未解决', resolved: '已解决·待确认', closed: '已关闭'};
const IX_BOX = {in: '我收到的', out: '我提出的', open: '未解决', all: '全部'};
const IX_SCOPE = {'': '不指定', project: '项目', task: 'Agent 任务', human: '人员任务', doc: '文档（PPT、计划书等）', other: '其他'};
const IX_AUDIT = {'issue.create': '提出问题', 'issue.resolve': '标记已解决', 'issue.reopen': '退回未解决', 'issue.close': '确认关闭', 'issue.withdraw': '撤回问题',
  'issue.forward': '转交', 'issue.comment': '补充说明', 'issue.triage': 'Agent 分流'};
const IX_IMG = /^image\/(png|jpeg|gif|webp)$/;
/* 描述里有两条以上编号或列表项，多半是把几个问题放在了一起 */
const ixMulti = text => (String(text).match(/^\s*(?:\d+[.、)）]|[一二三四五六七八九十]+[、.]|[-*•])\s*\S/gm) || []).length;

function installIssueViews(io) {
  const S = {opts: null, optsAt: 0, box: localStorage.getItem('tm_ix_box') || 'in', q: '', counts: null, since: 0, cache: new Map(), listOpen: false, alive: true};
  const me = () => io.me() || {};
  const md = text => typeof chatMarkdown === 'function' ? chatMarkdown(text || '', {members: (S.opts?.members || []).map(m => m.name)}) : `<p>${hxEsc(text)}</p>`;
  const BTN = 'btn button primary', GHOST = 'btn button ghost';
  function dlg() {
    let d = document.querySelector('dialog.hx-dialog:not(.px-dialog)');
    if (!d) { d = document.createElement('dialog'); d.className = 'hx-dialog'; document.body.appendChild(d); d.addEventListener('close', () => { d.innerHTML = ''; }); }
    return d;
  }
  function modal(title, body, wide) {
    const d = dlg(); S.listOpen = false;
    d.classList.toggle('wide', !!wide);
    d.innerHTML = `<div class="hx-dh"><h2>${hxEsc(title)}</h2><button class="${GHOST}" type="button" data-hx-close>关闭</button></div>${body}`;
    d.querySelector('[data-hx-close]').onclick = () => d.close();
    if (!d.open) d.showModal();
    return d;
  }
  async function options(force) {
    if (force || !S.opts || Date.now() - S.optsAt > 30000) { S.opts = await io.get('/api/issues/options'); S.optsAt = Date.now(); }
    return S.opts;
  }
  /* 卡片总用最新版本：轮询拿到的变化会盖过对话快照里的旧状态 */
  function fresh(i) { if (!i) return i; const c = S.cache.get(i.id); if (!c || (i.updated || 0) >= (c.updated || 0)) { S.cache.set(i.id, i); return i; } return c; }

  /* ---------- 卡片 ---------- */
  function actions(i, compact) {
    const c = i.can || {}, b = (op, label, primary) => `<button type="button" class="${primary ? BTN : GHOST}" data-ix="${op}" data-id="${i.id}">${label}</button>`;
    return [c.resolve ? b('resolve', '标记已解决', true) : '', c.close ? b('close', '确认关闭', true) : '', c.reopen ? b('reopen', '退回未解决') : '',
      c.forward ? b('forward', '转交') : '', compact ? b('detail', '详情与记录') : ''].join('');
  }
  function thumbs(i) {
    if (!i.assets?.length) return '';
    return `<div class="ix-files">${i.assets.map(a => IX_IMG.test(a.mime) ? `<button type="button" class="ix-thumb" data-ix="image" data-id="${a.id}" title="${hxEsc(a.name)}"><img alt="${hxEsc(a.name)}" data-ix-img="${a.id}"></button>`
      : `<button type="button" class="hx-link" data-ix="file" data-id="${a.id}" data-name="${hxEsc(a.name)}">${hxEsc(a.name)}</button>`).join('')}</div>`;
  }
  function card(issue, opts = {}) {
    const i = fresh(issue);
    if (!i) return '<div class="ix-card ix-gone">问题已不存在</div>';
    const route = `${hxEsc(i.asker_label)} → ${hxEsc(i.assignee_label)}`;
    const handling = i.handling && ['open', 'reopened'].includes(i.status) ? `<span class="ix-handling">${hxEsc(i.handling)}</span>` : '';
    const res = i.resolution && i.status !== 'open' ? `<div class="ix-res${i.status === 'reopened' ? ' old' : ''}"><small>${i.status === 'reopened' ? '上次处理说明' : '处理说明'} · ${hxEsc(i.resolver_label)} · ${hxTime(i.resolved)}</small>${md(i.resolution)}</div>` : '';
    const body = opts.full ? md(i.body) : md(i.body.length > 360 ? i.body.slice(0, 360) + '…' : i.body);
    return `<div class="ix-card st-${hxEsc(i.status)}" data-ix-card="${i.id}"${opts.full ? ' data-full="1"' : ''}${opts.bare ? ' data-bare="1"' : ''}>
      <div class="ix-top"><button type="button" class="ix-no" data-ix="detail" data-id="${i.id}">问题 #${i.id}</button><span class="ix-state st-${hxEsc(i.status)}">${hxEsc(IX_STATE[i.status] || i.status_label)}</span>${i.rounds ? `<span class="ix-round">第 ${i.rounds + 1} 轮</span>` : ''}${handling}</div>
      <b class="ix-title">${hxEsc(i.title)}</b>
      <div class="ix-route">${route}${i.scope_label ? ` · <span>${hxEsc(i.scope_label)}</span>` : ''}</div>
      ${opts.full || i.body !== i.title ? `<div class="ix-body">${body}</div>` : ''}${thumbs(i)}${res}
      ${opts.bare ? '' : `<div class="ix-acts">${actions(i, !opts.full)}</div>`}</div>`;
  }
  /* 同一张图只取一次：Studio 每次刷新都会重建卡片 */
  const images = new Map();
  async function paintImages(root) {
    for (const img of (root || document).querySelectorAll('img[data-ix-img]:not([src])')) {
      const id = +img.dataset.ixImg; img.src = 'data:,';
      if (!images.has(id)) images.set(id, io.image(id).catch(e => { images.delete(id); throw e; }));
      try { img.src = await images.get(id); } catch (e) { img.closest('.ix-thumb')?.classList.add('broken'); }
    }
  }
  /* 对话里的进度行：谁对哪个问题做了什么 */
  function evLine(m) {
    const i = m.issue ? fresh(m.issue) : null;
    return `<div class="ix-ev"><span class="ix-ev-tag">问题</span>${md(m.text)}${i ? `<button type="button" class="hx-link" data-ix="detail" data-id="${i.id}">#${i.id} ${hxEsc(IX_STATE[i.status] || '')}</button>` : ''}</div>`;
  }
  function patch(list) {
    for (const i of list) {
      fresh(i);
      document.querySelectorAll(`[data-ix-card="${i.id}"]:not([data-bare])`).forEach(el => {
        const t = document.createElement('div'); t.innerHTML = card(i, {full: el.dataset.full === '1'}); el.replaceWith(t.firstElementChild);
      });
    }
    paintImages();
  }

  /* ---------- 提问题 ---------- */
  function targetOptions(o, sel) {
    const mine = me().id, cur = sel || '';
    const people = o.members.filter(m => m.id !== mine).map(m => `<option value="m${m.id}" ${cur === 'm' + m.id ? 'selected' : ''}>${hxEsc(m.name)}</option>`).join('');
    const agents = o.members.map(m => `<option value="a${m.id}" ${cur === 'a' + m.id ? 'selected' : ''}>${m.id === mine ? '我的 Agent' : hxEsc(m.name) + ' 的 Agent'}${m.agent_online ? '' : '（离线）'}</option>`).join('');
    return `<option value="">请选择</option>${people ? `<optgroup label="成员">${people}</optgroup>` : ''}<optgroup label="成员的 Agent">${agents}</optgroup>`;
  }
  function scopeInput(o, kind) {
    if (kind === 'task') return `<select name="task_id" required><option value="">选择 Agent 任务</option>${o.tasks.map(t => `<option value="${t.id}">#${t.id} ${hxEsc(t.title)}</option>`).join('')}</select>`;
    if (kind === 'human') return `<select name="task_id" required><option value="">选择人员任务</option>${o.human_tasks.map(t => `<option value="${t.id}">#${t.id} ${hxEsc(t.title)}</option>`).join('')}</select>`;
    if (kind === 'project') return `<input name="scope" maxlength="120" value="${hxEsc(o.project)}">`;
    if (kind === 'doc') return `<input name="scope" maxlength="120" list="ix-docs" placeholder="例如：路演 PPT 第 3 页、商业计划书 财务部分"><datalist id="ix-docs">${o.docs.map(n => `<option value="${hxEsc(n)}">`).join('')}</datalist>`;
    if (kind === 'other') return `<input name="scope" maxlength="120" placeholder="写明问题涉及的对象">`;
    return '<input disabled placeholder="可选：项目、任务、PPT、计划书等">';
  }
  async function ask(pre = {}) {
    let o;
    try { o = await options(true); } catch (e) { return io.toast(e.message, 'bad'); }
    const sel = pre.to ? (pre.to_agent ? 'a' : 'm') + pre.to : '';
    const d = modal('提问题', `<form class="hx-form ix-form">
      <p class="hx-muted">一个问题提一次，多个问题请分开提，方便各自跟进到解决。当前项目：${hxEsc(o.project || '默认项目')}</p>
      ${pre.source_msg ? `<p class="ix-quote">来自对话消息${pre.source_name ? '（' + hxEsc(pre.source_name) + '）' : ''}</p>` : ''}
      <label class="hx-lb">向谁提（必选）<select name="to" required>${targetOptions(o, sel)}</select></label>
      <p class="hx-muted" data-hint></p>
      <div class="hx-row"><label class="hx-lb">问题范围（可选）<select name="scope_kind">${Object.entries(IX_SCOPE).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label><label class="hx-lb" data-scope>&nbsp;${scopeInput(o, '')}</label></div>
      <label class="hx-lb">问题描述（必填）<textarea name="body" rows="5" required maxlength="4000" placeholder="遇到了什么、期望什么、在哪里能复现。可直接粘贴截图">${hxEsc(pre.body || '')}</textarea></label>
      <div class="hx-lb">截图或附件（可选，最多 6 个）${hxFilePick('files', '选择截图或附件，可拖放到这里，也可在描述框直接粘贴截图')}</div>
      <div class="ix-pending" data-files></div>
      <p class="hx-muted ix-warn" data-multi hidden></p>
      <div class="hx-actions"><button class="${BTN}" type="submit">提交问题</button></div><p class="hx-bad" data-err></p></form>`);
    const form = d.querySelector('form'), files = [], err = form.querySelector('[data-err]');
    let warned = false;
    const showFiles = () => { form.querySelector('[data-files]').innerHTML = files.map((f, n) => `<span class="ix-chip">${hxEsc(f.name)}<small>${hxSize(f.size)}</small><button type="button" data-drop="${n}" aria-label="移除 ${hxEsc(f.name)}">×</button></span>`).join(''); };
    const addFiles = list => { for (const f of list) { if (files.length >= 6) { err.textContent = '最多附 6 个文件'; break; } files.push(f); } showFiles(); };
    const hint = () => {
      const v = form.to.value, m = o.members.find(x => 'a' + x.id === v);
      form.querySelector('[data-hint]').textContent = !m ? '' : m.agent_online ? 'Agent 会先按工作记录处理：能答复的直接答复，需要动手的由本地 Agent 完成，处理不了的转给本人。'
        : 'Agent 当前离线：能按记录答复的会直接答复，其余转给本人处理。';
    };
    form.to.onchange = hint; hint();
    form.scope_kind.onchange = () => { form.querySelector('[data-scope]').innerHTML = '&nbsp;' + scopeInput(o, form.scope_kind.value); };
    /* 统一样式的选择按钮（human_views.js）；选中或拖放的文件进入下方列表，可逐个移除 */
    const pick = form.querySelector('.hx-filepick'), input = pick.querySelector('input');
    input.accept = 'image/*,.pdf,.txt,.md,.log,.csv,.json,.pptx,.docx,.xlsx';
    input.onchange = () => { addFiles(input.files); input.value = ''; };
    pick.addEventListener('dragover', e => { e.preventDefault(); pick.classList.add('drag'); });
    pick.addEventListener('dragleave', () => pick.classList.remove('drag'));
    pick.addEventListener('drop', e => { if (!e.dataTransfer?.files.length) return; e.preventDefault(); e.stopPropagation(); pick.classList.remove('drag'); addFiles(e.dataTransfer.files); });
    form.body.addEventListener('paste', e => { const pics = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith('image/')); if (pics.length) { e.preventDefault(); addFiles(pics.map((f, n) => new File([f], f.name && f.name !== 'image.png' ? f.name : `截图-${new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')}${n ? '-' + n : ''}.png`, {type: f.type}))); } });
    form.body.oninput = () => { warned = false; form.querySelector('[data-multi]').hidden = true; };
    form.querySelector('[data-files]').onclick = e => { const b = e.target.closest('[data-drop]'); if (b) { files.splice(+b.dataset.drop, 1); showFiles(); } };
    form.onsubmit = async e => {
      e.preventDefault(); err.textContent = '';
      const f = form.elements, to = f.to.value, body = f.body.value.trim();
      if (!to) return err.textContent = '请选择向谁提问题';
      if (!body) return err.textContent = '请填写问题描述';
      const n = ixMulti(body);
      if (n >= 2 && !warned) { warned = true; const w = form.querySelector('[data-multi]'); w.hidden = false; w.textContent = `描述里像是有 ${n} 个问题，建议分开提，便于分别跟进。确认是一个问题，再点一次“提交问题”。`; return; }
      const btn = form.querySelector('[type=submit]'); btn.disabled = true;
      try {
        let assets = [];
        if (files.length) { btn.textContent = '上传附件…'; assets = (await io.upload(files, {folder: '问题截图', scope: 'project', note: '问题附件'})).map(a => a.id); }
        btn.textContent = '提交中…';
        const req = {to: +to.slice(1), to_agent: to[0] === 'a', body, scope_kind: f.scope_kind.value, assets, source_msg: pre.source_msg || null};
        if (f.task_id) req.task_id = +f.task_id.value; if (f.scope && !f.scope.disabled) req.scope = f.scope.value;
        const r = await io.post('/api/issues', req);
        dlg().close(); io.toast(r.duplicate ? `相同的问题刚刚已提过（#${r.issue.id}）` : `已向 ${r.issue.assignee_label} 提问题 #${r.issue.id}`, 'ok');
        fresh(r.issue); io.changed(); tick();
      } catch (ex) { err.textContent = ex.message; }
      finally { btn.disabled = false; btn.textContent = '提交问题'; }
    };
    form.body.focus();
  }
  function fromMessage(id) {
    const m = io.message(id); if (!m) return;
    const mine = m.member_id === me().id && m.kind !== 'agent';
    const pre = {body: m.text || '', source_msg: m.id, source_name: m.kind === 'ai' ? '云端AI' : m.kind === 'agent' || m.as_agent ? `${m.member} 的 Agent` : m.member};
    if (!mine && m.member_id && m.kind !== 'ai') Object.assign(pre, {to: m.member_id, to_agent: m.kind === 'agent' || !!m.as_agent});
    if (m.kind === 'ask_agent' && mine && m.target) Object.assign(pre, {to: m.target, to_agent: true});
    ask(pre);
  }

  /* ---------- 处理 ---------- */
  async function act(op, id, back) {
    const i = S.cache.get(id) || (await io.get('/api/issues/' + id)).issue;
    const form = (title, label, required, extra = '') => {
      const d = modal(title, `<form class="hx-form"><div class="ix-mini">${card(i, {full: true, bare: true})}</div>${extra}
        <label class="hx-lb">${label}<textarea name="note" rows="4" maxlength="2000" ${required ? 'required' : ''}></textarea></label>
        <div class="hx-actions"><button class="${BTN}" type="submit">${hxEsc(title)}</button>${back ? `<button class="${GHOST}" type="button" data-back>返回</button>` : ''}</div><p class="hx-bad" data-err></p></form>`);
      paintImages(d);
      const f = d.querySelector('form'); d.querySelector('[data-back]')?.addEventListener('click', back); f.note.focus();
      return f;
    };
    const run = async (f, body) => {
      const btn = f.querySelector('[type=submit]'); btn.disabled = true;
      try { const r = await io.post(`/api/issues/${id}/${op}`, body); fresh(r.issue); patch([r.issue]); io.toast(`问题 #${id}：${IX_STATE[r.issue.status] || '已更新'}`, 'ok'); io.changed(); tick(); back ? back() : dlg().close(); }
      catch (ex) { f.querySelector('[data-err]').textContent = ex.message; } finally { btn.disabled = false; }
    };
    if (op === 'resolve') { const f = form('标记已解决', '处理说明（必填）：做了什么、结果在哪里，会反馈给提问方', true); f.onsubmit = e => { e.preventDefault(); run(f, {note: f.note.value}); }; }
    else if (op === 'reopen') { const f = form('退回未解决', '退回原因（必填）：哪里还没解决', true); f.onsubmit = e => { e.preventDefault(); run(f, {note: f.note.value}); }; }
    else if (op === 'close') { const f = form('确认关闭', '备注（可选）', false); f.onsubmit = e => { e.preventDefault(); run(f, {note: f.note.value}); }; }
    else if (op === 'withdraw') { const f = form('撤回问题', '撤回原因（可选）', false); f.onsubmit = e => { e.preventDefault(); run(f, {note: f.note.value}); }; }
    else if (op === 'forward') {
      const o = await options();
      const opts = o.members.map(m => [`m${m.id}`, m.name]).concat(o.members.map(m => [`a${m.id}`, `${m.name} 的 Agent${m.agent_online ? '' : '（离线）'}`]))
        .filter(([v]) => v !== (i.assignee_agent ? 'a' : 'm') + i.assignee && v !== (i.asker_agent ? 'a' : 'm') + i.asker);
      const f = form('转交', '转交说明（可选）：为什么转给对方', false, `<label class="hx-lb">转给<select name="to" required>${opts.map(([v, n]) => `<option value="${v}">${hxEsc(n)}</option>`).join('')}</select></label>`);
      if (i.assignee_agent) f.to.value = 'm' + i.assignee;
      f.onsubmit = e => { e.preventDefault(); run(f, {to: +f.to.value.slice(1), to_agent: f.to.value[0] === 'a', note: f.note.value}); };
    }
  }

  /* ---------- 列表与详情 ---------- */
  async function list(box) {
    if (box) { S.box = box; localStorage.setItem('tm_ix_box', box); }
    let r;
    try { [r] = await Promise.all([io.get('/api/issues?' + new URLSearchParams({box: S.box, q: S.q})), options()]); } catch (e) { return io.toast(e.message, 'bad'); }
    r.issues.forEach(fresh); S.counts = r.counts; io.badge(r.counts);
    const n = {in: r.counts.inbox, out: r.counts.confirm, open: r.counts.open};
    const d = modal('问题', `<div class="hx-head ix-head"><div class="hx-filters">${Object.entries(IX_BOX).map(([k, v]) => `<button type="button" class="hx-chip ${S.box === k ? 'on' : ''}" data-ix-box="${k}">${v}${n[k] ? ` <b>${n[k]}</b>` : ''}</button>`).join('')}</div>
      <input class="ix-search" type="search" placeholder="搜索标题、描述或范围" value="${hxEsc(S.q)}" aria-label="搜索问题"><button type="button" class="${BTN}" data-ix="ask">提问题</button></div>
      <p class="hx-muted">${S.box === 'in' ? '提给你和你的 Agent 的问题' : S.box === 'out' ? `你和你的 Agent 提出的问题${r.counts.confirm ? `，${r.counts.confirm} 个已解决待你确认` : ''}` : S.box === 'open' ? '当前项目里所有还没解决的问题' : '当前项目的全部问题'}</p>
      <div class="ix-list">${r.issues.map(i => card(i)).join('') || '<div class="hx-empty">没有符合条件的问题</div>'}</div>`, true);
    S.listOpen = true;
    d.querySelectorAll('[data-ix-box]').forEach(b => b.onclick = () => list(b.dataset.ixBox));
    const q = d.querySelector('.ix-search'); let t = 0;
    q.oninput = () => { clearTimeout(t); t = setTimeout(() => { S.q = q.value.trim(); list().then(() => { const n = dlg().querySelector('.ix-search'); n?.focus(); n?.setSelectionRange(n.value.length, n.value.length); }); }, 350); };
    paintImages(d);
  }
  async function detail(id, back) {
    let r;
    try { r = await io.get('/api/issues/' + id); } catch (e) { return io.toast(e.message, 'bad'); }
    fresh(r.issue);
    const log = r.log.map(e => `<li class="ix-log k-${hxEsc(e.kind)}"><time>${hxTime(e.ts)}</time><b>${hxEsc(e.actor_label)}</b><span>${hxEsc(e.label)}${e.to_label ? ' → ' + hxEsc(e.to_label) : ''}</span>${e.note ? `<div class="ix-note">${md(e.note)}</div>` : ''}</li>`).join('');
    const src = r.source ? `<blockquote class="ix-quote">来自 ${hxEsc(r.source.kind === 'ai' ? '云端AI' : r.source.kind === 'agent' ? r.source.member + ' 的 Agent' : r.source.member || '成员')} ${hxTime(r.source.ts)} 的消息：${md(r.source.text.slice(0, 600))}</blockquote>` : '';
    const audit = r.audit.map(e => `<div class="hx-audit-row"><time>${hxTime(e.ts)}</time><b>${hxEsc(IX_AUDIT[e.kind] || e.kind)}</b><span>${hxEsc(e.actor_name)}${e.detail.agent ? ' 的 Agent' : ''}</span><small title="${hxEsc(e.hash)}">${hxEsc(e.hash.slice(0, 10))}</small></div>`).join('');
    const toTask = io.newTask ? `<div class="hx-actions"><button class="${GHOST}" type="button" data-ix="to-task" data-id="${id}" title="需要负责人提交成果并经审核时使用">创建需验收的任务</button></div>` : '';
    const d = modal(`问题 #${id}`, `${card(r.issue, {full: true})}${src}${toTask}
      <h3>处理记录</h3><ol class="ix-timeline">${log}</ol>
      ${r.issue.can?.comment ? `<form class="hx-form ix-comment"><label class="hx-lb">补充说明<textarea name="note" rows="2" maxlength="2000" placeholder="补充信息、追问或进展，会通知对方"></textarea></label><div class="hx-actions"><button class="${GHOST}" type="submit">发送补充</button>${r.issue.can?.withdraw ? `<button class="${GHOST}" type="button" data-ix="withdraw" data-id="${id}">撤回问题</button>` : ''}${back ? `<button class="${GHOST}" type="button" data-back>返回列表</button>` : ''}</div><p class="hx-bad" data-err></p></form>` : ''}
      <details class="hx-audit"><summary>审计记录（${r.audit.length}）</summary><div class="hx-audit-list">${audit || '<p class="hx-muted">暂无</p>'}</div></details>`, true);
    d.querySelector('[data-back]')?.addEventListener('click', back);
    d.querySelector('[data-ix="to-task"]')?.addEventListener('click', e => {
      e.stopPropagation();
      d.close();
      io.newTask({title: r.issue.title, detail: r.issue.body || '', source: `问题 #${id}`, quote: (r.issue.body || r.issue.title || '').slice(0, 600)});
    });
    const f = d.querySelector('.ix-comment');
    if (f) f.onsubmit = async e => {
      e.preventDefault(); const b = f.querySelector('[type=submit]'); b.disabled = true;
      try { await io.post(`/api/issues/${id}/comment`, {note: f.note.value}); io.changed(); detail(id, back); } catch (ex) { f.querySelector('[data-err]').textContent = ex.message; } finally { b.disabled = false; }
    };
    paintImages(d);
  }

  /* ---------- 事件与轮询 ---------- */
  async function onClick(e) {
    const el = e.target.closest?.('[data-ix]'); if (!el) return;
    e.preventDefault();
    const op = el.dataset.ix, id = +el.dataset.id, inList = S.listOpen && el.closest('dialog');
    const back = inList ? () => list() : el.closest('dialog') && op !== 'detail' ? () => detail(id) : null;
    try {
      if (op === 'ask') return ask();
      if (op === 'list') return list(el.dataset.box);
      if (op === 'from-msg') return fromMessage(id);
      if (op === 'detail') return detail(id, inList ? () => list() : null);
      if (op === 'image') { const w = modal('截图', `<img class="ix-full" alt="" data-ix-img="${id}">`, true); return paintImages(w); }
      if (op === 'file') return io.download({id, name: el.dataset.name});
      return act(op, id, back);
    } catch (ex) { io.toast(ex.message, 'bad'); }
  }
  document.addEventListener('click', onClick);
  async function tick() {
    if (!S.alive || !me().id) return;
    try {
      if (!S.since) { const c = (await io.get('/api/issues/summary')).counts; S.since = c.latest || 1; S.counts = c; io.badge(c); return; }
      const r = await io.get('/api/issues?since=' + S.since);
      const c = r.counts, prev = S.counts;
      if (prev && c.inbox > prev.inbox) io.toast(`你收到了 ${c.inbox - prev.inbox} 个新问题`, 'ok');
      if (prev && c.confirm > prev.confirm) io.toast('你提的问题有了处理结果，请确认或退回', 'ok');
      S.counts = c; io.badge(c);
      if (r.issues.length) {
        S.since = Math.max(S.since, ...r.issues.map(i => i.updated || 0));
        patch(r.issues);
      }
    } catch (e) { /* 轮询失败静默，下次重试 */ }
  }
  function reset() { S.counts = null; S.since = 0; S.cache.clear(); S.opts = null; images.clear(); }
  return {card, evLine, ask, list, detail, tick, reset, patch, paintImages, fromMessage, stop() { S.alive = false; document.removeEventListener('click', onClick); }};
}
;
/* 网页端接入团队问题：共用渲染在 issue-views.js，这里提供带令牌的请求、附件上传与下载、对话刷新和入口角标。
   附件复用资料库接口（hubFile / humanViews 的上传方式），令牌不放进链接。 */
const issueViews = installIssueViews({
  async get(path) { const r = await api(path); if (!r.ok) throw Error(r.error || '读取失败'); return r; },
  async post(path, body) { const r = await api(path, body); if (!r.ok) throw Error(r.error || '操作失败'); return r; },
  async upload(files, fields) {
    const big = [...files].find(f => f.size > 50 * 1048576); if (big) throw Error(`${big.name} 超过单个文件 50 MB 的上限`);
    const fd = new FormData(); for (const f of files) fd.append('file', f);
    for (const [k, v] of Object.entries(fields || {})) if (v !== undefined && v !== null) fd.append(k, v);
    const r = await fetch('/api/assets', {method: 'POST', headers: hubHeaders(), body: fd});
    let j = null; try { j = await r.json(); } catch (e) { /* 非 JSON */ }
    if (!j?.ok) throw Error(j?.error || '上传失败 (' + r.status + ')');
    return j.assets;
  },
  async image(id) { return URL.createObjectURL(await hubFile(id, true)); },
  async download(a) { const url = URL.createObjectURL(await hubFile(a.id)); const el = document.createElement('a'); el.href = url; el.download = a.name; el.click(); setTimeout(() => URL.revokeObjectURL(url), 2000); },
  toast: (msg, kind) => toast(msg, kind || ''),
  me: () => ME,
  message: id => CH.list.find(m => m.id === id),
  newTask: pre => openHubNewTask(pre),
  changed() { pollChat(false).catch(() => {}); },
  badge(c) {
    const b = $('issueList'); if (!b) return;
    const n = (c.inbox || 0) + (c.confirm || 0); let s = b.querySelector('.hx-bd');
    b.title = `我收到的未解决 ${c.inbox || 0} 个 · 待我确认 ${c.confirm || 0} 个 · 项目未解决 ${c.open || 0} 个`;
    if (!n) { s?.remove(); return; }
    if (!s) { s = document.createElement('span'); s.className = 'hx-bd'; b.appendChild(s); } s.textContent = n > 99 ? '99+' : n;
  }});
setInterval(() => { if (TOKEN && ME && !document.hidden) issueViews.tick(); }, 12000);
;
/* 新用户欢迎页与新手引导。
   欢迎页：账号已登录但还没有团队时代替空仪表盘，引导创建或加入团队。
   新手引导：首次从欢迎页进入团队后自动开始；聚光框平滑移动到各区域，说明卡片跟随定位；
   支持上一步/下一步/跳过、键盘（←/→/Enter/Esc）、窄屏底部卡片和“减少动画”设置。可在“项目操作 → 新手引导”重新查看。 */
const FIRST_STEPS_KEY = 'tm_first_steps';
const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/* ---------- 欢迎页 ---------- */
function showWelcome() {
  const root = $('welcome');
  if (!root || TOKEN || !ACCOUNT) return;
  const fresh = localStorage.getItem('tm_welcome_new') === '1', teams = ACCOUNT_TEAMS || [];
  const invite = pendingInvite || '';
  $('who').textContent = ACCOUNT.name;
  // 登录流程和“团队与账号”分页都会调用：内容相同则不重绘，避免用户正在输入的内容被替换
  const sig = JSON.stringify([ACCOUNT.id, teams.map(t => t.id + t.name + t.role), invite, fresh]);
  if (!root.hidden && root.dataset.sig === sig) return;
  root.dataset.sig = sig;
  root.hidden = false;
  root.innerHTML = `<div class="wl-wrap">
    <div class="wl-hero">
      <svg class="wl-mark" viewBox="0 0 96 96" aria-hidden="true"><rect width="96" height="96" rx="25" fill="#18304F"/><path class="wl-draw" d="m45 27-9-1-18 18v9l14 14h9l14-14" stroke="#fff" stroke-width="8" stroke-linecap="round" stroke-linejoin="round" fill="none"/><path class="wl-draw d2" d="m51 69 9 1 18-18v-9L64 29h-9L41 43" stroke="#82AAFF" stroke-width="8" stroke-linecap="round" stroke-linejoin="round" fill="none"/><path class="wl-draw d3" d="m40 56 16-16" stroke="#fff" stroke-width="8" stroke-linecap="round"/><circle class="wl-dot" cx="77" cy="19" r="6" fill="#61DBC5"/></svg>
      <p class="wl-kicker">${fresh ? '注册成功' : '账号已登录'} · 还差一步就能开始协作</p>
      <h1 id="welcomeTitle">欢迎，${esc(ACCOUNT.name)}</h1>
      <p class="wl-lead">TeamAgent 由云端 AI 拆解和分配任务，每位成员电脑上的 Agent 自动执行；需要人完成的工作也能下发、审核和留痕。可以用来做软件开发，也可以多人协作写论文、跑实验。先创建或加入一个团队吧。</p>
    </div>
    ${teams.length ? `<section class="wl-teams"><h2>你已加入的团队</h2><div>${teams.map(t => `<button type="button" class="wl-team" data-wl-team="${esc(t.id)}"><b>${esc(t.name)}</b><span>${t.role === 'admin' ? '管理员' : '成员'} · 进入团队 →</span></button>`).join('')}</div></section>` : ''}
    ${invite ? '' : `<section class="wl-templates" aria-label="场景模板"><h2>从一个场景开始</h2><div class="row">${Object.entries(WL_TEMPLATES).map(([k, t]) => `<button type="button" class="btn ghost" data-wl-tpl="${k}">${esc(t.label)}</button>`).join('')}</div></section>`}
    <div class="wl-cards">
      <form class="wl-card ${invite ? '' : 'primary'}" data-wl="create">
        <div class="wl-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg></div>
        <h2>创建团队</h2><p>你将成为团队所有者，可以邀请成员、让云端 AI 规划任务。</p>
        <label class="wl-field"><span>团队名称</span><input name="name" required maxlength="80" placeholder="例如：路演项目组" autocomplete="off"></label>
        <fieldset class="wl-kind"><legend>第一个项目做什么</legend>
          <label><input type="radio" name="kind" value="general" ${defaultProjectKind()==='general'?'checked':''}><span><b>通用项目</b><small>办活动、写方案、写报告、做调研：AI 帮你拆任务，人和 AI 一起完成。</small></span></label>
          <label><input type="radio" name="kind" value="dev" ${defaultProjectKind()==='dev'?'checked':''}><span><b>研发项目</b><small>做网站、App、工具：AI 拆成并行的编程任务，各自的 Agent 写代码、自测、提交。</small></span></label>
          <label><input type="radio" name="kind" value="research" ${defaultProjectKind()==='research'?'checked':''}><span><b>科研 · 论文项目</b><small>写论文、开题报告或综述：Agent 可起草章节、执行实验和检索文献，负责人核改正文。</small></span></label>
        </fieldset>
        <label class="wl-field"><span>项目目标（可选，之后也能改）</span><textarea name="brief" rows="3" maxlength="4000" placeholder="例如：做一个校园二手交易小程序；或：研究时空图模型在交通流预测上的效果，投稿 IEEE TITS"></textarea></label>
        <button class="btn" type="submit">创建并进入</button>
      </form>
      <form class="wl-card ${invite ? 'primary' : ''}" data-wl="join">
        <div class="wl-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 14 21 3M15 3h6v6M19 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h5" /></svg></div>
        <h2>加入团队</h2><p>粘贴队友发来的邀请链接或邀请码，加入后即可看到团队任务。</p>
        <label class="wl-field"><span>邀请链接或邀请码</span><input name="code" required value="${esc(invite)}" placeholder="https://…/#invite=…" autocomplete="off"></label>
        <button class="btn ${invite ? '' : 'ghost'}" type="submit">加入团队</button>
      </form>
    </div>
    <p class="wl-error" role="alert"></p>
    <p class="wl-foot"><span>${esc(ACCOUNT.username)}</span><button type="button" class="wl-link" data-wl-token>其他登录方式</button><button type="button" class="wl-link" data-wl-logout>退出登录</button><button type="button" class="wl-link danger" data-wl-close>注销账号</button></p>
  </div>`;
  const error = msg => { root.querySelector('.wl-error').textContent = msg || ''; };
  const enter = token => { localStorage.setItem('tm_tour', 'pending'); localStorage.removeItem('tm_welcome_new'); enterToken(token); };
  let picked = '';
  root.querySelectorAll('[data-wl-tpl]').forEach(b => b.onclick = () => {   // 第 09 段：模板预填项目名、类型和目标
    const t = WL_TEMPLATES[picked = b.dataset.wlTpl], f = root.querySelector('[data-wl="create"]').elements;
    f.name.value = t.name; f.brief.value = t.brief;
    const k = root.querySelector(`[data-wl="create"] input[name=kind][value=${t.kind}]`); if (k) k.checked = true;
    f.name.focus();
  });
  const created = r => { localStorage.setItem(FIRST_STEPS_KEY, r.team_id); if (picked) localStorage.setItem(TPL_KEY, JSON.stringify({team: r.team_id, tpl: picked})); enter(r.token); };   // 第 07 段：建好团队直接进入，不弹模型账户表单
  root.querySelector('[data-wl="create"]').onsubmit = e => {
    e.preventDefault(); error();
    const f = e.target.elements;
    withBtn(e.submitter, async () => { try { created(await accountApi('teams', {name: f.name.value, kind: f.kind.value, brief: f.brief.value})); } catch (x) { error(x.message); } });
  };
  root.querySelector('[data-wl="join"]').onsubmit = e => {
    e.preventDefault(); error();
    withBtn(e.submitter, async () => {
      try {
        let code = e.target.elements.code.value.trim();
        if (code.includes('?')) code = new URLSearchParams(code.split('?')[1].split('#')[0]).get('invite') || code;
        if (code.includes('#')) code = new URLSearchParams(code.split('#')[1]).get('invite') || code;
        const r = await accountApi('join', {code}); keepInvite('');
        if (r.token) enter(r.token);
        else if (r.team_id) enter((await accountApi('enter', {team_id: r.team_id})).token);
      } catch (x) { error(x.message); }
    });
  };
  root.querySelectorAll('[data-wl-team]').forEach(b => b.onclick = () => withBtn(b, async () => {
    try { enterToken((await accountApi('enter', {team_id: b.dataset.wlTeam})).token); } catch (x) { error(x.message); }
  }));
  root.querySelector('[data-wl-logout]').onclick = signOut;
  root.querySelector('[data-wl-close]').onclick = () => openCloseAccount();
  root.querySelector('[data-wl-token]').onclick = () => { showLogin(); authMode('token'); };
  /* 第 04 段：有邀请上下文时只走加入确认，不显示「创建团队」卡片和另一套上手说明 */
  if (invite) {
    root.querySelector('[data-wl="create"]')?.remove();
    root.querySelector('.wl-steps')?.remove();
    root.querySelector('.wl-guide')?.remove();
    const join = root.querySelector('[data-wl="join"]');
    join.querySelector('.wl-field').hidden = true;
    join.querySelector('h2').textContent = '加入团队';
    join.querySelector('p').textContent = '正在读取邀请信息…';
    join.querySelector('button').textContent = '确认加入';
    fetch('/api/invitations/preview?' + new URLSearchParams({code: invite}), {credentials: 'same-origin'})
      .then(r => r.json()).then(p => {
        const who = p.inviter ? esc(p.inviter) + ' ' : '';
        if (p.ok && p.already_member) {
          join.querySelector('p').textContent = '你已在这个团队里，正在进入…';
          withBtn(join.querySelector('button'), async () => {
            try { const r = await accountApi('enter', {team_id: p.team_id}); keepInvite(''); enterToken(r.token); } catch (x) { error(x.message); }
          });
          return;
        }
        if (!p.ok) {
          join.querySelector('h2').textContent = '邀请链接用不了';
          join.querySelector('p').innerHTML = esc(p.error || '邀请链接无效') + (p.inviter ? `<br>邀请人：${esc(p.inviter)}` : '');
          join.querySelector('button').hidden = true;
          join.insertAdjacentHTML('beforeend', '<button type="button" class="btn ghost" data-wl-noinvite>不用邀请，自己创建团队</button>');
          join.querySelector('[data-wl-noinvite]').onclick = () => { keepInvite(''); root.dataset.sig = ''; showWelcome(); };
          return;
        }
        join.querySelector('h2').textContent = `加入「${p.team_name || '团队'}」`;
        join.querySelector('p').innerHTML = `${who}邀请你加入「${esc(p.team_name || '团队')}」${p.member_count ? ` · 现有 ${p.member_count} 名成员` : ''}`;
      }).catch(() => { join.querySelector('p').textContent = '读取邀请信息失败，可以直接点「确认加入」重试'; });
  }
  const first = root.querySelector(invite ? '[data-wl="join"] button' : '[data-wl="create"] input');
  setTimeout(() => first?.focus({preventScroll: true}), reduceMotion() ? 0 : 450);
}

/* ---------- 新手引导 ---------- */
const TOUR_STEP_KEY = 'ta:onboard';
const tourStepKey = () => `${TOUR_STEP_KEY}:${ME?.team_id || ''}:${ME?.id || ''}:${PROJECT_ID || ''}`;
const TOUR = {
  i: 0, steps: [], root: null, prevTab: null, prevFocus: null, raf: 0,
  resume() {
    const n = Number(localStorage.getItem(tourStepKey()));
    return Number.isInteger(n) && n > 0 ? n : 0;
  },
};
function tourSteps() {
  const admin = ME?.role === 'admin', research = typeof PROJECT_KIND !== 'undefined' && PROJECT_KIND === 'research';
  const at = (...list) => () => list.map(sel => document.querySelector(sel)).find(el => el?.getClientRects().length) || null;
  /* 固定 8 步，按一个项目从开始到交付的顺序讲；只定位常驻元素，找不到时居中显示，不切换页面 */
  return [
    {center: true, title: 'TeamAgent 能帮团队做什么',
      body: '写下目标，AI 会拆成任务，按每个人的特长分工。重复的工作交给 AI，判断和验收由人来做。',
      flow: ['写下目标', 'AI 分工', '协作执行', '验收交付']},
    {target: at('.project-bar'), title: '团队和项目',
      body: '在这里切换。一个团队可以同时做多个项目，任务、资料和对话各自分开。',
      points: ['团队：一起做事的人', '项目：一件要交付的事，例如一篇论文或一个网站']},
    {target: at('#materialsBtn', '.task-panel'), title: '先把要求和资料放进来',
      body: 'AI 分工、写作和回答问题时都会读这里的内容，写得越具体，结果越准。',
      points: ['题目、评分标准、截止时间', 'Word、PDF、Excel、PPT 等文件']},
    {target: research ? at('[data-px=plan]', '#research-workspace') : at('#plan', '#newTask', '.task-panel'), title: admin ? '让 AI 拆任务、分工' : '任务从哪里来',
      body: admin ? 'AI 根据目标、资料和成员特长，给出每项任务、负责人和先后顺序。不合适可以随时改。' : '负责人分工后，你的任务会出现在这里。你也可以自己新建一项。',
      points: admin ? ['还没加入的队友也能先登记，AI 会给他们留好任务'] : []},
    {target: at('#cols'), title: '看清每项任务的进展',
      body: '每行是一项任务：谁负责、做到哪一步、在等什么。点标题可以看说明、验收标准和操作。',
      points: ['AI 执行：由成员电脑上的 AI 完成', '人完成：需要你动手，做完后提交成果']},
    {target: at('#conversation'), title: '和队友、AI 一起讨论',
      body: '消息默认发给团队。把发送对象换成「云端 AI」，可以直接问项目进展或让它出主意。',
      points: ['遇到卡点时点「提问题」，会一直跟进到解决']},
    {target: at(research ? '#research-workspace' : '#delivery'), title: research ? '在论文工作区写作和定稿' : '在这里验收和取用成果',
      body: research ? '章节、文献、数据和图表都在这里。AI 可以先写初稿，核实和定稿由人完成。' : '文件、代码和团队经验都集中在成果区，可以预览、下载，也能查看每次提交。',
      points: ['AI 交付的内容，需要负责人审核通过才算完成']},
    {center: true, title: '可以开始了',
      body: '分工、讨论和验收用网页就够了。想让 AI 在你的电脑上写代码、跑实验，再安装电脑端。',
      points: ['以后可在「项目操作 → 新手引导」重新查看'],
      actions: [...(admin ? [['team', '邀请队友']] : []), ['connection', '连接我的电脑']]},
  ];
}
function startTour() {
  if (!ME || !O || TOUR.root || document.querySelector('dialog[open]')) return;
  document.querySelector('.top .compact-menu[open]')?.removeAttribute('open');
  TOUR.steps = tourSteps();
  const resumeAt = Math.min(TOUR.resume(), TOUR.steps.length - 1);
  localStorage.setItem('tm_tour', 'pending');
  TOUR.prevTab = localStorage.getItem('tm_task_view'); TOUR.prevFocus = document.activeElement;
  const root = TOUR.root = document.createElement('div');
  root.className = 'tour'; root.setAttribute('role', 'dialog'); root.setAttribute('aria-modal', 'true'); root.setAttribute('aria-labelledby', 'tourTitle');
  root.innerHTML = `<div class="tour-block"></div><div class="tour-spot" aria-hidden="true"></div>
    <div class="tour-card" tabindex="-1"><div class="tour-progress"><i></i></div>
      <div class="tour-meta"><span class="tour-count"></span><button type="button" class="tour-skip">跳过引导</button></div>
      <p class="tour-kicker"></p><h3 id="tourTitle"></h3><p class="tour-body"></p><div class="tour-extra"></div><div class="tour-actions"></div>
      <div class="tour-foot"><div class="tour-dots"></div><button type="button" class="btn ghost tour-prev">上一步</button><button type="button" class="btn tour-next">下一步</button></div>
    </div>`;
  document.body.appendChild(root);
  root.querySelector('.tour-skip').onclick = () => endTour('skipped');
  root.querySelector('.tour-prev').onclick = () => tourGo(TOUR.i - 1);
  root.querySelector('.tour-next').onclick = () => TOUR.i >= TOUR.steps.length - 1 ? endTour('done') : tourGo(TOUR.i + 1);
  root.querySelector('.tour-block').onclick = () => root.querySelector('.tour-card').animate?.([{transform: 'scale(1)'}, {transform: 'scale(1.02)'}, {transform: 'scale(1)'}], {duration: reduceMotion() ? 0 : 220});
  document.addEventListener('keydown', tourKeys, true);
  addEventListener('resize', tourFollow); addEventListener('scroll', tourFollow, true);
  document.body.classList.add('touring');
  root.querySelector('.tour-card').focus({preventScroll: true});
  requestAnimationFrame(() => { root.classList.add('in'); tourGo(resumeAt); });
}
function tourKeys(e) {
  if (!TOUR.root) return;
  if (e.key === 'Escape') { e.preventDefault(); endTour('skipped'); }
  else if (e.key === 'ArrowRight' || (e.key === 'Enter' && e.target.tagName !== 'BUTTON')) { e.preventDefault(); TOUR.root.querySelector('.tour-next').click(); }
  else if (e.key === 'ArrowLeft' && TOUR.i > 0) { e.preventDefault(); tourGo(TOUR.i - 1); }
  else if (e.key === 'Tab') {  // 焦点留在说明卡片内
    const items = [...TOUR.root.querySelectorAll('.tour-card button:not([disabled])')];
    const i = items.indexOf(document.activeElement);
    if (e.shiftKey && i <= 0) { e.preventDefault(); items[items.length - 1].focus(); }
    else if (!e.shiftKey && i === items.length - 1) { e.preventDefault(); items[0].focus(); }
  }
}
function tourGo(i) {
  if (!TOUR.root || i < 0 || i >= TOUR.steps.length) return;
  const step = TOUR.steps[i], root = TOUR.root, card = root.querySelector('.tour-card');
  TOUR.i = i;
  localStorage.setItem(tourStepKey(), String(i));
  document.dispatchEvent(new CustomEvent('tour:checkpoint', {detail: {step: i, total: TOUR.steps.length}}));
  const target = step.center ? null : step.target();
  const centered = step.center || !target;   // 第 09 段：找不到目标时居中显示，不跳过
  card.classList.add('swap');
  setTimeout(() => {
    root.classList.toggle('center', centered);
    root.querySelector('.tour-count').textContent = `${i + 1} / ${TOUR.steps.length}`;
    root.querySelector('.tour-kicker').textContent = step.kicker || '';
    root.querySelector('#tourTitle').textContent = step.title;
    root.querySelector('.tour-body').textContent = step.body;
    root.querySelector('.tour-extra').innerHTML = (step.flow ? `<ol class="tour-flow">${step.flow.map(x => `<li>${esc(x)}</li>`).join('')}</ol>` : '') +
      (step.points?.length ? `<ul class="tour-points">${step.points.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : '');
    root.querySelector('.tour-progress i').style.width = ((i + 1) / TOUR.steps.length * 100) + '%';
    root.querySelector('.tour-dots').innerHTML = TOUR.steps.map((_, k) => `<i class="${k === i ? 'on' : k < i ? 'done' : ''}"></i>`).join('');
    root.querySelector('.tour-actions').innerHTML = (step.actions || []).map(([id, label]) => `<button type="button" class="btn ghost" data-tour-go="${id}">${esc(label)}</button>`).join('');
    root.querySelectorAll('[data-tour-go]').forEach(b => b.onclick = () => { endTour('done', b.dataset.tourGo); });
    root.querySelector('.tour-prev').hidden = i === 0;
    root.querySelector('.tour-next').textContent = i === TOUR.steps.length - 1 ? '完成' : i === 0 ? '开始了解' : '下一步';
    TOUR.target = target;
    if (target) tourScroll(target);
    tourPlace();
    card.classList.remove('swap');
    root.querySelector('.tour-next').focus({preventScroll: true});
  }, reduceMotion() ? 0 : 160);
}
function tourHeader() { return document.querySelector('header.top')?.getBoundingClientRect().bottom || 60; }
function tourScroll(el) {
  if (el.closest('header.top')) return;   // 顶栏常驻可见，不需要滚动
  const card = TOUR.root.querySelector('.tour-card').offsetHeight || 240, r = el.getBoundingClientRect(), vh = innerHeight, header = tourHeader() + 12;
  const room = vh - header - card - 40;   // 目标与说明卡片上下排开时目标可用的高度
  const y = scrollY + r.top - header - Math.max(0, (room - r.height) / 2);
  if (Math.abs(r.top - header) > 4 && (r.top < header || r.bottom > header + room || r.height > room)) scrollTo({top: Math.max(0, y), behavior: reduceMotion() ? 'auto' : 'smooth'});
}
function tourFollow() { if (!TOUR.root) return; cancelAnimationFrame(TOUR.raf); TOUR.raf = requestAnimationFrame(tourPlace); }
function tourPlace() {
  const root = TOUR.root; if (!root) return;
  const spot = root.querySelector('.tour-spot'), card = root.querySelector('.tour-card');
  const vw = innerWidth, vh = innerHeight, narrow = vw < 700, w = Math.min(380, vw - 24);
  card.style.width = (narrow ? vw - 24 : w) + 'px';
  const ch = card.offsetHeight;
  if (!TOUR.target) {
    Object.assign(spot.style, {top: vh / 2 + 'px', left: vw / 2 + 'px', width: '0px', height: '0px'});
    Object.assign(card.style, {left: (vw - card.offsetWidth) / 2 + 'px', top: Math.max(12, (vh - ch) / 2) + 'px'});
    return;
  }
  const r = TOUR.target.getBoundingClientRect(), pad = 8, inHeader = !!TOUR.target.closest('header.top');
  const top = Math.max(inHeader ? 4 : tourHeader() + 2, r.top - pad);
  let bottom = Math.min(vh - 8, r.bottom + pad);
  // 区域太高放不下说明卡片时只框住上部，卡片排在下方，避免遮住目标
  if (narrow || (bottom + 14 + ch > vh - 12 && top - 14 - ch < 64)) bottom = Math.max(top + 60, Math.min(bottom, vh - ch - 34));
  Object.assign(spot.style, {top: top + 'px', left: Math.max(6, r.left - pad) + 'px', width: Math.min(vw - 12, r.width + pad * 2) + 'px', height: Math.max(0, bottom - top) + 'px'});
  let x, y;
  if (narrow) { x = 12; y = vh - ch - 12; }
  else {
    x = Math.min(Math.max(12, r.left), vw - w - 12);
    if (bottom + 14 + ch <= vh - 12) y = bottom + 14;
    else if (top - 14 - ch > 64) y = top - 14 - ch;
    else if (r.right + 16 + w < vw - 12) { x = r.right + 16; y = Math.min(Math.max(72, top), vh - ch - 12); }
    else if (r.left - 16 - w > 12) { x = r.left - 16 - w; y = Math.min(Math.max(72, top), vh - ch - 12); }
    else { x = vw - w - 24; y = vh - ch - 24; }
  }
  Object.assign(card.style, {left: x + 'px', top: y + 'px'});
}
function endTour(state, goTab) {
  const root = TOUR.root; if (!root) return;
  localStorage.setItem('tm_tour', state);
  localStorage.removeItem(tourStepKey());
  document.dispatchEvent(new CustomEvent('tour:checkpoint', {detail: {step: 0, total: TOUR.steps.length, state}}));
  removeEventListener('resize', tourFollow); removeEventListener('scroll', tourFollow, true); document.removeEventListener('keydown', tourKeys, true);
  root.classList.remove('in'); root.classList.add('out');
  document.body.classList.remove('touring');
  setTimeout(() => root.remove(), reduceMotion() ? 0 : 260);
  TOUR.root = null; TOUR.target = null;
  if (goTab) hubManage(goTab, true);
  else TOUR.prevFocus?.focus?.({preventScroll: true});   // 第 09 段：结束时不切换页面
  if (state === 'done' && !goTab) toast('引导已完成，可随时在“项目操作”中重新查看', 'ok');
}
$('tourStart').onclick = async () => {
  if (!O) return toast('团队数据加载完成后再查看引导', 'bad');
  localStorage.removeItem(gettingStartedKey());
  await gettingStarted();
  startTour();
};
/* 首次从欢迎页进入团队：仪表盘数据加载完成且没有弹窗遮挡时再自动开始引导 */
(function tourAuto() {
  if (localStorage.getItem('tm_tour') !== 'pending' || !TOKEN) return;
  if (!ME || !O || $('app').hidden || $('teamSetup')?.open || $('firstSteps')?.open || document.querySelector('dialog[open]')
      || localStorage.getItem(FIRST_STEPS_KEY) === ME.team_id) {
    return setTimeout(tourAuto, 500);
  }
  setTimeout(startTour, reduceMotion() ? 0 : 700);
})();

/* The checklist uses the current overview and budget already loaded by the dashboard. */
const gettingStartedKey = () => 'tm_gs_' + ME.team_id + ':' + PROJECT_ID;
async function gettingStarted() {
  if (!TOKEN || !ME?.team_id || !O) return;
  const closed = localStorage.getItem(gettingStartedKey()) === 'hidden';
  const admin = ME.role === 'admin', research = PROJECT_KIND === 'research';
  const budget = window.LAST_BUDGET, platform = budget?.platform;
  const modelReady = budget && (platform ? platform.mode === 'own' || !platform.disabled && platform.quota - platform.spent > 0.01 : budget.left > 0 || !budget.total);
  const devices = O.members.some(m => m.device_online || m.online), executors = O.members.some(m => m.online);
  const items = [
    ...(admin ? [
      {done: !!O.brief?.trim(), title:'填写项目目标', note: research ? '写下研究问题和预期成果' : '写下要实现的结果', action:'brief', button:'填写目标'},
      {done: modelReady, title:'确认模型可用', note:'查看团队模型和可用额度', action:'settings', button:'打开设置'},
      {done: O.tasks.length > 0, title:research?'规划论文与实验':'规划任务', note:'确认分工和验收标准', action:'plan', button:research?'前往论文':'前往任务'},
    ] : []),
    {done: executors, title: '打开电脑端（需要 AI 写代码或跑实验时）', note: devices ? '电脑端已连接，点「开始接单」后就能执行' : '只做人工任务可以跳过这一步', action:'download', button:'下载电脑端'},   // 第 08 段
  ];
  const done=items.filter(item=>item.done).length, next=items.find(item=>!item.done);
  if (!next) { $('getting-started')?.remove(); return; }   // 全部完成后整行消失
  let box = $('getting-started');
  if (!box) { box = document.createElement('section'); box.id = 'getting-started'; box.className = 'gs-panel workspace-anchor'; box.setAttribute('aria-label', '上手清单'); $('hub-main').before(box); }
  const invite=admin&&O.members.length===1;
  const signature=JSON.stringify([closed, done, items.length, next, invite, ME.team_id, PROJECT_ID]);
  if(box.dataset.sig===signature)return;
  box.dataset.sig=signature;
  box.innerHTML=`<div class="gs-head"><b>上手清单</b><span>${done} / ${items.length} 已完成</span>
    ${closed ? '' : `<div class="gs-next"><b>下一步 · ${esc(next.title)}</b><span>${esc(next.note)}</span><button type="button" class="btn ghost" data-gs="${next.action}">${next.button}</button></div>`}
    ${!closed&&invite?'<button type="button" class="wl-link" data-gs="team">邀请成员（可选）</button>':''}
    <button type="button" class="wl-link" data-gs-toggle aria-expanded="${!closed}">${closed?'展开上手清单':'收起'}</button></div>`;
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-gs],[data-gs-toggle]'); if (!b) return;
  if (b.hasAttribute('data-gs-toggle')) {
    if (localStorage.getItem(gettingStartedKey()) === 'hidden') localStorage.removeItem(gettingStartedKey());
    else localStorage.setItem(gettingStartedKey(), 'hidden');
    await gettingStarted();
    document.querySelector('[data-gs-toggle]')?.focus({preventScroll:true});
    return;
  }
  const action = b.dataset.gs;
  if (action === 'plan') return workspaceSection(PROJECT_KIND==='research'?'research-workspace':'project-tasks');
  if (action === 'brief') return openProjectSettings(true);
  if (action === 'download') { window.open('/download/teamagent/windows', '_blank', 'noopener'); return; }   // 第 08 段
  hubManage(action);
});
setInterval(() => { if(!document.hidden) gettingStarted().catch(() => {}); }, 20000);

/* ---------- 我的 AI 额度：赠送额度 + 本人的 TokenPay ----------
   费用跟人走：谁发起 AI 就用谁的额度。每位成员都能打开，不需要管理员权限。 */
const WALLET_BACK = {connected: '已连接 TokenPay，赠送额度用完后会自动使用。', denied: '你取消了授权，可以重新连接。',
  expired: '授权已超过 10 分钟，请重新连接。', failed: '没有完成连接，请重试；多次失败请稍后再试。'};
const WALLET_PERIOD = {month: '每月', week: '每周', day: '每天', total: '总额'};
const yuan2 = v => '¥' + Number(v || 0).toFixed(2);
async function openWallet({error = '', note = ''} = {}) {
  const dlg = $('walletDialog'); if (!dlg || !TOKEN) return;
  $('walletError').textContent = error; $('walletNote').textContent = note;
  if (!dlg.open) dlg.showModal();
  await loadWallet();
}
async function loadWallet() {
  const r = await api('/api/model-account');
  if (!r?.ok) { $('walletError').textContent = r?.error || '暂时读取不到额度，请稍后重试'; return; }
  const linked = !!r.tokenpay, usable = !!r.can_connect;
  $('walletCredit').textContent = r.need_account ? '你还没有用账号登录。绑定账号后可以使用赠送额度和 TokenPay。'
    : r.trial_expired ? '赠送额度已到期。'
    : r.trial_limit > 0 && r.trial_remaining <= 0 ? `赠送额度已用完（共 ${yuan2(r.trial_limit)}）。`
    : r.trial_limit > 0 ? `赠送额度剩余 ${yuan2(r.trial_remaining)}（共 ${yuan2(r.trial_limit)}），不过期，任何 AI 功能和 Agent 任务都能用。`
    : r.trial_available ? `你有一份 ${yuan2(r.trial_amount)} 的赠送额度可以领取。` : '你目前没有赠送额度。';
  $('walletClaimRow').hidden = !r.trial_available;
  for (const id of ['walletTopup', 'walletRefresh', 'walletDisconnect', 'walletTopupRow']) $(id).hidden = !linked;
  $('walletPoints').hidden = linked;
  $('walletOpts').hidden = !usable;
  $('walletConnect').hidden = !usable;
  $('walletConnect').textContent = linked ? '重新授权' : '连接 TokenPay';
  $('walletConnect').classList.toggle('ghost', linked);
  $('walletState').textContent = linked ? '已连接，正在读取余额…' : r.payer === 'credit' ? '建议提前连接：赠送额度用完后自动切换，进行中的任务不会中断。' : '连接后即可使用 AI。';
  if (!linked) return;
  const s = await api('/api/tokenpay/status');
  if (!s?.ok || !s.connected) { $('walletState').textContent = s?.error || '暂时读取不到 TokenPay 状态'; return; }
  const limit = s.limit ? `${WALLET_PERIOD[s.quota_period] || ''}限额 ${yuan2(s.limit)}` : '未设限额';
  $('walletState').textContent = [`已连接${s.key_tail ? `（Key 末四位 ${s.key_tail}）` : ''}`, s.balance != null ? `余额 ${yuan2(s.balance)}` : '', limit].filter(Boolean).join(' · ') + '。';
  if (s.error) $('walletError').textContent = s.error;
}
async function loadModelAccountBar() {
  const bar = $('modelAccountBar'); if (!bar || !TOKEN) return;
  const r = await api('/api/model-account');
  if (!r?.ok) { bar.hidden = true; return; }
  const until = r.grace_until ? new Date(r.grace_until * 1000).toLocaleDateString('zh-CN') : '';
  let text = '';
  if (r.banner) {
    text = {connect: `${r.message}。人工任务、对话和上传照常可用。`,
      wait: '你还没有绑定账号，暂时不能使用 AI。绑定账号后可以领取赠送额度；建任务、对话和上传照常可用。',
      grace: `请在 ${until} 前绑定账号，到期后将停止使用平台模型。`}[r.banner] || '';
  } else if (r.mode === 'platform_trial' && r.trial_limit > 0) {
    const left = Math.max(0, Number(r.trial_remaining ?? (r.trial_limit - (r.trial_spent || 0))));
    if (left / r.trial_limit <= 0.2) text = `赠送额度即将用完（剩余约 ¥${left.toFixed(2)}）。提前连接 TokenPay，用完后自动切换，任务不会中断。`;
  }
  if (!text) { bar.hidden = true; return; }
  $('modelAccountText').textContent = text;
  $('modelAccountConnect').hidden = !r.can_connect;
  bar.hidden = false;
}
if ($('walletDialog')) {
  $('walletClose').onclick = () => $('walletDialog').close();
  $('modelAccountConnect').onclick = () => openWallet().catch(() => {});
  $('s_wallet')?.addEventListener('click', () => openWallet().catch(() => {}));
  $('walletRefresh').onclick = e => withBtn(e.currentTarget, () => { $('walletError').textContent = ''; return loadWallet(); });
  $('walletClaim').onclick = e => withBtn(e.currentTarget, async () => {
    const r = await api('/api/model-account/platform-trial', {});
    $('walletError').textContent = r?.ok ? '' : r?.error || '暂时无法领取赠送额度';
    if (r?.ok) { toast('赠送额度已到账', 'ok'); await loadWallet(); loadModelAccountBar().catch(() => {}); }
  });
  $('walletConnect').onclick = e => withBtn(e.currentTarget, async () => {
    const raw = $('walletLimit').value.trim();
    const r = await api('/api/tokenpay/authorize', {limit: raw === '' ? null : Number(raw), quota_period: $('walletPeriod').value});
    if (!r?.ok) { $('walletError').textContent = r?.error || '无法发起授权，请稍后重试'; return; }
    $('walletError').textContent = '';
    $('walletNote').textContent = '正在前往 TokenDance 确认授权，10 分钟内有效…';
    location.href = r.url;
  });
  $('walletTopup').onclick = e => withBtn(e.currentTarget, async () => {
    const amount = Number($('walletAmount').value);
    if (!Number.isInteger(amount) || amount < 1 || amount > 100000) { $('walletError').textContent = '充值金额须为 1 至 100000 的整数'; return; }
    const win = window.open('', '_blank');
    const r = await api('/api/tokenpay/topup', {amount});
    if (!r?.ok) { win?.close(); $('walletError').textContent = r?.error || '创建充值会话失败'; return; }
    if (win) win.location = r.payment_url; else location.href = r.payment_url;
    $('walletError').textContent = '';
    $('walletNote').textContent = '已打开支付页面，付款完成后点「刷新余额」。';
  });
  $('walletDisconnect').onclick = e => withBtn(e.currentTarget, async () => {
    if (!confirm('断开后，赠送额度用完就不能再使用 AI。确定断开 TokenPay？')) return;
    const r = await api('/api/tokenpay/disconnect', {});
    $('walletError').textContent = r?.ok ? '' : r?.error || '断开失败，请重试';
    if (r?.ok) { $('walletNote').textContent = '已断开。如需彻底作废授权，请到 TokenDance 的「API 密钥」页删除对应的 Key。'; await loadWallet(); loadModelAccountBar().catch(() => {}); }
  });
}
(function walletAuto() {
  if (!TOKEN) return;
  if (!ME || $('app').hidden) return setTimeout(walletAuto, 400);
  const q = new URLSearchParams(location.search), st = q.get('tokenpay');
  if (WALLET_BACK[st] || location.hash === '#tokenpay') {
    q.delete('tokenpay');
    history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : ''));
    openWallet(st === 'connected' ? {note: WALLET_BACK[st]} : {error: WALLET_BACK[st] || ''}).catch(() => {});
  } else if (localStorage.getItem(FIRST_STEPS_KEY) === ME.team_id) {
    showFirstSteps();
  }
  seedTemplateTasks().catch(() => {});
  localStorage.removeItem('tm_team_setup');
  loadModelAccountBar().catch(() => {});
})();


/* ---------- 第 07 段：建团队后的第一步，以及第一次使用 AI 功能时的说明卡 ---------- */
async function showFirstSteps() {
  localStorage.removeItem(FIRST_STEPS_KEY);
  if (document.getElementById('firstSteps')) return;
  const r = await api('/api/model-account').catch(() => null);
  const trialOn = r?.ok && r.payer === 'credit';
  const amount = trialOn ? `${Number(r.trial_remaining).toFixed(2)} 元` : '';
  const d = document.createElement('dialog');
  d.className = 'usage-dialog team-setup-dialog'; d.id = 'firstSteps';
  d.innerHTML = trialOn
    ? `<div class="dh"><h2>团队建好了 · 可以直接使用 AI</h2></div><p>你有 ${amount} 赠送额度，不用配置 API Key，拆任务、AI 对话和 Agent 任务都能用。成员各用自己的额度，互不占用。</p><p class="sub">建议现在连接 TokenPay：额度用完后自动切换，任务不会中断。</p>
       <div class="row"><button class="btn" type="button" data-fs="task">添加第一项任务</button><button class="btn ghost" type="button" data-fs="wallet">连接 TokenPay</button><button class="btn ghost" type="button" data-fs="invite">邀请成员</button><button class="btn ghost" type="button" data-fs="close">直接进入</button></div>`
    : `<div class="dh"><h2>团队建好了</h2></div><p>先添加一项任务，或者邀请成员一起来。需要时随时可以开启 AI 协作。</p>
       <div class="row"><button class="btn" type="button" data-fs="task">添加第一项任务</button><button class="btn ghost" type="button" data-fs="invite">邀请成员</button><button class="btn ghost" type="button" data-fs="close">先随便看看</button></div>`;
  document.body.appendChild(d); d.showModal();
  const finish = () => { d.close(); d.remove(); };
  d.querySelector('[data-fs=close]').onclick = finish;
  d.querySelector('[data-fs=wallet]')?.addEventListener('click', () => { finish(); openWallet().catch(() => {}); });
  d.querySelector('[data-fs=task]').onclick = () => { finish(); if (typeof openHubNewTask === 'function') openHubNewTask(); };
  d.querySelector('[data-fs=invite]').onclick = () => { finish(); if (typeof hubManage === 'function') hubManage('team'); };
}
/* 所有 AI 入口先经过这里：本人有可用额度时直接执行 next；否则说明怎么开始使用 */
async function aiGate(next) {
  const r = await api('/api/model-account');
  if (!r?.ok || !r.blocked) return next();
  if (TOUR.root) endTour('skipped');
  const d = document.createElement('dialog');
  d.className = 'usage-dialog team-setup-dialog'; d.id = 'aiGate';
  d.innerHTML = r.trial_available
    ? `<div class="dh"><h2>开始使用 AI</h2></div><p>你有一份 ${Number(r.trial_amount).toFixed(0)} 元赠送额度可以领取，拆任务、AI 对话和 Agent 任务都能用，不过期。</p>
       <p class="bad" data-err role="alert"></p><div class="row"><button class="btn" type="button" data-g="claim">领取并继续</button><button class="btn ghost" type="button" data-g="close">先不用</button></div>`
    : `<div class="dh"><h2>${r.can_connect ? '连接 TokenPay 后继续' : '暂时不能使用 AI'}</h2></div><p>${esc(r.message)}。</p>
       <div class="row">${r.can_connect ? '<button class="btn" type="button" data-g="connect">连接 TokenPay</button>' : ''}<button class="btn ghost" type="button" data-g="close">知道了</button></div>`;
  document.body.appendChild(d); d.showModal();
  const done = () => { d.close(); d.remove(); };
  d.querySelector('[data-g=close]').onclick = done;
  d.querySelector('[data-g=connect]')?.addEventListener('click', () => { done(); openWallet().catch(() => {}); });
  d.querySelector('[data-g=claim]')?.addEventListener('click', e => withBtn(e.currentTarget, async () => {
    const c = await api('/api/model-account/platform-trial', {});
    if (!c?.ok) { d.querySelector('[data-err]').textContent = c?.error || '暂时无法领取赠送额度'; return; }
    done(); loadModelAccountBar().catch(() => {}); toast('赠送额度已到账', 'ok'); next();
  }));
}
window.aiGate = aiGate;


/* ---------- 第 09 段：欢迎页场景模板（静态示例任务，不调用模型） ---------- */
const TPL_KEY = 'tm_template_tasks';
const WL_TEMPLATES = {
  event: {label: '筹备一次活动', name: '活动筹备组', kind: 'general', brief: '筹备一次社团活动：确定时间地点、发布通知、准备物料，活动当天顺利进行。',
    tasks: [['确定活动时间和地点', '时间地点已确认并发到团队对话'], ['写活动通知', '通知包含时间、地点和报名方式'], ['准备物料清单', '列出物料、数量和负责人'], ['活动后总结', '写明参与人数和改进建议']]},
  doc: {label: '写一份方案或报告', name: '方案写作组', kind: 'general', brief: '完成一份方案或报告：确定提纲、分工写作、汇总定稿。',
    tasks: [['确定提纲', '提纲列出各章节和负责人'], ['收集资料', '资料上传到资料库并注明来源'], ['撰写初稿', '各章节初稿完成'], ['汇总定稿', '全文通读一遍，格式统一']]},
  web: {label: '做一个网页或小工具', name: '小工具开发组', kind: 'dev', brief: '做一个简单的网页或小工具：确定需求、做出页面、测试上线。',
    tasks: [['整理需求', '写清要做哪些功能', 'human'], ['画页面草图', '主要页面有草图', 'human'], ['完成第一版', '能在浏览器里打开使用', 'agent'], ['测试并修改', '列出的问题都已处理', 'agent']]},
};
async function seedTemplateTasks() {
  let m; try { m = JSON.parse(localStorage.getItem(TPL_KEY) || 'null'); } catch (_) { m = null; }
  if (!m || !ME || m.team !== ME.team_id) return;
  localStorage.removeItem(TPL_KEY);
  for (const item of (WL_TEMPLATES[m.tpl]?.tasks || [])) {
    const [title, criteria, mode] = item;
    if (mode === 'agent') {
      await api('/api/tasks', {title, accept: criteria, detail: '模板示例任务：打开电脑端后 AI 会自动领取执行，也可点任务改为人工完成。'}).catch(() => {});
    } else {
      await api('/api/human/tasks', {title, criteria, detail: '模板示例任务：可以直接点「让 AI 做」让网页 AI 起草初稿，或自己完成后点「提交成果」。', execution_mode: 'human'}).catch(() => {});
    }
  }
  SIG = ''; refresh().catch(() => {});
}
;
/* 自主注销：团队所有者注销团队，账号持有人注销账号。
   两步确认：先说明影响，再输入团队名称/账号名并验证密码；确认文字完全一致前注销按钮不可点。 */
const closureDialog = document.createElement('dialog'); closureDialog.className = 'closure-dialog'; document.body.appendChild(closureDialog);
closureDialog.addEventListener('close', () => { closureDialog.innerHTML = ''; });

function updateClosure() {
  const owner = !!(TOKEN && ACCOUNT && TEAM_STATE && !TEAM_STATE.token_only && TEAM_STATE.me === TEAM_STATE.owner_id);
  $('dissolveRow').hidden = !owner; $('closeAccountRow').hidden = !ACCOUNT;
  $('closureZone').hidden = !owner && !ACCOUNT;
}
function leaveSession(keepAccount) {
  ['tm_token', 'tm_tool', 'tm_entry'].forEach(k => localStorage.removeItem(k));
  Object.keys(localStorage).filter(k => k.startsWith('tm_project_')).forEach(k => localStorage.removeItem(k));
  if (!keepAccount) localStorage.removeItem('tm_saved_teams');
  if (keepAccount) localStorage.setItem('tm_entry', 'account');
  location.replace(location.pathname);
}
function closureModal(title, body, confirmText, submitLabel, submit) {
  closureDialog.innerHTML = `<form class="closure-form" method="dialog">
    <div class="closure-head"><span class="closure-badge" aria-hidden="true">!</span><h2>${esc(title)}</h2></div>
    ${body}
    <label class="closure-field"><span>请输入 <b>${esc(confirmText)}</b> 以确认</span><input name="confirm" autocomplete="off" spellcheck="false" required></label>
    <label class="closure-field"><span>账号密码</span><input name="password" type="password" autocomplete="current-password" required></label>
    <p class="closure-error" role="alert"></p>
    <div class="closure-actions"><button type="button" class="btn ghost" data-cancel>取消</button><button type="submit" class="btn danger" disabled>${esc(submitLabel)}</button></div>
  </form>`;
  const form = closureDialog.querySelector('form'), go = form.querySelector('[type=submit]');
  const ready = () => { go.disabled = form.elements.confirm.value.trim() !== confirmText || !form.elements.password.value; };
  form.addEventListener('input', ready);
  form.querySelector('[data-cancel]').onclick = () => closureDialog.close();
  form.onsubmit = e => {
    e.preventDefault(); if (go.disabled) return;
    withBtn(go, async () => {
      try { await submit(form.elements.confirm.value.trim(), form.elements.password.value); }
      catch (x) { form.querySelector('.closure-error').textContent = x.message || '操作失败'; form.elements.password.value = ''; ready(); }
    });
  };
  closureDialog.showModal();
  setTimeout(() => form.elements.confirm.focus(), 50);
}

$('dissolveTeam').onclick = () => {
  const name = TEAM_STATE?.team?.name || '';
  closureModal(`注销团队「${name}」`, `<ul class="closure-list">
      <li>所有成员（包括你）立即失去这个团队的访问权限，登录码和电脑端连接全部失效。</li>
      <li>团队的项目、任务、代码、对话、人员任务、资料库和账单记录一起从服务中移除。</li>
      <li>你的账号保留，可以继续创建或加入其他团队。</li>
      <li>服务器保留 7 天归档仅用于误操作恢复，之后自动清除；你无法自行恢复。</li>
    </ul>`, name, '永久注销团队', async (confirm, password) => {
    const r = await api('/api/team/dissolve', {confirm, password});
    if (!r.ok) throw Error(r.error || '注销失败');
    closureDialog.close(); toast(`团队「${r.team}」已注销`, 'ok');
    setTimeout(() => leaveSession(true), 900);
  });
};

async function openCloseAccount() {
  let plan;
  try { plan = await accountApi('closure'); } catch (x) { return toast(x.message, 'bad'); }
  const names = list => list.map(t => `「${esc(t.name)}」`).join('、');
  const blocked = plan.blocked.length ? `<div class="closure-blocked"><b>暂时不能注销</b>你是 ${names(plan.blocked)} 的所有者，团队里还有其他成员。请先在“团队与账号”中移除其他成员，或注销该团队后再注销账号。</div>` : '';
  closureModal('注销账号 ' + plan.username, `<ul class="closure-list">
      <li>账号和登录信息被删除，所有设备上的登录随即失效，该账号名之后可被重新注册。</li>
      ${plan.dissolve.length ? `<li>只有你一人的团队将一并注销：${names(plan.dissolve)}。</li>` : ''}
      ${plan.leave.length ? `<li>你将被移出：${names(plan.leave)}；你未完成的任务会释放给其他成员，历史记录保留。</li>` : ''}
      ${!plan.dissolve.length && !plan.leave.length ? '<li>你目前没有加入任何团队。</li>' : ''}
    </ul>${blocked}`, plan.username, '永久注销账号', async (confirm, password) => {
    await accountApi('delete', {confirm, password});
    closureDialog.close(); sessionStorage.setItem('tm_closed', '1');
    leaveSession(false);
  });
  if (plan.blocked.length) closureDialog.querySelectorAll('input,[type=submit]').forEach(x => { x.disabled = true; });
}
$('closeAccount').onclick = () => openCloseAccount();
if (sessionStorage.getItem('tm_closed')) { sessionStorage.removeItem('tm_closed'); $('loginerr').className = 'sub'; $('loginerr').textContent = '账号已注销。感谢使用 TeamAgent。'; }
;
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
;
/* 第 11 步：提醒铃铛、提醒抽屉与「团队设置 → 提醒」偏好。依赖 app.js 的 $ api esc toast TOKEN ME PROJECT_ID，
   workspace.js 的 mountManagement hubTab hubManage enterSettings，projects.js 的 chooseProject。动作按钮在第 12 步接入。 */
const notifyState = {unread: 0, items: [], page: 1, more: false, loading: false, prefs: null};
const notifyBell = $('notify-bell'), notifyDrawer = $('notify-drawer'), notifyList = $('notify-list');
const NOTIFY_PENDING = 'tm_notify_open';

function notifyAgo(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return '刚刚';
  if (s < 3600) return Math.floor(s / 60) + ' 分钟前';
  if (s < 86400) return Math.floor(s / 3600) + ' 小时前';
  return new Date(ts * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'});
}
function renderNotifyBadge(n) {
  notifyState.unread = n;
  const badge = $('notify-badge');
  badge.hidden = !n;
  badge.textContent = n > 99 ? '99+' : String(n);
  notifyBell.setAttribute('aria-label', n ? `提醒，${n} 条未读` : '提醒');
}
async function refreshNotifyCount() {
  if (!TOKEN || !ME) return;
  try { const r = await api('/api/notifications/unread'); if (r.ok) renderNotifyBadge(r.unread); } catch { /* 下一轮再试 */ }
}
function notifyItemHtml(n, i) {
  const items = n.count > 1 ? n.items.slice(-3).reverse().map(x => `<li>${esc(x.title)}</li>`).join('') : '';
  return `<li class="notify-item${n.read ? '' : ' unread'} sev-${esc(n.severity)}" data-notify="${i}">
    <div class="notify-main"><b>${esc(n.title)}</b><p>${esc(n.body)}</p>${items ? `<ul class="notify-sub">${items}</ul>` : ''}
    <time datetime="${new Date(n.deliver_at * 1000).toISOString()}">${notifyAgo(n.deliver_at)}</time></div>
    <div class="notify-actions" data-notify-actions></div>
    <div class="notify-ops">${(n.link || n.items[0]?.link) ? '<button type="button" class="btn ghost" data-notify-open>查看</button>' : ''}
      <details class="notify-more"><summary class="btn ghost">稍后</summary><div class="notify-menu">
        <button type="button" class="btn ghost" data-notify-snooze="1h">1 小时后提醒</button><button type="button" class="btn ghost" data-notify-snooze="tomorrow">明天提醒</button>
        ${n.type !== 'digest' ? '<button type="button" class="btn ghost" data-notify-mute>不再提示此类</button>' : ''}</div></details></div></li>`;
}
function renderNotify() {
  const list = notifyState.items;
  notifyList.innerHTML = list.length ? list.map(notifyItemHtml).join('') +
    (notifyState.more ? '<li class="notify-more-row"><button type="button" class="btn ghost" data-notify-page>加载更多</button></li>' : '')
    : '<li class="notify-empty">暂无提醒。有需要你处理的事情时会出现在这里。</li>';
  $('notify-read-all').disabled = !notifyState.unread;
}
async function loadNotify(more = false) {
  if (notifyState.loading || !TOKEN) return;
  notifyState.loading = true;
  const page = more ? notifyState.page + 1 : 1;
  try {
    const r = await api('/api/notifications?size=20&page=' + page);
    if (!r.ok) throw Error(r.error || '暂时无法读取提醒，请稍后再试');
    notifyState.items = more ? notifyState.items.concat(r.items) : r.items;
    notifyState.page = page; notifyState.more = r.has_more;
    renderNotifyBadge(r.unread); renderNotify();
  } catch (e) {
    notifyList.innerHTML = `<li class="notify-empty" role="alert">${esc(e.message)}</li>`;
  } finally { notifyState.loading = false; }
}
function openNotifyDrawer(on) {
  notifyDrawer.hidden = !on;
  notifyBell.setAttribute('aria-expanded', on);
  if (on) { loadNotify(); notifyDrawer.querySelector('h2').focus(); } else notifyBell.focus({preventScroll: true});
}
async function notifyAct(n, action, body) {
  const r = await api(`/api/notifications/${n.id}/${action}`, body || {});
  if (!r.ok) throw Error(r.error || '操作失败，请稍后再试');
  renderNotifyBadge(r.unread);
  return r;
}
/* 「查看」：同一项目直接打开任务的执行详情；其他项目先切换项目，切换完成后再打开 */
function openNotifyTarget(link) {
  const url = new URL(link, location.origin), project = url.searchParams.get('project') || 'default', [kind, id] = url.hash.slice(1).split('-');
  if (kind === 'brief' && /^\d+$/.test(id)) { openNotifyDrawer(false); openBrief(Number(id)); return; }
  if (kind === 'daily' && /^\d+$/.test(id)) { openNotifyDrawer(false); openDailyReport(Number(id)); return; }   // 日报草稿属于本人，不切换项目
  if (kind === 'todo') { openNotifyDrawer(false); document.querySelector('[data-workspace-todo]')?.click(); return; }
  if (kind === 'handover' && /^\d+$/.test(id)) { openNotifyDrawer(false); openHandover(Number(id)); return; }
  if (kind === 'prep' && /^\d+$/.test(id)) { openNotifyDrawer(false); openPrep(Number(id)); return; }
  if (kind === 'twin') { openNotifyDrawer(false); openTwinSettings(); return; }
  if (kind === 'memory') { openNotifyDrawer(false); id === 'digest' ? openDigest() : openMemory(); return; }   // 记忆属于团队，不切换项目   // 简报属于团队，不切换项目
  if (project !== PROJECT_ID) {
    sessionStorage.setItem(NOTIFY_PENDING, link);
    chooseProject(project);
    return;
  }
  openNotifyDrawer(false);
  if (kind === 'contract' && /^\d+$/.test(id)) { openContractDiff(Number(id)); return; }
  if (kind === 'rework' && /^\d+$/.test(id)) { openRework(Number(id)); return; }
  if (kind === 'task' && /^\d+$/.test(id)) {
    hubManage('activity');
    timelineTask = Number(id); timelineDetail();
    const detailEl = $('timeline-task');
    if (detailEl) {
      detailEl.classList.add('workspace-anchor');
      detailEl.closest('details')?.setAttribute('open', '');
      workspaceSection('timeline-task');
      requestAnimationFrame(() => {
        detailEl.scrollIntoView({behavior: 'smooth', block: 'center'});
        detailEl.querySelector('#timeline-close')?.focus({preventScroll: true});
      });
    }
  } else hubTab('list');
}
function resumeNotifyTarget() {
  const link = sessionStorage.getItem(NOTIFY_PENDING);
  if (!link) return;
  sessionStorage.removeItem(NOTIFY_PENDING);
  try { openNotifyTarget(link); } catch { /* 链接无效时留在工作台 */ }
}
notifyBell.addEventListener('click', () => openNotifyDrawer(notifyDrawer.hidden));
$('notify-close').addEventListener('click', () => openNotifyDrawer(false));
notifyDrawer.querySelector('.notify-foot').addEventListener('click', () => openNotifyDrawer(false));
notifyDrawer.addEventListener('keydown', e => { if (e.key === 'Escape') openNotifyDrawer(false); });
$('notify-read-all').addEventListener('click', async () => {
  try { await api('/api/notifications/read-all', {}); notifyState.items.forEach(n => { n.read = true; }); renderNotifyBadge(0); renderNotify(); }
  catch (e) { toast(e.message, 'bad'); }
});
notifyList.addEventListener('click', async e => {
  if (e.target.closest('[data-notify-page]')) return loadNotify(true);
  const li = e.target.closest('[data-notify]'); if (!li) return;
  const n = notifyState.items[Number(li.dataset.notify)];
  try {
    if (e.target.closest('[data-notify-open]')) {
      if (!n.read) { await notifyAct(n, 'read'); n.read = true; }
      return openNotifyTarget(n.link || n.items[0].link);
    }
    const snooze = e.target.closest('[data-notify-snooze]');
    if (snooze) { await notifyAct(n, 'snooze', {for: snooze.dataset.notifySnooze}); toast(snooze.dataset.notifySnooze === '1h' ? '1 小时后再提醒' : '明天再提醒', 'ok'); return loadNotify(); }
    if (e.target.closest('[data-notify-mute]')) {
      if (!confirm('不再接收这一类提醒？以后可以在团队设置 → 提醒中重新打开。')) return;
      await notifyAct(n, 'mute'); toast('已关闭这一类提醒', 'ok'); return loadNotify();
    }
  } catch (err) { toast(err.message, 'bad'); }
});
setInterval(() => { if (!document.hidden) refreshNotifyCount(); }, 30000);

/* 团队设置 → 提醒：成员只能在团队默认值基础上调低；管理员另可保存为团队默认值 */
const notifyPrefsBody = document.createElement('div');
notifyPrefsBody.id = 'notifyPrefsBody';
document.body.appendChild(notifyPrefsBody);
mountManagement('notify', '提醒', 'notifyPrefsBody');
function notifyPrefsHtml(p) {
  const e = p.effective, team = p.team, q = (p.mine.quiet || team.quiet || {start: '23:00', end: '08:00'});
  const box = (name, key, label, on, locked) => `<label class="check-field"><input type="checkbox" name="${name}" value="${esc(key)}" ${on ? 'checked' : ''} ${locked ? 'disabled' : ''}> ${esc(label)}${locked ? '（团队已关闭）' : ''}</label>`;
  return `<section class="set-card"><h3>提醒</h3><p class="set-scope">只影响你自己。免打扰期间的提醒会在结束后送达。</p>
  <form id="notify-prefs-form">
    <b class="np-title">提醒我哪些事</b>${notifyPicker('type', p.types, p.types.map(t => t.key).filter(k => e.types[k]), {own: true, locked: p.types.map(t => t.key).filter(k => team.types[k] === false)})}
    <b class="np-title">在哪里提醒</b><div class="np-ch">${p.channels.map(c => box('channel', c.key, c.label, e.channels[c.key], team.channels[c.key] === false)).join('')}</div>
    <div class="row"><div class="f"><label class="lb" for="np-start">免打扰开始</label><input id="np-start" name="start" type="time" value="${esc(q.start)}"></div>
      <div class="f"><label class="lb" for="np-end">免打扰结束</label><input id="np-end" name="end" type="time" value="${esc(q.end)}"></div>
      <div class="f"><label class="lb" for="np-limit">每天最多几条</label><input id="np-limit" name="limit" type="number" min="0" max="${team.daily_limit}" value="${e.daily_limit}"></div>
      <div class="f"><label class="lb" for="np-tz">时区</label><select id="np-tz" name="tz">${[...new Map([['Asia/Shanghai', '北京时间'], ['Asia/Tokyo', '东京'], ['Asia/Singapore', '新加坡'], ['Europe/London', '伦敦'], ['Europe/Paris', '巴黎'], ['America/New_York', '纽约'], ['America/Los_Angeles', '洛杉矶'], ...(['Asia/Shanghai', 'Asia/Tokyo', 'Asia/Singapore', 'Europe/London', 'Europe/Paris', 'America/New_York', 'America/Los_Angeles'].includes(e.tz) ? [] : [[e.tz, e.tz]])])].map(([k, v]) => `<option value="${esc(k)}" ${k === e.tz ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div></div>
    <div class="row"><button class="btn" type="submit" data-scope="mine">保存我的提醒设置</button>${p.can_edit_team ? '<button class="btn ghost" type="submit" data-scope="team">保存为团队默认值</button>' : ''}</div>
    <p class="sub" role="status" data-notify-prefs-msg></p>
  </form></section>`;
}
/* 第 11 段：提醒设置改为注册表。基础设置先渲染（会重置容器），其余区块并行加载，单个区块出错只影响它自己。
   group: 'org' 的区块属于「智能组织」分组，其余显示在「提醒」；都按登记的 order 排列，与返回先后无关。 */
const orgPrefsBody = document.createElement('div');
orgPrefsBody.id = 'orgPrefsBody';
document.body.appendChild(orgPrefsBody);
mountManagement('org', '智能组织', 'orgPrefsBody');
const NOTIFY_SECTIONS = [];
function registerNotifySection(sec) { NOTIFY_SECTIONS.push({order: NOTIFY_SECTIONS.length, group: 'notify', ...sec}); }
/* 重新读取某一张卡片时留在原位，不会跳到页面最后 */
function placeOrgCard(host) {
  const old = document.getElementById(host.id);
  if (old) old.replaceWith(host); else orgPrefsBody.appendChild(host);
}
async function loadSections(body, list) {
  const failed = await Promise.all(list.map(async x => {
    try { await x.load(); return null; } catch (err) { console.error('notify section failed', x.id, err); return x; }
  }));
  failed.filter(Boolean).forEach(x => {
    const card = document.createElement('section');
    card.className = 'set-card set-failed'; card.id = x.card;
    card.innerHTML = `<div><h3>${esc(x.title)}</h3><p class="sub" role="alert">这一项暂时没有读取到，其他设置不受影响。</p></div><button type="button" class="btn ghost" data-section-retry="${esc(x.id)}">重试</button>`;
    document.getElementById(x.card)?.remove();
    body.appendChild(card);
  });
  list.forEach(x => { const el = document.getElementById(x.card); if (el) body.appendChild(el); });
}
const sectionsOf = org => NOTIFY_SECTIONS.filter(x => (x.group === 'org') === org && (!x.feature || featureOn(x.feature))).sort((a, b) => a.order - b.order);
async function loadNotifyPrefs() {
  await loadNotifyPrefsCore();
  await loadSections(notifyPrefsBody, sectionsOf(false));
}
async function loadOrgPrefs() {
  if (!featureOn('org_view')) { orgPrefsBody.innerHTML = '<section class="set-card"><h3>智能组织</h3><p class="set-scope">还没有开启。团队所有者可以在「功能模块」里打开。</p></section>'; return; }
  if (!orgPrefsBody.querySelector('#org-metrics,#agent-cards')) orgPrefsBody.innerHTML = '';
  await loadSections(orgPrefsBody, sectionsOf(true));
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-section-retry]');
  if (!b) return;
  b.disabled = true;
  const x = NOTIFY_SECTIONS.find(v => v.id === b.dataset.sectionRetry), card = b.closest('.set-card');
  try { await x.load(); if (card.isConnected) card.remove(); loadSections(x.group === 'org' ? orgPrefsBody : notifyPrefsBody, []); }
  catch (err) { console.error('notify section failed', x.id, err); b.disabled = false; toast('还是没有读取到，请稍后再试', 'bad'); }
});
async function loadNotifyPrefsCore() {
  const r = await api('/api/notify/prefs');
  if (!r.ok) { notifyPrefsBody.innerHTML = `<p class="bad" role="alert">${esc(r.error || '暂时无法读取提醒设置，请稍后刷新')}</p>`; return; }
  notifyState.prefs = r;
  notifyPrefsBody.innerHTML = notifyPrefsHtml(r);
}
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'notify-prefs-form') return;
  e.preventDefault();
  const f = e.target, scope = e.submitter?.dataset.scope || 'mine', msg = f.querySelector('[data-notify-prefs-msg]');
  const pick = name => Object.fromEntries([...f.querySelectorAll(`input[name=${name}]`)].filter(x => !x.disabled || scope === 'team').map(x => [x.value, x.checked]));
  const body = {types: pick('type'), channels: pick('channel'), quiet: {start: f.start.value, end: f.end.value},
    daily_limit: Number(f.limit.value), tz: f.tz.value.trim() || 'Asia/Shanghai'};
  try {
    const r = await api(scope === 'team' ? '/api/notify/team-prefs' : '/api/notify/prefs', body);
    if (!r.ok) throw Error(r.error || '保存失败，请检查后重试');
    const savedText = scope === 'team' ? '团队默认值已保存，成员只能在此基础上调低。' : '我的提醒设置已保存。';
    await loadNotifyPrefs();
    const freshMsg = notifyPrefsBody.querySelector('#notify-prefs-form [data-notify-prefs-msg]');
    if (freshMsg) { freshMsg.textContent = savedText; freshMsg.classList.remove('bad'); }
  } catch (err) {
    const errMsg = notifyPrefsBody.querySelector('#notify-prefs-form [data-notify-prefs-msg]') || (msg?.isConnected ? msg : null);
    if (errMsg) { errMsg.textContent = `${err.message}。请检查设置后再点保存；如果一直失败，请刷新页面后重试。`; errMsg.classList.add('bad'); }
    else toast(`${err.message}。请刷新页面后重试。`, 'bad');
  }
});
document.addEventListener('toggle', e => {
  if (!e.target.open || !ME) return;
  if (e.target.id === 'manage-notify') loadNotifyPrefs().catch(() => {});
  if (e.target.id === 'manage-org') loadOrgPrefs().catch(() => {});
}, true);

/* 第 12 步：一键执行动作卡片。点动作 → 确认框（后果说明 + 可编辑参数）→ 用户确认 → 服务端重新校验后执行。
   改派的候选人不默认选中；排期调整先预览（不写入），预览后才能确认。 */
const actionDialog = document.createElement('dialog');
actionDialog.className = 'notify-action-dialog';
actionDialog.setAttribute('aria-labelledby', 'notify-action-title');
document.body.appendChild(actionDialog);
const ACTION_FIELDS = {text: ['催办内容', 'textarea'], note: ['换人说明', 'input'], title: ['任务目标', 'input'],
  accept: ['验收标准', 'textarea'], detail: ['任务说明', 'textarea']};
async function loadNotifyActions(li, n) {
  const host = li.querySelector('[data-notify-actions]');
  if (n.acted_at) { host.innerHTML = '<span class="sub">已处理</span>'; return; }
  const r = await api(`/api/notifications/${n.id}/actions`);
  if (!r.ok) { host.innerHTML = `<span class="sub bad">${esc(r.error || '暂时无法读取可执行的操作')}</span>`; return; }
  n.actions = r.actions.filter(a => a.allowed);
  const counts = {};
  n.actions.forEach(a => { counts[a.label] = (counts[a.label] || 0) + 1; });
  const renderBtn = (a, i) => {
    const tid = a.params?.task_id || a.task_id || '';
    const suffix = tid ? ` #${tid}` : '';
    const tip = a.consequence || a.target_title || '';
    return `<button type="button" class="btn ghost" data-notify-action="${i}"${tip ? ` title="${esc(tip)}"` : ''}>${esc(a.label + suffix)}</button>`;
  };
  if (n.actions.length <= 4) {
    host.innerHTML = n.actions.map(renderBtn).join('');
  } else {
    const head = n.actions.slice(0, 3).map(renderBtn).join('');
    const rest = n.actions.slice(3).map((a, idx) => renderBtn(a, idx + 3)).join('');
    host.innerHTML = `${head}<details class="notify-more-actions"><summary class="btn ghost">更多操作（+${n.actions.length - 3}）</summary><div class="notify-actions">${rest}</div></details>`;
  }
}
function actionFormHtml(a) {
  const fields = a.fields.filter(f => ACTION_FIELDS[f]).map(f => {
    const [label, tag] = ACTION_FIELDS[f], v = esc(a.params[f] ?? '');
    return `<label class="lb">${label}${tag === 'textarea' ? `<textarea name="${f}" rows="3">${v}</textarea>` : `<input name="${f}" value="${v}">`}</label>`;
  }).join('');
  const pick = a.candidates ? `<label class="lb">换给<select name="assignee" required><option value="" selected disabled>请选择成员</option>${
    a.candidates.map(m => `<option value="${m.id}">${esc(m.name)}</option>`).join('')}</select></label>` : '';
  return `<form method="dialog" class="notify-action-form"><h2 id="notify-action-title">${esc(a.label)}</h2>
    <p class="sub">${esc(a.consequence)}</p>${pick}${fields}
    ${a.preview ? '<div class="notify-preview" data-preview><button type="button" class="btn ghost" data-action-preview>先预览影响</button></div>' : ''}
    <div class="row"><button type="submit" class="btn" ${a.preview ? 'disabled' : ''}>确认执行</button><button type="button" class="btn ghost" data-action-cancel>取消</button></div>
    <p class="bad" role="alert" data-action-error></p></form>`;
}
function previewSummary(p) {
  const rows = (p.items || p.tasks || p.changes || []).slice(0, 8);
  return `<p>将排期 ${p.scheduled ?? rows.length} 项，冲突 ${p.conflict_count ?? 0} 项。确认后才会写入。</p>` +
    (rows.length ? '<ul>' + rows.map(x => `<li>${esc(x.title || ('#' + (x.id ?? x.task_id ?? '')))}</li>`).join('') + '</ul>' : '');
}
function openActionDialog(n, a) {
  actionDialog.innerHTML = actionFormHtml(a);
  const form = actionDialog.querySelector('form'), err = form.querySelector('[data-action-error]');
  form.querySelector('[data-action-cancel]').onclick = () => actionDialog.close();
  form.querySelector('[data-action-preview]')?.addEventListener('click', async e => {
    e.target.disabled = true;
    try {
      const r = await api(`/api/notifications/${n.id}/actions/${a.name}/preview`, {signal_id: a.signal_id, params: a.params});
      if (!r.ok) throw Error(r.error || '暂时无法预览，请稍后重试');
      form.querySelector('[data-preview]').innerHTML = previewSummary(r.preview);
      form.querySelector('[type=submit]').disabled = false;
    } catch (x) { err.textContent = x.message; e.target.disabled = false; }
  });
  form.onsubmit = async e => {
    e.preventDefault();
    const btn = form.querySelector('[type=submit]');
    if (btn.disabled) return;
    const params = {...a.params};
    for (const el of form.querySelectorAll('[name]')) params[el.name] = el.value;
    if (a.candidates && !params.assignee) { err.textContent = '请选择换给谁'; return; }
    btn.disabled = true; err.textContent = '';
    try {
      const r = await api(`/api/notifications/${n.id}/actions/${a.name}`, {signal_id: a.signal_id, params});
      if (!r.ok) throw Error(r.error || '执行失败，请稍后重试');
      actionDialog.close();
      n.acted_at = Date.now() / 1000;
      const nav = r.result?.navigate;
      if (typeof nav === 'string') openNotifyTarget(nav);
      else if (nav?.form === 'new_task') { openNotifyDrawer(false); openHubNewTask({...nav.prefill, source: `提醒 #${n.id}`}); }
      else { toast(r.already ? '这条提醒已经处理过' : `已${a.label}`, 'ok'); SIG = ''; refresh().catch(() => {}); loadNotify(); }
    } catch (x) { err.textContent = x.message; btn.disabled = false; }
  };
  actionDialog.showModal();
  (form.querySelector('select,textarea,input') || form.querySelector('[type=submit]')).focus();
}
notifyList.addEventListener('click', e => {
  const b = e.target.closest('[data-notify-action]'); if (!b) return;
  const n = notifyState.items[Number(b.closest('[data-notify]').dataset.notify)];
  openActionDialog(n, n.actions[Number(b.dataset.notifyAction)]);
});
/* 抽屉渲染后为每条未处理的提醒加载动作按钮 */
const renderNotifyBase = renderNotify;
renderNotify = function () {
  renderNotifyBase();
  notifyList.querySelectorAll('[data-notify]').forEach(li => {
    const n = notifyState.items[Number(li.dataset.notify)];
    if (n.type !== 'digest') loadNotifyActions(li, n).catch(() => {});
  });
};

/* 第 13 步：首屏项目雷达。只给团队所有者与管理员（服务端同样校验，成员调用返回 403）；
   与提醒共用同一批信号：这里只读取服务端排好序的最严重 3 条，不在前端重复计算。 */
const radarCard = $('radar-card'), radarList = $('radar-list');
const RADAR_SEV = {high: '严重', warn: '注意', info: '提示'};
let radarItems = [];
async function loadRadar() {
  if (!featureOn('proactive')) { if (radarCard) radarCard.hidden = true; return; }   /* 第 05 段：主动提醒关闭时不加载 */
  if (!radarCard) return;
  if (!ME || ME.role !== 'admin') { radarCard.hidden = true; return; }
  const r = await api('/api/radar');
  if (!r.ok) { radarCard.hidden = true; return; }
  radarItems = r.items || [];
  radarCard.hidden = false;
  radarCard.classList.toggle('empty', !radarItems.length);
  if (!radarItems.length) radarCard.open = false;
  else if (localStorage.getItem('tm_radar_closed') !== '1') radarCard.open = true;
  $('radar-count').textContent = radarItems.length
    ? `${r.total} 条风险${r.total > 3 ? ' · 显示最严重的 3 条' : ''}` : '目前没有需要你处理的风险';
  radarList.innerHTML = radarItems.map((x, i) => `<li class="radar-item sev-${esc(x.severity)}" data-radar="${i}">
    <span class="radar-sev">${esc(RADAR_SEV[x.severity] || '')}</span>
    <span class="radar-text"><button type="button" class="radar-go" data-radar-go title="${esc(x.body)}">${esc(x.title)}</button><span class="sub">${esc(x.body)}</span></span>
    ${x.action && x.notification ? `<button type="button" class="btn ghost" data-radar-act>${esc(x.action.label)}</button>` : ''}</li>`).join('');
}
radarCard?.querySelector('summary').addEventListener('click', e => {
  if (radarCard.classList.contains('empty')) { e.preventDefault(); return; }   // 没有风险时只占一行，不展开
  localStorage.setItem('tm_radar_closed', radarCard.open ? '1' : '0');
});
radarList?.addEventListener('click', async e => {
  const li = e.target.closest('[data-radar]'); if (!li) return;
  const x = radarItems[Number(li.dataset.radar)];
  if (e.target.closest('[data-radar-go]')) { if (x.link) openNotifyTarget(x.link); return; }
  if (!e.target.closest('[data-radar-act]')) return;
  try {
    const r = await api(`/api/notifications/${x.notification}/actions`);
    if (!r.ok) throw Error(r.error || '暂时无法读取可执行的操作，请稍后刷新');
    const a = r.actions.find(v => v.name === x.action.name && v.signal_id === x.signal && v.allowed);
    if (!a) throw Error('这条风险已经处理过或已经变化，请刷新雷达');
    openActionDialog({id: x.notification}, a);
  } catch (err) { toast(err.message, 'bad'); }
});
actionDialog.addEventListener('close', () => { loadRadar().catch(() => {}); });
const refreshNotifyCountBase = refreshNotifyCount;
refreshNotifyCount = async function () {
  loadRadar().catch(() => {});
  return refreshNotifyCountBase();
};

/* 团队设置 → 提醒：管理员可调整风险阈值，保存后服务端立即按新阈值重新评估 */
async function loadRadarSettings() {
  if (!featureOn('proactive')) return;   /* 第 05 段 */
  if (ME?.role !== 'admin') return;
  const r = await api('/api/proactive/settings');
  if (!r.ok) return;
  const host = document.createElement('section');
  host.className = 'set-card';
  host.id = 'radar-settings';
  host.innerHTML = `<h3>风险阈值（项目雷达）</h3><p class="set-scope">对整个团队生效，填 0 表示不检查这一项。</p>
    <form id="radar-settings-form"><div class="row">${r.fields.map(f => `<div class="f"><label class="lb" for="rs-${f.key}">${esc(f.label)}</label>
      <input id="rs-${f.key}" name="${f.key}" type="number" step="any" min="${f.min}" max="${f.max}" value="${esc(r.settings[f.key])}"></div>`).join('')}</div>
    <div class="row"><button class="btn" type="submit">保存风险阈值</button></div><p class="sub" role="status" data-radar-msg></p></form>`;
  notifyPrefsBody.querySelector('#radar-settings-form')?.closest('section')?.remove();
  notifyPrefsBody.appendChild(host);
}
registerNotifySection({id: 'loadRadarSettings', card: 'radar-settings', title: '风险阈值', order: 50, group: 'proactive', feature: 'proactive', load: loadRadarSettings});
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'radar-settings-form') return;
  e.preventDefault();
  e.stopImmediatePropagation();
  const f = e.target, msg = f.querySelector('[data-radar-msg]');
  const body = Object.fromEntries([...f.querySelectorAll('input[name]')].map(x => [x.name, Number(x.value)]));
  try {
    const r = await api('/api/proactive/settings', body);
    if (!r.ok) throw Error(r.error || '保存失败，请检查后重试');
    msg.textContent = '风险阈值已保存，雷达已按新阈值更新。'; msg.classList.remove('bad');
    loadRadar().catch(() => {});
  } catch (err) { msg.textContent = err.message; msg.classList.add('bad'); }
}, true);

/* 第 14 步：每日与每周简报。入口在雷达卡片与通知；只有所有者和管理员能打开（服务端校验）。 */
const briefDialog = document.createElement('dialog');
briefDialog.className = 'notify-action-dialog brief-dialog';
briefDialog.setAttribute('aria-labelledby', 'brief-title');
document.body.appendChild(briefDialog);
const BRIEF_SOURCE = {model: 'AI 整理', template: '模板版（模型暂不可用或校验未通过）'};
function briefListHtml(r) {
  return `<h2 id="brief-title">简报</h2><p class="sub">今天还可以生成 ${r.left_today} 份（含定时生成）。</p>
    <ul class="brief-list">${r.items.map(b => `<li><button type="button" class="radar-go" data-brief-open="${b.id}">${esc(b.title)} · ${esc(b.label)}</button>
      <span class="sub">${esc(BRIEF_SOURCE[b.source] || '')}${b.manual ? ' · 手动' : ''}</span></li>`).join('') || '<li class="sub">还没有简报</li>'}</ul>
    <div class="row">${ME?.role === 'admin' ? `<button type="button" class="btn" data-brief-now ${r.left_today ? '' : 'disabled'}>立即生成一份</button>` : ''}
    <button type="button" class="btn ghost" data-brief-close>关闭</button></div><p class="bad" role="alert" data-brief-err></p>`;
}
async function openBriefList() {
  const r = await api('/api/briefs');
  if (!r.ok) { toast(r.error || '暂时无法读取简报，请稍后刷新', 'bad'); return; }
  briefDialog.innerHTML = briefListHtml(r);
  if (!briefDialog.open) briefDialog.showModal();
}
async function openBrief(id) {
  const r = await api(`/api/briefs/${id}`);
  if (!r.ok) { toast(r.error || '暂时无法打开这份简报', 'bad'); return; }
  const b = r.brief;
  briefDialog.innerHTML = `<h2 id="brief-title">${esc(b.title)} · ${esc(b.label)}</h2><p class="sub">${esc(BRIEF_SOURCE[b.source] || '')}</p>
    <div class="brief-text">${esc(b.text).replace(/\n/g, '<br>')}</div>
    ${(b.data.top || []).length ? `<h3>最需要你处理</h3><ul class="brief-list">${b.data.top.map(x => `<li><button type="button" class="radar-go" data-brief-link="${esc(x.link)}">${esc(x.title)}</button><span class="sub">${esc(x.body)}</span></li>`).join('')}</ul>` : ''}
    <div class="row"><button type="button" class="btn ghost" data-brief-back>全部简报</button><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`;
  if (!briefDialog.open) briefDialog.showModal();
}
briefDialog.addEventListener('click', async e => {
  const t = e.target;
  if (t.closest('[data-brief-close]')) return briefDialog.close();
  if (t.closest('[data-brief-back]')) return openBriefList();
  const open = t.closest('[data-brief-open]'); if (open) return openBrief(Number(open.dataset.briefOpen));
  const link = t.closest('[data-brief-link]'); if (link) { briefDialog.close(); return openNotifyTarget(link.dataset.briefLink); }
  if (t.closest('[data-brief-now]')) {
    t.disabled = true;
    const r = await api('/api/briefs/generate', {kind: 'daily'});
    if (!r.ok) { briefDialog.querySelector('[data-brief-err]').textContent = r.error || '暂时无法生成简报，请稍后重试'; t.disabled = false; return; }
    openBrief(r.id); refreshNotifyCount();
  }
});
if (radarCard) {
  const briefBtn = document.createElement('button');
  briefBtn.type = 'button'; briefBtn.className = 'btn ghost radar-brief'; briefBtn.textContent = '简报';
  briefBtn.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); openBriefList(); });
  radarCard.querySelector('summary').appendChild(briefBtn);
}
async function loadBriefSettings() {
  if (!featureOn('proactive')) return;   /* 第 05 段 */
  if (ME?.role !== 'admin') return;
  const r = await api('/api/briefs/settings');
  if (!r.ok) return;
  const d = r.settings.daily, w = r.settings.weekly;
  const host = document.createElement('section');
  host.className = 'set-card';
  host.id = 'brief-settings';
  host.innerHTML = `<h3>简报</h3><p class="set-scope">发给所有者和管理员，每天最多生成 2 份。</p>
    <form id="brief-settings-form">
      <div class="set-line"><label class="check-field"><input type="checkbox" name="daily_on" ${d.on ? 'checked' : ''}> 每日简报</label><input name="daily_at" type="time" aria-label="每日简报生成时间" value="${esc(d.at)}"></div>
      <div class="set-line"><label class="check-field"><input type="checkbox" name="weekly_on" ${w.on ? 'checked' : ''}> 每周简报</label><select name="weekday" aria-label="每周哪天">${[...'一二三四五六日'].map((n, i) => `<option value="${i}" ${i === w.weekday ? 'selected' : ''}>周${n}</option>`).join('')}</select><input name="weekly_at" type="time" aria-label="每周简报生成时间" value="${esc(w.at)}"></div>
    <div class="row"><button class="btn" type="submit">保存简报设置</button></div><p class="sub" role="status" data-brief-msg></p></form>`;
  notifyPrefsBody.querySelector('#brief-settings-form')?.closest('section')?.remove();
  notifyPrefsBody.appendChild(host);
}
registerNotifySection({id: 'loadBriefSettings', card: 'brief-settings', title: '简报', order: 40, group: 'proactive', feature: 'proactive', load: loadBriefSettings});
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'brief-settings-form') return;
  e.preventDefault();
  e.stopImmediatePropagation();
  const f = e.target, msg = f.querySelector('[data-brief-msg]');
  const body = {daily: {on: f.daily_on.checked, at: f.daily_at.value}, weekly: {on: f.weekly_on.checked, at: f.weekly_at.value, weekday: Number(f.weekday.value)}};
  try {
    const r = await api('/api/briefs/settings', body);
    if (!r.ok) throw Error(r.error || '保存失败，请检查后重试');
    msg.textContent = '简报设置已保存。'; msg.classList.remove('bad');
  } catch (err) { msg.textContent = err.message; msg.classList.add('bad'); }
}, true);

/* 第 15 步：团队设置 → 提醒 → 群机器人。只有所有者和管理员能看到与配置（服务端同样校验）；
   用户只需粘贴一次群机器人链接：平台自动识别，先往群里试发，送达后才保存。链接与密钥只写不读。 */
const NOTIFY_IMPORTANT = ['brief', 'high'], NOTIFY_USUAL = ['brief', 'high', 'task_overdue', 'deadline_risk', 'blocked_chain', 'review_backlog', 'deadline_near', 'budget_alert'];
const NOTIFY_GROUPS = [['进度与截止', ['brief', 'high', 'task_overdue', 'deadline_risk', 'deadline_near', 'my_deadline', 'daily_plan', 'daily_report', 'team_digest']],
  ['协作与验收', ['upstream_delivered', 'blocked_chain', 'contract_unconfirmed', 'contract_changed', 'review_backlog', 'review_rejected', 'no_device', 'device_offline', 'member_silent']],
  ['费用', ['cost_anomaly', 'budget_alert']], ['其他', []]];
/* 推送范围：先选档位，需要时再展开逐项调整。勾选框始终是实际提交的内容。 */
function notifyPicker(name, types, selected, {none = false, disabled = false, locked = [], own = false} = {}) {
  const keys = types.map(t => t.key), has = new Set(keys);
  const important = has.has('high') ? NOTIFY_IMPORTANT : ['brief', 'task_overdue', 'deadline_risk', 'blocked_chain'];
  const sets = [none && ['none', '不发送', own ? '全部关闭' : '只在站内提醒', []], ['important', '只发重要的', has.has('high') ? '简报和高风险' : '简报、超时和阻塞', important], ['usual', '常用', has.has('high') ? '再加上超时、阻塞和截止' : '再加上审核、截止和预算', [...new Set([...important, ...NOTIFY_USUAL])]], ['all', '全部', '所有提醒都发', keys]]
    .filter(Boolean).map(([k, a, b, v]) => [k, a, b, v.filter(x => has.has(x) && !locked.includes(x))]);
  const same = v => v.length === selected.length && v.every(x => selected.includes(x));
  const now = sets.find(s => same(s[3]))?.[0] || 'custom', off = disabled ? 'disabled' : '';
  const used = new Set(NOTIFY_GROUPS.flatMap(g => g[1]));
  const box = t => `<label class="check-field"><input type="checkbox" name="${name}" value="${esc(t.key)}" ${selected.includes(t.key) ? 'checked' : ''} ${locked.includes(t.key) ? 'disabled' : off}> ${esc(t.label)}${locked.includes(t.key) ? '（团队已关闭）' : ''}</label>`;
  return `<div class="np" data-np="${name}"><div class="np-sets" role="radiogroup" aria-label="推送范围">${sets.map(([k, a, b, v]) => `<label class="np-set"><input type="radio" name="${name}-set" value="${k}" data-keys="${esc(v.join(','))}" ${k === now ? 'checked' : ''} ${off}><b>${a}</b><span>${b}</span></label>`).join('')}</div>
    <details class="np-more" ${now === 'custom' ? 'open' : ''}><summary>逐项选择</summary>${NOTIFY_GROUPS.map(([label, list]) => {
      const items = types.filter(t => label === '其他' ? !used.has(t.key) : list.includes(t.key));
      return items.length ? `<div class="np-group"><b>${label}</b><div>${items.map(box).join('')}</div></div>` : '';
    }).join('')}</details></div>`;
}
notifyPrefsBody.addEventListener('change', e => {
  const np = e.target.closest('[data-np]'); if (!np) return;
  const boxes = [...np.querySelectorAll('input[type=checkbox]')], radios = [...np.querySelectorAll('input[type=radio]')];
  if (e.target.type === 'radio') { const on = e.target.dataset.keys.split(','); boxes.forEach(x => { if (!x.disabled) x.checked = on.includes(x.value); }); }
  else {
    const on = boxes.filter(x => x.checked).map(x => x.value).sort().join();
    radios.forEach(r => { r.checked = r.dataset.keys.split(',').filter(Boolean).sort().join() === on; });
  }
  const bot = np.closest('[data-bot]');
  if (bot) saveBot(bot.dataset.bot, {types: boxes.filter(x => x.checked).map(x => x.value)});
});
const BOT_GUIDE = {
  feishu: {steps: ['在飞书群里打开「设置 → 群机器人 → 添加机器人」，选择「自定义机器人」', '名称随意，添加后复制它给出的链接']},
  dingtalk: {steps: ['在钉钉群里打开「群设置 → 机器人 → 添加机器人」，选择「自定义」', '安全设置勾选「自定义关键词」，填 TeamAgent，完成后复制链接']},
  wecom: {steps: ['在企业微信群里打开右上角菜单，选择「添加群机器人 → 新创建一个机器人」', '名称随意，添加后复制它给出的链接']},
};
const BOT_HOSTS = {'open.feishu.cn': 'feishu', 'open.larksuite.com': 'feishu', 'oapi.dingtalk.com': 'dingtalk', 'qyapi.weixin.qq.com': 'wecom'};
/* 粘贴内容里可能带说明文字或密钥：取出链接，钉钉的 SEC 密钥也一并识别 */
function readBotPaste(text) {
  const url = (String(text).match(/https:\/\/[^\s"'<>，。；]+/) || [''])[0], secret = (String(text).match(/\bSEC[0-9a-zA-Z]{20,}\b/) || [''])[0];
  let kind = ''; try { kind = BOT_HOSTS[new URL(url).hostname] || ''; } catch { /* 还没粘贴完整 */ }
  return {url, secret, kind};
}
function botHtml(b, types) {
  const bad = b.enabled && b.last_status === 'failed';
  const state = !b.enabled ? ['已停用', 'off'] : bad ? ['发送失败', 'bad'] : ['已连接', 'ok'];
  return `<li class="bot-item" data-bot="${b.id}"><div class="bot-row"><img class="bot-mark" src="/s/img/brands/${esc(b.kind)}.png" alt="" width="36" height="36">
      <div class="bot-name"><b>${esc(b.name)}</b><span class="bot-state ${state[1]}">${state[0]}</span></div>
      <button type="button" class="btn ghost" data-bot-test ${b.enabled ? '' : 'hidden'}>发测试消息</button><button type="button" class="btn ghost" data-bot-toggle="${b.enabled ? 'off' : 'on'}">${b.enabled ? '停用' : '重新启用'}</button><button type="button" class="btn ghost" data-bot-del>删除</button></div>
    ${bad || b.disabled_reason ? `<p class="bad" role="status">${esc(b.disabled_reason || b.last_detail)}</p>` : ''}
    ${notifyPicker('bt-' + b.id, types, b.types)}</li>`;
}
async function saveBot(id, body) {
  const r = await api(`/api/channels/${id}`, body).catch(() => null);
  toast(r?.ok ? '已保存' : r?.error || '保存失败，请稍后重试', r?.ok ? 'ok' : 'bad');
  return r;
}
async function loadBots() {
  if (ME?.role !== 'admin') return;
  const r = await api('/api/channels');
  if (!r.ok) return;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'bot-settings';
  host.innerHTML = `<h3>群机器人</h3><p class="set-scope">把简报和风险提醒发到团队的群里。</p>
    ${r.items.length ? `<ul class="bot-list">${r.items.map(b => botHtml(b, r.types)).join('')}</ul>` : ''}
    <div class="bot-kinds" role="group" aria-label="选择要连接的平台">${r.kinds.map(k => `<button type="button" class="bot-kind" data-bot-kind="${k.key}" aria-pressed="false"><img class="bot-mark" src="/s/img/brands/${k.key}.png" alt="" width="36" height="36"><b>${esc(k.label)}</b><span>连接</span></button>`).join('')}</div>
    <form id="bot-add-form" hidden></form>`;
  host.dataset.kinds = JSON.stringify(Object.fromEntries(r.kinds.map(k => [k.key, k.label])));
  const old = notifyPrefsBody.querySelector('#bot-settings');
  if (old) old.replaceWith(host); else notifyPrefsBody.appendChild(host);
}
function openBotForm(kind) {
  const host = document.getElementById('bot-settings'), f = host.querySelector('form'), label = JSON.parse(host.dataset.kinds)[kind];
  host.querySelectorAll('[data-bot-kind]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.botKind === kind)));
  f.hidden = false; f.dataset.kind = kind;
  f.innerHTML = `<ol class="bot-steps">${BOT_GUIDE[kind].steps.map(s => `<li>${esc(s)}</li>`).join('')}<li>回到这里，点「粘贴并连接」。群里会收到一条确认消息</li></ol>
    <div class="bot-paste"><input name="webhook" type="password" autocomplete="off" aria-label="${esc(label)}机器人链接" placeholder="也可以在这里按 Ctrl+V 粘贴链接"><button class="btn" type="submit">粘贴并连接</button></div>
    <label class="bot-secret" hidden>签名密钥<input name="secret" type="password" autocomplete="off" placeholder="从机器人的安全设置里复制"></label>
    <p role="status" data-bot-msg></p>`;
  f.querySelector('input').focus({preventScroll: true});
}
registerNotifySection({id: 'loadBots', card: 'bot-settings', title: '群机器人', order: 10, group: 'channels', load: loadBots});
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'bot-add-form') return;
  e.preventDefault(); e.stopImmediatePropagation();
  const f = e.target, msg = f.querySelector('[data-bot-msg]'), go = f.querySelector('button[type=submit]');
  const say = (text, bad) => { msg.textContent = text; msg.classList.toggle('bad', !!bad); };
  if (!f.webhook.value.trim()) {
    const clip = await navigator.clipboard?.readText?.().catch(() => '') || '';
    if (!readBotPaste(clip).kind) { f.webhook.focus(); return say(clip ? '剪贴板里不是群机器人链接，请先在群里复制链接。' : '浏览器没有允许读取剪贴板，请点一下输入框，再按 Ctrl+V 粘贴。', true); }
    f.webhook.value = clip;
  }
  const got = readBotPaste(f.webhook.value);
  if (!got.kind) return say('这不是群机器人链接，请回到群里完整复制。', true);
  const label = JSON.parse(document.getElementById('bot-settings').dataset.kinds)[got.kind];
  go.disabled = true; say(`正在连接${label}…`);
  const r = await api('/api/channels', {webhook: got.url, secret: f.secret.value.trim() || got.secret, types: NOTIFY_IMPORTANT, verify: true}).catch(() => null);
  go.disabled = false;
  if (!r?.ok) {
    say(r?.error || '网络不稳定，请重试。', true);
    if (r?.need_secret) { f.querySelector('.bot-secret').hidden = false; go.textContent = '连接'; f.secret.focus(); }
    return;
  }
  toast(`${label}群已连接，请到群里查看确认消息`, 'ok');
  loadBots();
}, true);
notifyPrefsBody.addEventListener('click', async e => {
  const kind = e.target.closest('[data-bot-kind]');
  if (kind) return openBotForm(kind.dataset.botKind);
  const li = e.target.closest('[data-bot]'); if (!li) return;
  const id = li.dataset.bot, b = e.target;
  try {
    let r;
    if (b.closest('[data-bot-test]')) { b.disabled = true; r = await api(`/api/channels/${id}/test`, {}); toast(r.ok && r.sent ? '测试消息已发送' : (r.detail || r.error || '发送失败'), r.ok && r.sent ? 'ok' : 'bad'); }
    else if (b.closest('[data-bot-toggle]')) r = await api(`/api/channels/${id}`, {enabled: b.dataset.botToggle === 'on'});
    else if (b.closest('[data-bot-del]')) { if (!confirm('删除这个群机器人？之后的提醒不再发到这个群。')) return; r = await api(`/api/channels/${id}/delete`, {}); }
    else return;
    if (r && !r.ok) throw Error(r.error || '操作失败，请稍后重试');
    loadBots();
  } catch (err) { toast(err.message, 'bad'); }
});

/* 外部消息里的“在 TeamAgent 中处理”：#signal-<编号> / #brief-<编号>；Studio 提醒行：#task- / #rework- / #contract-。未登录时先记下，登录后再定位到原来的提醒。 */
const HASH_TARGET = 'tm_hash_target';
if (/^#(signal|brief|task|rework|contract|daily|handover|prep)-\d+$/.test(location.hash) || /^#twin-claim-\d+$/.test(location.hash)) sessionStorage.setItem(HASH_TARGET, location.hash);
async function openHashTarget() {
  const h = sessionStorage.getItem(HASH_TARGET); if (!h || !ME) return;
  sessionStorage.removeItem(HASH_TARGET);
  const [kind, id] = h.slice(1).split('-');
  if (kind === 'brief') return openBrief(Number(id));
  if (kind !== 'signal') return openNotifyTarget(`/app?project=${encodeURIComponent(new URLSearchParams(location.search).get('project') || PROJECT_ID)}${h}`);   // Studio 提醒行直接打开任务 / 退回详情 / 约定对比
  const r = await api(`/api/signals/${id}/open`);
  if (!r.ok) { toast(r.error || '没有找到这条提醒', 'bad'); return; }
  openNotifyTarget(r.link);
}
const resumeNotifyTargetBase = resumeNotifyTarget;
resumeNotifyTarget = function () {
  resumeNotifyTargetBase();
  openHashTarget().catch(() => {});
};

/* 第 16 步：邮件提醒。邮箱验证后才接收；按类型选择哪些提醒另发邮件；网站管理员未配置发信邮箱时整体不可用并说明原因。 */
async function loadEmailPrefs() {
  const [r, p] = await Promise.all([api('/api/me/email'), Promise.resolve(notifyState.prefs)]);
  if (!r.ok || !p) return;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'email-settings';
  const types = p.types.filter(t => !['channel_disabled', 'digest'].includes(t.key));
  host.innerHTML = `<h3>邮件提醒</h3><p class="set-scope">重要提醒另发一份到你的邮箱，可随时退订。</p>
    ${!r.available ? `<p role="status">${esc(r.reason)}</p>` : !r.has_account ? '<p class="sub">用登录码进入的成员没有账号，无法绑定邮箱。请用账号登录后再设置。</p>' : `
    <form id="email-form"><div class="row"><div class="f"><label class="lb" for="em-addr">接收提醒的邮箱</label><input id="em-addr" name="email" type="email" value="${esc(r.email)}" autocomplete="email"></div>
      <div class="f"><span class="lb">状态</span><b class="${r.verified ? 'ok' : 'warn'}">${r.email ? (r.verified ? '已验证' : '未验证，验证后才会接收') : '未填写'}</b></div></div>
      <div class="row"><button class="btn ghost" type="submit" data-email-step="send">发送验证码</button>
        <input name="code" inputmode="numeric" maxlength="6" placeholder="6 位验证码" aria-label="验证码"><button class="btn ghost" type="submit" data-email-step="verify">验证</button></div>
      <b class="np-title">哪些提醒另发邮件</b>${notifyPicker('email_type', types, types.map(t => t.key).filter(k => p.effective.email_types?.[k]), {none: true, disabled: !r.verified})}
      <div class="row"><button class="btn" type="submit" data-email-step="types" ${r.verified ? '' : 'disabled'}>保存邮件提醒</button></div>
      <p class="sub" role="status" data-email-msg></p></form>`}`;
  notifyPrefsBody.querySelector('#email-settings')?.remove();
  notifyPrefsBody.querySelector('section')?.after(host);
  const addr = host.querySelector('#em-addr'), stat = addr?.closest('.row')?.querySelector('b');
  const syncStat = () => { if (!addr || !stat) return; const v = addr.value.trim(); if (v && v !== (r.email || '')) { stat.textContent = '未保存，点“发送验证码”后保存'; stat.className = 'warn'; } };
  addr?.addEventListener('input', syncStat); setTimeout(syncStat, 300);   /* 浏览器自动填充后也同步状态 */
}
registerNotifySection({id: 'loadEmailPrefs', card: 'email-settings', title: '邮件提醒', order: 20, group: 'channels', load: loadEmailPrefs});
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'email-form') return;
  e.preventDefault(); e.stopImmediatePropagation();
  const f = e.target, msg = f.querySelector('[data-email-msg]'), step = e.submitter?.dataset.emailStep;
  try {
    let r;
    if (step === 'send') r = await api('/api/me/email', {email: f.email.value.trim()});
    else if (step === 'verify') r = await api('/api/me/email/verify', {code: f.code.value.trim()});
    else r = await api('/api/notify/prefs', {email_types: Object.fromEntries([...f.querySelectorAll('input[name=email_type]')].map(x => [x.value, x.checked]))});
    if (!r.ok) throw Error(r.error || '操作失败，请稍后重试');
    msg.classList.remove('bad');
    msg.textContent = step === 'send' ? '验证码已发送，10 分钟内有效。' : step === 'verify' ? '邮箱已验证。' : '邮件提醒已保存。';
    if (step !== 'send') loadNotifyPrefs();
  } catch (err) { msg.textContent = err.message; msg.classList.add('bad'); }
}, true);

/* 第 17 步：约定对比、退回详情与修改建议（成员侧提醒的“查看”目标） */
async function openContractDiff(id) {
  const r = await api(`/api/contracts/${id}/diff`);
  if (!r.ok) { toast(r.error || '暂时无法打开这项约定，请稍后刷新', 'bad'); return; }
  const fmt = v => Array.isArray(v) ? v.join('\n') : String(v ?? '');
  const rows = Object.keys(r.labels).map(k => {
    const changed = r.changed.includes(k);
    return `<section class="diff-field${changed ? ' changed' : ''}"><h3>${esc(r.labels[k])}${changed ? '（已修改）' : ''}</h3>
      ${r.previous && changed ? `<p class="sub">上一版本（v${r.previous.version}）</p><pre class="diff-old">${esc(fmt(r.previous[k]))}</pre>` : ''}
      <p class="sub">当前版本（v${r.current.version}）</p><pre>${esc(fmt(r.current[k]))}</pre></section>`;
  }).join('');
  briefDialog.innerHTML = `<h2>约定对比：${esc(r.current.title)}</h2>
    <p class="sub">${r.previous ? `改了 ${r.changed.length ? r.changed.map(k => esc(r.labels[k])).join('、') : '措辞'}。请按新版本核对你的任务。` : '没有找到上一版本，只显示当前内容。'}</p>
    ${rows}<div class="row">${r.current.task_id ? `<button type="button" class="btn ghost" data-brief-link="/app?project=${encodeURIComponent(PROJECT_ID)}#task-${r.current.task_id}">打开上游任务</button>` : ''}<button type="button" class="btn ghost" data-brief-close>关闭</button></div>`;
  if (!briefDialog.open) briefDialog.showModal();
}
async function openRework(id) {
  briefDialog.innerHTML = '<h2>退回详情</h2><p class="sub">正在读取未通过的验收项和修改建议…</p>';
  if (!briefDialog.open) briefDialog.showModal();
  const r = await api(`/api/tasks/${id}/rework-advice`);
  if (!r.ok) { briefDialog.innerHTML = `<h2>退回详情</h2><p class="sub">${esc(r.error || '暂时无法读取退回详情，请稍后再试')}</p><div class="row"><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`; return; }
  const items = r.items.length ? `<ul class="brief-list">${r.items.map(x => `<li><b>${esc(x.criterion)}</b>${x.evidence ? `<span class="sub">${esc(x.evidence)}</span>` : ''}${x.fix ? `<span class="sub">建议：${esc(x.fix)}</span>` : ''}</li>`).join('')}</ul>` : '<p class="sub">审核没有列出具体的验收项，请参考审核意见。</p>';
  const advice = r.advice ? `<div class="brief-text">${esc(r.advice).replace(/\n/g, '<br>')}</div>`
    : `<p class="sub">${r.advice_state === 'pending' ? 'AI 修改建议正在生成，稍后重新打开即可看到。' : '这次没有生成 AI 修改建议，请按上面的验收项修改。'}</p>`;
  briefDialog.innerHTML = `<h2>退回详情</h2>${r.summary ? `<p>审核意见：${esc(r.summary)}</p>` : ''}
    <h3>没有通过的验收项</h3>${items}<h3>AI 修改建议</h3>${advice}
    <div class="row"><button type="button" class="btn" data-brief-link="/app?project=${encodeURIComponent(PROJECT_ID)}#task-${id}">去修改并再次提交</button><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`;
}

/* 第 18 步：日报草稿（只有本人可见；不会自动发出，只有点“发到团队对话”才发送）与今日计划、日报的时间设置 */
const DAILY_SOURCE = {model: 'AI 整理', template: '模板整理（模型暂不可用）'};
async function openDailyReport(id) {
  const r = await api(`/api/me/daily/reports/${id}`);
  if (!r.ok) { toast(r.error || '暂时无法打开这份日报草稿', 'bad'); return; }
  const d = r.report, sent = d.state === 'sent';
  briefDialog.innerHTML = `<h2>日报草稿 · ${esc(d.day)}</h2><p class="sub">${esc(DAILY_SOURCE[d.source] || '')} · 只有你能看到${sent ? ' · 已发到团队对话' : ''}</p>
    <form id="daily-form"><label class="lb" for="daily-text">内容（可以先修改）</label><textarea id="daily-text" name="text" rows="10">${esc(d.text)}</textarea>
    <div class="row"><button class="btn" type="submit" data-daily-send>发到团队对话</button><button class="btn ghost" type="button" data-daily-save>只保存</button>
    <button class="btn ghost" type="button" data-brief-close>不发，关闭</button></div><p class="sub" role="status" data-daily-msg>点“发到团队对话”才会发送到当前项目的团队对话；不发也没关系。</p></form>`;
  briefDialog.dataset.daily = String(id);
  if (!briefDialog.open) briefDialog.showModal();
}
briefDialog.addEventListener('click', async e => {
  const save = e.target.closest('[data-daily-save]');
  if (!save) return;
  const id = briefDialog.dataset.daily, msg = briefDialog.querySelector('[data-daily-msg]');
  const r = await api(`/api/me/daily/reports/${id}`, {text: briefDialog.querySelector('#daily-text').value});
  msg.textContent = r.ok ? '已保存，没有发送。' : (r.error || '保存失败，请稍后再试');
});
briefDialog.addEventListener('submit', async e => {
  if (e.target.id !== 'daily-form') return;
  e.preventDefault();
  const btn = e.target.querySelector('[data-daily-send]'), msg = e.target.querySelector('[data-daily-msg]');
  btn.disabled = true;
  const r = await api(`/api/me/daily/reports/${briefDialog.dataset.daily}/send`, {text: e.target.text.value});
  btn.disabled = false;
  if (!r.ok) { msg.textContent = r.error || '发送失败，请稍后再试'; return; }
  briefDialog.close(); toast('日报已发到团队对话', 'ok');
});
async function loadDailySettings() {
  if (!featureOn('proactive')) return;   /* 第 05 段 */
  const r = await api('/api/me/daily/settings');
  if (!r.ok) return;
  const p = r.settings.plan, d = r.settings.report;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'daily-settings';
  host.innerHTML = `<h3>今日计划与日报草稿</h3><p class="set-scope">工作日按时生成，只有你能看到，不会自动发出。</p>
    <form id="daily-settings-form">
      <div class="set-line"><label class="check-field"><input type="checkbox" name="plan_on" ${p.on ? 'checked' : ''}> 今日计划</label><input name="plan_at" type="time" aria-label="今日计划生成时间" value="${esc(p.at)}"></div>
      <div class="set-line"><label class="check-field"><input type="checkbox" name="report_on" ${d.on ? 'checked' : ''}> 日报草稿</label><input name="report_at" type="time" aria-label="日报草稿生成时间" value="${esc(d.at)}"></div>
    <div class="row"><button class="btn" type="submit">保存</button><button class="btn ghost" type="button" data-daily-now>现在生成日报草稿</button></div>
    <p class="sub" role="status" data-daily-set-msg></p></form>`;
  notifyPrefsBody.querySelector('#daily-settings')?.remove();
  notifyPrefsBody.appendChild(host);
}
notifyPrefsBody.addEventListener('submit', async e => {
  if (e.target.id !== 'daily-settings-form') return;
  e.preventDefault();
  const f = e.target, msg = f.querySelector('[data-daily-set-msg]');
  const r = await api('/api/me/daily/settings', {plan: {on: f.plan_on.checked, at: f.plan_at.value}, report: {on: f.report_on.checked, at: f.report_at.value}});
  msg.textContent = r.ok ? '已保存' : (r.error || '保存失败，请稍后再试');
});
notifyPrefsBody.addEventListener('click', async e => {
  const btn = e.target.closest('[data-daily-now]');
  if (!btn) return;
  btn.disabled = true;
  const r = await api('/api/me/daily/reports/generate', {});
  btn.disabled = false;
  if (!r.ok) { notifyPrefsBody.querySelector('[data-daily-set-msg]').textContent = r.error || '暂时无法生成，请稍后再试'; return; }
  openDailyReport(r.id);
});
registerNotifySection({id: 'loadDailySettings', card: 'daily-settings', title: '今日计划与日报草稿', order: 30, group: 'proactive', feature: 'proactive', load: loadDailySettings});

/* 第 19 步：组织。顶栏菜单里的“组织”入口只对有组织角色的账号显示；团队设置 → 账号与团队里由团队所有者决定是否加入组织。 */
async function loadOrgEntry() {
  if (!featureOn('org_view')) { document.getElementById('org-link')?.remove(); return; }   /* 第 05 段：智能组织关闭时不加载 */
  const menu = document.querySelector('header.top .compact-menu .menu-items');
  if (!menu || document.getElementById('org-link')) return;
  try {
    const r = await api('/api/orgs');
    if (!r.ok || !r.orgs?.length) return;
    const a = document.createElement('a');
    a.id = 'org-link'; a.className = 'btn ghost'; a.href = '/org'; a.textContent = '智能组织';
    menu.prepend(a);
  } catch { /* 没有账号会话时不显示 */ }
}
async function loadTeamOrg() {
  if (!featureOn('org_view')) return;   /* 第 05 段 */
  const host = document.getElementById('teamDialog');
  if (!host) return;
  const r = await api('/api/team/org');
  if (!r.ok) return;
  let card = document.getElementById('team-org-card');
  if (!card) { card = document.createElement('section'); card.id = 'team-org-card'; card.className = 'set-card'; host.appendChild(card); }
  card.innerHTML = `<h3>组织</h3><p class="set-scope">作用对象：整个团队。加入组织后，组织只能只读查看：${r.shares.map(esc).join('、')}；看不到：${r.never.map(esc).join('、')}。</p>
    ${r.org ? `<p>已加入组织「${esc(r.org.name)}」。</p>${r.owner ? '<button type="button" class="btn ghost" data-org-leave>退出组织</button><span class="sub">退出后组织立即无法再读取本团队的数据。</span>' : ''}`
      : '<p class="sub">本团队没有加入组织，行为与以前完全一样。</p>'}
    ${r.owner && !r.org ? `<p class="sub">团队编号（发给组织所有者用于邀请）：<code>${esc(r.team_id)}</code></p>` : ''}
    ${r.invites.map(i => `<div class="row"><span>组织「${esc(i.name)}」邀请本团队加入</span><button type="button" class="btn" data-org-decide="${i.id}:accept">同意加入</button><button type="button" class="btn ghost" data-org-decide="${i.id}:decline">拒绝</button></div>`).join('')}
    <div data-goal-requests></div><p class="sub" role="status" data-org-msg></p>`;
  if (!r.org) return;
  const q = await api('/api/team/goal-requests');
  const KIND = {project: '创建目标项目', support: '协助请求', scope: '评估缩小范围'};
  const pending = (q.items || []).filter(x => x.state === 'pending');
  card.querySelector('[data-goal-requests]').innerHTML = pending.length ? `<h4>组织的请求（同意前不产生任何改动）</h4>${pending.map(x => `<div class="row"><span>目标「${esc(x.goal)}」：${KIND[x.kind] || '请求'}${x.payload.name ? `「${esc(x.payload.name)}」` : ''}${x.payload.note ? ` — ${esc(x.payload.note)}` : ''}</span>${r.owner || ME.role === 'admin' ? `<button type="button" class="btn" data-goal-req="${x.id}:accept">同意</button><button type="button" class="btn ghost" data-goal-req="${x.id}:decline">拒绝</button>` : ''}</div>`).join('')}` : '';
}
document.addEventListener('click', async e => {
  const req = e.target.closest('[data-goal-req]');
  if (req) { const [id, action] = req.dataset.goalReq.split(':'); const r = await api(`/api/team/goal-requests/${id}/${action}`, {}); if (!r.ok) toast(r.error || '操作失败，请稍后再试', 'bad'); else loadTeamOrg(); return; }
  const decide = e.target.closest('[data-org-decide]'), leave = e.target.closest('[data-org-leave]');
  if (!decide && !leave) return;
  if (leave && !confirm('退出后组织立即无法读取本团队的数据，确定退出吗？')) return;
  const [id, action] = decide ? decide.dataset.orgDecide.split(':') : [];
  const r = await api(leave ? '/api/team/org/leave' : `/api/team/org/invites/${id}/${action}`, {});
  if (!r.ok) { document.querySelector('[data-org-msg]').textContent = r.error || '操作失败，请稍后再试'; return; }
  loadTeamOrg();
});
const resumeNotifyTargetOrg = resumeNotifyTarget;
resumeNotifyTarget = function () {
  resumeNotifyTargetOrg();
  loadOrgEntry();
  loadTeamOrg().catch(() => {});
};

/* 第 21 步：AI 工作分身。只有本人能看准备包、预检结果和交接草稿；认领、提交、发出交接都要本人点确认。 */
async function openPrep(tid) {
  const r = await api(`/api/tasks/${tid}/prep`);
  if (!r.ok) { toast(r.error || '暂时无法打开准备包', 'bad'); return; }
  const p = r.prep;
  briefDialog.innerHTML = `<h2>开工准备包 · ${esc(p.task.title)}</h2><p class="sub">${p.source === 'model' ? 'AI 工作分身整理' : '规则整理（模型暂不可用或已达今日上限）'} · 只有你能看到</p>
    <div class="brief-text">${esc(p.text).replace(/\n/g, '<br>')}</div>
    <div class="row"><button type="button" class="btn ghost" data-twin-precheck="${tid}">交付前自审</button><button type="button" class="btn ghost" data-brief-link="/app?project=${encodeURIComponent(PROJECT_ID)}#task-${tid}">打开任务</button><button type="button" class="btn ghost" data-brief-close>关闭</button></div><div data-twin-out></div>`;
  if (!briefDialog.open) briefDialog.showModal();
}
async function runPrecheck(tid) {
  const out = briefDialog.querySelector('[data-twin-out]') || briefDialog;
  out.innerHTML = '<p class="sub">正在按验收条件逐项预检…</p>';
  const r = await api(`/api/tasks/${tid}/precheck`, {});
  if (!r.ok) { out.innerHTML = `<p class="bad">${esc(r.error || '暂时无法预检')}</p>`; return; }
  out.innerHTML = `<h3>交付前自审（${r.risky} 项可能不通过）</h3><ul class="brief-list">${r.items.map(x => `<li><b class="${x.verdict === 'risk' ? 'warn' : 'ok'}">${x.verdict === 'risk' ? '可能不通过' : '看起来满足'}</b> ${esc(x.criterion)}<span class="sub">${esc(x.reason)}</span></li>`).join('')}</ul><p class="sub">${esc(r.note)}</p>`;
}
async function openHandover(id) {
  const r = await api(`/api/twin/handovers/${id}`);
  if (!r.ok) { toast(r.error || '没有找到这份交接说明', 'bad'); return; }
  const h = r.handover, mine = h.member_id === ME.id;
  briefDialog.innerHTML = `<h2>交接说明</h2><p class="sub">${h.state === 'sent' ? '已发出' : '草稿，只有你能看到；确认后才会发出'}</p>
    ${mine && h.state !== 'sent' ? `<form id="handover-form"><textarea name="text" rows="10" aria-label="交接说明">${esc(h.text)}</textarea>
      <label class="lb" for="handover-to">发给</label><select id="handover-to" name="to">${(O?.members || []).filter(m => m.id !== ME.id && ['admin', 'member'].includes(m.role)).map(m => `<option value="${m.id}">${esc(m.name)}</option>`).join('')}</select>
      <div class="row"><button class="btn" type="submit">确认发出</button><button type="button" class="btn ghost" data-brief-close>先不发</button></div><p class="sub" role="status" data-handover-msg></p></form>`
      : `<div class="brief-text">${esc(h.text).replace(/\n/g, '<br>')}</div><div class="row"><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`}`;
  briefDialog.dataset.handover = String(id);
  if (!briefDialog.open) briefDialog.showModal();
}
briefDialog.addEventListener('click', e => { const b = e.target.closest('[data-twin-precheck]'); if (b) runPrecheck(Number(b.dataset.twinPrecheck)); });
briefDialog.addEventListener('submit', async e => {
  if (e.target.id !== 'handover-form') return;
  e.preventDefault();
  const f = e.target, r = await api(`/api/me/twin/handover/${briefDialog.dataset.handover}/send`, {text: f.text.value, to_member: Number(f.to.value)});
  if (!r.ok) { f.querySelector('[data-handover-msg]').textContent = r.error || '发送失败，请稍后再试'; return; }
  briefDialog.close(); toast('交接说明已发出', 'ok');
});
async function loadTwinSettings() {
  if (!featureOn('org_view')) { document.getElementById('twin-settings')?.remove(); return; }   /* 第 31 步：智能组织关闭时不加载 */
  const r = await api('/api/me/twin');
  if (!r.ok) throw Error(r.error || '读取失败');
  const s = r.settings;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'twin-settings';
  const box = (k, label) => `<label class="check-field"><input type="checkbox" name="${k}" ${s[k] ? 'checked' : ''}> ${label}</label>`;
  host.innerHTML = `<h3>AI 工作分身</h3><p class="set-scope">产出只有你能看到，认领、提交和发出交接都要你确认。</p>
    <form id="twin-form"><div class="row">${box('prep', '开工准备包')}${box('claim', '认领建议')}${box('precheck', '交付前自审')}${box('handover', '交接说明')}</div>
      <div class="set-line"><span>每天最多调用模型<small>今天已用 ${r.calls_today} 次，用完后改用规则整理</small></span><input name="daily_calls" type="number" min="0" max="200" aria-label="每天最多调用模型次数" value="${s.daily_calls}"></div>
      <div class="row"><button class="btn" type="submit">保存</button><button class="btn ghost" type="button" data-twin-handover>生成交接说明</button></div><p class="sub" role="status" data-twin-msg></p></form>
    ${r.suggestions.length ? `<h4>认领建议（确认后才认领）</h4>${r.suggestions.map(x => `<div class="row"><span>「${esc(x.title)}」${esc(x.reason)}</span><button type="button" class="btn" data-twin-claim="${x.id}:accept">确认认领</button><button type="button" class="btn ghost" data-twin-claim="${x.id}:dismiss">忽略</button></div>`).join('')}` : ''}
    ${r.preps.length ? `<h4>开工准备包</h4>${r.preps.map(x => `<button type="button" class="btn ghost" data-prep="${esc(PROJECT_ID)}:${x.task_id}">${esc(x.title || '任务 #' + x.task_id)}</button>`).join('')}` : ''}
    ${ME.role === 'admin' ? `<form id="twin-quota-form" class="set-line"><span>全团队每天合计<small>今天已用 ${r.team_calls_today} 次</small></span><input name="quota" type="number" min="0" max="5000" aria-label="全团队每天合计次数" value="${r.team_quota}"><button class="btn ghost" type="submit">保存团队额度</button></form>` : ''}`;
  placeOrgCard(host);
}
function openTwinSettings() { location.hash = 'team-settings/org'; setTimeout(() => document.getElementById('twin-settings')?.scrollIntoView(), 300); }
orgPrefsBody.addEventListener('submit', async e => {
  const f = e.target;
  if (f.id !== 'twin-form' && f.id !== 'twin-quota-form') return;
  e.preventDefault();
  const r = f.id === 'twin-form'
    ? await api('/api/me/twin/settings', {prep: f.prep.checked, claim: f.claim.checked, precheck: f.precheck.checked, handover: f.handover.checked, daily_calls: Number(f.daily_calls.value)})
    : await api('/api/twin/team-quota', {quota: Number(f.quota.value)});
  toast(r.ok ? '已保存' : (r.error || '保存失败，请稍后再试'), r.ok ? 'ok' : 'bad');
});
document.addEventListener('click', async e => {
  const prep = e.target.closest('[data-prep]');
  if (prep) { const [, tid] = prep.dataset.prep.split(':'); document.querySelector('dialog.workspace-todo[open]')?.close(); openPrep(Number(tid)); return; }
  const claim = e.target.closest('[data-twin-claim]');
  if (claim) {
    const [id, action] = claim.dataset.twinClaim.split(':');
    const r = await api(`/api/me/twin/suggestions/${id}/${action}`, {});
    toast(r.ok ? (action === 'accept' ? '已认领' : '已忽略') : (r.error || '操作失败，请稍后再试'), r.ok ? 'ok' : 'bad');
    loadTwinSettings(); return;
  }
  if (e.target.closest('[data-twin-handover]')) {
    const r = await api('/api/me/twin/handover', {});
    if (!r.ok) { toast(r.error || '暂时无法生成交接说明', 'bad'); return; }
    openHandover(r.id);
  }
});
registerNotifySection({id: 'loadTwinSettings', card: 'twin-settings', title: 'AI 工作分身', order: 40, group: 'org', feature: 'org_view', load: loadTwinSettings});
/* 任务详情：本人负责的任务显示“开工准备包 / 交付前自审” */
const timelineDetailBase = timelineDetail;
timelineDetail = function () {
  timelineDetailBase();
  const box = document.getElementById('timeline-task'), task = O?.tasks.find(t => t.id === timelineTask);
  box?.querySelector('[data-twin-tools]')?.remove();
  if (!box || !task || task.assignee !== ME.id || ['done', 'cancelled'].includes(task.status)) return;
  const tools = document.createElement('div');
  tools.className = 'row'; tools.dataset.twinTools = '';
  tools.innerHTML = `<button type="button" class="btn ghost" data-prep="${esc(PROJECT_ID)}:${task.id}">开工准备包</button>`;
  box.appendChild(tools);
};
window.addEventListener('hashchange', () => {
  const m = location.hash.match(/^#(prep|handover)-(\d+)$/);
  if (m) openNotifyTarget(`/app?project=${encodeURIComponent(PROJECT_ID)}${location.hash}`);
});

/* 第 22 步：AI 效能与贡献报告。所有者和管理员导出整个团队；普通成员只能导出自己的部分（服务端判断）。 */
async function downloadReport(fmt, kind) {
  const res = await fetch(`/api/reports/team?format=${fmt}&kind=${kind}`, {headers: {Authorization: 'Bearer ' + TOKEN, 'X-Project-ID': PROJECT_ID}});
  if (!res.ok) { const d = await res.json().catch(() => null); toast(d?.error || `导出失败（${res.status}），请稍后再试`, 'bad'); return; }
  const url = URL.createObjectURL(await res.blob()), a = document.createElement('a');
  a.href = url; a.download = `${kind === 'ai_usage' ? 'AI使用说明' : 'AI效能与贡献报告'}.${fmt}`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function loadReportCard() {
  if (!featureOn('org_view')) { document.getElementById('report-card')?.remove(); return; }   /* 第 31 步：智能组织关闭时不加载 */
  const lead = ME.role === 'admin';
  const s = lead ? await api('/api/reports/settings') : null;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'report-card';
  host.innerHTML = `<h3>AI 效能与贡献报告</h3><p class="set-scope">${lead ? '汇总整个团队' : '只包含你自己的部分'}，只陈述数据，不评分、不排名。</p>
    <div class="row">${['md:Markdown', 'docx:Word', 'pdf:PDF'].map(x => { const [f, n] = x.split(':'); return `<button type="button" class="btn ghost" data-report="${f}:report">导出 ${n}</button>`; }).join('')}
      <button type="button" class="btn ghost" data-report="docx:ai_usage">AI 使用说明（Word）</button></div>
    ${lead && s?.ok ? `<label class="check-field"><input type="checkbox" data-report-share ${s.share_individuals ? 'checked' : ''}> 允许组织报告显示成员个人明细（默认只显示团队聚合）</label>` : ''}`;
  placeOrgCard(host);
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-report]');
  if (!b) return;
  const [fmt, kind] = b.dataset.report.split(':');
  downloadReport(fmt, kind);
});
document.addEventListener('change', async e => {
  const box = e.target.closest('[data-report-share]');
  if (!box) return;
  const r = await api('/api/reports/settings', {share_individuals: box.checked});
  toast(r.ok ? '已保存' : (r.error || '保存失败，请稍后再试'), r.ok ? 'ok' : 'bad');
});
registerNotifySection({id: 'loadReportCard', card: 'report-card', title: 'AI 效能与贡献报告', order: 60, group: 'org', feature: 'org_view', load: loadReportCard});

/* 第 34 步：智能组织指标（视图首屏，仅管理员）。每个数字可展开分子、分母与明细；不排名、不做个人绩效。 */
const ORG_METRIC_STATE = {period: 'week', view: 'real', open: ''};
/* 展示顺序、单位和一句话口径；数值与分子分母由服务端计算 */
const ORG_METRICS = [['agent_share', '%', '由 AI 助手完成的任务占比'], ['first_pass', '%', '第一次提交就通过验收'], ['rework_rate', '%', '被退回后重做的任务'],
  ['daa', '', '平均每天有动作的 AI 助手'], ['memory_reuse', ' 次', '团队记忆被任务引用'], ['per_yuan', '', '每花 1 元完成的任务数']];
function orgMetricTile(name, v, [key, unit, hint], min) {
  const has = typeof v.value === 'number', n = Number(v.den ?? v.num) || 0;
  const note = has ? (unit === '%' ? `${v.num} / ${v.den} 个任务` : key === 'daa' ? `统计 ${v.den} 天` : key === 'per_yuan' ? `${v.num} 个任务，花费 ¥${Number(v.den).toFixed(2)}` : hint)
    : n && v.value !== '暂无数据' ? `样本不足，已有 ${key === 'per_yuan' ? v.num : n} / ${min}` : hint;
  const body = `<span class="om-name">${esc(name.replace('（任务/元）', ''))}</span><b class="${has ? '' : 'none'}">${has ? esc(String(v.value)) + unit : '—'}</b><span class="om-note">${esc(note)}${v.missing ? `，缺失 ${esc(String(v.missing))}` : ''}</span>`;
  return v.items.length ? `<button type="button" class="om-tile" data-om-open="${key}" aria-expanded="${ORG_METRIC_STATE.open === key}">${body}</button>` : `<div class="om-tile">${body}</div>`;
}
function orgMetricDetail(r) {
  const v = r.metrics[ORG_METRIC_STATE.open];
  if (!v?.items.length) return '';
  const line = x => x.title ? `<span>${esc(x.title)}</span><span class="sub">#${esc(String(x.task))}</span>` : x.day ? `<span>${esc(x.day)}</span><span class="sub">${esc(String(x.agents))} 个 AI 助手</span>`
    : `<span>${x.task_id ? `任务 #${esc(String(x.task_id))} 引用了记忆 #${esc(String(x.memory_id))}` : `记忆 #${esc(String(x.memory_id ?? ''))}`}</span><span class="sub">${x.ts ? esc(notifyAgo(x.ts)) : ''}</span>`;
  return `<div class="om-detail"><h4>${esc(r.names[ORG_METRIC_STATE.open])}明细</h4><ul>${v.items.slice(0, 50).map(x => `<li>${line(x)}</li>`).join('')}</ul></div>`;
}
let orgMetricData = null;
function renderOrgMetrics(r) {
  orgMetricData = r;
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'org-metrics';
  const none = Object.values(r.metrics).every(v => typeof v.value !== 'number');
  host.innerHTML = `<div class="om-head"><div><h3>智能组织指标</h3><p class="set-scope">整个团队的汇总，不做个人排名。${none ? `完成 ${r.min_sample} 个任务后开始显示比例。` : ''}</p></div>
      <div class="om-tools"><div class="om-seg" role="group" aria-label="统计周期">${[['day', '日'], ['week', '周'], ['month', '月']].map(([v, l]) => `<button type="button" data-om-period="${v}" aria-pressed="${ORG_METRIC_STATE.period === v}">${l}</button>`).join('')}</div>
      <select data-om="view" aria-label="数据范围">${[['real', '真实数据'], ['synthetic', '合成演示']].map(([v, l]) => `<option value="${v}" ${ORG_METRIC_STATE.view === v ? 'selected' : ''}>${l}</option>`).join('')}</select></div></div>
    <div class="om-grid">${ORG_METRICS.filter(([k]) => r.metrics[k]).map(m => orgMetricTile(r.names[m[0]], r.metrics[m[0]], m, r.min_sample)).join('')}</div>${orgMetricDetail(r)}
    <div class="om-foot"><span>导出</span><button type="button" data-om-export="csv">CSV</button><button type="button" data-om-export="md">Markdown</button></div>`;
  placeOrgCard(host);
}
async function loadOrgMetrics() {
  if (!featureOn('org_view') || ME?.role !== 'admin') { document.getElementById('org-metrics')?.remove(); return; }
  const {period, view} = ORG_METRIC_STATE, r = await api('/api/org-metrics?' + new URLSearchParams({period, view}));
  if (!r.ok) throw Error(r.error || '指标读取失败');
  renderOrgMetrics(r);
}
document.addEventListener('click', e => {
  const p = e.target.closest('[data-om-period]'), t = e.target.closest('[data-om-open]');
  if (p) { ORG_METRIC_STATE.period = p.dataset.omPeriod; loadOrgMetrics().catch(() => toast('暂时没有读取到指标，请稍后再试', 'bad')); }
  if (t && orgMetricData) {
    const k = t.dataset.omOpen;
    ORG_METRIC_STATE.open = ORG_METRIC_STATE.open === k ? '' : k;
    renderOrgMetrics(orgMetricData);
    document.querySelector(`[data-om-open="${k}"]`)?.focus({preventScroll: true});
  }
});
document.addEventListener('change', e => {
  const s = e.target.closest('[data-om]');
  if (!s) return;
  ORG_METRIC_STATE[s.dataset.om] = s.value;
  loadOrgMetrics().catch(() => {});
});
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-om-export]');
  if (!b) return;
  const fmt = b.dataset.omExport, q = new URLSearchParams({period: ORG_METRIC_STATE.period, view: ORG_METRIC_STATE.view, format: fmt});
  const res = await fetch('/api/org-metrics?' + q, {headers: {Authorization: 'Bearer ' + TOKEN, 'X-Project-ID': PROJECT_ID}});
  if (!res.ok) { toast(`导出失败（${res.status}），请稍后再试`, 'bad'); return; }
  const url = URL.createObjectURL(await res.blob()), a = document.createElement('a');
  a.href = url; a.download = `智能组织指标.${fmt}`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
registerNotifySection({id: 'loadOrgMetrics', card: 'org-metrics', title: '智能组织指标', order: 10, group: 'org', feature: 'org_view', load: loadOrgMetrics});

/* 第 33 步：推荐执行者（仅管理员）。只给建议，逐项点“确认改派”才生效，走现有改派接口，owns/依赖/租约规则不变。 */
async function loadCandidateCard() {
  if (!featureOn('org_view') || ME?.role !== 'admin') { document.getElementById('candidate-card')?.remove(); return; }
  const r = await api('/api/admin/candidates');
  if (!r.ok) throw Error(r.error || '读取失败');
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'candidate-card';
  /* 推荐的人就是现在的负责人时不用换，不显示 */
  const items = (r.items || []).filter(x => x.recommended && O?.tasks.find(t => t.id === x.task)?.assignee !== x.recommended.member_id);
  host.innerHTML = `<h3>推荐执行者</h3><p class="set-scope">还没开始的任务里，有更合适的人选时列在这里，确认后才会换人。</p>
    ${items.length ? `<ul class="agent-list">${items.map(x => `<li class="agent-item"><div class="agent-main"><p><b>${esc(x.title || `任务 #${x.task}`)}</b></p>
      <p class="sub">推荐 ${esc(x.reason)}${x.alternates.length ? `；备选 ${x.alternates.map(a => esc(a.label)).join('、')}` : ''}</p></div>
      <button type="button" class="btn ghost" data-cand-apply="${x.task}:${x.recommended.member_id}">换给${x.recommended.type === 'agent' ? '它' : ' ' + esc(x.recommended.label)}</button></li>`).join('')}</ul>`
      : '<p class="sub">现有分工已经合适，没有需要换人的任务。</p>'}`;
  placeOrgCard(host);
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-cand-apply]');
  if (!b) return;
  const [tid, mid] = b.dataset.candApply.split(':').map(Number);
  b.disabled = true;
  const r = await api(`/api/tasks/${tid}/reassign`, {assignee: mid, note: '按推荐确认换人'});
  if (!r.ok) { toast(r.error || '换人失败，请稍后再试', 'bad'); b.disabled = false; return; }
  toast('已换人', 'ok');
  loadCandidateCard().catch(() => {});
});
registerNotifySection({id: 'loadCandidateCard', card: 'candidate-card', title: '推荐执行者', order: 30, group: 'org', feature: 'org_view', load: loadCandidateCard});

/* 第 32 步：智能体身份卡与履历（智能组织视图内）。数据全部来自 /api/agents/cards，履历由服务端从原始记录汇总。 */
const AGENT_STATUS = {active: '启用', paused: '已暂停'};
async function loadAgentCards() {
  if (!featureOn('org_view')) { document.getElementById('agent-cards')?.remove(); return; }
  const r = await api('/api/agents/cards');
  if (!r.ok) throw Error(r.error || '读取失败');
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'agent-cards';
  const pct = v => v == null ? '样本不足' : v + '%';
  const ago = ts => ts ? notifyAgo(ts) : '还没有活动';
  host.innerHTML = `<h3>AI 助手</h3><p class="set-scope">每个助手都有负责人；审核、验收和改权限只能由人完成。</p>
    ${r.agents.length ? `<ul class="agent-list">${r.agents.map(a => `<li class="agent-item" data-agent="${a.id}"><div class="agent-main"><p><b>${esc(a.name)}</b><span class="agent-state ${a.status === 'active' ? 'on' : ''}">${esc(AGENT_STATUS[a.status] || a.status)}</span></p>
      <p class="sub">${esc(a.kind_name)}，${esc(a.owner_name || '未知')} 负责${a.paused_reason ? `，${esc(a.paused_reason)}` : ''}${a.tags.length ? `，擅长 ${a.tags.map(esc).join('、')}` : ''}</p></div>
      <dl class="agent-stats">${[['完成', `${a.resume.done} / ${a.resume.claimed}`], ['一次通过', pct(a.resume.first_pass_rate)], ['花费', `¥${Number(a.resume.cost_cny).toFixed(2)}`], ['最近活跃', ago(a.resume.last_active)]].map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>
      ${(a.owner === ME.id || ME.role === 'admin') ? `<button type="button" class="btn ghost" data-agent-toggle="${a.id}:${a.status === 'active' ? 'paused' : 'active'}">${a.status === 'active' ? '暂停' : '重新启用'}</button>` : ''}</li>`).join('')}</ul>`
      : '<p class="sub">还没有 AI 助手。启动本地 Agent 或接入外部编程工具后会自动出现。</p>'}`;
  placeOrgCard(host);
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-agent-toggle]');
  if (!b) return;
  const [id, status] = b.dataset.agentToggle.split(':');
  b.disabled = true;
  const r = await api(`/api/agents/${Number(id)}`, {status});
  if (!r.ok) { toast(r.error || '操作失败，请稍后再试', 'bad'); b.disabled = false; return; }
  loadAgentCards().catch(() => {});
});
registerNotifySection({id: 'loadAgentCards', card: 'agent-cards', title: 'AI 助手', order: 20, group: 'org', feature: 'org_view', load: loadAgentCards});

/* 第 23 步：组织记忆。检索（关键词 + 标签）、来源跳转、负责人审核候选、个人笔记、团队速览。 */
const MEMORY_LEVEL = {team: '团队', org: '组织', personal: '个人笔记'};
function memoryItem(m, review) {
  const src = (m.sources || []).map(s => s.link ? `<a href="${esc(s.link)}" data-brief-link="${esc(s.link)}">${esc(s.label)}</a>` : esc(s.label)).join('；');
  return `<li class="memory-item"><b>${esc(m.title)}</b> <span class="sub">${MEMORY_LEVEL[m.level] || ''}${m.state === 'stale' ? ' · 已过时，权重降低' : ''}${m.tags?.length ? ' · ' + m.tags.map(esc).join('、') : ''} · 引用 ${Number(m.refs || 0)} 次</span>
    <div>${esc(m.body).replace(/\n/g, '<br>')}</div>${src ? `<div class="sub">来源：${src}</div>` : ''}
    ${review ? `<form class="memory-review" data-memory-id="${m.id}">${m.flag ? `<p class="bad">${esc(m.flag)}</p>` : ''}
      <input name="title" value="${esc(m.title)}" aria-label="标题"><textarea name="body" rows="4" aria-label="内容">${esc(m.body)}</textarea>
      <input name="tags" value="${esc((m.tags || []).join('、'))}" aria-label="标签（用顿号分隔）">
      <div class="row"><select name="level" aria-label="层级"><option value="team">存为团队记忆</option>${review === 'org' ? '<option value="org">团队记忆并提议为组织记忆</option>' : ''}</select>
      <button class="btn" type="submit" name="action" value="approve">通过</button><button class="btn ghost" type="submit" name="action" value="discard">丢弃</button></div></form>`
      : `<div class="row"><button type="button" class="btn ghost" data-memory-fb="${m.level}:${m.id}:useful">有用</button><button type="button" class="btn ghost" data-memory-fb="${m.level}:${m.id}:outdated">已过时</button></div>`}</li>`;
}
async function loadMemoryCard() {
  if (!featureOn('org_view')) { document.getElementById('memory-card')?.remove(); return; }   /* 第 05 段 */
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'memory-card';
  host.innerHTML = `<h3>团队记忆</h3><p class="set-scope">经验由负责人审核后进入记忆，个人笔记只有你能看到。请不要写入密钥和隐私。</p>
    <form id="memory-search" class="row"><input name="q" placeholder="关键词" aria-label="关键词"><input name="tag" placeholder="标签" aria-label="标签"><button class="btn ghost" type="submit">检索</button><button class="btn ghost" type="button" data-memory-digest>团队速览</button></form>
    <ul class="brief-list" data-memory-results></ul><div data-memory-candidates></div>
    <details><summary>写一条个人笔记</summary><form id="memory-note"><input name="title" placeholder="标题" aria-label="笔记标题" required><textarea name="body" rows="3" aria-label="笔记内容" required></textarea><input name="tags" placeholder="标签，用顿号分隔" aria-label="笔记标签"><button class="btn" type="submit">保存笔记</button></form></details>
    <p class="sub" role="status" data-memory-msg></p>`;
  placeOrgCard(host);
  await memorySearch('', '');
  if (ME.role === 'admin') {
    const c = await api('/api/memory/candidates');
    if (c.ok && c.items.length) host.querySelector('[data-memory-candidates]').innerHTML = `<h4>待审核（未通过前不会被检索和引用）</h4><ul class="brief-list">${c.items.map(m => memoryItem(m, c.org ? 'org' : 'team')).join('')}</ul>`;
  }
}
async function memorySearch(q, tag) {
  const r = await api(`/api/memory?q=${encodeURIComponent(q)}&tag=${encodeURIComponent(tag)}`);
  const box = document.querySelector('[data-memory-results]');
  if (box) box.innerHTML = r.ok && r.items.length ? r.items.map(m => memoryItem(m)).join('') : '<li class="sub">没有找到相关记忆。换个关键词，或者等负责人审核通过新的候选。</li>';
}
function openMemory() { location.hash = 'team-settings/org'; setTimeout(() => document.getElementById('memory-card')?.scrollIntoView(), 300); }
async function openDigest() {
  const r = await api('/api/memory/digest');
  if (!r.ok) { toast(r.error || '暂时无法打开团队速览', 'bad'); return; }
  briefDialog.innerHTML = `<h2>团队速览</h2><div class="brief-text">${esc(r.text).replace(/\n/g, '<br>')}</div><div class="row"><button type="button" class="btn ghost" data-brief-close>关闭</button></div>`;
  if (!briefDialog.open) briefDialog.showModal();
}
orgPrefsBody.addEventListener('submit', async e => {
  const f = e.target, msg = () => orgPrefsBody.querySelector('[data-memory-msg]');
  if (f.id === 'memory-search') { e.preventDefault(); memorySearch(f.q.value, f.tag.value); return; }
  if (f.id === 'memory-note') {
    e.preventDefault();
    const r = await api('/api/memory/notes', {title: f.title.value, body: f.body.value, tags: f.tags.value});
    msg().textContent = r.ok ? '笔记已保存，只有你能看到' : (r.error || '保存失败，请稍后再试');
    if (r.ok) { f.reset(); memorySearch('', ''); }
    return;
  }
  if (!f.classList.contains('memory-review')) return;
  e.preventDefault();
  const action = e.submitter?.value || 'approve';
  const r = await api(`/api/memory/${f.dataset.memoryId}/review`, {action, title: f.title.value, body: f.body.value, tags: f.tags.value, level: f.level.value});
  msg().textContent = r.ok ? (action === 'discard' ? '已丢弃' : r.proposed_to_org ? '已存为团队记忆，并提交组织管理员审批' : '已存为团队记忆') : (r.error || '操作失败，请稍后再试');
  if (r.ok) loadMemoryCard();
});
document.addEventListener('click', async e => {
  if (e.target.closest('[data-memory-digest]')) { openDigest(); return; }
  const fb = e.target.closest('[data-memory-fb]');
  if (!fb) return;
  const [level, id, kind] = fb.dataset.memoryFb.split(':');
  const r = await api(`/api/memory/${level}/${id}/feedback`, kind === 'outdated' ? {outdated: true} : {useful: true});
  toast(r.ok ? (kind === 'outdated' ? '已标记为已过时，负责人会收到复核提示' : '已记录，谢谢反馈') : (r.error || '操作失败，请稍后再试'), r.ok ? 'ok' : 'bad');
});
registerNotifySection({id: 'loadMemoryCard', card: 'memory-card', title: '团队记忆', order: 50, group: 'org', feature: 'org_view', load: loadMemoryCard});

/* 第 24 步：模型与预算策略。普通成员只读；所有者和管理员可以修改，团队只能在组织允许范围内收紧（服务端判断）。 */
async function loadPolicyCard() {
  if (!featureOn('org_view')) { document.getElementById('policy-card')?.remove(); return; }   /* 第 05 段 */
  const r = await api('/api/policy');
  if (!r.ok) throw Error(r.error || '读取失败');
  const host = document.createElement('section');
  host.className = 'set-card'; host.id = 'policy-card';
  const t = r.team, e = r.effective, b = r.budget, edit = r.can_edit;
  const pool = [...new Set([...(r.org && r.org.mode === 'only' ? r.org.models : r.upstream_models), ...t.models])];
  const pct = b.budget > 0 ? Math.round(b.ratio * 100) : null;
  host.innerHTML = `<h3>模型与预算策略</h3><p class="set-scope">${r.org?.mode === 'only' ? '组织已限定模型，团队只能进一步收紧。' : ''}范围以外的模型会被直接拒绝。</p>
    <p>当前允许：${e.allowed ? e.allowed.map(esc).join('、') : '不限'}${Object.keys(e.purpose).length ? '；按用途：' + Object.entries(e.purpose).map(([k, v]) => `${esc(r.purposes[k])} ${esc(v)}`).join('、') : ''}</p>
    <p>本月费用 ${b.spent} 元${b.budget > 0 ? ` / 月度预算 ${b.budget} 元（${pct}%）${e.budget_source === 'org' ? '，由组织分配' : ''}` : '，未设置月度预算'}。达到 100% 时：${esc(r.on_full_options[e.on_full])}${e.on_full === 'downgrade' ? `，降级到「${esc(e.downgrade_to)}」` : ''}。</p>
    ${r.tokendance ? `<p class="sub">TokenDance：余额 ${esc(String(r.tokendance.balance ?? '未知'))}，授权限额 ${esc(String(r.tokendance.limit ?? '不限'))}（已用 ${esc(String(r.tokendance.used ?? '未知'))}）。与本团队月度预算两者取先到者${r.first_limit ? `，目前最先到的是「${esc(r.first_limit)}」` : ''}。</p>` : ''}
    ${edit ? `<form id="policy-form">
      <label class="check-field"><input type="radio" name="mode" value="all" ${t.mode !== 'only' ? 'checked' : ''}> 不限（在组织允许范围内）</label>
      <label class="check-field"><input type="radio" name="mode" value="only" ${t.mode === 'only' ? 'checked' : ''}> 仅使用指定模型</label>
      <div class="row">${pool.map(m => `<label class="check-field"><input type="checkbox" name="models" value="${esc(m)}" ${t.models.includes(m) ? 'checked' : ''}> ${esc(m)}</label>`).join('') || '<span class="sub">还没有读到可用的模型列表，请先在「团队模型」里保存模型列表或连接 TokenDance。</span>'}</div>
      <div class="row">${Object.entries(r.purposes).map(([k, label]) => `<div class="f"><label class="lb" for="pp-${k}">${esc(label)}用</label><input id="pp-${k}" name="pp-${k}" list="policy-pool" value="${esc(t.purpose[k] || '')}" placeholder="沿用默认"></div>`).join('')}</div>
      <datalist id="policy-pool">${pool.map(m => `<option value="${esc(m)}">`).join('')}</datalist>
      <div class="row"><div class="f"><label class="lb" for="pol-budget">团队月度预算（元，0 表示不设）</label><input id="pol-budget" name="monthly_budget" type="number" min="0" step="1" value="${t.monthly_budget}"></div>
        <div class="f"><label class="lb" for="pol-full">达到 100% 时</label><select id="pol-full" name="on_full">${Object.entries(r.on_full_options).map(([k, v]) => `<option value="${k}" ${t.on_full === k ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div>
        <div class="f"><label class="lb" for="pol-down">降级到</label><input id="pol-down" name="downgrade_to" list="policy-pool" value="${esc(t.downgrade_to)}"></div></div>
      <div class="row"><button class="btn" type="submit">保存策略</button></div><p class="sub" role="status" data-policy-msg></p></form>` : '<p class="sub">只有团队所有者和管理员可以修改策略。</p>'}`;
  placeOrgCard(host);
}
orgPrefsBody.addEventListener('submit', async e => {
  const f = e.target;
  if (f.id !== 'policy-form') return;
  e.preventDefault();
  const purpose = {};
  f.querySelectorAll('[name^="pp-"]').forEach(x => { if (x.value.trim()) purpose[x.name.slice(3)] = x.value.trim(); });
  const r = await api('/api/policy', {mode: f.mode.value, models: [...f.querySelectorAll('[name="models"]:checked')].map(x => x.value), purpose,
    monthly_budget: Number(f.monthly_budget.value || 0), on_full: f.on_full.value, downgrade_to: f.downgrade_to.value.trim()});
  f.querySelector('[data-policy-msg]').textContent = r.ok ? (r.relay_synced ? '已保存，并已同步到模型服务' : '已保存；模型服务暂未同步，平台仍会按策略拦截') : (r.error || '保存失败，请稍后再试');
  if (r.ok) loadPolicyCard();
});
registerNotifySection({id: 'loadPolicyCard', card: 'policy-card', title: '模型与预算策略', order: 70, group: 'org', feature: 'org_view', load: loadPolicyCard});
