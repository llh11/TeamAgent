"""A small dependency-free OpenAI-compatible client with TokenPay retry semantics."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any


class MissingAppUrlError(ValueError):
    """Raised when the required app binding URL is missing."""


class BillingHTTPError(RuntimeError):
    """Raised when a request receives an unrecoverable HTTP error."""

    def __init__(self, status_code: int, message: str = "HTTP request failed", response: Any = None):
        super().__init__(f"HTTP {status_code}: {message}")
        self.status_code = status_code
        self.response = response


class RechargeRequiredError(BillingHTTPError):
    """Raised when a 402 response cannot be recovered by the callback."""


@dataclass
class HTTPResponse:
    status_code: int
    body: Any = None
    headers: Mapping[str, str] | None = None

    @property
    def status(self) -> int:
        return self.status_code

    @property
    def text(self) -> str:
        if isinstance(self.body, bytes):
            return self.body.decode("utf-8", errors="replace")
        if isinstance(self.body, str):
            return self.body
        return json.dumps(self.body, ensure_ascii=False) if self.body is not None else ""

    def json(self) -> Any:
        if isinstance(self.body, (dict, list)):
            return self.body
        return json.loads(self.text) if self.text else None


def _status(response: Any) -> int | None:
    if isinstance(response, Mapping):
        value = response.get("status_code", response.get("status"))
    else:
        value = getattr(response, "status_code", getattr(response, "status", None))
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class MeteredLLMClient:
    """OpenAI-compatible client with mandatory app URL headers and one 402 retry.

    ``transport`` may be a callable accepting ``(method, url, headers, payload,
    timeout)`` or an object exposing ``request`` with the same arguments. This
    makes billing behavior testable without network access.
    """

    def __init__(self, api_key: str | None = None, app_url: str | None = None,
                 base_url: str = "https://api.openai.com/v1", *, oauth_api_key: str | None = None,
                 on_recharge_required: Callable[[], bool] | None = None,
                 transport: Any = None, timeout: float = 30.0, max_retries: int = 1):
        if not isinstance(app_url, str) or not app_url.strip():
            raise MissingAppUrlError("app_url is required for TokenPay binding")
        self.app_url = app_url.strip()
        self.base_url = base_url.rstrip("/")
        self.api_key = oauth_api_key or api_key or os.getenv("TOKENPAY_OAUTH_API_KEY") or os.getenv("OPENAI_API_KEY")
        self.on_recharge_required = on_recharge_required
        self.transport = transport
        self.timeout = timeout
        self.max_retries = 1 if max_retries else 0

    def _headers(self, headers: Mapping[str, str] | None) -> dict[str, str]:
        reserved = {"x-app-url", "http-referer", "authorization"}
        output = {str(key): str(value) for key, value in (headers or {}).items()
                  if str(key).casefold() not in reserved}
        output["X-App-Url"] = self.app_url
        output["HTTP-Referer"] = self.app_url
        if self.api_key:
            output["Authorization"] = f"Bearer {self.api_key}"
        return output

    def _url(self, path_or_url: str) -> str:
        if not isinstance(path_or_url, str) or not path_or_url:
            raise ValueError("path_or_url is required")
        return path_or_url if path_or_url.startswith(("http://", "https://")) else f"{self.base_url}/{path_or_url.lstrip('/')}"

    def _transport_request(self, method: str, url: str, headers: dict[str, str], payload: Any,
                           timeout: float) -> Any:
        if self.transport is not None:
            if callable(self.transport):
                try:
                    return self.transport(method, url, headers, payload, timeout)
                except TypeError as exc:
                    try:
                        return self.transport(method, url, headers, payload)
                    except TypeError:
                        raise exc
            try:
                return self.transport.request(method, url, headers, payload, timeout)
            except TypeError as exc:
                try:
                    return self.transport.request(method, url, headers, payload)
                except TypeError:
                    raise exc
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(url, data=body, method=method.upper(), headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
                content_type = response.headers.get("Content-Type", "")
                parsed: Any = raw
                if "json" in content_type:
                    try: parsed = json.loads(raw.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError): pass
                return HTTPResponse(response.status, parsed, dict(response.headers.items()))
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return HTTPResponse(exc.code, raw, dict(exc.headers.items()) if exc.headers else {})

    def request(self, method: str, path_or_url: str, *, json_body: Any = None,
                json: Any = None, data: Any = None, headers: Mapping[str, str] | None = None,
                timeout: float | None = None, on_recharge_required: Callable[[], bool] | None = None) -> Any:
        url = self._url(path_or_url)
        payload = json if json is not None else (json_body if json_body is not None else data)
        request_headers = self._headers(headers)
        retries = 0
        callback = on_recharge_required or self.on_recharge_required
        while True:
            try:
                response = self._transport_request(method, url, request_headers, payload, timeout or self.timeout)
            except urllib.error.HTTPError as exc:
                response = HTTPResponse(exc.code, exc.read(), dict(exc.headers.items()) if exc.headers else {})
            status = _status(response)
            if status != 402:
                if status is not None and status >= 400:
                    raise BillingHTTPError(status, "HTTP request failed", response)
                return response
            if retries >= self.max_retries or callback is None:
                raise RechargeRequiredError(402, "TokenPay balance is insufficient", response)
            try:
                recharged = bool(callback())
            except Exception as exc:
                raise RechargeRequiredError(402, f"recharge callback failed: {exc}", response) from exc
            if not recharged:
                raise RechargeRequiredError(402, "recharge callback did not confirm recharge", response)
            retries += 1

    def post(self, path_or_url: str, *, json: Any = None, data: Any = None,
             headers: Mapping[str, str] | None = None, **kwargs: Any) -> Any:
        return self.request("POST", path_or_url, json_body=json, data=data, headers=headers, **kwargs)

    def chat_completions(self, messages: list[dict], model: str, **kwargs: Any) -> Any:
        payload = {"model": model, "messages": messages}
        payload.update(kwargs.pop("json", {}) if isinstance(kwargs.get("json"), Mapping) else {})
        return self.post("/chat/completions", json=payload, **kwargs)

    complete = chat_completions
