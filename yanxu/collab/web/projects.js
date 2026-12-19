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
