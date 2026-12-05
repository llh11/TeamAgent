/* 单页仪表盘：上方状态与任务/对话/成员三栏，下方低频功能收进一个工具箱分页。原有控件保留身份与权限。 */
document.getElementById('legacy-controls')?.remove();
const management=document.createElement('section');management.id='management-page';management.className='paper-tools';management.setAttribute('aria-label','工具箱');
const toolTabs=document.createElement('div');toolTabs.className='tool-tabs';toolTabs.setAttribute('role','tablist');management.appendChild(toolTabs);
toolTabs.setAttribute('aria-label','工具箱');
const hubMain=document.getElementById('hub-main');
const taskPanel=document.getElementById('project-tasks');
const conversation=document.getElementById('conversation');
const coordination=document.getElementById('coordination-page');
const researchWorkspace=$('research-workspace');
conversation.before(taskPanel);
conversation.after(coordination);
coordination.after(researchWorkspace);
hubMain.appendChild(management);
const contentNav=document.createElement('nav');
contentNav.className='content-nav workspace-nav';contentNav.setAttribute('aria-label','工作台内容');
contentNav.innerHTML='<button type="button" data-workspace-todo>我的待办</button>';
const workspaceSections=[['任务','project-tasks'],['对话','conversation'],['论文','research-workspace'],['成员','coordination-page'],['工具箱','management-page']];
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
const restoreWorkspaceLink=installWorkspaceNavigation(workspaceHeader,workspaceSections.map(([,id])=>id));
function addTab(id,title,admin){
 const b=document.createElement('button');b.type='button';b.className='tool-tab'+(admin?' adm':'');b.dataset.tool=id;b.setAttribute('role','tab');b.setAttribute('aria-controls','manage-'+id);b.textContent=title;
 /* 按用户任务分组；分组顺序固定，组内保持挂载顺序 */
 const label=toolGroupOf(id);let group=toolTabs.querySelector(`[data-tool-group="${label}"]`);
 if(!group){toolTabs.insertAdjacentHTML('beforeend',toolGroupsHtml([[id]],()=>'' ));group=toolTabs.querySelector(`[data-tool-group="${label}"]`);
  const order=[...TOOL_GROUPS.map(g=>g[0]),'其他'],next=[...toolTabs.children].find(g=>order.indexOf(g.dataset.toolGroup)>order.indexOf(label));if(next)toolTabs.insertBefore(group,next);}
 group.appendChild(b);
}
function mountManagement(id,title,body,admin=false){
 const d=document.createElement('details');d.id='manage-'+id;d.className='management-section'+(admin?' adm':'');
 const heading=document.createElement('summary');heading.id={team:'teambtn',usage:'usagebtn',connection:'mybtn',settings:'setbtn',engine:'project-engine',humans:'manage-humans-title',papers:'manage-papers-title',library:'manage-library-title'}[id]||'manage-'+id+'-title';heading.textContent=title;
 d.appendChild(heading);
 const content=document.getElementById(body);d.appendChild(content);management.appendChild(d);
 content.querySelector(':scope>.dh')?.setAttribute('hidden','');content.classList.add('inline-tool');addTab(id,title,admin);return d;
}
const activity=document.querySelector('.task-timeline');activity.classList.add('work-activity','management-section');activity.id='manage-activity';activity.querySelector('summary').textContent='执行时间轴与动态';
activity.appendChild(document.getElementById('pane-logs'));activity.appendChild(document.querySelector('#hub-main>.side'));
management.appendChild(activity);addTab('activity','时间轴与动态');
mountManagement('humans','人员协同','humanBody');
mountManagement('orch','任务编排','orchBody');
mountManagement('library','资料库','libraryBody');
mountManagement('code','共享代码','pane-code');
mountManagement('engine','协进引擎','manage-engine-body').appendChild(forgeEvalHost);
mountManagement('team','团队与账号','teamDialog');
mountManagement('schedule','成员日程','scheduleBody');
mountManagement('usage','用量与费用','usageDialog');
mountManagement('connection','个人接入','mydrawer');
const projectToolsBody=document.createElement('div');
projectToolsBody.id='project-tools-body';
management.appendChild(projectToolsBody);
mountManagement('project-tools','项目接入与算力','project-tools-body');
document.getElementById('manage-connection').addEventListener('toggle', e => {
 if(!e.target.open)showMcpSecret();
});
mountManagement('settings','设置','drawer',true);
/* 工具箱同一时间只展开一页；展开触发原有 toggle 加载逻辑 */
function hubTab(id,initial=false){
 const d=document.getElementById('manage-'+id);
 if(!d||d.hidden||(d.classList.contains('adm')&&ME?.role!=='admin'))id='activity';
 /* 账号已登录但尚未加入团队：只有“团队与账号”可用，其余分页需要团队成员令牌 */
 if(!TOKEN&&document.getElementById('app').hidden)return;   // 登录页显示中：不恢复分页，避免触发需要登录的加载
 if(!TOKEN&&id!=='team'){toast('请先在“团队与账号”中创建或加入团队，再使用该功能','bad');id='team';}
 management.querySelectorAll(':scope>details').forEach(x=>{const on=x.id==='manage-'+id;if(x.open!==on)x.open=on;});
 toolTabs.querySelectorAll('.tool-tab').forEach(b=>{const on=b.dataset.tool===id;b.classList.toggle('on',on);b.setAttribute('aria-selected',on);b.tabIndex=on?0:-1;});
 if(!document.getElementById('app').hidden)siteViews.show(id,{initial});
 if(TOKEN&&!initial)localStorage.setItem('tm_tool',id);
}
function restoreHubTab(){
 if(toolTabs.querySelector('[aria-selected="true"]'))return;
 const saved=localStorage.getItem('tm_tool');
 hubTab(saved==='project-tools'&&location.hash!=='#management-page'?'activity':saved||'activity',true);
}
toolTabs.addEventListener('click',e=>{const b=e.target.closest('.tool-tab');if(b)hubTab(b.dataset.tool);});
toolTabs.addEventListener('keydown',e=>{
 if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
 const tabs=[...toolTabs.querySelectorAll('.tool-tab')].filter(b=>!b.hidden),i=tabs.indexOf(document.activeElement);if(i<0)return;e.preventDefault();
 const next=tabs[e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length];next.focus();hubTab(next.dataset.tool);
});
function hubView(view){
 document.getElementById('app').dataset.area='work';
 if(view==='manage')workspaceSection('management-page',false);else window.scrollTo({top:0,behavior:'instant'});
}
function hubManage(id,open=true){
 const d=document.getElementById('manage-'+id);if(!d)return;
 if(open){hubTab(id);workspaceSection('management-page',false);}
 else if(d.open)hubTab('activity');
}
let paperProject='';
function loadPaperTools(){
 if(!ME)return;const key=TOKEN+':'+PROJECT_ID;if(key===paperProject)return;paperProject=key;
 if(document.getElementById('manage-code')?.open)loadTree();
 if(document.getElementById('manage-engine')?.open)showForge();
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-hub-view]');if(b){e.preventDefault();hubView(b.dataset.hubView);}});
management.addEventListener('toggle',e=>{if(!e.target.open)return;const id=e.target.id;if(id==='manage-team'&&(!TOKEN||ME))openTeams();if(id==='manage-schedule'&&ME)openSchedule();if(id==='manage-connection'||id==='manage-usage'&&ME)loadMine();if(id==='manage-settings')loadSettings();if(id==='manage-code'&&ME)loadTree();if(id==='manage-engine'&&ME)showForge();if(id==='manage-project-tools'&&ME)window.refreshSurfacePanel?.(PROJECT_ID,PROJECT_KIND);},true);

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
    workspaceSection('project-tasks',false);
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
  case 'agent_stuck':
    hubManage('activity');
    timelineTask=id;timelineDetail();
    $('timeline-task').classList.add('workspace-anchor');
    workspaceSection('timeline-task');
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
