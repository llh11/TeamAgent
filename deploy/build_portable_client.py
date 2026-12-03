"""Build the credential-free Windows x64 ZIP from a redistributable Python runtime."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]

STARTUP = '''"""Entry point for the bundled Windows runtime when launched from Explorer."""
import os
from pathlib import Path
import subprocess
import sys

launcher = Path(sys.executable)
if launcher.name.casefold() == 'teamagent.exe':
    root = launcher.parent
    script = root / 'app' / 'teamagent.py'
    env = dict(os.environ, TEAMAGENT_PORTABLE='1', PYTHONNOUSERSITE='1',
               PATH=str(root) + os.pathsep + os.environ.get('PATH', ''))
    try:
        if os.environ.get('TEAMAGENT_VERIFY') == '1':
            check = "import tkinter, webview, clr, agent_studio, teamagent; assert agent_studio.UI.is_file(); tkinter.Tcl().eval('info library')"
            result = subprocess.run([str(root/'python.exe'), '-c', check],cwd=script.parent,env=env,
                                    capture_output=True,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise RuntimeError(result.stderr or f'Runtime exited with {result.returncode}')
        else:
            subprocess.Popen([str(root/'pythonw.exe'),str(script)],cwd=script.parent,env=env,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception as exc:
        if os.environ.get('TEAMAGENT_VERIFY') == '1':
            import traceback
            (root/'runtime-check-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
        else:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(exc), 'TeamAgent', 0x10)
        os._exit(1)
    os._exit(0)
'''


def build(python, dependencies, output):
    runtime = python.resolve().parent
    if not (runtime/'pythonw.exe').is_file():
        raise ValueError('必须提供可重新分发的 Windows x64 Python')
    if not (dependencies/'webview/__init__.py').is_file():
        raise ValueError('缺少已准备好的 pywebview 依赖目录')
    with tempfile.TemporaryDirectory(prefix='teamagent-portable-') as tmp:
        staging = Path(tmp)/'TeamAgent'
        dst = staging
        dst.mkdir(parents=True)
        for file in runtime.iterdir():
            if file.is_file() and (file.suffix in ('.dll','.exe','.txt') or file.name=='BUILD') and file.name!='python3t.dll':
                shutil.copy2(file,dst/file.name)
        for name in ('Lib','DLLs','tcl'):
            if (runtime/name).is_dir():
                shutil.copytree(runtime/name,dst/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','site-packages','test'))
        shutil.copytree(dependencies,dst/'Lib/site-packages',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        app = staging/'app'
        app.mkdir()
        for file in (ROOT/'client').iterdir():
            if file.is_file() and file.suffix in ('.py','.ico','.zip','.md'):
                shutil.copy2(file,app/file.name)
        pkg = ROOT/'client'/'teamagent_pkg'
        if pkg.is_dir():
            shutil.copytree(pkg, app/'teamagent_pkg', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        launcher = staging/'TeamAgent.exe'
        # Copy the signed CPython executable byte for byte. The portable runtime
        # enters the app via sitecustomize only for this specific filename.
        shutil.copy2(dst/'pythonw.exe',launcher)
        (dst/'Lib/sitecustomize.py').write_text(STARTUP,encoding='utf-8')
        import os
        result=subprocess.run([str(launcher)],env=dict(os.environ,TEAMAGENT_VERIFY='1',PYTHONNOUSERSITE='1'),timeout=30)
        if result.returncode:
            error=dst/'runtime-check-error.txt'
            message=error.read_text(encoding='utf-8') if error.is_file() else f'应用退出码 {result.returncode}'
            raise RuntimeError(message)
        output.parent.mkdir(parents=True,exist_ok=True)
        with ZipFile(output,'w',ZIP_DEFLATED,compresslevel=6) as archive:
            for file in sorted(staging.rglob('*')):
                if file.is_file() and '__pycache__' not in file.parts:
                    archive.write(file,file.relative_to(staging.parent))
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python',type=Path,required=True)
    parser.add_argument('--dependencies',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    print(build(args.python,args.dependencies,args.output))
