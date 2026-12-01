from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from upgrade_ui19 import ROOT,read,write,change

def main():
 (ROOT/'hub/web/engine-views.js').write_bytes((ROOT/'shared/engine_views.js').read_bytes())
 change('hub/web/index.html','<script src="/s/engine.js">','<script src="/s/engine-views.js"></script>\n<script src="/s/engine.js">')
 change('hub/web/engine.js',"forgeDialog.querySelector('#forge-search').onsubmit=", "installEngineViews(forgeDialog,d,{remote:true,key:'web:'+PROJECT_ID});\n forgeDialog.querySelector('#forge-search').onsubmit=")
 change('hub/web/engine.js','<h2>协进引擎</h2>','<h2>Forge 协进引擎</h2>')
 change('hub/web/engine.js','<p class="forge-intro">让每次执行留下可核对的策略与证据，在当前项目中持续积累。</p>','<p class="forge-intro">策略说明怎么做，执行证据记录做过什么。让每次验证成为下一次任务的起点。</p>')
 change('client/studio/app.js',"$('#version').textContent='TeamAgent '+state.version;", "if(view==='forge'){const remote=forgeSource==='team'&&workspace==='team',d=remote?forgeState?.team:forgeState?.local;if(d)installEngineViews($('#main'),d,{remote,key:workspace+':'+(forgePersonal||state.settings.project_id)+':'+forgeSource});}\n$('#version').textContent='TeamAgent '+state.version;")
 change('client/studio/forge.js',"const top=head('TEAMAGENT · FORGE 1.0','协进引擎'","const top=head('EXPERIENCE ENGINE · FORGE 1.0','Forge 协进引擎'")
 change('client/studio/app.js','<div class="layout-two"><section class="panel"><div class="panel-head"><h2>团队消息', '${coordinationOverview(exchange)}<div class="layout-two"><section class="panel"><div class="panel-head"><h2>Agent 协作记录')
 change('client/studio/app.js',"'协作，发生在 Agent 之间。'","'Agent 协同'")
 # Evidence tabs are derived only from existing records and never imply work was run.
 with (ROOT/'client/studio/redesign.css').open('a',encoding='utf-8') as f:f.write('\n[hidden]{display:none!important}\n')

if __name__=='__main__':main()
