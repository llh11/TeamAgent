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
