import logging
import shutil
"""Loopback-only local workbench. The browser holds no saved model/team secrets."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
import hashlib
import http.cookiejar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
from urllib.parse import urlsplit, parse_qs, quote
import urllib.error
import urllib.request
import uuid
import zipfile

import teamagent as A
import teamctl as C
from agent_local import Projects, PersonalAgent
from agent_memory import Memory, clean

UI=C.bundle_dir() / 'agent-studio.ui.zip'
DEFAULT_HUB=C.PUBLIC_HUB
WORKSPACE_FIELDS = ('dir', 'team_root', 'project_id', 'project_auto')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_team(path, cfg, *, with_status=False):
    """Brief gateway and network interruptions should not take a team view offline."""
    return C.call(path, cfg=cfg, quiet=True, tries=3, timeout=12, retry_budget=18, with_status=with_status)


class TeamSignInRequired(ValueError):
    """The selected team's credentials were rejected."""


class WorkspaceChanged(ValueError):
    """A browser operation belongs to a previous workspace."""


class Studio:
    def __init__(self,home=None):
        self.home=Path(home or C.HOME);self.home.mkdir(parents=True,exist_ok=True)
        self.projects=Projects(self.home);self.memory=Memory(self.home)
        for task in self.projects.interrupted_tasks():
            self.projects.update(task['id'],'paused',note='上次执行中断，可从已有文件继续')
        self.acfg=A.load_acfg();self.lock=threading.RLock();self.events=deque(maxlen=800)
        self.agents={};self.threads={};self.team=None;self.sequence=0
        self.command_requests = {}
        self.closed=threading.Event();self.server=None;self.token=secrets.token_urlsafe(32)
        self.update_state='等待检查';self.update_pending=False;self.installing=False;self.restart=False
        self.last_update=0;self.last_presence=0;self.last_shared=0;self.remote_state={};self.error=''
        self.sync_lock=threading.Lock();self.team_cache=None
        self.account=None;self.account_hub=None;self.account_http=None;self.team_context=uuid.uuid4().hex
        self.request_workspace = ContextVar('studio_request_workspace', default=None)
        self.account_cookies = self.home / 'account-session.cookies'
        self.workspace_error = ''
        self.reminder_proc=None;self.open_request=None  # 桌面待办提醒窗(独立进程)与它请求打开的事项
        self.auth_open = False
        identity=self.home/'identity.json'
        try:self.node_id=json.loads(identity.read_text(encoding='utf-8'))['id']
        except (OSError,ValueError,KeyError):
            self.node_id=uuid.uuid4().hex;identity.write_text(json.dumps({'id':self.node_id}),encoding='utf-8')
        cfg = self.cfg()
        if cfg.get('hub') and cfg.get('token') and not cfg.get('dir'):
            try:
                self.save_workspace(self.prepare_workspace(cfg))
                cfg = self.cfg()
            except (OSError, ValueError) as exc:
                self.workspace_error = str(exc)
        if cfg.get('hub') and cfg.get('account_origin') == C.current_server_url(cfg['hub']) and self.account_cookies.is_file():
            try:
                jar = http.cookiejar.LWPCookieJar(str(self.account_cookies))
                jar.load()
                if jar:
                    self.account_hub = self.site_origin(cfg['hub'])
                    self.account_http = self.account_opener(jar)
            except (OSError, ValueError):
                self.clear_account()

    def cfg(self):
        if not Path(C.CFG).is_file():return {}
        try:return dict(C.load(),_node=self.node_id)
        except SystemExit:return {}

    def event(self,scope,event):
        with self.lock:
            self.sequence+=1
            self.events.append(dict(event,scope=scope,seq=self.sequence,text=clean(event.get('text',''),2000)))

    def notice(self,text):self.event('system',dict(kind='log',text=text,ts=time.time()))

    def pending_sync_list(self, cfg=None):
        from teamagent_pkg.agent_runtime import load_pending_done_store, pending_team_key
        cfg = self.cfg() if cfg is None else cfg
        cur_team = pending_team_key(cfg) if cfg.get('hub') and cfg.get('token') else ''
        cur_proj = str(cfg.get('project_id') or 'default')
        out = []
        for rec in load_pending_done_store().values():
            if not isinstance(rec, dict):
                continue
            out.append({
                'key': rec.get('key', ''),
                'project_id': rec.get('project_id', 'default'),
                'task_id': rec.get('task_id'),
                'title': rec.get('title', ''),
                'run_id': rec.get('run_id', ''),
                'artifact_rev': rec.get('artifact_rev', 0),
                'artifact_sha': rec.get('artifact_sha', ''),
                'attempts': rec.get('attempts', 0),
                'updated_at': rec.get('updated_at', 0),
                'matches_current_project': bool(cur_team and rec.get('team_key') == cur_team and str(rec.get('project_id') or 'default') == cur_proj),
            })
        return out

    def busy(self):
        return self.installing or any(
            (self.threads.get(ident) and self.threads[ident].is_alive()) or a.running or a.pending_done
            for ident, a in self.agents.items()
        )

    def team_running(self):
        return bool(self.team and (self.threads[self.team.parent_id].is_alive() or self.team.running or self.team.pending_done))

    @staticmethod
    def site_origin(address):
        parts = urlsplit(C.current_server_url(str(address).strip()))
        if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password
                or parts.path.rstrip('/') not in ('', '/app') or parts.query or parts.fragment):
            raise ValueError('请输入团队站点地址，例如 https://example.com')
        return parts._replace(path='').geturl()

    @staticmethod
    def account_opener(jar):
        return urllib.request.build_opener(NoRedirect(), urllib.request.HTTPCookieProcessor(jar))

    def clear_account(self):
        self.account = self.account_hub = self.account_http = None
        self.account_cookies.unlink(missing_ok=True)

    def persist_account(self, jar):
        temp = self.account_cookies.with_suffix('.tmp')
        try:
            jar.save(str(temp))
            os.replace(temp, self.account_cookies)
        finally:
            temp.unlink(missing_ok=True)

    def account_call(self, path, body=None, *, hub=None, opener=None):
        hub=hub or self.account_hub
        opener=opener or self.account_http
        if not opener:raise ValueError('请先登录账号')
        request=urllib.request.Request(hub+'/api/accounts/'+path,
            data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        try:
            try:
                with opener.open(request,timeout=15) as r:reply=json.load(r)
            except urllib.error.HTTPError:
                raise
            except OSError as first:
                proxy=urllib.request.getproxies().get('https')
                if not proxy:raise
                # 系统代理不可用时直连重试一次（代理软件未运行或拦截了域名）
                direct=urllib.request.build_opener(urllib.request.ProxyHandler({}),*[h for h in opener.handlers if not isinstance(h,urllib.request.ProxyHandler)])
                try:
                    with direct.open(request,timeout=15) as r:reply=json.load(r)
                except urllib.error.HTTPError:
                    raise
                except OSError:
                    raise OSError(f'经代理 {proxy} 连接失败（{first}），直连也失败') from first
        except urllib.error.HTTPError as e:
            try:message=json.load(e).get('error')
            except (ValueError,AttributeError):message=None
            if e.code==401 and opener is self.account_http:
                self.clear_account()
            raise ValueError(message or f'账号服务返回 {e.code}') from None
        except OSError as e:
            raise ValueError(f'无法连接账号服务：{clean(str(e),160)}。请检查网络或代理设置') from None
        except ValueError:
            raise ValueError('账号服务返回的内容无法识别，请检查团队地址') from None
        if not isinstance(reply,dict) or not reply.get('ok'):raise ValueError('账号服务返回异常')
        return reply

    def account_workspace(self, path, d):
        if path == 'logout':
            return self.sign_out()
        with self.lock:
            cfg=self.cfg()
            if path=='teams':
                me = self.account_call('me')
                self.account = me['account']
                return {'account': self.account, 'teams': self.account_call('teams')['teams'], 'legal': me.get('legal') or {}}
            if path=='consent':
                return {'legal': self.account_call('consent', {'agree': True, 'version': str(d.get('version') or '')})['legal']}
            if path == 'captcha':
                hub = self.site_origin(d.get('hub') or cfg.get('hub') or DEFAULT_HUB)
                jar = http.cookiejar.LWPCookieJar()
                return self.account_call('captcha', hub=hub, opener=self.account_opener(jar))
            if path == 'register/code':
                hub = self.site_origin(d.get('hub') or cfg.get('hub') or DEFAULT_HUB)
                jar = http.cookiejar.LWPCookieJar()
                body = {k: d.get(k) for k in ('email', 'captcha_id', 'captcha') if d.get(k) is not None}
                return self.account_call('register/code', body, hub=hub, opener=self.account_opener(jar))
            if self.team_running():raise ValueError('请先停止本机团队 Agent，保存进度后再切换')
            if path in ('login', 'register'):
                hub = self.site_origin(d.get('hub') or cfg.get('hub') or DEFAULT_HUB)
                jar = http.cookiejar.LWPCookieJar()
                opener = self.account_opener(jar)
                body = {k: d.get(k) for k in ('username', 'password', 'name', 'email', 'email_code', 'captcha_id', 'captcha') if d.get(k) is not None}
                if path == 'register':
                    if d.get('agree') not in (True, '1', 'on'):
                        raise ValueError('请先阅读并勾选同意《用户协议》和《隐私政策》')
                    body['agree'] = True
                account = self.account_call(path, body, hub=hub, opener=opener)['account']
                teams=self.account_call('teams',hub=hub,opener=opener)['teams']
                keep_team = (cfg.get('account_id') == account['id'] and C.current_server_url(cfg.get('hub')) == hub
                             and any(t['id'] == cfg.get('account_team') for t in teams))
                if not keep_team:
                    self.remember_workspace(cfg)
                    C.save({'hub': hub, 'account_origin': hub})
                elif cfg.get('account_origin') != hub:
                    cfg.update(hub=hub, account_origin=hub, relay_url=C.current_server_url(cfg.get('relay_url', '')))
                    self.save_workspace(cfg)
                self.persist_account(jar)
                self.account,self.account_hub,self.account_http=account,hub,opener
                if not keep_team:
                    self.reset_team()
                return {'account':account,'teams':teams}
            if path == 'leave':
                self.remember_workspace(cfg)
                conn = {'hub': cfg.get('hub') or self.account_hub or DEFAULT_HUB}
                if self.account_hub:
                    conn['account_origin'] = self.account_hub
                C.save(conn)
                self.reset_team()
                return {}
            tid = None
            created = {}
            if path == 'token':
                target = {'hub': self.site_origin(d.get('hub') or cfg.get('hub') or DEFAULT_HUB),
                          'token': str(d.get('token') or '').strip()}
                if not target['token']:
                    raise ValueError('请输入成员令牌')
            elif path in ('enter', 'create', 'join'):
                if not self.account:
                    self.account = self.account_call('me')['account']
                if path == 'create':
                    kind = d.get('kind') if d.get('kind') in ('general', 'dev', 'research') else 'general'
                    created = self.account_call('teams', {'name': d.get('name'), 'kind': kind})
                    tid = created['team_id']
                elif path == 'join':
                    tid = self.account_call('join', {'code': d.get('code')})['team_id']
                else:
                    tid = str(d.get('team_id') or '')
                if not re.fullmatch('[a-f0-9]{32}', tid):
                    raise ValueError('团队标识无效')
                result = self.account_call('enter', {'team_id': tid, 'desktop': True})
                target = {'hub': self.account_hub, 'token': result['token'], 'account_team': tid,
                          'account_id': self.account['id'], 'account_origin': self.account_hub, 'relay_url': result.get('relay_url', ''),
                          'relay_key': result.get('relay_key', '')}
            else:
                raise ValueError('操作不存在')
            current = self.remote('/api/team', cfg=target)['team']['id']
            if tid and current != tid:
                raise ValueError('团队身份不匹配')
            self.remember_workspace(cfg)
            target = self.prepare_workspace(target, verify_project=True)
            self.save_workspace(target)
            if path == 'token':
                self.clear_account()
            self.reset_team()
            return {'team_id': current, **({'model_account': created['model_account']} if created.get('model_account') else {})}

    def sign_out(self):
        with self.lock:
            context = self.team_context
            team = self.team
            thread = self.threads.get(team.parent_id) if team else None
            if thread and thread.is_alive():
                team.stop.set()
        if thread:
            thread.join(timeout=12)
        with self.lock:
            if context != self.team_context:
                raise ValueError('团队连接已变化，请重新发起退出')
            active = team and ((thread and thread.is_alive()) or team.running.keys() - team.pending_done.keys())
            if active:
                raise ValueError('团队 Agent 正在保存进度，请稍后重试退出')
            cfg = self.cfg()
            hub = cfg.get('hub') or self.account_hub or DEFAULT_HUB
            opener, account_hub = self.account_http, self.account_hub
            self.remember_workspace(cfg)
            C.save({'hub': hub})
            self.clear_account()
            (self.home / 'studio-resume.json').unlink(missing_ok=True)
            self.reset_team()
        if opener:
            try:
                self.account_call('logout', {}, hub=account_hub, opener=opener)
            except ValueError:
                pass
        return {}

    def workspace_path(self,cfg):
        key=self.workspace_key(cfg)
        return self.home/('workspace-'+key+'.json')

    @staticmethod
    def workspace_key(cfg, origin=None):
        origin = origin or C.workspace_origins(cfg['hub'])[0]
        return hashlib.sha256((origin+'|'+cfg['token']).encode()).hexdigest()[:24]

    def remember_workspace(self,cfg):
        if cfg.get('hub') and cfg.get('token') and (cfg.get('dir') or cfg.get('team_root')):
            self.workspace_path(cfg).write_text(json.dumps({k: cfg[k] for k in WORKSPACE_FIELDS if k in cfg}), encoding='utf-8')

    def workspace_root(self, value):
        root = Path(value).expanduser().resolve()
        if root == Path(root.anchor) or root == Path.home():
            raise ValueError('请选择具体团队文件夹')
        projects_dir = str(root) + '.projects'
        for project in self.projects.list():
            if C.paths_overlap(root, project['root']) or C.paths_overlap(projects_dir, project['root']):
                raise ValueError('团队目录不能与个人项目重叠')
        return root

    def prepare_workspace(self, cfg, verify_project=False):
        cfg = {**cfg, 'hub': self.site_origin(cfg['hub'])}
        if not cfg.get('dir') and not cfg.get('team_root'):
            for origin in C.workspace_origins(cfg['hub']):
                path = self.home / ('workspace-'+self.workspace_key(cfg, origin)+'.json')
                try:
                    saved = json.loads(path.read_text(encoding='utf-8'))
                    cfg = {**{k: saved[k] for k in WORKSPACE_FIELDS if k in saved}, **cfg}
                    break
                except (OSError, ValueError, TypeError):
                    continue
        root = cfg.get('team_root') or cfg.get('dir')
        if not root:
            base = self.home / 'team-workspaces'
            if cfg.get('account_team') and cfg.get('account_id'):
                root = base / hashlib.sha256(cfg['hub'].encode()).hexdigest()[:16] / str(cfg['account_id']) / cfg['account_team']
            else:
                root = base / self.workspace_key(cfg)
        cfg['team_root'] = str(self.workspace_root(root))
        pid = str(cfg.get('project_id') or 'default')
        if pid != 'default' and (not re.fullmatch('[a-f0-9]{32}', pid) or verify_project and not any(
                p['id'] == pid for p in self.remote('/api/projects', cfg=dict(cfg, project_id='default'))['projects'])):
            pid = 'default'
        return C.project_config(cfg, pid)

    def save_workspace(self, cfg):
        cfg.pop('_node', None)
        self.remember_workspace(cfg)
        C.save(cfg)
        self.workspace_error = ''

    def reset_team(self):
        self.team_context=uuid.uuid4().hex
        self.team_cache=None;self.open_request=None;self.remote_state={}
        self.last_presence=self.last_shared=0
        self.events=deque((e for e in self.events if e['scope']!='team'),maxlen=800)
        if self.team:
            ident=self.team.parent_id
            self.agents.pop(ident,None);self.threads.pop(ident,None);self.team=None
        self.stop_reminder()
        self.start_reminder()

    def remote(self,path,body=None,*,cfg=None):
        cfg=self.request_cfg() if cfg is None else cfg
        if not cfg.get('hub') or not cfg.get('token'):
            raise TeamSignInRequired('请先登录团队')
        if body is None:
            r, status = read_team(path, cfg, with_status=True)
            if status == 401:
                error = r.get('error') if isinstance(r, dict) else None
                raise TeamSignInRequired(str(error or '团队登录已失效，请重新登录'))
        else:
            r = C.call(path,body,cfg=cfg,quiet=True,tries=1,timeout=12)
        if not isinstance(r,dict) or not r.get('ok'):
            message=r.get('error') if isinstance(r,dict) else None
            raise ValueError(str(message or '团队服务暂时无法连接'))
        return r

    def request_cfg(self):
        cfg = self.request_workspace.get()
        return self.cfg() if cfg is None else cfg

    HUB_GET=__import__('re').compile(r'/api/(tasks/\d+/executor|agents|orchestration|contracts|me/todo|notifications(/unread)?|human/(tasks(/\d+)?|gates|suggest|audit)|assets(/inbox|/\d+/text)?|jobs/\d+(/stream)?|issues(/(summary|options|\d+))?|papers(/mine|/board|/agent-context|/\d+(/(statement|export|work|output|similarity|package|manuscript))?|/sections/\d+(/(revisions/\d+|quality))?)?)(\?[^#]*)?')
    HUB_POST=__import__('re').compile(r'/api/(tasks|notifications/(read-all|\d+/(read|dismiss|snooze|mute))|schedules/apply|admin/(replan|dispatch|recover)|contracts(/\d+/(agree|reject|withdraw))?|human/(tasks(/\d+(/(start|submit|agent|web-ai))?)?|submissions/\d+/(review|precheck)|gates(/\d+/cancel)?|plan)|assets/\d+(/(delete|distribute|ack|signed-url))?|issues(/\d+/(resolve|reopen|close|withdraw|forward|comment))?|papers(/\d+(/(sections|refs(/verify-all)?|plan|rebalance|triage|proposal|check|export|work|schedule|search|import-refs|dispatch-writing|presubmit|package(/(settings|generate|block/\d+))?))?|/sections/\d+(/(lock|save|ai|submit|review|reopen|comments|suggestions|delete|result|split|cite-check|cite-confirm))?|/suggestions/\d+/(accept|dismiss)|/comments/\d+/resolve|/refs/\d+/(delete|verify)|/links/\d+/delete|/search/\d+/add)?)')

    def hub(self,path,body=None):
        """人员协同、资料库与团队问题的白名单代理: 令牌留在本机, 页面只能访问这些接口。"""
        if not (self.HUB_POST if body is not None else self.HUB_GET).fullmatch(str(path)):raise ValueError('不支持的团队接口')
        if body is not None and str(path).startswith('/api/papers/'):
            # 论文正文的版本冲突要把对方版本带回页面供合并, 其余错误照常抛出
            cfg=self.request_cfg()
            if not cfg.get('hub') or not cfg.get('token'):raise ValueError('请先在设置中连接团队')
            r=C.call(path,body,cfg=cfg,quiet=True,tries=1,timeout=30)
            if isinstance(r,dict) and not r.get('ok') and isinstance(r.get('conflict'),dict):return {'paper_error':str(r.get('error') or '正文已被更新'),'conflict':r['conflict']}
            if not isinstance(r,dict) or not r.get('ok'):raise ValueError(str((r or {}).get('error') or '团队服务暂时无法连接'))
            return r
        return self.remote(path,body)

    def hub_raw(self,path,data=None,headers=None,timeout=60):
        cfg=self.request_cfg()
        if not cfg.get('hub') or not cfg.get('token'):raise ValueError('请先在设置中连接团队')
        import urllib.request,urllib.error
        req=urllib.request.Request(C.current_server_url(cfg['hub']).rstrip('/')+path,data=data,method='GET' if data is None else 'POST')
        for k,v in dict(headers or {},Authorization='Bearer '+cfg['token']).items():req.add_header(k,v)
        req.add_header('X-Project-ID',cfg.get('project_id') or 'default')
        try:
            with C._safe_urlopen(req,timeout=timeout) as r:return r.read(),r.headers.get('Content-Type','')
        except urllib.error.HTTPError as e:
            try:msg=json.loads(e.read().decode('utf-8','replace')).get('error')
            except ValueError:msg=None
            raise ValueError(msg or f'团队服务返回 {e.code}')
        except OSError as e:raise ValueError('团队服务暂时无法连接: '+clean(str(e),120))

    def hub_image(self,aid):
        data,mime=self.hub_raw(f'/api/assets/{int(aid)}/file?inline=1')
        mime=mime.split(';')[0].strip()
        if mime not in ('image/png','image/jpeg','image/gif','image/webp'):raise ValueError('该文件不是可预览的图片')
        import base64
        return {'url':f'data:{mime};base64,'+base64.b64encode(data).decode()}

    def hub_download(self,aid,name,repro=None):
        """保存到 下载/TeamAgent, 同名文件自动编号, 然后在资源管理器中定位。repro 为论文编号时下载该论文的复现包。"""
        source=f'/api/papers/{int(repro)}/repro-bundle?download=1' if repro else f'/api/assets/{int(aid)}/file'
        data,_=self.hub_raw(source,timeout=300 if repro else 180)
        folder=Path.home()/'Downloads'/'TeamAgent';folder.mkdir(parents=True,exist_ok=True)
        base=''.join('_' if c in '<>:"/\\|?*' or ord(c)<32 else c for c in str(name or 'file'))[:120].strip(' .') or 'file'
        stem,suffix=os.path.splitext(base);target=folder/base;n=1
        while target.exists():target=folder/f'{stem} ({n}){suffix}';n+=1
        target.write_bytes(data)
        if sys.platform=='win32':
            import subprocess
            subprocess.Popen(['explorer','/select,'+str(target)])
        return {'path':str(target)}

    def hub_upload(self,name,data,fields):
        boundary='----teamagent'+uuid.uuid4().hex
        head=lambda extra:('--'+boundary+'\r\nContent-Disposition: form-data; '+extra+'\r\n').encode()
        parts=[head(f'name="{k}"')+b'\r\n'+str(v).encode()+b'\r\n' for k,v in fields.items() if v not in (None,'')]
        safe=''.join('_' if c in '"\r\n' else c for c in name)
        parts.append(head(f'name="file"; filename="{safe}"\r\nContent-Type: application/octet-stream')+b'\r\n'+data+b'\r\n')
        parts.append(('--'+boundary+'--\r\n').encode())
        body,_=self.hub_raw('/api/assets',b''.join(parts),{'Content-Type':'multipart/form-data; boundary='+boundary},timeout=300)
        r=json.loads(body.decode('utf-8'))
        if not r.get('ok'):raise ValueError(r.get('error') or '上传失败')
        return r

    def _refresh_team_sync(self, cfg, key, cache):
        try:
            paths = {'overview': '/api/overview', 'events': '/api/events', 'chat': '/api/chat',
                     'logs': '/api/logs', 'repo': '/api/repo/tree', 'team_projects': '/api/projects',
                     'humans': '/api/human/tasks'}
            fetched, errors = {}, {}
            with ThreadPoolExecutor(max_workers=7) as pool:
                futures = {name: pool.submit(self.remote, path, cfg=cfg) for name, path in paths.items()}
                for name, future in futures.items():
                    try:
                        fetched[name] = future.result()
                    except TeamSignInRequired:
                        if name == 'overview':
                            raise
                        errors[name] = '需要重新登录'
                    except Exception as e:
                        if name == 'overview':
                            raise
                        errors[name] = clean(str(e), 180)
            overview = fetched['overview']
            result = dict(key=key, overview=overview['overview'], me=overview['me'], features=overview.get('features') or {}, my_todo=overview.get('my_todo'),
                          team_id=overview.get('team_id'), project_id=overview.get('project_id', 'default'),
                          project_state=overview.get('project_state'), synced=time.time(), offline=False, errors=errors)
            for name in ('events', 'chat', 'logs', 'repo', 'team_projects', 'humans'):
                if name in fetched:
                    result[name] = fetched[name]
            cache.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        except TeamSignInRequired:
            if self.team_cache and self.team_cache.get('key') == key:
                self.team_cache = None
            raise
        except (ValueError, OSError, KeyError) as e:
            try:
                result = json.loads(cache.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                raise ValueError('团队暂时无法连接，尚无本机缓存') from e
            result.pop('error', None)
            result.update(offline=True, connection_error=clean(str(e), 180))
        result['checked'] = time.time()
        if key == self.team_snapshot_key(self.cfg()):
            self.team_cache = result
        return result

    @staticmethod
    def team_snapshot_key(cfg):
        scope = (cfg.get('hub', ''), cfg.get('token', ''), cfg.get('project_id') or 'default')
        return hashlib.sha256('|'.join(scope).encode()).hexdigest()[:24]

    def team_snapshot(self, force=False):
        cfg=self.request_cfg()
        key=self.team_snapshot_key(cfg)
        cache=self.home/('team-cache-'+key+'.json')
        now=time.time()
        if not force and self.team_cache and self.team_cache.get('key')==key and now-self.team_cache.get('checked',0)<15:
            return self.team_cache
        # Stale-while-revalidate: serve warm memory or disk cache immediately (<5ms) while refreshing in background
        stale = None if force else (self.team_cache if (self.team_cache and self.team_cache.get('key')==key) else None)
        if not force and stale is None and cache.is_file():
            try:
                stale = json.loads(cache.read_text(encoding='utf-8'))
                if isinstance(stale, dict) and stale.get('overview'):
                    stale['key'] = key
                    self.team_cache = stale
                else:
                    stale = None
            except (OSError, ValueError):
                stale = None
        if stale is not None:
            if not getattr(self, '_team_refreshing', False):
                self._team_refreshing = True
                def _bg():
                    try:
                        with self.sync_lock:
                            self._refresh_team_sync(cfg, key, cache)
                    except Exception:
                        pass
                    finally:
                        self._team_refreshing = False
                threading.Thread(target=_bg, daemon=True).start()
            return stale
        with self.sync_lock:
            if not force and self.team_cache and self.team_cache.get('key')==key and time.time()-self.team_cache.get('checked',0)<15:
                return self.team_cache
            return self._refresh_team_sync(cfg, key, cache)

    def import_shared(self,items,cfg=None):
        cfg=self.cfg() if cfg is None else cfg
        ns=cfg.get('hub','')+'|'+cfg.get('token','')+'|'+cfg.get('project_id','default')
        tid=hashlib.sha256(ns.encode()).hexdigest()[:16]
        self.memory.sync_shared(items,ns,team_id=tid)

    def forge(self,personal=None):
        from forge_runtime import engine
        cfg=self.request_cfg()
        if personal:
            project=next((p for p in self.projects.list() if p['id']==personal),None)
            if not project:raise ValueError('个人项目不存在')
            cfg={'_personal':True,'dir':project['root']}
        return engine(self.home,cfg)

    def make_agent(self,scope,task=None):
        kw=dict(observer=lambda e:self.event(scope,e),restart_hook=self.request_restart,
                command_review=lambda stop, task, cwd, command: self.review_command(scope, stop, task, cwd, command))
        if task is not None:
            agent=PersonalAgent(dict(self.acfg),lambda _:None,self.projects,task,**kw)
        else:
            agent=A.Agent(self.team_model(),lambda _:None,**kw)
            agent.node_id=self.node_id
            agent.check_update=lambda cfg:None
            agent.maybe_restart=lambda:False
        self.agents[agent.parent_id]=agent
        return agent

    def review_command(self, scope, stop, task, cwd, command):
        ident = uuid.uuid4().hex
        request = dict(id=ident, scope=scope, task=task['id'], title=clean(task.get('title'), 180),
                       cwd=cwd, command=clean(command, 2000), expires=time.time()+90)
        decision = threading.Event()
        with self.lock:
            self.command_requests[ident] = (request, decision, stop)
        self.event(scope, dict(kind='log', text=f"任务 #{task['id']} 等待命令确认", ts=time.time()))
        until = time.monotonic()+90
        try:
            while not stop.is_set() and time.monotonic() < until:
                if decision.wait(.25):
                    return request['approved'] and not stop.is_set() and time.monotonic() < until
            return False
        finally:
            with self.lock:
                self.command_requests.pop(ident, None)

    def decide_command(self, ident, approved):
        with self.lock:
            entry = self.command_requests.pop(ident, None)
            if not entry:
                raise ValueError('命令确认已过期或已处理')
            request, decision, stop = entry
            request['approved'] = approved is True and not stop.is_set()
            decision.set()
            self.event(request['scope'], dict(kind='log', text=f"任务 #{request['task']} 的命令已{'批准' if request['approved'] else '拒绝'}", ts=time.time()))

    def team_model(self):
        return A.resolve_model_config(self.acfg, self.cfg(), scope='team')

    def resolve_model(self, scope='auto'):
        return A.resolve_model_config(self.acfg, self.cfg(), scope=scope)

    def model_ready(self, config=None):
        c=self.acfg if config is None else config
        if not c.get('llm_base') or not c.get('llm_key'):raise ValueError('请先在设置中配置模型地址和密钥')

    def start_team(self):
        with self.lock:
            if self.update_pending:raise ValueError('更新等待生效，暂不接受新任务')
            cfg = self.cfg()
            if not cfg.get('token'):raise ValueError('请先连接团队')
            if not cfg.get('dir'):
                self.save_workspace(self.prepare_workspace(cfg))
            self.model_ready(self.team_model())
            if self.team and (self.threads[self.team.parent_id].is_alive() or self.team.running or self.team.pending_done):raise ValueError('团队 Agent 正在运行或停止中')
            self.team=self.make_agent('team')
            thread=threading.Thread(target=self.team.loop,daemon=True);self.threads[self.team.parent_id]=thread;thread.start()

    def start_task(self,ident):
        with self.lock:
            if self.update_pending:raise ValueError('更新等待生效，暂不接受新任务')
            self.model_ready();task=self.projects.task(int(ident))
            if not task:raise ValueError('任务不存在')
            if task['status']=='done':raise ValueError('任务已完成，请创建新任务')
            active=[a for key,a in self.agents.items() if isinstance(a,PersonalAgent) and self.threads[key].is_alive()]
            if len(active)>=max(1,min(6,int(self.acfg.get('parallel',3)))):raise ValueError('个人项目并发已满')
            if any(a.projects.task(a.task_id)['project']==task['project'] for a in active):raise ValueError('同一项目已有任务在执行，请等待或停止它')
            agent=self.make_agent('personal',task['id'])
            # Reserve before starting the thread so update checks cannot race startup.
            agent.running[task['id']]=task['title']
            thread=threading.Thread(target=agent.execute,daemon=True);self.threads[agent.parent_id]=thread;thread.start()

    def request_restart(self):
        with self.lock:
            cfg=self.cfg()
            resume=bool(self.team and not self.team.stop.is_set() and self.threads[self.team.parent_id].is_alive())
            if resume:
                marker=dict(team=hashlib.sha256((cfg.get('hub','')+'|'+cfg.get('token','')).encode()).hexdigest(),ts=time.time())
                (self.home/'studio-resume.json').write_text(json.dumps(marker),encoding='utf-8')
            else:(self.home/'studio-resume.json').unlink(missing_ok=True)
            self.restart=True

    def resume_update(self):
        marker=self.home/'studio-resume.json'
        try:
            value=json.loads(marker.read_text(encoding='utf-8'))
            marker.unlink(missing_ok=True)
            cfg=self.cfg()
            identity=hashlib.sha256((cfg.get('hub','')+'|'+cfg.get('token','')).encode()).hexdigest()
            if value.get('team')==identity and 0<=time.time()-value.get('ts',0)<300:
                self.start_team();self.notice('已恢复更新前运行的团队 Agent')
        except FileNotFoundError:pass
        except (OSError,ValueError,TypeError) as e:self.notice('更新后恢复 Agent 失败：'+str(e)[:180])

    def write_lease(self):
        value={'pid':os.getpid(),'ts':time.time(),'port':self.server.server_port,'token':self.token}
        path=self.home/'studio-running.json';temp=path.with_suffix('.tmp')
        temp.write_text(json.dumps(value),encoding='utf-8')
        try:temp.chmod(0o600)
        except OSError:pass
        os.replace(temp,path)

    def _prune_personal_agents(self):
        done_keys=[k for k,a in self.agents.items() if isinstance(a,PersonalAgent) and not self.threads[k].is_alive() and not a.running]
        for k in done_keys[:-12]:
            self.agents.pop(k,None);self.threads.pop(k,None)

    def state(self,since=0, *, project=None, task_limit=50, task_offset=0):
        with self.lock:
            self._prune_personal_agents()
            cfg=self.cfg()
            agents=[]
            for ident,a in self.agents.items():
                with a._event_lock:
                    agents.append(dict(id=ident,scope='personal' if isinstance(a,PersonalAgent) else 'team',
                                       alive=self.threads[ident].is_alive(),stopping=a.stop.is_set(),stats=dict(a.stats),children=[dict(c) for c in a.children.values()]))
            settings={k:self.acfg.get(k) for k in ('llm_base','model','parallel','max_steps','allow_run','confirm_commands','browser_enabled','design_preferences','team_experience','ui_theme')}
            settings.update(key_saved=bool(self.acfg.get('llm_key')),hub=C.current_server_url(cfg.get('hub','')),directory=cfg.get('dir',''),token_saved=bool(cfg.get('token')),project_id=cfg.get('project_id','default'),project_auto=bool(cfg.get('project_auto')))
            settings.update(reminder_overlay=bool(self.acfg.get('reminder_overlay',True)),reminder_opacity=reminder_alpha(self.acfg),
                            account=self.account, account_session=bool(self.account_http), account_hub=self.account_hub,
                            account_team=cfg.get('account_team'), team_context=self.team_context, workspace_error=self.workspace_error)
            tasks = self.projects.task_page(project, task_limit, task_offset) if project else {'tasks': self.projects.tasks()}
            return dict(version=A.AGENT_VERSION,build=C.BUILD,version_display=C.version_display(),node_id=self.node_id,settings=settings,agents=agents,events=[e for e in self.events if e['seq']>since],
                        projects=self.projects.list(),**tasks,update=self.update_state,update_pending=self.update_pending,
                        approvals=[dict(r) for r, _, stop in self.command_requests.values() if not stop.is_set()],
                        pending_sync=self.pending_sync_list(cfg),
                        installing=self.installing,busy=self.busy(),remote=self.remote_state,open_request=self.open_request,
                        reminder_running=bool(self.reminder_proc and self.reminder_proc.poll() is None))

    # ---- 桌面待办提醒 ----
    def start_reminder(self):
        """启动半透明置顶的桌面待办窗。它用本机成员配置直接读取 /api/me/todo, Studio 退出时随之退出。"""
        if self.auth_open or not self.cfg().get('token') or not self.acfg.get('reminder_overlay',True) or (self.reminder_proc and self.reminder_proc.poll() is None):return
        import subprocess
        try:
            rem_cmd=[sys.executable,'--reminder','--parent',str(os.getpid())] if C.is_frozen() else [sys.executable,str(Path(__file__).with_name('teamagent.py')),'--reminder','--parent',str(os.getpid())]
            self.reminder_proc=subprocess.Popen(rem_cmd,
                                                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except OSError as e:self.notice('桌面待办提醒启动失败：'+clean(str(e),120))

    def stop_reminder(self):
        p,self.reminder_proc=self.reminder_proc,None
        if p and p.poll() is None:
            p.terminate()
            try:p.wait(timeout=3)
            except Exception:pass
        (self.home/'reminder.lock').unlink(missing_ok=True)

    def reminder_settings(self,d):
        with self.lock:
            acfg=dict(self.acfg)
            if 'enabled' in d:acfg['reminder_overlay']=bool(d['enabled'])
            if 'opacity' in d:acfg['reminder_opacity']=max(.4,min(1.0,float(d['opacity'])))
            A.save_acfg(acfg);self.acfg=acfg
        if acfg.get('reminder_overlay',True):self.start_reminder()
        else:self.stop_reminder()

    def set_auth_open(self, open_):
        if self.auth_open == open_:
            return
        self.auth_open = open_
        if not open_:
            self.start_reminder()
        elif self.reminder_proc:
            self.stop_reminder()

    def save_settings(self,d):
        with self.lock:
            if self.busy():raise ValueError('请先停止任务，再修改连接或执行设置')
            previous=self.cfg();cfg=dict(previous);acfg=dict(self.acfg)
            old_identity=(C.current_server_url(cfg.get('hub')),cfg.get('token'))
            if cfg.get('account_team') and not str(d.get('token','')).strip():
                d={k:v for k,v in d.items() if k not in ('hub','directory')}
            if self.team_running() and (str(d.get('token','')).strip() or
                    any(d.get(k) and d[k]!=cfg.get(ck) for k,ck in (('hub','hub'),('directory','dir')))):
                raise ValueError('请先停止本机团队 Agent，再修改团队连接')
            for key in ('llm_base','model','design_preferences'):
                if key in d:acfg[key]=str(d[key]).strip()[:2000]
            acfg['llm_base']=C.current_server_url(acfg.get('llm_base',''))
            for key in ('allow_run','confirm_commands','browser_enabled','team_experience'):
                if key in d:acfg[key]=bool(d[key])
            for key,low,high in (('parallel',1,6),('max_steps',1,100)):
                if key in d:acfg[key]=max(low,min(high,int(d[key])))
            if str(d.get('llm_key','')).strip():acfg['llm_key']=str(d['llm_key']).strip()
            if acfg.get('llm_base') and urlsplit(acfg['llm_base']).scheme not in ('http','https'):raise ValueError('模型地址需要http或https')
            if d.get('hub'):
                cfg['hub']=self.site_origin(d['hub'])
            if str(d.get('token','')).strip():
                cfg['token']=str(d['token']).strip()
                cfg.setdefault('hub', DEFAULT_HUB)
            switched = old_identity != (C.current_server_url(cfg.get('hub')), cfg.get('token'))
            selected_dir = str(d.get('directory') or '').strip()
            if switched:
                if cfg.get('hub') and cfg.get('token'):
                    self.remote('/api/team', cfg=dict(cfg, project_id='default'))
                self.remember_workspace(previous)
                cfg['project_id']='default';cfg['project_auto']=False
                for k in ('account_team', 'account_id', 'account_origin', 'relay_url', 'relay_key', 'dir', 'team_root'):
                    cfg.pop(k, None)
            if selected_dir and selected_dir != previous.get('dir'):
                cfg['team_root'] = str(self.workspace_root(selected_dir))
            if cfg.get('hub') and cfg.get('token'):
                self.save_workspace(self.prepare_workspace(cfg))
            elif cfg:
                cfg.pop('_node', None)
                C.save(cfg)
            A.save_acfg(acfg);self.acfg=acfg
            if self.team and not self.team.running and not self.team.pending_done:
                self.team.acfg = self.team_model()
            if switched:
                self.clear_account()
                self.reset_team()
        self.notice('设置已保存，密钥保留在本机配置中')

    def install(self,kind):
        with self.lock:
            if self.busy():raise ValueError('请在所有任务空闲时安装组件')
            self.installing=True
        def work():
            try:
                if not shutil.which('node') or not shutil.which('npm'):
                    raise RuntimeError(NODE_MISSING)
                if kind in ('preview','all'):
                    import agent_design;agent_design.install_preview(self.notice)
                if kind in ('mcp','all'):
                    import agent_browser;agent_browser.install(self.notice)
                if kind=='all':
                    with self.lock:
                        acfg=dict(self.acfg,browser_enabled=True);A.save_acfg(acfg);self.acfg=acfg
                self.notice('预览组件安装完成，已自动开启')
            except RuntimeError as e:
                self.notice(str(e) if str(e)==NODE_MISSING else '预览组件安装失败，请稍后重试')
                logging.exception('install %s failed',kind)
            except Exception:
                self.notice('预览组件安装失败，请稍后重试');logging.exception('install %s failed',kind)
            finally:self.installing=False
        threading.Thread(target=work,daemon=True).start()

    def check_update(self):
        cfg=self.cfg()
        if not cfg.get('hub'):return
        if C.is_frozen():
            r=read_team('/client/release',cfg)
            with self.lock:
                current=self.cfg()
                if (cfg.get('hub'),cfg.get('token')) != (current.get('hub'),current.get('token')):
                    self.last_update=0
                    return
                if not isinstance(r,dict) or not r.get('available') or not r.get('sha256'):
                    self.update_state='已是最新版本';return
                if not C.release_needs_update(r):
                    self.update_state='已是最新版本';return
                self.update_pending=True
                if self.team:self.team.update_pending=True
                if self.busy():
                    if self.team:
                        try:self.team.executor_ping(cfg, False, state='draining')
                        except Exception:pass
                    self.update_state='发现新版客户端，等待当前任务结束后更新';return
                self.update_state='正在下载并校验新版客户端'
            updated=C.selfupdate_binary(cfg,log=self.notice)
            with self.lock:
                if C.LAST_UPDATE_ERROR:
                    self.update_state='更新失败：'+C.LAST_UPDATE_ERROR;self.update_pending=False
                    if self.team:self.team.update_pending=False
                elif updated:
                    self.update_state='新版客户端已就绪，正在自动替换重启'
                    self._binary_swap_pending=True
                    self.request_restart()
                else:
                    self.update_state='已是最新版本';self.update_pending=False
            return
        r=read_team('/client/manifest',cfg)
        with self.lock:
            current=self.cfg()
            if (cfg.get('hub'),cfg.get('token')) != (current.get('hub'),current.get('token')):
                self.last_update=0
                return
            if not isinstance(r,dict) or not isinstance(r.get('files'),dict):self.update_state='更新检查失败，稍后重试';return
            here=Path(C.__file__).parent
            missing=[n for n in C.CLIENT_FILES if not (here/n).is_file() or hashlib.sha256((here/n).read_bytes()).hexdigest()!=r['files'].get(n)]
            if not missing:self.update_state='已是最新版本';return
            self.update_pending=True
            if self.team:self.team.update_pending=True
            if self.busy():
                if self.team:
                    try:self.team.executor_ping(cfg, False, state='draining')
                    except Exception:pass
                self.update_state='发现新版，等待当前任务结束后更新';return
            self.update_state='正在校验并更新组件'
        updated=C.selfupdate(cfg,log=self.notice)
        with self.lock:
            if C.LAST_UPDATE_ERROR:
                self.update_state='更新失败：'+C.LAST_UPDATE_ERROR;self.update_pending=False
                if self.team:self.team.update_pending=False
            elif updated:self.update_state='更新完成，正在重启';self.request_restart()
            else:self.update_state='已是最新版本';self.update_pending=False

    def background(self):
        while not self.closed.wait(2):
            now=time.time()
            try:
                self.write_lease()
                if now-self.last_update>=600 or (self.update_pending and not self.busy()):
                    self.last_update=now;self.check_update()
                if now-self.last_presence>=30 and self.cfg().get('token'):
                    self.last_presence=now
                    children=[]
                    with self.lock:team_ref=self.team
                    if team_ref:
                        with team_ref._event_lock:children=[dict(c) for c in team_ref.children.values()][-16:]
                    self.remote('/api/agents/heartbeat',dict(node_id=self.node_id,name=socket.gethostname(),version=A.AGENT_VERSION,
                                capabilities=['design-review','personal-projects','experience','mcp-browser'],children=children))
                    cfg = self.cfg()
                    if cfg.get('dir'):
                        C.ping(cfg,'studio','团队任务 '+str(len(team_ref.running) if team_ref else 0),A.AGENT_VERSION)
                cfg=self.cfg()
                if now-self.last_shared>=60 and cfg.get('token') and self.acfg.get('team_experience',True):
                    self.last_shared=now
                    shared=self.remote('/api/agents/experiences',cfg=cfg)
                    self.import_shared(shared['experiences'],cfg)
                if self.restart and not self.busy():
                    self.closed.set()
                    if self.server:threading.Thread(target=self.server.shutdown,daemon=True).start()
                    break
            except Exception as e:
                if str(e)!=self.error:self.notice(str(e)[:180]);self.error=str(e)

    def save_ui_theme(self, d):
        mode = str(d.get('theme') or '').strip().lower()
        if mode not in ('light', 'dark', ''):
            raise ValueError('主题值无效')
        with self.lock:
            acfg = dict(self.acfg)
            acfg['ui_theme'] = mode
            A.save_acfg(acfg)
            self.acfg = acfg
        return {'ui_theme': mode}

    def pick_folder(self, d):
        initial = str(d.get('initial') or '').strip()
        if initial and not Path(initial).is_dir():
            initial = ''
        chosen = ''
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            try:
                root.attributes('-topmost', True)
            except Exception:
                pass
            chosen = filedialog.askdirectory(title='选择本地项目目录', initialdir=initial or str(Path.home())) or ''
            root.destroy()
        except Exception:
            if os.name == 'nt':
                import subprocess
                ps = (
                    "Add-Type -AssemblyName System.Windows.Forms;"
                    "$f = New-Object System.Windows.Forms.FolderBrowserDialog;"
                    "$f.Description = '选择本地项目目录';"
                    "if ($f.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $f.SelectedPath }"
                )
                r = subprocess.run(['powershell', '-NoProfile', '-STA', '-Command', ps],
                                   capture_output=True, text=True, timeout=120,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                chosen = (r.stdout or '').strip()
        return {'path': chosen}

    def action(self,path,d):
        if path=='ui/theme':return self.save_ui_theme(d)
        if path=='pick-folder':return self.pick_folder(d)
        if path.startswith('account/'):return self.account_workspace(path.split('/',1)[1],d)
        if path=='skills/list':
            import agent_skills
            wdir=(self.cfg() or {}).get('dir','')
            return {'skills':agent_skills.list_skills(C.HOME,wdir),'plugins':agent_skills.list_plugins(C.HOME,wdir)}
        if path=='skills/save':
            import agent_skills
            sid=agent_skills.save_skill(C.HOME,d.get('name',''),d.get('description',''),d.get('body',''),d.get('triggers'))
            return {'id':sid,'skills':agent_skills.list_skills(C.HOME,(self.cfg() or {}).get('dir',''))}
        if path=='skills/toggle':
            import agent_skills
            agent_skills.toggle_skill(C.HOME,d.get('id',''),bool(d.get('enabled',True)))
            return {'skills':agent_skills.list_skills(C.HOME,(self.cfg() or {}).get('dir',''))}
        if path=='skills/delete':
            import agent_skills
            agent_skills.delete_skill(C.HOME,d.get('id',''))
            return {'skills':agent_skills.list_skills(C.HOME,(self.cfg() or {}).get('dir',''))}
        if path=='plugins/toggle':
            import agent_skills
            wdir = (self.cfg() or {}).get('dir', '')
            agent_skills.toggle_plugin(C.HOME, d.get('id', ''), bool(d.get('enabled', True)), workdir=wdir)
            return {'plugins': agent_skills.list_plugins(C.HOME, wdir)}
        if path=='settings':self.save_settings(d)
        elif path=='commands/decide':self.decide_command(str(d.get('id') or ''),d.get('approved'))
        elif path.startswith('forge/network/'):
            suffix=path[len('forge/network/'):]
            if not __import__('re').fullmatch(r'[A-Za-z0-9_/-]+',suffix) or '..' in suffix.split('/'):raise ValueError('操作不存在')
            return self.remote('/api/engine/network/'+suffix,d)
        elif path=='forge/policy':return {'policy':self.forge(d.get('personal')).configure(d.get('policy',{}))}
        elif path=='forge/review':
            self.forge(d.get('personal')).review(str(d.get('id')),str(d.get('state')))
        elif path=='forge/share':
            if d.get('personal'):raise ValueError('个人引擎证据保留本机，请先审阅并明确选择团队资料范围')
            return self.remote('/api/engine/bundles',{'bundle':self.forge().bundle(str(d.get('id')))})
        elif path=='forge/team-review':
            sid=str(d.get('id') or '')
            if not __import__('re').fullmatch(r'[A-Za-z0-9_-]{1,80}',sid):raise ValueError('策略标识无效')
            return self.remote('/api/engine/strategies/'+sid+'/review',{'state':d.get('state')})
        elif path=='forge/team-policy':return self.remote('/api/engine/policy',d.get('policy',{}))
        elif path=='team/project/select':
            if self.team_running():raise ValueError('团队 Agent 正在运行或保存进度中，请先停止并等待空闲后再切换项目')
            pid=str(d.get('project_id') or 'default')
            options=self.remote('/api/projects', cfg=dict(self.cfg(), project_id='default'))
            if pid not in [p['id'] for p in options['projects']]:raise ValueError('项目不存在')
            cfg=self.prepare_workspace(dict(self.cfg(), project_id=pid, project_auto=bool(d.get('auto'))))
            self.save_workspace(cfg)
            self.team_cache=None
        elif path=='team/project/create':
            self.team_cache=None
            return self.remote('/api/projects',d)
        elif path=='team/project/edit':
            pid=str(d.get('id',''))
            if pid!='default' and not __import__('re').fullmatch('[a-f0-9]{32}',pid):raise ValueError('项目无效')
            self.team_cache=None
            return self.remote('/api/projects/'+pid,{k:d[k] for k in ('name','state','priority','instructions','brief','kind') if k in d})
        elif path=='team/control':
            self.team_cache=None
            return self.remote('/api/agents/control',d)
        elif path=='team/profile':return self.remote('/api/me/profile',d)
        elif path=='team/settings':return self.remote('/api/team',d)
        elif path=='team/plan':return self.remote('/api/admin/plan',{k:d[k] for k in ('goal','request_id') if k in d})
        elif path=='team/member':return self.remote('/api/team/members/'+str(int(d['id'])),{k:d[k] for k in ('name','role','skills','ai_experience','ai_endpoint') if k in d})
        elif path=='team/task/confirm':
            self.team_cache=None
            return self.remote('/api/tasks/'+str(int(d['task']))+'/confirm',{k:d[k] for k in ('owner_guidance','detail','accept') if k in d})
        elif path=='team/task/confirm-mine':
            self.team_cache=None
            return self.remote('/api/tasks/confirm-mine', {'task_ids': d.get('task_ids')})
        elif path=='team/task/decline':
            self.team_cache=None
            return self.remote('/api/tasks/'+str(int(d['task']))+'/decline',{'reason':str(d.get('reason',''))[:300]})
        elif path=='team/invite':return self.remote('/api/team/invitations',{'label':str(d.get('label') or '本地工作台邀请')[:80]})
        elif path=='hub':return self.hub(str(d.get('path','')),d.get('body') if isinstance(d.get('body'),dict) else {})
        elif path=='hub/download':return self.hub_download(d.get('id'),d.get('name'),d.get('repro'))
        elif path=='team/start':self.start_team()
        elif path=='stop':
            ident=d.get('id');agent=self.agents.get(ident)
            if not agent:raise ValueError('Agent不存在')
            agent.stop.set();self.notice('已请求停止，正在保存进度并释放资源')
            with self.lock:
                for req_id, (req_obj, decision, stop_ev) in list(self.command_requests.items()):
                    if stop_ev is agent.stop:
                        req_obj['approved'] = False
                        decision.set()
                        self.command_requests.pop(req_id, None)
            if agent is self.team:
                try:agent.executor_ping(self.cfg(),False,state='offline')
                except Exception:pass
            thread = self.threads.get(ident)
            if not thread or not thread.is_alive():
                with agent._event_lock:
                    agent.running.clear()
                    agent.pending_done.clear()
                    agent.active_owns.clear()
        elif path=='team/chat':
            self.team_cache=None
            body={'text':str(d.get('text',''))[:4000],'ask_ai':bool(d.get('ask_ai'))}
            if d.get('ask_agent') not in (None,''):body={'text':body['text'],'ask_agent':int(d['ask_agent'])}
            return self.remote('/api/chat',body)
        elif path=='team/model-account':return self.remote('/api/model-account')
        elif path=='team/model-account/trial':return self.remote('/api/model-account/platform-trial',{})
        elif path=='team/tokendance/status':return self.remote('/api/tokendance/status')
        elif path=='team/tokendance/connect':
            body={'quota_period':str(d.get('quota_period') or 'month'),'return_to':'studio',
                  'limit':None if str(d.get('limit') or '').strip()=='' else d.get('limit')}
            r=self.remote('/api/tokendance/authorize',body)
            url=str(r.get('url') or '')
            if not url.startswith('https://'):raise ValueError('授权链接无效，请重试')
            import webbrowser;webbrowser.open(url)
            return {'opened':True,'expires_in':r.get('expires_in')}
        elif path=='open-url':
            url=str(d.get('url',''))
            if not url.startswith(('http://','https://')) or len(url)>2000:raise ValueError('只能打开 http/https 链接')
            import webbrowser;webbrowser.open(url)
        elif path=='team/reassign':
            self.team_cache=None
            return self.remote('/api/tasks/'+str(int(d['task']))+'/reassign',{'assignee':d.get('assignee') or None,'note':str(d.get('note',''))[:180]})
        elif path=='team/recover':
            self.team_cache=None
            return self.remote('/api/admin/recover',{})
        elif path=='memory/promote':
            item=next((x for x in self.memory.list() if x['id']==d.get('id')),None)
            if not item:raise ValueError('经验不存在')
            return {'item':self.memory.add(dict(item,kind='skill',title=item['title'].replace('执行复盘','技能')))}
        elif path=='projects':return {'id':self.projects.create(d.get('name',''),d.get('root',''))}
        elif path=='tasks':return {'id':self.projects.add_task(d.get('project'),d.get('title'),d.get('detail'),d.get('accept'))}
        elif path=='tasks/run':self.start_task(d.get('id'))
        elif path=='memory':return {'item':self.memory.add(d)}
        elif path=='memory/share':
            item=next((x for x in self.memory.list() if x['id']==d.get('id')),None)
            if not item:raise ValueError('经验不存在')
            return self.remote('/api/agents/experiences',{k:item[k] for k in ('title','problem','solution','validation','limits','tags','kind')})
        elif path=='exchange/send':return self.remote('/api/agents/messages',dict(d,node_id=self.node_id,nonce=uuid.uuid4().hex))
        elif path=='experience/review':return self.remote('/api/agents/experiences/'+str(int(d['id']))+'/review',{'status':d.get('status')})
        elif path=='experience/feedback':return self.remote('/api/agents/experiences/'+str(int(d['id']))+'/feedback',{'outcome':d.get('outcome')})
        elif path=='install':
            if d.get('kind') not in ('preview','mcp','all'):raise ValueError('组件不存在')
            self.install(d['kind'])
        elif path=='update':self.last_update=0
        elif path=='reminder/settings':self.reminder_settings(d)
        elif path=='reminder/auth':self.set_auth_open(d.get('open') is True)
        elif path=='reminder/open':
            # 提醒窗点了某个事项: 记下来让工作台切到对应页面, 并把主窗口带到前台
            seq=int((self.open_request or {}).get('seq',0))+1
            target={'kind':str(d.get('kind',''))[:30],'id':int(d.get('id') or 0),'project_id':str(d.get('project_id') or 'default')[:40],
                    'project':str(d.get('project') or '')[:80],'title':str(d.get('title') or '')[:120],
                    'team_id':str(d.get('team_id') or '')[:40],'member_id':int(d.get('member_id') or 0)}
            self.open_request={'seq':seq,'ts':time.time(),'monotonic':round(time.monotonic(),3),'target':target,**target}
            focus_window()
        elif path=='test-model':
            scope=str(d.get('scope') or 'auto').strip().lower()
            if scope not in ('auto','team','personal'):
                scope='auto'
            mcfg=self.resolve_model(scope=scope)
            if scope == 'personal':
                saved_base = urlsplit(mcfg.get('llm_base') or '')
                test_key = str(d.get('llm_key') or '').strip()
                for field in ('llm_base', 'model'):
                    if field in d:
                        mcfg[field] = str(d[field]).strip()[:2000]
                if test_key:
                    mcfg['llm_key'] = test_key
                base = mcfg.get('llm_base', '')
                if base:
                    target = urlsplit(C.current_server_url(base))
                    if target.scheme not in ('http', 'https') or not target.hostname or target.username or target.password:
                        raise ValueError('模型地址需要 http 或 https')
                    if not test_key and (target.scheme, target.netloc) != (saved_base.scheme, saved_base.netloc):
                        raise ValueError('测试新地址时，请填写此次测试使用的密钥')
                    mcfg['llm_base'] = target.geturl()
            self.model_ready(mcfg)
            try:
                message = A.test_connection(mcfg)
            except Exception:
                raise ValueError('模型连接失败，请检查本次测试的地址、模型名称和密钥') from None
            return {'message':message,'scope':scope}
        elif path=='quit':
            for a in self.agents.values():a.stop.set()
            with self.lock:
                for req_id, (req_obj, decision, _) in list(self.command_requests.items()):
                    req_obj['approved'] = False
                    decision.set()
                    self.command_requests.pop(req_id, None)
            if self.team:
                try:self.team.executor_ping(self.cfg(),False,state='offline')
                except Exception:pass
            for ident, t in list(self.threads.items()):
                if t and t.is_alive():
                    t.join(timeout=3)
            for a in self.agents.values():
                with a._event_lock:
                    a.running.clear()
                    a.pending_done.clear()
                    a.active_owns.clear()
            self.stop_reminder()
            self.closed.set()
            if self.server:threading.Thread(target=self.server.shutdown,daemon=True).start()
        else:raise ValueError('操作不存在')
        return {}


def inject_theme(html, theme):
    """把本机保存的主题写进 <html>，冷启动首帧即生效（本地端口随机，localStorage 不可靠）。"""
    if theme not in ('dark', 'light'):
        return html
    attrs = b' data-theme-pref="' + theme.encode() + b'"' + (b' data-theme="dark"' if theme == 'dark' else b'')
    return html.replace(b'<html lang="zh-CN">', b'<html lang="zh-CN"' + attrs + b'>', 1)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def send(self,code,data,mime='application/json; charset=utf-8'):
        if isinstance(data,(dict,list)):data=json.dumps(data,ensure_ascii=False).encode('utf-8')
        self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
        try:self.end_headers();self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass

    def authorized(self,api=True):
        origin='http://127.0.0.1:'+str(self.server.server_port)
        if self.headers.get('Host')!=origin.removeprefix('http://'):return False
        if self.headers.get('Origin') not in (None,origin):return False
        supplied=self.headers.get('Authorization','').removeprefix('Bearer ')
        return not api or secrets.compare_digest(supplied,self.server.studio.token)

    def bind_workspace(self, path, *, write=False, personal=False):
        studio = self.server.studio
        with studio.lock:
            context = self.headers.get('X-Team-Context')
            if context and context != studio.team_context:
                raise WorkspaceChanged('团队已切换，请刷新工作台')
            cfg = studio.cfg()
            project_scoped = (
                path.startswith('/api/team/') and path not in (
                    '/api/team/manage', '/api/team/usage', '/api/team/profile', '/api/team/settings',
                    '/api/team/invite', '/api/team/member', '/api/team/project/create',
                )
                or path == '/api/hub' or path.startswith(('/api/hub/', '/api/experience/'))
                or path in ('/api/exchange', '/api/exchange/send', '/api/memory/share')
                or path.startswith('/api/forge') and not personal
            )
            if project_scoped:
                if write and context != studio.team_context:
                    raise WorkspaceChanged('团队已切换，请刷新工作台')
                displayed_project = self.headers.get('X-Studio-Project')
                if (write or displayed_project is not None) and displayed_project != (cfg.get('project_id') or 'default'):
                    raise WorkspaceChanged('项目已切换，请在当前项目中重新操作')
        return studio.request_workspace.set(cfg)

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        if not self.authorized(path.startswith('/api/')):return self.send(403,{'error':'本地会话无效，请重新打开工作台'})
        studio=self.server.studio
        binding = None
        try:
            query = parse_qs(parsed.query)
            if path.startswith('/api/') and path != '/api/state':
                binding = self.bind_workspace(path, personal=bool(query.get('personal')))
            if path=='/api/state':
                since = int(query.get('since', ['0'])[0])
                return self.send(200, studio.state(
                    since, project=query.get('project', [None])[0],
                    task_limit=int(query.get('task_limit', query.get('limit', ['50']))[0]),
                    task_offset=int(query.get('task_offset', ['0'])[0]),
                ))
            if path=='/api/memory':return self.send(200,{'items':studio.memory.list()})
            if path=='/api/forge/network':return self.send(200,studio.remote('/api/engine/network'))
            if path=='/api/forge/search':
                query=parse_qs(urlsplit(self.path).query);q=query.get('q',[''])[0][:2000]
                if query.get('source',['local'])[0]=='team':
                    return self.send(200,studio.remote('/api/engine/search?q='+quote(q,safe='')))
                return self.send(200,{'matches':studio.forge(query.get('personal',[None])[0]).select(q,__import__('platform').system())})
            if path=='/api/forge':
                query=parse_qs(urlsplit(self.path).query);personal=query.get('personal',[None])[0]
                local=studio.forge(personal).snapshot();remote=None;error=''
                if not personal and studio.request_cfg().get('token'):
                    try:remote=studio.remote('/api/engine')
                    except (ValueError,OSError) as e:error=clean(str(e),180)
                return self.send(200,dict(local=local,team=remote,team_error=error,personal=personal))
            if path=='/api/forge/bundle':
                query=parse_qs(urlsplit(self.path).query)
                return self.send(200,{'bundle':studio.forge(query.get('personal',[None])[0]).bundle(query.get('id',[''])[0])})
            if path=='/api/team':return self.send(200,studio.team_snapshot(force=query.get('fresh')==['1']))
            if path=='/api/hub':return self.send(200,studio.hub(parse_qs(urlsplit(self.path).query).get('path',[''])[0]))
            if path=='/api/hub/image':return self.send(200,studio.hub_image(parse_qs(urlsplit(self.path).query).get('id',['0'])[0]))
            if path=='/api/team/manage':return self.send(200,studio.remote('/api/team'))
            if path=='/api/team/file':
                query=parse_qs(urlsplit(self.path).query)
                name=query.get('path',[''])[0]
                if len(name)>512:raise ValueError('文件路径过长')
                return self.send(200,studio.remote('/api/repo/file?path='+quote(name,safe='')))
            if path=='/api/team/usage':return self.send(200,studio.remote('/api/budget'))
            if path=='/api/design':
                import agent_design,agent_knowledge,agent_browser
                return self.send(200,dict(library=agent_knowledge.status(),preview=agent_design.preview_status(),mcp=agent_browser.status()))
            if path=='/api/exchange':
                cfg=studio.request_cfg()
                presence=studio.remote('/api/agents',cfg=cfg);messages=studio.remote('/api/agents/messages?node='+studio.node_id,cfg=cfg)
                experiences=studio.remote('/api/agents/experiences',cfg=cfg)
                studio.import_shared(experiences['experiences'],cfg)
                return self.send(200,dict(**presence,messages=messages['messages'],experiences=experiences['experiences'],can_review=experiences['can_review']))
            name='index.html' if path=='/' else path.lstrip('/')
            if name not in ('index.html','app.js','style.css','theme-init.js'):return self.send(404,{'error':'不存在'})
            with zipfile.ZipFile(UI) as z:data=z.read(name)
            if name=='index.html':data=inject_theme(data,studio.acfg.get('ui_theme'))
            self.send(200,data,mimetypes.guess_type(name)[0] or 'application/octet-stream')
        except TeamSignInRequired as e:self.send(401,{'code':'team_signin_required','error':str(e)})
        except WorkspaceChanged as e:self.send(409,{'code':'workspace_changed','error':str(e)})
        except (ValueError,TypeError,KeyError,OSError,sqlite3.Error) as e:self.send(400,{'error':clean(str(e),300)})
        finally:
            if binding is not None:
                studio.request_workspace.reset(binding)

    def do_POST(self):
        if not self.authorized():return self.send(403,{'error':'本地会话无效'})
        studio = self.server.studio
        binding = None
        try:
            if urlsplit(self.path).path=='/api/hub/upload':
                size=int(self.headers.get('Content-Length','0'))
                if size<1 or size>50*1024*1024:raise ValueError('单个文件不能超过 50 MB')
                from urllib.parse import unquote
                query={k:v[0] for k,v in parse_qs(urlsplit(self.path).query).items() if k in ('scope','folder','tags','note','replace')}
                name=unquote(self.headers.get('X-File-Name',''))[:200] or 'file'
                body=self.rfile.read(size)
                binding = self.bind_workspace('/api/hub/upload', write=True)
                result=studio.hub_upload(name,body,query)
                return self.send(200,result)
            size=int(self.headers.get('Content-Length','0'))
            req_path=urlsplit(self.path).path
            max_body=2*1024*1024 if req_path=='/api/hub' else 40000
            if size<2 or size>max_body:raise ValueError('请求大小不符')
            if not self.headers.get('Content-Type','').startswith('application/json'):raise ValueError('需要JSON')
            d=json.loads(self.rfile.read(size))
            if not isinstance(d,dict):raise ValueError('需要对象')
            if not self.path.startswith('/api/'):raise ValueError('操作不存在')
            act_path=self.path[5:]
            if act_path in ('ui/theme','pick-folder','hub','hub/download','test-model','account/logout','account/login','account/register','account/captcha','account/register/code','account/enter','team/chat','team/plan','team/recover','team/project/create','team/project/edit','team/settings','team/invite','team/profile','team/member','team/task/confirm','team/task/confirm-mine','team/task/decline','forge/share','forge/network/publish','forge/network/import'):
                binding = self.bind_workspace(req_path, write=True)
                result=studio.action(act_path,d)
            else:
                with studio.lock:
                    personal = act_path in ('forge/policy', 'forge/review') and bool(d.get('personal'))
                    binding = self.bind_workspace(req_path, write=True, personal=personal)
                    result=studio.action(act_path,d)
            self.send(200,dict(result or {},ok=True))
        except WorkspaceChanged as e:self.send(409,{'code':'workspace_changed','error':str(e)})
        except (ValueError,TypeError,KeyError,OSError,RuntimeError,sqlite3.Error) as e:self.send(400,{'error':clean(str(e),300)})
        finally:
            if binding is not None:
                studio.request_workspace.reset(binding)


def run_studio():
    home=Path(C.HOME);home.mkdir(parents=True,exist_ok=True)
    runtime=home/'desktop-runtime'
    if runtime.is_dir():sys.path.insert(0,str(runtime))
    try:
        import webview
    except ImportError:
        webview=None
    lock=home/'studio.lock';lease=home/'studio-running.json'
    if lock.is_file():
        try:
            pid=int(lock.read_text(encoding='utf-8'))
            if C._alive(pid):
                value=json.loads(lease.read_text(encoding='utf-8'))
                if value['pid']==pid:
                    focus_window()
                return
        except (ValueError,OSError,KeyError):pass
        lock.unlink(missing_ok=True)
    try:
        fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL)
        with os.fdopen(fd,'w') as f:f.write(str(os.getpid()))
    except FileExistsError:return
    try:C.install_cli()
    except Exception:logging.getLogger(__name__).warning('teamctl install failed',exc_info=True)   # 命令行装不上不影响桌面端
    studio=Studio()
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.daemon_threads=True;server.studio=studio;studio.server=server
    studio.write_lease()
    studio.resume_update()
    studio.start_reminder()
    threading.Thread(target=studio.background,daemon=True).start()
    serving=None
    address=f'http://127.0.0.1:{server.server_port}/#{studio.token}'
    window=None
    try:
        def serve():
            try:
                server.serve_forever(poll_interval=.3)
            finally:
                if window is not None:
                    try:window.destroy()
                    except Exception:pass
        serving=threading.Thread(target=serve,daemon=True)
        serving.start()
        if webview is None:
            import webbrowser
            if webbrowser.open(address):
                studio.closed.wait()
        else:
            taskbar_identity()
            window=webview.create_window('TeamAgent', address, width=1380,height=920,min_size=(360,600),text_select=True)
            def brand(*_):
                try:brand_window()
                except Exception:pass
            window.events.shown+=brand
            window.events.loaded+=brand
            webview.start(gui='edgechromium' if os.name=='nt' else None,private_mode=True,
                          icon=str(C.bundle_dir() / 'teamagent.ico'))
    finally:
        studio.closed.set()
        studio.stop_reminder()
        for a in studio.agents.values():a.stop.set()
        if studio.team:studio.team.executor_ping(studio.cfg(),False)
        if serving and serving.is_alive():server.shutdown();serving.join(timeout=3)
        server.server_close()
        lock.unlink(missing_ok=True);lease.unlink(missing_ok=True)
    if studio.restart and not getattr(studio,'_binary_swap_pending',False):A.relaunch()


# 第 13 段：与通知（CreateToastNotifier('TeamAgent')）统一。旧版本固定到任务栏的图标带旧 ID，仍能按 exe 路径启动；
# 升级后若任务栏出现两个图标，取消固定旧图标、重新固定新窗口即可（见 docs/CHANGELOG.md）。桌面快捷方式不带 ID，不受影响。
LEGACY_APP_ID='TeamAgent.Studio'
APP_ID='TeamAgent'
NODE_MISSING='缺少 Node.js：请到 https://nodejs.org 下载 LTS 版并安装，装好后重新打开电脑端再点「安装预览组件」'


def taskbar_identity():
    """Own taskbar group instead of pythonw's; must run before any window is created."""
    if os.name!='nt':return
    try:__import__('ctypes').windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (OSError,AttributeError):pass


def brand_window(title='TeamAgent'):
    """Give this process's window the TeamAgent icon, name and relaunch command on the Windows taskbar.

    pywebview ignores start(icon=...) on Windows, so set WM_SETICON and the window's
    AppUserModel properties directly. Every failure is ignored: branding never blocks start-up.
    """
    if os.name!='nt':return False
    import ctypes
    from ctypes import wintypes
    icon=str(C.bundle_dir() / 'teamagent.ico')
    if not Path(icon).is_file():return False
    user=ctypes.windll.user32;found=[]
    proc=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    def visit(hwnd,_):
        pid=wintypes.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        if pid.value==os.getpid() and user.IsWindowVisible(hwnd):
            buffer=ctypes.create_unicode_buffer(256);user.GetWindowTextW(hwnd,buffer,256)
            if buffer.value==title:found.append(hwnd)
        return True
    user.EnumWindows(proc(visit),0)
    if not found:return False
    user.LoadImageW.restype=wintypes.HANDLE
    user.LoadImageW.argtypes=[wintypes.HINSTANCE,wintypes.LPCWSTR,wintypes.UINT,ctypes.c_int,ctypes.c_int,wintypes.UINT]
    user.SendMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    for hwnd in found:
        for kind,metric in ((1,11),(0,49)):  # ICON_BIG / SM_CXICON, ICON_SMALL / SM_CXSMICON
            size=user.GetSystemMetrics(metric)
            handle=user.LoadImageW(None,icon,1,size,size,0x10)  # IMAGE_ICON, LR_LOADFROMFILE
            if handle:user.SendMessageW(hwnd,0x80,kind,handle)  # WM_SETICON
        try:_relaunch_properties(hwnd,icon,title)
        except (OSError,AttributeError,ValueError):pass
    return True


def _relaunch_properties(hwnd,icon,title):
    """Name, icon and relaunch command shown when the taskbar button is hovered, right-clicked or pinned."""
    import ctypes,uuid
    from ctypes import wintypes
    class GUID(ctypes.Structure):_fields_=[('data',ctypes.c_ubyte*16)]
    class PROPERTYKEY(ctypes.Structure):_fields_=[('fmtid',GUID),('pid',wintypes.DWORD)]
    class PROPVARIANT(ctypes.Structure):_fields_=[('vt',ctypes.c_ushort),('r1',ctypes.c_ushort),('r2',ctypes.c_ushort),('r3',ctypes.c_ushort),('value',ctypes.c_void_p),('pad',ctypes.c_void_p)]
    def guid(text):g=GUID();g.data[:]=uuid.UUID(text).bytes_le;return g
    store=ctypes.c_void_p()
    shell=ctypes.windll.shell32
    shell.SHGetPropertyStoreForWindow.argtypes=[wintypes.HWND,ctypes.POINTER(GUID),ctypes.POINTER(ctypes.c_void_p)]
    if shell.SHGetPropertyStoreForWindow(hwnd,ctypes.byref(guid('886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99')),ctypes.byref(store)) or not store:return
    vtable=ctypes.cast(ctypes.cast(store,ctypes.POINTER(ctypes.c_void_p))[0],ctypes.POINTER(ctypes.c_void_p))
    set_value=ctypes.WINFUNCTYPE(ctypes.HRESULT,ctypes.c_void_p,ctypes.POINTER(PROPERTYKEY),ctypes.POINTER(PROPVARIANT))(vtable[6])
    commit=ctypes.WINFUNCTYPE(ctypes.HRESULT,ctypes.c_void_p)(vtable[7]);release=ctypes.WINFUNCTYPE(ctypes.c_ulong,ctypes.c_void_p)(vtable[2])
    if C.is_frozen():
        relaunch_cmd = [sys.executable] + sys.argv[1:]
    else:
        script=str(Path(sys.argv[0]).resolve()) if sys.argv and sys.argv[0] else str(Path(__file__).with_name('teamagent.py'))
        relaunch_cmd = [sys.executable, script] + sys.argv[1:]
    values=[(2,subprocess_list(relaunch_cmd)),(3,icon+',0'),(4,title),(5,APP_ID)]
    keep=[]
    try:
        for pid,text in values:  # RelaunchCommand, RelaunchIconResource, RelaunchDisplayNameResource, ID
            buffer=ctypes.create_unicode_buffer(text);keep.append(buffer)
            key=PROPERTYKEY(guid('9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3'),pid)
            set_value(store,ctypes.byref(key),ctypes.byref(PROPVARIANT(vt=31,value=ctypes.cast(buffer,ctypes.c_void_p))))  # VT_LPWSTR
        commit(store)
    finally:release(store)


def subprocess_list(args):
    import subprocess
    return subprocess.list2cmdline([str(a) for a in args])


def focus_window():
    """Raise the single existing application window without launching a browser."""
    if os.name!='nt':return
    import ctypes
    from ctypes import wintypes
    user=ctypes.windll.user32
    user.FindWindowW.argtypes=[wintypes.LPCWSTR,wintypes.LPCWSTR];user.FindWindowW.restype=wintypes.HWND
    hwnd=user.FindWindowW(None,'TeamAgent')
    if hwnd:user.ShowWindow(hwnd,9);user.SetForegroundWindow(hwnd)


# ---------- 桌面待办提醒: 半透明、置顶、无边框的小窗 ----------
# 独立进程(tkinter), 不占用工作台窗口的事件循环; 用本机成员配置直接读取 /api/me/todo(所有进行中项目里需要我本人处理的事项)。
# 鼠标移入时完全不透明, 移出后恢复设定透明度。新事项出现时自动展开; 可折叠、拖动、“知道了”(事项有更新会再提醒)、暂停一段时间。

REMINDER_POLL = 30
REMINDER_MAX_ROWS = 6
REMINDER_COLORS = {3: '#ff5a6e', 2: '#f5a524', 1: '#6f8dff'}
REMINDER_THEME = dict(bg='#141a2a', head='#1c2440', fg='#eef1f8', muted='#9aa6c2', border='#34406a', hover='#212b49', ok='#3ccf91')


def reminder_alpha(acfg):
    try:return max(.4,min(1.0,float(acfg.get('reminder_opacity',.9))))
    except (TypeError,ValueError):return .9


def _reminder_state_path():return Path(C.HOME)/'reminder-state.json'


def load_reminder_state():
    try:
        v=json.loads(_reminder_state_path().read_text(encoding='utf-8'))
        return v if isinstance(v,dict) else {}
    except (OSError,ValueError):return {}


def save_reminder_state(s):
    path=_reminder_state_path();tmp=path.with_suffix('.tmp')
    try:tmp.write_text(json.dumps(s,ensure_ascii=False),encoding='utf-8');os.replace(tmp,path)
    except OSError:pass


def fresh_reminder_defaults(state):
    """全新配置（从未保存位置）：默认折叠为标题条，新事项不自动展开，直到用户手动展开或拖动。"""
    state = dict(state or {})
    if 'pos' not in state and 'collapsed' not in state:
        state['collapsed'] = True
        state['auto_collapsed'] = True
    return state


def default_reminder_xy(left, top, right, bottom, w, margin, top_gap):
    """默认放在工作区右上角，避开 Studio 底部状态栏与右下协同区。"""
    return max(left, right - w - margin), min(max(top, top + top_gap), max(top, bottom - margin))


def visible_reminders(items,state,now=None):
    """过滤出该显示的事项: 去掉“知道了”且之后没有更新的; 暂停期间只放行新出现的紧急事项。纯函数, 便于测试。"""
    now=now or time.time();dismissed=state.get('dismissed') or {}
    out=[x for x in items if x.get('key') not in dismissed or (x.get('updated') or 0)>(dismissed.get(x['key']) or 0)]
    if now<(state.get('snooze_until') or 0):
        seen=set(state.get('seen') or [])
        out=[x for x in out if x.get('urgency',0)>=3 and x['key'] not in seen]
    hidden=set(state.get('hidden') or [])
    if hidden and all(x['key'] in hidden for x in out):return []
    return out


def notice_items(items):
    """把 /api/notifications 的未读提醒转成待办窗的行（纯函数，便于测试）。"""
    out=[]
    for n in items:
        if not isinstance(n,dict) or not n.get('id'):continue
        link=n.get('link') or ((n.get('items') or [{}])[0].get('link') or '')
        out.append({'key':f"n:{n['id']}:{n.get('count',1)}",'kind':'notice','nid':n['id'],'title':str(n.get('title') or '')[:80],
                    'label':'提醒','action':str(n.get('body') or '')[:80],'link':link if str(link).startswith('/') else '',
                    'urgency':{'high':3,'warn':2}.get(n.get('severity'),1),'updated':n.get('deliver_at') or 0})
    return out


def system_toast(title,body,url=''):
    """Windows 通知中心弹出系统通知；点击打开 url。非 Windows 或失败时静默跳过（待办窗本身仍会展开显示）。"""
    if os.name!='nt':return False
    import subprocess
    from xml.sax.saxutils import escape,quoteattr
    xml=('<toast'+(f' activationType="protocol" launch={quoteattr(url)}' if url else '')+'><visual><binding template="ToastGeneric">'
         f'<text>{escape(title[:80])}</text><text>{escape(body[:120])}</text></binding></visual></toast>')
    script=("[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]>$null;"
            "[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]>$null;"
            "$x=New-Object Windows.Data.Xml.Dom.XmlDocument;$x.LoadXml($env:TA_TOAST);"
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('TeamAgent').Show([Windows.UI.Notifications.ToastNotification]::new($x))")
    try:
        subprocess.Popen(['powershell','-NoProfile','-NonInteractive','-WindowStyle','Hidden','-Command',script],
                         env={**os.environ,'TA_TOAST':xml},creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                         stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def _studio_lease():
    try:
        v=json.loads((Path(C.HOME)/'studio-running.json').read_text(encoding='utf-8'))
        return v if C._alive(int(v['pid'])) else None
    except (OSError,ValueError,KeyError,TypeError):return None


def _studio_post(lease,path,body):
    import urllib.request
    req=urllib.request.Request(f"http://127.0.0.1:{int(lease['port'])}/api/{path}",data=json.dumps(body).encode(),method='POST',
                               headers={'Authorization':'Bearer '+lease['token'],'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=5) as r:r.read()


class ReminderWindow:
    def __init__(self,parent=None):
        import queue,tkinter as tk
        self.tk=tk;self.parent=parent;self.queue=queue.Queue();self.kick=threading.Event();self.quit=threading.Event()
        if os.name=='nt':
            try:__import__('ctypes').windll.shcore.SetProcessDpiAwareness(1)
            except (OSError,AttributeError):pass
        self.root=root=tk.Tk();root.withdraw();root.title('TeamAgent 待办');root.overrideredirect(True)
        root.attributes('-topmost',True);root.configure(bg=REMINDER_THEME['border'])
        self.scale=max(1.0,root.winfo_fpixels('1i')/96.0)
        self.font=('Microsoft YaHei UI',9);self.bold=('Microsoft YaHei UI',10,'bold');self.small=('Microsoft YaHei UI',8)
        self.state=fresh_reminder_defaults(load_reminder_state());self.items=[];self.counts={};self.error='';self.alpha=.9;self.hub='';self.shown=False;self.unread=0
        self.drag=None
        root.bind('<Enter>',lambda e:root.attributes('-alpha',1.0))
        root.bind('<Leave>',lambda e:root.attributes('-alpha',self.alpha))
        self.body=tk.Frame(root,bg=REMINDER_THEME['bg']);self.body.pack(fill='both',expand=True,padx=1,pady=1)
        threading.Thread(target=self.worker,daemon=True).start()
        root.after(400,self.pump)

    def px(self,n):return int(n*self.scale)

    def worker(self):
        while not self.quit.is_set():
            try:
                if self.parent and not C._alive(int(self.parent)):self.queue.put(('quit',));return
                acfg=A.load_acfg()
                if not acfg.get('reminder_overlay',True):self.queue.put(('quit',));return
                cfg={}
                try:cfg=C.load()
                except SystemExit:pass
                if not cfg.get('hub') or not cfg.get('token'):
                    self.queue.put(('data',[],{},'尚未连接团队',reminder_alpha(acfg),''))
                else:
                    r=read_team('/api/me/todo',cfg)
                    n=read_team('/api/notifications?unread=1&size=10',cfg)   # 第 11 步：提醒分区，未读数与网页铃铛一致
                    notes=notice_items(n.get('items') or []) if isinstance(n,dict) and n.get('ok') else []
                    self.unread=int(n.get('unread') or 0) if isinstance(n,dict) and n.get('ok') else self.unread
                    if isinstance(r,dict) and r.get('ok'):
                        hub=C.current_server_url(cfg['hub']);self.toast_high(notes,hub)
                        self.queue.put(('data',notes+(r.get('items') or []),r.get('counts') or {},'',reminder_alpha(acfg),hub))
                    else:
                        message=r.get('error') if isinstance(r,dict) else None
                        self.queue.put(('error',str(message or '团队服务暂时无法连接')[:60],reminder_alpha(acfg)))
            except Exception as e:  # noqa: BLE001 提醒窗任何异常都不能弹错误框
                self.queue.put(('error',clean(str(e),60),self.alpha))
            self.kick.wait(REMINDER_POLL);self.kick.clear()

    def pump(self):
        try:
            while True:
                msg=self.queue.get_nowait()
                if msg[0]=='quit':return self.close()
                if msg[0]=='data':_,self.items,self.counts,self.error,self.alpha,self.hub=msg
                else:_,self.error,self.alpha=msg
                self.render()
        except Exception:pass  # queue.Empty
        self.root.after(500,self.pump)

    def close(self):
        self.quit.set()
        try:self.root.destroy()
        except Exception:pass

    def save(self):save_reminder_state(self.state)

    # 交互
    def toggle(self):self.state.pop('auto_collapsed',None);self.state['collapsed']=not self.state.get('collapsed');self.save();self.render()

    def toast_high(self,notes,hub):
        """新出现的 high 级提醒发系统通知（Windows 通知中心），点击打开对应任务；同一条只通知一次。"""
        done=set(self.state.get('toasted') or [])
        fresh=[x for x in notes if x.get('urgency')==3 and x['key'] not in done]
        if not fresh:return
        self.state['toasted']=list(dict.fromkeys([*done,*(x['key'] for x in fresh)]))[-300:];self.save()
        for x in fresh[:3]:system_toast(x.get('title',''),x.get('action',''),(hub.rstrip('/')+x['link']) if hub and x.get('link') else '')

    def dismiss(self,item):
        self.state.setdefault('dismissed',{})[item['key']]=item.get('updated') or time.time()
        self.state['dismissed']=dict(list(self.state['dismissed'].items())[-300:]);self.save();self.render()

    def snooze(self,minutes):
        self.state['snooze_until']=time.time()+minutes*60;self.state['seen']=[x['key'] for x in self.items][-300:];self.save();self.render()

    def hide(self):
        self.state['hidden']=[x['key'] for x in visible_reminders(self.items,self.state)];self.save();self.render()

    def open(self,item=None):
        if item and item.get('kind')=='notice':
            def go_notice(v=item):
                try:
                    cfg=C.load();C.call(f"/api/notifications/{int(v['nid'])}/read",{},cfg=cfg,quiet=True,tries=1,timeout=10)
                except (Exception,SystemExit):pass  # noqa: BLE001 标记已读失败不影响打开
                if self.hub and v.get('link'):
                    import webbrowser;webbrowser.open(self.hub.rstrip('/')+v['link'])
                self.kick.set()
            threading.Thread(target=go_notice,daemon=True).start();return
        lease=_studio_lease()
        payload=({k:item.get(k) for k in ('kind','id','project_id','project','title','team_id','member_id')} if item else {'kind':''})
        payload['monotonic']=round(time.monotonic(),3)
        def go():
            try:
                if lease:return _studio_post(lease,'reminder/open',payload)
            except OSError:pass
            if self.hub:
                import webbrowser;webbrowser.open(self.hub.rstrip('/')+'/app')
        threading.Thread(target=go,daemon=True).start()

    def snooze_menu(self,event):
        m=self.tk.Menu(self.root,tearoff=0)
        for label,mins in (('30 分钟内不提醒',30),('2 小时内不提醒',120),('今天不再提醒',max(30,int((time.mktime(time.localtime()[:3]+(23,59,0,0,0,-1))-time.time())/60)))):
            m.add_command(label=label,command=lambda v=mins:self.snooze(v))
        if time.time()<(self.state.get('snooze_until') or 0):m.add_command(label='恢复提醒',command=lambda:(self.state.pop('snooze_until',None),self.save(),self.render()))
        m.tk_popup(event.x_root,event.y_root)

    def start_drag(self,e):self.drag=(e.x_root-self.root.winfo_x(),e.y_root-self.root.winfo_y())

    def on_drag(self,e):
        if self.drag:self.root.geometry(f'+{e.x_root-self.drag[0]}+{e.y_root-self.drag[1]}')

    def end_drag(self,e):
        if self.drag:self.state.pop('auto_collapsed',None);self.state['pos']=[self.root.winfo_x(),self.root.winfo_y(),self.root.winfo_width(),self.root.winfo_height()];self.save()
        self.drag=None

    # 绘制
    def label(self,parent,text,font=None,fg=None,bg=None,**kw):
        return self.tk.Label(parent,text=text,font=font or self.font,fg=fg or REMINDER_THEME['fg'],bg=bg or REMINDER_THEME['bg'],anchor='w',justify='left',**kw)

    def button(self,parent,text,command,event=False):
        b=self.label(parent,text,font=self.bold,fg=REMINDER_THEME['muted'],bg=REMINDER_THEME['head'],cursor='hand2',padx=self.px(5))
        b.bind('<Button-1>',lambda e:command(e) if event else command())
        b.bind('<Enter>',lambda e:b.configure(fg=REMINDER_THEME['fg']));b.bind('<Leave>',lambda e:b.configure(fg=REMINDER_THEME['muted']))
        return b

    def render(self):
        T=REMINDER_THEME;tk=self.tk
        rows=visible_reminders(self.items,self.state)
        if self.state.get('hidden') and any(x['key'] not in set(self.state['hidden']) for x in visible_reminders(self.items,dict(self.state,hidden=[]))):
            self.state.pop('hidden',None);self.save();rows=visible_reminders(self.items,self.state)
        seen_list=list(self.state.get('seen_open') or [])
        seen=set(seen_list)
        fresh=[x for x in rows if x['key'] not in seen]
        if fresh and self.state.get('collapsed') and not self.state.get('auto_collapsed'):self.state['collapsed']=False
        if fresh:
            self.state['seen_open']=list(dict.fromkeys([*seen_list,*(x['key'] for x in rows)]))[-400:]
            self.save()
        notes=[x for x in rows if x.get('kind')=='notice']
        todo=[x for x in rows if x.get('kind') not in ('upcoming','notice')]
        if not rows and not self.error:
            if self.shown:self.root.withdraw();self.shown=False
            return
        for w in self.body.winfo_children():w.destroy()
        width=self.px(330)
        head=tk.Frame(self.body,bg=T['head']);head.pack(fill='x')
        urgent=sum(1 for x in rows if x.get('urgency',0)>=3)
        dot=self.label(head,'●',font=self.bold,fg=REMINDER_COLORS[3] if urgent else T['ok'] if not todo else REMINDER_COLORS[2],bg=T['head'],padx=self.px(8),pady=self.px(6))
        dot.pack(side='left')
        title=self.label(head,' · '.join(x for x in ((f'提醒 {self.unread or len(notes)}' if notes else ''),(f'待办 {len(todo)}' if todo else ('' if notes else '即将轮到你')),(f'紧急 {urgent}' if urgent else '')) if x),font=self.bold,bg=T['head'])
        title.pack(side='left')
        for w in (head,dot,title):
            w.bind('<ButtonPress-1>',self.start_drag);w.bind('<B1-Motion>',self.on_drag);w.bind('<ButtonRelease-1>',self.end_drag)
        self.button(head,'×',self.hide).pack(side='right')
        self.button(head,'⏸',self.snooze_menu,event=True).pack(side='right')
        self.button(head,'+' if self.state.get('collapsed') else '–',self.toggle).pack(side='right')
        if not self.state.get('collapsed'):
            for i,x in enumerate(rows[:REMINDER_MAX_ROWS]):
                if x.get('kind')=='notice' and i==0 or x.get('kind')!='notice' and i and rows[i-1].get('kind')=='notice':
                    self.label(self.body,'提醒' if x.get('kind')=='notice' else '待办',font=self.small,fg=T['muted'],padx=self.px(10)).pack(fill='x',pady=(self.px(6),0))
                row=tk.Frame(self.body,bg=T['bg'],cursor='hand2');row.pack(fill='x',padx=self.px(8),pady=(self.px(6),0))
                bar=tk.Frame(row,bg=REMINDER_COLORS.get(x.get('urgency'),T['muted']),width=self.px(3));bar.pack(side='left',fill='y')
                text=tk.Frame(row,bg=T['bg']);text.pack(side='left',fill='x',expand=True,padx=(self.px(8),0))
                t1=self.label(text,x.get('title',''),font=self.bold,wraplength=width-self.px(70))
                t1.pack(fill='x')
                meta=[x.get('project',''),x.get('label',''),x.get('action','')]
                if x.get('due_ts'):meta.append(('已逾期 ' if x.get('overdue') else '截止 ')+time.strftime('%m-%d %H:%M',time.localtime(x['due_ts'])))
                if x.get('blocking'):meta.append(f"阻塞 {x['blocking']} 个 Agent 任务")
                t2=self.label(text,' · '.join(m for m in meta if m),font=self.small,fg=REMINDER_COLORS[3] if x.get('overdue') else T['muted'],wraplength=width-self.px(70))
                t2.pack(fill='x')
                ok_btn=self.label(row,'✓',font=self.bold,fg=T['muted'],cursor='hand2',padx=self.px(6))
                ok_btn.pack(side='right');ok_btn.bind('<Button-1>',lambda e,v=x:self.dismiss(v))
                ok_btn.bind('<Enter>',lambda e,b=ok_btn:b.configure(fg=T['ok']));ok_btn.bind('<Leave>',lambda e,b=ok_btn:b.configure(fg=T['muted']))
                for w in (row,bar,text,t1,t2):
                    w.bind('<Button-1>',lambda e,v=x:self.open(v))
                    w.bind('<Enter>',lambda e,ws=(row,text,t1,t2):[z.configure(bg=T['hover']) for z in ws])
                    w.bind('<Leave>',lambda e,ws=(row,text,t1,t2):[z.configure(bg=T['bg']) for z in ws])
            foot=[]
            if len(rows)>REMINDER_MAX_ROWS:foot.append(f'还有 {len(rows)-REMINDER_MAX_ROWS} 项')
            if self.error:foot.append('未连接：'+self.error)
            f=self.label(self.body,' · '.join(foot+['打开工作台']),font=self.small,fg=REMINDER_COLORS[2] if self.error else T['muted'],cursor='hand2',padx=self.px(10),pady=self.px(6))
            f.pack(fill='x',pady=(self.px(4),0));f.bind('<Button-1>',lambda e:self.open(None))
        self.root.attributes('-alpha',self.alpha)
        self.root.update_idletasks()
        h=self.body.winfo_reqheight()+2
        self.place(width,h)
        if not self.shown:self.root.deiconify();self.shown=True
        self.root.attributes('-topmost',True)

    def place(self,w,h):
        left,top,right,bottom=work_area(self.root)
        pos=self.state.get('pos')
        if isinstance(pos,list) and len(pos)>=2:
            x=max(left,min(int(pos[0]),right-w));y=max(top,min(int(pos[1]),bottom-h))
            if len(pos)>=4 and int(pos[1])+int(pos[3])>=bottom-self.px(40):y=bottom-h-self.px(12)  # 贴底放置时向上生长
        else:x,y=default_reminder_xy(left,top,right,bottom,w,self.px(16),self.px(80))
        self.root.geometry(f'{w}x{h}+{x}+{y}')

    def run(self):
        try:self.root.mainloop()
        finally:self.quit.set()


def work_area(root):
    """桌面工作区(去掉任务栏)。"""
    if os.name=='nt':
        try:
            import ctypes
            from ctypes import wintypes
            r=wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30,0,ctypes.byref(r),0):return r.left,r.top,r.right,r.bottom
        except (OSError,AttributeError):pass
    return 0,0,root.winfo_screenwidth(),root.winfo_screenheight()-40


def run_reminder(parent=None):
    """单实例运行桌面待办窗。parent: 启动它的工作台进程号, 工作台退出后自动退出。"""
    home=Path(C.HOME);home.mkdir(parents=True,exist_ok=True);lock=home/'reminder.lock'
    try:
        old=int(lock.read_text(encoding='utf-8'))
        if old!=os.getpid() and C._alive(old):return
    except (OSError,ValueError):pass
    lock.write_text(str(os.getpid()),encoding='utf-8')
    try:
        import tkinter  # noqa: F401
    except ImportError:return
    try:ReminderWindow(parent).run()
    finally:
        try:
            if lock.read_text(encoding='utf-8')==str(os.getpid()):lock.unlink()
        except OSError:pass
