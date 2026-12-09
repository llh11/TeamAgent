"""第 28 步：旧 IP 入口收口、/health 带版本且不泄密、客户端旧配置迁移、制品扫描。"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT / 'client')]

import app, store  # noqa: E402
import teamctl  # noqa: E402
import artifact_guard  # noqa: E402

VERSION_KEYS = ('version', 'release', 'git_commit', 'client_exe_sha256')
SENSITIVE_MARKERS = ('SECRET', 'password', 'mysql://', '/www/', 'internal-host', 'token')


class HubHealthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.hub_dir = Path(self.tmp.name, '20261209-120000-abc123', 'hub')
        self.hub_dir.mkdir(parents=True)
        (self.hub_dir / 'build_info.json').write_text(json.dumps({
            'version': '9.9.9', 'git_commit': 'deadbee', 'built_at': '2026-12-09T00:00:00Z',
            'release': '20261209-120000-abc123',
            'secret_key': 'SECRET-should-not-leak', 'db_url': 'mysql://u:password@internal-host/db',
            'path': '/www/wwwroot/x'}), encoding='utf-8')
        for obj, key, val in [
            (store, 'STORAGE', self.tmp.name),
            (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
            (store, '_ready', False),
            (store, '_tenant_ready', set()),
            (app, 'HERE', str(self.hub_dir)),
        ]:
            p = patch.object(obj, key, val)
            p.start()
            self.addCleanup(p.stop)
        app._CLIENT_RELEASE_CACHE.update(sig=None, info=None)
        p = patch.dict(app.app.config, TESTING=True)
        p.start()
        self.addCleanup(p.stop)
        self.c = app.app.test_client()

    def _assert_no_leak(self, body):
        text = json.dumps(body)
        for marker in SENSITIVE_MARKERS:
            self.assertNotIn(marker, text)
        self.assertNotIn('secret_key', body)
        self.assertNotIn('db_url', body)
        self.assertNotIn('path', body)

    def test_health_returns_version_fields(self):
        with patch.object(store, 'row', return_value={'1': 1}),                 patch.object(store.mysql_backend, 'database_name', return_value='teamagent_test'):
            r = self.c.get('/health')
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertTrue(body['ok'])
        for k in VERSION_KEYS:
            self.assertIn(k, body)
        self.assertEqual(body['version'], '9.9.9')
        self.assertEqual(body['git_commit'], 'deadbee')
        self.assertEqual(body['release'], '20261209-120000-abc123')
        self._assert_no_leak(body)

    def test_health_db_down_returns_503_with_version(self):
        with patch.object(store, 'row', side_effect=OSError('db down at internal-host')):
            r = self.c.get('/health')
        self.assertEqual(r.status_code, 503)
        body = r.get_json()
        self.assertFalse(body['ok'])
        self.assertEqual(body['version'], '9.9.9')
        self.assertEqual(body['git_commit'], 'deadbee')
        self._assert_no_leak(body)

    def test_release_falls_back_to_release_dir_name(self):
        (self.hub_dir / 'build_info.json').write_text(json.dumps({'version': '1.0.0'}), encoding='utf-8')
        with patch.object(store, 'row', return_value={'1': 1}),                 patch.object(store.mysql_backend, 'database_name', return_value='teamagent_test'):
            body = self.c.get('/health').get_json()
        self.assertEqual(body['release'], '20261209-120000-abc123')

    def test_legacy_ip_only_health_allowed(self):
        for host in ('199.7.140.112', '199.7.140.33'):
            base = f'http://{host}:8024'
            self.assertIn(self.c.get('/health', base_url=base).status_code, (200, 503))
            api = self.c.get('/api/surface', base_url=base)
            self.assertEqual(api.status_code, 410)
            self.assertTrue(api.headers['Location'].startswith('https://www.teamagents.top'))
            page = self.c.get('/app', base_url=base, headers={'Accept': 'text/html'})
            self.assertEqual(page.status_code, 301)
            self.assertTrue(page.headers['Location'].startswith('https://www.teamagents.top/app'))


class RelayHealthTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('relay_main_step28', str(ROOT / 'relay' / 'main.py'))
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        relay_dir = Path(self.tmp.name, '20261209-120000-abc123', 'relay')
        relay_dir.mkdir(parents=True)
        (relay_dir / 'build_info.json').write_text(json.dumps({
            'version': '9.9.9', 'git_commit': 'deadbee', 'upstream_key': 'SECRET-key'}), encoding='utf-8')
        p = patch.object(self.mod, 'HERE', str(relay_dir))
        p.start()
        self.addCleanup(p.stop)
        from fastapi.testclient import TestClient
        self.c = TestClient(self.mod.app)

    def test_relay_health_ok_and_down(self):
        with patch.object(self.mod, '_db_count', return_value=0):
            r = self.c.get('/health')
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body['version'], body['git_commit'], body['release']), ('9.9.9', 'deadbee', '20261209-120000-abc123'))
        self.assertNotIn('SECRET', json.dumps(body))
        with patch.object(self.mod, '_db_count', side_effect=RuntimeError('down')):
            r = self.c.get('/health')
        self.assertEqual(r.status_code, 503)
        self.assertFalse(r.json()['ok'])
        self.assertEqual(r.json()['version'], '9.9.9')


class TeamctlLegacyMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        home = os.path.join(self.tmp.name, '.teamhub')
        os.makedirs(home)
        for key, val in (('HOME', home), ('CFG', os.path.join(home, 'config.json'))):
            p = patch.object(teamctl, key, val)
            p.start()
            self.addCleanup(p.stop)

    def _load(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cfg = teamctl.load()
        return cfg, err.getvalue()

    def test_legacy_ip_migrated_once_with_single_notice(self):
        teamctl.save({'hub': 'http://199.7.140.112:8024', 'relay_url': 'http://199.7.140.33:8025/v1', 'token': 'tm_x'})
        cfg, err = self._load()
        self.assertEqual(cfg['hub'], 'https://www.teamagents.top')
        self.assertEqual(cfg['relay_url'], 'https://www.teamagents.top/relay/v1')
        self.assertIn('旧服务地址已停用', err)
        with open(teamctl.CFG, encoding='utf-8') as fh:
            saved = json.load(fh)
        self.assertEqual(saved['hub'], 'https://www.teamagents.top')
        cfg, err = self._load()
        self.assertEqual(err, '')
        # 再次写入旧地址（例如手工恢复备份）也只提示一次
        saved['hub'] = 'http://199.7.140.112:8024'
        teamctl.save(saved)
        cfg, err = self._load()
        self.assertEqual(cfg['hub'], 'https://www.teamagents.top')
        self.assertEqual(err, '')

    def test_user_custom_hub_preserved(self):
        teamctl.save({'hub': 'https://hub.example.test', 'token': 'tm_x'})
        cfg, err = self._load()
        self.assertEqual(cfg['hub'], 'https://hub.example.test')
        self.assertNotIn('legacy_ip_migrated', cfg)
        self.assertEqual(err, '')

    def test_runtime_code_has_no_legacy_ip_endpoint(self):
        allowed = {'client/teamctl.py', 'hub/app.py', 'shared/cpclient.py', 'hub/web/app.js', 'hub/web/app-core-bundle.js'}
        for sub in ('client', 'hub', 'relay', 'shared'):
            for p in (ROOT / sub).rglob('*'):
                if p.suffix not in ('.py', '.js') or 'node_modules' in p.parts or '__pycache__' in p.parts:
                    continue
                rel = p.relative_to(ROOT).as_posix()
                text = p.read_text(encoding='utf-8', errors='ignore')
                if rel in allowed:
                    self.assertNotIn('http://199.7.140', text.replace("'http://'+host", ''), rel)
                    continue
                self.assertNotIn('199.7.140.112', text, rel)
                self.assertNotIn('199.7.140.33', text, rel)


class ArtifactGuardTests(unittest.TestCase):
    def test_credentials_and_archives_blocked(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('hub/team_credentials.json', '{}')
            z.writestr('hub/old.7z', b'x')
            z.writestr('hub/项目协作中台.zip', b'x')
            z.writestr('hub/app.py', 'print(1)')
        violations = '\n'.join(artifact_guard.scan_zip_bytes(buf.getvalue(), allowed_top_dirs={'hub'}, check_nested=False))
        for name in ('team_credentials.json', 'old.7z', '项目协作中台.zip'):
            self.assertIn(name, violations)
        self.assertNotIn('app.py', violations)

    def test_gitignore_covers_credentials_and_archives(self):
        text = (ROOT / '.gitignore').read_text(encoding='utf-8')
        for pat in ('deploy/team_credentials.json', '*.zip', '*.7z'):
            self.assertIn(pat, text)


if __name__ == '__main__':
    unittest.main()
