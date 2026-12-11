"""Process metrics with bounded labels and explicit scrape authorization."""
import hmac
import os
from collections import Counter
from threading import Lock
from time import monotonic

from flask import Blueprint, Response, g, request

bp = Blueprint("metrics", __name__)
_lock = Lock()
_requests: Counter[tuple[str, int]] = Counter()
_seconds: Counter[tuple[str, int]] = Counter()
_model: Counter[str] = Counter()   # 第 16 段：模型调用预占 ok / denied
_tables_cache: list[float | int | None] = [0.0, None]   # [ts, count]，5 分钟缓存避免高频查 information_schema


def model_call(ok):
    with _lock:
        _model['ok' if ok else 'denied'] += 1


def install(app):
    @app.before_request
    def begin_observation():
        g.request_started = monotonic()

    @app.after_request
    def finish_observation(response):
        start = getattr(g, "request_started", None)
        if start is None or request.path == "/metrics":
            return response
        method = request.method if request.method in ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD") else "OTHER"
        key = (method, response.status_code // 100)
        with _lock:
            _requests[key] += 1
            _seconds[key] += monotonic() - start
        return response


def _gauges():
    """第 16 段：长作业积压（running 超过 10 分钟）与体验额度全站已发放金额。读取失败时不输出该项。"""
    import logging
    import time as _t
    out = []
    try:
        import accounts
        import store
        cutoff = _t.time() - 600
        team_ids = ['legacy']
        try:
            with accounts.registry() as c:
                team_ids.extend(r[0] for r in c.execute('SELECT id FROM teams').fetchall() if r[0] and r[0] != 'legacy')
        except Exception:
            pass
        n = 0
        for tid in team_ids:
            try:
                with store.team_scope(tid):
                    n += int(store.row("SELECT COUNT(*) n FROM jobs WHERE state='running' AND created_at<?", (cutoff,))['n'] or 0)
            except Exception:
                continue
        out += ['# HELP teamagent_jobs_stale Jobs running longer than 10 minutes.', '# TYPE teamagent_jobs_stale gauge', f'teamagent_jobs_stale {n}']
    except Exception:
        logging.getLogger(__name__).exception('stale job gauge failed')
    try:
        import accounts
        import store
        with accounts.registry() as c:
            s = c.execute('SELECT COALESCE(SUM(amount),0) FROM trial_claims').fetchone()[0]
            trial_teams = [r[0] for r in c.execute('SELECT DISTINCT team FROM trial_claims').fetchall() if r[0]]
        spent = 0.0
        for tid in trial_teams:
            try:
                with store.team_scope(tid):
                    spent += float(store.row("SELECT COALESCE(SUM(cost),0) c FROM usage WHERE COALESCE(upstream,'platform')='platform'")['c'] or 0.0)
            except Exception:
                continue
        out += [
            '# HELP teamagent_trial_granted_cny Total trial credit granted site-wide.',
            '# TYPE teamagent_trial_granted_cny gauge',
            f'teamagent_trial_granted_cny {float(s):.2f}',
            '# HELP teamagent_trial_spent_cny Total trial credit spent site-wide.',
            '# TYPE teamagent_trial_spent_cny gauge',
            f'teamagent_trial_spent_cny {spent:.4f}',
        ]
    except Exception:
        logging.getLogger(__name__).exception('trial gauge failed')
    try:
        from shared import mysql_backend
        if mysql_backend.enabled():
            now_m = monotonic()
            with _lock:
                cached_ts, cached_n = _tables_cache[0], _tables_cache[1]
            if cached_n is None or (now_m - float(cached_ts or 0.0)) >= 300.0:
                conn = mysql_backend.raw_connect()
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=%s",
                            (mysql_backend.database_name(),),
                        )
                        row = cur.fetchone()
                        cached_n = int(row[0] or 0) if row else 0
                finally:
                    conn.close()
                with _lock:
                    _tables_cache[0], _tables_cache[1] = now_m, cached_n
            out += [
                '# HELP teamagent_mysql_tables_total Total physical tables in the TeamAgent MySQL database.',
                '# TYPE teamagent_mysql_tables_total gauge',
                f'teamagent_mysql_tables_total {int(cached_n)}',
            ]
    except Exception:
        logging.getLogger(__name__).exception('mysql table count gauge failed')
    return out


@bp.get("/metrics")
def scrape():
    secret = os.environ.get("TEAMAGENT_METRICS_TOKEN", "")
    if not secret:
        return Response(status=404)
    header = request.headers.get("Authorization", "")
    if not hmac.compare_digest(header.encode(), f"Bearer {secret}".encode()):
        return Response(status=401, headers={"WWW-Authenticate": "Bearer"})
    with _lock:
        counts, durations = _requests.copy(), _seconds.copy()
    lines = [
        "# HELP teamagent_http_requests_total Completed Hub requests.",
        "# TYPE teamagent_http_requests_total counter",
    ]
    for (method, status), value in sorted(counts.items()):
        lines.append(f'teamagent_http_requests_total{{method="{method}",status_class="{status}xx"}} {value}')
    lines.extend([
        "# HELP teamagent_http_request_seconds_total Total elapsed seconds spent on Hub requests.",
        "# TYPE teamagent_http_request_seconds_total counter",
    ])
    for (method, status), value in sorted(durations.items()):
        lines.append(f'teamagent_http_request_seconds_total{{method="{method}",status_class="{status}xx"}} {value:.6f}')
    with _lock:
        model = _model.copy()
    lines += ['# HELP teamagent_model_calls_total Model call authorizations by result.', '# TYPE teamagent_model_calls_total counter']
    for k in ('ok', 'denied'):
        lines.append(f'teamagent_model_calls_total{{result="{k}"}} {model.get(k, 0)}')
    lines += _gauges()
    return Response(
        "\n".join(lines) + "\n", content_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
