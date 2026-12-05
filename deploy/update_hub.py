"""Publish Hub or relay code to the TeamAgent server with persistent storage."""
import argparse
import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'shared'))
from cpclient import make_zip
from deploy_all import collect
from deploycheck import prepare_python_package
import artifact_guard
import build_studio_ui
import make_source_archive

TARGET = 'root@64.178.100.169'
PUBLIC = 'https://www.teamagents.top'
PORTABLE = 'TeamAgent-Windows-x64.zip'

REMOTE = r'''
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from zipfile import ZIP_DEFLATED, ZipFile

base = Path('/www/wwwroot/www.teamagents.top/app')
active = base / 'current'
public = 'https://www.teamagents.top'
sites = (public, 'https://teamworkagent.top', 'https://www.teamworkagent.top')
portable = 'TeamAgent-Windows-x64.zip'
services = ('hub', 'relay') if sys.argv[1] == 'all' else (sys.argv[1],)
assert all(s in ('hub', 'relay') for s in services)
os.umask(0o077)

def update_portable(previous, release):
    with ZipFile(release / 'hub/client_dist.zip') as client:
        assets = {'TeamAgent/app/'+n:client.read(n) for n in client.namelist()
                  if '/' not in n or n.startswith('teamagent_pkg/')}
    with ZipFile(previous / 'hub' / portable) as old, ZipFile(release / 'hub' / portable, 'w', ZIP_DEFLATED) as new:
        for entry in old.infolist():
            payload = assets.pop(entry.filename) if entry.filename in assets else old.read(entry)
            new.writestr(entry, payload)
        for name, data in assets.items():
            new.writestr(name, data)
    (release / 'hub' / portable).chmod(0o644)

def activate(release, units):
    link = base / '.next'
    link.unlink(missing_ok=True)
    link.symlink_to(release, target_is_directory=True)
    os.replace(link, active)
    subprocess.run(['systemctl', 'restart', *units], check=True)

def verify():
    for _ in range(15):
        try:
            for site in sites:
                for path in ('/health', '/relay/health'):
                    with urllib.request.urlopen(site + path, timeout=5) as response:
                        assert json.load(response)['ok']
            with urllib.request.urlopen(public + '/client/manifest', timeout=5) as response:
                return json.load(response)['files']
        except (OSError, AssertionError, ValueError, KeyError):
            time.sleep(1)
    raise RuntimeError('Public health checks failed')

with (base / '.deploy.lock').open('a') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    previous = active.resolve(strict=True)
    assert previous.parent == base / 'releases'
    archive = sys.stdin.buffer.read()
    digest = hashlib.sha256(archive).hexdigest()
    assert digest == sys.argv[2]
    label = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    release = Path(tempfile.mkdtemp(prefix=label+'-', dir=base/'releases'))
    release.chmod(0o755)
    units = ['teamagent-'+service for service in services]
    with ZipFile(io.BytesIO(archive)) as package:
        for entry in package.infolist():
            relative = Path(entry.filename)
            assert not relative.is_absolute() and '..' not in relative.parts and relative.parts[0] in services
            path = release / relative
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            path.write_bytes(package.read(entry))
            path.chmod(0o644)
    for path in release.rglob('*'):
        if path.is_dir():
            path.chmod(0o755)
    for service in ('hub', 'relay'):
        if service not in services:
            shutil.copytree(previous / service, release / service, copy_function=shutil.copy2)
        else:
            requirements = Path(service) / 'requirements.txt'
            assert (release / requirements).read_bytes() == (previous / requirements).read_bytes(), (
                service + ' dependencies changed; provision and verify the new runtime before publishing code')
    relay_config = Path('relay/relay.json')
    cfg = (previous / relay_config).stat()
    if 'relay' in services:
        shutil.copy2(previous / relay_config, release / relay_config)
    os.chown(release / relay_config, cfg.st_uid, cfg.st_gid)
    if 'hub' in services:
        update_portable(previous, release)
    try:
        activate(release, units)
        manifest = verify()
        if 'hub' in services:
            with ZipFile(release / 'hub/client_dist.zip') as client:
                assert manifest and all(hashlib.sha256(client.read(name)).hexdigest()==sha for name,sha in manifest.items())
    except Exception:
        activate(previous, units)
        verify()
        raise
    print(json.dumps({'release':release.name, 'services':services, 'sha256':digest, 'client_files':len(manifest)}))
'''


def build(services, check_only=False):
    files = {}
    for service in services:
        extras = {'shared/mysql_backend.py': (ROOT / 'shared/mysql_backend.py').read_bytes()}
        if service == 'hub':
            if check_only:
                built = build_studio_ui.main(check_only=True)
                extras = {'shared/' + p.name: p.read_bytes() for p in (ROOT / 'shared').glob('*.py')}
                for name, data in built['hub_web'].items():
                    extras['web/' + name] = data
                extras['client_dist.zip'] = make_zip(collect(str(ROOT / 'client'), built['client']))
            else:
                build_studio_ui.main()
                extras = {'shared/' + p.name: p.read_bytes() for p in (ROOT / 'shared').glob('*.py')}
                extras['client_dist.zip'] = make_zip(collect(str(ROOT / 'client')))
        package, _ = prepare_python_package(collect(str(ROOT / service), extras))
        files.update({service + '/' + name: data for name, data in package.items()})
    archive = make_zip(files)
    violations = artifact_guard.scan_zip_bytes(archive, allowed_top_dirs=set(services), check_nested=True)
    if violations:
        raise RuntimeError('发布包敏感文件扫描失败:\n' + '\n'.join(violations))
    if check_only:
        ctx_violations = artifact_guard.scan_docker_context(ROOT)
        if ctx_violations:
            raise RuntimeError('Docker 构建上下文敏感文件扫描失败:\n' + '\n'.join(ctx_violations))
        ignore_errs = artifact_guard.ignore_coverage_errors(ROOT)
        if ignore_errs:
            raise RuntimeError('.gitignore / .dockerignore 未覆盖凭据禁止清单:\n' + '\n'.join(ignore_errs))
        tracked = make_source_archive.tracked_violations(ROOT)
        if tracked:
            raise RuntimeError('git 已跟踪凭据文件，请 git rm --cached 后提交:\n' + '\n'.join(tracked))
        mirror_errs = build_studio_ui.verify_single_source_mirrors(ROOT)
        if mirror_errs:
            raise RuntimeError('单一真源一致性校验失败:\n' + '\n'.join(mirror_errs))
    return archive


CRED_TARGET = 'TeamAgent/production/ssh'


def _read_win_cred(target=CRED_TARGET):
    """Read (user, password) from Windows Credential Manager without printing secrets."""
    if os.name != 'nt':
        return None, None
    import ctypes
    from ctypes import wintypes

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ('Flags', wintypes.DWORD), ('Type', wintypes.DWORD),
            ('TargetName', wintypes.LPWSTR), ('Comment', wintypes.LPWSTR),
            ('LastWritten', wintypes.FILETIME), ('CredentialBlobSize', wintypes.DWORD),
            ('CredentialBlob', ctypes.POINTER(ctypes.c_byte)), ('Persist', wintypes.DWORD),
            ('AttributeCount', wintypes.DWORD), ('Attributes', ctypes.c_void_p),
            ('TargetAlias', wintypes.LPWSTR), ('UserName', wintypes.LPWSTR),
        ]

    advapi32 = ctypes.windll.advapi32
    advapi32.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    advapi32.CredReadW.restype = wintypes.BOOL
    advapi32.CredFree.argtypes = [ctypes.c_void_p]
    pcred = ctypes.POINTER(CREDENTIALW)()
    if not advapi32.CredReadW(target, 1, 0, ctypes.byref(pcred)):
        return None, None
    try:
        cred = pcred.contents
        raw = bytes(cred.CredentialBlob[:cred.CredentialBlobSize])
        password = raw.decode('utf-16-le') if len(raw) % 2 == 0 else raw.decode('utf-8', 'replace')
        return cred.UserName or '', password
    finally:
        advapi32.CredFree(pcred)


def _run_remote(target, command, archive):
    user, password = _read_win_cred()
    if password:
        import io
        import paramiko
        host_part = target.split('@', 1)[-1] if '@' in target else target
        ssh_user = target.split('@', 1)[0] if '@' in target else (user.split('@', 1)[0] if user else 'root')
        client = paramiko.SSHClient()
        known = Path.home() / '.ssh' / 'known_hosts'
        if known.is_file():
            client.load_host_keys(str(known))
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        client.connect(host_part, username=ssh_user, password=password, timeout=15, look_for_keys=True, allow_agent=True)
        try:
            transport = client.get_transport()
            if transport:
                transport.set_keepalive(15)
            remote_tmp = f'/tmp/teamagent-deploy-{hashlib.sha256(archive).hexdigest()[:12]}.zip'
            print(f'Uploading {len(archive) / (1024 * 1024):.2f} MB to {host_part}...', flush=True)
            sftp = client.open_sftp()
            sftp.get_channel().settimeout(60)
            try:
                with sftp.file(remote_tmp, 'wb') as rf:
                    rf.set_pipelined(True)
                    view = memoryview(archive)
                    for pos in range(0, len(archive), 65536):
                        rf.write(view[pos:pos + 65536].tobytes())
            finally:
                sftp.close()
        finally:
            client.close()
        print('Activating release on server...', flush=True)
        act = paramiko.SSHClient()
        if known.is_file():
            act.load_host_keys(str(known))
        act.set_missing_host_key_policy(paramiko.RejectPolicy())
        act.connect(host_part, username=ssh_user, password=password, timeout=15, look_for_keys=True, allow_agent=True)
        try:
            wrapped = f'{command} < {shlex.quote(remote_tmp)}; rc=$?; rm -f {shlex.quote(remote_tmp)}; exit $rc'
            _, stdout, stderr = act.exec_command(wrapped, timeout=180)
            out = stdout.read().decode('utf-8', 'replace')
            err = stderr.read().decode('utf-8', 'replace')
            code = stdout.channel.recv_exit_status()
            if out:
                print(out, end='', flush=True)
            if err:
                print(err, end='', file=sys.stderr, flush=True)
            if code != 0:
                raise subprocess.CalledProcessError(code, ['ssh', target])
            return
        finally:
            act.close()
    subprocess.run(['ssh', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=10',
                    '--', target, command], input=archive, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('service', choices=('hub', 'relay', 'all'), nargs='?', default='all')
    parser.add_argument('--target', default=os.environ.get('TEAMHUB_SSH_TARGET') or TARGET)
    parser.add_argument('--check', action='store_true', help='Build and verify the package locally')
    args = parser.parse_args()
    services = ('hub', 'relay') if args.service == 'all' else (args.service,)
    archive = build(services, check_only=args.check)
    digest = hashlib.sha256(archive).hexdigest()
    print(f'{PUBLIC} {args.service} SHA-256 {digest}', flush=True)
    if not args.check:
        command = shlex.join(('python3', '-c', REMOTE, args.service, digest))
        _run_remote(args.target, command, archive)


if __name__ == '__main__':
    main()
