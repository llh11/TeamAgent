"""Publish Hub or relay code to the TeamAgent server with persistent storage."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'shared'))
from cpclient import make_zip
from deploy_all import collect
from deploycheck import prepare_python_package
import artifact_guard
import build_client_exe
import build_studio_ui
import build_teamctl
import make_source_archive

TARGET = 'root@64.178.100.169'
PUBLIC = 'https://www.teamagents.top'
CLIENT_EXE = 'TeamAgent.exe'
CLIENT_META = 'client_release.json'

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
VENV_PYTHON = '/www/server/teamagent/venv/bin/python'
STATIC = base.parent / 'public/ta-static16'   # nginx 直接从这里提供 /s/v4/desk16/，不经过应用
ASSETS = 's/v4/desk16'
public = 'https://www.teamagents.top'
sites = (public, 'https://teamworkagent.top', 'https://www.teamworkagent.top')
services = ('hub', 'relay') if sys.argv[1] == 'all' else (sys.argv[1],)
assert all(s in ('hub', 'relay') for s in services)
os.umask(0o077)

def sync_assets(release):
    """把带哈希的静态文件放到 nginx 目录（原文、gzip、brotli）；只新增，旧文件留给已打开的页面。"""
    import gzip
    source, packed = release / 'hub/web/v4/desk16', release / 'hub/static_br'
    raw, br = STATIC / 'raw' / ASSETS, STATIC / 'br' / ASSETS
    for path in sorted(source.iterdir()):
        data = path.read_bytes()
        for target, body in ((raw / path.name, data), (raw / (path.name + '.gz'), gzip.compress(data, 9, mtime=0)),
                             (br / path.name, (packed / path.name).read_bytes())):
            if not target.is_file() or target.stat().st_size != len(body):
                temp = target.with_name('.' + target.name + '.new')
                temp.write_bytes(body)
                temp.chmod(0o644)
                os.replace(temp, target)


def verify_assets(release):
    """页面引用的每个脚本和样式都必须能从公网取到，内容与发布包一致。"""
    import re
    names = set()
    for page in ('/', '/app'):
        with urllib.request.urlopen(public + page, timeout=10) as response:
            names |= set(re.findall(r'/s/v4/desk16/([a-z0-9-]+\.(?:js|css))', response.read().decode('utf-8')))
    assert names, '页面没有引用任何静态文件'
    for name in sorted(names):
        for encoding, folder in (('identity', 'web/v4/desk16'), ('br', 'static_br')):
            request = urllib.request.Request(f'{public}/s/v4/desk16/{name}', headers={'Accept-Encoding': encoding})
            with urllib.request.urlopen(request, timeout=10) as response:
                assert response.read() == (release / 'hub' / folder / name).read_bytes(), f'{name} ({encoding}) 内容不一致'


def activate(release, units):
    link = base / '.next'
    link.unlink(missing_ok=True)
    link.symlink_to(release, target_is_directory=True)
    os.replace(link, active)
    subprocess.run(['systemctl', 'restart', *units], check=True)

def verify(expected=None):
    last = ''
    for _ in range(15):
        try:
            for site in sites:
                for path in ('/health', '/relay/health'):
                    with urllib.request.urlopen(site + path, timeout=5) as response:
                        body = json.load(response)
                    assert body['ok']
                    for key, want in (expected or {}).items():
                        if body.get(key) != want:
                            last = f'{site}{path} {key}={body.get(key)!r} expected {want!r}'
                            raise AssertionError(last)
            with urllib.request.urlopen(public + '/client/release', timeout=5) as response:
                return json.load(response)
        except (OSError, AssertionError, ValueError, KeyError):
            time.sleep(1)
    raise RuntimeError('Public health checks failed' + (': ' + last if last else ''))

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
    build_commit = ''
    for service in services:
        info_path = release / service / 'build_info.json'
        info = json.loads(info_path.read_text(encoding='utf-8')) if info_path.is_file() else {}
        info['release'] = release.name
        build_commit = info.get('git_commit', build_commit)
        info_path.write_text(json.dumps(info), encoding='utf-8')
        info_path.chmod(0o644)
    for path in release.rglob('*'):
        if path.is_dir():
            path.chmod(0o755)
    for service in ('hub', 'relay'):
        if service not in services:
            shutil.copytree(previous / service, release / service, copy_function=shutil.copy2)
        else:
            requirements = Path(service) / 'requirements.txt'
            if (release / requirements).read_bytes() != (previous / requirements).read_bytes():
                # 依赖有变化：逐条核对线上运行环境已装好对应版本，缺一条就不发布
                pins = [x.split('#')[0].strip() for x in (release / requirements).read_text(encoding='utf-8').splitlines()]
                probe = ('import sys,importlib.metadata as m\nfor p in sys.argv[1:]:\n n,v=p.split("==");n=n.split("[")[0]\n'
                         ' assert m.version(n)==v,p')
                checked = subprocess.run([VENV_PYTHON, '-c', probe, *(x for x in pins if x)], capture_output=True, text=True)
                assert checked.returncode == 0, (
                    service + ' dependencies changed; provision and verify the new runtime before publishing code: ' + checked.stderr[-300:])
    relay_config = Path('relay/relay.json')
    cfg = (previous / relay_config).stat()
    if 'relay' in services:
        shutil.copy2(previous / relay_config, release / relay_config)
    os.chown(release / relay_config, cfg.st_uid, cfg.st_gid)
    # 管理密钥迁移：relay /admin 只认独立的 admin_secret；缺失或与通信密钥相同则在服务器上生成，不输出
    boot = json.loads((release / relay_config).read_text(encoding='utf-8'))
    admin_file = Path('/www/data/teamagent/relay_admin.secret')
    adm = str(boot.get('admin_secret') or '')
    if len(adm) < 16 or adm == boot.get('relay_secret'):
        import secrets as _secrets
        adm = (admin_file.read_text(encoding='utf-8').strip() if admin_file.is_file() else '') or _secrets.token_hex(24)
        if adm == boot.get('relay_secret'):
            adm = _secrets.token_hex(24)
        boot['admin_secret'] = adm
        (release / relay_config).write_text(json.dumps(boot), encoding='utf-8')
        (release / relay_config).chmod(0o600)
        os.chown(release / relay_config, cfg.st_uid, cfg.st_gid)
    if not admin_file.is_file() or admin_file.read_text(encoding='utf-8').strip() != adm:
        st = admin_file.parent.stat()
        admin_file.write_text(adm, encoding='utf-8')
        admin_file.chmod(0o600)
        os.chown(admin_file, st.st_uid, st.st_gid)
    hub_admin_file = Path('/www/data/teamagent/hub/relay_admin.secret')
    if hub_admin_file.parent.is_dir():
        hst = hub_admin_file.parent.stat()
        if not hub_admin_file.is_file() or hub_admin_file.read_text(encoding='utf-8').strip() != adm:
            hub_admin_file.write_text(adm, encoding='utf-8')
            hub_admin_file.chmod(0o600)
            os.chown(hub_admin_file, hst.st_uid, hst.st_gid)
    print('relay admin secret: ready')
    if 'hub' in services:
        # Remove any legacy raw source archive if copied from previous release
        (release / 'hub/client_dist.zip').unlink(missing_ok=True)
        # Preserve previous TeamAgent.exe only if this release omitted it (e.g. --reuse-exe)
        if not (release / 'hub/TeamAgent.exe').is_file() and (previous / 'hub/TeamAgent.exe').is_file():
            shutil.copy2(previous / 'hub/TeamAgent.exe', release / 'hub/TeamAgent.exe')
            if (previous / 'hub/client_release.json').is_file():
                shutil.copy2(previous / 'hub/client_release.json', release / 'hub/client_release.json')
    try:
        if 'hub' in services:
            sync_assets(release)
        activate(release, units)
        rel_info = verify({'release': release.name, 'git_commit': build_commit} if 'hub' in services and 'relay' in services else None)
        for service in services:
            path = '/health' if service == 'hub' else '/relay/health'
            with urllib.request.urlopen(public + path, timeout=5) as response:
                body = json.load(response)
            assert body.get('release') == release.name and body.get('git_commit') == build_commit, (
                f'{path} 版本不一致: release={body.get("release")!r} git_commit={body.get("git_commit")!r}, 期望 {release.name!r}/{build_commit!r}')
        if 'hub' in services:
            assert rel_info.get('available') and rel_info.get('sha256'), 'TeamAgent.exe release check failed'
            verify_assets(release)
    except Exception:
        activate(previous, units)
        verify()
        raise
    print(json.dumps({'release':release.name, 'services':services, 'sha256':digest, 'client_exe_sha256':rel_info.get('sha256', '')}))
'''


def git_short_commit():
    try:
        out = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ''
    dirty = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return out + ('-dirty' if dirty else '')


def current_version():
    return (ROOT / 'VERSION').read_text(encoding='utf-8').strip()


def build_info_bytes():
    info = {'version': current_version(), 'git_commit': git_short_commit(),
            'built_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    return json.dumps(info).encode('utf-8')

BROTLI_JS = ("const z=require('zlib'),c=[];process.stdin.on('data',d=>c.push(d)).on('end',()=>process.stdout.write("
             "z.brotliCompressSync(Buffer.concat(c),{params:{[z.constants.BROTLI_PARAM_QUALITY]:11}})))")


def brotli_assets():
    """服务器没有 brotli，发布前在本机用 Node 压好。"""
    out = {}
    for path in sorted((ROOT / 'hub/web/v4/desk16').iterdir()):
        done = subprocess.run(['node', '-e', BROTLI_JS], input=path.read_bytes(), capture_output=True, check=True)
        out['static_br/' + path.name] = done.stdout
    return out


def build(services, check_only=False, reuse_exe=False, skip_exe=False):
    files = {}
    for service in services:
        extras = {'shared/mysql_backend.py': (ROOT / 'shared/mysql_backend.py').read_bytes()}
        if service == 'hub':
            if check_only:
                built = build_studio_ui.main(check_only=True)
                extras = {'shared/' + p.name: p.read_bytes() for p in (ROOT / 'shared').glob('*.py')}
                for name, data in built['hub_web'].items():
                    extras['web/' + name] = data
            else:
                build_studio_ui.main()
                extras = {'shared/' + p.name: p.read_bytes() for p in (ROOT / 'shared').glob('*.py')}
                build_teamctl.build_pyz()
                if not (ROOT / 'hub/teamctl.exe').is_file():
                    build_teamctl.build_exe()
                if not skip_exe:
                    exe_path = ROOT / 'hub' / CLIENT_EXE
                    meta_path = ROOT / 'hub' / CLIENT_META
                    if not reuse_exe or not exe_path.is_file():
                        build_client_exe.build(output=exe_path, meta_path=meta_path, skip_ui=True)
                    extras[CLIENT_EXE] = exe_path.read_bytes()
                    if not json.loads(meta_path.read_text(encoding='utf-8')).get('signed'):
                        raise RuntimeError('TeamAgent.exe 没有签名，已停止发布；请重新运行 deploy/build_client_exe.py')
                    if meta_path.is_file():
                        extras[CLIENT_META] = meta_path.read_bytes()
        if service == 'hub' and not check_only:
            extras.update(brotli_assets())
        collected = collect(str(ROOT / service), extras)
        collected['build_info.json'] = build_info_bytes()
        if service == 'hub' and skip_exe:
            collected.pop(CLIENT_EXE, None)
            collected.pop(CLIENT_META, None)
        package, _ = prepare_python_package(collected)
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
            stdin, stdout, stderr = client.exec_command(f'cat > {shlex.quote(remote_tmp)}')
            stdin.channel.settimeout(60)
            try:
                view = memoryview(archive)
                total = len(archive)
                last_pct = -1
                for pos in range(0, total, 262144):
                    stdin.write(view[pos:pos + 262144].tobytes())
                    done = min(pos + 262144, total)
                    pct = int(done * 100 / total) if total else 100
                    if pct >= last_pct + 20 or done == total:
                        last_pct = pct
                        print(f'  upload {done / (1024 * 1024):.1f}/{total / (1024 * 1024):.1f} MB ({pct}%)', flush=True)
                stdin.flush()
                stdin.channel.shutdown_write()
                deadline = time.monotonic() + 120
                while not stdout.channel.exit_status_ready():
                    if time.monotonic() > deadline:
                        raise RuntimeError(f'Upload to {host_part} did not finish within 120s after sending data '
                                           f'(remote file {remote_tmp}). Check the network and server disk space, then rerun update_hub.py.')
                    time.sleep(0.5)
                rc = stdout.channel.recv_exit_status()
                if rc != 0:
                    raise RuntimeError(stderr.read().decode('utf-8', 'replace') or f'remote write failed ({rc})')
            finally:
                stdin.close()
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
    parser.add_argument('--reuse-exe', action='store_true', help='Reuse existing hub/TeamAgent.exe instead of rebuilding')
    parser.add_argument('--skip-exe', action='store_true', help='Keep the server TeamAgent.exe unchanged (fast web-only deploy)')
    args = parser.parse_args()
    services = ('hub', 'relay') if args.service == 'all' else (args.service,)
    archive = build(services, check_only=args.check, reuse_exe=args.reuse_exe, skip_exe=args.skip_exe)
    digest = hashlib.sha256(archive).hexdigest()
    print(f'{PUBLIC} {args.service} SHA-256 {digest}', flush=True)
    if not args.check:
        command = shlex.join(('python3', '-c', REMOTE, args.service, digest))
        _run_remote(args.target, command, archive)


if __name__ == '__main__':
    main()
