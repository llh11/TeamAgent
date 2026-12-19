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
PROTOCOLS = ('2026-07-28', '2025-11-25', '2025-06-18')
MODERN_PROTOCOL, LEGACY_PROTOCOL, _ = PROTOCOLS
MCP_META_PREFIX = 'io.modelcontextprotocol/'
SERVER_INFO = {'name': 'yanxu-workbench', 'title': '研序 · 科研协作工作台', 'version': '4.0.0'}
LEGACY_SERVER_INFO = {**SERVER_INFO, 'version': '3.3.0'}
SERVER_INSTRUCTIONS = (
    '先调用 list_teams 和 whoami 核对身份与权限分区，再用 list_projects 选择项目。'
    '写入使用当前成员身份，支持 idempotency_key 幂等重放，并沿用中台负责人及人审规则。'
    '科研任务可直接调用 B01–B06 工具（b01_research_workflow / b02_compare_documents / '
    'b03_privacy_compare / b04_audit_paper / b05_extract_curve / b06_ignobel_lab / render_case_card / team_hub）。'
)
PILOT_COLLAB_SCOPES = (
    'list_teams',
    'list_projects',
    'whoami',
    'list_claimable_tasks',
    'claim_or_status_task',
    'submit_backlink_artifact',
)
TIERED_SCOPES = {
    'read': ('list_teams', 'list_projects', 'whoami', 'list_claimable_tasks'),
    'claim': ('list_teams', 'list_projects', 'whoami', 'list_claimable_tasks', 'claim_or_status_task'),
    'submit': PILOT_COLLAB_SCOPES,
}
TOKEN_PATTERN = re.compile(r'mcp_(account|legacy|[a-f0-9]{32})_[a-f0-9]{64}')
TEAM_PATTERN = r'^(legacy|[a-f0-9]{32})$'
PROJECT_PATTERN = r'^(default|[a-f0-9]{32})$'
API_PATH = re.compile(r'/api/(?:[a-zA-Z0-9_.-]+/)*[a-zA-Z0-9_.-]+')
MAX_UPLOAD = 50 * 1024 * 1024
MAX_MESSAGE = 72 * 1024 * 1024
MAX_RESPONSE = 8 * 1024 * 1024
PRIVATE_FIELDS = {'token', 'mcp_token', 'relay_key', 'cp_key', 'relay_secret', 'upstream_key', 'password', 'webhook_secret',
                  'webhook', 'webhook_url', 'bot_secret', 'smtp_password', 'external_token'}   # 第 15、16 步：群机器人与邮件凭据


def _parse_token_meta(raw):
    """Parse stored scopes/metadata column supporting legacy JSON list or v3.3.0 {scopes, expires_at}."""
    if not raw:
        return [], 0.0
    if isinstance(raw, dict):
        return [str(x).strip() for x in (raw.get('scopes') or []) if str(x).strip()], float(raw.get('expires_at') or 0.0)
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()], 0.0
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return [str(x).strip() for x in (parsed.get('scopes') or []) if str(x).strip()], float(parsed.get('expires_at') or 0.0)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()], 0.0
    except Exception:
        pass
    return [x.strip() for x in str(raw).split(',') if x.strip()], 0.0


def _parse_scopes(raw):
    scopes, _ = _parse_token_meta(raw)
    return scopes


def _encode_token_meta(scopes, expires_at=0.0):
    if expires_at and expires_at > 0:
        return json.dumps({'scopes': list(scopes), 'expires_at': float(expires_at)}, ensure_ascii=False)
    return json.dumps(list(scopes), ensure_ascii=False) if scopes else ''


def _normalize_scopes_input(raw):
    if raw is None or raw == '' or raw == []:
        return []
    if raw == 'pilot':
        return list(PILOT_COLLAB_SCOPES)
    if isinstance(raw, str) and raw.strip().lower() in TIERED_SCOPES:
        return list(TIERED_SCOPES[raw.strip().lower()])
    if not isinstance(raw, list):
        raise ValueError('scopes 必须为工具名数组、"pilot" 或分级范围 ("read"/"claim"/"submit")')
    out = []
    for item in raw:
        name = str(item or '').strip()
        if not name:
            continue
        if name.lower() in TIERED_SCOPES:
            for expanded in TIERED_SCOPES[name.lower()]:
                if expanded not in out:
                    out.append(expanded)
            continue
        if name not in TOOLS:
            raise ValueError(f'未知的 MCP 工具权限项: {name}')
        if name not in out:
            out.append(name)
    return out


def _parse_ttl_sec(raw, default=0):
    if raw is None or raw == '':
        return default
    if isinstance(raw, bool) or (isinstance(raw, float) and not raw.is_integer()):
        raise ValueError('ttl_sec 必须是整数（秒）')
    try:
        ttl = int(raw)
    except (TypeError, ValueError):
        raise ValueError('ttl_sec 必须是整数（秒）')
    if ttl < 60 or ttl > 86400 * 30:
        raise ValueError('ttl_sec 范围须在 60 至 2592000 秒之间')
    return ttl


@bp.route('/api/me/mcp-token', methods=['GET', 'POST'])
@member_required(mcp=False)
def manage_token():
    payload = {} if request.method == 'GET' else (accounts.data() or {})
    action = 'status' if request.method == 'GET' else payload.get('action')
    if action not in ('status', 'generate', 'revoke'):
        return fail('请选择生成或撤销令牌')
    scopes = []
    ttl_sec = 0
    if action == 'generate':
        try:
            scopes = _normalize_scopes_input(payload.get('scopes'))
            requested = payload.get('scopes')
            names = requested if isinstance(requested, list) else [requested]
            tiered = any(isinstance(name, str) and name.strip().lower() in TIERED_SCOPES for name in names)
            ttl_sec = _parse_ttl_sec(payload.get('ttl_sec'), default=3600 if tiered else 0)
        except ValueError as exc:
            return fail(str(exc))
    now = time.time()
    expires_at = (now + ttl_sec) if ttl_sec > 0 else 0.0
    scopes_json = _encode_token_meta(scopes, expires_at)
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
                    row = db.execute('SELECT created_at,default_team,scopes FROM account_mcp_tokens WHERE account=?',
                                     (aid,)).fetchone()
                    sc, exp = _parse_token_meta(row['scopes']) if row else ([], 0.0)
                    return ok(scope='account', active=bool(row) and (not exp or exp > time.time()),
                              created_at=row['created_at'] if row else None,
                              expires_at=exp or None,
                              default_team=row['default_team'] if row else None,
                              scopes=sc)
                if action == 'revoke':
                    db.execute('DELETE FROM account_mcp_tokens WHERE account=?', (aid,))
                    return ok(scope='account', active=False, scopes=[])
                token = 'mcp_account_' + secrets.token_hex(32)
                db.execute('INSERT INTO account_mcp_tokens(account,digest,default_team,created_at,scopes) VALUES(?,?,?,?,?) '
                           'ON CONFLICT(account) DO UPDATE SET digest=excluded.digest,default_team=excluded.default_team,'
                           'created_at=excluded.created_at,scopes=excluded.scopes',
                           (aid, accounts.digest(token), team, now, scopes_json))
                return ok(scope='account', active=True, token=token, created_at=now, expires_at=expires_at or None, default_team=team, scopes=scopes)
    with store.project_scope('default'):
        if action == 'status':
            token = store.row('SELECT created_at,scopes FROM mcp_tokens WHERE member_id=?', (g.me['id'],))
            sc, exp = _parse_token_meta(token['scopes']) if token else ([], 0.0)
            return ok(scope='team', active=bool(token) and (not exp or exp > time.time()),
                      created_at=token['created_at'] if token else None,
                      expires_at=exp or None,
                      scopes=sc)
        if action == 'revoke':
            store.run('DELETE FROM mcp_tokens WHERE member_id=?', (g.me['id'],))
            return ok(scope='team', active=False, scopes=[])
        token = f'mcp_{team}_{secrets.token_hex(32)}'
        store.run('INSERT INTO mcp_tokens(member_id,digest,created_at,scopes) VALUES(?,?,?,?) ON CONFLICT(member_id) '
                  'DO UPDATE SET digest=excluded.digest,created_at=excluded.created_at,scopes=excluded.scopes',
                  (g.me['id'], accounts.digest(token), now, scopes_json))
        return ok(scope='team', active=True, token=token, created_at=now, expires_at=expires_at or None, default_team=team, scopes=scopes)


@bp.post('/api/me/mcp-token/refresh')
@member_required(mcp=False)
def refresh_mcp_token():
    """3.3.0 短生命周期 MCP Token 刷新（默认 3600 秒），保留既有或指定分级授权范围并立即轮换旧令牌。"""
    payload = accounts.data() or {}
    try:
        ttl_sec = _parse_ttl_sec(payload.get('ttl_sec'), default=3600)
        explicit_scopes = _normalize_scopes_input(payload['scopes']) if 'scopes' in payload else None
    except ValueError as exc:
        return fail(str(exc))
    team = store.team_id()
    now = time.time()
    expires_at = now + ttl_sec
    session = request.cookies.get(accounts.COOKIE)
    if session and team != accounts.TOKEN_ONLY:
        with accounts.registry(True) as db:
            account = db.execute(
                'SELECT s.account FROM sessions s JOIN memberships m ON m.account=s.account '
                'WHERE s.hash=? AND s.expires>? AND m.team=? AND m.member=?',
                (accounts.digest(session), now, team, g.me['id']),
            ).fetchone()
            if account:
                aid = account['account']
                existing = db.execute('SELECT scopes FROM account_mcp_tokens WHERE account=?', (aid,)).fetchone()
                scopes = explicit_scopes if explicit_scopes is not None else (_parse_scopes(existing['scopes']) if existing else list(PILOT_COLLAB_SCOPES))
                token = 'mcp_account_' + secrets.token_hex(32)
                db.execute(
                    'INSERT INTO account_mcp_tokens(account,digest,default_team,created_at,scopes) VALUES(?,?,?,?,?) '
                    'ON CONFLICT(account) DO UPDATE SET digest=excluded.digest,default_team=excluded.default_team,'
                    'created_at=excluded.created_at,scopes=excluded.scopes',
                    (aid, accounts.digest(token), team, now, _encode_token_meta(scopes, expires_at)),
                )
                return ok(scope='account', active=True, token=token, created_at=now, expires_at=expires_at, ttl_sec=ttl_sec, scopes=scopes)
    with store.project_scope('default'):
        existing = store.row('SELECT scopes FROM mcp_tokens WHERE member_id=?', (g.me['id'],))
        scopes = explicit_scopes if explicit_scopes is not None else (_parse_scopes(existing['scopes']) if existing else list(PILOT_COLLAB_SCOPES))
        token = f'mcp_{team}_{secrets.token_hex(32)}'
        store.run(
            'INSERT INTO mcp_tokens(member_id,digest,created_at,scopes) VALUES(?,?,?,?) '
            'ON CONFLICT(member_id) DO UPDATE SET digest=excluded.digest,created_at=excluded.created_at,scopes=excluded.scopes',
            (g.me['id'], accounts.digest(token), now, _encode_token_meta(scopes, expires_at)),
        )
    return ok(scope='team', active=True, token=token, created_at=now, expires_at=expires_at, ttl_sec=ttl_sec, scopes=scopes)


@bp.get('/api/me/mcp-config')
@member_required(mcp=False)
def mcp_client_configs():
    """Direction 2 & 3.0.0: MCP Server 2.0 & A2A client config packs with protocol versions and examples."""
    from shared.cpclient import current_site_url
    base = current_site_url(request.host_url).rstrip('/')
    endpoint = f'{base}/mcp'
    token_placeholder = '<YOUR_YANXU_MCP_TOKEN>'
    server_entry = {
        'type': 'http',
        'url': endpoint,
        'headers': {'Authorization': f'Bearer {token_placeholder}'},
    }
    auth = {'Authorization': f'Bearer {token_placeholder}'}
    # 第 27 步：通义灵码的配置界面不支持自定义请求头，经 mcp-remote 桥接（令牌放在环境变量里）
    lingma_entry = {'command': 'npx', 'args': ['-y', 'mcp-remote', endpoint, '--header', 'Authorization:${TEAMAGENT_AUTH}'],
                    'env': {'TEAMAGENT_AUTH': f'Bearer {token_placeholder}'}}
    codebuddy_entry = {'type': 'http', 'url': endpoint, 'headers': auth}
    configs = {
        'claude_code': {
            'label': 'Claude Code',
            'docs': 'https://code.claude.com/docs/en/mcp',
            'protocol_versions': list(PROTOCOLS),
            'pilot_role': 'existing_client_baseline',
            'command': f'claude mcp add --transport http teamagent {endpoint} --header "Authorization: Bearer {token_placeholder}"',
            'json': {'mcpServers': {'teamagent': server_entry}},
        },
        'cursor': {
            'label': 'Cursor (.cursor/mcp.json)',
            'docs': 'https://docs.cursor.com/context/mcp',
            'protocol_versions': list(PROTOCOLS),
            'pilot_role': 'new_client_pilot',
            'json': {'mcpServers': {'teamagent': {'url': endpoint, 'headers': {'Authorization': f'Bearer {token_placeholder}'}}}},
        },
        'codex': {
            'label': 'Codex (~/.codex/config.toml)',
            'docs': 'https://developers.openai.com/codex/mcp',
            'protocol_versions': list(PROTOCOLS),
            'pilot_role': 'native_app_server_pilot',
            'toml': f'[mcp_servers.teamagent]\nurl = "{endpoint}"\nbearer_token_env_var = "TEAMAGENT_MCP_TOKEN"\n',
        },
        'windsurf': {
            'label': 'Windsurf (mcp_config.json)',
            'docs': 'https://docs.windsurf.com/windsurf/cascade/mcp',
            'protocol_versions': list(PROTOCOLS),
            'json': {'mcpServers': {'teamagent': {'serverUrl': endpoint, 'headers': {'Authorization': f'Bearer {token_placeholder}'}}}},
        },
        'antigravity': {
            'label': 'Antigravity (mcp_config.json)',
            'docs': 'https://antigravity.google/docs/mcp/',
            'protocol_versions': list(PROTOCOLS),
            'json': {'mcpServers': {'teamagent': {'serverUrl': endpoint, 'headers': {'Authorization': f'Bearer {token_placeholder}'}}}},
        },
        'trae': {
            'label': 'Trae（设置 → MCP → 手动添加）',
            'docs': 'https://docs.trae.cn/ide_add-mcp-servers',
            'protocol_versions': list(PROTOCOLS),
            'json': {'mcpServers': {'teamagent': {'url': endpoint, 'headers': auth}}},
        },
        'lingma': {
            'label': '通义灵码（MCP 服务 → 手动添加，需要 Node.js）',
            'docs': 'https://help.aliyun.com/zh/lingma/user-guide/guide-for-using-mcp',
            'protocol_versions': list(PROTOCOLS),
            'json': {'mcpServers': {'teamagent': lingma_entry}},
        },
        'codebuddy': {
            'label': 'CodeBuddy（~/.codebuddy/.mcp.json）',
            'docs': 'https://www.codebuddy.ai/docs/cli/mcp',
            'protocol_versions': list(PROTOCOLS),
            'command': "codebuddy mcp add-json --scope user teamagent '" + json.dumps(codebuddy_entry, ensure_ascii=False) + "'",
            'json': {'mcpServers': {'teamagent': codebuddy_entry}},
        },
    }
    return ok(
        endpoint=endpoint,
        a2a_endpoint=f'{base}/a2a',
        a2a_card=f'{base}/.well-known/agent.json',
        protocols=list(PROTOCOLS),
        a2a_protocols=['0.2', '1.0'],
        pilot_clients=['claude_code', 'cursor'],
        pilot_scopes=list(PILOT_COLLAB_SCOPES),
        tiered_scopes=list(TIERED_SCOPES.keys()),
        stateless_core=True,
        workflow_steps=['whoami', 'list_claimable_tasks', 'claim_or_status_task', 'submit_backlink_artifact'],
        idempotency_example={
            'tool': 'submit_backlink_artifact',
            'arguments': {
                'task_id': 1,
                'summary': '完成联调提交并附回链',
                'backlink_url': 'https://git.example/org/repo/pull/12',
                'idempotency_key': 'cursor-task-1-r1',
            },
        },
        clients=configs,
    )


def authenticate():
    scheme, _, token = request.headers.get('Authorization', '').partition(' ')
    match = TOKEN_PATTERN.fullmatch(token.strip()) if scheme.lower() == 'bearer' else None
    if not match:
        return None
    credential_scope = match[1]
    digest = accounts.digest(match[0])
    if credential_scope == 'account':
        with accounts.registry() as db:
            account = db.execute('SELECT a.id,a.username,a.name,t.default_team,t.scopes FROM account_mcp_tokens t '
                                 'JOIN accounts a ON a.id=t.account WHERE t.digest=?', (digest,)).fetchone()
        if not account:
            return None
        acct = dict(account)
        scopes, exp = _parse_token_meta(acct.pop('scopes', ''))
        if exp and time.time() > exp:
            return None
        return {'account': acct, 'team': acct['default_team'], 'scopes': scopes, 'expires_at': exp or None}
    team = credential_scope
    if team != 'legacy' and not accounts.team_alive(team):
        return None
    with store.team_scope(team):
        row = store.row(
            "SELECT m.id,m.name,m.role,m.token,t.scopes AS mcp_scopes FROM mcp_tokens t JOIN members m ON m.id=t.member_id "
            "WHERE t.digest=? AND m.role IN ('admin','member') AND m.token IS NOT NULL",
            (digest,))
        if not row:
            return None
        scopes, exp = _parse_token_meta(row.pop('mcp_scopes', ''))
        if exp and time.time() > exp:
            return None
        return {'account': None, 'team': team, 'member': row, 'scopes': scopes, 'expires_at': exp or None}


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


# 第 27 步：外部工具提交成果时说明 AI 使用（工具、模型、环节），没用 AI 时传 {"no_ai": true}
AI_USAGE = {'type': 'object', 'additionalProperties': False, 'properties': {
    'tool': {'type': 'string', 'maxLength': 80}, 'model': {'type': 'string', 'maxLength': 80},
    'stage': {'type': 'string', 'maxLength': 80}, 'no_ai': {'type': 'boolean'}}}
AI_USAGE_HINT = ('请在 ai_usage 里说明本次使用的 AI：{"tool": "工具名", "model": "模型名", "stage": "用在哪个环节"}；'
                 '没有使用 AI 请传 {"no_ai": true}。')


def ai_self_report(raw):
    """校验 AI 使用自述；返回规范化后的字典或 None（未提供）。格式不对抛 ValueError。"""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(AI_USAGE_HINT)
    if raw.get('no_ai'):
        return {'tool': '', 'model': '', 'stage': '', 'no_ai': True}
    out = {k: str(raw.get(k) or '').strip()[:80] for k in ('tool', 'model', 'stage')}
    if not out['tool'] or not out['model']:
        raise ValueError(AI_USAGE_HINT)
    return dict(out, no_ai=False)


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
    'whoami': ('查看当前 Token 对应的账号、发起者、执行者、权限分区、支持协议版本及所选项目。', obj(SCOPE), True),
    'list_claimable_tasks': ('读取当前项目中本人可领取或已分配的待执行任务，明确权限分区与确认状态。',
                             obj(SCOPE), True),
    'claim_or_status_task': ('领取指定任务或查询任务当前状态与租约；支持 idempotency_key 防止超时重试重复领取。',
                             obj({**TASK, 'action': choices('status', 'claim'), 'client_name': STR,
                                  'idempotency_key': STR, **SCOPE}, ('task_id',)), False),
    'submit_backlink_artifact': ('提交可回链成果并进入站内人审队列（不绕过人工审核）；支持可选附件上传与 idempotency_key 幂等重放。',
                                 obj({**TASK, 'summary': STR, 'backlink_url': STR, 'filename': STR,
                                      'content_b64': STR, 'client_name': STR, 'idempotency_key': STR,
                                      'ai_usage': AI_USAGE, **SCOPE},
                                     ('task_id', 'summary')), False),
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
# 研序科研工具：与 TeamAgent 原生协作 MCP 共用同一认证、成员身份与审计链路
RESEARCH_TOOL_SCHEMAS = {
    'b01_research_workflow': ('科研全流程 B01：Cronbach α、三线表、数据清洗与可复现核验。传空对象使用示例数据。',
                              {'type': 'object', 'properties': {'matrix': {'type': 'array'}, 'table': {'type': 'object'},
                                                                'records': {'type': 'array'}, 'inputs': {'type': 'array'}},
                               'additionalProperties': True}, True),
    'b02_compare_documents': ('多文献锚点对比 B02：doc_anchor + cite_verify 权威核验与 BibTeX 零幻觉门禁。传 docs/offline。',
                              {'type': 'object', 'properties': {'docs': {'type': 'array'}, 'offline': {'type': 'boolean'}},
                               'additionalProperties': True}, False),
    'b03_privacy_compare': ('端云隐私脱敏 B03：可逆占位符、Run A/B 单变量隔离对比与本地还原。',
                            {'type': 'object', 'properties': {'text': STR, 'run_a': {'type': 'object'},
                                                              'run_b': {'type': 'object'}, 'custom_terms': {'type': 'array'},
                                                              'local_4b_url': STR, 'disable_local_4b': BOOL},
                             'additionalProperties': True}, False),
    'b04_audit_paper': ('论文数值排雷 B04：分组样本量、百分比闭合、GRIM、p 值区间、表文一致性与中性措辞门禁。',
                        {'type': 'object', 'properties': {'paper_text': STR, 'draft_comment': STR},
                         'additionalProperties': True}, False),
    'b05_extract_curve': ('曲线寻峰 B05：输入 points 或 csv，返回峰值、谷值、线性拟合 R²、积分面积与核对建议。',
                          {'type': 'object', 'properties': {'points': {'type': 'array'}, 'csv': STR,
                                                            'x_label': STR, 'y_label': STR, 'x_unit': STR, 'y_unit': STR},
                           'additionalProperties': True}, False),
    'b06_ignobel_lab': ('搞笑诺贝尔脑洞实验台 B06：随机化检验与统计摘要。',
                        {'type': 'object', 'additionalProperties': True}, False),
    'render_case_card': ('把真实运行结果渲染为离线一页案例卡 HTML + Markdown。传 scene 与 payload。',
                         {'type': 'object', 'properties': {'scene': STR, 'payload': {'type': 'object'}},
                          'additionalProperties': True}, True),
    'team_hub': ('读取协作底座中的团队、成员、任务、论文与章节进度（来自真实协作数据库）。',
                 {'type': 'object', 'additionalProperties': True}, True),
}
TOOLS.update({name: (desc, schema, ro) for name, (desc, schema, ro) in RESEARCH_TOOL_SCHEMAS.items()})
RESEARCH_TOOLS = frozenset(RESEARCH_TOOL_SCHEMAS)
PAPER_TOOLS = frozenset(n for n, (_, _, path, _) in WORKFLOW.items() if str(path).startswith('/api/papers'))
RESEARCH_ONLY = '该功能仅用于科研项目'


def _research_project(identity, args=None):
    """按 invoke 相同的规则确定团队与项目，判断是否科研项目；无法判断时返回 None（不隐藏，服务端路由仍拦截）。"""
    import projects
    args = args or {}
    team = args.get('team_id') or request.headers.get('X-Team-ID') or identity.get('team')
    project = args.get('project_id') or request.headers.get('X-Project-ID') or 'default'
    if not isinstance(team, str) or not re.fullmatch(TEAM_PATTERN, team) or not re.fullmatch(PROJECT_PATTERN, str(project)):
        return None
    try:
        with store.team_scope(team), store.project_scope(project):
            return projects.is_research()
    except Exception:
        return None


VALIDATORS = {name: Draft202012Validator(schema) for name, (_, schema, _) in TOOLS.items()}


def _actor_meta(identity, member, team, project, client_name=''):
    account = identity.get('account')
    initiator = {
        'member_id': member['id'],
        'name': member['name'],
        'role': member['role'],
    }
    if account:
        initiator['account_id'] = account['id']
        initiator['username'] = account['username']
    executor = {
        'member_id': member['id'],
        'name': member['name'],
        'role': member['role'],
        'client': str(client_name or '').strip() or 'mcp-client',
    }
    partition = {
        'team_id': team,
        'project_id': project,
        'scopes': identity.get('scopes') or ['*'],
    }
    return initiator, executor, partition


def _idempotency_lookup(scope, key, actor_id):
    if not key:
        return None
    row = store.row(
        'SELECT response_json FROM protocol_idempotency WHERE scope=? AND idempotency_key=? AND actor_id=?',
        (scope, key, actor_id),
    )
    if not row:
        return None
    try:
        cached = json.loads(row['response_json'])
        if isinstance(cached, dict):
            cached['duplicate'] = True
        return cached
    except Exception:
        return None


def _idempotency_save(scope, key, actor_id, project, payload):
    if not key:
        return
    store.run(
        'INSERT OR IGNORE INTO protocol_idempotency(scope,idempotency_key,actor_id,project_id,response_json,created_at) '
        'VALUES(?,?,?,?,?,?)',
        (scope, key, actor_id, project, json.dumps(payload, ensure_ascii=False), time.time()),
    )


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


def call_api(member, method, path, project, query=None, body=None, form=None, files=None, mcp_source=""):
    mcp_source = mcp_source or getattr(g, 'mcp_source_outer', '')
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
            g.mcp_source = mcp_source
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
    g.mcp_source_outer = ('mcp:account:%s' % identity['account']['id']) if identity.get('account') else ('mcp:member:%s' % (identity.get('member') or {}).get('id', ''))
    try:
        return run_tool(identity, name, args)
    except HTTPException as exc:
        return result(exc.code, {'error': '团队 API 拒绝了请求'})
    except Exception:
        current_app.logger.exception('MCP tool failed: %s', name)
        return result(500, {'error': '团队 API 执行异常'})


def run_tool(identity, name, args):
    if name in RESEARCH_TOOLS:
        import research_b_kit as _yanxu_research
        try:
            clean_args = {k: v for k, v in args.items() if k not in ('team_id', 'project_id')}
            data = _yanxu_research._mcp_dispatch(name, clean_args)
            return result(200 if data.get('ok', True) else 400, data)
        except Exception as exc:
            return result(500, {'error': f'科研工具执行失败: {str(exc)[:200]}'})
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
    if project != 'default':
        with store.team_scope(team), store.project_scope('default'):
            if not store.row('SELECT id FROM projects WHERE id=?', (project,)):
                return result(404, {'error': '项目不存在或不属于当前团队'})
    if name in ('claim_or_status_task', 'submit_backlink_artifact'):
        import enterprise_access
        with store.team_scope(team), store.project_scope(project):
            if enterprise_access.role_for(member) in ('auditor', 'reviewer') and (
                    name != 'claim_or_status_task' or args.get('action') != 'status'):
                return result(403, {'error': '当前项目角色无权领取或提交任务', 'code': 'project_role_denied'})
    if name == 'call_team_api':
        return call_api(member, project=project, **args)
    if name == 'whoami':
        overview = call_api(member, 'GET', '/api/team', project)
        if overview['isError']:
            return overview
        initiator, executor, partition = _actor_meta(identity, member, team, project)
        return result(200, {
            'account': {k: account[k] for k in ('id', 'username', 'name')} if account else None,
            'member': {k: member[k] for k in ('id', 'name', 'role')},
            'team': overview['structuredContent']['data']['team'],
            'project_id': project,
            'initiator': initiator,
            'executor': executor,
            'partition': partition,
            'protocol_versions': list(PROTOCOLS),
        })
    if name == 'list_claimable_tasks':
        import projects
        import tasks as task_model
        initiator, executor, partition = _actor_meta(identity, member, team, project)
        from contextlib import closing
        fields = ('id', 'title', 'status', 'assignee', 'priority', 'confirm_state', 'review_required', 'last_note')
        tasks = []
        with store.team_scope(team), store.project_scope(project), closing(store.conn()) as db:
            now = time.time()
            by_id = {t['id']: t for t in task_model.all_tasks(db, now)}
            active = projects.execution_allowed(member['id'])
            for t in by_id.values():
                if t['status'] not in ('todo', 'doing') or t['assignee'] not in (None, member['id']):
                    continue
                problem = task_model.claim_problem(t, db, by_id, now) if active else '项目执行已暂停'
                tasks.append({**{key: t[key] for key in fields},
                              'claimable': t['status'] == 'todo' and not problem, 'blocked_reason': problem})
        return result(200, {
            'tasks': tasks,
            'initiator': initiator,
            'executor': executor,
            'partition': partition,
            'protocol_versions': list(PROTOCOLS),
        })
    if name == 'claim_or_status_task':
        import task_lifecycle
        tid = int(args['task_id'])
        action = args.get('action', 'status')
        client_name = str(args.get('client_name') or '').strip()
        idem_key = str(args.get('idempotency_key') or '').strip()
        initiator, executor, partition = _actor_meta(identity, member, team, project, client_name)
        with store.team_scope(team), store.project_scope(project):
            if action == 'status':
                row = store.row('SELECT * FROM tasks WHERE id=?', (tid,))
                if not row:
                    return result(404, {'error': f'任务 #{tid} 不存在'})
                lease = store.row('SELECT task_id,member_id,node,run FROM task_leases WHERE task_id=?', (tid,))
                return result(200, {
                    'task': {k: row[k] for k in ('id', 'title', 'status', 'assignee', 'progress', 'confirm_state', 'review_required', 'last_note')},
                    'lease': dict(lease) if lease else None,
                    'initiator': initiator,
                    'executor': executor,
                    'partition': partition,
                })
            node_name = client_name or 'mcp-client'
            req_payload = {'task_id': tid, 'action': 'claim', 'client_name': node_name}

            def _do_claim(db):
                now = time.time()
                run_id = idem_key or f'mcp-{int(now)}'
                res = task_lifecycle.claim_task_in_tx(
                    db, tid, member,
                    node=node_name, run=run_id, source='mcp',
                    allow_takeover=False, require_live_heartbeat=False, now=now,
                )
                updated = res['task']
                return {
                    'task': {k: updated[k] for k in ('id', 'title', 'status', 'assignee', 'progress', 'confirm_state', 'review_required', 'last_note')},
                    'lease': res['lease'],
                    'initiator': initiator,
                    'executor': executor,
                    'partition': partition,
                    'idempotency_key': idem_key or None,
                    'duplicate': False,
                }

            try:
                payload, _dup = task_lifecycle.run_idempotent_tx(
                    'mcp:claim_or_status_task', idem_key, member['id'], req_payload, _do_claim,
                    team_id=team, project_id=project,
                )
            except task_lifecycle.LifecycleError as e:
                body = {'error': e.message}
                if e.reason_code:
                    body['reason_code'] = e.reason_code
                body.update(e.extra)
                return result(e.status, body)
            return result(200, payload)
    if name == 'submit_backlink_artifact':
        import humans
        import task_lifecycle
        from urllib.parse import urlsplit
        tid = int(args['task_id'])
        summary = str(args.get('summary') or '').strip()
        if not summary:
            return result(400, {'error': 'summary 不能为空'})
        backlink_url = str(args.get('backlink_url') or '').strip()
        filename = str(args.get('filename') or '').strip()
        content_b64 = str(args.get('content_b64') or '').strip()
        client_name = str(args.get('client_name') or '').strip()
        idem_key = str(args.get('idempotency_key') or '').strip()
        try:
            if backlink_url:
                url = urlsplit(backlink_url)
                if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password:
                    raise ValueError('成果回链须是有效的 HTTP 或 HTTPS 地址')
            if bool(filename) != bool(content_b64):
                raise ValueError('附件需要同时提供文件名和内容')
            if request.headers.get('MCP-Protocol-Version') == MODERN_PROTOCOL and not (backlink_url or filename):
                raise ValueError('请提供成果回链或附件')
            file_data = form_values(None, [{'filename': filename, 'content_b64': content_b64}])['file'][0][0] if filename else None
            ai_usage = ai_self_report(args.get('ai_usage'))
        except ValueError as e:
            return result(400, {'error': str(e)})
        if ai_usage is None:   # Relay 已记录本任务的模型调用时可以不填；否则必须说明（没用 AI 也要说明）
            with store.team_scope(team), store.project_scope('default'):
                relayed = store.row('SELECT 1 AS x FROM usage WHERE member_id=? AND path LIKE ? LIMIT 1',
                                    (member['id'], f'/projects/{project}/tasks/{tid}/%'))
            if not relayed:
                return result(400, {'error': AI_USAGE_HINT, 'reason_code': 'ai_usage_required'})
        initiator, executor, partition = _actor_meta(identity, member, team, project, client_name)
        req_payload = {
            'task_id': tid, 'summary': summary, 'backlink_url': backlink_url,
            'filename': filename, 'content_b64_sha': task_lifecycle.request_digest(content_b64) if content_b64 else '',
            'client_name': client_name, 'ai_usage': ai_usage,
        }
        with store.team_scope(team), store.project_scope(project):
            def _do_submit(db):
                if request.headers.get('MCP-Protocol-Version') == MODERN_PROTOCOL:
                    lease = db.execute('SELECT member_id,node FROM task_leases WHERE task_id=?', (tid,)).fetchone()
                    if not lease or lease['member_id'] != member['id'] or lease['node'] != (client_name or 'mcp-client'):
                        raise task_lifecycle.LifecycleError('执行器必须持有当前任务的领取记录', 409, reason_code='stale_lease')
                note_text = summary[:400] + (f" [回链: {backlink_url}]" if backlink_url else '')
                ev_msg = (
                    f"MCP 客户端({client_name or 'mcp-client'})提交成果待人审 #{tid}: {summary[:160]}"
                    + (f" | backlink={backlink_url}" if backlink_url else '')
                )
                task_lifecycle.deliver_for_review_in_tx(
                    db, tid, member, note=note_text, source='mcp', event_kind='mcp_submit', event_msg=ev_msg,
                )
                if ai_usage is not None:
                    db.execute('INSERT INTO ai_self_reports(member_id,task_id,client,tool,model,stage,no_ai,ts) VALUES(?,?,?,?,?,?,?,?)',
                               (member['id'], tid, client_name or 'mcp-client', ai_usage['tool'], ai_usage['model'],
                                ai_usage['stage'], 1 if ai_usage['no_ai'] else 0, time.time()))
                asset_id = None
                final_url = backlink_url
                if file_data is not None:
                    asset = humans.store_upload(file_data, filename, 'project', '', '', summary[:200],
                                                task_id=tid, owner=member['id'], transaction=db)
                    asset_id = asset['id']
                    final_url = final_url or f'/api/assets/{asset_id}/file'
                    if not backlink_url:
                        db.execute("UPDATE tasks SET last_note=? WHERE id=?",
                                   (f"{summary[:380]} [回链: {final_url}]", tid))
                return {
                    'task_id': tid,
                    'status': 'review',
                    'review_required': True,
                    'human_review_preserved': True,
                    'asset_id': asset_id,
                    'backlink_url': final_url,
                    'summary': summary,
                    'initiator': initiator,
                    'executor': executor,
                    'partition': partition,
                    'idempotency_key': idem_key or None,
                    'duplicate': False,
                }

            try:
                payload, duplicate = task_lifecycle.run_idempotent_tx(
                    'mcp:submit_backlink_artifact', idem_key, member['id'], req_payload, _do_submit,
                    team_id=team, project_id=project,
                )
            except task_lifecycle.LifecycleError as e:
                body = {'error': e.message}
                if e.reason_code:
                    body['reason_code'] = e.reason_code
                body.update(e.extra)
                return result(e.status, body)
            except ValueError as e:
                return result(413 if '超过' in str(e) or '已满' in str(e) else 400, {'error': str(e)})
            if payload['asset_id'] and not duplicate:
                humans.audit('asset.upload', f"asset:{payload['asset_id']}",
                             {'task_id': tid, 'origin': 'mcp'}, actor=member['id'])
            return result(200, payload)
    if name == 'upload_asset':
        file = {key: args.pop(key) for key in ('filename', 'content_b64')}
        return call_api(member, 'POST', '/api/assets', project, form=args, files=[file])
    _, method, template, _ = WORKFLOW[name]
    path = template.format(**{key: args.pop(key) for key in re.findall(r'{(\w+)}', template)})
    if method == 'GET':
        return call_api(member, method, path, project, query=args)
    return call_api(member, method, path, project, body=args)


def rpc_error(code, message, request_id=None, status=200, data=None):
    err = {'code': code, 'message': message}
    if data is not None:
        err['data'] = data
    return jsonify(jsonrpc='2.0', id=request_id, error=err), status


def supported_origin():
    origin = request.headers.get('Origin')
    return origin is None or origin in (request.host_url.rstrip('/'), 'https://' + request.host)


def reject_constant(_):
    raise ValueError('Invalid JSON number')


@bp.after_request
def private(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def forge_prompt(identity, method, params, request_id):
    import forge_releases
    import projects

    if identity['scopes'] and 'whoami' not in identity['scopes']:
        return None, rpc_error(-32602, 'Scope denied', request_id, status=403)
    team = request.headers.get('X-Team-ID') or identity['team']
    project = request.headers.get('X-Project-ID') or 'default'
    if not re.fullmatch(TEAM_PATTERN, team) or not re.fullmatch(PROJECT_PATTERN, project):
        return None, rpc_error(-32602, 'Invalid team/project', request_id)
    member = select_member(identity, team)
    if not member:
        return None, rpc_error(-32602, 'Team access denied', request_id, status=403)
    with store.team_scope(team), store.project_scope(project):
        current = projects.current()
        import features
        on = features.feature_enabled(team, 'forge')   # Forge 关闭时不分发已上架的 Skill Prompt（数据保留）
        active = forge_releases.active_releases() if on and current and current['state'] == 'active' else []
    if method == 'prompts/list':
        return {'prompts': [forge_releases.prompt(release) for release in active]}, None
    match = next((release for release in active if forge_releases.prompt_name(release) == params.get('name')), None)
    if not match:
        return None, rpc_error(-32602, 'Unknown or revoked Forge prompt', request_id)
    return {'description': match['applicability'], 'messages': [
        {'role': 'user', 'content': {'type': 'text', 'text': match['markdown']}}
    ]}, None


@bp.route('/mcp', methods=['GET', 'POST', 'DELETE'], provide_automatic_options=False)
def endpoint():
    if not supported_origin():
        return rpc_error(-32600, 'Origin is not allowed', status=403)
    identity = authenticate()
    if not identity:
        response, status = rpc_error(
            -32000,
            '需要有效的个人 MCP Token（当前令牌无效或已被撤销，请在研序工作台「工具箱 → 个人接入」重新生成后重试）',
            status=401,
            data={'code': 'token_invalid_or_revoked', 'action': 'regenerate_mcp_token'},
        )
        response.headers['WWW-Authenticate'] = 'Bearer realm="Yanxu MCP"'
        return response, status
    if request.method != 'POST':
        return Response(status=405, headers={'Allow': 'POST'})
    if not request.is_json:
        return rpc_error(-32600, 'Content-Type must be application/json', status=415)
    if 'Accept' in request.headers and not request.accept_mimetypes['application/json']:
        return rpc_error(-32600, 'Accept must allow application/json', status=406)
    version = request.headers.get('MCP-Protocol-Version')
    if version and version not in PROTOCOLS and not request.headers.get('Mcp-Method'):
        return rpc_error(
            -32600,
            f"Unsupported MCP-Protocol-Version: {version}. Supported versions: {', '.join(PROTOCOLS)}",
            status=400,
            data={'code': 'unsupported_protocol_version', 'received': version, 'supported_versions': list(PROTOCOLS)},
        )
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
    params = message.get('params', {})
    if not isinstance(params, dict):
        return rpc_error(-32602, 'Invalid params', request_id)
    meta = params.get('_meta')
    body_version = meta.get(MCP_META_PREFIX + 'protocolVersion') if isinstance(meta, dict) else None
    modern = (
        version == MODERN_PROTOCOL or method == 'server/discover' or body_version == MODERN_PROTOCOL
        or request.headers.get('Mcp-Method') is not None or body_version is not None
    )
    if modern:
        headers = {'MCP-Protocol-Version': body_version, 'Mcp-Method': method}
        name_field = {'tools/call': 'name', 'resources/read': 'uri', 'prompts/get': 'name'}.get(method)
        if name_field:
            headers['Mcp-Name'] = params.get(name_field)
        for key, expected in headers.items():
            received = request.headers.get(key)
            if key == 'Mcp-Name' and received and received.startswith('=?base64?') and received.endswith('?='):
                try:
                    received = base64.b64decode(received[9:-2], validate=True).decode('utf-8')
                except ValueError:
                    received = None
            if not isinstance(expected, str) or received != expected:
                return rpc_error(-32020, f'Header mismatch: {key}', request_id, 400)
        if version != MODERN_PROTOCOL:
            return rpc_error(-32022, 'Unsupported protocol version', request_id, 400,
                             {'requested': version, 'supported': list(PROTOCOLS)})
        client_info = meta.get(MCP_META_PREFIX + 'clientInfo')
        if (not isinstance(client_info, dict)
                or not all(isinstance(client_info.get(key), str) for key in ('name', 'version'))
                or not isinstance(meta.get(MCP_META_PREFIX + 'clientCapabilities'), dict)):
            return rpc_error(-32602, 'Invalid MCP client metadata', request_id, 400)
    if 'id' not in message:
        return Response(status=202)
    allowed_scopes = set(identity.get('scopes') or [])
    if modern and method == 'server/discover':
        output = {'supportedVersions': list(PROTOCOLS), 'capabilities': {'tools': {}, 'prompts': {}},
                  'instructions': SERVER_INSTRUCTIONS}
    elif not modern and method == 'initialize':
        client_version = params.get('protocolVersion')
        if not isinstance(client_version, str):
            return rpc_error(-32602, 'protocolVersion is required', request_id)
        if client_version not in PROTOCOLS[1:] and params.get('strictVersion'):
            return rpc_error(
                -32600,
                f"Unsupported MCP protocolVersion: {client_version}. Supported versions: {', '.join(PROTOCOLS)}",
                request_id,
                400,
                data={'code': 'unsupported_protocol_version', 'received': client_version, 'supported_versions': list(PROTOCOLS)},
            )
        negotiated = client_version if client_version in PROTOCOLS[1:] else LEGACY_PROTOCOL
        output = {'protocolVersion': negotiated,
                  'capabilities': {'tools': {}, 'prompts': {}}, 'serverInfo': LEGACY_SERVER_INFO,
                  'instructions': SERVER_INSTRUCTIONS}
    elif method == 'ping':
        output = {}
    elif method in ('prompts/list', 'prompts/get'):
        output, error = forge_prompt(identity, method, params, request_id)
        if error:
            return error
    elif method == 'tools/list':
        hide_papers = _research_project(identity) is False
        output = {'tools': [{'name': name, 'description': description, 'inputSchema': schema,
                             'annotations': {'readOnlyHint': read_only, 'openWorldHint': not read_only}}
                            for name, (description, schema, read_only) in TOOLS.items()
                            if (not allowed_scopes or name in allowed_scopes)
                            and not (name in PAPER_TOOLS and hide_papers)]}
    elif method == 'tools/call':
        name, args = params.get('name'), params.get('arguments', {})
        if not isinstance(name, str) or name not in TOOLS:
            return rpc_error(-32602, 'Unknown tool', request_id)
        if allowed_scopes and name not in allowed_scopes:
            output = result(403, {
                'error': f'当前试点令牌未授权调用工具 {name}',
                'code': 'scope_denied',
                'allowed_scopes': sorted(allowed_scopes),
            })
        elif name in PAPER_TOOLS and isinstance(args, dict) and _research_project(identity, args) is False:
            output = result(403, {'error': RESEARCH_ONLY, 'code': 'feature_disabled'})
        elif not VALIDATORS[name].is_valid(args):
            output = result(400, {'error': '工具参数不符合 inputSchema'})
        else:
            output = invoke(identity, name, args)
    else:
        return rpc_error(-32601, 'Method not found', request_id, 404 if modern else 200)
    if modern:
        output['resultType'] = 'complete'
        output.setdefault('_meta', {})[MCP_META_PREFIX + 'serverInfo'] = SERVER_INFO
    return jsonify(jsonrpc='2.0', id=request_id, result=output)
