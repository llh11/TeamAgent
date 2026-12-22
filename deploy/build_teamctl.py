"""打包命令行：hub/teamctl.pyz（macOS / Linux / 任何有 Python 的电脑）和 hub/teamctl.exe（Windows，单文件，无需 Python）。"""
import argparse
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / 'client'
FILES = {'teamctl.py': CLIENT / 'teamctl.py', 'teamctl_agents.py': CLIENT / 'teamctl_agents.py', '__main__.py': CLIENT / 'teamctl_main.py',
         'VERSION': ROOT / 'VERSION'}


def pyz_bytes():
    """固定时间戳和顺序：内容不变则哈希不变，已安装的电脑不会反复更新。"""
    buf = io.BytesIO()
    buf.write(b'#!/usr/bin/env python3\n')
    with zipfile.ZipFile(buf, 'a', zipfile.ZIP_DEFLATED) as z:
        for name, path in sorted(FILES.items()):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, path.read_bytes().replace(b'\r\n', b'\n'))
    return buf.getvalue()


def build_pyz(out=ROOT / 'hub/teamctl.pyz'):
    out.write_bytes(pyz_bytes())
    subprocess.run([sys.executable, str(out), '--version'], check=True, capture_output=True)
    return out


def build_exe(out=ROOT / 'hub/teamctl.exe', python_exe=sys.executable):
    if os.name != 'nt':
        raise RuntimeError('teamctl.exe 需要在 Windows 上打包')
    with tempfile.TemporaryDirectory(prefix='teamctl-build-') as tmp:
        subprocess.run([python_exe, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--console', '--name', 'teamctl',
                        '--icon', str(CLIENT / 'teamagent.ico'), '--paths', str(CLIENT), '--hidden-import', 'teamctl_agents',
                        '--exclude-module', 'tkinter', '--exclude-module', 'unittest', '--exclude-module', 'agent_design', '--exclude-module', 'teamagent_pkg',
                        '--add-data', f'{ROOT / "VERSION"};.', '--distpath', tmp + '/dist', '--workpath', tmp + '/work', '--specpath', tmp,
                        str(CLIENT / 'teamctl_main.py')], check=True, capture_output=True)
        built = Path(tmp) / 'dist/teamctl.exe'
        subprocess.run([str(built), '--version'], check=True, capture_output=True)
        shutil.copy2(built, out)
    from build_client_exe import _maybe_sign
    _maybe_sign(out)
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pyz-only', action='store_true')
    a = p.parse_args()
    print(build_pyz())
    if not a.pyz_only:
        print(build_exe())
