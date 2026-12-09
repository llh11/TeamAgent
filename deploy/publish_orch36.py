# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""发布 36: 任务编排(串行/并行、关键路径)、前提约定、人员任务 Agent 代办(与人工上传并行)、桌面待办提醒窗, 到 hub :8024。

默认只做预检(dry run): 跑相关测试 → 重建 Studio 界面包并同步共享前端 → 打包 → 与线上逐文件比对, 不改动线上。
加 --publish 才会备份并部署; 部署后核对 /health、客户端清单哈希、新增静态文件与接口路由。
CloudPivot 密钥读 CP_KEY 环境变量, 没有则读 deploy/config.json。
线上比对: 有 SSH 密钥时比对服务器上当前版本的全部文件; 没有时比对公开的客户端清单和网页静态文件,
出现本次改动范围以外的差异就停止, 先人工核对。
hub 数据在站点 storage 中, 部署不会覆盖; 旧库启动时自动补列(contracts 表、tasks.hard_deps/contract_used、
human_tasks.deps/wait_tasks/est_min/agent_*、human_submissions.origin)。CloudPivot 保留上一版本可回滚。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / 'backups/20261114/orch36-release'
LAST = HERE / 'backups/20261110/fix35-release/published.json'
sys.path[:0] = [str(ROOT / 'shared'), str(HERE)]
from backup_remote import remote  # noqa: E402
from backup_hub_full import SOURCE  # noqa: E402
from cpclient import CP, make_zip  # noqa: E402
from deploy_all import collect  # noqa: E402
from deploycheck import prepare_python_package  # noqa: E402
import build_studio_ui  # noqa: E402

HUB = 'http://199.7.140.112:8024'
TAG = 'orch36'
PREVIOUS = OUT / 'published.json'
EXPECTED = json.loads((PREVIOUS if PREVIOUS.is_file() else LAST).read_text(encoding='utf-8'))['version']
LIVE = """import pathlib,hashlib,json
root=pathlib.Path('/www/wwwroot/199.7.140.33/hub/current').resolve(strict=True)
assert root.name.split('_')[1]==EXPECTED,'Unexpected live release: '+root.name
files={str(p.relative_to(root)).replace('\\\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and not any(x in p.relative_to(root).parts for x in ('.venv','__pycache__')) and p.suffix!='.pyc'}
print(json.dumps({'release':str(root),'files':files}))
""".replace('EXPECTED', repr(EXPECTED))

# 本次改动范围。线上与本地的差异超出这些文件时停止发布, 避免把别处未发布的改动一并带上线。
CLIENT_CHANGES = {'teamagent.py', 'teamctl.py', 'agent_studio.py', 'agent-studio.ui.zip'}
WEB_CHANGES = {'/s/app.js', '/s/index.html', '/s/workspace.js', '/s/human-views.js', '/s/human-views.css',
               '/s/orchestration.js', '/s/orchestration-views.js', '/s/orchestration-views.css', '/manual', '/skill/teamctl/SKILL.md'}
HUB_CHANGES = {'app.py', 'orchestration.py', 'tasks.py', 'humans.py', 'planner.py', 'dispatch.py', 'store.py', 'AGENTS.md',
               'skill/teamctl/SKILL.md', 'client_dist.zip'} | {'web' + u[2:] for u in WEB_CHANGES if u.startswith('/s/')}
TESTS = ['tests.test_orchestration', 'tests.test_humans', 'tests.test_recovery_planning', 'tests.test_paper_work', 'tests.test_agent_studio']


def preflight():
    """发布前: 相关测试必须通过; 重建 Studio 界面包, 同时把共享前端同步到 hub/web。"""
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    r = subprocess.run([sys.executable, '-m', 'unittest', *TESTS], cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
    tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
    assert r.returncode == 0, '相关测试未通过，停止发布：\n' + (r.stdout + r.stderr)[-3000:]
    build_studio_ui.main()
    return ' / '.join(tail)


def build():
    extra = {'shared/' + p.name: p.read_bytes() for p in (ROOT / 'shared').glob('*.py')}
    extra['client_dist.zip'] = make_zip(collect(str(ROOT / 'client')))
    files, _ = prepare_python_package(collect(str(ROOT / 'hub'), extra))
    return files


def get(path, timeout=20):
    try:
        with urllib.request.urlopen(HUB + path, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def http_compare():
    """没有 SSH 密钥时: 比对公开的客户端清单与网页静态文件。线上不存在(404)的文件记为新增。"""
    manifest = json.loads(get('/client/manifest')[1])['files']
    client = {n: hashlib.sha256((ROOT / 'client' / n).read_bytes()).hexdigest() for n in manifest}
    client_changed = sorted(n for n in manifest if client[n] != manifest[n])
    public = [('/s/' + p.name, p) for p in sorted((ROOT / 'hub/web').iterdir()) if p.is_file()]
    public += [('/manual', ROOT / 'hub/AGENTS.md'), ('/skill/teamctl/SKILL.md', ROOT / 'hub/skill/teamctl/SKILL.md')]
    hub_changed, hub_new = [], []
    for url, path in public:
        code, body = get(url)
        if code == 404:
            hub_new.append(url)
        elif hashlib.sha256(body).digest() != hashlib.sha256(path.read_bytes()).digest():
            hub_changed.append(url)
    return dict(mode='http (no ssh key)', client_changed=client_changed, public_hub_changed=sorted(hub_changed),
                public_hub_new=sorted(hub_new), public_hub_checked=len(public))


def verify_live():
    """部署后核对: 服务在线、客户端清单与本地一致、新增静态文件可访问、新接口已注册(未登录应返回 401 而不是 404)。"""
    checks = {}
    for _ in range(12):
        code, _body = get('/health')
        if code == 200:
            break
        time.sleep(5)
    checks['health'] = code
    manifest = json.loads(get('/client/manifest')[1])['files']
    checks['client_mismatch'] = sorted(n for n in CLIENT_CHANGES if manifest.get(n) != hashlib.sha256((ROOT / 'client' / n).read_bytes()).hexdigest())
    checks['static'] = {u: get(u)[0] for u in ('/s/orchestration-views.js', '/s/orchestration-views.css', '/s/orchestration.js')}
    checks['routes'] = {p: get(p)[0] for p in ('/api/orchestration', '/api/me/todo', '/api/contracts')}
    checks['ok'] = (checks['health'] == 200 and not checks['client_mismatch'] and all(c == 200 for c in checks['static'].values())
                    and all(c == 401 for c in checks['routes'].values()))
    return checks


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tests = preflight()
    files = build()
    ssh = Path(remote.__globals__['SSH'][2]).is_file()
    if ssh:
        live = json.loads(remote(LIVE))
        local = {k.replace('\\', '/'): hashlib.sha256(v).hexdigest() for k, v in files.items()}
        changed = sorted(k for k in local if live['files'].get(k) != local[k])
        removed = sorted(k for k in live['files'] if k not in local and not k.startswith(('storage/', '.')))
        unexpected = sorted(k for k in changed if k not in HUB_CHANGES)
        report = {'mode': 'ssh', 'tests': tests, 'live': live['release'], 'changed': changed, 'missing_locally': removed, 'unexpected': unexpected}
    else:
        diff = http_compare()
        unexpected = sorted(set(diff['client_changed']) - CLIENT_CHANGES) + sorted(set(diff['public_hub_changed'] + diff['public_hub_new']) - WEB_CHANGES)
        report = dict(diff, tests=tests, unexpected=unexpected)
        changed = sorted(set(diff['public_hub_changed'] + diff['public_hub_new'] + ['client_dist.zip'])) + ['hub python (未通过 HTTP 比对)']
    print(json.dumps(report, ensure_ascii=False, indent=1))
    (OUT / 'dry-run.json').write_text(json.dumps(dict(report, ts=time.time()), ensure_ascii=False, indent=2), encoding='utf-8')
    assert not unexpected, '线上与本地的差异超出本次改动范围，先人工核对：' + '、'.join(unexpected)
    if '--publish' not in sys.argv:
        print('预检通过。确认无误后加 --publish 发布。')
        return
    cp = CP(os.environ.get('CP_KEY') or json.loads((HERE / 'config.json').read_text(encoding='utf-8'))['cloudpivot_key'], timeout=240)
    assert cp.verify(), 'CloudPivot authentication failed'
    hub = next(s for s in cp.sites() if s['name'] == 'hub')
    assert (hub['id'], hub['port'], hub['runtime']) == (55, 8024, 'python'), 'Unexpected site'
    backup = json.loads(remote(SOURCE, timeout=180)) if ssh else {'backup': None, 'release': hub.get('current_version')}
    (OUT / 'full-backup.json').write_text(json.dumps(backup, indent=2), encoding='utf-8')
    version = time.strftime('%m%d.%H%M%S') + '.' + TAG
    package = make_zip(files)
    ok, response = cp.deploy_package('hub', package, version, 'python')
    result = dict(ok=ok, version=version, site_id=55, port=8024, backup=backup['backup'], previous_release=backup['release'], changed=changed,
                  package_sha256=hashlib.sha256(package).hexdigest(), verified_url=response.get('verified_url'), message=response.get('message'))
    if ok:
        result['verify'] = verify_live()
    (OUT / 'published.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=1))
    assert ok, 'Hub release failed: ' + str(response)[:300]
    assert result['verify']['ok'], '已部署，但发布后核对未通过，请查看 published.json 的 verify 字段；需要时在云枢回滚到 ' + str(backup['release'])


if __name__ == '__main__':
    main()
