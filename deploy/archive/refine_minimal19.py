"""One-time, assertion-checked refinement of the existing 1.9 presentation."""
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[1]
BACKUP=ROOT/'deploy/backups/20261028/minimal19/source-before'
FILES=['hub/web/index.html','hub/web/workspace.js','hub/web/workspace.css','hub/web/projects.js','shared/engine_views.js','hub/web/engine-views.js','hub/web/engine.js','client/studio/index.html','client/studio/app.js','client/studio/team.js','client/studio/forge.js','client/studio/redesign.css']

def edit(name,old,new):
    p=ROOT/name;s=p.read_text(encoding='utf-8');assert s.count(old)==1,(name,old[:100],s.count(old));p.write_text(s.replace(old,new),encoding='utf-8')

def main():
    assert not BACKUP.exists(),'Already applied; edit sources directly for follow-up fixes'
    for name in FILES:
        dest=BACKUP/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,dest)
    edit('hub/web/index.html','data-forward="project-agents"','id="project-agents" disabled')
    edit('hub/web/index.html','<small>协作与进化工作台</small>','')
    edit('hub/web/index.html','<div class="workspace-heading"><div><div class="eyebrow">TEAM WORKSPACE</div><h1 id="workspace-title">项目概览</h1><p id="workspace-subtitle">从任务执行到经验沉淀，让团队的下一步更清晰。</p></div><div class="workspace-badge"><span class="signal-dot"></span> 项目独立 · 双端协同</div></div>','<div class="workspace-heading"><h1 id="workspace-title">项目概览</h1></div>')
    edit('hub/web/index.html','<button class="btn ghost" id="dl">下载代码</button><button class="btn" id="deploy">部署上线 <span aria-hidden="true">↗</span></button>','<details class="compact-menu"><summary>项目操作</summary><div class="menu-items"><button class="btn ghost" id="dl">下载代码</button><button class="btn ghost" id="deploy">部署上线</button></div></details>')
    edit('hub/web/index.html','<div class="dlrow adm">','<details class="deadline-settings adm"><summary>调整截止时间</summary><div class="dlrow">')
    edit('hub/web/index.html','id="dlclr">取消截止</button></div>','id="dlclr">取消截止</button></div></details>')
    edit('hub/web/index.html','<button class="btn ghost adm" id="monbtn">规划监看</button><button class="btn adm" id="plan">云端AI规划</button><button class="btn ghost adm" id="replan">按进度重排</button><button class="btn ghost adm" id="recoverNow">立即调度</button><button class="btn ghost adm" id="clockbtn">开始计时</button>','<button class="btn adm" id="plan">云端AI规划</button><details class="compact-menu adm"><summary>更多操作</summary><div class="menu-items"><button class="btn ghost" id="monbtn">规划监看</button><button class="btn ghost" id="replan">按进度重排</button><button class="btn ghost" id="recoverNow">立即调度</button><button class="btn ghost" id="clockbtn">开始计时</button></div></details>')
    edit('hub/web/workspace.js',"document.getElementById('workspace-subtitle').textContent=titles[view][1];",'')
    edit('hub/web/projects.js',"projectBar.contains(document.activeElement)&&document.activeElement?.tagName==='SELECT'","projectBar.contains(document.activeElement)&&document.activeElement?.tagName==='SELECT'") if False else None
    edit('hub/web/projects.js',"if(!TOKEN||!ME||projectDialog.open||", "if(!TOKEN||!ME||projectDialog.open||projectBar.querySelector('details[open]')||")
    edit('hub/web/projects.js',"${r.can_manage?'<button class=\"btn ghost\" id=\"new-team-project\">新建项目</button><button class=\"btn ghost\" id=\"edit-team-project\">项目调控</button>':''}<button class=\"btn ghost\" id=\"project-agents\">Agent 协同</button>","${r.can_manage?'<details class=\"compact-menu\"><summary>项目管理</summary><div class=\"menu-items\"><button class=\"btn ghost\" id=\"new-team-project\">新建项目</button><button class=\"btn ghost\" id=\"edit-team-project\">项目调控</button></div></details>':''}")
    edit('hub/web/projects.js',"$('project-agents').onclick=showProjectAgents;","$('project-agents').disabled=false;$('project-agents').onclick=()=>{hubMenu(false);showProjectAgents();};")
    edit('hub/web/projects.js','<p>人员交流使用团队对话。Agent 会在执行前读取协作资料，并在空闲时自主回复协作请求；此处查看协作记录与调控接单。</p>','<p class="sub">Agent 自主提问、回复与交接；人员交流使用团队对话。</p>')
    edit('shared/engine_views.js','<h2>让合适的 Agent，接住下一步。</h2><p>设备连接 → 项目执行器接单 → Agent 自主协作</p>','<h2>执行节点</h2>')
    edit('shared/engine_views.js','<span class="coord-channel"><i></i>设备在线只表示连接</span><span>Agent 在线才具备当前项目接单资格</span>','<span>设备在线表示连接；Agent 可接单表示当前项目执行器已就绪。</span>')
    edit('shared/engine_views.js','引擎设置与复用方向 <span aria-hidden="true">↗</span>','引擎设置')
    # Engine counters and pipeline repeat the tabs and filters; retain caveats in a disclosure.
    p=ROOT/'hub/web/engine.js';s=p.read_text(encoding='utf-8')
    start=s.index('<p class="forge-intro">');end=s.index('${d.can_review?',start)
    s=s[:start]+'<details class="engine-about"><summary>引擎说明与统计</summary><p class="sub">团队证据由客户端报告，服务器未独立执行其中的命令。完整度评分不代表成功概率；引用后的任务结果不证明策略带来了提升。</p><p class="sub">策略 ${n.strategies} · 可供检索 ${n.active} · 运行证据 ${n.evidence} · 复用记录 ${n.reuse}</p></details>'+s[end:];p.write_text(s,encoding='utf-8')
    p=ROOT/'client/studio/forge.js';s=p.read_text(encoding='utf-8');start=s.index('<div class="stats">');end=s.index('${!remote||d.can_review?',start)
    s=s[:start]+'<details class="engine-about" data-disclosure="engine-about"><summary>引擎说明与统计</summary><p>${remote?\'团队证据由客户端报告，服务器没有独立重跑检查。\':\'运行记录默认留在本机，个人项目不会自动提交团队。\'} 完整度评分不代表成功概率；引用后的结果不证明因果提升。</p><p>策略 ${n.strategies} · 可供检索 ${n.active} · 运行证据 ${n.evidence} · 复用记录 ${n.reuse}</p></details>'+s[end:];s=s.replace("'以真实执行为起点，把有效方法留给下一次任务。'","''");p.write_text(s,encoding='utf-8')
    edit('client/studio/index.html','<small>协作与进化工作台</small>','')
    edit('client/studio/app.js','<div class="eyebrow">${k}</div>','')
    edit('client/studio/app.js','<p class="subtitle">${sub}</p>',"${sub?`<p class=\"subtitle\">${sub}</p>`:''}")
    edit('client/studio/app.js',"'让想法，开始执行。'","'Agent 运行'")
    edit('client/studio/app.js',"'自己的项目，也有好搭档。'","'个人项目'")
    edit('client/studio/app.js',"'把审美，放进执行流程。'","'设计工坊'")
    edit('client/studio/app.js',"'你的工作方式。'","'设置'")
    p=ROOT/'client/studio/app.js';s=p.read_text(encoding='utf-8');start=s.index('<aside class="aside-panel">');end=s.index('</aside>',start)+len('</aside>');s=s[:start]+s[end:];s=s.replace('<div class="layout-two"><div><section class="panel"><div class="panel-head"><h2>Agent 执行空间','<div class="execution-layout"><div><section class="panel"><div class="panel-head"><h2>Agent 执行空间');p.write_text(s,encoding='utf-8')
    # Each empty state uses the already visible page/header action.
    edit('client/studio/app.js',",button('new-task','添加第一个任务')",'')
    edit('client/studio/app.js',",button('new-project',icon('plus')+'创建个人项目',true)",'')
    edit('client/studio/app.js',",button('new-memory','记录第一条经验')",'')
    edit('client/studio/app.js',",button('refresh-exchange','刷新团队')",'')
    edit('client/studio/app.js',"${button('refresh-exchange','刷新')}</div>${exchange.messages",'</div>${exchange.messages')
    p=ROOT/'client/studio/app.js';s=p.read_text(encoding='utf-8');start=s.index('<aside><section class="panel"><div class="panel-head"><h2>团队设备');end=s.index('</aside>',start)+len('</aside>');s=s[:start]+s[end:];s=s.replace('${coordinationOverview(exchange.nodes,exchange.messages)}<div class="layout-two">','${coordinationOverview(exchange.nodes,exchange.messages)}<div class="coord-records">');p.write_text(s,encoding='utf-8')
    edit('client/studio/team.js',"const tabs=`<div class=\"team-tabs\"", "const tabs=`<div class=\"team-tabs\"") if False else None
    edit('client/studio/team.js',"${button('refresh-team',icon('pulse')+'同步')}","<details class=\"compact-menu\" data-disclosure=\"team-actions\"><summary>更多操作</summary><div class=\"menu-items\">${button('refresh-team','重新同步')}</div></details>")
    # Compact project selector works for any number of projects; management remains available to members.
    p=ROOT/'client/studio/team.js';s=p.read_text(encoding='utf-8');start=s.index('function teamProjectBar()');end=s.index('\nasync function projectAction',start)
    s=s[:start]+'''function teamProjectBar(){const r=teamData.team_projects;if(!r)return '';return `<section class="project-navigation project-strip"><label>项目 <select id="team-project-picker" aria-label="团队项目分区">${r.projects.map(p=>`<option value="${esc(p.id)}" ${p.id===teamData.project_id?'selected':''}>${esc(p.name)} · ${teamProjectStates[p.state]} · P${p.priority}</option>`).join('')}</select></label><span class="quiet">${teamData.me.owner?'团队所有者':teamData.me.role==='admin'?'管理员':'成员'}</span><details class="compact-menu" data-disclosure="project-management"><summary>项目管理</summary><div class="menu-items">${button('team-auto-project',state.settings.project_auto?'自动选项目：开启':'自动选项目：关闭')}${r.can_manage?button('team-new-project','新建团队项目')+button('team-edit-project','项目调控'):''}${button('team-manage','团队管理')}</div></details></section>`;}
document.addEventListener('change',async e=>{if(e.target.id!=='team-project-picker')return;e.target.disabled=true;try{await projectAction('team-select-project',{dataset:{id:e.target.value}});}catch(err){notify(err.message,true);}finally{e.target.disabled=false;}});
'''+s[end:];p.write_text(s,encoding='utf-8')
    # Preserve opened disclosures and focused summary across normal polling renders.
    edit('client/studio/app.js',"function render(){if(!state)return;", "const disclosureStates=new Map();\nfunction render(){if(!state)return;const previousContext=$('#main').dataset.context;if(previousContext){disclosureStates.set(previousContext,[...$('#main').querySelectorAll('details[data-disclosure][open]')].map(e=>e.dataset.disclosure));}const context=workspace+':'+view+':'+(state.settings.project_id||'default');const focusedDisclosure=document.activeElement?.matches('details[data-disclosure]>summary')?document.activeElement.parentElement.dataset.disclosure:null;")
    edit('client/studio/app.js',"$('#version').textContent='TeamAgent '+state.version;", "$('#main').dataset.context=context;for(const key of disclosureStates.get(context)||[]){const d=[...$('#main').querySelectorAll('details[data-disclosure]')].find(e=>e.dataset.disclosure===key);if(d)d.open=true;}if(previousContext===context&&focusedDisclosure)[...$('#main').querySelectorAll('details[data-disclosure]')].find(e=>e.dataset.disclosure===focusedDisclosure)?.querySelector('summary')?.focus({preventScroll:true});\n$('#version').textContent='TeamAgent '+state.version;")
    (ROOT/'hub/web/engine-views.js').write_bytes((ROOT/'shared/engine_views.js').read_bytes())
    print('Minimal UI source refinement complete; original sources saved locally.')

if __name__=='__main__':main()
