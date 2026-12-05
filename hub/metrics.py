"""Process metrics with bounded labels and explicit scrape authorization."""
import hmac
import os
from collections import Counter
from threading import Lock
from time import monotonic

from flask import Blueprint, Response, g, request

bp = Blueprint("metrics", __name__)
_lock = Lock()
_requests = Counter()
_seconds = Counter()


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
    return Response(
        "\n".join(lines) + "\n", content_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
