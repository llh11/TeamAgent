/* Project navigation and management use the same permissions as the local app. */
let projectData=null,projectSig='';
const projectStates={active:'进行中',paused:'已暂停',completed:'已完成',archived:'已归档'};
const projectKinds={dev:'开发项目',research:'科研 · 论文项目'};
const kindSelect=k=>`<label class="lb">项目性质<select name="kind">${Object.entries(projectKinds).map(([v,l])=>`<option value="${v}" ${k===v?'selected':''}>${l}</option>`).join('')}</select></label><p class="sub">开发项目的任务清单展示编程任务；科研项目展示论文的章节写作、实验与人工事项。两类项目共用调度、Agent 执行、协进引擎与共享代码。</p>`;
const projectDialog=document.createElement('dialog');projectDialog.className='usage-dialog project-dialog';document.body.appendChild(projectDialog);
const projectBar=document.createElement('div');projectBar.className='project-bar';
document.querySelector('header.top .grow').before(projectBar);
function chooseProject(id){localStorage.setItem('tm_project_'+TOKEN,id);location.reload();}
function projectModal(title,body){projectDialog.innerHTML=`<div class="dh"><h2>${esc(title)}</h2><button class="btn ghost" data-close>关闭</button></div>${body}`;projectDialog.querySelector('[data-close]').onclick=()=>projectDialog.close();projectDialog.showModal();}
async function refreshProjects(){
 if(!TOKEN||!ME||projectDialog.open||document.querySelector('.top .compact-menu[open]')||(projectBar.contains(document.activeElement)&&document.activeElement?.tagName==='SELECT'))return;
 const r=await api('/api/projects');if(!r.ok)return;projectData=r;
 const signature=JSON.stringify([r.current,r.projects,r.team_name,r.owner_id,r.can_manage,ME.id]);loadPaperTools();if(signature===projectSig)return;projectSig=signature;
 projectBar.innerHTML=`<b>${esc(r.team_name)}</b><label class="team-picker-label" hidden>团队 <select id="team-picker" aria-label="切换团队"></select></label><label>项目分区 <select id="project-picker" aria-label="项目分区">${r.projects.map(p=>`<option value="${esc(p.id)}" ${p.id===PROJECT_ID?'selected':''}>${esc(p.name)} · ${p.kind==='research'?'科研 · ':''}${projectStates[p.state]} · 优先级 ${p.priority}</option>`).join('')}</select></label><span class="sub">${ME.id===r.owner_id?'团队所有者':ME.role==='admin'?'团队管理员':'团队成员'}</span>`;
 renderTeamSwitcher();
 $('project-management-actions').innerHTML=r.can_manage?'<button class="btn ghost" id="new-team-project">新建项目</button><button class="btn ghost" id="edit-team-project">项目调控</button>':'';
 $('project-picker').onchange=e=>chooseProject(e.target.value);
 const forgeButton=$('project-engine');forgeButton.onclick=null;forgeButton.disabled=false;
 $('new-team-project')?.addEventListener('click',()=>{
  projectModal('新建团队项目',`<form id="project-new"><label class="lb">项目名称<input name="name" required maxlength="80"></label>${kindSelect('dev')}<label class="lb">项目说明（科研项目会作为论文的研究目标）<textarea name="brief" maxlength="10000"></textarea></label><label class="lb">项目要求<textarea name="instructions" maxlength="4000"></textarea></label><button class="btn">创建项目</button><p class="bad" data-error></p></form>`);
  $('project-new').onsubmit=e=>{e.preventDefault();withBtn(e.submitter,async()=>{try{const j=await api('/api/projects',Object.fromEntries(new FormData(e.target)));if(j.ok)chooseProject(j.project_id);else projectDialog.querySelector('[data-error]').textContent=j.error||'创建失败';}catch(err){projectDialog.querySelector('[data-error]').textContent=err.message||'创建失败';}});};
 });
 $('edit-team-project')?.addEventListener('click',()=>{
  const p=r.projects.find(p=>p.id===PROJECT_ID);
  projectModal('项目调控',`<form id="project-edit"><label class="lb">名称<input name="name" value="${esc(p.name)}" required maxlength="80"></label><label class="lb">项目状态<select name="state">${Object.entries(projectStates).map(([k,v])=>`<option value="${k}" ${p.state===k?'selected':''}>${v}</option>`).join('')}</select></label><label class="lb">优先级（1最高）<input name="priority" type="number" min="1" max="10" value="${p.priority}"></label>${kindSelect(p.kind||'dev')}<label class="lb">所有者要求<textarea name="instructions" maxlength="4000">${esc(p.instructions)}</textarea></label><p class="sub">暂停、完成和归档会停止该项目继续执行。自动模式在当前任务保存结束后按优先级选择可工作项目。</p><button class="btn">保存调控</button><p class="bad" data-error></p></form>`);
  $('project-edit').onsubmit=e=>{e.preventDefault();withBtn(e.submitter,async()=>{try{const j=await api('/api/projects/'+p.id,Object.fromEntries(new FormData(e.target)));if(j.ok){projectDialog.close();projectSig='';await refreshProjects();await refresh();}else projectDialog.querySelector('[data-error]').textContent=j.error||'保存失败';}catch(err){projectDialog.querySelector('[data-error]').textContent=err.message||'保存失败';}});};
 });
 if($('app').dataset.area==='work')showProjectAgents();
}
let coordinationRequest=0;
async function showProjectAgents(){
 const request=++coordinationRequest,root=$('coordination-page');
 if(!root.innerHTML)root.textContent='正在读取协作状态…';
 try{
 const needOverview = !(typeof O !== 'undefined' && O?.members);
 const [roster,mail,devices]=await Promise.all([needOverview ? api('/api/overview') : Promise.resolve({ok:true,overview:O,project_state:projectData?.current}),api('/api/agents/messages?audit=1'),api('/api/agents')]);
 if(request!==coordinationRequest)return;
 if(!roster.ok||!mail.ok||!devices.ok)throw Error('暂时无法读取协作状态，请稍后刷新。');
 const scroll=root.querySelector('.coord-mail')?.scrollTop||0,focus=root.contains(document.activeElement)?document.activeElement?.dataset.coordControl:null;
 root.innerHTML=coordinationOverview(devices.nodes||[],mail.messages||[],{members:roster.overview.members,manage:projectData?.can_manage,me:ME.id,active:(roster.project_state?.state||'active')==='active'});
 root.querySelector('.coord-mail').scrollTop=scroll;
 if(focus)root.querySelector(`[data-coord-control="${focus}"]`)?.focus({preventScroll:true});
 root.querySelectorAll('[data-coord-control]').forEach(b=>b.onclick=async()=>{
  b.disabled=true;try{const j=await api('/api/agents/control',{member_id:Number(b.dataset.coordControl),paused:b.dataset.paused==='true'});if(!j.ok)throw Error(j.error);await showProjectAgents();}catch(e){toast(e.message,'bad');b.disabled=false;}
 });
 }catch(e){if(request===coordinationRequest){root.textContent=e.message;}}
}
setInterval(()=>{if(TOKEN&&ME&&$('app').dataset.area==='work'&&!document.hidden)showProjectAgents();},20000);
setInterval(()=>{if(!document.hidden)refreshProjects().catch(()=>{});},20000);
