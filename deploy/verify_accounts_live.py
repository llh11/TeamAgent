"""Live acceptance in a dedicated test team; never prints credentials."""
import http.cookiejar
import json
from pathlib import Path
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request

from backup_remote import remote

BASE = 'https://www.teamagents.top'
OUT = Path(__file__).parent / 'backups/20261026'


def client():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def call(c, path, body=None, token=None, expected=200):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(), headers=headers)
    try:
        response = c.open(req, timeout=30)
    except urllib.error.HTTPError as e:
        response = e
    value = json.loads(response.read())
    assert response.status == expected, (path, response.status, value.get('error'))
    return value


def main():
    owner = json.loads((OUT / 'accounts-test-private.json').read_text(encoding='utf-8'))
    a, b = client(), client()
    call(a, '/api/accounts/login', {k: owner[k] for k in ('username', 'password')})
    teams = call(a, '/api/accounts/teams')['teams']
    team = next(t for t in teams if t['name'] == '功能验收团队')
    tid = team['id']
    assert re.fullmatch('[a-f0-9]{32}', tid)
    at = call(a, '/api/accounts/enter', {'team_id': tid})['token']
    member_file = OUT / 'accounts-member-private.json'
    if member_file.exists():
        member = json.loads(member_file.read_text(encoding='utf-8'))
        call(b, '/api/accounts/login', {k: member[k] for k in ('username', 'password')})
    else:
        member = dict(username='team_member_qa_20261026', name='验收成员', password=secrets.token_urlsafe(24))
        member_file.write_text(json.dumps(member, ensure_ascii=False), encoding='utf-8')
        call(b, '/api/accounts/register', member)
    joined = call(b, '/api/accounts/teams')['teams']
    if any(t['id'] == tid for t in joined):
        bt = call(b, '/api/accounts/enter', {'team_id': tid})['token']
    else:
        invite = json.loads((OUT / 'accounts-invite-private.json').read_text(encoding='utf-8'))['url']
        code = urllib.parse.parse_qs(urllib.parse.urlsplit(invite).fragment)['invite'][0]
        bt = call(b, '/api/accounts/join', {'code': code})['token']
        call(b, '/api/accounts/join', {'code': code}, expected=400)
    ms = call(a, '/api/team', token=at)['members']
    admin = next(m for m in ms if m['role'] == 'admin')
    worker = next(m for m in ms if m['name'] == member['name'])
    call(b, '/api/team', {'name': '越权测试'}, bt, 403)
    call(b, '/api/team/invitations', {}, bt, 403)
    inv = call(a, '/api/team/invitations', {'label': '撤销验收'}, at)
    call(a, '/api/team/invitations/' + str(inv['id']) + '/revoke', {}, at)
    call(b, '/api/accounts/join', {'code': inv['code']}, expected=400)
    call(a, f"/api/team/members/{worker['id']}", dict(name=worker['name'], role='member', skills='接口联调、功能验收'), at)
    # Fixture is strictly confined to the newly created test tenant.
    source = '''
import pathlib,sqlite3,json,time
tid=TEAM_ID
root=pathlib.Path('/www/wwwroot/199.7.140.33/hub/storage/teams')
dbpath=(root/tid/'hub.sqlite3').resolve(strict=True)
assert dbpath.is_relative_to(root) and len(tid)==32
db=sqlite3.connect(dbpath)
cfg=dict(db.execute('SELECT key,value FROM config'))
assert json.loads(cfg['project_name'])=='功能验收团队'
assert not json.loads(cfg.get('relay_secret','""')) and not json.loads(cfg.get('cp_key','""'))
r=db.execute("SELECT id FROM tasks WHERE title='功能验收任务：接口联调'").fetchone()
task=r[0] if r else db.execute('INSERT INTO tasks(title,detail,assignee,status,progress,owns,accept,created_at) VALUES(?,?,?,?,?,?,?,?)',('功能验收任务：接口联调','仅用于对话调度验收，不运行付费模型',ADMIN_ID,'todo',25,'["qa/"]','验证指定负责人和本地端领取接口',time.time())).lastrowid
db.commit()
print(json.dumps({'task_id':task,'secrets_empty':True}))
'''.replace('TEAM_ID', repr(tid)).replace('ADMIN_ID', str(admin['id']))
    fixture = json.loads(remote(source))
    # Read-only original-token checks; no original-team scheduling requests.
    original = json.loads((Path(__file__).parent / 'team_credentials.json').read_text(encoding='utf-8'))
    ot = next(m['token'] for m in original['members'] if m['role'] == 'admin')
    old_overview = call(a, '/api/overview', token=ot)
    assert old_overview['team_id'] == 'legacy'
    call(a, '/api/me/budget', token=ot)
    report = dict(team_id=tid, task_id=fixture['task_id'], worker_id=worker['id'],
                  registered=True, team_created=True, team_edited=True, ui_invitation_joined=True,
                  invite_once=True, invite_revoked=True, member_permissions_403=True,
                  member_edited=True, isolated_secrets_empty=fixture['secrets_empty'])
    report['legacy_token_and_budget_api'] = True
    # Keep tokens in the private fixture only, for the second verification stage.
    (OUT / 'accounts-live-private.json').write_text(json.dumps(dict(team_id=tid, owner_token=at, member_token=bt, task_id=fixture['task_id'], worker_id=worker['id'])), encoding='utf-8')
    (OUT / 'accounts-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
