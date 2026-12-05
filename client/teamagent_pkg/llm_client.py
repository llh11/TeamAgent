"""OpenAI 兼容模型客户端：流式/非流式调用、Tool Calls 映射、重试与回退。"""
import hashlib
import inspect
import json
import os
import re
import time
import urllib.error
import urllib.request

import teamctl
from .config import ACTION_KEYS, AGENT_TOOLS, _TOOLS_UNSUPPORTED, _ta, _truthy, resolve_model_config
from .protocol import _repair_json_text

def _tool_calls_to_action(tool_calls, content_text="", strict=False):
    """Convert OpenAI tool_calls list into the unified TeamAgent action dict."""
    act = {}
    if content_text and content_text.strip():
        act["say"] = content_text.strip()[:150]
    for tc in tool_calls:
        fn = (tc.get("function") or {})
        name = str(fn.get("name") or "").strip()
        if strict and not name:
            raise ValueError("工具调用缺少函数名称")
        raw_args = fn.get("arguments")
        if raw_args is None or raw_args == "":
            raw_args = "{}"
        parsed_ok = True
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args if isinstance(raw_args, dict) else None)
            if not isinstance(args, dict):
                parsed_ok = False
        except ValueError:
            try:
                args = json.loads(_repair_json_text(raw_args)) if isinstance(raw_args, str) else None
                if not isinstance(args, dict):
                    parsed_ok = False
            except ValueError:
                parsed_ok = False
                args = None
        if not parsed_ok:
            if strict:
                raise ValueError(f"工具调用 {name or '?'} 的参数 JSON 不完整或无法解析")
            args = {}
        if name == "read_file":
            act.setdefault("read", []).append(args)
        elif name == "edit_file":
            act.setdefault("edit", []).append(args)
        elif name == "write_file":
            act.setdefault("write", []).append(args)
        elif name == "delete_file":
            if args.get("path"):
                act.setdefault("delete", []).append(args["path"])
        elif name == "grep":
            act.setdefault("grep", []).append(args)
        elif name == "glob":
            act.setdefault("glob", []).append(args)
        elif name == "ls":
            act.setdefault("ls", []).append(str(args.get("path") or "."))
        elif name == "run_command":
            if args.get("timeout"):
                act.setdefault("run", []).append({"cmd": str(args.get("cmd") or ""), "timeout": args["timeout"]})
            elif args.get("cmd"):
                act.setdefault("run", []).append(str(args["cmd"]))
        elif name == "run_plugin":
            act["plugin"] = args
        elif name == "report_progress":
            for k in ("say", "progress", "accept_done", "done", "blocked", "human_request", "issue", "contract", "forge", "design_brief", "preview", "design_review", "browser", "plugin", "learn", "exchange", "inbox"):
                if k in args and args[k] is not None:
                    act[k] = args[k]
        elif name in ACTION_KEYS:
            act[name] = args
    return act


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "拒绝携带凭据跟随重定向", headers, fp)


_no_redirect_opener = urllib.request.build_opener(_NoRedirect)
_orig_urlopen = urllib.request.urlopen


def _safe_urlopen(req, timeout=30):
    if urllib.request.urlopen is not _orig_urlopen:
        return urllib.request.urlopen(req, timeout=timeout)
    return _no_redirect_opener.open(req, timeout=timeout)


class LLMError(Exception):
    def __init__(self, msg, code=0, retry_after=0):
        super().__init__(msg)
        self.code = code                # 0=连接/超时类, <0=主动中止, 其余为 HTTP 状态码
        self.retry_after = retry_after



def _tools_cache_key(acfg, resolved_model=""):
    """Scoped cache key for tool-calling capability: never shares state across different endpoints, keys, or models."""
    base = teamctl.current_server_url(str((acfg or {}).get("llm_base") or "")).rstrip("/")
    key_hash = hashlib.sha256(str((acfg or {}).get("llm_key") or "").encode("utf-8")).hexdigest()[:12]
    model = str(resolved_model or (acfg or {}).get("model") or "__default__").strip()
    return (base, key_hash, model)


def _to_int(v, default=0):
    try:
        if isinstance(v, bool):
            return default
        if isinstance(v, str):
            v = v.strip().rstrip("%")
        return int(float(v))
    except (TypeError, ValueError, OverflowError):
        return default


# ---------------- 模型调用 ----------------

def _http_error_text(e):
    try:
        return e.read()[:300].decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""


def _llm_once(acfg, messages, max_tokens, timeout, t_end, stop, tools=None):
    """单次调用。返回 (text, finish_reason)。支持原生 OpenAI tools/tool_calls，自动转换为统一动作 JSON。"""
    body = {"messages": messages, "max_tokens": max_tokens, "temperature": 0.2, "stream": True}
    if acfg["model"]:
        body["model"] = acfg["model"]
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    effort = acfg.get('reasoning_effort')
    if effort:
        body['reasoning_effort'] = effort
    elif acfg.get('model') in ('deepseek-flash','deepseek-v4-pro','deepseek-v4-flash'):
        # These models default to high thinking, which can consume the whole
        # bounded tool-action budget without producing any executable output.
        body['reasoning_effort'] = 'none' if acfg.get('_design_review') else 'low'
    req = urllib.request.Request(teamctl.current_server_url(acfg["llm_base"]).rstrip("/") + "/chat/completions", data=json.dumps(body).encode(), method="POST")
    req.add_header("Authorization", "Bearer " + acfg["llm_key"])
    req.add_header("Content-Type", "application/json")
    if acfg.get('_usage_task') and acfg["llm_key"].startswith("rk_"):
        req.add_header("X-TeamAgent-Task", str(acfg['_usage_task']))
        req.add_header("X-TeamAgent-Project", acfg['_usage_project'])
    try:
        with _safe_urlopen(req, timeout=timeout) as r:
            if "text/event-stream" not in (r.headers.get("Content-Type") or ""):
                data = json.loads(r.read().decode("utf-8", "replace"))
                ch = (data.get("choices") or [{}])[0]
                msg = ch.get("message") or {}
                text = msg.get("content") or ""
                tcs = msg.get("tool_calls") or []
                if tcs:
                    try:
                        act = _tool_calls_to_action(tcs, text, strict=True)
                    except ValueError as ve:
                        raise LLMError(f"工具调用参数不完整或无法解析: {ve}", 0) from ve
                    return json.dumps(act, ensure_ascii=False), ch.get("finish_reason") or "stop"
                if not text.strip():
                    raise LLMError("模型返回了空内容")
                return text, ch.get("finish_reason") or ""
            parts, finish, response_model = [], "", ""
            tc_acc = {}
            stream_done, interrupted = False, False
            try:
                for raw in r:
                    if stop is not None and stop.is_set():
                        raise LLMError("已停止", -1)
                    if time.monotonic() > t_end:
                        if tc_acc:
                            raise LLMError("流式工具调用超时中断，已丢弃不完整批次", -2)
                        if parts:
                            interrupted = True
                            break
                        raise LLMError("模型响应超过总时限", -2)
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        stream_done = True
                        break
                    try:
                        chunk = json.loads(payload)
                    except ValueError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    response_model = str(chunk.get('model') or response_model)
                    if chunk.get("error"):
                        raise LLMError("模型返回错误: " + json.dumps(chunk["error"], ensure_ascii=False)[:200])
                    for ch in chunk.get("choices") or []:
                        delta = ch.get("delta") or {}
                        piece = delta.get("content")
                        if piece:
                            parts.append(piece)
                        for dtc in delta.get("tool_calls") or []:
                            idx = dtc.get("index", 0)
                            slot = tc_acc.setdefault(idx, {"function": {"name": "", "arguments": ""}})
                            fn = dtc.get("function") or {}
                            if fn.get("name"):
                                slot["function"]["name"] += fn["name"]
                            if fn.get("arguments"):
                                slot["function"]["arguments"] += fn["arguments"]
                        if ch.get("finish_reason"):
                            finish = ch["finish_reason"]
                            stream_done = True
            except LLMError:
                raise
            except Exception as exc:  # noqa: BLE001 流中途断开: 工具调用严禁执行半截批次, 纯文本才当被截断
                if tc_acc:
                    raise LLMError(f"流式工具调用中途断开({type(exc).__name__})，已丢弃不完整批次", 0) from exc
                if not parts:
                    raise
                interrupted = True
                finish = "length"
            text = "".join(parts)
            if tc_acc:
                if interrupted or not stream_done or finish == "length":
                    raise LLMError("流式工具调用未正常结束或被截断，已拒绝执行该批次", 0)
                ordered = [tc_acc[i] for i in sorted(tc_acc)]
                try:
                    act = _tool_calls_to_action(ordered, text, strict=True)
                except ValueError as ve:
                    raise LLMError(f"流式工具调用参数不完整或无法解析，已拒绝执行该批次: {ve}", 0) from ve
                return json.dumps(act, ensure_ascii=False), finish or "stop"
            if not text.strip():
                if finish == 'length':
                    error = LLMError('模型推理耗尽输出额度，没有生成可执行内容；请降低思考强度或增加输出上限', -3)
                    error.response_model = response_model
                    raise error
                raise LLMError("模型返回了空内容")
            return text, finish
    except urllib.error.HTTPError as e:
        b = _http_error_text(e)
        if e.code == 402:
            raise LLMError("额度已用尽: " + b, 402)
        if e.code in (401, 403):
            raise LLMError("API Key 无效或无权限: " + b, e.code)
        ra = 0
        try:
            ra = int(e.headers.get("Retry-After") or 0)
        except (TypeError, ValueError):
            pass
        raise LLMError(f"模型接口返回 {e.code}: {b}", e.code, ra)
    except LLMError:
        raise
    except Exception as e:  # noqa: BLE001 网络类错误交给重试
        raise LLMError(f"连接模型失败: {type(e).__name__}: {e}")


def llm_chat(acfg, messages, max_tokens=8000, timeout=120, deadline=600, tries=3, stop=None, log=None, tools=None):
    """OpenAI 兼容 /chat/completions(流式)。返回 (text, finish_reason)。
    支持原生 tools/tool_calls，若上游不支持则自动回退到纯文本 JSON 模式。"""
    if not acfg["llm_base"] or not acfg["llm_key"]:
        raise LLMError("还没有配置模型接口地址和 API Key")
    t_end = time.monotonic() + deadline
    reasoning_retry = False
    model_key = _tools_cache_key(acfg)
    use_tools = tools if (tools and model_key not in _TOOLS_UNSUPPORTED) else None
    for attempt in range(tries):
        try:
            try:
                return _ta('_llm_once', _llm_once)(acfg, messages, max_tokens, timeout, t_end, stop, tools=use_tools)
            except LLMError as e:
                if use_tools and e.code in (400, 404, 422) and re.search(r'tool|function', str(e), re.I):
                    _TOOLS_UNSUPPORTED.add(model_key)
                    use_tools = None
                    if log:
                        log('  当前模型接口不支持原生 tool_calls，已自动回退到 JSON 模式')
                    return _ta('_llm_once', _llm_once)(acfg, messages, max_tokens, timeout, t_end, stop, tools=None)
                known = getattr(e,'response_model','') in ('deepseek-flash','deepseek-v4-pro','deepseek-v4-flash')
                already_low = acfg.get('model') in ('deepseek-flash','deepseek-v4-pro','deepseek-v4-flash')
                if e.code != -3 or not known or already_low or acfg.get('reasoning_effort') or reasoning_retry or (stop is not None and stop.is_set()) or time.monotonic() >= t_end:
                    raise
                # For an empty configured model, identify the relay's actual
                # model from its response. Retry once, within the same deadline.
                reasoning_retry = True
                corrected = dict(acfg, reasoning_effort='none' if acfg.get('_design_review') else 'low')
                if log:
                    log('  模型推理耗尽本轮额度，调整思考强度重试一次')
                return _ta('_llm_once', _llm_once)(corrected, messages, max_tokens, timeout, t_end, stop, tools=use_tools)
        except LLMError as e:
            retryable = e.code == 0 or e.code == 429 or e.code >= 500
            if not retryable or attempt == tries - 1 or (stop is not None and stop.is_set()):
                raise
            wait = min(60, max(e.retry_after, 5 * (attempt + 1))) if e.code == 429 else 5 * (attempt + 1)
            if time.monotonic() + wait > t_end:
                raise
            if log:
                log(f"  模型调用失败({e})，{wait} 秒后重试")
            if stop is not None:
                if stop.wait(wait):
                    raise LLMError("已停止", -1)
            else:
                time.sleep(wait)



def _llm_supports_tools():
    try:
        return "tools" in inspect.signature(llm_chat).parameters
    except (TypeError, ValueError):
        return False



def test_connection(acfg):
    t = time.time()
    llm_chat(acfg, [{"role": "user", "content": "只回复ok"}], max_tokens=16, timeout=40, deadline=60, tries=1)
    return f"连接正常（{int((time.time() - t) * 1000)} ms）"

