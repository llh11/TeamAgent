"""User-defined rates. All token prices are per 1,000,000 tokens; ledger is CNY."""
import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

KINDS = ("input", "output", "cache_read", "cache_write")

# Default DeepSeek official CNY rates per 1,000,000 tokens (users can override or add any other models).
DEEPSEEK_DEFAULT_PRICES = {
    "deepseek-chat": {
        "input": 2.0, "output": 8.0, "cache_read": 0.5, "cache_write": 2.0,
        "currency": "CNY", "cny_per_unit": 1.0, "timezone": "Asia/Shanghai",
        "enabled": True, "periods": [],
    },
    "deepseek-reasoner": {
        "input": 4.0, "output": 16.0, "cache_read": 1.0, "cache_write": 4.0,
        "currency": "CNY", "cny_per_unit": 1.0, "timezone": "Asia/Shanghai",
        "enabled": True, "periods": [],
    },
}


def default_prices():
    return {k: dict(v, periods=list(v["periods"])) for k, v in DEEPSEEK_DEFAULT_PRICES.items()}


def zone(name):
    # Minimal Windows Python installations may not ship the IANA database.
    if name in ("Asia/Shanghai", "Asia/Hong_Kong"):
        return timezone(timedelta(hours=8), name)
    if name in ("UTC", "Etc/UTC"):
        return timezone.utc
    return ZoneInfo(name)


def number(v):
    v = float(v)
    if not math.isfinite(v) or v < 0:
        raise ValueError("价格和用量必须是有限的非负数")
    return v


def normalize_prices(prices):
    if not isinstance(prices, dict):
        raise ValueError("单价表必须是模型名对应价格的对象")
    out = {}
    for model, raw in prices.items():
        if not str(model).strip():
            raise ValueError("模型名不能为空")
        legacy = isinstance(raw, list)
        if legacy:
            if len(raw) != 2:
                raise ValueError("旧单价必须包含输入、输出两项")
            raw = dict(input=raw[0], output=raw[1], enabled=False)
        if not isinstance(raw, dict):
            raise ValueError("模型单价格式不正确")
        rate = {k: None if raw.get(k) in (None, "") else number(raw[k]) for k in KINDS}
        rate.update(currency=str(raw.get("currency") or "CNY"),
                    cny_per_unit=number(raw.get("cny_per_unit", 1)),
                    timezone=str(raw.get("timezone") or "Asia/Shanghai"),
                    enabled=raw.get("enabled", True) is True, periods=[])
        if rate["currency"] not in ("CNY", "USD") or rate["cny_per_unit"] <= 0:
            raise ValueError("支持 CNY / USD，人民币换算汇率必须大于零")
        if rate["currency"] == "CNY":
            rate["cny_per_unit"] = 1.0
        zone(rate["timezone"])
        if rate["enabled"] and any(rate[k] is None for k in ("input", "output")):
            raise ValueError("启用价格前请填写输入和输出单价")
        if not isinstance(raw.get("periods", []), list):
            raise ValueError("分时规则必须是数组")
        for p in raw.get("periods", []):
            q = {"name": str(p.get("name") or "分时价格")[:80],
                 "start": str(p.get("start") or "00:00"), "end": str(p.get("end") or "00:00"),
                 "weekdays": p.get("weekdays", list(range(1, 8))),
                 "effective_from": p.get("effective_from") or "",
                 "effective_to": p.get("effective_to") or ""}
            for k in ("start", "end"):
                if not re.fullmatch(r"\d{2}:\d{2}", q[k]):
                    raise ValueError("分时规则时间应为 HH:MM")
                datetime.strptime(q[k], "%H:%M")
            if not isinstance(q["weekdays"], list) or not q["weekdays"] or any(type(x) is not int or x not in range(1, 8) for x in q["weekdays"]):
                raise ValueError("星期应为 1 到 7，至少选择一天")
            for k in ("effective_from", "effective_to"):
                if q[k]:
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", q[k]):
                        raise ValueError("生效日期应为 YYYY-MM-DD")
                    datetime.strptime(q[k], "%Y-%m-%d")
            if q["effective_from"] and q["effective_to"] and q["effective_from"] > q["effective_to"]:
                raise ValueError("价格生效开始日期不能晚于结束日期")
            q.update({k: number(p[k]) for k in KINDS if p.get(k) not in (None, "")})
            rate["periods"].append(q)
        out[str(model).strip()] = rate
    return out


def resolve_rate(model, prices, ts):
    rates = normalize_prices(prices)
    key = model if model in rates else next(iter(sorted(
        (k for k in rates if k != "*" and model.startswith(k)), key=len, reverse=True)), "*")
    base = rates.get(key)
    # Default fallback to DeepSeek built-in CNY pricing when calling DeepSeek models without custom override
    if base is None and model:
        ds_key = model if model in DEEPSEEK_DEFAULT_PRICES else next(
            (k for k in DEEPSEEK_DEFAULT_PRICES if model.startswith(k)), None)
        if ds_key:
            key = ds_key
            base = DEEPSEEK_DEFAULT_PRICES[ds_key]
    if base is None:
        return {"enabled": False, "model_key": model, "period": "未设置价格", "unit": 1000000,
                **{k: None for k in KINDS}, "currency": "CNY", "cny_per_unit": 1}
    rate = {k: v for k, v in base.items() if k != "periods"}
    rate.update(model_key=key, period="基础价格", unit=1000000)
    local = datetime.fromtimestamp(ts, zone(base["timezone"]))
    minute = local.hour * 60 + local.minute
    for p in base["periods"]:  # later rules override earlier ones, explicitly shown in UI
        start, end = [int(x[:2]) * 60 + int(x[3:]) for x in (p["start"], p["end"])]
        if start == end:
            matches, day = True, local.date()
        elif start < end:
            matches, day = start <= minute < end, local.date()
        else:
            matches = minute >= start or minute < end
            day = local.date() - timedelta(days=1 if minute < end else 0)
        if not matches or day.isoweekday() not in p["weekdays"]:
            continue
        if (p["effective_from"] and day.isoformat() < p["effective_from"]) or (p["effective_to"] and day.isoformat() > p["effective_to"]):
            continue
        rate.update({k: p.get(k, base[k]) for k in KINDS})
        rate["period"] = p["name"]
    return rate


def normalize_usage(usage):
    """OpenAI prompt includes cached tokens; Anthropic input excludes cache tokens."""
    if not isinstance(usage, dict) or not usage:
        return None
    if "prompt_tokens" in usage:
        if "completion_tokens" not in usage:
            return None
        total = int(number(usage["prompt_tokens"]))
        details = usage.get("prompt_tokens_details") or {}
        read = int(number(usage.get("prompt_cache_hit_tokens", details.get("cached_tokens", 0)) or 0))
        write = int(number(usage.get("cache_creation_input_tokens", details.get("cache_write_tokens", 0)) or 0))
        ordinary = total - read - write
        output = int(number(usage["completion_tokens"]))
    elif "input_tokens" in usage and "output_tokens" in usage:
        details = usage.get("input_tokens_details") or {}
        read = int(number(usage.get("cache_read_input_tokens", details.get("cached_tokens", 0)) or 0))
        write = int(number(usage.get("cache_creation_input_tokens", 0) or 0))
        ordinary = int(number(usage["input_tokens"]))
        if "cache_read_input_tokens" not in usage and "cache_creation_input_tokens" not in usage:
            ordinary -= read  # Responses API input includes cached_tokens
        total = ordinary + read + write
        output = int(number(usage["output_tokens"]))
    else:
        return None
    if ordinary < 0:
        raise ValueError("缓存 token 数不能大于总输入 token 数")
    out = dict(input=ordinary, output=output, cache_read=read, cache_write=write, total_input=total)
    if usage.get("estimated"):
        out["estimated"] = True
    return out


def calculate(tokens, rate):
    if tokens is None:
        return {"status": "missing_usage", "cost": 0.0, "breakdown": {}}
    if tokens.get("estimated"):
        return {"status": "estimated", "cost": 0.0, "breakdown": {}}
    if not rate.get("enabled") or any(tokens[k] and rate.get(k) is None for k in KINDS):
        return {"status": "unpriced", "cost": 0.0, "breakdown": {}}
    fx = Decimal(str(rate["cny_per_unit"]))
    breakdown = {k: float(Decimal(tokens[k]) * Decimal(str(rate.get(k) or 0)) * fx / 1000000) for k in KINDS}
    cost = sum(Decimal(str(v)) for v in breakdown.values())
    return {"status": "actual", "cost": float(cost), "breakdown": breakdown}
