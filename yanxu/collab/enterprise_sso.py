"""Optional OIDC and SAML authentication bound to existing TeamAgent accounts."""
import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import accounts
from auth import fail, ok
from flask import Blueprint, current_app, request, session

bp = Blueprint("enterprise_sso", __name__)
IDENTITY_DDL = """
CREATE TABLE IF NOT EXISTS sso_identities(
    provider TEXT NOT NULL, issuer TEXT NOT NULL, subject_hash TEXT NOT NULL, account INTEGER NOT NULL,
    linked_at REAL NOT NULL, PRIMARY KEY(provider, subject_hash)
);
CREATE TABLE IF NOT EXISTS sso_assertions(
    id TEXT PRIMARY KEY, expires REAL NOT NULL
);
"""


def install(app):
    path = os.environ.get("TEAMAGENT_SSO_CONFIG")
    app.extensions["teamagent_sso"] = {}
    if not path:
        return
    secret = os.environ.get("TEAMAGENT_SSO_SESSION_KEY", "")
    origin = os.environ.get("HUB_PUBLIC_URL", "").rstrip("/")
    root = urlsplit(origin)
    if len(secret) < 32 or root.scheme != "https" or not root.hostname or root.path or root.query or root.fragment:
        raise ValueError("SSO requires a public HTTPS origin and a session key of at least 32 characters")
    app.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_NAME="teamagent_sso_flow",
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="None",  # SAML ACS is an IdP cross-site POST.
    )
    providers = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(providers, dict):
        raise TypeError("SSO provider configuration must be an object")
    for name, spec in providers.items():
        if (not isinstance(spec, dict) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,30}", name)
                or spec.get("kind") not in ("oidc", "saml")):
            raise ValueError(f"Unsupported SSO provider: {name}")
        callback = f"{origin}/auth/sso/{name}/callback"
        register(app, name, spec, origin, callback)


def register(app, name, spec, origin, callback):
    entry = {"kind": spec["kind"], "label": spec.get("label", name),
             "origin": origin, "callback": callback}
    if spec["kind"] == "oidc":
        from authlib.integrations.flask_client import OAuth

        oauth = app.extensions.get("teamagent_oauth")
        if oauth is None:
            oauth = OAuth(app)
            app.extensions["teamagent_oauth"] = oauth
        issuer = str(spec["issuer"]).rstrip("/")
        metadata = spec.get("discovery_url") or issuer + "/.well-known/openid-configuration"
        if urlsplit(issuer).scheme != "https" or urlsplit(metadata).scheme != "https":
            raise ValueError("OIDC issuer and discovery URL must use HTTPS")
        entry.update(issuer=issuer, client=oauth.register(
            name=name, client_id=spec["client_id"], client_secret=spec["client_secret"],
            server_metadata_url=metadata,
            client_kwargs={"scope": "openid profile", "code_challenge_method": "S256"},
        ))
    else:
        from onelogin.saml2.settings import OneLogin_Saml2_Settings

        settings = dict(spec["settings"])
        settings["strict"] = True
        settings["debug"] = False
        sp = dict(settings["sp"])
        sp["assertionConsumerService"] = {"url": callback, "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"}
        settings["sp"] = sp
        settings["security"] = {**settings.get("security", {}), "wantAssertionsSigned": True}
        if not (settings["idp"].get("x509cert") or settings["idp"].get("x509certMulti")):
            raise ValueError("SAML requires a trusted IdP signing certificate")
        OneLogin_Saml2_Settings(settings)
        entry.update(issuer=settings["idp"]["entityId"], settings=settings)
    app.extensions["teamagent_sso"][name] = entry


def provider(name):
    return current_app.extensions["teamagent_sso"].get(name)


def saml_auth(entry):
    from onelogin.saml2.auth import OneLogin_Saml2_Auth

    origin = urlsplit(entry["origin"])
    data = {
        "https": "on", "http_host": origin.netloc, "server_port": origin.port or 443,
        "script_name": request.path, "get_data": request.args.to_dict(), "post_data": request.form.to_dict(),
    }
    return OneLogin_Saml2_Auth(data, entry["settings"])


@bp.get("/api/accounts/sso")
def configured_providers():
    return ok(providers=[
        {"id": name, "label": entry["label"], "kind": entry["kind"]}
        for name, entry in current_app.extensions["teamagent_sso"].items()
    ])


@bp.get("/auth/sso/<name>/start")
def login(name):
    return begin(name, None)


@bp.post("/api/accounts/sso/<name>/bind")
@accounts.account_required
def bind(name):
    account = accounts.current_account()
    return begin(name, account["id"])


def begin(name, account_id):
    entry = provider(name)
    if not entry:
        return fail("统一登录入口未配置", 404)
    local_cookie = request.cookies.get(accounts.COOKIE) if account_id is not None else None
    if account_id is not None and not local_cookie:
        return fail("请使用已登录的浏览器绑定统一身份", 403)
    flow = {"account": account_id, "expires": time.time() + 600,
            "account_session": accounts.digest(local_cookie) if local_cookie else None}
    session[f"sso_flow_{name}"] = flow
    if entry["kind"] == "oidc":
        return entry["client"].authorize_redirect(entry["callback"])
    auth = saml_auth(entry)
    from flask import redirect

    destination = auth.login(return_to=entry["callback"])
    flow["request_id"] = auth.get_last_request_id()
    session[f"sso_flow_{name}"] = flow
    return redirect(destination)


@bp.route("/auth/sso/<name>/callback", methods=["GET", "POST"])
def callback(name):
    entry = provider(name)
    flow = session.pop(f"sso_flow_{name}", None)
    if not entry or not flow or flow["expires"] < time.time():
        return fail("统一登录请求已失效，请重新发起", 400)
    if flow["account"] is not None:
        with accounts.registry() as db:
            account = db.execute(
                "SELECT s.account FROM sessions s LEFT JOIN account_signin_blocks b ON b.account=s.account "
                "WHERE s.hash=? AND s.account=? AND s.expires>? AND b.account IS NULL",
                (flow["account_session"], flow["account"], time.time()),
            ).fetchone()
        if not account:
            return fail("请使用原登录账号重新绑定", 403)
    assertion = None
    try:
        if entry["kind"] == "oidc":
            if request.method != "GET":
                return fail("OIDC 回调方法无效", 405)
            token = entry["client"].authorize_access_token()
            user = token.get("userinfo") or {}
            if user.get("iss", "").rstrip("/") != entry["issuer"]:
                raise ValueError("OIDC issuer does not match configuration")
            subject = user.get("sub")
        else:
            if request.method != "POST":
                return fail("SAML 回调方法无效", 405)
            if not flow.get("request_id"):
                raise ValueError("SAML AuthnRequest ID is missing")
            auth = saml_auth(entry)
            auth.process_response(request_id=flow["request_id"])
            if auth.get_errors() or not auth.is_authenticated():
                raise ValueError("SAML assertion is invalid")
            if str(auth.get_nameid_format() or "").endswith(":transient"):
                raise ValueError("SAML transient NameID cannot identify a local account")
            subject = auth.get_nameid()
            assertion = auth.get_last_assertion_id()
            if not assertion:
                raise ValueError("SAML assertion ID is missing")
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError("External subject is missing")
    except Exception as error:  # noqa: BLE001 - provider libraries have heterogeneous failure classes.
        current_app.logger.warning("SSO callback rejected (%s)", type(error).__name__)
        return fail("统一身份核验失败，请检查客户端、回调地址及证书配置", 403)
    return finish(name, entry["issuer"], subject, flow["account"], assertion)


def finish(name, issuer, subject, account_id, assertion):
    subject_hash = hashlib.sha256(f"{issuer}\0{subject}".encode()).hexdigest()
    with accounts.registry() as db:
        db.executescript(IDENTITY_DDL)
    with accounts.registry(True) as db:
        if assertion:
            digest = hashlib.sha256(f"{issuer}\0{assertion}".encode()).hexdigest()
            db.execute("DELETE FROM sso_assertions WHERE expires<?", (time.time(),))
            if not db.execute(
                "INSERT OR IGNORE INTO sso_assertions VALUES(?,?)", (digest, time.time() + 86400)
            ).rowcount:
                return fail("SAML 断言已经使用", 409)
        binding = db.execute(
            "SELECT account FROM sso_identities WHERE provider=? AND subject_hash=?", (name, subject_hash)
        ).fetchone()
        if account_id is not None:
            if binding and binding["account"] != account_id:
                return fail("该外部身份已绑定其他账号", 409)
            if not binding:
                db.execute(
                    "INSERT INTO sso_identities VALUES(?,?,?,?,?)",
                    (name, issuer, subject_hash, account_id, time.time()),
                )
        else:
            if not binding:
                return fail("该身份还未绑定 TeamAgent 账号", 403)
            account_id = binding["account"]
        row = db.execute("SELECT id,username,name FROM accounts WHERE id=?", (account_id,)).fetchone()
    if not row:
        return fail("绑定账号不存在", 403)
    response = accounts.session_response(row)
    if response.status_code == 200:
        response.status_code = 303
        response.headers["Location"] = "/app"
    return response
