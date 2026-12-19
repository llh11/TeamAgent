"""Regex-first reversible privacy vault with optional localhost LLM probing."""

from __future__ import annotations

import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Any

MODULE = "privacy_vault_lib"
VERSION = "1.0.0"

_ENTITY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("EMAIL", re.compile(r"(?<![A-Za-z0-9_.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9_.-])")),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")),
    ("ID", re.compile(r"(?<!\d)(?:\d{17}[\dXx]|\d{15})(?!\d)")),
    ("IP", re.compile(r"(?<![\d.])(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?![\d.])")),
    ("ORG", re.compile(
        r"(?<![\w\u4e00-\u9fff])(?:[\w\u4e00-\u9fff·（）()\-]{2,48}"
        r"(?:大学|学院|医院|医科大学|研究所|实验室|实验中心|研究院|Lab(?:oratory)?|University|Hospital|Institute|Center))"
        r"(?![\w\u4e00-\u9fff])", re.I)),
    ("PERSON", re.compile(r"(?:(?:姓名|患者|联系人|负责人|作者|受试者|学生|医生|老师)\s*[:：]?\s*)([\u4e00-\u9fff]{2,4})")),
    ("PERSON", re.compile(r"(?<![\u4e00-\u9fff])([\u4e00-\u9fff]{2,4})(?=(?:先生|女士|教授|医生|同学))")),
)

_PLACEHOLDER = re.compile(r"<<[A-Z][A-Z0-9_]*_\d{3}>>")


def _envelope(data: dict[str, Any], started: float, warnings: list[str] | None = None,
              error: Any = None) -> dict[str, Any]:
    return {"ok": error is None, "module": MODULE, "version": VERSION,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
            "data": data, "warnings": warnings or [], "error": error}


def _entity_kind(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    name = re.sub(r"[^a-z]", "", value.casefold())
    aliases = {
        "person": "PERSON", "per": "PERSON", "name": "PERSON", "human": "PERSON",
        "organization": "ORG", "organisation": "ORG", "org": "ORG", "hospital": "ORG", "university": "ORG", "lab": "ORG",
        "phone": "PHONE", "phonenumber": "PHONE", "mobile": "PHONE", "telephone": "PHONE",
        "email": "EMAIL", "emailaddress": "EMAIL",
        "id": "ID", "idnumber": "ID", "nationalid": "ID", "identitynumber": "ID",
        "ip": "IP", "ipaddress": "IP",
        "custom": "CUSTOM", "sensitive": "CUSTOM", "other": "CUSTOM",
    }
    return aliases.get(name)


def _local_llm_entities(base_url: str | None, model: str | None, text: str) -> tuple[str, list[str], list[tuple[str, str]]]:
    if not base_url:
        return "regex_only", [], []
    warnings: list[str] = []
    try:
        parsed = urllib.parse.urlparse(base_url)
        if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            return "regex_only", ["local_llm_base_url must point to localhost"], []
        url = base_url.rstrip("/") + "/chat/completions"
        body = json.dumps({"model": model or "local-4b", "messages": [
            {"role": "system", "content": "Find sensitive entities in the user's text. Return only JSON in this exact shape: {\"entities\":[{\"type\":\"PERSON|ORG|PHONE|EMAIL|ID|IP|CUSTOM\",\"text\":\"exact substring from input\"}]}. Do not paraphrase. Include names even without a label when identifiable."},
            {"role": "user", "content": text},
        ], "temperature": 0}).encode("utf-8")
        request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=1.8) as response:
            if response.status < 200 or response.status >= 300:
                raise urllib.error.HTTPError(url, response.status, "local endpoint error", response.headers, None)
            response_body = json.loads(response.read().decode("utf-8"))
        content = response_body["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, Mapping))
        if not isinstance(content, str):
            raise ValueError("local model response content is not text")
        content = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", content.strip(), flags=re.I)
        parsed_content = json.loads(content)
        entities = parsed_content.get("entities", []) if isinstance(parsed_content, Mapping) else parsed_content
        if not isinstance(entities, list):
            raise ValueError("local model entities must be a list")
        accepted: list[tuple[str, str]] = []
        for item in entities:
            if not isinstance(item, Mapping):
                continue
            kind = _entity_kind(item.get("type", item.get("category", item.get("label"))))
            value = item.get("text", item.get("value", item.get("name")))
            if kind and isinstance(value, str) and value and value in text:
                accepted.append((kind, value))
        return "local_llm+regex", [], accepted
    except Exception as exc:
        warnings.append(f"local LLM unavailable, used regex_only: {type(exc).__name__}")
        return "regex_only", warnings, []


def _normal_key(kind: str, value: str) -> tuple[str, str]:
    if kind in {"EMAIL", "ORG", "CUSTOM"}:
        return kind, value.casefold()
    if kind == "PHONE":
        return kind, re.sub(r"\D", "", value)
    return kind, value


def _clean_org(value: str) -> str:
    value = re.sub(r"^(?:工作于|就读于|来自|任职于|位于|毕业于|在|加入|服务于|供职于|就职于)", "", value)
    value = re.split(r"(?:加入|服务于|供职于|就职于|工作于|就读于|任职于|来自|毕业于)", value)[-1]
    chinese = re.search(r"([\u4e00-\u9fff]{2,30}(?:大学|学院|医院|医科大学|研究所|实验室|实验中心|研究院))$", value)
    if chinese:
        return chinese.group(1)
    english = re.search(r"([A-Za-z][A-Za-z0-9& .'-]{1,48}(?:Lab(?:oratory)?|University|Hospital|Institute|Center))$", value, re.I)
    return english.group(1).strip() if english else value


class _VaultBuilder:
    def __init__(self, custom_terms: list[str] | None = None):
        self.token_map: dict[str, str] = {}
        self.occurrences: dict[str, list[str]] = {}
        self.key_to_token: dict[tuple[str, str], str] = {}
        self.counters: dict[str, int] = {}
        self.reserved_tokens: set[str] = set()
        self.sensitive_surfaces: set[str] = set()
        self.llm_entities: list[tuple[str, str]] = []
        custom = [term for term in (custom_terms or []) if isinstance(term, str) and term]
        custom.sort(key=len, reverse=True)
        self.custom_patterns = [(term, re.compile(re.escape(term), re.I if term.isascii() else 0)) for term in custom]

    def token(self, kind: str, original: str) -> str:
        key = _normal_key(kind, original)
        existing = self.key_to_token.get(key)
        if existing:
            self.occurrences.setdefault(existing, []).append(original)
            self.sensitive_surfaces.add(original)
            return existing
        token_kind = "PER" if kind == "PERSON" else kind
        self.counters[token_kind] = self.counters.get(token_kind, 0) + 1
        token = f"<<{token_kind}_{self.counters[token_kind]:03d}>>"
        while token in self.reserved_tokens:
            self.counters[token_kind] += 1
            token = f"<<{token_kind}_{self.counters[token_kind]:03d}>>"
        self.reserved_tokens.add(token)
        self.key_to_token[key] = token
        self.token_map[token] = original
        self.occurrences[token] = [original]
        self.sensitive_surfaces.add(original)
        return token

    def reserve_existing(self, value: Any) -> None:
        if isinstance(value, str):
            self.reserved_tokens.update(_PLACEHOLDER.findall(value))
        elif isinstance(value, Mapping):
            for key, item in value.items():
                self.reserve_existing(key)
                self.reserve_existing(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self.reserve_existing(item)

    def candidates(self, text: str) -> list[tuple[int, int, str, str]]:
        found: list[tuple[int, int, str, str]] = []
        for (kind, _), token in self.key_to_token.items():
            original = self.token_map.get(token, "")
            if original and kind == "PERSON":
                found.extend((match.start(), match.end(), kind, original)
                             for match in re.finditer(re.escape(original), text))
        for kind, pattern in _ENTITY_PATTERNS:
            for match in pattern.finditer(text):
                value = match.group(1) if kind == "PERSON" and match.lastindex else match.group(0)
                start = match.start(1) if kind == "PERSON" and match.lastindex else match.start()
                if kind == "ORG":
                    cleaned = _clean_org(value)
                    start += len(value) - len(cleaned)
                    value = cleaned
                found.append((start, start + len(value), kind, value))
        recognized_people = {value for _, _, kind, value in found if kind == "PERSON"}
        for kind, value in self.llm_entities:
            if value in text:
                found.extend((match.start(), match.end(), kind, value)
                             for match in re.finditer(re.escape(value), text))
                if kind == "PERSON":
                    recognized_people.add(value)
        for name in recognized_people:
            found.extend((match.start(), match.end(), "PERSON", name)
                         for match in re.finditer(re.escape(name), text))
        for term, pattern in self.custom_patterns:
            for match in pattern.finditer(text):
                found.append((match.start(), match.end(), "CUSTOM", match.group(0)))
        # Longest ranges win globally, then leftmost position breaks ties.
        found.sort(key=lambda item: (-(item[1] - item[0]), item[0], item[2]))
        accepted: list[tuple[int, int, str, str]] = []
        for candidate in found:
            if any(candidate[0] < prior[1] and prior[0] < candidate[1] for prior in accepted):
                continue
            accepted.append(candidate)
        return sorted(accepted, key=lambda item: item[0])

    def mask_text(self, text: str) -> str:
        if not isinstance(text, str) or not text:
            return text
        candidates = self.candidates(text)
        replacements = [(start, end, self.token(kind, value)) for start, end, kind, value in candidates]
        for start, end, token in reversed(replacements):
            text = text[:start] + token + text[end:]
        return text

    def mask_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.mask_text(value)
        if isinstance(value, Mapping):
            output = {}
            person_labels = {"姓名", "患者", "联系人", "负责人", "作者", "受试者", "学生", "医生", "老师"}
            for key, item in value.items():
                masked_key = self.mask_text(key) if isinstance(key, str) else key
                if isinstance(item, str) and str(key) in person_labels and re.fullmatch(r"[\u4e00-\u9fff]{2,4}", item):
                    output[masked_key] = self._mask_explicit("PERSON", item)
                else:
                    output[masked_key] = self.mask_value(item)
            return output
        if isinstance(value, list):
            return [self.mask_value(item) for item in value]
        if isinstance(value, tuple):
            return [self.mask_value(item) for item in value]
        return value

    def _mask_explicit(self, kind: str, value: str) -> str:
        return self.token(kind, value)


def _serialized_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return repr(value)


def sanitize_payload(text: str, tables: list[dict] | None = None,
                     custom_terms: list[str] | None = None,
                     local_llm_base_url: str | None = None,
                     local_llm_model: str | None = None) -> dict:
    """Mask sensitive entities in text and tables with a reversible shared vault."""
    started = time.perf_counter()
    warnings: list[str] = []
    if not isinstance(text, str):
        data = {"masked_text": "", "masked_tables": [], "tables": [], "vault": {"token_map": {}},
                "mode": "regex_only", "leak_audit": {"checked_entities": 0, "leaked_count": 0,
                "leaked_samples": [], "passed": False}}
        result = _envelope(data, started, ["text must be a string"])
        result.update({"masked_text": data["masked_text"], "masked_tables": data["masked_tables"],
                       "vault": data["vault"], "leak_audit": data["leak_audit"]})
        return result
    builder = _VaultBuilder(custom_terms)
    builder.reserve_existing(text)
    builder.reserve_existing(tables)
    mode, llm_warnings, llm_entities = _local_llm_entities(local_llm_base_url, local_llm_model, text)
    builder.llm_entities = llm_entities
    warnings.extend(llm_warnings)
    masked_text = builder.mask_text(text)
    masked_tables = builder.mask_value(tables if tables is not None else [])
    leaked: list[str] = []
    combined = masked_text + " " + _serialized_text(masked_tables)
    for original in builder.sensitive_surfaces:
        if original and original.casefold() in combined.casefold():
            leaked.append(original)
    leak_audit = {"checked_entities": len(builder.token_map), "leaked_count": len(leaked),
                  "leaked_samples": leaked[:10], "passed": not leaked}
    vault = {"token_map": dict(builder.token_map), "occurrences": dict(builder.occurrences),
             **dict(builder.token_map)}
    data = {"masked_text": masked_text, "text": masked_text, "masked_tables": masked_tables,
            "tables": masked_tables, "vault": vault, "mode": mode, "leak_audit": leak_audit,
            "entity_count": len(builder.token_map)}
    result = _envelope(data, started, warnings)
    result.update({"masked_text": masked_text, "masked_tables": masked_tables,
                   "vault": vault, "leak_audit": leak_audit})
    return result


def _vault_map(vault: Any) -> dict[str, str]:
    if not isinstance(vault, Mapping):
        return {}
    candidate = vault.get("token_map", vault.get("entries", vault))
    if not isinstance(candidate, Mapping):
        return {}
    return {str(key): str(value) for key, value in candidate.items() if _PLACEHOLDER.fullmatch(str(key))}


def _vault_occurrences(vault: Any) -> dict[str, list[str]]:
    if not isinstance(vault, Mapping):
        return {}
    candidate = vault.get("occurrences", {})
    if not isinstance(candidate, Mapping):
        return {}
    return {str(token): [str(value) for value in values]
            for token, values in candidate.items()
            if _PLACEHOLDER.fullmatch(str(token)) and isinstance(values, (list, tuple))}


def restore_payload(masked_text: str, vault: dict) -> dict:
    """Restore placeholders from a local token map without network access."""
    started = time.perf_counter()
    warnings: list[str] = []
    if not isinstance(masked_text, str):
        data = {"restored_text": "", "restored_count": 0, "unknown_placeholders": []}
        result = _envelope(data, started, ["masked_text must be a string"])
        result.update(data)
        return result
    token_map = _vault_map(vault)
    unknown = sorted(set(_PLACEHOLDER.findall(masked_text)) - set(token_map))
    occurrence_map = _vault_occurrences(vault)
    used: dict[str, int] = {}
    count = 0
    def restore_match(match: re.Match[str]) -> str:
        nonlocal count
        token = match.group(0)
        if token not in token_map:
            return token
        index = used.get(token, 0)
        values = occurrence_map.get(token, [])
        original = values[index] if index < len(values) else token_map[token]
        used[token] = index + 1
        count += 1
        return original
    restored = _PLACEHOLDER.sub(restore_match, masked_text)
    data = {"restored_text": restored, "restored_count": count, "unknown_placeholders": unknown}
    result = _envelope(data, started, warnings)
    result.update(data)
    return result


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _change_map(before: Any, after: Any) -> tuple[dict[str, dict[str, Any]], list[str], list[str]]:
    if not isinstance(before, Mapping) or not isinstance(after, Mapping):
        return {}, [], ["run parameters/metrics must be mappings"]
    changes: dict[str, dict[str, Any]] = {}
    changed: list[str] = []
    warnings: list[str] = []
    for key in sorted(set(before) | set(after), key=str):
        old = before.get(key)
        new = after.get(key)
        old_num, new_num = _finite_number(old), _finite_number(new)
        if old_num is None or new_num is None:
            if old != new:
                changes[str(key)] = {"before": old, "after": new, "delta": None, "pct_change": None}
                changed.append(str(key))
            continue
        delta = new_num - old_num
        pct_change = None if old_num == 0 else (delta / abs(old_num)) * 100
        changes[str(key)] = {"before": old, "after": new, "delta": delta, "pct_change": pct_change}
        if delta != 0:
            changed.append(str(key))
    return changes, changed, warnings


def compare_param_runs(run_a: dict, run_b: dict) -> dict:
    """Compare two isolated runs and require exactly one changed parameter."""
    started = time.perf_counter()
    warnings: list[str] = []
    a = run_a if isinstance(run_a, Mapping) else {}
    b = run_b if isinstance(run_b, Mapping) else {}
    if not isinstance(run_a, Mapping) or not isinstance(run_b, Mapping):
        warnings.append("run_a and run_b must be objects")
    params_a = a.get("parameters", a.get("params", {}))
    params_b = b.get("parameters", b.get("params", {}))
    metrics_a = a.get("metrics", a.get("indicators", {}))
    metrics_b = b.get("metrics", b.get("indicators", {}))
    parameter_changes, changed_parameters, p_warnings = _change_map(params_a, params_b)
    metric_changes, changed_metrics, m_warnings = _change_map(metrics_a, metrics_b)
    warnings.extend(p_warnings + m_warnings)
    isolation_valid = len(changed_parameters) == 1
    if len(changed_parameters) == 0:
        warnings.append("no parameter changed")
    elif len(changed_parameters) > 1:
        warnings.append("more than one parameter changed")
    data = {"parameter_changes": parameter_changes, "param_changes": parameter_changes,
            "metric_changes": metric_changes, "metrics": metric_changes,
            "changed_parameters": changed_parameters, "changed_metrics": changed_metrics,
            "isolation_valid": isolation_valid,
            "run_a": run_a if isinstance(run_a, Mapping) else {},
            "run_b": run_b if isinstance(run_b, Mapping) else {}}
    result = _envelope(data, started, warnings)
    result.update({"parameter_changes": parameter_changes, "metric_changes": metric_changes,
                   "changed_parameters": changed_parameters, "changed_metrics": changed_metrics,
                   "isolation_valid": isolation_valid})
    return result
