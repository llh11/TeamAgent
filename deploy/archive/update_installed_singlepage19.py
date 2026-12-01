"""Use the installed Studio updater only when idle; verify the served UI after restart."""
import hashlib,json,sys,time,urllib.request,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'client'))
import teamctl as C
HOME=Path(C.HOME);OUT=ROOT/'deploy/backups/20261028/singlepage19/local-installed-qa.json'

def request(path,body=None,json_result=True):
 lease=json.loads((HOME/'studio-running.json').read_text(encoding='utf-8'))
 req=urllib.request.Request('http://127.0.0.1:'+str(lease['port'])+path,data=None if body is None else json.dumps(body).encode(),headers={'Authorization':'Bearer '+lease['token'],'Content-Type':'application/json'})
 with urllib.request.urlopen(req,timeout=8) as r:return json.load(r) if json_result else r.read()

def main():
 before={n:hashlib.sha256((HOME/n).read_bytes()).hexdigest() for n in ('config.json','agent.json') if (HOME/n).exists()}
 state=request('/api/state');assert not state['busy'] and not state['installing']
 with zipfile.ZipFile(ROOT/'client/agent-studio.ui.zip') as z:expected=z.read('app.js')
 report=json.loads(OUT.read_text(encoding='utf-8')) if OUT.exists() else {'prior_version':state['version']}
 request('/api/update',{});print('Requested idle Studio resource update',flush=True)
 for _ in range(25):
  time.sleep(2)
  try:
   state=request('/api/state')
   if state['version']=='1.9' and not state['update_pending'] and request('/app.js',json_result=False)==expected:
    assert all(hashlib.sha256((HOME/n).read_bytes()).hexdigest()==h for n,h in before.items())
    report.update(version='1.9',configuration_hashes_preserved=True,final_resource_update_verified=True)
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print('Studio 1.9 served resources match the release; configurations preserved');return
  except (OSError,ValueError):pass
 raise RuntimeError('Update still pending; inspect Studio state')

if __name__=='__main__':main()
