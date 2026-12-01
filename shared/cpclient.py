"""云枢(CloudPivot) API 客户端, 仅标准库。hub/relay 部署包与本地部署脚本共用。"""
import base64
import io
import json
import hashlib
import os
import time
import re
import secrets
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import zipfile

PUBLIC_DOMAINS = ("https://www.teamagents.top", "https://teamworkagent.top")
PUBLIC_HUB = PUBLIC_DOMAINS[0]
LEGACY_HOSTS = ("199.7.140.112", "199.7.140.33")
HOST = os.environ.get("CLOUDPIVOT_HOST", "www.teamagents.top")
BASES = [os.environ.get("CLOUDPIVOT_BASE", PUBLIC_HUB)]


def current_site_url(url):
    """Migrate retired legacy IP URLs (199.7.140.112 / 199.7.140.33) to www.teamagents.top."""
    if isinstance(url, str) and any(h in url for h in LEGACY_HOSTS):
        try:
            parts = urlsplit(url)
            if parts.scheme in ('http', 'https') and parts.hostname in LEGACY_HOSTS and not parts.username and not parts.password:
                path = ('/relay' + parts.path) if parts.port == 8025 else parts.path
                return urlsplit(PUBLIC_HUB)._replace(path=path, query=parts.query, fragment=parts.fragment).geturl()
        except ValueError:
            pass
    return url


class CPError(Exception):
    pass


def make_zip(files):
    """files: {相对路径: bytes}。路径统一正斜杠(云枢要求)。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, data in sorted(files.items()):
            info = zipfile.ZipInfo(path.replace("\\", "/"), date_time=(2026, 10, 24, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    return buf.getvalue()


class CP:
    def __init__(self, key, bases=None, host=HOST, timeout=120):
        self.key = key
        self.bases = bases or BASES
        self.host = host
        self.timeout = timeout

    def call(self, path, body=None, method=None):
        method = method or ("POST" if body is not None else "GET")
        data = json.dumps(body).encode() if body is not None else None
        return self._request(path, data, method, "application/json")

    def _request(self, path, data, method, content_type):
        last = None
        for base in self.bases:
            req = urllib.request.Request(f"{base}/api/v1/{path}", data=data, method=method)
            req.add_header("Authorization", "Bearer " + self.key)
            req.add_header("Content-Type", content_type)
            if "127.0.0.1" in base and self.host:
                req.add_header("Host", self.host)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    raw = r.read()
                    code = r.status
            except urllib.error.HTTPError as e:
                raw = e.read()
                code = e.code
            except Exception as e:  # 连接类错误: 换下一个地址
                last = e
                continue
            try:
                return json.loads(raw.decode("utf-8-sig"))
            except Exception:
                last = CPError(f"HTTP {code} 非JSON响应 {base}: {raw[:200]!r}")
        raise CPError(f"云枢不可达: {last}")

    def verify(self):
        return self.call("auth-verify.php", {}).get("code") == 0

    def sites(self):
        result = self.call("sites.php", {})
        if result.get("code") != 0:
            raise CPError("站点列表查询失败: " + str(result.get("message")))
        d = result.get("data")  # 云枢的 sites.php 对 GET 会返回 502, 用 POST
        if isinstance(d, dict):
            d = d.get("sites") or d.get("items") or d.get("list") or []
        return d if isinstance(d, list) else []

    def site_url(self, name):
        for s in self.sites():
            if s.get("name") == name:
                if s.get("site_url"):
                    return current_site_url(s["site_url"])
                if s.get("port"):
                    return f"http://{self.host}:{s['port']}"
        return None

    def upload(self, zip_bytes, filename, site_name, version, auto_deploy=False):
        if len(zip_bytes) > 8 * 1024 * 1024 and version:
            return self.upload_chunks(zip_bytes,filename,site_name,version,auto_deploy)
        body = {"file_b64": base64.b64encode(zip_bytes).decode(), "filename": filename,
                "site_name": site_name, "version": version}
        if auto_deploy:
            body["auto_deploy"] = 1
        return self.call("upload.php", body)

    def upload_chunks(self, data, filename, site_name, version, auto_deploy=False):
        size = 3 * 1024 * 1024
        total = (len(data) + size - 1) // size
        upload_id = "up_" + secrets.token_hex(12)
        boundary = "cloudpivot-" + secrets.token_hex(12)
        line = f"--{boundary}\r\n".encode()
        content_type = f"multipart/form-data; boundary={boundary}"
        for index in range(1,total+1):
            parts = [line + f'Content-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                     for key,value in (("upload_id",upload_id),("index",index),("total",total))]
            parts.append(line + b'Content-Disposition: form-data; name="p"; filename="part.bin"\r\n'
                         b'Content-Type: application/octet-stream\r\n\r\n')
            parts.extend((data[(index-1)*size:index*size],f"\r\n--{boundary}--\r\n".encode()))
            result = self._request("upload-chunk.php",b"".join(parts),"POST",content_type)
            if result.get("code") != 0:
                return result
        result = self.call("upload-complete.php",{
            "upload_id":upload_id,"total":total,"original_name":filename,"site_name":site_name,
            "version":version,"auto_deploy":int(auto_deploy),
        })
        if result.get("code")==0 and (result.get("data") or {}).get("sha256")!=hashlib.sha256(data).hexdigest():
            raise CPError("分片合并后的 SHA-256 与本地发布包不一致或云枢未返回摘要")
        return result

    def deploy_case(self, name, version, upload_id, runtime):
        return self.call("deploy-case.php", {"name": name, "version": version,
                                             "upload_id": upload_id, "runtime": runtime})

    def deploy_package(self, name, zip_bytes, version, runtime, log=print):
        """Upload, deploy and verify the exact site; never auto-deploy on a carrier site."""
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", name):
            raise CPError("无效的部署站点名")
        existing = {s.get("name"): s for s in self.sites()}
        fname = f"{name}-{version}.zip"
        previous = existing.get(name)
        if name in existing:
            if previous.get("runtime", runtime) != runtime:
                raise CPError(f"站点 {name} 的运行时不是 {runtime}，请更换站点名")
            carrier = name
        else:
            carrier = next((n for n in ("hub", "relay") if n in existing), next(iter(existing), None))
            if not carrier:
                raise CPError("首次建站需要一个已有站点作为上传载体，请先在云枢创建站点")
        # A new site's upload must not create an unrelated carrier version.
        r = self.upload(zip_bytes, fname, carrier, version if previous else "")
        log(f"上传至 {carrier}: {r.get('message')}")
        d = r.get("data") or {}
        if r.get("code") != 0 or not d.get("upload_id"):
            return False, r
        if d.get("sha256") and d["sha256"].lower() != hashlib.sha256(zip_bytes).hexdigest():
            raise CPError("上传包 SHA-256 与本地不一致，已停止部署")
        if previous:
            if not d.get("version_id"):
                raise CPError("上传未返回 version_id，已停止部署")
            r = self.call("deploy.php", {"site_id": previous["id"], "version_id": d["version_id"]})
        else:
            r = self.deploy_case(name, version, d["upload_id"], runtime)
        log(f"启动 {name}: {r.get('message')}")
        if r.get("code") != 0:
            return False, r
        url = self.site_url(name)
        check_path = "/"
        if runtime == "python":
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
                config = json.loads(z.read("cloudpivot.json"))
                check_path = (config.get("python") or {}).get("health_path") or "/"
        last = "未返回站点地址"
        for attempt in range(4):
            try:
                req = urllib.request.Request(url.rstrip("/") + check_path, headers={"Cache-Control": "no-cache"})
                with urllib.request.urlopen(req, timeout=15) as response:
                    if response.status == 200:
                        log(f"HTTP 健康检查通过: {url}{check_path}")
                        r["verified_url"] = url
                        return True, r
                    last = "HTTP " + str(response.status)
            except Exception as e:
                last = str(e)
            if attempt < 3:
                time.sleep(1)
        # Deployment succeeded but public health failed: restore the previously active version.
        rollback_note = "首次部署无旧版本可回滚"
        if previous and previous.get("current_version"):
            versions = (self.call(f"versions.php?site_id={previous['id']}").get("data") or {}).get("versions", [])
            old = next((v for v in versions if v.get("version") == previous["current_version"]), None)
            if old:
                rollback = self.call("rollback.php", {"site_id": previous["id"], "version_id": old["id"]})
                rollback_note = "已回滚旧版本" if rollback.get("code") == 0 else "回滚失败: " + str(rollback.get("message"))
        return False, {"code": 502, "message": f"站点 HTTP 健康检查未通过: {last}；{rollback_note}"}
