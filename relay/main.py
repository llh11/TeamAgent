"""模型中转: OpenAI 兼容入口。上游地址和 Key 上线后由管理员在 hub 网页里设置, 存在本站存储目录。
流程: 校验 rk_ -> 向 hub 申请授权(额度/降级) -> 转发上游(支持流式) -> 按 usage 回写计费。
多团队: 平台上游一份(网站管理员在 /platform 设置); 团队可以自带上游(团队管理员设置, 按团队保存在 team-upstreams.json),
团队成员的 rk_<团队>_… 密钥自动使用本团队的上游, 没有自带上游时使用平台上游并受平台试用额度约束。"""
import logging
import asyncio
import ipaddress
import json
import os
import re
import secrets
import socket
import sqlite3
import tempfile
import time
import uuid
from contextlib import contextmanager, asynccontextmanager, suppress
from urllib.parse import quote, urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

HERE = os.path.dirname(os.path.abspath(__file__))
_BOOT_PATH = os.path.join(HERE, "relay.json")
DEFAULT_COMPOSE_HUB_URL = "http://hub:8024"
_WEAK_SECRETS = {"", "changeme", "secret", "test", "dev", "relay-secret", "replace-me"}


def load_boot_config(env=None, boot_path=None):
    """加载中转启动配置：优先 relay.json，其次环境变量（容器默认指向 http://hub:8024）。"""
    env_map = os.environ if env is None else env
    path = _BOOT_PATH if boot_path is None else boot_path
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as boot_file:
            data = json.load(boot_file)
        return {
            "hub_url": str(data.get("hub_url") or DEFAULT_COMPOSE_HUB_URL).strip(),
            "relay_secret": str(data.get("relay_secret") or ""),
            "admin_secret": str(data.get("admin_secret") or ""),   # 不再回退到 relay_secret
            "source": "file",
        }
    secret = str(env_map.get("RELAY_SECRET", ""))
    return {
        "hub_url": str(env_map.get("RELAY_HUB_URL") or DEFAULT_COMPOSE_HUB_URL).strip(),
        "relay_secret": secret,
        "admin_secret": str(env_map.get("RELAY_ADMIN_SECRET") or ""),
        "source": "env",
    }


def validate_production_boot(boot):
    """校验生产启动配置（与测试夹具隔离）：要求合法 hub_url 与非空高强度 relay_secret。"""
    errors = []
    hub_url = str((boot or {}).get("hub_url") or "").strip()
    parts = urlsplit(hub_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        errors.append("RELAY_HUB_URL 必须是合法的 http:// 或 https:// 地址")
    secret = str((boot or {}).get("relay_secret") or "").strip()
    if secret.lower() in _WEAK_SECRETS or len(secret) < 16:
        errors.append("RELAY_SECRET 不能为空、不能使用占位值，且长度至少 16 个字符")
    admin = str((boot or {}).get("admin_secret") or "").strip()
    if admin.lower() in _WEAK_SECRETS or len(admin) < 16:
        errors.append("RELAY_ADMIN_SECRET 不能为空、不能使用占位值，且长度至少 16 个字符")
    elif admin == secret:
        errors.append("RELAY_ADMIN_SECRET 必须与 RELAY_SECRET 不同")
    if errors:
        raise RuntimeError("Relay 生产启动配置无效: " + "；".join(errors))
    return True


log = logging.getLogger("relay")
BOOT = load_boot_config()
STORE = os.environ.get("CLOUDPIVOT_STORAGE") or os.path.join(HERE, "data")
os.makedirs(STORE, exist_ok=True)
UPF = os.path.join(STORE, "upstream.json")
TEAMF = os.path.join(STORE, "team-upstreams.json")
ACCOUNTF = os.path.join(STORE, "account-upstreams.json")   # 成员本人的 TokenPay 授权，按账号编号保存
ACCESSF = os.path.join(STORE, "team-access.json")
POLICYF = os.path.join(STORE, "team-policies.json")   # 第 24 步：Hub 下发的团队模型策略（允许的模型），只含模型名
MODEL_ACCOUNT_MESSAGE = "团队尚未连接模型账户，请所有者或管理员完成连接"
MODEL_ACCOUNT_STATES = ("pending", "trial", "legacy", "connected")
TEAM_KEY = re.compile(r"rk_([a-f0-9]{32})_[a-f0-9]{32}")
HUB = BOOT["hub_url"].rstrip("/")
HDR = {"X-Relay-Secret": BOOT["relay_secret"]}
SELF_IPS = {x.strip() for x in os.environ.get("RELAY_SELF_IPS", "").split(",") if x.strip()}
FORBIDDEN_HOSTS = {"localhost", "localhost.localdomain", "metadata", "metadata.google.internal"}
MAX_ADMIN_BODY = 256 * 1024
MAX_CHAT_BODY = 16 * 1024 * 1024
_cfg_lock = asyncio.Lock()
TD_PORTAL = "https://tokendance.space/portal/api/v1"
APP_URL = "https://tokendance.space/apps/01MAEPB1TKVD0SVZE0C3K73PMS"   # 观猹分配的应用地址，归因和分润按它匹配，与 hub/tokendance.py 一致
TD_META = ("provider", "key_name", "limit", "quota_period", "connected_at")
TD_RECOVERY = {
    "top_up_balance": ("团队 TokenDance 账户余额不足，请团队管理员在「设置 → 团队模型」充值后重试", 402),
    "api_key_quota": ("TokenDance 授权的本周期限额已用完，请等待额度重置，或由团队管理员重新连接 TokenDance", 429),
    "reauthorize_api_key": ("TokenDance 授权已失效或被删除，请团队管理员在「设置 → 团队模型」重新连接 TokenDance", 401),
}

TP_RECOVERY = {
    "top_up_balance": ("你的 TokenPay 余额不足，请充值后重试；原授权仍然有效", 402),
    "api_key_quota": ("你的 TokenPay 本周期限额已用完，请等待额度重置，或重新连接并调整限额", 429),
    "reauthorize_api_key": ("你的 TokenPay 授权已失效、到期或总限额用完，请重新连接", 401),
}
WALLET_PATH = "/app#tokenpay"


def is_tokendance(url):
    host = (urlsplit(str(url or "")).hostname or "").lower()
    return host == "tokendance.space" or host.endswith(".tokendance.space")


def upstream_headers(u):
    headers = {"Authorization": "Bearer " + u["upstream_key"], "Content-Type": "application/json"}
    if is_tokendance(u.get("upstream_url")):
        headers["X-App-URL"] = APP_URL   # TokenDance 应用归因
    return headers


def recovery_error(resp, funding="team"):
    """TokenDance 用 TokenDance-Recovery-Action 响应头说明如何恢复；转成成员看得懂的提示。"""
    action = (resp.headers.get("tokendance-recovery-action") or "").strip()
    if action not in TD_RECOVERY:
        return None
    if funding == "credit":   # 平台自己的上游出问题，用户充值或重新授权都解决不了
        log.error("platform upstream needs attention: %s", action)
        return err("平台模型服务暂时不可用，请联系网站管理员；你的赠送额度没有扣减", 503)
    msg, code = (TP_RECOVERY if funding == "personal" else TD_RECOVERY)[action]
    detail = {"message": msg, "type": "tokendance_" + action}
    if funding == "personal":
        detail.update(code="tokenpay_" + action, connect_url=WALLET_PATH)
    return JSONResponse({"error": detail}, status_code=code,
                        headers={"X-TeamAgent-Recovery": action})


def check_upstream_url(url):
    """校验上游地址，阻断指向本机、内网、链路本地或云元数据的 SSRF。"""
    u = str(url or "").strip()
    try:
        parts = urlsplit(u)
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise ValueError("上游地址格式不正确") from None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("上游地址只能是 http:// 或 https:// 开头的合法网址")
    host = parts.hostname.lower().rstrip(".")
    if host in FORBIDDEN_HOSTS or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("上游地址不能指向本机或内网")
    def _validate_ip(raw_ip):
        ip = ipaddress.ip_address(raw_ip)
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global or str(ip) in SELF_IPS:
            raise ValueError("上游地址不能指向本机或内网")
    try:
        _validate_ip(host)
        return u
    except ValueError as e:
        if "不能指向" in str(e):
            raise
    if host.endswith(".test") and isinstance(getattr(http, "_transport", None), httpx.MockTransport):
        return u
    try:
        addrs = {ai[4][0].split("%")[0] for ai in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except OSError:
        raise ValueError(f"无法解析上游地址 {host}") from None
    if not addrs:
        raise ValueError(f"无法解析上游地址 {host}")
    for a in addrs:
        _validate_ip(a)
    return u


def _atomic_write_json(target_path, obj):
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=STORE)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(tmp, target_path)
    except BaseException:
        with suppress(OSError):
            os.remove(tmp)
        raise

@asynccontextmanager
async def lifespan(app):
    if os.environ.get("RELAY_STRICT_BOOT", "").strip().lower() in ("1", "true", "yes"):
        validate_production_boot(BOOT)
    task = asyncio.create_task(retry_billing())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await http.aclose()


app = FastAPI(lifespan=lifespan)
def resolve_pinned_ip(host, port):
    """解析域名并校验全部地址，返回一个已校验的 IP；任一地址指向内网即拒绝。"""
    try:
        ip = ipaddress.ip_address(host)
        addrs = [str(ip)]
    except ValueError:
        try:
            addrs = sorted({ai[4][0].split("%")[0] for ai in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})
        except OSError:
            raise ValueError("无法解析上游地址") from None
    if not addrs:
        raise ValueError("无法解析上游地址")
    ipv4, ipv6 = [], []
    for raw in addrs:
        ip = ipaddress.ip_address(raw)
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global or str(ip) in SELF_IPS:
            raise ValueError("上游地址不能指向本机或内网")
        (ipv4 if ip.version == 4 else ipv6).append(str(ip))
    return ipv4[0] if ipv4 else ipv6[0]


class PinnedTransport(httpx.AsyncHTTPTransport):
    """把上游连接钉到发请求这一刻已校验的 IP，防 DNS 重绑定；Host 头与 TLS SNI 保持原域名。"""

    async def handle_async_request(self, request):
        host = request.url.host
        internal = {urlsplit(HUB).hostname}
        if host and host not in internal:
            port = request.url.port or (443 if request.url.scheme == "https" else 80)
            try:
                ip = await asyncio.to_thread(resolve_pinned_ip, host, port)
            except ValueError as e:
                raise httpx.ConnectError(str(e), request=request) from None
            if ip != host:
                request.headers["Host"] = request.url.netloc.decode() if isinstance(request.url.netloc, bytes) else str(request.url.netloc)
                if request.url.scheme == "https":
                    request.extensions = dict(request.extensions, sni_hostname=host)
                request.url = request.url.copy_with(host=ip)
        return await super().handle_async_request(request)


http = httpx.AsyncClient(timeout=httpx.Timeout(600, connect=15), transport=PinnedTransport())


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    proto = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip().lower()
    if request.url.scheme == "https" or proto == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


def upstream():
    try:
        with open(UPF, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def team_upstreams():
    try:
        with open(TEAMF, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def account_upstreams():
    try:
        with open(ACCOUNTF, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


async def resolve_payer(rk, team, on_behalf=""):
    """问 Hub 这次调用由谁付款。返回 (funding, account, 错误响应)。令牌团队沿用平台上游。"""
    if not team:
        return "team", None, None
    t = team_upstreams().get(team) or {}
    provider = "" if not t.get("upstream_key") else "tokendance" if t.get("provider") == "tokendance" else "custom"
    try:
        code, r = await hub("/internal/payer", {"relay_key": rk, "team": team, "payer": on_behalf, "team_provider": provider})
    except Exception as e:
        log.warning("hub payer failed: %r", e)
        return "", None, err("暂时无法完成额度校验，请稍后重试", 502)
    if code != 200 or not r.get("ok"):
        body = {"message": r.get("error", "未授权"), "type": "relay_error"}
        body.update({k: v for k, v in (("code", r.get("reason_code")), ("connect_url", r.get("connect_url"))) if v})
        return "", None, JSONResponse({"error": body}, status_code=code if code in (401, 402, 403, 410, 429) else 502)
    return r["funding"], r.get("account"), None


def team_of(rk):
    m = TEAM_KEY.fullmatch(rk or "")
    return m[1] if m else ""


def team_access():
    try:
        with open(ACCESSF, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def platform_blocked(team, now=None):
    """没有自带上游的团队能否用平台模型。与 Hub 的 model_account.blocked 规则一致；没有记录的团队（老版本、令牌团队）放行。"""
    access = team_access()
    rec = (access.get("teams") or {}).get(team or "")
    if not rec:
        return False
    state, trial_on = rec.get("state"), bool(access.get("platform_trial"))
    if state in ("pending", "connected"):
        return True
    if state == "trial":
        return not trial_on
    if state == "legacy":
        return not trial_on and (now or time.time()) > float(rec.get("grace_until") or 0)
    return False


def team_policies():
    try:
        with open(POLICYF, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def policy_allowed(team):
    """团队（含所属组织）策略允许的模型；空列表表示不限制。"""
    rec = team_policies().get(team or "") or {}
    return [str(m) for m in rec.get("allowed") or [] if isinstance(m, str)]


def policy_error(allowed):
    """不在允许范围内时直接拒绝，不悄悄替换成别的模型。"""
    return JSONResponse({"error": {"message": "本团队仅允许使用：" + "、".join(allowed) + "。请改用其中的模型，或请团队负责人调整模型策略。",
                                   "type": "relay_error", "code": "model_not_allowed", "allowed": allowed}}, status_code=403)


def model_account_error():
    return JSONResponse({"error": {"message": MODEL_ACCOUNT_MESSAGE, "type": "relay_error", "code": "model_account_missing",
                                   "connect_url": "/app#manage-settings"}}, status_code=403)


def err(msg, code):
    return JSONResponse({"error": {"message": msg, "type": "relay_error"}}, status_code=code)


def is_admin(request):
    """/admin 只认独立的管理密钥；hub 通信密钥（relay_secret）不能调用管理接口。"""
    admin = BOOT.get("admin_secret") or ""
    if not admin or admin == BOOT.get("relay_secret"):
        return False
    return secrets.compare_digest(request.headers.get("x-relay-admin-secret", ""), admin)


async def hub(path, body):
    r = await http.post(HUB + path, json=body, headers=HDR, timeout=15)
    return r.status_code, r.json()


OUTBOX = os.path.join(STORE, "billing-outbox.sqlite3")


@contextmanager
def pending_db():
    from shared import mysql_backend
    db = mysql_backend.Connection(OUTBOX, STORE)
    try:
        db.executescript("CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY,payload TEXT);")
        yield db
    finally:
        db.close()


def _db_enqueue(rid, payload_str):
    with pending_db() as db:
        db.execute("INSERT OR IGNORE INTO pending(id,payload) VALUES(?,?)", (rid, payload_str))


def _db_delete(rid):
    with pending_db() as db:
        db.execute("DELETE FROM pending WHERE id=?", (rid,))


def _db_batch(limit=100):
    with pending_db() as db:
        return db.execute("SELECT id,payload FROM pending ORDER BY rowid ASC LIMIT ?", (limit,)).fetchall()


def _db_count():
    with pending_db() as db:
        return db.execute("SELECT COUNT(*) FROM pending").fetchone()[0]


async def deliver(rid, payload):
    try:
        code, result = await hub("/internal/usage", payload)
        # 200 成功，或 400/404/410 永久不可恢复（成员已删、团队已解散、格式非法）均出队，避免死信占满前 100 条造成队头阻塞
        if (code == 200 and result.get("ok")) or code in (400, 404, 410):
            await asyncio.to_thread(_db_delete, rid)
    except Exception as e:
        log.warning("billing deliver retry rid=%s err=%r", rid, e)


async def report(mid, model, usage, path, context):
    payload = {"request_id": context["request_id"], "member_id": mid, "model": model, "path": context.get("task_usage_path") or path,
               "usage": usage or None, "usage_estimated": bool(isinstance(usage, dict) and usage.get("estimated")),
               "started_ts": context["started_ts"],
               "price_snapshot": context.get("price_snapshot"), "team": context.get("team", ""), "own": bool(context.get("own")),
               "funding": context.get("funding", ""), "account": context.get("account")}
    await asyncio.to_thread(_db_enqueue, payload["request_id"], json.dumps(payload))
    await deliver(payload["request_id"], payload)


async def release_slot(mid, context):
    try:
        await hub("/internal/release", {"request_id": context["request_id"], "member_id": mid, "team": context.get("team", ""),
                                         "funding": context.get("funding", ""), "account": context.get("account")})
    except Exception:
        pass


async def retry_billing():
    while True:
        try:
            batch = await asyncio.to_thread(_db_batch, 100)
            for rid, payload in batch:
                await deliver(rid, json.loads(payload))
        except Exception as e:
            log.warning("retry_billing loop error: %r", e)
        await asyncio.sleep(10)


_BUILD_INFO_FIELDS = ("version", "release", "git_commit", "built_at")


def _build_info():
    """构建信息白名单：只返回版本、发布目录名、短哈希和构建时间，不含路径或密钥。"""
    info = {k: "" for k in _BUILD_INFO_FIELDS}
    try:
        with open(os.path.join(HERE, "build_info.json"), "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            for k in _BUILD_INFO_FIELDS:
                v = raw.get(k)
                if isinstance(v, str):
                    info[k] = v[:64]
    except (OSError, ValueError):
        pass
    if not info["release"]:
        parent = os.path.basename(os.path.dirname(HERE))
        if re.fullmatch(r"\d{8}-\d{6}-[A-Za-z0-9_]+", parent or ""):
            info["release"] = parent
    return info


@app.get("/health")
async def health():
    payload = _build_info()
    headers = {"Cache-Control": "no-store"}
    try:
        await asyncio.to_thread(_db_count)
    except Exception:
        return JSONResponse({"ok": False, "database": "mysql", **payload}, status_code=503, headers=headers)
    return JSONResponse({"ok": True, "database": "mysql", **payload}, headers=headers)


@app.get("/admin/config")
async def admin_get(request: Request):
    if not is_admin(request):
        return err("forbidden", 403)
    u = upstream()
    key = u.get("upstream_key", "")
    pending = await asyncio.to_thread(_db_count)
    return {"upstream_url": u.get("upstream_url", ""), "has_key": bool(key), "key_tail": key[-4:], "billing_pending": pending,
            "models": u.get("models", []), "default_model": u.get("default_model", "")}


async def _read_json_dict(request: Request, max_bytes: int):
    raw = await request.body()
    if len(raw) > max_bytes:
        raise ValueError("请求体过大")
    try:
        d = json.loads(raw or b"{}")
    except Exception:
        raise ValueError("请求体不是合法JSON") from None
    if not isinstance(d, dict):
        raise ValueError("请求体必须是JSON对象")
    return d


@app.post("/admin/config")
async def admin_set(request: Request):
    if not is_admin(request):
        return err("forbidden", 403)
    try:
        d = await _read_json_dict(request, MAX_ADMIN_BODY)
        if d.get("upstream_url"):
            d["upstream_url"] = check_upstream_url(d["upstream_url"])
    except ValueError as e:
        return err(str(e), 400)
    async with _cfg_lock:
        cur = upstream()
        for k in ("upstream_url", "upstream_key", "default_model"):
            if d.get(k) not in (None, ""):
                cur[k] = d[k]
        if "models" in d and isinstance(d["models"], list):
            cur["models"] = d["models"]
        await asyncio.to_thread(_atomic_write_json, UPF, cur)
    return {"ok": True}


@app.get("/admin/team-config")
async def team_get(request: Request):
    """团队自带上游的状态(不返回 Key)。"""
    if not is_admin(request):
        return err("forbidden", 403)
    t = team_upstreams().get(request.query_params.get("team", ""), {})
    key = t.get("upstream_key", "")
    return {"upstream_url": t.get("upstream_url", ""), "has_key": bool(key), "key_tail": key[-4:], "models": t.get("models", []),
            "default_model": t.get("default_model", ""), **{k: t.get(k) for k in TD_META if k in t}}


@app.post("/admin/team-config")
async def team_set(request: Request):
    """设置或清除某个团队的自带上游。由 hub 在团队管理员保存设置时调用。"""
    if not is_admin(request):
        return err("forbidden", 403)
    try:
        d = await _read_json_dict(request, MAX_ADMIN_BODY)
        if d.get("upstream_url"):
            d["upstream_url"] = check_upstream_url(d["upstream_url"])
    except ValueError as e:
        return err(str(e), 400)
    tid = str(d.get("team") or "")
    if not re.fullmatch(r"[a-f0-9]{32}", tid):
        return err("团队无效", 400)
    async with _cfg_lock:
        all_ = team_upstreams()
        if d.get("clear"):
            all_.pop(tid, None)
        else:
            cur = all_.get(tid, {})
            if d.get("upstream_url") and d["upstream_url"] != cur.get("upstream_url") and "provider" not in d:
                for k in TD_META:          # 改成其他上游后不再沿用 TokenDance 授权信息
                    cur.pop(k, None)
            for k in ("upstream_url", "upstream_key", "default_model"):
                if d.get(k) not in (None, ""):
                    cur[k] = d[k]
            for k in TD_META:
                if k in d:
                    cur[k] = d[k]
            if "models" in d and isinstance(d["models"], list):
                cur["models"] = d["models"]
            if not cur.get("upstream_url") or not cur.get("upstream_key"):
                return err("请同时提供上游地址和 Key", 400)
            all_[tid] = cur
        await asyncio.to_thread(_atomic_write_json, TEAMF, all_)
    return {"ok": True}


@app.post("/admin/account-config")
async def account_set(request: Request):
    """保存或清除某个账号本人的 TokenPay 授权。Key 只保存在这里，不返回给 Hub。"""
    if not is_admin(request):
        return err("forbidden", 403)
    try:
        d = await _read_json_dict(request, MAX_ADMIN_BODY)
    except ValueError as e:
        return err(str(e), 400)
    aid = str(d.get("account") or "")
    if not re.fullmatch(r"[1-9]\d{0,17}", aid):
        return err("账号无效", 400)
    if not d.get("clear") and (not is_tokendance(d.get("upstream_url")) or not d.get("upstream_key")):
        return err("TokenPay 授权信息不完整", 400)
    async with _cfg_lock:
        all_ = account_upstreams()
        if d.get("clear"):
            all_.pop(aid, None)
        else:
            all_[aid] = {k: d[k] for k in ("upstream_url", "upstream_key", "default_model", "models", *TD_META) if d.get(k) not in (None, "")}
        await asyncio.to_thread(_atomic_write_json, ACCOUNTF, all_)
    return {"ok": True}


@app.post("/admin/team-policy")
async def policy_set(request: Request):
    """Hub 在团队或组织保存模型策略后下发：{"team": 团队编号, "allowed": [模型名...]}，空列表表示不限制。"""
    if not is_admin(request):
        return err("forbidden", 403)
    try:
        d = await _read_json_dict(request, MAX_ADMIN_BODY)
    except ValueError as e:
        return err(str(e), 400)
    tid = str(d.get("team") or "")
    if not re.fullmatch(r"[a-f0-9]{32}", tid):
        return err("团队无效", 400)
    allowed = d.get("allowed") or []
    if not isinstance(allowed, list) or len(allowed) > 200 or not all(isinstance(m, str) and 0 < len(m) <= 120 for m in allowed):
        return err("模型列表无效", 400)
    async with _cfg_lock:
        all_ = team_policies()
        if allowed:
            all_[tid] = {"allowed": allowed, "updated": time.time()}
        else:
            all_.pop(tid, None)
        await asyncio.to_thread(_atomic_write_json, POLICYF, all_)
    return {"ok": True}


@app.get("/admin/team-access")
async def access_get(request: Request):
    if not is_admin(request):
        return err("forbidden", 403)
    access = team_access()
    tid = request.query_params.get("team", "")
    return {"platform_trial": bool(access.get("platform_trial")), "team": (access.get("teams") or {}).get(tid, {}),
            "blocked": platform_blocked(tid) and not (team_upstreams().get(tid) or {}).get("upstream_key")}


@app.post("/admin/team-access")
async def access_set(request: Request):
    """Hub 同步团队模型账户状态与平台试用开关：没有自带上游的团队据此决定能否使用平台模型。"""
    if not is_admin(request):
        return err("forbidden", 403)
    try:
        d = await _read_json_dict(request, MAX_ADMIN_BODY)
    except ValueError as e:
        return err(str(e), 400)
    async with _cfg_lock:
        access = team_access()
        teams = dict(access.get("teams") or {})
        if "platform_trial" in d:
            access["platform_trial"] = bool(d["platform_trial"])
        if "team" in d:
            tid = str(d.get("team") or "")
            if not re.fullmatch(r"[a-f0-9]{32}", tid):
                return err("团队无效", 400)
            state = d.get("state")
            if state is None:
                teams.pop(tid, None)
            elif state not in MODEL_ACCOUNT_STATES:
                return err("模型账户状态无效", 400)
            else:
                try:
                    grace = float(d.get("grace_until") or 0)
                except (TypeError, ValueError):
                    return err("宽限截止时间无效", 400)
                teams[tid] = {"state": state, "grace_until": grace}
        access["teams"] = teams
        await asyncio.to_thread(_atomic_write_json, ACCESSF, access)
    return {"ok": True}


def _td_target(params):
    """account=本人的 TokenPay；team=旧版团队级授权（只用于历史对账）。"""
    if params.get("account"):
        return account_upstreams().get(str(params["account"]))
    return _td_team(str(params.get("team") or ""))


def _td_team(tid):
    t = team_upstreams().get(tid or "", {})
    if t.get("provider") != "tokendance" or not is_tokendance(t.get("upstream_url")) or not t.get("upstream_key"):
        return None
    return t


def _td_headers(t):
    return {"Authorization": "Bearer " + t["upstream_key"], "Content-Type": "application/json", "X-App-URL": APP_URL}


@app.get("/admin/team-tokendance")
async def td_status(request: Request):
    """团队 TokenDance 授权状态与余额（金额单位：元）。"""
    if not is_admin(request):
        return err("forbidden", 403)
    t = _td_target(request.query_params)
    if not t:
        return {"connected": False}
    out = {"connected": True, "key_name": t.get("key_name", ""), "key_tail": t["upstream_key"][-4:], "limit": t.get("limit"),
           "quota_period": t.get("quota_period"), "connected_at": t.get("connected_at")}
    try:
        r = await http.get(TD_PORTAL + "/user/balance", headers=_td_headers(t), timeout=15)
        if r.status_code == 200:
            b = (r.json() or {}).get("balance") or {}
            out.update(balance=int(b.get("balance") or 0) / 1e6, credits=int(b.get("credits") or 0) / 1e6,
                       used=int(b.get("credits_used") or 0) / 1e6)
        else:
            action = r.headers.get("tokendance-recovery-action", "")
            out["action"] = action
            out["error"] = (TP_RECOVERY if t.get("provider") == "tokenpay" else TD_RECOVERY).get(action, ("TokenDance 余额查询失败（HTTP %d）" % r.status_code, 0))[0]
    except (httpx.HTTPError, ValueError):
        out["error"] = "暂时无法连接 TokenDance"
    return out


@app.get("/admin/team-tokendance/usage")
async def td_usage(request: Request):
    """近 7 天本团队授权 Key 的 TokenDance 调用记录（按 Key 名称筛选，用于按实际扣费对账）。"""
    if not is_admin(request):
        return err("forbidden", 403)
    t = _td_target(request.query_params)
    if not t:
        return {"connected": False, "items": []}
    items, end_id = [], None
    for page in range(6):              # 开放平台限 1 次/秒，最多取 3000 条
        if page:
            await asyncio.sleep(1.1)
        params = {"window": "7d", "limit": 500, **({"end_id": end_id} if end_id else {})}
        try:
            r = await http.get(TD_PORTAL + "/usage", params=params, headers=_td_headers(t), timeout=20)
            batch = (r.json() or {}).get("items") or [] if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            batch = None
        if batch is None:
            return err("TokenDance 调用记录读取失败", 502)
        for it in batch:
            if not t.get("key_name") or it.get("key_name") == t.get("key_name"):
                row = {k: it.get(k) for k in ("id", "created_at", "input_tokens", "output_tokens", "cached_tokens",
                                              "cost", "trace_id", "key_name")}
                row["is_success"] = "error" not in it
                items.append(row)
        if len(batch) < 500:
            break
        end_id = batch[-1].get("id")
    return {"connected": True, "items": items}


@app.post("/admin/team-tokendance/topup")
async def td_topup(request: Request):
    """创建 TokenDance 充值会话，付款由用户在 TokenDance 页面确认。"""
    if not is_admin(request):
        return err("forbidden", 403)
    try:
        d = await _read_json_dict(request, MAX_ADMIN_BODY)
        amount = int(d.get("amount"))
    except (ValueError, TypeError):
        return err("充值金额无效", 400)
    t = _td_target(d)
    if not t:
        return err("尚未连接 TokenPay", 400)
    if not 1 <= amount <= 100000:
        return err("充值金额须在 1 至 100,000 元之间", 400)
    try:
        r = await http.post(TD_PORTAL + "/payment/sessions", json={"amount": amount}, headers=_td_headers(t), timeout=20)
        s = (r.json() or {}).get("session") or {}
    except (httpx.HTTPError, ValueError):
        return err("暂时无法连接 TokenDance", 502)
    if r.status_code not in (200, 201) or not s.get("payment_url"):
        return err("TokenDance 未创建充值会话（HTTP %d）" % r.status_code, 502)
    return {"ok": True, "id": s.get("id"), "payment_url": s["payment_url"], "expired_at": s.get("expired_at")}


@app.get("/v1/models")
async def models(request: Request):
    auth = request.headers.get("authorization", "")
    rk = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
    team = team_of(rk)
    funding, account, _ = await resolve_payer(rk, team) if rk else ("", None, None)
    own = account_upstreams().get(str(account), {}) if funding == "personal" else team_upstreams().get(team, {}) if funding == "team" and team else {}
    u = own if own.get("upstream_url") and own.get("upstream_key") else upstream()
    allowed = policy_allowed(team) if team else []   # 第 24 步：只列出策略允许的模型
    return {"object": "list", "data": [{"id": m, "object": "model"} for m in u.get("models", []) if not allowed or m in allowed]}


def _estimate_prompt_tokens(messages):
    if not isinstance(messages, list):
        return 1
    chars = 0
    for m in messages:
        if isinstance(m, dict):
            c = m.get("content")
            if isinstance(c, str):
                chars += len(c)
            elif isinstance(c, list):
                chars += len(json.dumps(c, ensure_ascii=False))
    return max(1, (chars + 2) // 3)


@app.post("/v1/chat/completions")
async def chat(request: Request):
    auth = request.headers.get("authorization", "")
    rk = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
    team = team_of(rk)
    funding, account, problem = await resolve_payer(rk, team, request.headers.get("x-teamagent-payer", "")[:24])
    if problem is not None:
        return problem
    if funding == "personal":
        own = u = account_upstreams().get(str(account)) or {}
        if not u.get("upstream_key"):
            return JSONResponse({"error": {"message": TP_RECOVERY["reauthorize_api_key"][0], "type": "relay_error",
                                           "code": "tokenpay_reauthorize_api_key", "connect_url": WALLET_PATH}}, status_code=401)
    elif funding == "credit":
        own, u = {}, upstream()
    else:
        own = team_upstreams().get(team, {}) if team else {}
        u = own if own.get("upstream_url") and own.get("upstream_key") else upstream()
        if u is not own and team and platform_blocked(team):
            return model_account_error()
    if not u.get("upstream_url") or not u.get("upstream_key"):
        return err("上游模型尚未配置, 请管理员在后台设置", 503)
    try:
        check_upstream_url(u["upstream_url"])
    except ValueError as e:
        return err(str(e), 400)
    try:
        body = await _read_json_dict(request, MAX_CHAT_BODY)
    except ValueError as e:
        return err(str(e), 400 if "过大" not in str(e) else 413)
    allowed = u.get("models") or []
    selected = body.get("model") or u.get("default_model", "")
    pol = policy_allowed(team)
    if pol and selected not in pol:   # 第 24 步：策略拦截在 Relay，MCP 与本地助手经过这里同样受约束
        return policy_error(pol)
    if allowed and selected not in allowed:
        usable = [m for m in allowed if not pol or m in pol]
        selected = u["default_model"] if u.get("default_model") and (not pol or u["default_model"] in pol) else (usable or allowed)[0]
    req_id = uuid.uuid4().hex
    est_prompt_tok = _estimate_prompt_tokens(body.get("messages"))
    req_max_tok = body.get("max_tokens") or body.get("max_completion_tokens")
    try:
        code, a = await hub("/internal/authorize", {
            "relay_key": rk, "model": selected, "team": team, "own_upstream": u is own, "request_id": req_id,
            "funding": funding, "account": account,
            "input_tokens": est_prompt_tok,
            "max_tokens": req_max_tok,
            "usage_project": request.headers.get("x-teamagent-project", ""),
            "usage_task": request.headers.get("x-teamagent-task", ""),
            "usage_tag": request.headers.get("x-teamagent-usage", "")[:20],
        })
    except Exception as e:
        log.warning("hub authorize failed: %r", e)
        return err("暂时无法完成额度校验，请稍后重试", 502)
    if code != 200 or not a.get("ok"):
        return err(a.get("error", "未授权"), code if code in (401, 402, 403, 410, 429) else 502)
    mid, model = a["member_id"], a["model"] or u.get("default_model", "")
    connection_headers = {"X-TeamAgent-Model": quote(model, safe=""),
                          "X-TeamAgent-Model-Source": "personal" if funding == "personal" else "team" if u is own or not team else "platform"}
    if a.get("notice"):   # 第 24 步：预算用完降级时明确告知调用方
        connection_headers["X-TeamAgent-Notice"] = quote(str(a["notice"])[:200], safe="")
    context = {"request_id": req_id, "started_ts": a.get("started_ts", time.time()),
               "price_snapshot": a.get("price_snapshot"), "team": team, "own": u is own,
               "task_usage_path": a.get("task_usage_path", ""), "funding": funding, "account": account}
    settled = False
    try:
        if allowed and model not in allowed:
            return err("额度降级模型不在可用模型列表，请管理员检查设置", 400)
        if pol and model not in pol:
            return policy_error(pol)
        body["model"] = model
        url = u["upstream_url"].rstrip("/") + "/chat/completions"
        headers = upstream_headers(u)
        if body.get("stream"):
            if not isinstance(body.get("stream_options"), dict):
                body["stream_options"] = {}
            body["stream_options"]["include_usage"] = True
            try:
                resp = await http.send(http.build_request("POST", url, json=body, headers=headers), stream=True)
            except httpx.HTTPError as e:
                log.warning("upstream stream failed: %r", e)
                return err("暂时无法连接上游模型，请稍后重试", 502)
            if resp.status_code != 200:
                data = await resp.aread()
                await resp.aclose()
                recovered = recovery_error(resp, funding)
                if recovered is not None:
                    return recovered
                try:
                    return JSONResponse(json.loads(data or b"{}"), status_code=resp.status_code)
                except ValueError:
                    log.warning("upstream non-json error status=%s body=%s", resp.status_code, data[:200].decode(errors="replace"))
                    return err("上游模型服务暂时不可用，请稍后重试", resp.status_code)

            async def gen():
                usage = {}
                out_chars = 0
                seen_done = False
                try:
                    async for line in resp.aiter_lines():
                        if line.startswith("data:"):
                            payload_txt = line[5:].strip()
                            if payload_txt == "[DONE]":
                                seen_done = True
                            elif payload_txt:
                                try:
                                    chunk = json.loads(payload_txt)
                                    if isinstance(chunk, dict):
                                        got = chunk.get("usage")
                                        if got:
                                            usage = got
                                        for ch in chunk.get("choices") or []:
                                            if isinstance(ch, dict):
                                                delta = ch.get("delta") or {}
                                                if isinstance(delta, dict):
                                                    out_chars += len(str(delta.get("content") or "")) + len(str(delta.get("reasoning_content") or ""))
                                except ValueError:
                                    pass
                        yield line + "\n"
                finally:
                    if not usage and not seen_done and out_chars > 0:
                        est_out = max(1, (out_chars + 2) // 3)
                        usage = {"prompt_tokens": est_prompt_tok, "completion_tokens": est_out, "total_tokens": est_prompt_tok + est_out, "estimated": True}
                    async def finalize():
                        try:
                            await resp.aclose()
                        finally:
                            await report(mid, model, usage, "chat-stream", context)
                    await asyncio.shield(finalize())
            settled = True
            return StreamingResponse(gen(), media_type="text/event-stream", headers=connection_headers)
        try:
            r = await http.post(url, json=body, headers=headers)
        except httpx.HTTPError as e:
            log.warning("upstream request failed: %r", e)
            return err("暂时无法连接上游模型，请稍后重试", 502)
        if r.status_code != 200:
            recovered = recovery_error(r, funding)
            if recovered is not None:
                return recovered
        try:
            data = r.json()
        except ValueError:
            log.warning("upstream non-json response body=%s", r.text[:200])
            return err("上游模型返回格式异常，请稍后重试", 502)
        if r.status_code == 200:
            settled = True
            await report(mid, model, data.get("usage"), "chat", context)
        return JSONResponse(data, status_code=r.status_code, headers=connection_headers if r.status_code == 200 else None)
    finally:
        if not settled:
            await release_slot(mid, context)
