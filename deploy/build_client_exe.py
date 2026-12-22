"""Build a standalone Windows executable (TeamAgent.exe) without exposing Python source code."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CLIENT_DIR = ROOT / 'client'
DEFAULT_OUT = ROOT / 'hub' / 'TeamAgent.exe'
DEFAULT_META = ROOT / 'hub' / 'client_release.json'
PUBLIC_CERT = ROOT / 'hub/web/TeamAgent-CodeSign.cer'   # 网站提供下载的公钥，签名只用与它配对的私钥

BUNDLE_DATA = (
    'agent-studio.ui.zip',
    'design-library.zip',
    'frontend-design.skill.zip',
    'teamagent.ico',
    'THIRD_PARTY_NOTICES.md',
)

HIDDEN_IMPORTS = (
    'teamctl',
    'teamctl_agents',
    'agent_studio',
    'agent_local',
    'agent_memory',
    'agent_design',
    'agent_knowledge',
    'agent_browser',
    'agent_skills',
    'forge_engine',
    'forge_runtime',
    'teamagent_pkg',
    'teamagent_pkg.config',
    'teamagent_pkg.llm_client',
    'teamagent_pkg.protocol',
    'teamagent_pkg.sandbox',
    'teamagent_pkg.sandbox_docker',
    'teamagent_pkg.context',
    'teamagent_pkg.agent_tools',
    'teamagent_pkg.agent_work',
    'teamagent_pkg.agent_runtime',
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(262144), b''):
            h.update(chunk)
    return h.hexdigest()


def _read_version() -> str:
    sys.path.insert(0, str(CLIENT_DIR))
    try:
        from teamagent_pkg.config import AGENT_VERSION
        return str(AGENT_VERSION)
    except Exception as e:
        raise RuntimeError(f'无法读取客户端版本号 teamagent_pkg.config.AGENT_VERSION（{CLIENT_DIR}）：{e}。请修复后再打包，避免发布错误版本号。') from e


def _git_build() -> str:
    try:
        out = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ''
    dirty = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return out + ('-dirty' if dirty else '')


def _maybe_sign(exe: Path) -> bool:
    """优先使用 TEAMAGENT_SIGN_CERT + signtool；否则使用当前用户证书库中与 PUBLIC_CERT 配对的私钥。签不上就报错，不悄悄发布未签名版本。"""
    cert = os.environ.get('TEAMAGENT_SIGN_CERT', '').strip()
    tsa = os.environ.get('TEAMAGENT_SIGN_TSA', 'http://timestamp.digicert.com')
    if cert:
        signtool = os.environ.get('TEAMAGENT_SIGNTOOL', 'signtool')
        cmd = [signtool, 'sign', '/fd', 'SHA256', '/tr', tsa, '/td', 'SHA256', '/f', cert]
        pw = os.environ.get('TEAMAGENT_SIGN_PASSWORD', '')
        if pw:
            cmd += ['/p', pw]
        subprocess.run(cmd + [str(exe)], check=True, capture_output=True)
        subprocess.run([signtool, 'verify', '/pa', str(exe)], check=True, capture_output=True)
        return True
    if os.name == 'nt':
        ps = (
            "$ErrorActionPreference='Stop'; "
            f"$t = (New-Object Security.Cryptography.X509Certificates.X509Certificate2 '{PUBLIC_CERT}').Thumbprint; "
            "$c = Get-Item \"Cert:\\CurrentUser\\My\\$t\" -ErrorAction SilentlyContinue; "
            "if (-not $c -or -not $c.HasPrivateKey) { exit 2 }; "
            f"$r = Set-AuthenticodeSignature -FilePath '{exe}' -Certificate $c -HashAlgorithm SHA256 -TimestampServer '{tsa}'; "
            f"$v = Get-AuthenticodeSignature -FilePath '{exe}'; "
            # 自签名证书没有受信任的根，状态会是 UnknownError；签名本身由指纹和时间戳确认
            "if ($v.Status -in 'HashMismatch','NotSigned' -or $v.SignerCertificate.Thumbprint -ne $t) { throw $r.StatusMessage }; "
            "if (-not $v.TimeStamperCertificate) { throw 'timestamp missing' }; "
            "Write-Output $t"
        )
        proc = subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True, text=True)
        if proc.returncode == 0:
            print('已签名:', exe.name, proc.stdout.strip(), flush=True)
            return True
        if proc.returncode != 2:
            raise RuntimeError(f'{exe.name} 签名失败：{proc.stderr.strip()[-400:]}')
    if os.environ.get('TEAMAGENT_ALLOW_UNSIGNED') == '1':
        print('未签名（TEAMAGENT_ALLOW_UNSIGNED=1）:', exe.name, flush=True)
        return False
    raise RuntimeError(f'没有找到与 {PUBLIC_CERT.name} 对应的签名私钥，已停止打包。仅本地试用可设置 TEAMAGENT_ALLOW_UNSIGNED=1。')


def build(output: Path = DEFAULT_OUT, meta_path: Path = DEFAULT_META, python_exe: str = sys.executable, skip_ui: bool = False):
    if os.name != 'nt':
        raise RuntimeError('TeamAgent.exe 打包必须在 Windows 环境下运行')
    if not skip_ui:
        import build_studio_ui
        build_studio_ui.main()

    for name in BUNDLE_DATA:
        if not (CLIENT_DIR / name).is_file():
            raise FileNotFoundError(f'缺少客户端打包资源: {CLIENT_DIR / name}')

    sep = ';'
    with tempfile.TemporaryDirectory(prefix='teamagent-exe-build-') as tmp:
        tmp_path = Path(tmp)
        dist_dir = tmp_path / 'dist'
        work_dir = tmp_path / 'work'
        spec_dir = tmp_path / 'spec'
        cmd = [
            python_exe, '-m', 'PyInstaller',
            '--noconfirm',
            '--clean',
            '--onefile',
            '--windowed',
            '--name', 'TeamAgent',
            '--icon', str(CLIENT_DIR / 'teamagent.ico'),
            '--paths', str(CLIENT_DIR),
            '--distpath', str(dist_dir),
            '--workpath', str(work_dir),
            '--specpath', str(spec_dir),
            '--collect-submodules', 'webview',
            '--collect-data', 'webview',
            '--collect-binaries', 'webview',
            '--collect-submodules', 'clr_loader',
            '--collect-data', 'clr_loader',
            '--collect-binaries', 'clr_loader',
            '--collect-submodules', 'pythonnet',
            '--collect-data', 'pythonnet',
            '--collect-binaries', 'pythonnet',
            '--exclude-module', 'pytest',
            '--exclude-module', 'unittest',
            '--exclude-module', 'pip',
            '--exclude-module', 'numpy',
            '--exclude-module', 'pandas',
            '--exclude-module', 'scipy',
            '--exclude-module', 'matplotlib',
            '--exclude-module', 'PIL',
            '--exclude-module', 'playwright',
            '--exclude-module', 'flask',
            '--exclude-module', 'werkzeug',
            '--exclude-module', 'jinja2',
            '--exclude-module', 'pymysql',
            '--exclude-module', 'paramiko',
            '--exclude-module', 'cryptography',
            '--exclude-module', 'lxml',
            '--exclude-module', 'sqlalchemy',
            '--exclude-module', 'torch',
            '--exclude-module', 'cv2',
            '--exclude-module', 'PyInstaller',
            '--exclude-module', 'setuptools',
            '--exclude-module', 'pkg_resources',
            '--exclude-module', 'IPython',
            '--exclude-module', 'jupyter',
            '--exclude-module', 'PyQt5',
            '--exclude-module', 'PyQt6',
            '--exclude-module', 'PySide6',
            '--exclude-module', 'wx',
        ]
        for mod in HIDDEN_IMPORTS:
            cmd.extend(['--hidden-import', mod])
        for data_name in BUNDLE_DATA:
            cmd.extend(['--add-data', f'{CLIENT_DIR / data_name}{sep}.'])
        cmd.extend(['--add-data', f'{ROOT / "VERSION"}{sep}.'])
        import build_teamctl
        cmd.extend(['--add-data', f'{build_teamctl.build_exe(python_exe=python_exe)}{sep}.'])   # 桌面端首次打开时释放到用户目录
        build_file = Path(tmp) / 'BUILD' if 'tmp' in locals() else ROOT / 'hub' / '.BUILD'
        build_file.write_text(_git_build(), encoding='utf-8')
        cmd.extend(['--add-data', f'{build_file}{sep}.'])
        cmd.append(str(CLIENT_DIR / 'teamagent.py'))

        print('Building standalone TeamAgent.exe with PyInstaller...', flush=True)
        res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(
                f'PyInstaller 构建失败 (code {res.returncode}):\n{res.stdout[-2000:]}\n{res.stderr[-2000:]}'
            )

        built_exe = dist_dir / 'TeamAgent.exe'
        if not built_exe.is_file():
            raise RuntimeError('PyInstaller 未生成 TeamAgent.exe')

        # Smoke test: verify frozen executable runs and loads bundled assets
        # Note: --windowed suppresses stdout on Windows, so verify --check-design exits cleanly (code 0)
        verify = subprocess.run(
            [str(built_exe), '--check-design'],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if verify.returncode != 0:
            raise RuntimeError(f'TeamAgent.exe 自检失败 (code {verify.returncode}): {verify.stderr}')

        output.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = output.with_suffix('.exe.tmp')
        shutil.copy2(built_exe, tmp_out)
        os.replace(tmp_out, output)

    signed = _maybe_sign(output)
    digest = _sha256_file(output)
    size = output.stat().st_size
    version = _read_version()
    meta = {
        'version': version,
        'filename': output.name,
        'sha256': digest,
        'size': size,
        'built_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'package_type': 'exe',
        'build': _git_build(),
        'signed': signed,
    }
    if meta_path:
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(meta, ensure_ascii=False), flush=True)
    return meta


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUT)
    parser.add_argument('--meta', type=Path, default=DEFAULT_META)
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--skip-ui', action='store_true')
    args = parser.parse_args()
    build(args.output, args.meta, args.python, skip_ui=args.skip_ui)
