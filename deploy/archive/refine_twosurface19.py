"""One-time source migration: two primary surfaces, inline secondary tools."""
from pathlib import Path
import re,shutil
R=Path(__file__).resolve().parents[1]
OUT=R/'deploy/backups/20261028/twosurface19/source-before'
def edit(name,fn):
 p=R/name; dest=OUT/name;dest.parent.mkdir(parents=True,exist_ok=True)
 if dest.exists():raise RuntimeError('Already migrated: '+name)
 shutil.copy2(p,dest);p.write_text(fn(p.read_text(encoding='utf-8')),encoding='utf-8')

def webhtml(s):
 logo=re.search(r'<a class="hub-logo".*?</a>',s,re.S).group().replace('data-hub-view="tasks"','data-hub-view="work"')
 start=s.index('<aside class="hub-sidebar"');end=s.index('<header class="top"',start)
 s=s[:start]+s[end:]
 s=s.replace('data-area="tasks"','data-area="work"')
 s=re.sub(r'<button class="menu-toggle" id="hub-menu".*?</button>',logo+'<nav class="surface-nav" aria-label="主导航"><button class="selected" data-hub-view="work" aria-current="page">工作台</button><button data-hub-view="manage">管理</button></nav>',s)
 s=s.replace('<span class="top-context">团队工作空间 /</span>','')
 s=s.replace('<h1 id="workspace-title">任务与进度</h1>','<h1 id="workspace-title">工作台</h1>')
 s=re.sub(r'<div class="tabs" role="tablist">.*?</div>', '<div class="ph chat-heading"><h2>团队对话</h2><span class="sub" id="convhint"></span></div>',s,flags=re.S)
 # Keep existing controllers and IDs, with ordinary inline containers instead of full-screen tools.
 s=s.replace('<dialog id="teamDialog"','<div id="teamDialog"').replace('<dialog id="usageDialog"','<div id="usageDialog"')
 for ident in ('teamDialog','usageDialog'):
  start=s.index('<div id="'+ident+'"');end=s.index('</dialog>',start);s=s[:end]+'</div>'+s[end+9:]
 return s
edit('hub/web/index.html',webhtml)
edit('hub/web/workspace.js',lambda s:'''/* Two surfaces share the same project, identity and existing controllers. */
const hubMenu=()=>{};
const management=document.createElement('main');management.id='management-page';management.hidden=true;
management.innerHTML='<h1>管理</h1>';
document.getElementById('app').appendChild(management);
function mountManagement(id,title,body,admin=false,open=false){
 const d=document.createElement('details');d.id='manage-'+id;d.className='management-section'+(admin?' adm':'');d.open=open;
 const summary=document.createElement('summary');summary.id={team:'teambtn',usage:'usagebtn',connection:'mybtn',settings:'setbtn',engine:'project-engine'}[id]||'manage-code-title';summary.textContent=title;
 d.appendChild(summary);const content=document.getElementById(body);d.appendChild(content);management.appendChild(d);
 // Original headings and close buttons are redundant with the native disclosure.
 content.querySelector(':scope>.dh')?.setAttribute('hidden','');
 content.classList.add('inline-tool');return d;
}
mountManagement('code','共享代码','pane-code',false,true);
mountManagement('engine','协进引擎','manage-engine-body');
mountManagement('team','团队与账号','teamDialog');
mountManagement('usage','用量与费用','usageDialog');
mountManagement('connection','本地接入','mydrawer');
mountManagement('settings','设置','drawer',true);
const activity=document.createElement('details');activity.className='work-activity panel';activity.innerHTML='<summary>执行动态</summary>';
activity.appendChild(document.getElementById('pane-logs'));activity.appendChild(document.querySelector('#hub-main>.side'));document.getElementById('hub-main').appendChild(activity);
function hubView(view){
 const area=view==='manage'?'manage':'work';document.getElementById('app').dataset.area=area;
 document.getElementById('hub-main').hidden=area!=='work';management.hidden=area!=='manage';
 document.querySelectorAll('.surface-nav [data-hub-view]').forEach(b=>{const on=b.dataset.hubView===area;b.classList.toggle('selected',on);if(on)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
 if(area==='work'&&typeof showProjectAgents==='function'&&ME)showProjectAgents();
 if(area==='manage'&&ME)loadTree();window.scrollTo({top:0,behavior:'instant'});
}
function hubManage(id,open=true){
 if(open){hubView('manage');const d=document.getElementById('manage-'+id);if(d){d.open=true;d.scrollIntoView({block:'start'});}}
 else{const d=document.getElementById('manage-'+id);if(d)d.open=false;}
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-hub-view]');if(b){e.preventDefault();hubView(b.dataset.hubView);}});
// Summary click uses native toggling, then loads only the section being opened.
management.addEventListener('toggle',e=>{if(!e.target.open)return;const id=e.target.id;if(id==='manage-engine')showForge();if(id==='manage-team')openTeams();if(id==='manage-connection')loadMine();if(id==='manage-settings')loadSettings();if(id==='manage-code')loadTree();},true);
hubView('work');
''')
# Insert host before engine controller runs; remaining tools move after controllers bind.
edit('hub/web/index.html',lambda s:s) if False else None
p=R/'hub/web/index.html';s=p.read_text(encoding='utf-8');s=s.replace('<div id="veil"></div>','<div id="manage-engine-body"></div>\n<div id="veil"></div>');p.write_text(s,encoding='utf-8')
edit('hub/web/admin.js',lambda s:re.sub(r'function openDrawer\(on\) \{.*?\n\}',"function openDrawer(on) { hubManage('settings',on); if(on)loadSettings(); }",re.sub(r'function openMine\(on\) \{.*?\n\}',"function openMine(on) { hubManage('connection',on); if(on)loadMine(); }",s,flags=re.S),flags=re.S))
edit('hub/web/billing.js',lambda s:s[:s.index("$('usagebtn').onclick")]+'''document.getElementById('usageclose').onclick=()=>hubManage('usage',false);
'''+s[s.index("$('billreconcile').onclick"):])
# Binding old navigation IDs must remain available before they are replaced by summaries.
p=R/'hub/web/index.html';s=p.read_text(encoding='utf-8');s=s.replace('<div id="manage-engine-body"></div>','<div hidden id="legacy-controls"><button id="setbtn"></button><button id="mybtn"></button><button id="teambtn"></button><button id="usagebtn"></button><button id="project-engine"></button><button id="project-agents"></button></div><div id="manage-engine-body"></div>');p.write_text(s,encoding='utf-8')
p=R/'hub/web/workspace.js';s=p.read_text(encoding='utf-8').replace("const management=document.createElement", "document.getElementById('legacy-controls').remove();\nconst management=document.createElement");p.write_text(s,encoding='utf-8')
edit('hub/web/accounts.js',lambda s:s.replace("if (!$('teamDialog').open) $('teamDialog').showModal();","if(typeof hubManage==='function'){ $('app').hidden=false; $('login').hidden=true; hubManage('team'); }").replace("$('teamDialog').close()","hubManage('team',false)"))
edit('hub/web/app.js',lambda s:s.replace("$('usageDialog').close(); ",''))
edit('hub/web/chat.js',lambda s:s.replace("if (CH.tab === 'logs')", "if (document.querySelector('.work-activity[open]'))").replace("if (CH.tab === 'code')", "if ($('app').dataset.area === 'manage' && $('manage-code')?.open)"))
edit('hub/web/projects.js',lambda s:s.replace("$('project-agents').disabled=false;$('project-agents').onclick=()=>hubMenu(false);","if($('app').dataset.area==='work')showProjectAgents();").replace("dataset.area==='agents'","dataset.area==='work'").replace("forgeButton.onclick=()=>{hubMenu(false);showForge();};", "forgeButton.onclick=null;"))
def engine(s):
 s=s.replace("document.createElement('dialog');forgeDialog.className='usage-dialog forge-dialog';document.body.appendChild(forgeDialog)","document.getElementById('manage-engine-body');forgeDialog.className='forge-inline'")
 s=s.replace("if(!forgeDialog.open){forgeDialog.innerHTML='<p>正在加载引擎…</p>';forgeDialog.showModal();}","if(!forgeDialog.innerHTML)forgeDialog.innerHTML='<p>正在加载引擎…</p>';")
 s=s.replace("forgeDialog.querySelector('[data-forge-close]').onclick=()=>forgeDialog.close();","forgeDialog.querySelector('.dh')?.remove();")
 return s
edit('hub/web/engine.js',engine)
def shared(s):
 start=s.index(' const tabs=document.createElement',s.index('function installEngineViews'))
 return s[:start]+''' const filters=document.createElement('label');filters.className='engine-filters';filters.innerHTML='<span>策略状态</span><select aria-label="策略状态">'+[['all','全部'],['active','可供检索'],['candidate','待验证'],['quarantined','已隔离']].map(([id,label])=>`<option value="${id}">${label}</option>`).join('')+'</select>';grid.before(filters);
 const display=enginePresentation.get(key)||{filter:'all'};const select=filters.querySelector('select');select.value=display.filter;
 const blank=document.createElement('p');blank.className='quiet sub';blank.textContent='此状态下暂无策略。';grid.after(blank);
 function update(){let visible=0;[...grid.children].forEach((card,i)=>{card.hidden=!!assets[i]&&select.value!=='all'&&assets[i].state!==select.value;if(!card.hidden)visible++;});blank.hidden=visible>0;enginePresentation.set(key,{filter:select.value});}
 select.onchange=update;update();
 // Each strategy already contains its execution evidence; keep history in place.
 if(history){history.hidden=false;history.id='engine-history';const d=history.matches('details')?history:history.querySelector('details');if(d)d.dataset.disclosure='engine-history';}
}
'''
edit('shared/engine_views.js',shared)

def localhtml(s):
 logo=re.search(r'<a class="brand".*?</a>',s,re.S).group().replace('href="#overview"','href="#" data-action="navigate" data-view="team"')
 start=s.index('<aside class="sidebar"');end=s.index('<div class="workspace">',start)
 s=s[:start]+s[end:]
 s=re.sub(r'<button class="menu-toggle" id="menu-toggle".*?</button>',logo+'<nav id="nav" class="surface-nav" aria-label="主导航"></nav><select id="workspace-scope" aria-label="工作区"><option value="team">团队</option><option value="personal">个人</option></select>',s)
 s=s.replace('<button class="button subtle small" id="usage">用量 <span>↗</span></button>','')
 s=s.replace('<footer>','<footer><span id="version"></span>').replace('</footer>','<button class="text-button" id="usage">用量</button><button class="text-button" id="quit">退出工作台</button></footer>')
 return s
edit('client/studio/index.html',localhtml)
def localapp(s):
 start=s.index('const setMenu=');end=s.index('const $=',start);s=s[:start]+"const setMenu=()=>{};\n"+s[end:]
 s=s.replace("const labels={team:","const labels={manage:'管理',team:")
 start=s.index("const local=workspace===");end=s.index("$('#main').dataset.context=context;",start)
 s=s[:start]+'''$('#nav').innerHTML=['team','manage'].map(id=>`<button data-action="navigate" data-view="${id}" class="${view===id?'selected':''}" ${view===id?'aria-current="page"':''}>${id==='team'?'工作台':'管理'}</button>`).join('');
 $('#workspace-scope').value=workspace;$('#breadcrumb').textContent=workspace==='team'?'团队工作区':'个人工作区';
 $('#main').innerHTML=view==='manage'?managementView():workspace==='personal'?personalWork():teamView();
 if(view==='manage'&&manageOpen.has('forge')){const remote=forgeSource==='team'&&workspace==='team',d=remote?forgeState?.team:forgeState?.local;if(d)installEngineViews($('#manage-forge'),d,{remote,key:workspace+':'+(forgePersonal||state.settings.project_id)+':'+forgeSource});}
 '''+s[end:]
 start=s.index('async function navigate(');end=s.index('async function loadExchange',start)
 s=s[:start]+'''const manageOpen=new Set(['code']);
 function managementView(){const section=(id,title,body)=>`<details class="management-section" id="manage-${id}" data-management="${id}" data-disclosure="manage-${id}" ${manageOpen.has(id)?'open':''}><summary>${title}</summary><div class="management-body">${manageOpen.has(id)?body():''}</div></details>`;
 return head('','管理','')+(workspace==='team'&&teamData?teamProjectBar():'')+section('code','共享代码',()=>teamData?teamCode():'<p>连接团队后查看共享代码。</p>')+section('forge','协进引擎',forgeView)+(workspace==='team'?section('team','团队管理',()=>'<div id="inline-team">正在读取团队资料…</div>'):'')+section('memory','经验与技能',memoryView)+section('design','设计工具',designView)+section('settings','设置',settings)+section('usage','用量与费用',()=>'<div id="team-usage">正在读取用量…</div>');}
 function personalWork(){return projects()+`<details class="management-section" data-disclosure="personal-runtime"><summary>本机执行状态与日志</summary>${overview()}</details>`;}
 async function openManagement(id){manageOpen.add(id);render();if(id==='forge')await loadForge();if(id==='team')await manageTeam();if(id==='memory'){memories=(await api('memory')).items;await loadExchange();render();}if(id==='design'){design=await api('design');render();}if(id==='usage')await showUsage();}
 document.addEventListener('toggle',e=>{const id=e.target.dataset?.management;if(!id)return;if(e.target.open){if(!manageOpen.has(id))openManagement(id).catch(e=>notify(e.message,true));}else manageOpen.delete(id);},true);
 document.getElementById('workspace-scope').onchange=e=>teamAction('workspace',{dataset:{workspace:e.target.value}});
 async function navigate(id){const section={forge:'forge',memory:'memory',design:'design',settings:'settings',code:'code'}[id];view=(id==='manage'||section)?'manage':'team';render();if(view==='team'){if(workspace==='team'){await loadTeam();await loadExchange();}}else{await loadTeam();if(section)await openManagement(section);else for(const open of [...manageOpen])if(open!=='code')await openManagement(open);} }
 '''+s[end:]
 s=s.replace("if(view==='exchange'||view==='memory')render();","if(view==='team')render();")
 s=s.replace("if(view==='memory')memories=", "if(manageOpen.has('memory'))memories=")
 s=s.replace("view==='overview'||view==='projects'", "view==='team'&&workspace==='personal'")
 s=s.replace("refresh(true).then(()=>loadTeam())","refresh(true).then(async()=>{await loadTeam();await loadExchange();})")
 s=s.replace("view==='exchange'&&!document.hidden", "view==='team'&&workspace==='team'&&!document.hidden")
 # Render only outside active forms, preserving settings and the chat composer caret.
 s=s.replace("if(view==='team')render();","if(view==='team'&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName)&&!$('#dialog').open)render();")
 return s
edit('client/studio/app.js',localapp)
def team(s):
 start=s.index('const body=teamTab');end=s.index('\nreturn head(',start)
 s=s[:start]+'''const agent=state.agents.findLast(a=>a.scope==='team');
 const control=`<div class="local-agent-control"><h2>Agent 协同</h2>${agent?.alive?button('stop',agent.stopping?'正在停止…':'停止本机 Agent',false,`data-id="${esc(agent.id)}" ${agent.stopping?'disabled':''}`):button('start-team','启动本机 Agent',true)}</div>`;
 const coordination=control+coordinationOverview(exchange?.nodes||[],exchange?.messages||[],{members:o.members,manage:teamData.team_projects?.can_manage,me:exchange?.me,active:teamData.project_state?.state==='active',offline:teamData.offline});
 const taskContent=taskDisplay==='board'?tasks.slice(0,tasks.indexOf('<div class="scroll-region"'))+'</section>'+teamBoard():tasks;
 const body=`<div class="task-status-line"><span>总体进度 ${o.percent}%</span><span>${o.started?'剩余 '+clock:'尚未计时'}</span><span>${o.tasks.filter(t=>t.status==='blocked').length} 项受阻</span></div><div class="work-primary">${taskContent}${teamChat()}</div><section class="work-coordination">${coordination}</section><details class="task-timeline" data-disclosure="task-timeline"><summary>执行时间轴与动态</summary>${teamTimeline()}${teamActivity()}<section class="panel"><div class="panel-body">${runtime.slice(-8).map(agentBlock).join('')}</div><div class="logs scroll-region" id="logs">${logs()}</div></section></details>`;
 '''+s[end:]
 s=s.replace("head('',esc(o.project),'')", "head('','工作台','')")
 s=s.replace("['team','chat','code','activity'].includes(view)","['team','manage'].includes(view)")
 # Management forms must not be replaced by the background poll.
 s=s.replace("if(['team','manage'].includes(view)&&!$('#dialog').open", "if(view==='team'&&!$('#dialog').open")
 s=s.replace("view==='exchange'", "view==='team'")
 s=s.replace("if(name==='team-manage')return manageTeam();", "if(name==='team-manage')return navigate('settings').then(()=>openManagement('team'));")
 s=s.replace("async function showUsage(){if(!state)return;", "async function showUsage(){if(!state)return;if(view!=='manage'||!manageOpen.has('usage')){view='manage';manageOpen.add('usage');render();}")
 s=s.replace("modal('用量',`", "document.getElementById('team-usage').innerHTML=`")
 s=s.replace('<div id="team-usage"><p>正在读取团队用量…</p></div>`);try', '<div id="team-billing"><p>正在读取团队用量…</p></div>`;try')
 s=s.replace("const el=$('#team-usage')","const el=$('#team-billing')")
 # Inline management; specific edits / confirmations remain small dialogs.
 s=s.replace("modal('团队管理',`", "document.getElementById('inline-team').innerHTML=`")
 s=s.replace('<p id="manage-result" class="meta"></p>`);', '<p id="manage-result" class="meta"></p>`;')
 return s
edit('client/studio/team.js',team)
print('Two-surface source migration complete')
