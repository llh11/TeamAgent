"""One-time source refinement. Keep the existing UI language and API contracts."""
from pathlib import Path
import shutil
ROOT=Path(__file__).resolve().parents[1]
BACK=ROOT/'deploy/backups/20261028/singlepage19/source'
def edit(name,fn):
 p=ROOT/name;b=BACK/name;b.parent.mkdir(parents=True,exist_ok=True)
 if not b.exists():shutil.copy2(p,b)
 text=p.read_text(encoding='utf-8');p.write_text(fn(text),encoding='utf-8')
def replace(text,old,new):
 assert old in text,old[:100]
 return text.replace(old,new)

def index(s):
 s=replace(s,'<div id="app" hidden>','<div id="app" data-area="tasks" hidden>')
 s=s.replace('data-hub-view="overview"','data-hub-view="tasks"',1)
 s=s.replace('  <button class="selected" data-hub-view="overview" aria-current="page"><span data-icon="home"></span>项目概览</button>\n','')
 s=replace(s,'<button data-hub-view="tasks">','<button class="selected" data-hub-view="tasks" aria-current="page">')
 s=replace(s,'<button id="project-agents" disabled>','<button id="project-agents" data-hub-view="agents" disabled>')
 s=s.replace('<h1 id="workspace-title">项目概览</h1>','<h1 id="workspace-title">任务与进度</h1>')
 s=replace(s,'  <section class="hero">','  <section id="coordination-page" aria-label="Agent 协同"></section>\n  <section class="hero">')
 s=replace(s,'<label class="lb">低额度自动降级 JSON</label><input id="s_dg">','<fieldset class="downgrade-fields"><legend>低额度自动降级</legend><label class="lb" for="s_dg_limit">剩余额度低于（元）</label><input id="s_dg_limit" type="number" min="0" step="any"><label class="lb" for="s_dg_model">降级模型</label><input id="s_dg_model" list="downgrade-models" placeholder="留空则不自动降级"><datalist id="downgrade-models"></datalist><p class="sub">低于此额度时自动切换模型；不会更改已有任务或价格。</p></fieldset>')
 s=s.replace('<script src="/s/app.js">','<script src="/s/highlight.min.js"></script>\n<script src="/s/app.js">')
 return s
edit('hub/web/index.html',index)
def workspace(s):
 start=s.index(' const titles=');end=s.index(';if(!titles[view])',start)
 s=s[:start]+" const titles={tasks:['任务与进度'],conversation:['团队对话'],code:['共享代码'],agents:['Agent 协同']}"+s[end:]
 s=replace(s,' hubMenu(false);window.scrollTo',' if(view===\'agents\')showProjectAgents();\n hubMenu(false);window.scrollTo')
 return s
edit('hub/web/workspace.js',workspace)
def projects(s):
 s=s.replace("$('project-agents').onclick=()=>{hubMenu(false);showProjectAgents();};","$('project-agents').onclick=()=>hubMenu(false);")
 start=s.index('async function showProjectAgents()');end=s.index('setInterval(',start)
 s=s[:start]+'''let coordinationRequest=0;
async function showProjectAgents(){
 const request=++coordinationRequest,root=$('coordination-page');
 if(!root.innerHTML)root.textContent='正在读取协作状态…';
 try{
 const [roster,mail,devices]=await Promise.all([api('/api/overview'),api('/api/agents/messages?audit=1'),api('/api/agents')]);
 if(request!==coordinationRequest)return;
 if(!roster.ok||!mail.ok||!devices.ok)throw Error('暂时无法读取协作状态，请稍后刷新。');
 const scroll=root.querySelector('.coord-mail')?.scrollTop||0,focus=root.contains(document.activeElement)?document.activeElement?.dataset.coordControl:null;
 root.innerHTML=coordinationOverview(devices.nodes||[],mail.messages||[],{members:roster.overview.members,manage:projectData?.can_manage,me:ME.id,active:roster.project_state?.state==='active'});
 root.querySelector('.coord-mail').scrollTop=scroll;
 if(focus)root.querySelector(`[data-coord-control="${focus}"]`)?.focus({preventScroll:true});
 root.querySelectorAll('[data-coord-control]').forEach(b=>b.onclick=async()=>{
  b.disabled=true;try{const j=await api('/api/agents/control',{member_id:Number(b.dataset.coordControl),paused:b.dataset.paused==='true'});if(!j.ok)throw Error(j.error);await showProjectAgents();}catch(e){toast(e.message,'bad');b.disabled=false;}
 });
 }catch(e){if(request===coordinationRequest){root.textContent=e.message;}}
}
setInterval(()=>{if(TOKEN&&ME&&$('app').dataset.area==='agents'&&!document.hidden)showProjectAgents();},7000);
'''+s[end:]
 return s
edit('hub/web/projects.js',projects)
def admin(s):
 s=replace(s,"loadPricingEditor(c.prices); $('s_dg').value = JSON.stringify(c.downgrade);","loadPricingEditor(c.prices); downgradeConfig={...(c.downgrade||{})}; $('s_dg_limit').value=downgradeConfig.below_cny??0; $('s_dg_model').value=downgradeConfig.model||''; $('downgrade-models').innerHTML=(u.models||[]).map(m=>`<option value=\"${esc(m)}\"></option>`).join('');")
 start=s.index('function parseJ(');end=s.index("$('s_save')",start)
 s=s[:start]+'''let downgradeConfig={};
function readDowngrade(){
 const value=$('s_dg_limit').value,limit=Number(value);
 if(value.trim()===''||!Number.isFinite(limit)||limit<0)throw Error('请输入不小于 0 的额度阈值');
 return {...downgradeConfig,below_cny:limit,model:$('s_dg_model').value.trim()};
}

'''+s[end:]
 return replace(s,"downgrade: parseJ('s_dg')","downgrade: readDowngrade()")
edit('hub/web/admin.js',admin)
def chat(s):
 s=replace(s,"  if (!r.ok) { if (!quiet) toast(r.error || '读取失败', 'bad'); return; }","  if (CH.sel!==path) return;\n  if (!r.ok) { if (!quiet) toast(r.error || '读取失败', 'bad'); return; }")
 old="  $('vbody').textContent = binary ?"
 s=replace(s,old,"  const content = binary ?")
 return replace(s,"  if (quiet) $('vbody').scrollTop", "  $('vbody').innerHTML=renderSource(binary?'':path,content);\n  if (quiet) $('vbody').scrollTop")
edit('hub/web/chat.js',chat)
def team(s):
 s=s.replace("teamTab='overview'","teamTab='tasks'")
 s=s.replace("const teamTabs={overview:'项目概览',tasks:'任务清单',board:'状态看板',chat:'团队对话',logs:'本地动态',code:'团队代码'};","const teamTabs={tasks:'任务与进度',chat:'团队对话',code:'共享代码'};\nlet taskDisplay='list',activityDisplay='team';")
 s=s.replace("${esc(codeText||'从左侧选择文件查看内容。')}","${renderSource(codePath,codeText||'从左侧选择文件查看内容。')}")
 start=s.index('const roster=');end=s.index('const tasks=',start);s=s[:start]+s[end:]
 s=s.replace('<h2>任务清单 <span>${o.tasks.length} 项</span></h2>','<h2>任务 <span>${o.tasks.filter(t=>t.status===\'done\').length} / ${o.tasks.length} 已完成</span></h2><select id="task-display" aria-label="任务显示方式"><option value="list" ${taskDisplay===\'list\'?\'selected\':\'\'}>清单</option><option value="board" ${taskDisplay===\'board\'?\'selected\':\'\'}>看板</option></select>')
 start=s.index("const body=teamTab==='overview'?");end=s.index("\nreturn head(",start)
 s=s[:start]+'''const runtime=state.agents.filter(a=>a.scope==='team');
const body=teamTab==='tasks'?`<div class="task-status-line"><span>总体进度 ${o.percent}%</span><span>${o.started?'剩余 '+clock:'尚未计时'}</span><span>${o.tasks.filter(t=>t.status==='blocked').length} 项受阻</span></div>${taskDisplay==='board'?tasks.slice(0,tasks.indexOf('<div class="scroll-region"'))+'</section>'+teamBoard():tasks}<details class="task-timeline" data-disclosure="task-timeline"><summary>查看执行时间轴</summary>${teamTimeline()}</details>`:teamTab==='chat'?teamChat():teamTab==='code'?teamCode():`<div class="activity-switch"><select id="activity-display" aria-label="动态来源"><option value="team" ${activityDisplay==='team'?'selected':''}>团队动态</option><option value="local" ${activityDisplay==='local'?'selected':''}>本机执行</option></select></div>${activityDisplay==='team'?teamActivity():`<section class="panel"><div class="panel-body">${runtime.length?runtime.slice(-8).map(agentBlock).join(''):empty('pulse','本机 Agent 未运行','启动团队 Agent 后显示本机执行状态。')}</div><div class="logs scroll-region" id="logs">${logs()}</div></section>`}`;
'''+s[end:]
 s=s.replace("if(name==='team-control'){await api('team/control',{member_id:Number(el.dataset.id),paused:el.dataset.paused==='true'});return loadTeam();}","if(name==='team-control'){await api('team/control',{member_id:Number(el.dataset.id),paused:el.dataset.paused==='true'});await loadTeam();if(view==='exchange')await loadExchange();return;}")
 s=s.replace('<pre class="rate-details">${esc(JSON.stringify(b.prices,null,2))}</pre>','${readableFields(b.prices)}')
 s+='''\ndocument.addEventListener('change',e=>{if(e.target.id==='task-display'){taskDisplay=e.target.value;render();}if(e.target.id==='activity-display'){activityDisplay=e.target.value;render();}});
'''
 return s
edit('client/studio/team.js',team)
def local(s):
 s=s.replace("team:'团队概览',overview:'Agent 运行'","team:'任务与进度',chat:'团队对话',code:'共享代码',activity:'执行动态',overview:'Agent 运行'")
 start=s.index('function exchangeView()');end=s.index('\nfunction ',start+10)
 s=s[:start]+'''function exchangeView(){return head('','Agent 协同','',button('refresh-exchange','刷新'))+(!exchange?`<section class="panel">${empty('exchange','连接团队互通','在设置中连接团队后查看协作状态。')}</section>`:coordinationOverview(exchange.nodes||[],exchange.messages||[],{members:teamData?.overview?.members||exchange.members,manage:teamData?.team_projects?.can_manage,me:exchange.me,active:teamData?.project_state?.state==='active',offline:teamData?.offline}));}
'''+s[end:]
 s=s.replace("workspace==='team'?['team','overview','exchange']","workspace==='team'?['team','chat','code','exchange','activity']")
 s=s.replace('({team:teamView,overview,projects,exchange:exchangeView,','({team:teamView,chat:teamView,code:teamView,activity:teamView,overview,projects,exchange:exchangeView,')
 s=s.replace("view=id;if(id==='forge')", "view=id;if(['team','chat','code','activity'].includes(id))teamTab={team:'tasks',chat:'chat',code:'code',activity:'activity'}[id];if(id==='forge')")
 s=s.replace("if(id==='team')await loadTeam();","if(['team','chat','code','activity','exchange'].includes(id))await loadTeam();")
 s=s.replace("exchange=await api('exchange');","if(workspace==='team'&&!teamData)await loadTeam();exchange=await api('exchange');")
 # One navigation system, without a repeated row of tabs.
 s=s.replace("$('#main').dataset.context=context;","$('#main .team-tabs')?.remove();\n$('#main').dataset.context=context;")
 s+='''\ndocument.addEventListener('click',async e=>{const b=e.target.closest('[data-coord-control]');if(!b)return;b.disabled=true;try{await api('team/control',{member_id:Number(b.dataset.coordControl),paused:b.dataset.paused==='true'});await loadTeam();await loadExchange();}catch(err){notify(err.message,true);b.disabled=false;}});
setInterval(()=>{if(view==='exchange'&&!document.hidden&&!$('#dialog').open)loadExchange();},7000);
'''
 return s
edit('client/studio/app.js',local)
# Preserve local polling and code rendering in all dedicated team pages.
edit('client/studio/team.js',lambda s:s.replace("view==='team'","['team','chat','code','activity'].includes(view)"))
for name in ('hub/web/engine.js','client/studio/forge.js'):
 edit(name,lambda s:s.replace('<pre>${esc(e.body)}</pre>','${readableFields(e.body)}'))
edit('deploy/build_studio_ui.py',lambda s:s.replace("    (ROOT/'client/forge_engine.py')", "    (ROOT/'hub/web/highlight.min.js').write_bytes((ROOT/'shared/vendor/highlight.min.js').read_bytes())\n    (ROOT/'client/forge_engine.py')").replace("files['app.js']=(ROOT/'shared/engine_views.js').read_bytes()","files['app.js']=(ROOT/'shared/vendor/highlight.min.js').read_bytes()+b'\\n'+(ROOT/'shared/engine_views.js').read_bytes()"))
print('Applied single-page UI refinement')
