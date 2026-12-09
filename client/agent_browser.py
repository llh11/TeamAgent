"""Bounded MCP stdio adapter for the official Playwright MCP server."""
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time
from urllib.parse import urlsplit
import uuid

import agent_design as D

VERSION = '0.0.83'
HOME = Path.home()/'.teamhub'/'playwright-mcp'


def status():
    package=HOME/'node_modules/@playwright/mcp/package.json'
    try:
        ready=json.loads(package.read_text(encoding='utf-8'))['version']==VERSION
    except (OSError,ValueError,KeyError):
        ready=False
    return {'ready':ready and bool(shutil.which('node')), 'version':VERSION,'node':bool(shutil.which('node'))}


def install(log=print):
    npm=shutil.which('npm.cmd' if os.name=='nt' else 'npm')
    if not npm or not shutil.which('node'):
        raise ValueError('请先安装 Node.js 18 或更高版本，再安装 Playwright MCP')
    HOME.mkdir(parents=True,exist_ok=True)
    log('正在安装 Microsoft Playwright MCP '+VERSION+'…')
    proc=D.popen([npm,'install','--prefix',str(HOME),'--no-audit','--no-fund','--ignore-scripts','@playwright/mcp@'+VERSION],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        proc.wait(timeout=300)
        if proc.returncode or not status()['ready']:
            raise ValueError('Playwright MCP 安装失败，请检查 Node.js 和 npm 网络')
    finally:
        D.terminate(proc)
    log('Playwright MCP 已安装')


class BrowserSession:
    def __init__(self, root, stop):
        self.root=Path(root).resolve();self.stop=stop;self.proc=None;self.responses=queue.Queue();self.seq=0
        self.origin=None;self.tools={};self.url=None
        self.output=self.root/'.teamhub'/'browser'/uuid.uuid4().hex[:12]

    def _read(self):
        try:
            for line in self.proc.stdout:
                try:
                    msg=json.loads(line)
                    if 'id' in msg:self.responses.put(msg)
                except (ValueError,TypeError):pass
        finally:self.responses.put({'disconnected':True})

    def _rpc(self,method,params,notification=False):
        if self.stop.is_set():raise ValueError('浏览器任务已停止')
        self.seq+=1;ident=self.seq
        msg={'jsonrpc':'2.0','method':method,'params':params}
        if not notification:msg['id']=ident
        try:
            self.proc.stdin.write(json.dumps(msg)+'\n');self.proc.stdin.flush()
        except (OSError,ValueError):raise ValueError('Playwright MCP 已退出')
        if notification:return {}
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            if self.stop.is_set():self.close();raise ValueError('浏览器任务已停止')
            try:r=self.responses.get(timeout=.2)
            except queue.Empty:continue
            if r.get('disconnected'):raise ValueError('Playwright MCP 连接已断开')
            if r.get('id')!=ident:continue
            if 'error' in r:raise ValueError(str(r['error'])[:500])
            return r.get('result',{})
        self.close();raise ValueError('Playwright MCP 45秒未响应')

    def _start(self,url):
        if not status()['ready']:raise ValueError('请先在设计工坊安装 Playwright MCP')
        if hasattr(D, '_ensure_preview_path'): D._ensure_preview_path()
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:executable=p.chromium.executable_path
        if not Path(executable).is_file():
            exe = D.preview_status().get('executable') if hasattr(D, 'preview_status') else ''
            if exe and Path(exe).is_file(): executable = exe
            else: raise ValueError('请先安装视觉预览 Chromium')
        self.output.mkdir(parents=True,exist_ok=True)
        parsed=urlsplit(url);self.origin=f'{parsed.scheme}://{parsed.netloc}'
        args=[shutil.which('node'),str(HOME/'node_modules/@playwright/mcp/cli.js'),
              '--headless','--isolated','--block-service-workers','--allowed-origins',self.origin,
              '--output-dir',str(self.output),'--executable-path',executable]
        env={k:v for k,v in os.environ.items() if not any(s in k.upper() for s in ('TOKEN','SECRET','PASSWORD','API_KEY','CREDENTIAL'))}
        self.proc=D.popen(args,cwd=str(self.root),env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',bufsize=1)
        try:
            self.reader=threading.Thread(target=self._read,daemon=True);self.reader.start()
            self._rpc('initialize',{'protocolVersion':'2024-11-05','capabilities':{},'clientInfo':{'name':'TeamAgent','version':__import__('teamctl').VERSION}})
            self._rpc('notifications/initialized',{},True)
            self.tools={x['name']:x for x in self._rpc('tools/list',{}).get('tools',[])}
        except BaseException:
            self.close()
            raise

    def _tool(self,name,args):
        if name not in self.tools:raise ValueError('MCP缺少工具 '+name)
        result=self._rpc('tools/call',{'name':name,'arguments':args})
        value='\n'.join(x.get('text','') for x in result.get('content',[]) if x.get('type')=='text')
        if result.get('isError'):raise ValueError(value[:800])
        # Check reported navigation after every action. Origin flags are not a complete sandbox.
        import re
        for reported in re.findall(r'Page URL:\s*(\S+)',value):
            p=urlsplit(reported)
            if f'{p.scheme}://{p.netloc}'!=self.origin:
                self.close();raise ValueError('页面离开当前本机预览地址，已关闭浏览器')
        return value[:8500]

    def perform(self,spec):
        if not isinstance(spec,dict):raise ValueError('browser须为对象')
        url=D.local_url(str(spec.get('url') or self.url or ''))
        p=urlsplit(url)
        if not p.port:raise ValueError('浏览器只连接带明确端口的本机测试页面')
        if self.proc and self.proc.poll() is not None:
            self.close()
        if self.origin and f'{p.scheme}://{p.netloc}'!=self.origin:
            self.close()
        if not self.proc:self._start(url)
        output=[]
        if self.url!=url:
            output.append(self._tool('browser_navigate',{'url':url}));self.url=url
        steps=spec.get('steps',[])
        if not isinstance(steps,list) or len(steps)>5:raise ValueError('每次最多5个MCP操作')
        for step in steps:
            if not isinstance(step,dict):raise ValueError('浏览器步骤格式错误')
            action=step.get('action');target=str(step.get('target',step.get('ref','')))[:200]
            if action=='snapshot':output.append(self._tool('browser_snapshot',{}));continue
            if action=='press':output.append(self._tool('browser_press_key',{'key':str(step.get('key','Tab'))[:60]}));continue
            if action not in ('click','type') or not target:raise ValueError('MCP操作需要snapshot/click/type/press及快照中的target')
            # Only expose bounded public test interactions; never fill credential fields.
            if action=='type' and any(x in json.dumps(step).lower() for x in ('password','secret','token','密码','api_key')):
                raise ValueError('MCP测试不填写凭据字段')
            name='browser_click' if action=='click' else 'browser_type'
            if name not in self.tools:raise ValueError('MCP缺少工具 '+name)
            props=self.tools[name].get('inputSchema',{}).get('properties',{})
            args={('target' if 'target' in props else 'ref'):target,'element':str(step.get('element','测试元素'))[:100]}
            if 'element' not in props:args.pop('element')
            if action=='type':args['text']=str(step.get('text',''))[:300]
            output.append(self._tool(name,args))
        if not steps or steps[-1].get('action')!='snapshot':output.append(self._tool('browser_snapshot',{}))
        return '\n\n'.join(output)[-12000:]

    def close(self):
        if self.proc:
            proc=self.proc
            D.terminate(proc)
            if hasattr(self,'reader'):self.reader.join(timeout=2)
            for pipe in (proc.stdin,proc.stdout):
                if pipe:pipe.close()
            self.proc=None
        self.url=None
        self.origin=None
        self.tools={}
