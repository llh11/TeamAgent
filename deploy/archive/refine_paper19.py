"""One-time migration to the continuous paper workspace; keeps existing controllers."""
from pathlib import Path
import shutil
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'deploy/backups/20261029/paper19/source-before'
names=['hub/web/index.html','hub/web/workspace.js','hub/web/projects.js','hub/web/chat.js','client/studio/index.html','client/studio/app.js','client/studio/team.js','client/studio/forge.js','shared/two_surface.css']
for name in names:
    p=OUT/name;p.parent.mkdir(parents=True,exist_ok=True)
    if not p.exists():shutil.copy2(ROOT/name,p)
def edit(name,old,new):
    p=ROOT/name;s=p.read_text(encoding='utf-8');assert old in s,(name,old[:100]);p.write_text(s.replace(old,new),encoding='utf-8')

edit('hub/web/index.html','<nav class="surface-nav" aria-label="主导航"><button class="selected" data-hub-view="work" aria-current="page">工作台</button><button data-hub-view="manage">管理</button></nav>','')
edit('hub/web/index.html','<span>SPRINT</span>','')
edit('hub/web/projects.js',"if(signature===projectSig)return;projectSig=signature;","loadPaperTools();if(signature===projectSig)return;projectSig=signature;")
edit('hub/web/chat.js',"if ($('app').dataset.area === 'manage' && $('manage-code')?.open) await loadTree();","if (!$('app').hidden) await loadTree();")
edit('client/studio/index.html','<nav id="nav" class="surface-nav" aria-label="主导航"></nav>','')
edit('client/studio/index.html','<div id="breadcrumb">工作空间 <span>/</span> 工作台</div>','')
edit('client/studio/app.js',"const sameManagement=view==='manage'&&$('#main').dataset.context===workspace+':'+view+':'+(state.settings.project_id||'default');const retained=sameManagement?['inline-team','team-usage','settings-form'].map(id=>document.getElementById(id)).filter(Boolean):[];","const sameManagement=$('#main').dataset.context===workspace+':'+(state.settings.project_id||'default');const retained=sameManagement?['inline-team','team-usage','settings-form',...(!arguments[0]?['manage-forge']:[])].map(id=>document.getElementById(id)).filter(Boolean):[];")
edit('client/studio/app.js',"const context=workspace+':'+view+':'+(state.settings.project_id||'default');","const context=workspace+':'+(state.settings.project_id||'default');")
p=ROOT/'client/studio/app.js';s=p.read_text(encoding='utf-8');a=s.index("$('#nav').innerHTML=");b=s.index(" if(view==='manage'&&manageOpen.has('forge'))",a)
s=s[:a]+"$('#workspace-scope').value=workspace;\n $('#main').innerHTML=(workspace==='personal'?personalWork():teamView())+managementView();\n"+s[b:]
s=s.replace("if(view==='manage'&&manageOpen.has('forge'))","if(manageOpen.has('forge')&&!retained.some(n=>n.id==='manage-forge'))")
a=s.index("const manageOpen=");b=s.index(" async function loadExchange()",a)
s=s[:a]+'''const manageOpen=new Set(['code','forge']);
 function managementView(){const section=(id,title,body,always=false)=>always?`<section class="paper-section management-section" id="manage-${id}"><div class="paper-section-heading"><h2>${title}</h2></div><div class="management-body">${body()}</div></section>`:`<details class="management-section" id="manage-${id}" data-management="${id}" data-disclosure="manage-${id}" ${manageOpen.has(id)?'open':''}><summary>${title}</summary><div class="management-body">${manageOpen.has(id)?body():''}</div></details>`;
 return `<div class="paper-tools">`+section('code','共享代码',()=>workspace==='team'&&teamData?teamCode():'<p class="quiet">团队共享代码在连接团队后显示；个人项目文件保存在所选目录。</p>',true)+section('forge','协进引擎',forgeView,true)+section('memory','经验与技能',memoryView)+(workspace==='team'?section('team','团队与账号',()=>'<div id="inline-team">正在读取团队资料…</div>'):'')+section('design','设计工具',designView)+section('usage','用量与费用',()=>'<div id="team-usage">正在读取用量…</div>')+section('settings','本地设置',settings)+`</div>`;}
 function personalWork(){return projects()+`<details class="management-section" data-disclosure="personal-runtime"><summary>本机执行状态与日志</summary>${overview()}</details>`;}
 async function openManagement(id,scroll=true){manageOpen.add(id);render();const target=document.getElementById('manage-'+id);if(scroll)target?.scrollIntoView({block:'start'});if(id==='forge')await loadForge();if(id==='team')await manageTeam();if(id==='memory'){memories=(await api('memory')).items;await loadExchange();render();}if(id==='design'){design=await api('design');render();}if(id==='usage')await showUsage();}
 document.addEventListener('toggle',e=>{const id=e.target.dataset?.management;if(!id)return;if(e.target.open){if(!manageOpen.has(id))openManagement(id,false).catch(e=>notify(e.message,true));}else manageOpen.delete(id);},true);
 document.getElementById('workspace-scope').onchange=e=>teamAction('workspace',{dataset:{workspace:e.target.value}});
 async function navigate(id){view='team';render();if(['forge','memory','design','settings','code','team','usage'].includes(id)&&id!=='team')return openManagement(id);if(id==='manage')return openManagement('team');if(workspace==='team'){await loadTeam();await loadExchange();}window.scrollTo({top:0,behavior:'instant'});}
''' +s[b:]
s=s.replace("refresh(true).then(async()=>{await loadTeam();await loadExchange();});","refresh(true).then(async()=>{await loadTeam();await loadExchange();await loadForge();});")
p.write_text(s,encoding='utf-8')
edit('client/studio/forge.js',"forgeState=result;render();","forgeState=result;render(true);")
edit('client/studio/team.js',"if(view!=='manage'||!manageOpen.has('usage')){view='manage';manageOpen.add('usage');render();}","if(!manageOpen.has('usage')){manageOpen.add('usage');render();}")
edit('client/studio/team.js',"return head('','工作台','')+`<div class=", "return `<div class=")
edit('client/studio/team.js',"<span class=\"quiet\">${teamData.me.owner?'团队所有者':teamData.me.role==='admin'?'管理员':'成员'}</span>","")
edit('client/studio/team.js',"${esc(teamData.me.name)} · ${teamData.me.role==='admin'?'管理员':'成员'}","${esc(teamData.me.name)} · ${teamData.me.owner?'团队所有者':teamData.me.role==='admin'?'管理员':'成员'}")
edit('client/studio/team.js',"在项目操作的团队管理中规划任务。","由所有者在任务栏规划项目，在线 Agent 将自动接手。")
edit('client/studio/team.js',"${teamData.me.role==='admin'?button('team-recover','立即调度',false,teamData.offline?'disabled':''):''}","${teamData.me.role==='admin'?button('team-plan','云端 AI 规划',true,teamData.offline?'disabled':'')+`<details class=\"compact-menu\" data-disclosure=\"task-actions\"><summary>更多操作</summary><div class=\"menu-items\">${button('team-recover','立即调度',false,teamData.offline?'disabled':'')}</div></details>`:''}")
edit('client/studio/team.js',"case'team-recover':", "case'team-plan':{const j=await api('team/plan',{});notify('规划已提交，任务会自动同步 · 作业 #'+j.job_id);return;}case'team-recover':")
edit('client/studio/app.js',"'team-recover','team-file'","'team-recover','team-plan','team-file'")
edit('client/studio/team.js','<button class="button primary" id="team-plan-local">云端 AI 规划</button>','')
edit('client/studio/team.js',"await loadTeam();if(view==='team')await loadExchange();return;", "await loadTeam();if(view==='team')await loadExchange();await loadForge();return;")
edit('client/studio/team.js',"<div class=\"task-status-line\"><span>总体进度 ${o.percent}%</span><span>${o.started?'剩余 '+clock:'尚未计时'}</span><span>${o.tasks.filter(t=>t.status==='blocked').length} 项受阻</span></div>","<section class=\"paper-status\"><div class=\"paper-clock\"><span>项目剩余时间</span><strong>${o.started?clock:'尚未计时'}</strong><small>${o.deadline_ts?'截止 '+timeText(o.deadline_ts):'项目计时由团队统一设置'}</small></div><div class=\"paper-progress\"><span>总进度</span><strong>${o.percent}%</strong>${progress(o.percent)}</div><div><span>待验收</span><strong>${o.tasks.filter(t=>t.status==='review').length}<small> 项</small></strong><small>${o.tasks.filter(t=>t.status==='blocked').length} 项受阻</small></div></section>")
