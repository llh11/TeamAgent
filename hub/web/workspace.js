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
const workspaceSections=[['任务','project-tasks'],['对话','conversation'],['论文','research-workspace'],['交付','delivery']];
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
