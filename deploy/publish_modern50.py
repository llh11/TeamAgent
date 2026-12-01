"""Preflight, publish, and verify the modern harness + AI-Native paper + cloud scheduling + Forge 2.0 release."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / 'shared'), str(HERE)]
import build_studio_ui
import publish_orch36 as flow
from cpclient import CPError


class ReleaseCP(flow.CP):
    def _request(self, path, data, method, content_type):
        retry = path in {'auth-verify.php', 'sites.php', 'upload-chunk.php'}
        for attempt in range(4):
            try:
                return super()._request(path, data, method, content_type)
            except CPError:
                if not retry or attempt == 3:
                    raise
                print(f'云枢网关暂不可用，重试 {path}', flush=True)
                time.sleep(2 ** (attempt + 1))

PORTABLE_SRC = HERE / 'backups/20261117/portable49-release/TeamAgent-Windows-x64.zip'
PORTABLE = 'TeamAgent-Windows-x64.zip'


def refresh_portable_zip(src_zip: Path) -> bytes:
    """保留便携版内嵌 Python 运行时，将 TeamAgent/app/ 同步更新为当前 client/ 源码。"""
    import io
    from zipfile import ZIP_DEFLATED, ZipFile
    client_dir = ROOT / 'client'
    fresh = {f.name: f.read_bytes() for f in client_dir.iterdir()
             if f.is_file() and f.suffix in ('.py', '.ico', '.zip', '.md')}
    buf = io.BytesIO()
    with ZipFile(src_zip, 'r') as zin, ZipFile(buf, 'w', ZIP_DEFLATED, compresslevel=6) as zout:
        written_app = set()
        for info in zin.infolist():
            name = info.filename
            if name.startswith('TeamAgent/app/'):
                rel = name[len('TeamAgent/app/'):]
                if rel in fresh:
                    zout.writestr(name, fresh[rel])
                    written_app.add(rel)
                    continue
            zout.writestr(info, zin.read(name))
        for rel, data in sorted(fresh.items()):
            if rel not in written_app:
                zout.writestr('TeamAgent/app/' + rel, data)
    return buf.getvalue()


def verify_live(cp, expected_version, expected_manifest):
    hub = next(s for s in cp.sites() if s['name'] == 'hub')
    assert hub['current_version'] == expected_version, (hub['current_version'], expected_version)
    health_code = 0
    for _ in range(12):
        health_code, data = flow.get('/health')
        if health_code == 200 and json.loads(data).get('ok'):
            break
        time.sleep(3)
    assert health_code == 200, f'/health returned {health_code}'
    live_manifest = json.loads(flow.get('/client/manifest')[1])['files']
    mismatches = [k for k, v in expected_manifest.items() if live_manifest.get(k) != v]
    assert not mismatches, f'client manifest mismatch: {mismatches}'
    ocr_code, _ = flow.get('/s/ocr/tesseract.min.js')
    assert ocr_code == 404, f'OCR should be removed (expected 404, got {ocr_code})'
    sched_code, sched_body = flow.get('/s/schedules.js')
    assert sched_code == 200 and b'scheduleOCR' not in sched_body
    paper_code, paper_body = flow.get('/s/paper-views.js')
    assert paper_code == 200 and b'ref-verify-all' in paper_body
    app_css_code, _ = flow.get('/s/app-bundle.css')
    feat_css_code, _ = flow.get('/s/features-bundle.css')
    assert app_css_code == 200 and feat_css_code == 200
    req = urllib.request.Request(flow.HUB + '/api/papers/1/refs/verify-all', data=b'{}', method='POST',
                                 headers={'Content-Type': 'application/json'})
    try:
        urllib.request.urlopen(req, timeout=15)
        verify_all_code = 200
    except urllib.error.HTTPError as e:
        verify_all_code = e.code
    assert verify_all_code == 401, f'/api/papers/1/refs/verify-all expected 401 unauth, got {verify_all_code}'
    return {
        'health': health_code,
        'ocr_removed_404': ocr_code,
        'schedules_js': sched_code,
        'paper_views_js': paper_code,
        'app_bundle_css': app_css_code,
        'features_bundle_css': feat_css_code,
        'refs_verify_all_route': verify_all_code,
        'client_manifest_files': len(live_manifest),
        'teamagent_sha256': live_manifest.get('teamagent.py', '')[:12],
        'teamctl_sha256': live_manifest.get('teamctl.py', '')[:12],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()

    build_studio_ui.main()
    files = flow.build()
    if PORTABLE_SRC.is_file():
        files[PORTABLE] = refresh_portable_zip(PORTABLE_SRC)
    package = flow.make_zip(files)
    expected_manifest = {
        n: hashlib.sha256((ROOT / 'client' / n).read_bytes()).hexdigest()
        for n in ('teamagent.ico', 'forge_engine.py', 'forge_runtime.py', 'agent_design.py',
                  'frontend-design.skill.zip', 'agent_knowledge.py', 'design-library.zip',
                  'agent_memory.py', 'agent_local.py', 'agent_browser.py', 'agent_studio.py',
                  'agent-studio.ui.zip', 'THIRD_PARTY_NOTICES.md', 'teamctl.py', 'teamagent.py')
        if (ROOT / 'client' / n).is_file()
    }
    print(json.dumps({'package_bytes': len(package), 'file_count': len(files),
                      'teamagent_sha256': expected_manifest['teamagent.py'][:12]}, ensure_ascii=False), flush=True)
    if not args.publish:
        return

    config = json.loads((HERE / 'config.json').read_text(encoding='utf-8'))
    cp = ReleaseCP(os.environ.get('CP_KEY') or config['cloudpivot_key'], timeout=240)
    assert cp.verify(), '云枢令牌校验失败'
    hub = next(s for s in cp.sites() if s['name'] == 'hub')
    assert (hub['id'], hub['port'], hub['runtime']) == (55, 8024, 'python'), hub
    prev_version = hub['current_version']

    now = datetime.now(timezone(timedelta(hours=8)))
    version = now.strftime('%m%d.%H%M%S') + '.modern50'
    deployed, response = cp.deploy_package('hub', package, version, 'python')
    assert deployed, response.get('message')

    checks = verify_live(cp, version, expected_manifest)
    report = {
        'version': version,
        'previous_release': prev_version,
        'verified_url': response.get('verified_url'),
        'checks': checks,
    }
    out_dir = HERE / 'backups' / now.strftime('%Y%m%d') / 'modern50-release'
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'published.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
