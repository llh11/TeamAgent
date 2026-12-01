"""Apply the coordinated 1.9 workspace design to the existing vanilla UI."""
from pathlib import Path
from urllib.parse import quote
import re

ROOT=Path(__file__).resolve().parents[1]
def read(p):return (ROOT/p).read_text(encoding='utf-8-sig')
def write(p,s):(ROOT/p).write_text(s,encoding='utf-8')
def change(p,a,b):
 s=read(p)
 assert a in s,(p,a[:90])
 write(p,s.replace(a,b))

def main():
 logo=read('shared/brand.svg').strip();uri='data:image/svg+xml,'+quote(logo,safe='')
 mark=f'<img class="app-symbol" src="{uri}" alt="" width="36" height="36">'
 # Keep the three-file UI package for compatibility with installed updaters.
 change('client/studio/index.html',re.search(r'<link rel="icon"[^>]+>',read('client/studio/index.html')).group(),f'<link rel="icon" type="image/svg+xml" href="{uri}">')
 change('client/studio/index.html','<span class="brand-mark">T<span></span></span>',mark)
 change('client/studio/index.html','LOCAL STUDIO','协作与进化工作台')
 change('client/studio/index.html','<div class="space-label">我的工作空间','<div class="space-label">工作空间')
 change('client/studio/index.html','<header class="topbar">','<header class="topbar"><button class="menu-toggle" id="menu-toggle" aria-label="打开导航" aria-expanded="false">☰</button>')
 change('client/studio/index.html','</aside>\n','</aside><button class="nav-scrim" id="nav-scrim" aria-label="关闭导航"></button>\n') if '</aside>\n' in read('client/studio/index.html') else change('client/studio/index.html','</aside>','</aside><button class="nav-scrim" id="nav-scrim" aria-label="关闭导航"></button>')
 change('client/studio/app.js',"'use strict';","'use strict';\nconst setMenu=open=>{document.body.classList.toggle('nav-open',open);document.getElementById('menu-toggle').setAttribute('aria-expanded',String(open));};\ndocument.getElementById('menu-toggle').onclick=()=>setMenu(!document.body.classList.contains('nav-open'));\ndocument.getElementById('nav-scrim').onclick=()=>setMenu(false);\ndocument.addEventListener('keydown',e=>{if(e.key==='Escape')setMenu(false);});")
 change('client/studio/app.js',"async function navigate(id){if(!labels[id])return;","async function navigate(id){if(!labels[id])return;setMenu(false);")
 change('client/studio/app.js',"const paths={overview:","const paths={team:'<path d=\"M3 10 12 3l9 7v10H3Z\"/><path d=\"M9 21v-8h6v8\"/>',forge:'<path d=\"m12 3 9 5v8l-9 5-9-5V8Z\"/><path d=\"m3 8 9 5 9-5m-9 5v8\"/>',overview:")
 change('client/studio/app.js',"'共用能力'","'能力与经验'") if "'共用能力'" in read('client/studio/app.js') else None
 change('client/studio/app.js','>共用能力</div>','>能力与经验</div>')
 # Native hub navigation; retain existing button IDs and their handlers.
 s=read('hub/web/index.html')
 s=s.replace('<title>协作中台</title>',f'<meta name="theme-color" content="#18304f"><link rel="icon" type="image/svg+xml" href="{uri}"><title>TeamAgent · 协作中台</title>')
 s=s.replace('<link rel="stylesheet" href="/s/style.css">','<link rel="stylesheet" href="/s/style.css">\n<link rel="stylesheet" href="/s/workspace.css">')
 s=s.replace('<h1>协作中台</h1>',mark+'<div class="login-kicker">TEAMAGENT WORKSPACE</div><h1>让协作，持续进化。</h1><p class="login-copy">连接团队、执行任务，积累下一次可用的经验。</p>')
 start=s.index('<header class="top">');end=s.index('<main>',start)
 s=s[:start]+f'''<aside class="hub-sidebar" aria-label="工作空间导航">
 <a class="hub-logo" href="#" data-hub-view="overview">{mark}<span>TeamAgent<small>协作与进化工作台</small></span></a>
 <div class="rail-label">团队工作空间</div>
 <nav class="hub-nav" aria-label="主导航">
  <button class="selected" data-hub-view="overview" aria-current="page"><span data-icon="home"></span>项目概览</button>
  <button data-hub-view="tasks"><span data-icon="tasks"></span>任务与进度</button>
  <button data-hub-view="conversation"><span data-icon="chat"></span>团队对话</button>
  <button data-forward="project-agents"><span data-icon="network"></span>Agent 协同</button>
  <div class="rail-label">能力与经验</div>
  <button data-forward="project-engine"><span data-icon="forge"></span>协进引擎 <small>FORGE</small></button>
  <button data-hub-view="code"><span data-icon="code"></span>共享代码</button>
 </nav>
 <div class="rail-bottom"><div class="rail-label">团队与管理</div><button class="rail-action" id="teambtn" aria-haspopup="dialog"><span data-icon="team"></span>团队管理</button><button class="rail-action" id="usagebtn" aria-haspopup="dialog"><span data-icon="chart"></span>用量与费用</button><button class="rail-action" id="mybtn"><span data-icon="device"></span>本地接入</button><button class="rail-action adm" id="setbtn"><span data-icon="settings"></span>设置</button><div class="rail-signature"><span class="signal-dot"></span>云端协作中台 <small>1.9 · FORGE 1.0</small></div></div>
 </aside><button class="nav-scrim" id="hub-scrim" aria-label="关闭导航"></button>
 <header class="top"><button class="menu-toggle" id="hub-menu" aria-label="打开导航" aria-expanded="false">☰</button><div class="brand"><span class="top-context">团队工作空间 /</span><b id="pname">协作中台</b><span id="trackTag" class="tag"></span></div><span class="grow"></span><span id="who" class="who"></span><button class="btn ghost" id="dl">下载代码</button><button class="btn" id="deploy">部署上线 <span aria-hidden="true">↗</span></button></header>
 '''+s[end:]
 s=s.replace('<main>','<main id="hub-main"><div class="workspace-heading"><div><div class="eyebrow">TEAM WORKSPACE</div><h1 id="workspace-title">项目概览</h1><p id="workspace-subtitle">从任务执行到经验沉淀，让团队的下一步更清晰。</p></div><div class="workspace-badge"><span class="signal-dot"></span> 项目独立 · 双端协同</div></div>',1)
 s=s.replace('<div class="clockwrap">','<div class="clockwrap"><div class="metric-label">项目剩余时间 <span>SPRINT</span></div>')
 s=s.replace('<h2>冲刺时间轴</h2>','<h2>执行时间轴</h2>')
 s=s.replace('<script src="/s/engine.js"></script>','<script src="/s/engine.js"></script>\n<script src="/s/workspace.js"></script>')
 assert 'workspace.js' in s
 write('hub/web/index.html',s)
 for p in ('client/teamagent.py','client/teamctl.py'):
  change(p,'VERSION = "1.8"','VERSION = "1.9"')
 change('deploy/build_studio_ui.py',"'version':'1.8'","'version':'1.9'")

if __name__=='__main__':main()
