"""Preflight and publish the member MCP to the existing CloudPivot hub."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.request

import publish_orch36 as flow
from cpclient import CPError
from publish_fastdraft48 import compare
from verify_accounts_live import call, client

PREVIOUS = flow.HERE / 'backups/20261117/portable49-release'
PORTABLE = 'TeamAgent-Windows-x64.zip'
WEB = {'/s/index.html', '/s/admin.js', '/s/workspace.js'}
TESTS = ['tests.test_member_mcp', 'tests.test_accounts_chat', 'tests.test_login_isolation',
         'tests.test_humans', 'tests.test_research_projects', 'tests.test_papers',
         'tests.test_recovery_planning', 'tests.test_security_review']


class ReleaseCP(flow.CP):
    def _request(self, path, data, method, content_type):
        # Retry reads and the same upload chunk. Completing an upload and
        # switching the live version remain single-attempt operations.
        retry = path in {'auth-verify.php', 'sites.php', 'upload-chunk.php'}
        for attempt in range(4):
            try:
                return super()._request(path, data, method, content_type)
            except CPError:
                if not retry or attempt == 3:
                    raise
                print(f'云枢网关暂不可用，重试 {path}', flush=True)
                time.sleep(2 ** (attempt + 1))


def rpc(token, method, params=None, http=200, notification=False):
    body = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
    if not notification:
        body['id'] = 1
    if not notification:
        return call(client(), '/mcp', body, token, expected=http)
    req = urllib.request.Request(flow.HUB + '/mcp', data=json.dumps(body).encode(),
                                 headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
                                          'Accept': 'application/json, text/event-stream'})
    with urllib.request.urlopen(req, timeout=30) as response:
        assert response.status == 202 and response.read() == b''


def tool(token, name, expected=200, **args):
    reply = rpc(token, 'tools/call', {'name': name, 'arguments': args})
    result = reply['result']['structuredContent']
    assert result['status'] == expected, (name, result['status'], result['data'].get('error'))
    return result['data']


def test_login(stack):
    c = client()
    creds = {'username': 'mcp_qa_' + secrets.token_hex(6), 'name': 'MCP 验收', 'password': secrets.token_urlsafe(24)}
    call(c, '/api/accounts/register', creds)
    stack.callback(call, c, '/api/accounts/delete', {'confirm': creds['username'], 'password': creds['password']})
    return c


def smoke():
    from contextlib import ExitStack
    from playwright.sync_api import sync_playwright

    rpc(None, 'tools/list', http=401)
    with ExitStack() as stack:
        owner = test_login(stack)
        worker = test_login(stack)
        team = call(owner, '/api/accounts/teams', {'name': 'MCP 发布验收', 'kind': 'research'})
        owner_member = team['token']
        invite = call(owner, '/api/team/invitations', {'label': 'MCP 验收成员'}, owner_member)
        worker_member = call(worker, '/api/accounts/join', {'code': invite['code']})['token']
        owner_token = call(owner, '/api/me/mcp-token', {'action': 'generate'}, owner_member)['token']
        worker_token = call(worker, '/api/me/mcp-token', {'action': 'generate'}, worker_member)['token']
        init = rpc(worker_token, 'initialize', {'protocolVersion': '2025-11-25'})['result']
        assert init['protocolVersion'] == '2025-11-25'
        rpc(worker_token, 'notifications/initialized', notification=True)
        names = {item['name'] for item in rpc(worker_token, 'tools/list')['result']['tools']}
        assert {'submit_code', 'submit_deliverable', 'submit_section'} <= names
        identity = tool(worker_token, 'whoami')
        assert identity['team']['id'] == team['team_id'] and identity['member']['role'] == 'member'
        mid = identity['member']['id']
        tool(worker_token, 'call_team_api', 403, method='POST', path='/api/team', body={'name': '应拒绝'})

        def create_task(title, mode, files=0):
            return tool(owner_token, 'call_team_api', method='POST', path='/api/human/tasks',
                        body={'title': title, 'assignee': mid, 'criteria': ['结果可核对'],
                              'execution_mode': mode, 'need_files': files})['task_id']

        # A neutral title keeps the live scheduler from auto-delegating this
        # fixture before we can exercise the explicit delegation tool.
        delegated = create_task('代码自测样例', 'auto')
        agent = tool(worker_token, 'call_team_api', method='POST', path=f'/api/human/tasks/{delegated}/agent',
                     body={'owns': ['qa/']})
        tid = agent['agent_task']
        tool(worker_token, 'start_task', task_id=tid)
        code = base64.b64encode(b'print("MCP release verification")\n').decode()
        pushed = tool(worker_token, 'submit_code', task_id=tid, message='验证代码提交',
                      files=[{'path': 'qa/check.py', 'base_rev': 0, 'content_b64': code}])
        assert len(pushed['accepted']) == 1
        assert tool(worker_token, 'read_repo_file', path='qa/check.py')['file']['content_b64'] == code
        tool(worker_token, 'report_task', task_id=tid, status='done')

        human = create_task('人工验收结果', 'human', files=1)
        asset = tool(worker_token, 'upload_asset', filename='mcp-check.txt', content_b64=code)['assets'][0]['id']
        submitted = tool(worker_token, 'submit_deliverable', task_id=human, note='已核对全部验收项，结果记录在附件中',
                         assets=[asset], checks=[{'done': True}])['submission_id']
        tool(worker_token, 'review_deliverable', 403, submission_id=submitted, decision='approve',
             items=[{'pass': True}])
        tool(owner_token, 'review_deliverable', submission_id=submitted, decision='approve', items=[{'pass': True}])

        paper = tool(owner_token, 'list_papers')['papers'][0]['id']
        section = tool(owner_token, 'call_team_api', method='POST', path=f'/api/papers/{paper}/sections',
                       body={'title': '验收章节', 'owner': mid, 'mode': 'human'})['section_id']
        tool(worker_token, 'save_section', section_id=section, base_rev=0,
             content='本文记录协作提交的验收过程与结果。系统检查成员身份、项目范围、附件内容和业务审核规则。')
        tool(worker_token, 'submit_section', section_id=section)
        tool(owner_token, 'review_section', section_id=section, decision='approve')

        # Exercise the real page with a disposable token-only membership session.
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch()
        stack.callback(browser.close)
        page = browser.new_page(viewport={'width': 390, 'height': 844})
        page.add_init_script("(token => {localStorage.setItem('tm_token',token);"
                             "localStorage.setItem('tm_entry','token');})(" + json.dumps(worker_member) + ")")
        page.goto(flow.HUB + '/app')
        page.locator('button[data-tool=connection]').click()
        page.locator('#mcp_generate').click()
        visible = page.locator('#mcp_value')
        visible.wait_for()
        team_token = visible.input_value()
        assert team_token.startswith('mcp_' + team['team_id'] + '_')
        assert page.locator('#mcp_url').input_value() == flow.HUB + '/mcp'
        assert tool(team_token, 'whoami')['member']['id'] == mid
        page.once('dialog', lambda dialog: dialog.accept())
        page.locator('#mcp_revoke').click()
        visible.wait_for(state='hidden')
        rpc(team_token, 'tools/list', http=401)

        call(worker, '/api/me/mcp-token', {'action': 'revoke'}, worker_member)
        rpc(worker_token, 'tools/list', http=401)
        return {'protocol': init['protocolVersion'], 'tools': len(names), 'identity_and_permissions': True,
                'code': True, 'deliverable_review': True, 'paper_review': True, 'web_generate_and_revoke': True}


def verify_release(cp, evidence, expected_manifest, bundle_hash):
    report = json.loads(evidence.read_text(encoding='utf-8'))
    assert next(site for site in cp.sites() if site['name'] == 'hub')['current_version'] == report['version']
    health, data = flow.get('/health')
    assert health == 200 and json.loads(data)['ok']
    assert compare() == (set(), set(), expected_manifest)
    with urllib.request.urlopen(flow.HUB + '/download/teamagent/windows', timeout=60) as response:
        assert hashlib.file_digest(response, 'sha256').hexdigest() == bundle_hash
    report.update(health=health, client_manifest=expected_manifest, windows_download_sha256=bundle_hash, mcp=smoke())
    evidence.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--publish', action='store_true')
    actions.add_argument('--verify-release', type=Path, metavar='PUBLISHED_JSON')
    args = parser.parse_args()
    old = json.loads((PREVIOUS / 'published.json').read_text(encoding='utf-8'))
    if args.publish or args.verify_release:
        config = json.loads((flow.HERE / 'config.json').read_text(encoding='utf-8'))
        cp = ReleaseCP(os.environ.get('CP_KEY') or config['cloudpivot_key'], timeout=240)
        assert cp.verify(), '云枢令牌校验失败'
    if args.verify_release:
        verify_release(cp, args.verify_release, old['client_manifest'], old['windows_download_sha256'])
        return
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONWARNINGS='ignore::ResourceWarning')
    # Billing tests set CLOUDPIVOT_STORAGE for the process. Keep it away from
    # the hub tests so their temporary databases do not start the live watchdog.
    for suite in (TESTS, ['tests.test_billing_deploy', 'tests.test_relay']):
        subprocess.run([sys.executable, '-m', 'unittest', *suite], cwd=flow.ROOT, check=True, env=env)
    client_diff, web_diff, manifest = compare()
    if client_diff or web_diff - WEB:
        raise RuntimeError(f'发现范围外的线上差异 {sorted(client_diff)} {sorted(web_diff - WEB)}')
    files = flow.build()
    portable = (PREVIOUS / PORTABLE).read_bytes()
    bundle_hash = hashlib.sha256(portable).hexdigest()
    assert bundle_hash == old['windows_download_sha256']
    files[PORTABLE] = portable
    package = flow.make_zip(files)
    print(json.dumps({'web_changed': sorted(web_diff), 'manifest': manifest, 'package_bytes': len(package)},
                     ensure_ascii=False), flush=True)
    if not args.publish:
        return

    hub = next(site for site in cp.sites() if site['name'] == 'hub')
    assert (hub['id'], hub['port'], hub['runtime'], hub['current_version']) == (55, 8024, 'python', old['version'])
    now = datetime.now(timezone(timedelta(hours=8)))
    version = now.strftime('%m%d.%H%M%S') + '.mcp'
    deployed, response = cp.deploy_package('hub', package, version, 'python')
    assert deployed, response.get('message')
    report = {'version': version, 'previous_release': old['version'], 'verified_url': response.get('verified_url')}
    directory = flow.HERE / 'backups' / now.strftime('%Y%m%d') / 'mcp-release'
    directory.mkdir(parents=True, exist_ok=True)
    evidence = directory / 'published.json'
    evidence.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    verify_release(cp, evidence, manifest, bundle_hash)


if __name__ == '__main__':
    main()
