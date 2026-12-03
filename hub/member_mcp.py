"""Stateless Streamable HTTP MCP for team members."""
import base64
import io
import json
import re
import secrets
import time

from flask import Blueprint, Response, current_app, g, jsonify, request
from jsonschema import Draft202012Validator
from werkzeug.exceptions import HTTPException
from werkzeug.test import EnvironBuilder

import accounts
import store
from auth import fail, member_required, ok

bp = Blueprint('member_mcp', __name__)
PROTOCOLS = ('2025-11-25', '2025-06-18')
TOKEN_PATTERN = re.compile(r'mcp_(account|legacy|[a-f0-9]{32})_[a-f0-9]{64}')
TEAM_PATTERN = r'^(legacy|[a-f0-9]{32})$'
PROJECT_PATTERN = r'^(default|[a-f0-9]{32})$'
API_PATH = re.compile(r'/api/(?:[a-zA-Z0-9_.-]+/)*[a-zA-Z0-9_.-]+')
MAX_UPLOAD = 50 * 1024 * 1024
MAX_MESSAGE = 72 * 1024 * 1024
MAX_RESPONSE = 8 * 1024 * 1024
PRIVATE_FIELDS = {'token', 'mcp_token', 'relay_key', 'cp_key', 'relay_secret', 'upstream_key', 'password', 'webhook_secret'}


@bp.route('/api/me/mcp-token', methods=['GET', 'POST'])
@member_required(mcp=False)
def manage_token():
    action = 'status' if request.method == 'GET' else accounts.data().get('action')
    if action not in ('status', 'generate', 'revoke'):
        return fail('请选择生成或撤销令牌')
    team = store.team_id()
    session = request.cookies.get(accounts.COOKIE)
    if session and team != accounts.TOKEN_ONLY:
        with accounts.registry(action != 'status') as db:
            account = db.execute(
                'SELECT s.account FROM sessions s JOIN memberships m ON m.account=s.account '
                'WHERE s.hash=? AND s.expires>? AND m.team=? AND m.member=?',
                (accounts.digest(session), time.time(), team, g.me['id'])).fetchone()
            if account:
                aid = account['account']
                if action == 'status':
                    row = db.execute('SELECT created_at,default_team FROM account_mcp_tokens WHERE account=?',
                                     (aid,)).fetchone()
                    return ok(scope='account', active=bool(row), created_at=row['created_at'] if row else None,
                              default_team=row['default_team'] if row else None)
                if action == 'revoke':
                    db.execute('DELETE FROM account_mcp_tokens WHERE account=?', (aid,))
                    return ok(scope='account', active=False)
                token = 'mcp_account_' + secrets.token_hex(32)
                now = time.time()
                db.execute('INSERT INTO account_mcp_tokens VALUES(?,?,?,?) ON CONFLICT(account) '
                           'DO UPDATE SET digest=excluded.digest,default_team=excluded.default_team,'
                           'created_at=excluded.created_at', (aid, accounts.digest(token), team, now))
                return ok(scope='account', active=True, token=token, created_at=now, default_team=team)
    with store.project_scope('default'):
        if action == 'status':
            token = store.row('SELECT created_at FROM mcp_tokens WHERE member_id=?', (g.me['id'],))
            return ok(scope='team', active=bool(token), created_at=token['created_at'] if token else None)
        if action == 'revoke':
            store.run('DELETE FROM mcp_tokens WHERE member_id=?', (g.me['id'],))
            return ok(scope='team', active=False)
        token = f'mcp_{team}_{secrets.token_hex(32)}'
        now = time.time()
        store.run('INSERT INTO mcp_tokens VALUES(?,?,?) ON CONFLICT(member_id) '
                  'DO UPDATE SET digest=excluded.digest,created_at=excluded.created_at',
                  (g.me['id'], accounts.digest(token), now))
        return ok(scope='team', active=True, token=token, created_at=now, default_team=team)


@bp.get('/api/me/mcp-config')
@member_required(mcp=False)
def mcp_client_configs():
    """Direction 2: One-click MCP Server 2.0 client config packs for Claude Code, Cursor, Codex, Windsurf & Antigravity."""
    from shared.cpclient import current_site_url
    base = current_site_url(request.host_url).rstrip('/')
    endpoint = f'{base}/mcp'
    token_placeholder = '<YOUR_TEAMAGENT_MCP_TOKEN>'
    server_entry = {
        'type': 'http',
        'url': endpoint,
        'headers': {'Authorization': f'Bearer {token_placeholder}'},
    }
    configs = {
        'claude_code': {
            'label': 'Claude Code',
            'command': f'claude mcp add --transport http teamagent {endpoint} --header "Authorization: Bearer {token_placeholder}"',
            'json': {'mcpServers': {'teamagent': server_entry}},
        },
        'cursor': {
            'label': 'Cursor (.cursor/mcp.json)',
            'json': {'mcpServers': {'teamagent': {'url': endpoint, 'headers': {'Authorization': f'Bearer {token_placeholder}'}}}},
        },
        'codex': {
            'label': 'Codex CLI (~/.codex/config.toml)',
            'toml': f'[mcp_servers.teamagent]\nurl = "{endpoint}"\nbearer_token_env_var = "TEAMAGENT_MCP_TOKEN"\n',
        },
        'windsurf': {
            'label': 'Windsurf (mcp_config.json)',
            'json': {'mcpServers': {'teamagent': {'serverUrl': endpoint, 'headers': {'Authorization': f'Bearer {token_placeholder}'}}}},
        },
        'antigravity': {
            'label': 'Antigravity (mcp_config.json)',
            'json': {'mcpServers': {'teamagent': {'serverUrl': endpoint, 'headers': {'Authorization': f'Bearer {token_placeholder}'}}}},
        },
    }
    return ok(endpoint=endpoint, a2a_card=f'{base}/.well-known/agent.json', protocols=list(PROTOCOLS), clients=configs)


def authenticate():
    scheme, _, token = request.headers.get('Authorization', '').partition(' ')
    match = TOKEN_PATTERN.fullmatch(token.strip()) if scheme.lower() == 'bearer' else None
    if not match:
        return None
    credential_scope = match[1]
    digest = accounts.digest(match[0])
    if credential_scope == 'account':
        with accounts.registry() as db:
            account = db.execute('SELECT a.id,a.username,a.name,t.default_team FROM account_mcp_tokens t '
                                 'JOIN accounts a ON a.id=t.account WHERE t.digest=?', (digest,)).fetchone()
        return {'account': dict(account), 'team': account['default_team']} if account else None
    team = credential_scope
    if team != 'legacy' and not accounts.team_alive(team):
        return None
    with store.team_scope(team):
        member = store.row(
            "SELECT m.id,m.name,m.role,m.token FROM mcp_tokens t JOIN members m ON m.id=t.member_id "
            "WHERE t.digest=? AND m.role IN ('admin','member') AND m.token IS NOT NULL",
            (digest,))
        return {'account': None, 'team': team, 'member': member} if member else None


def select_member(identity, team):
    if not identity['account']:
        return identity['member'] if team == identity['team'] else None
    if team == accounts.TOKEN_ONLY or not accounts.team_alive(team):
        return None
    with accounts.registry() as db:
        link = db.execute('SELECT member FROM memberships WHERE account=? AND team=?',
                          (identity['account']['id'], team)).fetchone()
    if link:
        with store.team_scope(team):
            return store.row("SELECT id,name,role,token FROM members WHERE id=? "
                             "AND role IN ('admin','member') AND token IS NOT NULL", (link['member'],))


def obj(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}


def array(items, maximum=None):
    schema = {'type': 'array', 'items': items}
    if maximum is not None:
        schema['maxItems'] = maximum
    return schema


ID = {'type': 'integer', 'minimum': 1}
REV = {'type': 'integer', 'minimum': 0}
STR = {'type': 'string'}
BOOL = {'type': 'boolean'}
JSON = {'type': 'object'}
UPLOAD = obj({'filename': STR, 'content_b64': STR, 'field': STR}, ('filename', 'content_b64'))
CODE_FILE = {
    **obj({'path': STR, 'content_b64': STR, 'delete': BOOL, 'base_rev': REV}, ('path', 'base_rev')),
    'oneOf': [{'required': ['content_b64'], 'properties': {'delete': {'const': False}}},
              {'required': ['delete'], 'properties': {'delete': {'const': True}},
               'not': {'required': ['content_b64']}}],
}
CHECK = obj({'done': BOOL, 'evidence': STR}, ('done',))
JUDGMENT = obj({'pass': BOOL, 'note': STR}, ('pass',))
TEAM = {'team_id': {'type': 'string', 'pattern': TEAM_PATTERN,
                    'description': '目标团队 ID。省略时使用连接的 X-Team-ID 或签发令牌时所在团队。'}}
SCOPE = {**TEAM, 'project_id': {'type': 'string', 'pattern': PROJECT_PATTERN,
                               'description': '所属项目 ID。省略时使用连接的 X-Project-ID 或默认项目。'}}
TASK = {'task_id': ID}
SECTION = {'section_id': ID}


def choices(*values):
    return {'type': 'string', 'enum': list(values)}


# Each workflow tool maps to the existing HTTP handler. Path parameters are
# consumed by the route, while the remaining arguments become the JSON body.
WORKFLOW = {
    'list_projects': ('列出本人所在团队的项目及项目 ID。', 'GET', '/api/projects', obj({})),
    'next_task': ('查询分配给本人且可开工或继续执行的 Agent 任务。', 'GET', '/api/tasks/next', obj({})),
    'get_task': ('读取 Agent 任务、负责人与验收标准。', 'GET', '/api/tasks/{task_id}', obj(TASK, TASK)),
    'start_task': ('开始本人负责的 Agent 任务。', 'POST', '/api/tasks/{task_id}/start',
                   obj({**TASK, 'independent_review': BOOL}, TASK)),
    'confirm_task': ('负责人确认任务分工，并结合自身专业知识与使用 AI 的经验补充执行指导，确认后放行本地端口执行。',
                     'POST', '/api/tasks/{task_id}/confirm',
                     obj({**TASK, 'owner_guidance': STR, 'detail': STR, 'accept': STR}, TASK)),
    'decline_task': ('负责人退回与自身擅长领域不匹配的任务，并获取基于知识与 AI 经验的推荐接手人。',
                     'POST', '/api/tasks/{task_id}/decline',
                     obj({**TASK, 'reason': STR}, ('task_id', 'reason'))),
    'my_reminders': ('获取当前负责人的末端端口提醒（待确认分工、人工事项、未解决问题及语音播报文案 voice_text，可供 WorkBuddy / 小豆提醒播报）。',
                     'GET', '/api/me/reminders', obj({})),
    'update_my_profile': ('更新本人的擅长知识与经验(skills)、使用 AI 经验(ai_experience)与人机终端端口(ai_endpoint)。',
                          'POST', '/api/me/profile',
                          obj({'name': STR, 'skills': STR, 'ai_experience': STR, 'ai_endpoint': STR})),
    'list_repo_files': ('列出共享仓库文件、对应版本和摘要，供提交前同步。', 'GET', '/api/repo/tree', obj({})),
    'read_repo_file': ('按路径读取共享仓库文件及其版本，内容为 Base64。',
                       'GET', '/api/repo/file', obj({'path': STR}, ('path',))),
    'log_task': ('为本人负责的 Agent 任务记录执行日志。', 'POST', '/api/logs',
                 obj({**TASK, 'text': STR}, ('task_id', 'text'))),
    'report_task': ('更新 Agent 任务进度或状态。完成仍须满足任务验收条件。',
                    'POST', '/api/tasks/{task_id}/progress',
                    obj({**TASK, 'progress': {'type': 'integer', 'minimum': 0, 'maximum': 100}, 'note': STR,
                         'status': choices('todo', 'doing', 'blocked', 'review', 'done')}, TASK)),
    'submit_code': ('向共享仓库提交本人任务的成果。每个文件提供 path、base_rev 和完整 Base64 内容，'
                    '删除则传 delete:true。检查 accepted、conflicts 和 rejected 后再汇报完成。',
                    'POST', '/api/repo/push',
                    obj({**TASK, 'message': STR, 'files': {**array(CODE_FILE), 'minItems': 1}},
                        ('task_id', 'message', 'files'))),
    'request_agent_review': ('提交当前 Agent 成果版本给独立审核。通过后可汇报完成或复查修改。',
                             'POST', '/api/tasks/{task_id}/agent-review', obj(TASK, TASK)),
    'get_job': ('查询独立审核、AI 预审等后台作业的结果。',
                'GET', '/api/jobs/{job_id}', obj({'job_id': ID}, ('job_id',))),
    'list_human_tasks': ('列出人员任务及提交状态。', 'GET', '/api/human/tasks', obj({})),
    'get_human_task': ('读取人员任务的附件要求、逐条验收标准及提交历史。',
                       'GET', '/api/human/tasks/{task_id}', obj(TASK, TASK)),
    'start_human_task': ('开始本人负责的人员任务。',
                         'POST', '/api/human/tasks/{task_id}/start', obj(TASK, TASK)),
    'submit_deliverable': ('按验收标准的顺序逐条提交自检、成果说明和附件 ID，送交指定审核人。',
                           'POST', '/api/human/tasks/{task_id}/submit',
                           obj({**TASK, 'note': STR, 'checks': array(CHECK), 'assets': array(ID, 30)},
                               ('task_id', 'note', 'checks'))),
    'review_deliverable': ('审核人员成果。通过时按验收标准顺序逐条给出结论，退回或驳回时写明原因。',
                           'POST', '/api/human/submissions/{submission_id}/review',
                           obj({'submission_id': ID, 'decision': choices('approve', 'rework', 'reject'),
                                'items': array(JUDGMENT), 'comment': STR, 'share_team': BOOL},
                               ('submission_id', 'decision'))),
    'list_papers': ('列出当前科研项目的论文。', 'GET', '/api/papers', obj({})),
    'get_paper': ('读取论文及章节列表。', 'GET', '/api/papers/{paper_id}', obj({'paper_id': ID}, ('paper_id',))),
    'get_section': ('读取论文章节正文、版本、审核状态及批注。',
                    'GET', '/api/papers/sections/{section_id}', obj(SECTION, SECTION)),
    'save_section': ('保存论文章节正文，须提供读取时取得的 base_rev。',
                     'POST', '/api/papers/sections/{section_id}/save',
                     obj({**SECTION, 'base_rev': REV, 'content': STR, 'note': STR},
                         ('section_id', 'base_rev', 'content'))),
    'submit_section': ('提交负责的论文章节审核。只有负责人已实际核对采纳的 AI 内容才能传 confirm_ai=true。',
                       'POST', '/api/papers/sections/{section_id}/submit', obj({**SECTION, 'confirm_ai': BOOL}, SECTION)),
    'review_section': ('审核论文章节。退回时写明修改要求。', 'POST', '/api/papers/sections/{section_id}/review',
                       obj({**SECTION, 'decision': choices('approve', 'rework'), 'comment': STR},
                           ('section_id', 'decision'))),
}

TOOLS = {
    name: (description, obj({**schema['properties'], **SCOPE}, schema['required']), method == 'GET')
    for name, (description, method, _, schema) in WORKFLOW.items()
}
TOOLS.update({
    'list_teams': ('列出当前 Token 可访问的团队、团队角色及默认团队。', obj({}), True),
    'whoami': ('查看当前 Token 对应的账号及所选团队里的成员、角色和项目。', obj(SCOPE), True),
    'upload_asset': ('上传一份资料库附件（Base64，原文件最大 50 MB），返回附件 ID。'
                     '默认仅当前项目可见。成果审核前由提交工具引用该 ID。',
                     obj({'filename': STR, 'content_b64': STR, 'scope': choices('project', 'team'),
                          'folder': STR, 'tags': STR, 'note': STR, 'replace': ID, **SCOPE},
                         ('filename', 'content_b64')), False),
    'list_team_api': ('按路径前缀发现本人可调用的团队 API，路径中的占位符需要替换为真实 ID。',
                      obj({'prefix': STR, **TEAM}), True),
    'call_team_api': ('调用受中台成员权限校验的 GET 或 POST API。'
                      '使用绝对路径 /api/...，查询参数用 query，JSON 用 body，表单与附件用 form 和 files。'
                      '先用 list_team_api 发现接口，再按对应业务规则传参。',
                      obj({'method': choices('GET', 'POST'), 'path': STR, 'query': JSON, 'body': JSON,
                           'form': JSON, 'files': array(UPLOAD, 4), **SCOPE}, ('method', 'path')), False),
})
VALIDATORS = {name: Draft202012Validator(schema) for name, (_, schema, _) in TOOLS.items()}


def is_team_api(app, rule):
    view = app.view_functions[rule.endpoint]
    return (rule.rule.startswith('/api/') and getattr(view, 'mcp_role', None)
            and not getattr(view, 'requires_account_session', False))


def api_list(member, prefix):
    app = current_app
    entries = []
    for rule in app.url_map.iter_rules():
        if rule.rule.startswith(prefix) and is_team_api(app, rule):
            role = app.view_functions[rule.endpoint].mcp_role
            if role == 'admin' and member['role'] != 'admin':
                continue
            for method in sorted(rule.methods & {'GET', 'POST'}):
                entries.append({'method': method, 'path': rule.rule, 'role': role})
    return sorted(entries, key=lambda entry: (entry['path'], entry['method']))


def clean_result(value):
    if isinstance(value, dict):
        return {key: clean_result(val) for key, val in value.items() if key not in PRIVATE_FIELDS}
    if isinstance(value, list):
        return [clean_result(item) for item in value]
    return value


def result(status, data, resource=None):
    value = {'status': status, 'data': clean_result(data)}
    content = [{'type': 'text', 'text': json.dumps(value, ensure_ascii=False, separators=(',', ':'))}]
    if resource:
        content.append({'type': 'resource', 'resource': resource})
    return {'content': content, 'structuredContent': value, 'isError': status >= 400}


def form_values(form, files):
    values = dict(form or {})
    if not all(isinstance(v, (str, int, float, bool)) for v in values.values()):
        raise ValueError('form 字段必须为字符串、数字或布尔值')
    # Werkzeug treats a list of file tuples as repeated multipart fields.
    for file in files or ():
        field = file.get('field', 'file')
        name, encoded = file['filename'], file['content_b64']
        if not field or not name or field in (form or {}):
            raise ValueError('附件字段和文件名不能为空，且附件字段不能与其他表单字段重名')
        if len(encoded) > 4 * ((MAX_UPLOAD + 2) // 3):
            raise ValueError('文件超过 50 MB')
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            raise ValueError('附件内容必须为有效的 Base64') from None
        if len(data) > MAX_UPLOAD:
            raise ValueError('文件超过 50 MB')
        values.setdefault(field, []).append((io.BytesIO(data), name))
    return values


def call_api(member, method, path, project, query=None, body=None, form=None, files=None):
    app = current_app._get_current_object()
    if not API_PATH.fullmatch(path) or any(p in ('.', '..') for p in path.split('/')):
        return result(400, {'error': '请使用 /api/... 形式的团队 API 路径'})
    try:
        rule, _ = app.url_map.bind(request.host).match(path, method, return_rule=True)
    except HTTPException:
        return result(404, {'error': '团队 API 路径或请求方法不存在'})
    if not is_team_api(app, rule):
        return result(403, {'error': '此接口不接受 MCP 认证'})
    if method == 'GET' and any(v is not None for v in (body, form, files)):
        return result(400, {'error': 'GET 请求只接受 query 参数'})
    if body is not None and (form is not None or files is not None):
        return result(400, {'error': '请在 JSON body 和 form/files 中选择一种请求方式'})
    multipart = form is not None or files is not None
    try:
        data = form_values(form, files) if multipart else None
    except ValueError as exc:
        return result(400, {'error': str(exc)})
    builder = EnvironBuilder(path=path, base_url=request.host_url, method=method, query_string=query,
                             json=(body if body is not None else {}) if method == 'POST' and not multipart else None,
                             data=data, content_type='multipart/form-data' if multipart else None,
                             headers={'Authorization': 'Bearer ' + member['token'], 'X-Project-ID': project},
                             environ_base={'REMOTE_ADDR': request.remote_addr})
    # A fresh app context isolates g and the existing team/project middleware.
    # Forward only server-selected credentials and the validated project ID.
    try:
        with app.app_context(), app.request_context(builder.get_environ()):
            g.mcp_auth = True
            response = app.full_dispatch_request()
            try:
                return api_result(response, path, project)
            finally:
                response.close()
    finally:
        builder.close()


def api_result(response, path, project):
    status = response.status_code
    content_type = response.mimetype or 'application/octet-stream'
    if status >= 400 and not response.is_json:
        return result(status, {'error': '团队 API 请求失败'})
    if content_type == 'text/event-stream':
        return result(422, {'error': '请使用对应的作业状态查询接口读取流式结果'})
    if (response.content_length or 0) > MAX_RESPONSE:
        return result(413, {'error': '结果超过 8 MB，请通过中台网页下载完整内容'})
    buffer = bytearray()
    for chunk in response.iter_encoded():
        if len(buffer) + len(chunk) > MAX_RESPONSE:
            return result(413, {'error': '结果超过 8 MB，请通过中台网页下载完整内容'})
        buffer.extend(chunk)
    if response.is_json:
        return result(status, json.loads(buffer))
    if content_type.startswith('text/'):
        return result(status, {'text': buffer.decode('utf-8', errors='replace')})
    return result(status, {'mimeType': content_type, 'size': len(buffer)},
                  {'uri': f'teamhub://project/{project}{path}', 'mimeType': content_type,
                   'blob': base64.b64encode(buffer).decode('ascii')})


def invoke(identity, name, args):
    try:
        return run_tool(identity, name, args)
    except HTTPException as exc:
        return result(exc.code, {'error': '团队 API 拒绝了请求'})
    except Exception:
        current_app.logger.exception('MCP tool failed: %s', name)
        return result(500, {'error': '团队 API 执行异常'})


def run_tool(identity, name, args):
    account = identity['account']
    if name == 'list_teams':
        team = identity['team']
        teams = accounts.account_teams(account['id']) if account else [
            {'id': team, 'name': accounts.team_name(team), 'role': identity['member']['role']}]
        return result(200, {'teams': teams, 'default_team': team})
    team = args.pop('team_id', None) or request.headers.get('X-Team-ID') or identity['team']
    if not re.fullmatch(TEAM_PATTERN, team):
        return result(400, {'error': '团队标识无效'})
    member = select_member(identity, team)
    if not member:
        return result(403, {'error': '当前身份没有此团队的权限，请用 list_teams 查看可用团队'})
    if name == 'list_team_api':
        return result(200, {'endpoints': api_list(member, args.get('prefix', '/api/'))})
    project = args.pop('project_id', None) or request.headers.get('X-Project-ID') or 'default'
    if not re.fullmatch(PROJECT_PATTERN, project):
        return result(400, {'error': '项目标识无效'})
    if name == 'call_team_api':
        return call_api(member, project=project, **args)
    if name == 'whoami':
        overview = call_api(member, 'GET', '/api/team', project)
        if overview['isError']:
            return overview
        return result(200, {'account': {k: account[k] for k in ('id', 'username', 'name')} if account else None,
                            'member': {k: member[k] for k in ('id', 'name', 'role')},
                            'team': overview['structuredContent']['data']['team'], 'project_id': project})
    if name == 'upload_asset':
        file = {key: args.pop(key) for key in ('filename', 'content_b64')}
        return call_api(member, 'POST', '/api/assets', project, form=args, files=[file])
    _, method, template, _ = WORKFLOW[name]
    path = template.format(**{key: args.pop(key) for key in re.findall(r'{(\w+)}', template)})
    if method == 'GET':
        return call_api(member, method, path, project, query=args)
    return call_api(member, method, path, project, body=args)


def rpc_error(code, message, request_id=None, status=200):
    return jsonify(jsonrpc='2.0', id=request_id, error={'code': code, 'message': message}), status


def supported_origin():
    origin = request.headers.get('Origin')
    return origin is None or origin in (request.host_url.rstrip('/'), 'https://' + request.host)


def reject_constant(_):
    raise ValueError('Invalid JSON number')


@bp.after_request
def private(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.route('/mcp', methods=['GET', 'POST', 'DELETE'], provide_automatic_options=False)
def endpoint():
    if not supported_origin():
        return rpc_error(-32600, 'Origin is not allowed', status=403)
    identity = authenticate()
    if not identity:
        response, status = rpc_error(-32000, '需要有效的个人 MCP Token', status=401)
        response.headers['WWW-Authenticate'] = 'Bearer realm="TeamAgent MCP"'
        return response, status
    if request.method != 'POST':
        return Response(status=405, headers={'Allow': 'POST'})
    if not request.is_json:
        return rpc_error(-32600, 'Content-Type must be application/json', status=415)
    if 'Accept' in request.headers and not request.accept_mimetypes['application/json']:
        return rpc_error(-32600, 'Accept must allow application/json', status=406)
    version = request.headers.get('MCP-Protocol-Version')
    if version and version not in PROTOCOLS:
        return rpc_error(-32600, 'Unsupported MCP-Protocol-Version', status=400)
    if (request.content_length or 0) > MAX_MESSAGE:
        return rpc_error(-32600, 'MCP request is too large', status=413)
    try:
        raw = request.stream.read(MAX_MESSAGE + 1)
        if len(raw) > MAX_MESSAGE:
            return rpc_error(-32600, 'MCP request is too large', status=413)
        message = json.loads(raw, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return rpc_error(-32700, 'Parse error', status=400)
    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
        return rpc_error(-32600, 'Invalid Request', status=400)
    request_id = message.get('id')
    if 'id' in message and type(request_id) not in (int, str):
        return rpc_error(-32600, 'Invalid request ID', status=400)
    method = message.get('method')
    if not isinstance(method, str):
        return rpc_error(-32600, 'Invalid method', request_id, 400)
    if 'id' not in message:
        return Response(status=202)
    params = message.get('params', {})
    if not isinstance(params, dict):
        return rpc_error(-32602, 'Invalid params', request_id)
    if method == 'initialize':
        client_version = params.get('protocolVersion')
        if not isinstance(client_version, str):
            return rpc_error(-32602, 'protocolVersion is required', request_id)
        output = {'protocolVersion': client_version if client_version in PROTOCOLS else PROTOCOLS[0],
                  'capabilities': {'tools': {}},
                  'serverInfo': {'name': 'teamagent-hub', 'title': 'TeamAgent 协作中台', 'version': '1.0.0'},
                  'instructions': '先调用 list_teams 和 whoami 核对身份及团队，再用 list_projects 选择项目。'
                                  '所有写入均以当前成员身份执行，并沿用中台的负责人、审核人和项目校验。'}
    elif method == 'ping':
        output = {}
    elif method == 'tools/list':
        output = {'tools': [{'name': name, 'description': description, 'inputSchema': schema,
                             'annotations': {'readOnlyHint': read_only, 'openWorldHint': not read_only}}
                            for name, (description, schema, read_only) in TOOLS.items()]}
    elif method == 'tools/call':
        name, args = params.get('name'), params.get('arguments', {})
        if not isinstance(name, str) or name not in TOOLS:
            return rpc_error(-32602, 'Unknown tool', request_id)
        if not VALIDATORS[name].is_valid(args):
            output = result(400, {'error': '工具参数不符合 inputSchema'})
        else:
            output = invoke(identity, name, args)
    else:
        return rpc_error(-32601, 'Method not found', request_id)
    return jsonify(jsonrpc='2.0', id=request_id, result=output)
