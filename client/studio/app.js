'use strict';
const $=s=>document.querySelector(s), esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths={chat:'<path d="M3 4h18v13H8l-5 4Z"/><path d="M7 8h10M7 12h7"/>',code:'<path d="m8 6-6 6 6 6m8-12 6 6-6 6m-3-15-2 18"/>',activity:'<path d="M2 12h5l3-7 4 14 3-7h5"/>',team:'<path d="M3 10 12 3l9 7v10H3Z"/><path d="M9 21v-8h6v8"/>',forge:'<path d="m12 3 9 5v8l-9 5-9-5V8Z"/><path d="m3 8 9 5 9-5m-9 5v8"/>',overview:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',projects:'<path d="M3 8V5a2 2 0 0 1 2-2h4l3 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/><path d="M3 9h18"/>',exchange:'<circle cx="6" cy="6" r="3"/><circle cx="18" cy="18" r="3"/><path d="M9 6h7a2 2 0 0 1 2 2v3m-3-3 3 3 3-3M15 18H8a2 2 0 0 1-2-2v-3m3 3-3-3-3 3"/>',memory:'<path d="M5 3h13a2 2 0 0 1 2 2v16H6a3 3 0 0 1-3-3V5a2 2 0 0 1 2-2Z"/><path d="M3 17h17M8 7h7m-7 4h5"/>',design:'<path d="m12 3 9 5-9 5-9-5Zm-9 9 9 5 9-5m-18 5 9 5 9-5"/>',settings:'<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3" fill="currentColor" stroke="none"/><circle cx="15" cy="17" r="3" fill="currentColor" stroke="none"/>',play:'<path d="m8 5 11 7-11 7Z"/>',plus:'<path d="M12 5v14M5 12h14"/>',check:'<path d="m5 12 4 4L19 6"/>',clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',pulse:'<path d="M2 12h5l3-7 4 14 3-7h5"/>',arrow:'<path d="M5 12h14m-5-5 5 5-5 5"/>'};
const icon=n=>`<svg viewBox="0 0 24 24" aria-hidden="true">${paths[n]||paths.overview}</svg>`;
const labels={manage:'管理',team:'任务与进度',chat:'团队对话',code:'共享代码',activity:'执行动态',overview:'Agent 运行',projects:'个人项目',exchange:'Agent 协同',forge:'经验',memory:'我的笔记',design:'设计预览',settings:'设置'};
const statuses={review:'待验收',doing:'执行中',todo:'待开始',queued:'待开始',paused:'已暂停',blocked:'受阻',done:'已完成',sync_pending:'待同步',active:'可供检索',pending:'待审核',quarantined:'已停用'};
let studioStarting=true;
let state=null,view='team',selectedProject=null,personalTaskPage=0,loadedTasksProject='',logFilter='',events=[],exchange=null,memories=[],design=null,sequence=0,toastTimer,loadingExtra='',exchangeRequest=0;
const studioLaunchToken=/^#[\w-]{43}$/.test(location.hash)?location.hash.slice(1):'';
const token=studioLaunchToken||sessionStorage.getItem('teamagent-session')||'';
if(studioLaunchToken){sessionStorage.setItem('teamagent-session',token);history.replaceState(null,'',location.pathname);}
const badge=(s,label)=>`<span class="status ${esc(s)}">${esc(label||statuses[s]||s)}</span>`;
const button=(action,label,primary=false,extra='')=>`<button class="button ${primary?'primary':''}" data-action="${action}" ${extra}>${label}</button>`;
function notify(text,error=false){clearTimeout(toastTimer);$('#toast').textContent=text;$('#toast').className='visible'+(error?' error':'');toastTimer=setTimeout(()=>$('#toast').className='',4500);}
async function api(path,body,project=displayedProject()){const r=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',headers:{...workspaceHeaders(project),...(body===undefined?{}:{'Content-Type':'application/json'})},...(body===undefined?{}:{body:JSON.stringify(body)})});const d=await r.json();if(!r.ok||d.error){if(d.code==='workspace_changed')refresh(true);throw Object.assign(Error(d.error||'操作失败'),{code:d.code,status:r.status});}return d;}
function displayedProject(){return document.getElementById('main').dataset.studioProject||undefined;}
function workspaceHeaders(project){
 const headers={Authorization:'Bearer '+token};
 if(state?.settings?.team_context)headers['X-Team-Context']=state.settings.team_context;
 if(project)headers['X-Studio-Project']=project;
 return headers;
}
function head(k,title,sub,actions=''){return `<div class="page-head"><div><h1>${title}</h1>${sub?`<p class="subtitle">${sub}</p>`:''}</div>${actions}</div>`;}
function empty(kind,title,text,action=''){return `<div class="empty"><div class="empty-icon">${icon(kind)}</div><h3>${title}</h3><p>${text}</p>${action}</div>`;}
function field(label,name,type='text',value='',placeholder='',full=false){return `<label class="field ${full?'full':''}">${label}<input type="${type}" name="${name}" value="${esc(value)}" placeholder="${esc(placeholder)}" ${type==='password'?'autocomplete="new-password"':''}></label>`;}
function area(label,name,value='',placeholder=''){return `<label class="field full">${label}<textarea name="${name}" placeholder="${esc(placeholder)}">${esc(value)}</textarea></label>`;}
function stat(title,value,unit,foot,ic){return `<div class="stat"><div class="stat-title">${title}${icon(ic)}</div><div class="stat-number">${value}<small>${unit}</small></div><div class="stat-foot">${foot}</div></div>`;}
function progress(p){p=Math.max(0,Math.min(100,Number(p)||0));return `<progress class="progress" aria-label="任务进度" value="${p}" max="100"></progress><span class="percent">${p}%</span>`;}
function agentBlock(a){return `<div class="agent-parent"><div class="avatar dark">${icon(a.scope==='team'?'exchange':'projects')}</div><div class="agent-info"><h3>${a.scope==='team'?'团队主 Agent':'个人项目 Agent'}</h3><div class="meta">${esc(a.id)}</div></div>${badge(a.alive?'doing':'paused',a.stopping&&a.alive?'停止中':a.alive?'运行中':'已停止')}${a.alive?button('stop','停止',false,`data-id="${esc(a.id)}" `):''}</div><div class="child-list">${a.children.length?a.children.map(c=>`<div class="child-row"><div class="child-top"><div class="child-title"><small>SUB AGENT · ${esc(c.id.slice(-6))} / #${esc(c.task_id)}</small>${esc(c.title)}</div>${badge(c.status)}</div><div class="child-bottom">${progress(c.progress)}</div>${c.note?`<div class="meta">${esc(c.note)}</div>`:''}</div>`).join(''):`<div class="child-row quiet">等待可执行任务</div>`}</div>`;}
function logs(){let list=events.filter(e=>(e.scope===workspace||e.scope==='system')&&e.kind==='log'&&(!logFilter||e.child_id===logFilter||e.scope===logFilter)).slice(-70);return list.length?list.map(e=>`<div class="log-line"><span class="log-time">${new Date(e.ts*1000).toLocaleTimeString('zh-CN',{hour12:false})}</span><span class="log-scope">${e.child_id?'子 #'+esc(e.task_id):e.scope==='system'?'系统':'主 Agent'}</span><span class="log-msg">${esc(e.text)}</span></div>`).join(''):'<div class="quiet">开始任务后，这里会记录各个 Agent 的执行过程。</div>';}
function overview(){let children=state.agents.filter(a=>a.scope===workspace).flatMap(a=>a.children),team=state.agents.findLast(a=>a.scope==='team'),active=children.filter(c=>c.status==='doing').length,done=children.filter(c=>c.status==='done').length,blocked=children.filter(c=>c.status==='blocked').length;
return head('YOUR LOCAL WORKSPACE','Agent 运行','',workspace==='personal'?button('go-projects','个人项目',true):button('start-team',icon('play')+(team?.alive?'团队运行中':'开始接单'),true,team?.alive?'disabled':''))+
`<div class="stats">${stat('正在执行',active,'个子 Agent','各自执行，进度清晰可见','pulse')}${stat('本次已完成',done,'项任务','已通过任务完成条件','check')}${stat('个人项目',state.projects.length,'个','本机独立目录与快照','projects')}${stat('需要关注',blocked,'项','查看受阻原因后继续','clock')}</div><div class="execution-layout"><div><section class="panel"><div class="panel-head"><h2>Agent 执行空间 <span>${state.agents.filter(a=>a.alive).length} 在线</span></h2><span class="quiet">主 Agent → 子 Agent</span></div><div class="panel-body">${state.agents.filter(a=>a.scope===workspace).length?state.agents.filter(a=>a.scope===workspace).slice(-8).map(agentBlock).join(''):empty('overview','一切准备就绪','连接团队开始接收任务，或创建一个个人项目。',button('go-projects','创建个人项目 '+icon('arrow')))}</div></section><section class="panel log-panel"><div class="panel-head"><h2>执行日志</h2><div class="log-toolbar"><select id="log-filter" aria-label="筛选Agent日志"><option value="">所有 Agent</option><option value="system" ${logFilter==='system'?'selected':''}>系统</option>${children.map(c=>`<option value="${esc(c.id)}" ${logFilter===c.id?'selected':''}>子 Agent #${esc(c.task_id)} · ${esc(c.title.slice(0,15))}</option>`).join('')}</select></div></div><div class="logs" id="logs">${logs()}</div></section></div></div>`;}
const PERSONAL_TASK_PAGE_SIZE=50;
function projects(){
 if(!state.projects.some(p=>p.id===selectedProject)){
   selectedProject=state.projects[0]?.id;
   personalTaskPage=0;
   if(selectedProject&&loadedTasksProject!==selectedProject)queueMicrotask(()=>refresh(true));
 }
 const current=state.projects.find(p=>p.id===selectedProject);
 const ready=loadedTasksProject===selectedProject;
 const tasks=ready?(state.tasks||[]):[];
 const total=ready?(state.tasks_total??tasks.length):0;
 const offset=ready?(state.tasks_offset||0):0;
 const heading=head('PERSONAL PROJECTS','个人项目','代码、网页、文档与数据处理，在选定的本地目录中完成。',button('new-project',icon('plus')+'新建项目',true));
 if(!current)return heading+'<section class="panel">'+empty('projects','给新想法一个独立空间','选择本机目录，添加目标，然后让 Agent 开始执行。')+'</section>';
 const projectList=state.projects.map(p=>`<button class="project-item ${p.id===selectedProject?'selected':''}" data-action="select-project" data-id="${esc(p.id)}"><div class="avatar">${icon('projects')}</div><div><h3>${esc(p.name)}</h3><p>${esc(p.root)}</p></div></button>`).join('');
 const personalModelReady=!!(state.settings?.llm_base&&state.settings?.key_saved&&!String(state.settings.llm_base).includes('127.0.0.1:9'));
 const modelBanner=personalModelReady?'':`<div class="panel model-banner"><span class="quiet">尚未配置本机模型（API 地址与密钥），配置完成后即可启动个人任务。</span>${button('go-settings','前往配置模型',true)}</div>`;
 const cards=tasks.map(t=>`<article class="task-card"><div class="child-top"><h3>${esc(t.title)}</h3>${badge(t.status)}</div><p>${esc(t.detail)}</p><div class="meta">验收 · ${esc(t.accept)}</div>${t.note?`<div class="meta">${esc(t.note)}</div>`:''}${!personalModelReady&&t.status!=='done'&&t.status!=='doing'?`<div class="meta">尚未配置本机模型，请先前往设置配置</div>`:''}<div class="task-actions">${progress(t.progress)}${t.status==='doing'?button('stop-personal','停止',false,`data-id="${t.id}"`):t.status!=='done'?(personalModelReady?button('run-task',t.status==='queued'?'开始执行':'继续执行',true,`data-id="${t.id}"`):button('go-settings','前往配置模型',false)):badge('done','已保存本地快照')}</div></article>`).join('');
 const pages=total>PERSONAL_TASK_PAGE_SIZE?`<nav class="personal-pagination" aria-label="个人任务分页">${button('personal-task-page','上一页',false,`data-page="${personalTaskPage-1}" ${offset===0?'disabled':''}`)}<span>${offset+1}–${offset+tasks.length} / ${total}</span>${button('personal-task-page','下一页',false,`data-page="${personalTaskPage+1}" ${offset+tasks.length>=total?'disabled':''}`)}</nav>`:'';
 return `${heading}${modelBanner}<div class="columns"><div class="project-list">${projectList}</div><section class="panel"><div class="panel-head"><h2>${esc(current.name)} ${ready?`<span>${total} 项任务</span>`:''}</h2>${button('new-task',icon('plus')+'添加任务')}</div>${!ready?'<p class="board-empty" role="status">正在读取项目任务…</p>':cards||empty('projects','还没有任务','添加任务说明和验收标准，Agent 会读取现有文件后开始。')}${pages}</section></div>`;
}
const MEMORY_PAGE_SIZE=8;
let memorySource='local';
const memoryPages={local:0,shared:0};

function memoryItems(){
 return memorySource==='shared'?(exchange?.experiences||[]):memories;
}
function memoryPageCount(){
 return Math.max(1,Math.ceil(memoryItems().length/MEMORY_PAGE_SIZE));
}
function memorySummary(x){
 const method=String(x.solution||'').replace(/^执行器步骤记录[^\n]*\n/,'');
 const summary=(method||String(x.problem||'')).replace(/\s+/g,' ').trim();
 return summary.length>120?summary.slice(0,120)+'…':summary;
}
function memoryView(){
 return '<section id="experience-library" aria-label="经验与技能"></section>';
}
function renderMemoryPanel(){
 const host=$('#experience-library');
 if(!host)return;
 const shared=memorySource==='shared',items=memoryItems(),pages=memoryPageCount();
 const page=Math.min(memoryPages[memorySource],pages-1);
 memoryPages[memorySource]=page;
 const rows=items.slice(page*MEMORY_PAGE_SIZE,(page+1)*MEMORY_PAGE_SIZE).map(x=>{
   const summary=memorySummary(x);
   return `<li><button type="button" class="memory-row" data-action="memory-detail" data-id="${esc(x.id)}">
     <span class="memory-row-copy"><strong>${esc(x.title)}</strong>${summary?`<span class="memory-summary">${esc(summary)}</span>`:''}</span>
     ${shared?badge(x.status):x.kind==='skill'?'<span class="tag">技能候选</span>':''}
   </button></li>`;
 }).join('');
 const html=`<div class="memory-toolbar">
   <div class="memory-sources" role="group" aria-label="经验来源">
     <button type="button" class="button" data-action="memory-source" data-source="local" aria-pressed="${!shared}">本机 ${memories.length}</button>
     ${workspace==='team'?`<button type="button" class="button" data-action="memory-source" data-source="shared" aria-pressed="${shared}">团队 ${exchange?.experiences?.length||0}</button>`:''}
   </div>
   ${button('new-memory',icon('plus')+'记录经验',true)}
 </div>
 ${rows?`<ul class="memory-list">${rows}</ul>`:`<p class="quiet memory-empty">${shared?'暂无团队经验':'暂无本机经验'}</p>`}
 ${pages>1?`<div class="memory-pagination" aria-label="经验分页">
   <button type="button" class="button" data-action="memory-page" data-step="-1" ${page===0?'disabled':''}>上一页</button>
   <span aria-live="polite">${page+1} / ${pages}</span>
   <button type="button" class="button" data-action="memory-page" data-step="1" ${page===pages-1?'disabled':''}>下一页</button>
 </div>`:''}`;
 if(host.memoryMarkup!==html){host.innerHTML=html;host.memoryMarkup=html;}
}
function showMemoryDetail(id){
 const x=memoryItems().find(item=>String(item.id)===id);
 if(!x)return;
 const shared=memorySource==='shared', dataId=`data-id="${esc(x.id)}"`;
 const tags=(x.tags||[]).map(t=>`<span class="tag">${esc(t)}</span>`).join('');
 const details=[['problem','问题'],['solution','方法'],['validation','验证记录 · 发布者自述'],['limits','适用边界']]
   .filter(([key])=>x[key]).map(([key,label])=>`<dt>${label}</dt><dd>${esc(x[key])}</dd>`).join('');
 const actions=shared
   ? (exchange?.can_review?button('review-experience',x.status==='active'?'停用经验':'审核通过',false,`${dataId} data-status="${x.status==='active'?'quarantined':'active'}"`):'')
     + [['helpful','有帮助'],['not_applicable','不适用'],['failed','验证失败']]
       .map(([outcome,label])=>button('feedback-experience',label,false,`${dataId} data-outcome="${outcome}"`)).join('')
   : button('share-memory','共享给团队',false,dataId)+(x.kind==='skill'?'':button('promote-memory','提炼为技能',false,dataId));
 modal(x.title,`<div class="memory-detail">${tags?`<div class="tags">${tags}</div>`:''}
   <dl>${details}</dl><p class="meta">${shared?'来自 '+esc(x.author_name||'团队成员'):'来源 '+esc(x.source||'本机')}
   ${shared?' · 有帮助 '+esc(x.helpful||0):''}</p><div class="card-actions">${actions}</div></div>`);
}
async function loadMemories(){
 memories=(await api('memory')).items;
}
function memoryAction(name,el){
 if(name==='memory-detail')return showMemoryDetail(el.dataset.id);
 if(name==='memory-source')memorySource=el.dataset.source;
 if(name==='memory-page'){
   memoryPages[memorySource]=Math.max(0,Math.min(memoryPageCount()-1,memoryPages[memorySource]+Number(el.dataset.step)));
 }
 renderMemoryPanel();
 const controls=[...document.querySelectorAll(`#experience-library [data-action="${name}"]`)];
 const next=controls.find(btn=>!btn.disabled&&Object.keys(el.dataset).every(key=>btn.dataset[key]===el.dataset[key]))
   || controls.find(btn=>!btn.disabled);
 next?.focus({preventScroll:true});
}
function designView(){const libStatus=!design?'检查资料中':design.library?.ready?'资料已就绪':(design.library?.error||'资料未就绪');return head('','设计预览','参考公开设计工作流，用实际页面验证实现。')+`<div class="panel"><div class="stack-line"><div><h3>预览组件</h3><p>${esc(design?.preview||'正在检查组件…')} · ${design?.mcp?.ready?'页面快照已就绪':'页面快照尚未安装'}</p><p class="quiet">安装需要 Node.js 18 或更新版本。没有的话，请先到 https://nodejs.org 下载「LTS」版安装，装好后重新打开电脑端再点安装。</p></div>${button('install-preview','安装预览组件')}</div></div><div class="section-label">随客户端分发的设计资料</div><div class="cards">${[['claude-design-system-prompt','社区设计工作流：美学方向、信息层级、交互状态与细节审查。','https://github.com/Trystan-SA/claude-design-system-prompt','MIT · 社区整理'],['UI/UX Pro Max','按产品类型检索样式、颜色、字体与交互规则，支持现有技术栈。','https://github.com/nextlevelbuilder/ui-ux-pro-max-skill','MIT · 本地检索'],['Website Design Stack','已并入 UI/UX Pro Max 的设计、实现、检查与打磨工作流。','https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/tree/main/stack','MIT · 工作流参考'],['Anthropic frontend-design','随附官方公开技能，帮助建立明确、适合产品的视觉方向。','https://github.com/anthropics/skills/tree/main/skills/frontend-design','Apache-2.0 · 官方公开技能']].map(([name,text,url,meta])=>`<article class="panel source-card"><div class="source-icon">${icon('design')}</div><h3>${name}</h3><p>${text}</p><div class="meta">${meta} · ${esc(libStatus)}</div><div class="card-actions"><a href="${url}" target="_blank" rel="noreferrer">查看公开来源 ↗</a></div></article>`).join('')}</div><div class="section-label">质量流程</div><section class="panel"><div class="stack-line"><div><h3>设计方案 → 实现 → 多端预览 → 独立审阅 → 修正</h3><p>视觉审阅需要支持图片的模型，并计入原模型用量。审阅未通过时，任务保持受阻。</p></div></div></section>`;}
/* 并发、步数、命令执行与经验引用由 Agent 自动处理，不再提供设置项。旧版本改过的值继续生效（尤其是命令限制，不能悄悄放开），只在这时给出恢复入口。 */
const AUTO_EXECUTION={parallel:3,max_steps:40,allow_run:true,confirm_commands:false,team_experience:true,design_preferences:''};
function legacyExecutionNotice(s){const names={parallel:'并行任务数',max_steps:'任务步数',allow_run:'禁止运行本地命令',confirm_commands:'执行命令前确认',team_experience:'不参考团队经验',design_preferences:'设计偏好'};const kept=Object.keys(AUTO_EXECUTION).filter(k=>(s[k]??AUTO_EXECUTION[k])!==AUTO_EXECUTION[k]);return kept.length?`<p class="quiet" id="legacy-execution">以前保存的执行设置仍在生效：${kept.map(k=>names[k]).join('、')}。恢复自动后会清除这些设置。 ${button('reset-execution','恢复自动','','type="button"')}</p>`:'';}
function settings(){if(!state?.settings)return '<p class="quiet">正在读取本机设置…</p>';let s=state.settings;return head('PREFERENCES','设置','配置保留在本机；留空的密钥继续沿用已保存值。')+`<form id="settings-form">${workspace==='personal'?`<section class="panel settings-panel"><h2>个人工作区的 AI 模型</h2><div class="form-grid">${field('API 地址','llm_base','url',s.llm_base,'https://…/v1')}${field('模型名称','model','text',s.model,'留空使用模型服务默认模型')}${field('API Key','llm_key','password','',s.key_saved?'已保存 · 留空保留':'填写模型密钥',true)}</div></section>`:'<section class="panel settings-panel"><h2>AI 模型</h2><p class="quiet">团队模式使用团队的 AI 模型，无需填写。</p></section>'}<section class="panel settings-panel"><h2>团队工作区</h2><div class="form-grid">${field('团队地址','hub','url',s.hub,'https://www.teamagents.top')}${field('登录码','token','password','',s.token_saved?'已保存 · 留空保留':'填写团队登录码')}${field('团队本地目录','directory','text',s.directory,'例如 D:\\teamwork',true)}</div></section><section class="panel settings-panel"><h2>命令行</h2><p class="quiet">桌面端自带 <code>teamctl</code>，新开一个终端即可使用。运行 <code>teamctl setup</code> 让本机的 Claude Code、Codex 等 Agent 学会团队协作规范。</p></section>${legacyExecutionNotice(s)}${workspace==='personal'?'<p class="quiet" id="studio-model-test-note">测试使用当前填写的地址和模型。地址更换后请填写本次使用的密钥。保存设置后才会更新本机配置。</p>':''}<div class="form-actions">${workspace==='personal'?'<button type="button" class="button" data-action="test-model" aria-describedby="studio-model-test-note">测试当前填写内容</button>':''}<button class="button primary" type="submit">保存设置 ${icon('check')}</button></div></form>`+reminderPanel();}
/* 桌面待办提醒：半透明置顶小窗，汇总所有进行中项目里需要本人处理的事项。开关与透明度即时生效，不受任务运行影响。 */
function reminderPanel(){if(!state?.settings)return '';const s=state.settings;return `<section class="panel settings-panel" id="reminder-panel"><h2>桌面待办提醒</h2><p class="quiet">在桌面右下角显示半透明、始终置顶的待办窗：人员任务、待审核成果、Agent 代办成果、待答复的问题、待确认的前提约定，以及停止重试需要人工处理的 Agent 任务。鼠标移入时完全不透明；可拖动、折叠、暂停提醒。${state.reminder_running?'当前正在显示。':''}</p><div class="form-grid"><label class="check-field"><input id="reminder-enabled" type="checkbox" ${s.reminder_overlay?'checked':''}>显示桌面待办提醒窗</label><label class="field"><span>透明度 · ${Math.round((s.reminder_opacity||.9)*100)}%</span><input id="reminder-opacity" type="range" min="40" max="100" step="5" value="${Math.round((s.reminder_opacity||.9)*100)}"></label></div></section>`;}
document.addEventListener('change',async e=>{if(!['reminder-enabled','reminder-opacity'].includes(e.target.id))return;try{await api('reminder/settings',e.target.id==='reminder-enabled'?{enabled:e.target.checked}:{opacity:+e.target.value/100});notify(e.target.id==='reminder-enabled'?(e.target.checked?'已开启桌面待办提醒':'已关闭桌面待办提醒'):'透明度将在下次刷新提醒时生效');await refresh(true);}catch(err){notify(err.message,true);}});
/* The Studio inbox and desktop reminders share the same scoped handoff. */
const studioHeader=document.querySelector('.topbar');
const studioSections=[['任务','studio-team-tasks'],['对话','studio-conversation'],['论文','studio-papers'],['成员','studio-coordination'],['工具箱','studio-toolbox']];
const studioNav=document.createElement('nav');
studioNav.className='workspace-nav studio-workspace-nav';
studioNav.setAttribute('aria-label','团队工作台内容');
studioNav.innerHTML='<button type="button" data-workspace-todo>我的待办</button>'+studioSections.map(([label,id])=>
  `<a href="#${id}" data-workspace-section ${id==='studio-papers'?'data-studio-paper-link':''}>${label}</a>`).join('');
studioNav.hidden=true;
studioHeader.appendChild(studioNav);
const restoreStudioLink=installWorkspaceNavigation(studioHeader,studioSections.map(([,id])=>id));
const studioTodoScope=()=>teamData && ({team:teamData.team_id,member:teamData.me.id,project:teamData.project_id});
const readStudioTodo=path=>humanIo.get(path,displayedProject());
async function openStudioTodo(item){
 if(workspace!=='team')await switchStudioWorkspace('team',false);
 const initial=studioTodoScope();
 if(!initial||item.team_id!==initial.team||item.member_id!==initial.member)throw Error('当前账号与这项待办不匹配');
 if(item.project_id!==initial.project){
   if(!teamData.team_projects?.projects.some(p=>p.id===item.project_id&&p.state==='active'))throw Error('该项目已结束或不可用');
   await projectAction('team-select-project',{dataset:{id:item.project_id}},false);
 }
 const scope=studioTodoScope();
 const target=await resolveWorkspaceTodo(item,scope,readStudioTodo);
 const current=studioTodoScope();
 if(workspace!=='team'||current?.project!==scope.project||current.team!==scope.team||current.member!==scope.member)throw Error('工作区已切换，请重新打开待办');
 const id=target.id;
 switch(target.kind){
   case 'task_confirm': {
     const task=teamData.overview.tasks.find(row=>row.id===id);
     if(!task)throw Error('任务暂未同步，请稍后重试');
     workspaceSection('studio-team-tasks',false);
     return teamConfirm(id);
   }
   case 'agent_stuck': return teamAction('team-detail',{dataset:{id:String(id)}});
   case 'human_task': case 'human_review': case 'agent_result': case 'upcoming':
     return mountHumanViews()?.openTodo(target.kind,id);
   case 'issue': case 'issue_confirm':
     workspaceSection('studio-conversation',false);
     return issueViews()?.detail(id);
   case 'paper_review':
     if(teamData.project_state?.kind!=='research')throw Error('当前项目未启用论文工作区');
     workspaceSection('studio-papers',false);
     return mountPaperViews()?.open(id,true);
   case 'contract':
     manageOpen.add('orch');rememberTool('orch');render();
     workspaceSection('studio-toolbox',false);
     return mountOrchViews()?.open(id);
 }
}
installWorkspaceTodo({scope:studioTodoScope,read:readStudioTodo,open:openStudioTodo,notice:(message,kind)=>notify(message,kind!=='ok'),esc,
 async batch(ids){
   const result=await api('team/task/confirm-mine',{task_ids:ids});
   loadTeam(true).catch(()=>{});
   return result;
 }});
let openSeq=0;
async function handleOpenRequest(){
 const r=state?.open_request;
 if(!r||r.seq===openSeq)return;
 const first=!openSeq;
 openSeq=r.seq;
 if(first&&Date.now()/1000-(r.ts||0)>5&&r.seq>1)return;
 try{
   if(!r.kind){if(workspace!=='team')await switchStudioWorkspace('team',false);return;}
   await openStudioTodo(r);
 }catch(error){notify(error.message,true);}
}
const disclosureStates=new Map(),chatDrafts=new Map();
let stateRequest=0,appliedStateRequest=0;
function storeChatDraft(form){
 if(form?.dataset.chatProject)chatDrafts.set(form.dataset.chatProject,{text:form.elements.text.value,ask:form.elements.ask.value});
}
function restoreChatDraft(form){
 const draft=chatDrafts.get(form?.dataset.chatProject);
 if(!draft)return;
 form.elements.text.value=draft.text;
 form.elements.ask.value=[...form.elements.ask.options].some(o=>o.value===draft.ask)?draft.ask:'';
}
function render(refreshForge=false){
 return keepTaskFocus($('#studio-team-tasks'),()=>renderWorkspace(refreshForge),
   ()=>$('#studio-team-tasks-title')||$('#workspace-scope'));
}
function renderWorkspace(refreshForge){
 if(!state||studioStarting)return;
 const main=$('#main'), pageTop=window.scrollY, focusedInput=document.activeElement;
 const teamContext=state.settings.team_context||'';
 const project=workspace==='team'?teamData?.project_id:'';
 const context=workspace==='team'?'team:'+teamContext+':'+(project||state.settings.project_id||'default'):'personal';
 const previousContext=main.dataset.context, sameManagement=previousContext===context;
 const sectional=['team-chat-form','team-goal-form','experience-library','team-usage','settings-form','human-root','orch-root','paper-root','library-root'];
 if(!refreshForge)sectional.push('manage-forge');
 const retained=sameManagement?sectional.map(id=>document.getElementById(id)).filter(Boolean):[];
 const teamPane=workspace==='team'&&main.dataset.teamContext===teamContext&&$('#inline-team');
 if(teamPane)retained.push(teamPane);
 if(previousContext&&main.querySelector('details[data-disclosure]'))disclosureStates.set(previousContext,[...main.querySelectorAll('details[data-disclosure][open]')].map(e=>e.dataset.disclosure));
 const focusedDisclosure=focusedInput?.matches('details[data-disclosure]>summary')?focusedInput.parentElement.dataset.disclosure:null;
 const oldChat=document.getElementById('chat-scroll');
 const followChat=!oldChat||oldChat.scrollHeight-oldChat.scrollTop-oldChat.clientHeight<60;
 storeChatDraft(document.getElementById('team-chat-form'));
 const scrolls=sameManagement?Object.fromEntries([...document.querySelectorAll('.scroll-region')].filter(e=>e.id).map(e=>[e.id,[e.scrollTop,e.scrollLeft]])):{};
 main.dataset.studioProject=project||'';
 main.dataset.teamContext=teamContext;
 $('#workspace-scope').value=workspace;
 studioNav.hidden=workspace!=='team'||!teamData;
 studioNav.querySelector('[data-studio-paper-link]').hidden=teamData?.project_state?.kind!=='research';
 studioNav.querySelector('[data-workspace-todo]').disabled=!!teamData?.offline;
 $('#main').innerHTML=(workspace==='personal'?personalWork():teamView())+managementView();
 if(manageOpen.has('forge')&&!retained.some(n=>n.id==='manage-forge')){const remote=forgeSource==='team'&&workspace==='team',d=remote?forgeState?.team:forgeState?.local;if(d)installEngineViews($('#manage-forge'),d,{remote,key:workspace+':'+(forgePersonal||state.settings.project_id)+':'+forgeSource});if(workspace==='team'&&d&&project&&teamFeature('network'))installNetwork($('#manage-forge'),(path,body)=>api('forge/network'+path,body,project),'local:'+project+':'+forgeSource);}
 for(const node of retained){
   if(node.id==='team-chat-form'){
     const fresh=document.getElementById('team-chat-form');
     if(fresh){
       const oldSel=node.querySelector('select[name="ask"]'),newSel=fresh.querySelector('select[name="ask"]');
       if(oldSel&&newSel&&oldSel.innerHTML!==newSel.innerHTML){const curVal=oldSel.value;oldSel.innerHTML=newSel.innerHTML;oldSel.value=[...oldSel.options].some(o=>o.value===curVal)?curVal:'';}
       const sub=node.querySelector('button[type="submit"]');if(sub)sub.disabled=chatSending||!!teamData?.offline;
       const askIx=node.querySelector('[data-ix="ask"]');if(askIx)askIx.disabled=!!teamData?.offline;
       fresh.replaceWith(node);
     }
     continue;
   }
   document.getElementById(node.id)?.replaceWith(node);
 }
 if(!retained.some(n=>n.id==='team-chat-form'))restoreChatDraft(document.getElementById('team-chat-form'));
 renderMemoryPanel();mountHumanViews();main.dataset.context=context;
 if(workspace==='team'&&teamData&&toolTab==='team'&&!teamPane)manageTeam().catch(e=>notify(e.message,true));
 if(disclosureStates.has(context))for(const d of main.querySelectorAll('details[data-disclosure]'))d.open=disclosureStates.get(context).includes(d.dataset.disclosure);if(previousContext===context&&focusedDisclosure)[...$('#main').querySelectorAll('details[data-disclosure]')].find(e=>e.dataset.disclosure===focusedDisclosure)?.querySelector('summary')?.focus({preventScroll:true});
if(sameManagement){
 const focus=focusedInput?.isConnected?focusedInput:focusedInput?.matches('.tool-tab')?document.getElementById(focusedInput.id):null;
 if(focus&&document.activeElement!==focus)focus.focus({preventScroll:true});
 const section=focusedInput?.dataset.workspaceFocus&&document.getElementById(focusedInput.dataset.workspaceFocus);
 if(!focus&&section?.getClientRects().length)focusWorkspaceSection(section);
 window.scrollTo({top:pageTop,behavior:'instant'});
}
$('#version').textContent='TeamAgent '+(state.version_display||state.version);$('#update-text').textContent=state.update;
for(const [id,[top,left]] of Object.entries(scrolls)){const el=document.getElementById(id);if(el){el.scrollTop=top;el.scrollLeft=left;}}const chat=document.getElementById('chat-scroll');if(chat&&(followChat||teamJumpLatest)){chat.scrollTop=chat.scrollHeight;teamJumpLatest=false;requestAnimationFrame(()=>{if(document.getElementById('chat-scroll')===chat)chat.scrollTop=chat.scrollHeight;});}}

async function refresh(renderMain=false, syncTools=true){
 const request=++stateRequest, project=workspace==='personal'?selectedProject:null, page=personalTaskPage;
 try{
   const q=new URLSearchParams({since:String(sequence)});
   if(project){
     q.set('project',project);
     q.set('task_limit',String(PERSONAL_TASK_PAGE_SIZE));
     q.set('task_offset',String(page*PERSONAL_TASK_PAGE_SIZE));
   }
   const next=await api('state?'+q.toString());
   if(request<appliedStateRequest||project!==(workspace==='personal'?selectedProject:null)||(project&&page!==personalTaskPage))return;
   appliedStateRequest=request;
   if(state?.settings.team_context&&state.settings.team_context!==next.settings.team_context){location.reload();return;}
   const projectChanged=state&&state.settings.project_id!==next.settings.project_id;
   state=next;
   loadedTasksProject=project||'';
   if(project)personalTaskPage=Math.floor((next.tasks_offset||0)/PERSONAL_TASK_PAGE_SIZE);
   renderCommandApprovals();
   for(const e of state.events)if(e.seq>sequence){sequence=e.seq;events.push(e);}
   events=events.slice(-600);
   if(projectChanged)resetTeamProject();
   $('#connection').textContent='本机已连接';$('#connection').className='connection';$('#update-text').textContent=state.update;
   if(!studioThemeSynced&&state.settings?.ui_theme){studioThemeSynced=true;applyStudioTheme(state.settings.ui_theme,false);}
   renderStudioUserMenu();
   if(renderMain||projectChanged||!$('#main').dataset.loaded){render();$('#main').dataset.loaded='1';}
   else if(view==='team'&&workspace==='personal'&&!$('#dialog').open&&document.activeElement?.tagName!=='SELECT'){const sig=JSON.stringify([next.tasks,next.agents,sequence]);if(sig!==window.__studioSig){window.__studioSig=sig;render();}}
   if(projectChanged&&workspace==='team'&&!studioStarting)await (syncTools?syncTeamProject():loadTeam());
   if(!studioStarting)handleOpenRequest().catch(()=>{});
 }catch(e){
   if(request<appliedStateRequest)return;
   $('#connection').textContent='连接中断';$('#connection').className='connection error';
   if(!state)$('#main').innerHTML=empty('settings','本地连接已断开','重新打开 TeamAgent 桌面入口以恢复工作台。');
 }
}
const manageOpen=new Set(['code','forge']);

function renderCommandApprovals(){
 const button=$('#command-approvals'), count=state.approvals?.length||0;
 button.hidden=!count;
 button.textContent=count?`命令待确认 · ${count}`:'';
}

function openCommandApprovals(){
 const requests=state.approvals||[];
 if(!requests.length)return;
 modal('确认本地命令',`<div class="command-requests">${requests.map(r=>`<section>
   <h3>${r.scope==='team'?'团队':'个人'}任务 #${r.task} · ${esc(r.title)}</h3>
   <p class="quiet">工作目录 ${esc(r.cwd)} · 一次性授权</p>
   <pre>${esc(r.command)}</pre>
   <div class="form-actions"><button type="button" class="button" data-decision="deny" data-id="${esc(r.id)}">拒绝</button>
   <button type="button" class="button primary" data-decision="approve" data-id="${esc(r.id)}">运行一次</button></div>
 </section>`).join('')}</div>`);
 const host=$('#dialog-body');
 host.querySelectorAll('[data-decision]').forEach(btn=>btn.onclick=async()=>{
   for(const b of host.querySelectorAll('button'))b.disabled=true;
   try{
     await api('commands/decide',{id:btn.dataset.id,approved:btn.dataset.decision==='approve'});
   }catch(e){notify(e.message,true);}
   await refresh();
   $('#dialog').close();
   if(state.approvals?.length)openCommandApprovals();
 });
}
/* 第 13 段：电脑端工具箱只露常用分页；经验一个入口分两页，其余收进「更多」。分页编号不变，深链接照旧可用。 */
const STUDIO_TOOL_GROUPS=[['',['team','library','settings']],['经验',['forge','memory']],['更多',['activity','humans','orch','code','design','usage']]];
function studioToolGroups(tabs,tabHtml){return STUDIO_TOOL_GROUPS.map(([label,ids])=>[label,tabs.filter(t=>ids.includes(t[0]))]).filter(([,l])=>l.length).map(([label,list])=>`<div class="tool-group" role="presentation" data-tool-group="${label||'常用'}">${label?`<span class="tool-group-label" aria-hidden="true">${label}</span>`:''}${list.map(tabHtml).join('')}</div>`).join('');}
 /* 工具箱：所有工具区都保留在页面中（保持 id、草稿与懒加载逻辑），只显示当前分页 */
 function lastTool(scope){return localStorage.getItem('tm_studio_tool_'+scope)||(scope==='team'?localStorage.getItem('tm_studio_tool')||'team':'settings');}
function rememberTool(id){toolTab=id;localStorage.setItem('tm_studio_tool_'+workspace,id);}
let toolTab=lastTool('team'),teamTimelinePane='';
 function managementView(){const T=workspace==='team';const tabs=[['team','成员',()=>'<div id="inline-team">正在读取团队资料…</div>',T],['library','成果',()=>'<div id="library-root" class="library-tool"></div>',T],['settings',T?'设置':'个人设置',settings,true],['forge',T?'团队经验':'本机经验',forgeView,true],['memory','我的笔记',memoryView,true],['activity','时间轴',()=>teamTimelinePane,T],['humans','人员协同',()=>'<div id="human-root" class="human-tool"></div>',T],['orch','任务编排',()=>'<div id="orch-root" class="orch-tool"></div>',T],['code','共享代码',()=>teamData?teamCode():'<p class="quiet">连接团队后显示共享代码。</p>',T],['design','设计预览',designView,true],['usage','用量与费用',()=>'<div id="team-usage">正在读取用量…</div>',true]].filter(t=>t[3]);
 if(!tabs.some(t=>t[0]===toolTab))toolTab=tabs[0][0];
 const html=`<section class="paper-tools workspace-anchor" id="studio-toolbox" aria-label="工具箱"><div class="tool-tabs" role="tablist" aria-label="工具箱">${studioToolGroups(tabs,([id,title])=>`<button type="button" class="tool-tab${id===toolTab?' on':''}" role="tab" id="studio-tab-${id}" aria-controls="manage-${id}" data-tool="${id}" aria-selected="${id===toolTab}" tabindex="${id===toolTab?0:-1}">${title}</button>`)}</div>`+tabs.map(([id,title,body])=>`<section class="management-section tool-pane" id="manage-${id}" role="tabpanel" aria-labelledby="studio-tab-${id}" data-management="${id}" ${id===toolTab?'':'hidden'}><div class="management-body">${id===toolTab||id==='activity'||id==='humans'||id==='orch'||id==='papers'||id==='library'||manageOpen.has(id)?body():''}</div></section>`).join('')+`</section>`;
 teamTimelinePane='';return html;}
 function showToolTab(id){const pane=document.getElementById('manage-'+id);if(!pane)return;rememberTool(id);
 document.querySelectorAll('.tool-pane').forEach(p=>p.hidden=p!==pane);document.querySelectorAll('.tool-tab').forEach(b=>{const on=b.dataset.tool===id;b.classList.toggle('on',on);b.setAttribute('aria-selected',on);b.tabIndex=on?0:-1;});
 if(id!=='activity'&&(!manageOpen.has(id)||(id==='design'&&!design)))openManagement(id,false).catch(e=>notify(e.message,true));}
 document.addEventListener('click',e=>{const b=e.target.closest('.tool-tab');if(b)showToolTab(b.dataset.tool);});
 document.addEventListener('keydown',e=>{const b=e.target.closest?.('.tool-tab');if(!b||!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;e.preventDefault();const tabs=[...document.querySelectorAll('.tool-tab')],i=tabs.indexOf(b);const next=tabs[e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length];const id=next.dataset.tool;showToolTab(id);const selected=document.getElementById('studio-tab-'+id);selected?.focus({preventScroll:true});selected?.scrollIntoView({block:'nearest',inline:'nearest'});});
 function personalWork(){return projects()+`<details class="management-section" data-disclosure="personal-runtime"><summary>本机执行状态与日志</summary>${overview()}</details>`;}
 async function openManagement(id,scroll=true){manageOpen.add(id);rememberTool(id);render();const target=document.querySelector('.paper-tools');if(scroll)target?.scrollIntoView({block:'start'});if(id==='forge')await loadForge();if(id==='team')await manageTeam();if(id==='memory'){await loadMemories();render();if(workspace==='team'&&teamData&&!teamData.offline)await loadExchange();}if(id==='design'){try{design=await api('design');manageOpen.add('design');render();}catch(e){manageOpen.delete('design');throw e;}}if(id==='usage')await showUsage();if(id==='humans')await mountHumanViews()?.loadHumans(true);if(id==='orch')await mountOrchViews()?.load(true);if(id==='library')await mountHumanViews()?.loadLibrary();if(id==='papers')await mountPaperViews()?.load(true);}
 document.addEventListener('toggle',e=>{const id=e.target.dataset?.management;if(!id)return;if(e.target.open){if(!manageOpen.has(id))openManagement(id,false).catch(e=>notify(e.message,true));}else manageOpen.delete(id);},true);
 document.getElementById('workspace-scope').onchange=e=>teamAction('workspace',{dataset:{workspace:e.target.value}});
 async function navigate(id){if(id==='projects'){if(workspace!=='personal'){const sc=document.getElementById('workspace-scope');if(sc)sc.value='personal';await teamAction('workspace',{dataset:{workspace:'personal'}});}window.scrollTo({top:0,behavior:'instant'});return;}view='team';if(id==='team'&&workspace==='team'&&!teamData){await loadTeam();if(!teamData){if($('#studio-auth').hidden)await openTeamAccount(teamError);return;}}render();if(!forgeState)await loadForge();if(['forge','memory','design','settings','code','team','usage'].includes(id)&&id!=='team')return openManagement(id);if(id==='manage')return openManagement('team');if(workspace==='team'){await loadTeam();await loadExchange();}window.scrollTo({top:0,behavior:'instant'});}
async function loadExchange(){
 if(!state?.settings||workspace!=='team'||studioStarting||!teamData||teamData.offline||!$('#studio-auth').hidden)return;
 const expected=state.settings.project_id||'default';
 if(loadingExtra===expected)return;
 const request=++exchangeRequest;
 loadingExtra=expected;
 try{
   if(workspace==='team')await loadTeam();
   if(!teamData||teamData.project_id!==expected||!$('#studio-auth').hidden)return;
   const next=await api('exchange',undefined,expected);
   if(request!==exchangeRequest||expected!==teamData?.project_id)return;
   exchange=next;
   if(toolTab==='memory')await loadMemories();
   const active=document.activeElement,busySelect=active?.tagName==='SELECT'&&!active.closest('#team-chat-form');
   if(view==='team'&&!busySelect&&!$('#dialog').open)render();
 }catch(e){
   if(request===exchangeRequest&&e.code!=='workspace_changed')notify(e.message,true);
 }finally{
   if(request===exchangeRequest)loadingExtra='';
 }
}
function modal(title,body){
 const dialog=$('#dialog');
 dialog.dataset.studioProject=displayedProject()||teamData?.project_id||'';
 $('#dialog-title').textContent=title;$('#dialog-body').innerHTML=body;dialog.showModal();
}
function formModal(title,body,submit,label='保存'){modal(title,`<form id="modal-form"><div class="form-grid">${body}</div><div class="form-actions"><button class="button primary" type="submit">${label}</button></div><div class="inline-error" role="alert"></div></form>`);$('#modal-form').addEventListener('submit',async e=>{e.preventDefault();const form=e.currentTarget,b=form.querySelector('button[type=submit]');b.disabled=true;try{await submit(Object.fromEntries(new FormData(form)));$('#dialog').close();await refresh(true);if(manageOpen.has('memory')){await loadMemories();render();}}catch(err){form.querySelector('.inline-error').textContent=err.message;}finally{b.disabled=false;}});}
async function action(name,el){if(['memory-detail','memory-source','memory-page'].includes(name))return memoryAction(name,el);if(name==='team-account')return openTeamAccount();if(name==='team-logout')return openTeamLogout();if(name==='command-approvals')return openCommandApprovals();if(name.startsWith('forge-'))return forgeAction(name,el);if(name.startsWith('team-')||['workspace','refresh-team','promote-memory','research-item'].includes(name))return teamAction(name,el);switch(name){case'navigate':return navigate(el.dataset.view);case'go-projects':return navigate('projects');case'go-settings':return navigate('settings');case'reset-execution':await api('settings',AUTO_EXECUTION);document.getElementById('legacy-execution')?.remove();notify('已恢复自动');break;case'select-project':selectedProject=el.dataset.id;personalTaskPage=0;forgePersonal=selectedProject;forgeState=null;await refresh(true);await loadForge();return;case'personal-task-page':personalTaskPage=Number(el.dataset.page);await refresh(true);return;case'start-team':await api('team/start',{});notify('团队 Agent 已启动');break;case'stop':await api('stop',{id:el.dataset.id});break;case'stop-personal':{const a=state.agents.findLast(a=>a.scope==='personal'&&a.children.some(c=>c.task_id===Number(el.dataset.id))&&a.alive);if(a)await api('stop',{id:a.id});break;}case'run-task':await api('tasks/run',{id:Number(el.dataset.id)});notify('个人任务已启动');break;case'new-project':return formModal('新建个人项目',field('项目名称','name','text','','例如：我的作品集',true)+`<label class="field full">本地项目目录<div class="folder-pick-row"><input name="root" type="text" value="" placeholder="例如：D:\\projects\\portfolio" required><button type="button" class="button" data-action="pick-folder">选择文件夹</button></div></label>`,async d=>{const r=await api('projects',d);selectedProject=r.id;personalTaskPage=0;},'创建项目');case'pick-folder':{const inp=el.closest('form')?.querySelector('input[name="root"]');const r=await api('pick-folder',{initial:inp?.value||''});if(r?.path&&inp){inp.value=r.path;inp.dispatchEvent(new Event('input',{bubbles:true}));}return;}case'new-task':if(!selectedProject)throw Error('请先创建项目');return formModal('添加个人任务',field('任务目标','title','text','','简要描述要完成的事',true)+area('任务说明','detail','','提供背景、范围与已有文件说明')+area('验收标准','accept','','用可检查的结果描述完成条件'),d=>api('tasks',{...d,project:selectedProject}),'添加任务');case'new-message':if(!exchange)await loadExchange();if(!exchange)throw Error('请先连接团队');return formModal('发送团队消息',`<label class="field">收件成员<select name="recipient">${exchange.members.map(m=>`<option value="${m.id}">${esc(m.name)}</option>`).join('')}</select></label><label class="field">类型<select name="topic"><option value="question">提问</option><option value="answer">回复</option><option value="handoff">交接</option><option value="experience">经验</option></select></label>${area('消息','text','','写清楚问题或交接内容')}`,async d=>{await api('exchange/send',{...d,recipient:Number(d.recipient)});await loadExchange();},'发送');case'refresh-exchange':return loadExchange();case'new-memory':return formModal('记录一条经验',field('标题','title','text','','给这条经验起个清楚的名字',true)+area('问题','problem')+area('解决方法','solution')+area('验证记录','validation','','写实际做过的检查与结果')+area('适用边界','limits','','说明前提、限制和不适用情况')+field('标签 · 用逗号分隔','tags','text','','例如：设计, Python',true),d=>api('memory',{...d,tags:d.tags.split(/[,，]/).map(s=>s.trim()).filter(Boolean)}));case'share-memory':await api('memory/share',{id:el.dataset.id}, el.closest('dialog')?.dataset.studioProject);notify('已提交团队审核');break;case'review-experience':await api('experience/review',{id:Number(el.dataset.id),status:el.dataset.status},el.closest('dialog')?.dataset.studioProject);$('#dialog').close();await loadExchange();notify('经验状态已更新');break;case'feedback-experience':await api('experience/feedback',{id:Number(el.dataset.id),outcome:el.dataset.outcome},el.closest('dialog')?.dataset.studioProject);$('#dialog').close();notify('适用性反馈已保存');break;case'install-preview':case'install-mcp':await api('install',{kind:'all'});notify('安装已在后台开始，可在工作台日志查看结果');break;case'test-model':{
 const form=el.closest('form'), fields=form.elements;
 if(!fields.llm_base.reportValidity())return;
 notify('正在测试当前填写的本机模型配置…');
 const r=await api('test-model',{scope:'personal',llm_base:fields.llm_base.value,model:fields.model.value,llm_key:fields.llm_key.value});
 notify(String(r.message));break;
 }default:return;}await refresh(true);}
document.addEventListener('click',async e=>{const el=e.target.closest('[data-action]');if(!el||el.disabled)return;el.disabled=true;try{await action(el.dataset.action,el);}catch(err){notify(err.message,true);}finally{el.disabled=false;}});
document.addEventListener('change',e=>{if(e.target.id==='log-filter'){logFilter=e.target.value;$('#logs').innerHTML=logs();}});
document.addEventListener('submit',async e=>{if(e.target.id!=='settings-form')return;e.preventDefault();const form=e.target,values=Object.fromEntries(new FormData(form));try{await api('settings',values);notify('设置已保存');await refresh(true);}catch(err){notify(err.message,true);}});
$('#dialog-close').onclick=()=>$('#dialog').close();
$('#update').onclick=async()=>{try{await api('update',{});notify('正在检查客户端更新');}catch(e){notify(e.message,true);}};
$('#quit').onclick=()=>{modal('退出工作台',`<p>正在运行的任务将停止，可在下次打开后继续。</p><div class="form-actions"><button class="button danger" id="confirm-quit">退出</button></div>`);$('#confirm-quit').onclick=async()=>{try{await api('quit',{});$('#dialog').close();notify('工作台已退出');}catch(e){notify(e.message,true);}};};

async function startStudio(){
 await refresh();
 if(state?.settings.token_saved)await loadTeam();
 if(state&&!teamData)await openTeamAccount(teamError);
 else if(teamData)showAccountPage(false);
 studioStarting=false;
 document.body.classList.remove('studio-starting');
 if(teamData){
   render();
   renderStudioUserMenu();
   restoreStudioLink();
   if(toolTab!=='activity'&&!manageOpen.has(toolTab))openManagement(toolTab,false).catch(e=>notify(e.message,true));
   await loadExchange();
   if(teamData)await loadForge();
 }
}
let studioThemeSynced=false;
function preferredStudioTheme(){
 try{
   const srv=state?.settings?.ui_theme;
   if(srv==='dark'||srv==='light')return srv;
   const saved=localStorage.getItem('teamagent-theme');
   if(saved==='dark'||saved==='light')return saved;
   if(window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches)return 'dark';
 }catch(_){}
 return 'light';
}
function applyStudioTheme(mode,persist=true){
 const dark=mode==='dark';
 if(dark)document.documentElement.dataset.theme='dark';
 else delete document.documentElement.dataset.theme;
 if(persist){
   studioThemeSynced=true;
   try{localStorage.setItem('teamagent-theme',dark?'dark':'light');}catch(_){}
   api('ui/theme',{theme:dark?'dark':'light'}).catch(()=>{});
 }
 const btn=$('#studio-theme-toggle');
 if(btn){btn.title=dark?'切换到浅色':'切换到暗色';btn.innerHTML=dark?'<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6 6 6M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4"/></svg>':'<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5a8.5 8.5 0 1 0 10.7 10.7Z"/></svg>';btn.setAttribute('aria-pressed',String(dark));}
}
function toggleStudioTheme(){applyStudioTheme(document.documentElement.dataset.theme==='dark'?'light':'dark',true);}
function renderStudioUserMenu(){
 let s={}, me=null;
 try{s=state?.settings||{};}catch(_){}
 try{me=teamData?.me||null;}catch(_){}
 const name=me?.name||(s.account_session?'已登录账号':s.token_saved?'登录码成员':'未登录');
 const role=me?(me.owner?'所有者':me.role==='admin'?'管理员':'成员'):'';
 const who=$('#studio-who'),av=$('#studio-who-avatar'),uname=$('#studio-user-name'),umeta=$('#studio-user-meta');
 if(who)who.textContent=role?`${name}（${role}）`:name;
 if(av)av.textContent=(name&&name!=='未登录')?name.trim().charAt(0).toUpperCase():'?';
 if(uname)uname.textContent=name;
 if(umeta){
   const mode=s.account_session?'账号会话':s.token_saved?'登录码进入':'未连接团队';
   umeta.textContent=[role,mode].filter(Boolean).join(' · ');
 }
 const acctBtn=$('#studio-menu-account'),outBtn=$('#studio-menu-logout');
 if(acctBtn)acctBtn.textContent=s.account_session?'我的团队 / 切换团队':s.token_saved?'切换账号 / 团队':'登录账号';
 if(outBtn){
   outBtn.hidden=!(s.account_session||s.token_saved);
   outBtn.textContent=s.account_session?'退出登录':'退出当前团队';
 }
}
applyStudioTheme(preferredStudioTheme(),false);
if($('#studio-theme-toggle'))$('#studio-theme-toggle').onclick=toggleStudioTheme;
document.addEventListener('toggle',e=>{
 const d=e.target;
 if(!d||!d.open||!d.matches?.('.topbar details.compact-menu'))return;
 const sum=d.querySelector('summary');
 if(sum){
   const top=Math.max(44,Math.min(window.innerHeight-160,Math.round(sum.getBoundingClientRect().bottom+6)));
   d.style.setProperty('--menu-top',`${top}px`);
 }
},true);
document.addEventListener('click',e=>{
 const m=$('#studio-user-menu');
 if(m&&m.open){
   if(!m.contains(e.target)||e.target.closest('.menu-items button'))m.open=false;
 }
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){
   const m=$('#studio-user-menu');
   if(m&&m.open){m.open=false;m.querySelector('summary')?.focus();}
 }
});

startStudio().catch(e=>{studioStarting=false;document.body.classList.remove('studio-starting');notify(e.message,true);});
setInterval(()=>{if(!document.hidden)refresh();},4000);document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});

document.addEventListener('click',async e=>{const b=e.target.closest('[data-coord-control]');if(!b)return;b.disabled=true;try{await api('team/control',{member_id:Number(b.dataset.coordControl),paused:b.dataset.paused==='true'});await loadTeam();await loadExchange();}catch(err){notify(err.message,true);b.disabled=false;}});
setInterval(()=>{if(view==='team'&&workspace==='team'&&!document.hidden&&!$('#dialog').open)loadExchange();},7000);
