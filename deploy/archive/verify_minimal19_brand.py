"""Actual Windows shortcut and packaged asset checks, without touching user shortcuts."""
import base64,json,os,subprocess,sys,tempfile,zipfile
from pathlib import Path
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'client'))
import teamctl as C
OUT=ROOT/'deploy/backups/20261028/minimal19'

def ps(script,env):
 result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(script.encode('utf-16-le')).decode()],env=env,capture_output=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
 assert result.returncode==0,result.stderr.decode(errors='replace')
 return result.stdout.decode('utf-8-sig').strip()

def main():
 icon=ROOT/'client/teamagent.ico';image=Image.open(icon)
 sizes=sorted(image.ico.sizes());assert sizes==[(n,n) for n in (16,24,32,48,64,128,256)]
 for size in sizes:assert image.ico.getimage(size).size==size
 for name in C.CLIENT_FILES:C.validate_asset(name,(ROOT/'client'/name).read_bytes())
 with zipfile.ZipFile(ROOT/'client/agent-studio.ui.zip') as z:
  assert set(z.namelist())=={'index.html','app.js','style.css','SOURCE.json'}
  assert json.loads(z.read('SOURCE.json'))['version']=='1.9'
 report={'icon_sizes':sizes,'all_client_assets_validated':True,'legacy_three_asset_ui_schema_preserved':True}
 with tempfile.TemporaryDirectory(prefix='TeamAgent icon QA ') as temp:
  link=Path(temp)/'测试 TeamAgent.lnk'
  env=dict(os.environ,TEAMAGENT_QA_LINK=str(link))
  common="[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new();$s=New-Object -ComObject WScript.Shell;$l=$s.CreateShortcut($env:TEAMAGENT_QA_LINK);"
  ps(common+"$l.TargetPath='C:\\Windows\\System32\\cmd.exe';$l.Arguments='/c exit 0';$l.WorkingDirectory='C:\\Windows';$l.Save()",env)
  assert C.ensure_shortcut_icon(link)
  read=json.loads(ps(common+"@{target=$l.TargetPath;args=$l.Arguments;cwd=$l.WorkingDirectory;icon=$l.IconLocation}|ConvertTo-Json -Compress",env))
  assert read['target'].lower()==r'c:\windows\system32\cmd.exe' and read['args']=='/c exit 0' and read['cwd'].lower()==r'c:\windows'
  assert read['icon'].lower()==(str(icon)+',0').lower()
  assert C.ensure_shortcut_icon(link)
  report['actual_windows_shortcut_icon_and_launch_preserved']=True
 OUT.mkdir(parents=True,exist_ok=True);(OUT/'brand-qa.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report))

if __name__=='__main__':main()
