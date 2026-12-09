# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Read-only live distribution and isolated legacy/1.4/1.5 -> 1.6 upgrades."""
import base64
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import urllib.request
import zipfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OUT=HERE/'backups/20261028/workspace16'
sys.path.insert(0,str(HERE))
from backup_remote import remote

BASE='http://199.7.140.112:8024'
sys.path.insert(0,str(ROOT/'client'))
import teamctl as C
FILES=C.CLIENT_FILES


def get(path):
    with urllib.request.urlopen(BASE+path,timeout=40) as r:
        return r.read()


def module(path,name):
    mod=types.ModuleType(name)
    mod.__file__=str(path)
    exec(compile(path.read_bytes(),str(path),'exec'),mod.__dict__)
    return mod


def main():
    manifest=json.loads(get('/client/manifest'))
    assert set(manifest['files'])==set(FILES)
    assets={name:get('/'+name) for name in FILES}
    assert all(hashlib.sha256(data).hexdigest()==manifest['files'][name] for name,data in assets.items())
    assert all(data==(ROOT/'client'/name).read_bytes() for name,data in assets.items())
    archive=get('/client.zip')
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        assert all(z.read(name)==data for name,data in assets.items())
        assert 'THIRD_PARTY_NOTICES.md' in z.namelist()
        assert z.read('vendor/anthropic-frontend-design/LICENSE.txt')==(ROOT/'client/vendor/anthropic-frontend-design/LICENSE.txt').read_bytes()
    assert 'TeamAgent 1.6'.encode() in get('/manual')
    backup=json.loads((HERE/'backups/20261027/design-agent/full-backup.json').read_text(encoding='utf-8'))
    # Only public Python client files are retrieved from the old release.
    source="""import zipfile,base64,json,pathlib,tarfile,io
p=pathlib.Path(RELEASE)/'client_dist.zip'
if p.is_file():
 data=p.read_bytes()
else:
 with tarfile.open(pathlib.Path(BACKUP)/'hub-release.tar.gz','r:gz') as tar:
  data=tar.extractfile('hub/client_dist.zip').read()
with zipfile.ZipFile(io.BytesIO(data)) as z:
 print(json.dumps({n:base64.b64encode(z.read(n)).decode() for n in ('teamctl.py','teamagent.py')}))
""".replace('RELEASE',repr(backup['release'])).replace('BACKUP',repr(backup['backup']))
    old=json.loads(remote(source))
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        for name,data in old.items():
            (folder/name).write_bytes(base64.b64decode(data))
        cfg={'hub':BASE,'token':'','dir':tmp}
        legacy=module(folder/'teamctl.py','legacy_updater')
        assert legacy.VERSION=='1.2'
        assert b'AGENT_VERSION = "1.3"' in (folder/'teamagent.py').read_bytes()
        stage1=legacy.selfupdate(cfg,log=lambda _:None)
        assert {'teamctl.py','teamagent.py'}.issubset(set(stage1))
        current=module(folder/'teamctl.py','current_updater')
        stage2=current.selfupdate(cfg,log=lambda _:None)
        assert {'agent_studio.py','design-library.zip','agent-studio.ui.zip'}.issubset(set(stage2))
        assert all((folder/name).read_bytes()==data for name,data in assets.items())
        doctor=subprocess.run([sys.executable,str(folder/'teamagent.py'),'--check-design'],capture_output=True,timeout=30)
        assert doctor.returncode==0,doctor.stderr.decode(errors='replace')[-300:]
        status=json.loads(doctor.stdout.decode('utf-8'))
        assert status['agent_version']=='1.6' and status['skill_loaded']
        smoke=subprocess.run([sys.executable,'-c',"import sys,tempfile;sys.path.insert(0,sys.argv[1]);import agent_studio as S,teamctl as C,teamagent as A;from pathlib import Path; t=tempfile.TemporaryDirectory();C.HOME=t.name;C.CFG=str(Path(t.name)/'config.json');A.ACFG=str(Path(t.name)/'agent.json');s=S.Studio(t.name);assert s.state()['version']=='1.6';print('studio-start-ok')",str(folder)],capture_output=True,timeout=30)
        assert smoke.returncode==0,smoke.stderr.decode(errors='replace')[-300:]
    previous=json.loads((HERE/'backups/20261027/studio-upgrade/full-backup.json').read_text(encoding='utf-8'))
    # Public files only; never extract application configuration from backups.
    previous_source=source.replace(repr(backup['release']),repr(previous['release'])).replace(repr(backup['backup']),repr(previous['backup']))
    previous_source=previous_source.replace("('teamctl.py','teamagent.py')",repr(tuple(FILES))).replace("for n in "+repr(tuple(FILES)),"for n in "+repr(tuple(FILES))+" if n in z.namelist()")
    old14=json.loads(remote(previous_source))
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        for name,data in old14.items():(folder/name).write_bytes(base64.b64decode(data))
        prior=module(folder/'teamctl.py','updater_14')
        assert prior.VERSION=='1.4'
        stage14=prior.selfupdate({'hub':BASE,'token':'','dir':tmp},log=lambda _:None)
        # The 1.5 bootstrap/updater fills components unknown to older clients.
        new=module(folder/'teamctl.py','updater_15');new.selfupdate({'hub':BASE,'token':'','dir':tmp},log=lambda _:None)
        assert all((folder/name).read_bytes()==data for name,data in assets.items())
    prior15=json.loads((OUT/'full-backup.json').read_text(encoding='utf-8'))
    prior15_source=previous_source.replace(repr(previous['release']),repr(prior15['release'])).replace(repr(previous['backup']),repr(prior15['backup']))
    old15=json.loads(remote(prior15_source))
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        for name,data in old15.items():(folder/name).write_bytes(base64.b64decode(data))
        (folder/'config.json').write_text('test-config-retained',encoding='utf-8')
        (folder/'agent.json').write_text('test-model-settings-retained',encoding='utf-8')
        prior=module(folder/'teamctl.py','updater_15')
        assert prior.VERSION=='1.5'
        stage15=prior.selfupdate({'hub':BASE,'token':'','dir':tmp},log=lambda _:None)
        assert all((folder/name).read_bytes()==data for name,data in assets.items())
        assert (folder/'config.json').read_text(encoding='utf-8')=='test-config-retained'
        assert (folder/'agent.json').read_text(encoding='utf-8')=='test-model-settings-retained'
    report={'ok':True,'live_manifest':manifest,'all_download_hashes_match':True,
            'client_zip_includes_license_and_source':True,'manual_updated':True,
            'isolated_update_from':{'teamctl':'1.2','teamagent':'1.3'},'stage1_updated':stage1,'stage2_updated':stage2,
            'isolated_doctor':status,'studio_import_and_state_after_upgrade':True,'previous_14_update':stage14,
            'previous_15_update':stage15,'old15_ui_package_accepted':True,'user_configuration_touched':False,'paid_model_called':False}
    (OUT/'distribution-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
