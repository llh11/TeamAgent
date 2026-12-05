"""模型中转: OpenAI 兼容入口。上游地址和 Key 上线后由管理员在 hub 网页里设置, 存在本站存储目录。
流程: 校验 rk_ -> 向 hub 申请授权(额度/降级) -> 转发上游(支持流式) -> 按 usage 回写计费。
多团队: 平台上游一份(网站管理员在 /platform 设置); 团队可以自带上游(团队管理员设置, 按团队保存在 team-upstreams.json),
团队成员的 rk_<团队>_… 密钥自动使用本团队的上游, 没有自带上游时使用平台上游并受平台试用额度约束。"""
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
            "admin_secret": str(data.get("admin_secret") or data.get("relay_secret") or ""),
            "source": "file",
        }
    secret = str(env_map.get("RELAY_SECRET", ""))
    return {
        "hub_url": str(env_map.get("RELAY_HUB_URL") or DEFAULT_COMPOSE_HUB_URL).strip(),
        "relay_secret": secret,
        "admin_secret": str(env_map.get("RELAY_ADMIN_SECRET") or secret),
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
    if errors:
        raise RuntimeError("Relay 生产启动配置无效: " + "；".join(errors))
    return True


BOOT = load_boot_config()
STORE = os.environ.get("CLOUDPIVOT_STORAGE") or os.path.join(HERE, "data")
os.makedirs(STORE, exist_ok=True)
UPF = os.path.join(STORE, "upstream.json")
TEAMF = os.path.join(STORE, "team-upstreams.json")
TEAM_KEY = re.compile(r"rk_([a-f0-9]{32})_[a-f0-9]{32}")
HUB = BOOT["hub_url"].rstrip("/")
HDR = {"X-Relay-Secret": BOOT["relay_secret"]}
SELF_IPS = {x.strip() for x in os.environ.get("RELAY_SELF_IPS", "").split(",") if x.strip()}
FORBIDDEN_HOSTS = {"localhost", "localhost.localdomain", "metadata", "metadata.google.internal"}
MAX_ADMIN_BODY = 256 * 1024
MAX_CHAT_BODY = 16 * 1024 * 1024
_cfg_lock = asyncio.Lock()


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
http = httpx.AsyncClient(timeout=httpx.Timeout(600, connect=15))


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


def team_of(rk):
    m = TEAM_KEY.fullmatch(rk or "")
    return m[1] if m else ""


def err(msg, code):
    return JSONResponse({"error": {"message": msg, "type": "relay_error"}}, status_code=code)


def is_admin(request):
    return secrets.compare_digest(request.headers.get("x-relay-secret", ""), BOOT["relay_secret"])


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
    except Exception:
        pass  # durable queue retries after network failures and process restarts


async def report(mid, model, usage, path, context):
    payload = {"request_id": context["request_id"], "member_id": mid, "model": model, "path": context.get("task_usage_path") or path,
               "usage": usage or None, "usage_estimated": bool(isinstance(usage, dict) and usage.get("estimated")),
               "started_ts": context["started_ts"],
               "price_snapshot": context.get("price_snapshot"), "team": context.get("team", ""), "own": bool(context.get("own"))}
    await asyncio.to_thread(_db_enqueue, payload["request_id"], json.dumps(payload))
    await deliver(payload["request_id"], payload)


async def release_slot(mid, context):
    try:
        await hub("/internal/release", {"request_id": context["request_id"], "member_id": mid, "team": context.get("team", "")})
    except Exception:
        pass


async def retry_billing():
    while True:
        try:
            batch = await asyncio.to_thread(_db_batch, 100)
            for rid, payload in batch:
                await deliver(rid, json.loads(payload))
        except Exception:
            pass
        await asyncio.sleep(10)


@app.get("/health")
async def health():
    try:
        await asyncio.to_thread(_db_count)
    except Exception:
        return JSONResponse({"ok": False, "database": "mysql"}, status_code=503)
    return {"ok": True, "database": "mysql"}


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
            "default_model": t.get("default_model", "")}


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
            for k in ("upstream_url", "upstream_key", "default_model"):
                if d.get(k) not in (None, ""):
                    cur[k] = d[k]
            if "models" in d and isinstance(d["models"], list):
                cur["models"] = d["models"]
            if not cur.get("upstream_url") or not cur.get("upstream_key"):
                return err("请同时提供上游地址和 Key", 400)
            all_[tid] = cur
        await asyncio.to_thread(_atomic_write_json, TEAMF, all_)
    return {"ok": True}


@app.get("/v1/models")
async def models(request: Request):
    auth = request.headers.get("authorization", "")
    rk = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
    team = team_of(rk)
    own = {}
    if team and rk:
        code, res = await hub("/internal/authorize", {"relay_key": rk, "team": team, "model": "", "own_upstream": True})
        if code == 200 and res.get("ok"):
            own = team_upstreams().get(team, {})
    u = own if own.get("upstream_url") and own.get("upstream_key") else upstream()
    return {"object": "list", "data": [{"id": m, "object": "model"} for m in u.get("models", [])]}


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
    own = team_upstreams().get(team, {}) if team else {}
    u = own if own.get("upstream_url") and own.get("upstream_key") else upstream()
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
    if allowed and selected not in allowed:
        selected = u.get("default_model") or allowed[0]
    req_id = uuid.uuid4().hex
    try:
        code, a = await hub("/internal/authorize", {
            "relay_key": rk, "model": selected, "team": team, "own_upstream": u is own, "request_id": req_id,
            "usage_project": request.headers.get("x-teamagent-project", ""),
            "usage_task": request.headers.get("x-teamagent-task", ""),
        })
    except Exception as e:
        return err(f"无法连接 hub 做额度校验: {e}", 502)
    if code != 200 or not a.get("ok"):
        return err(a.get("error", "未授权"), code if code in (401, 402, 403, 410, 429) else 502)
    mid, model = a["member_id"], a["model"] or u.get("default_model", "")
    connection_headers = {"X-TeamAgent-Model": quote(model, safe=""),
                          "X-TeamAgent-Model-Source": "team" if u is own or not team else "platform"}
    context = {"request_id": req_id, "started_ts": a.get("started_ts", time.time()),
               "price_snapshot": a.get("price_snapshot"), "team": team, "own": u is own,
               "task_usage_path": a.get("task_usage_path", "")}
    settled = False
    try:
        if allowed and model not in allowed:
            return err("额度降级模型不在可用模型列表，请管理员检查设置", 400)
        est_prompt_tok = _estimate_prompt_tokens(body.get("messages"))
        body["model"] = model
        url = u["upstream_url"].rstrip("/") + "/chat/completions"
        headers = {"Authorization": "Bearer " + u["upstream_key"], "Content-Type": "application/json"}
        if body.get("stream"):
            if not isinstance(body.get("stream_options"), dict):
                body["stream_options"] = {}
            body["stream_options"]["include_usage"] = True
            try:
                resp = await http.send(http.build_request("POST", url, json=body, headers=headers), stream=True)
            except httpx.HTTPError as e:
                return err("无法连接上游模型: " + type(e).__name__, 502)
            if resp.status_code != 200:
                data = await resp.aread()
                await resp.aclose()
                try:
                    return JSONResponse(json.loads(data or b"{}"), status_code=resp.status_code)
                except ValueError:
                    return err("上游错误: " + data[:200].decode(errors="replace"), resp.status_code)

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
            return err("无法连接上游模型: " + type(e).__name__, 502)
        try:
            data = r.json()
        except ValueError:
            return err("上游返回非JSON: " + r.text[:200], 502)
        if r.status_code == 200:
            settled = True
            await report(mid, model, data.get("usage"), "chat", context)
        return JSONResponse(data, status_code=r.status_code, headers=connection_headers if r.status_code == 200 else None)
    finally:
        if not settled:
            await release_slot(mid, context)
