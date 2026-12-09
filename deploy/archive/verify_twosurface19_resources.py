# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Verify public served assets against the reviewed source and strict Studio archive."""
import hashlib,json,urllib.request,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'deploy/backups/20261028/twosurface19'
BASE='http://199.7.140.112:8024'
def main():
 result={}
 for name in ('index.html','workspace.js','workspace.css','projects.js','admin.js','chat.js','engine.js','engine-views.js','minimal.css','highlight.min.js','two-surface.css','network-views.js','accounts.js','billing.js'):
  with urllib.request.urlopen(BASE+('/' if name=='index.html' else '/s/'+name),timeout=30) as r:data=r.read()
  expected=(ROOT/'hub/web'/name).read_bytes();assert data==expected,name
  result[name]=hashlib.sha256(data).hexdigest()
 with zipfile.ZipFile(ROOT/'client/agent-studio.ui.zip') as z:
  assert set(z.namelist())=={'index.html','app.js','style.css','SOURCE.json'}
  source=json.loads(z.read('SOURCE.json'))
  assert all(hashlib.sha256(z.read(n)).hexdigest()==h for n,h in source['sha256'].items())
  assert b'Highlight.js' in z.read('app.js')
 report={'public_assets_match_reviewed_source':True,'strict_studio_archive_and_hashes':True,'web_sha256':result,'ui_zip_sha256':hashlib.sha256((ROOT/'client/agent-studio.ui.zip').read_bytes()).hexdigest()}
 (OUT/'resources-qa.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 print('Public web assets and strict Studio archive match reviewed source hashes')
if __name__=='__main__':main()
