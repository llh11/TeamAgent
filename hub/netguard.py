"""出站请求守卫: 团队管理员可以配置模型中转地址, hub 会主动请求它。
只允许 http/https; 拒绝回环、内网、链路本地等非公网地址, 以及本服务器自己的公网 IP(官方中转端口除外);
不跟随重定向(否则可以先通过校验再 302 到内网)。请求时重新解析域名, 防止配置后改 DNS 指向内网。"""
import http.client
import ipaddress
import os
import socket
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlsplit

# 本服务器公网 IP 可通过 HUB_SELF_IPS 配置(逗号分隔)，官方中转域名放行并支持 HUB_RELAY_ALLOW 追加。
SELF_IPS = {x.strip() for x in os.environ.get('HUB_SELF_IPS', '').split(',') if x.strip()}
OFFICIAL = {
    'www.teamagents.top:443', 'teamagents.top:443',
    'dev.teamagents.top:443', 'research.teamagents.top:443',
    'teamworkagent.top:443', 'www.teamworkagent.top:443',
} | {x.strip() for x in os.environ.get('HUB_RELAY_ALLOW', '').split(',') if x.strip()}


def resolve(url):
    """校验并返回 (规范化地址, 固定解析后的目标 IP 或官方主机名); 不允许时抛出 ValueError。"""
    url = str(url or '').strip()
    try:
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == 'https' else 80)
    except ValueError:
        raise ValueError('地址格式不正确') from None
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        raise ValueError('模型服务地址只能是 http:// 或 https:// 开头的网址')
    host = parts.hostname.lower()
    if f'{host}:{port}' in OFFICIAL:
        return url, host
    if host.endswith(('.example', '.test')) and (os.environ.get('PYTEST_CURRENT_TEST') or os.environ.get('TEAMAGENT_ALLOW_TEST_DOMAINS') == '1'):
        return url, host
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError(f'无法解析地址 {host}') from None
    if not infos:
        raise ValueError(f'无法解析地址 {host}')
    pinned_v4 = None
    pinned_v6 = None
    for ai in infos:
        a = ai[4][0].split('%')[0]
        ip = ipaddress.ip_address(a)
        if getattr(ip, 'ipv4_mapped', None):
            ip = ip.ipv4_mapped
        if not ip.is_global or str(ip) in SELF_IPS:
            raise ValueError('模型服务地址不能指向本机或内网')
        if ip.version == 4 and pinned_v4 is None:
            pinned_v4 = str(ip)
        elif ip.version == 6 and pinned_v6 is None:
            pinned_v6 = str(ip)
    return url, (pinned_v4 or pinned_v6)


def check(url):
    """返回规范化的地址; 不允许时抛出 ValueError。"""
    return resolve(url)[0]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, '模型服务返回了重定向，已拒绝跟随', headers, fp)


def _pinned_opener(pinned_ip):
    class _PinnedHTTP(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.create_connection((pinned_ip, self.port), self.timeout, self.source_address)

    class _PinnedHTTPS(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection((pinned_ip, self.port), self.timeout, self.source_address)
            ctx = getattr(self, '_context', None) or ssl.create_default_context()
            self.sock = ctx.wrap_socket(raw, server_hostname=self.host)

    class _HTTPHandler(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(_PinnedHTTP, req)

    class _HTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(_PinnedHTTPS, req)

    return urllib.request.build_opener(_HTTPHandler, _HTTPSHandler, _NoRedirect)


_opener = urllib.request.build_opener(_NoRedirect)


def urlopen(req, timeout):
    _, pinned = resolve(req.full_url)
    return _pinned_opener(pinned).open(req, timeout=timeout)


def urlopen_internal(req, timeout):
    """仅用于受信任的环境变量内部模型服务地址(如 Docker Compose 的 http://relay:8025)，仍禁止重定向。"""
    parts = urlsplit(str(req.full_url or '').strip())
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('内部模型服务地址必须是合法的 http:// 或 https:// 网址')
    return _opener.open(req, timeout=timeout)
