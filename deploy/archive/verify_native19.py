"""Launch the real native shell in an isolated profile, assert singleton and quit cleanup."""
import json,sys,tempfile,threading,time,urllib.request,subprocess,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'client'),str(ROOT/'shared')]
import agent_studio as S,teamctl as C,teamagent as A
OUT=ROOT/'deploy/backups/20261028/twosurface19'

def configure(home):
 C.HOME=str(home);C.CFG=str(home/'config.json');A.ACFG=str(home/'agent.json')

def main():
 if len(sys.argv)>1:
  configure(Path(sys.argv[1]));S.run_studio();return
 with tempfile.TemporaryDirectory(prefix='teamagent-native-') as tmp:
  home=Path(tmp);configure(home)
  work=home/'work';work.mkdir();C.save({'dir':str(work)})
  report={};problems=[]
  def verify():
   try:
    for _ in range(100):
     if (home/'studio-running.json').exists():break
     time.sleep(.2)
    lease=json.loads((home/'studio-running.json').read_text(encoding='utf-8'))
    def request(path,body=None):
     req=urllib.request.Request('http://127.0.0.1:'+str(lease['port'])+path,data=None if body is None else json.dumps(body).encode(),headers={'Authorization':'Bearer '+lease['token'],'Content-Type':'application/json'})
     with urllib.request.urlopen(req,timeout=5) as r:return json.load(r)
    request('/api/state');report['real_loopback_authenticated']=True
    duplicate=subprocess.run([sys.executable,__file__,str(home)],capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));assert duplicate.returncode==0
    report['duplicate_launch_reuses_singleton']=True
    print('Native shell ready for visual inspection',flush=True)
    time.sleep(55)
    request('/api/quit',{})
   except BaseException as e:problems.append(str(e))
  threading.Thread(target=verify,daemon=True).start()
  import webbrowser
  def forbidden(*a,**k):raise AssertionError('External browser must not launch')
  webbrowser.open=webbrowser.open_new=webbrowser.open_new_tab=forbidden
  S.run_studio()
  assert not problems,problems
  assert not (home/'studio-running.json').exists() and not (home/'studio.lock').exists()
  report.update(native_shell_closed_cleanly=True,no_external_browser=True)
  (OUT/'native-qa.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report),flush=True)
if __name__=='__main__':main()
