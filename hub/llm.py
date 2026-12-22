"""hub -> relay 的 LLM 调用(OpenAI 兼容 /v1/chat/completions, 流式)。规划AI走 system 成员额度。"""
import contextvars
import json
import http.client
import os
import re
import time
import urllib.error
import urllib.request

import netguard
import store

# 用量标记：例如简报调用时设为 "brief"，经模型服务带到用量记录（path=/brief）
USAGE_TAG = contextvars.ContextVar("usage_tag", default="")


class IncompleteResponse(RuntimeError):
    """A completed request without a usable final answer may be retried once."""


class OutputLimit(IncompleteResponse):
    pass


class ModelHTTPError(RuntimeError):
    def __init__(self, message, status, retry_after=0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def _usage_counts(usage):
    if not isinstance(usage, dict):
        return {}
    details = usage.get('completion_tokens_details') or usage.get('output_tokens_details') or {}
    values = {'input_tokens': usage.get('prompt_tokens', usage.get('input_tokens')),
              'output_tokens': usage.get('completion_tokens', usage.get('output_tokens')),
              'reasoning_tokens': details.get('reasoning_tokens', usage.get('reasoning_tokens')) if isinstance(details, dict) else usage.get('reasoning_tokens'),
              'total_tokens': usage.get('total_tokens')}
    return {k: v for k, v in values.items() if type(v) is int and v >= 0}


class _ModelMetrics:
    def __init__(self, callback, model):
        self.callback = callback
        self.model = model
        self.connection = None
        self.started = self.last = time.monotonic()
        self.counts = {}
        self.output = self.reasoning = self.last_chars = 0
        self.token_sample = None
        self.token_rate = None
        self.phase = 'waiting'
        self.emit()

    def usage(self, payload):
        if isinstance(payload.get('model'), str) and payload['model']:
            self.model = payload['model'][:120]
        counts = _usage_counts(payload.get('usage'))
        count = counts.get('output_tokens')
        if count is not None:
            now = time.monotonic()
            if self.token_sample:
                ts, previous = self.token_sample
                if now > ts and count > previous:
                    self.token_rate = round((count - previous) / (now - ts), 1)
            if not self.token_sample or self.token_sample[1] != count:
                self.token_sample = (now, count)
        self.counts.update(counts)

    def emit(self, finished=False):
        now = time.monotonic()
        span = now - self.last
        chars = self.output + self.reasoning
        seconds = now - self.started
        current_rate = self.token_rate if self.token_sample and now - self.token_sample[0] <= 3 else None
        self.callback(dict(self.counts, model=self.model, connection=self.connection, phase='complete' if finished else self.phase,
                           elapsed=round(seconds, 2), output_chars=self.output, reasoning_chars=self.reasoning,
                           chars_per_second=round((chars - self.last_chars) / span, 1) if not finished and span >= 0.5 else None,
                           tokens_per_second=None if finished else current_rate,
                           average_tokens_per_second=round(self.counts['output_tokens'] / seconds, 1)
                           if finished and 'output_tokens' in self.counts and seconds > 0 else None))
        self.last, self.last_chars = now, chars


STREAM_ACTIVE_WINDOW = 30   # 秒：最近仍有数据到达视为活跃
STREAM_GRACE = 300          # 秒：活跃时超出总时长后的一次性宽限


def _read_stream(r, deadline, on_progress=None, metrics=None):
    """解析 SSE 流, 拼出完整回复。逐行读取, 数据持续到达, 云枢网关(约 120s)不会因总时长而断开。
    on_progress(text, think_chars): 约每秒回调一次, 供“规划监看”实时显示; 思考内容只统计字数不保存。"""
    parts, think, last, finish, done = [], 0, 0.0, None, False
    last_data, grace_used = time.time(), False
    for raw in r:
        now = time.time()
        if now > deadline:
            # 模型仍在持续产出（思考或正文）时宽限一次，避免长思考被总时长截断
            if not grace_used and now - last_data <= STREAM_ACTIVE_WINDOW:
                grace_used, deadline = True, now + STREAM_GRACE
            else:
                raise TimeoutError("模型思考时间过长，已达等待上限，请重试或缩小规划范围" if think and not parts else "模型响应超时")
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            done = True
            break
        try:
            chunk = json.loads(payload)
        except ValueError:
            continue
        if not isinstance(chunk, dict):
            continue
        if chunk.get("error"):
            raise RuntimeError("模型返回错误：" + json.dumps(chunk["error"], ensure_ascii=False)[:200])
        if metrics:
            metrics.usage(chunk)
        for ch in chunk.get("choices") or []:
            finish = ch.get('finish_reason') or finish
            delta = ch.get("delta") or {}
            piece = delta.get("content")
            if piece:
                parts.append(piece)
            reasoning = len(delta.get("reasoning_content") or delta.get("reasoning") or "")
            think += reasoning
            if piece or reasoning:
                last_data = time.time()
            if metrics:
                metrics.output += len(piece or '')
                metrics.reasoning += reasoning
                if piece or reasoning:
                    metrics.phase = 'output' if piece else 'reasoning'
        if metrics and time.monotonic() - metrics.last >= 1:
            metrics.emit()
        if on_progress and time.time() - last > 1.0:
            last = time.time()
            on_progress("".join(parts), think)
    if on_progress:
        on_progress("".join(parts), think)
    if metrics:
        metrics.emit(finished=True)
    if finish in ('length', 'max_tokens'):
        raise OutputLimit('单次回复达到输出上限')
    if finish == 'content_filter':
        raise RuntimeError('模型拦截了本次回复')
    if not finish and not done:
        raise IncompleteResponse('模型连接提前结束，未收到完整回复')
    if not ''.join(parts).strip():
        raise IncompleteResponse(f'模型只返回思考、没有正文（思考 {think} 字）' if think else '模型返回了空内容')
    return "".join(parts)


def _chat_once(messages, model, max_tokens, temperature, timeout, total, on_progress, on_metrics):
    """timeout: 单次读取的空闲超时(流式下每收到数据就重置); total: 整个调用的总时长上限。"""
    cfg = store.conf()
    sysm = store.row("SELECT relay_key FROM members WHERE role='system'")
    internal_relay = os.environ.get("RELAY_INTERNAL_URL", "").strip().rstrip("/")
    base_url = internal_relay or (cfg["relay_url"] or "").strip().rstrip("/")
    if not base_url or not sysm:
        raise RuntimeError("模型服务未配置：请网站管理员在后台设置模型服务地址并完成初始化")
    body = {"model": model or cfg["planner_model"] or cfg["default_model"], "messages": messages,
            "max_tokens": max_tokens, "temperature": temperature, "stream": True}
    metrics = _ModelMetrics(on_metrics, body['model']) if on_metrics else None
    req = urllib.request.Request(base_url + "/v1/chat/completions",
                                 data=json.dumps(body).encode(), method="POST")
    req.add_header("Authorization", "Bearer " + sysm["relay_key"])
    req.add_header("Content-Type", "application/json")
    import wallet
    if wallet.header():
        req.add_header("X-TeamAgent-Payer", wallet.header())   # 费用归发起人
    if USAGE_TAG.get():
        req.add_header("X-TeamAgent-Usage", USAGE_TAG.get())
    deadline = time.time() + total
    if not internal_relay:
        try:
            netguard.check(req.full_url)
        except ValueError as e:
            raise RuntimeError(str(e)) from None
    opener = netguard.urlopen_internal if internal_relay else netguard.urlopen
    try:
        with opener(req, timeout=timeout) as r:
            if metrics:
                from urllib.parse import unquote
                actual = r.headers.get("X-TeamAgent-Model")
                source = r.headers.get("X-TeamAgent-Model-Source")
                if actual and source in ("platform", "team", "personal"):
                    metrics.connection = {"model": unquote(actual)[:120], "source": source}
            if "text/event-stream" in (r.headers.get("Content-Type") or ""):
                text = _read_stream(r, deadline, on_progress, metrics)
                if not text.strip():
                    raise RuntimeError("模型返回了空内容")
                return text
            data = json.loads(r.read().decode())  # 上游不支持流式时退回整包 JSON
    except urllib.error.HTTPError as e:
        body = e.read()[:2000].decode(errors="replace")
        is_html = "<html" in body.lower() or "<!doctype" in body.lower()
        if e.code in (502, 503, 504) and is_html:
            raise ModelHTTPError(f"网关返回 {e.code}（请求超时或模型服务暂时不可用）", e.code) from None
        if is_html:
            raise RuntimeError("上游地址返回的是网页而不是模型接口，请检查设置里的上游地址（通常应以 /v1 结尾）")
        if e.code == 402:
            try:
                reason = str(json.loads(body)["error"]["message"])
            except (ValueError, KeyError, TypeError):
                reason = "额度已用尽：" + body[:200]
            raise RuntimeError(reason)
        retry_after = str(e.headers.get('Retry-After') or '') if e.headers else ''
        raise ModelHTTPError(f"模型接口返回 {e.code}：{body[:200]}", e.code,
                             min(int(retry_after), 60) if retry_after.isdecimal() else 0) from None
    if "choices" not in data:
        raise IncompleteResponse('模型没有返回可用回复')
    ch = (data.get('choices') or [{}])[0]
    msg = ch.get('message') or {}
    text = msg.get('content') or ''
    if metrics:
        metrics.usage(data)
        metrics.output = len(text)
        metrics.reasoning = len(msg.get('reasoning_content') or msg.get('reasoning') or '')
        metrics.emit(finished=True)
    if ch.get('finish_reason') in ('length', 'max_tokens'):
        raise OutputLimit('单次回复达到输出上限')
    if ch.get('finish_reason') == 'content_filter':
        raise RuntimeError('模型拦截了本次回复')
    if not text.strip():
        raise IncompleteResponse('模型没有返回正文')
    return text


def chat(messages, model=None, max_tokens=6000, temperature=0.2, timeout=180, total=900,
         on_progress=None, on_metrics=None, on_retry=None, validate=None):
    """Recover from partial replies and transient failures without retrying credentials or quota errors."""
    import model_account
    model_account.ensure_available()
    eff_timeout = 180 if timeout == 170 else max(5, min(int(timeout or 180), 600))
    eff_total = max(eff_timeout, min(int(total or 900), 1800))
    budget, deadline = max_tokens, time.monotonic() + eff_total
    original, prompt = list(messages), list(messages)
    for attempt in range(3):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('模型等待时间已达上限，请重试')
        delay = 0
        try:
            value = _chat_once(prompt, model, budget, temperature, min(eff_timeout, remaining), remaining, on_progress, on_metrics)
            if validate:
                validate(value)
            return value
        except OutputLimit:
            if attempt == 2:
                raise OutputLimit('模型多次达到单次输出上限，请缩小本次任务范围') from None
            budget = max_tokens if attempt else min(max(max_tokens * 2, 1024), 32768)
            reason = '单次输出达到上限，正在恢复生成'
            prompt = original + [{'role': 'user', 'content': '请重新给出一份完整答复。减少重复内容，简洁表达，保留原任务要求和输出结构。若要求 JSON，必须输出闭合的完整 JSON 对象。'}]
        except ModelHTTPError as exc:
            cap_rejected = exc.status in (400, 422) and re.search(r'max.tokens|输出.{0,6}(上限|长度)', str(exc), re.I)
            if attempt == 2 or not (cap_rejected or exc.status in (408, 429) or 500 <= exc.status < 600):
                raise
            if cap_rejected:
                budget = max_tokens if budget > max_tokens else max(16, budget // 2)
                prompt = original + [{'role': 'user', 'content': '请用紧凑格式完整回复，保留任务所需字段，控制篇幅。'}]
            else:
                delay = max(2 ** attempt, exc.retry_after)
            reason = '模型服务暂未完成，正在自动重试'
        except (IncompleteResponse, ValueError, OSError, http.client.HTTPException):
            if attempt == 2:
                raise
            delay = 2 ** attempt
            reason = '回复不完整或连接中断，正在自动重试'
            if validate:
                prompt = original + [{'role': 'user', 'content': '请直接重发完整、符合所需结构的 JSON 对象。每项尽量简短。'}]
        if time.monotonic() + delay >= deadline:
            raise TimeoutError('模型等待时间已达上限，请重试')
        if on_progress:
            on_progress('', 0)
        if on_retry:
            on_retry(reason)
        if delay:
            time.sleep(delay)


def _repair_json(raw):
    """Best-effort repair for common LLM JSON glitches without touching valid JSON:
    - pass 1: strip // line comments outside strings, escape raw newlines/tabs inside strings
    - pass 2: remove trailing commas before } or ] (including commas followed by stripped comments)
    """
    out, in_str, esc, i, n = [], False, False, 0, len(raw)
    while i < n:
        c = raw[i]
        if in_str:
            if esc:
                out.append(c); esc = False
            elif c == '\\':
                out.append(c); esc = True
            elif c == '"':
                out.append(c); in_str = False
            elif c == '\n':
                out.append('\\n')
            elif c == '\r':
                pass
            elif c == '\t':
                out.append('\\t')
            else:
                out.append(c)
        else:
            if c == '"':
                in_str = True; out.append(c)
            elif c == '/' and i + 1 < n and raw[i + 1] == '/':
                i += 2
                while i < n and raw[i] != '\n':
                    i += 1
                continue
            else:
                out.append(c)
        i += 1
    s = ''.join(out)
    out2, in_str, esc, i, n = [], False, False, 0, len(s)
    while i < n:
        c = s[i]
        if in_str:
            out2.append(c)
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True; out2.append(c)
        elif c == ',':
            j = i + 1
            while j < n and s[j] in ' \t\r\n':
                j += 1
            if j >= n or s[j] not in '}]':
                out2.append(c)
        else:
            out2.append(c)
        i += 1
    return ''.join(out2)


def _loads_lenient(raw):
    """严格解析失败时, 做保守修补再试: 去掉尾逗号、修复字符串内未转义换行和行注释。"""
    try:
        return json.loads(raw)
    except ValueError:
        pass
    fixed = _repair_json(raw)
    try:
        return json.loads(fixed)
    except ValueError:
        pass
    cleaned = re.sub(r'<think>[\s\S]*?</think>', '', fixed, flags=re.I).strip()
    return json.loads(cleaned)


def extract_json(text):
    """从模型回复里取出 JSON 对象。兼容各类大模型（含推理模型 <think>、代码块围栏、尾逗号、未转义换行）。"""
    t = (text or "").strip()
    if not t:
        raise ValueError("模型返回了空内容")
    t_clean = re.sub(r'<think>[\s\S]*?</think>', '', t, flags=re.I).strip() or t
    cands = [t_clean]
    m = re.match(r"^```[a-zA-Z0-9_-]*\s*(.*?)\s*```$", t_clean, re.S)
    if m:
        cands.append(m.group(1))
    for fm in re.finditer(r"```(?:json)?\s*\r?\n([\s\S]*?)\r?\n```", t_clean, re.I):
        cands.append(fm.group(1).strip())
    for c in cands:
        try:
            v = _loads_lenient(c)
            if isinstance(v, dict):
                return v
        except ValueError:
            pass
    if t_clean.startswith('{'):
        try:
            obj, _ = json.JSONDecoder().raw_decode(t_clean)
            return obj
        except ValueError:
            try:
                obj, _ = json.JSONDecoder().raw_decode(_repair_json(t_clean))
                if isinstance(obj, dict):
                    return obj
            except ValueError:
                pass
            raise ValueError('模型返回的 JSON 对象不完整或格式不正确') from None
    dec, best = json.JSONDecoder(), None
    for i, ch in enumerate(t_clean):
        if ch != "{":
            continue
        v = None
        try:
            v, _ = dec.raw_decode(t_clean[i:])
        except ValueError:
            # 尾逗号/未转义换行等小毛病: 从这个 '{' 起找配平的结尾再宽松解析
            depth, instr, esc_ = 0, False, False
            for j in range(i, len(t_clean)):
                c = t_clean[j]
                if instr:
                    if esc_:
                        esc_ = False
                    elif c == "\\":
                        esc_ = True
                    elif c == '"':
                        instr = False
                    continue
                if c == '"':
                    instr = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            v = _loads_lenient(t_clean[i:j + 1])
                        except ValueError:
                            v = None
                        break
        if isinstance(v, dict):
            if "tasks" in v or "sections" in v or "moves" in v or "items" in v:
                return v
            best = best or v
    if best is not None:
        return best
    if t_clean.count("{") > t_clean.count("}"):
        raise ValueError("模型输出被截断(大括号没有闭合), 可能是任务太多超出了输出长度上限")
    raise ValueError("模型未返回JSON")
