/* 单页仪表盘：上方状态与任务/对话/成员三栏，下方低频功能收进一个工具箱分页。原有控件保留身份与权限。 */
document.getElementById('legacy-controls')?.remove();
const management=document.createElement('section');management.id='management-page';management.className='paper-tools';management.setAttribute('aria-label','工具箱');
const toolTabs=document.createElement('div');toolTabs.className='tool-tabs';toolTabs.setAttribute('role','tablist');management.appendChild(toolTabs);
toolTabs.setAttribute('aria-label','工具箱');
const hubMain=document.getElementById('hub-main');
const taskPanel=document.getElementById('project-tasks');
const conversation=document.getElementById('conversation');
const coordination=document.getElementById('coordination-page');
conversation.before(taskPanel);
conversation.after(coordination);
hubMain.appendChild(management);
const contentNav=document.createElement('nav');
contentNav.className='content-nav';contentNav.setAttribute('aria-label','工作台内容');
for(const [label,target] of [['任务','project-tasks'],['对话','conversation'],['成员','coordination-page'],['工具箱','management-page']]){
 const link=document.createElement('a');
 link.textContent=label;link.href='#'+target;
 contentNav.appendChild(link);
}
document.getElementById('welcome').after(contentNav);
function addTab(id,title,admin){
 const b=document.createElement('button');b.type='button';b.className='tool-tab'+(admin?' adm':'');b.dataset.tool=id;b.setAttribute('role','tab');b.setAttribute('aria-controls','manage-'+id);b.textContent=title;toolTabs.appendChild(b);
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
mountManagement('engine','协进引擎','manage-engine-body');
mountManagement('team','团队与账号','teamDialog');
mountManagement('schedule','成员日程','scheduleBody');
mountManagement('usage','用量与费用','usageDialog');
mountManagement('connection','本地接入','mydrawer');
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
 hubTab(localStorage.getItem('tm_tool')||'activity',true);
}
toolTabs.addEventListener('click',e=>{const b=e.target.closest('.tool-tab');if(b)hubTab(b.dataset.tool);});
toolTabs.addEventListener('keydown',e=>{
 if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
 const tabs=[...toolTabs.querySelectorAll('.tool-tab')].filter(b=>!b.hidden),i=tabs.indexOf(document.activeElement);if(i<0)return;e.preventDefault();
 const next=tabs[e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length];next.focus();hubTab(next.dataset.tool);
});
function hubView(view){
 document.getElementById('app').dataset.area='work';
 if(view==='manage')management.scrollIntoView({block:'start'});else window.scrollTo({top:0,behavior:'instant'});
}
function hubManage(id,open=true){
 const d=document.getElementById('manage-'+id);if(!d)return;
 if(open){hubTab(id);management.scrollIntoView({block:'start'});}
 else if(d.open)hubTab('activity');
}
let paperProject='';
function loadPaperTools(){
 if(!ME)return;const key=TOKEN+':'+PROJECT_ID;if(key===paperProject)return;paperProject=key;
 if(document.getElementById('manage-code')?.open)loadTree();
 if(document.getElementById('manage-engine')?.open)showForge();
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-hub-view]');if(b){e.preventDefault();hubView(b.dataset.hubView);}});
management.addEventListener('toggle',e=>{if(!e.target.open)return;const id=e.target.id;if(id==='manage-team'&&(!TOKEN||ME))openTeams();if(id==='manage-schedule'&&ME)openSchedule();if(id==='manage-connection')loadMine();if(id==='manage-settings')loadSettings();if(id==='manage-code'&&ME)loadTree();if(id==='manage-engine'&&ME)showForge();},true);
hubView('work');
