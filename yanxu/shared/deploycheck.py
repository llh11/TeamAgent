"""Validate Python archives and adapt the legacy `python app.py` factory layout."""
import ast
import json
import re


def prepare_python_package(files):
    files = dict(files)
    notes = []
    for path, data in files.items():
        if path.endswith(".py"):
            try:
                ast.parse(data, filename=path)
            except SyntaxError as e:
                raise ValueError(f"{path}:{e.lineno} Python 语法错误: {e.msg}") from e
    if "requirements.txt" not in files:
        raise ValueError("仓库根目录缺少 requirements.txt")
    try:
        cfg = json.loads(files.get("cloudpivot.json", b"{}"))
    except (ValueError, UnicodeError) as e:
        raise ValueError("cloudpivot.json 不是合法 JSON") from e
    if not isinstance(cfg, dict):
        raise ValueError("cloudpivot.json 必须是 JSON 对象")
    py = cfg.get("python")
    if py is None:
        if "app.py" not in files:
            raise ValueError("请在 cloudpivot.json.python 中设置 type、entrypoint、requirements 和 health_path")
        tree = ast.parse(files["app.py"])
        top = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        exports = exported(tree)
        if "app" in exports:
            entry = "app:app"
        elif "create_app" in top:
            if "_cloudpivot_entry.py" in files:
                raise ValueError("_cloudpivot_entry.py 为部署适配保留文件，请配置显式 Python 入口")
            files["_cloudpivot_entry.py"] = (
                'import os\n'
                'if os.environ.get("CLOUDPIVOT_STORAGE"):\n'
                '    os.environ.setdefault("DATA_DIR", os.environ["CLOUDPIVOT_STORAGE"])\n'
                'from app import create_app\napp = create_app()\n').encode()
            entry = "_cloudpivot_entry:app"
            notes.append("已将 create_app() 工厂适配为 WSGI 入口，并映射持久存储 DATA_DIR")
        else:
            raise ValueError("app.py 未导出模块级 app。请添加 app = create_app()，或设置有效 entrypoint")
        py = dict(type="wsgi", entrypoint=entry, workers=1, requirements="requirements.txt",
                  health_path=cfg.get("health") or "/health")
        cfg["python"] = py
        files["cloudpivot.json"] = json.dumps(cfg, ensure_ascii=False, indent=2).encode()
        notes.append("已将旧 start/health 配置适配为云枢 python 配置")
    if not isinstance(py, dict) or py.get("type", "wsgi") not in ("wsgi", "asgi"):
        raise ValueError("python.type 只能为 wsgi 或 asgi")
    entry = py.get("entrypoint", "app:app")
    if not isinstance(entry, str) or not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*", entry, re.ASCII):
        raise ValueError("entrypoint 必须是 module:app，例如 app:app 或 main:app")
    module, attr = entry.split(":")
    path = module.replace(".", "/") + ".py"
    if path not in files:
        path = module.replace(".", "/") + "/__init__.py"
    if path not in files:
        raise ValueError(f"部署入口模块不存在: {module}")
    if attr not in exported(ast.parse(files[path])):
        raise ValueError(f"{path} 未在模块级导出 {attr}，不能仅在 if __name__ == '__main__' 中创建应用")
    req = py.get("requirements", "requirements.txt")
    if req not in files:
        raise ValueError(f"依赖清单不存在: {req}")
    return files, notes


def exported(tree):
    names = set()
    for n in tree.body:
        if isinstance(n, ast.Assign):
            names.update(t.id for t in n.targets if isinstance(t, ast.Name))
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            names.add(n.target.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            names.update(a.asname or a.name.split(".")[0] for a in n.names)
    return names
