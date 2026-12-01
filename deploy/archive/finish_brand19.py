from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from upgrade_ui19 import ROOT,read,write,change

def main():
 (ROOT/'hub/web/engine-views.js').write_bytes((ROOT/'shared/engine_views.js').read_bytes())
 change('hub/web/projects.js',"<div class=\"project-scroll\">${ms.map", "${coordinationOverview(ms.map(m=>({member:m.name,name:'项目执行节点',online:m.device_online,agent_online:m.online,paused:m.agent.state==='paused',running:m.running||0})),mail.messages||[])}<div class=\"project-scroll\">${ms.map")
 change('client/teamctl.py','CLIENT_FILES = (','CLIENT_FILES = ("teamagent.ico", ')
 change('hub/app.py','for n in ("forge_engine.py",','for n in ("teamagent.ico", "forge_engine.py",')
 change('hub/app.py',"@app.get('/agent_knowledge.py')","@app.get('/teamagent.ico')\n@app.get('/agent_knowledge.py')")
 change('hub/app.py',"mimetype='application/zip' if name.endswith('.zip') else 'text/plain; charset=utf-8'","mimetype='image/x-icon' if name.endswith('.ico') else 'application/zip' if name.endswith('.zip') else 'text/plain; charset=utf-8'")
 change('hub/app.py','  $lnk.Save()','  $lnk.IconLocation = (Join-Path $bin "teamagent.ico") + ",0"\n  $lnk.Save()')
 change('client/setup_local.ps1','$assets = @("teamctl.py"','$assets = @("teamagent.ico", "forge_engine.py", "forge_runtime.py", "teamctl.py"')
 # Route all icon installation through the updater or startup; no target/arguments changes.
 change('client/teamctl.py',"def validate_asset(name,data):",'''def ensure_shortcut_icon(shortcut=None):
    """Repair only the existing TeamAgent shortcut's icon, preserving launch arguments."""
    if os.name!='nt':return False
    icon=os.path.join(os.path.dirname(os.path.abspath(__file__)),'teamagent.ico')
    if not os.path.isfile(icon):return False
    script="""$ErrorActionPreference='Stop'
$linkPath=$env:TEAMAGENT_ICON_LINK
if (-not $linkPath) {$linkPath=Join-Path ([Environment]::GetFolderPath('Desktop')) 'TeamAgent.lnk'}
if (-not (Test-Path -LiteralPath $linkPath)) {exit 0}
$shell=New-Object -ComObject WScript.Shell
$link=$shell.CreateShortcut($linkPath)
$wanted=$env:TEAMAGENT_ICON_FILE+',0'
if ($link.IconLocation -ne $wanted) {$link.IconLocation=$wanted;$link.Save()}
"""
    env=dict(os.environ,TEAMAGENT_ICON_FILE=icon,TEAMAGENT_ICON_LINK=str(shortcut or ''))
    try:
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(script.encode('utf-16-le')).decode('ascii')],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        return result.returncode==0
    except (OSError,subprocess.SubprocessError):return False


def validate_asset(name,data):''')
 change('client/teamctl.py',"    if name.endswith('.py'):","    if name=='teamagent.ico':\n        import struct\n        if len(data)<22 or data[:4]!=b'\\x00\\x00\\x01\\x00':raise ValueError('图标格式无效')\n        count=struct.unpack_from('<H',data,4)[0]\n        if not 1<=count<=16 or len(data)>1024*1024 or len(data)<6+16*count:raise ValueError('图标目录无效')\n        for i in range(count):\n            size,offset=struct.unpack_from('<II',data,6+16*i+8)\n            if not size or offset<6+16*count or offset+size>len(data):raise ValueError('图标数据范围无效')\n        return\n    if name.endswith('.py'):")
 change('client/teamagent.py','        from agent_studio import run_studio','        teamctl.ensure_shortcut_icon()\n        from agent_studio import run_studio')
 # Native classic window and taskbar use the same mark.
 s=read('client/teamagent.py');needle='    root = tk.Tk()'
 if needle in s:s=s.replace(needle,needle+"\n    try:root.iconbitmap(os.path.join(os.path.dirname(os.path.abspath(__file__)),'teamagent.ico'))\n    except Exception:pass",1)
 write('client/teamagent.py',s)
 style=read('client/studio/redesign.css');start=style.index('.coord-summary{');end=style.index('.message h3>',start)
 with (ROOT/'hub/web/workspace.css').open('a',encoding='utf-8') as f:
  f.write('\n'+style[start:end]+'\n.coord-node .avatar{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;background:#edf3ff;color:#6583ae}.coord-node .status{display:inline-block;font-size:10px;color:#8b98aa}.coord-node .status.done{color:#23836f}.coord-node .meta{font-size:10px;color:#8a9bb0}.project-dialog{width:min(1000px,calc(100vw - 24px))}.coord-topology{margin-top:12px}\n@media(max-width:760px){.coord-summary{padding:19px;align-items:flex-start;flex-direction:column;gap:16px}.coord-topology{grid-template-columns:repeat(2,minmax(0,1fr))}.coord-counters{gap:25px}.coord-node{padding:15px}}\n')

if __name__=='__main__':main()
