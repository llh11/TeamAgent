"""cite_verify_lib 核心实现：零幻觉文献引用交叉核验。"""
from __future__ import annotations

import difflib
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

MODULE_NAME = "cite_verify_lib"
VERSION = "1.0.0"
TIMEOUT = 5.0
MAX_WORKERS = 5
TITLE_SIM_THRESHOLD = 0.85
YEAR_DIFF_MAX = 1
AUTHOR_MATCH_THRESHOLD = 0.5
USER_AGENT = f"{MODULE_NAME}/{VERSION}"

VERIFIED = "VERIFIED"
MISMATCH = "MISMATCH"
UNVERIFIED = "UNVERIFIED"


class _FetchTimeout(Exception):
    """单个网络请求超时。"""


class _FetchError(Exception):
    """单个网络请求出现其他错误。"""

def _normalize_title(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _title_similarity(a: str, b: str) -> float:
    na, nb = _normalize_title(a), _normalize_title(b)
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _normalize_author(name: str) -> str:
    name = (name or "").strip().lower()
    name = re.sub(r"[^a-z\u4e00-\u9fff ]+", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def _normalize_venue(venue: str) -> str:
    venue = (venue or "").strip().lower()
    return re.sub(r"\s+", " ", venue).strip()


def _get_field(citation: dict, *names: str, default: Any = None) -> Any:
    for name in names:
        if name in citation and citation[name] not in (None, ""):
            return citation[name]
    return default


def _get_cite_key(citation: dict, index: int) -> str:
    key = _get_field(citation, "cite_key", "key")
    if key:
        return str(key)
    return f"cite_{index}"


def _citation_author_names(citation: dict) -> list[str]:
    authors = _get_field(citation, "authors", "author")
    if authors is None:
        return []
    if isinstance(authors, str):
        return [authors]
    return [str(a) for a in authors]


def _crossref_author_names(authors: list) -> list[str]:
    names: list[str] = []
    for a in authors:
        if isinstance(a, dict):
            given = (a.get("given") or "").strip()
            family = (a.get("family") or "").strip()
            if given or family:
                names.append((given + " " + family).strip())
        elif isinstance(a, str):
            names.append(a.strip())
    return [n for n in names if n]


def _crossref_year(msg: dict) -> int | None:
    for key in ("published-print", "published-online", "issued", "created"):
        parts = (msg.get(key) or {}).get("date-parts")
        if parts and parts[0]:
            return int(parts[0][0])
    return None


def _parse_crossref_record(msg: dict) -> dict:
    titles = msg.get("title") or []
    venues = msg.get("container-title") or []
    return {
        "title": titles[0] if titles else None,
        "authors": _crossref_author_names(msg.get("author") or []),
        "year": _crossref_year(msg),
        "venue": venues[0] if venues else None,
        "doi": msg.get("DOI"),
        "url": msg.get("URL"),
    }


def _parse_openalex_record(item: dict) -> dict:
    authors: list[str] = []
    for a in item.get("authorships") or []:
        name = (a.get("author") or {}).get("display_name")
        if name:
            authors.append(name)
    doi = item.get("doi")
    if doi and doi.startswith("https://doi.org/"):
        doi = doi[len("https://doi.org/"):]
    venue = ((item.get("primary_location") or {}).get("source") or {}).get("display_name")
    return {
        "title": item.get("display_name"),
        "authors": authors,
        "year": item.get("publication_year"),
        "venue": venue,
        "doi": doi,
        "url": item.get("id"),
    }


_ARXIV_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _parse_arxiv_xml(xml_text: str) -> dict | None:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    entries = root.findall("atom:entry", _ARXIV_NS)
    if not entries:
        return None
    entry = entries[0]

    def _text(tag: str) -> str | None:
        el = entry.find("atom:" + tag, _ARXIV_NS)
        if el is not None and el.text:
            return el.text.strip()
        return None

    authors = []
    for a in entry.findall("atom:author", _ARXIV_NS):
        name_el = a.find("atom:name", _ARXIV_NS)
        if name_el is not None and name_el.text:
            authors.append(name_el.text.strip())

    published = _text("published") or ""
    year = int(published[:4]) if published[:4].isdigit() else None
    title = _text("title")
    if title:
        title = re.sub(r"\s+", " ", title).strip()
    ident = _text("id") or ""
    return {"title": title, "authors": authors, "year": year, "venue": "arXiv", "doi": None, "url": ident}


class _Cache:
    """JSON 文件缓存；cache_path 为 None 时仅使用内存缓存。"""

    def __init__(self, path: str | None):
        self._path = Path(path) if path else None
        self._store: dict[str, dict] = {}
        if self._path and self._path.exists():
            try:
                self._store = json.loads(self._path.read_text("utf-8"))
            except Exception:
                self._store = {}

    def get(self, key: str) -> dict | None:
        return self._store.get(key)

    def set(self, key: str, value: dict) -> None:
        self._store[key] = value

    def flush(self) -> None:
        if not self._path:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._store, ensure_ascii=False, indent=2), "utf-8")


def _http_get_text(url: str, timeout: float = TIMEOUT) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _fetch_json_or_none(url: str, timeout: float = TIMEOUT) -> Any:
    try:
        return json.loads(_http_get_text(url, timeout))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise _FetchError(f"HTTP {e.code}") from e
    except socket.timeout as e:
        raise _FetchTimeout(str(e)) from e
    except urllib.error.URLError as e:
        raise _FetchError(str(e)) from e


def _fetch_text_or_none(url: str, timeout: float = TIMEOUT) -> str | None:
    try:
        return _http_get_text(url, timeout)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise _FetchError(f"HTTP {e.code}") from e
    except socket.timeout as e:
        raise _FetchTimeout(str(e)) from e
    except urllib.error.URLError as e:
        raise _FetchError(str(e)) from e


def _cached_fetch(
    cache: _Cache, key: str, fetch_fn: Callable[[], tuple[bool, Any]], offline: bool
) -> tuple[bool, Any]:
    entry = cache.get(key)
    if entry is not None:
        return entry.get("found", False), entry.get("data")
    if offline:
        return False, None
    found, data = fetch_fn()
    cache.set(key, {"found": found, "data": data})
    return found, data


def _fetch_crossref_doi(doi: str) -> Callable[[], tuple[bool, Any]]:
    def fn() -> tuple[bool, Any]:
        resp = _fetch_json_or_none(f"https://api.crossref.org/works/{quote(doi, safe='/')}")
        message = (resp or {}).get("message")
        if not message:
            return False, None
        return True, _parse_crossref_record(message)
    return fn


def _fetch_arxiv(aid: str) -> Callable[[], tuple[bool, Any]]:
    def fn() -> tuple[bool, Any]:
        text = _fetch_text_or_none(f"https://export.arxiv.org/api/query?id_list={quote(aid)}")
        if not text:
            return False, None
        rec = _parse_arxiv_xml(text)
        return (rec is not None), rec
    return fn


def _fetch_openalex_title(title: str) -> Callable[[], tuple[bool, Any]]:
    def fn() -> tuple[bool, Any]:
        data = _fetch_json_or_none(f"https://api.openalex.org/works?search={quote(title)}&per-page=5")
        if not data:
            return False, []
        cands = []
        for item in data.get("results") or []:
            rec = _parse_openalex_record(item)
            rec["_source"] = "openalex"
            cands.append(rec)
        return len(cands) > 0, cands
    return fn


def _fetch_crossref_title(title: str) -> Callable[[], tuple[bool, Any]]:
    def fn() -> tuple[bool, Any]:
        data = _fetch_json_or_none(f"https://api.crossref.org/works?query.title={quote(title)}&rows=5")
        if not data:
            return False, []
        items = (data.get("message") or {}).get("items") or []
        cands = []
        for item in items:
            rec = _parse_crossref_record(item)
            rec["_source"] = "crossref"
            cands.append(rec)
        return len(cands) > 0, cands
    return fn


def _fetch_title_candidates(title: str) -> Callable[[], tuple[bool, Any]]:
    def fn() -> tuple[bool, Any]:
        oa_found, oa_cands = _fetch_openalex_title(title)()
        cr_found, cr_cands = _fetch_crossref_title(title)()
        cands = list(oa_cands) + list(cr_cands)
        return len(cands) > 0, cands
    return fn


def _result(status: str, source: str, confidence: float, canonical: Any, discrepancies: list[str]) -> dict:
    return {
        "status": status,
        "source": source,
        "confidence": confidence,
        "canonical": canonical,
        "discrepancies": discrepancies,
    }


def _verified(canonical: dict, source: str, confidence: float = 0.98) -> dict:
    return _result(VERIFIED, source, confidence, canonical, [])


def _unverified(reason: str, canonical: Any = None) -> dict:
    return _result(UNVERIFIED, "", 0.0, canonical, [reason])


def _anchor_whitelist_values(local_anchors: Any) -> set[str]:
    values: set[str] = set()
    if not local_anchors:
        return values
    for entry in local_anchors:
        if isinstance(entry, str):
            values.add(entry)
        elif isinstance(entry, dict):
            for v in entry.values():
                if isinstance(v, str):
                    values.add(v)
    return values


def _anchor_valid(citation: dict, whitelist: set[str]) -> bool:
    anchor = _get_field(citation, "local_anchor", "anchor")
    if anchor is None or anchor == "":
        return False
    return str(anchor) in whitelist


def _check_conflicts(citation: dict, canonical: dict) -> list[str]:
    discs: list[str] = []
    cite_authors = [_normalize_author(a) for a in _citation_author_names(citation)]
    rec_authors = [_normalize_author(a) for a in (canonical.get("authors") or [])]
    if cite_authors and rec_authors:
        inter = set(cite_authors) & set(rec_authors)
        union = set(cite_authors) | set(rec_authors)
        if len(inter) / len(union) < AUTHOR_MATCH_THRESHOLD:
            discs.append("author_mismatch")
    cite_venue = _normalize_venue(_get_field(citation, "venue", "journal", "container-title"))
    rec_venue = _normalize_venue(canonical.get("venue"))
    if cite_venue and rec_venue and cite_venue != rec_venue:
        discs.append("venue_mismatch")
    return discs


def _verify_doi(doi: str, citation: dict, cache: _Cache, offline: bool) -> dict:
    try:
        found, canonical = _cached_fetch(cache, "doi:" + doi, _fetch_crossref_doi(doi), offline)
    except _FetchTimeout:
        return _unverified("timeout")
    except _FetchError:
        return _unverified("network_error")
    if not found:
        return _unverified("doi_not_found")
    return _verified(canonical, "crossref")


def _verify_arxiv(aid: str, citation: dict, cache: _Cache, offline: bool) -> dict:
    try:
        found, canonical = _cached_fetch(cache, "arxiv:" + aid, _fetch_arxiv(aid), offline)
    except _FetchTimeout:
        return _unverified("timeout")
    except _FetchError:
        return _unverified("network_error")
    if not found:
        return _unverified("arxiv_not_found")
    return _verified(canonical, "arxiv")


def _verify_title(citation: dict, cache: _Cache, offline: bool) -> dict:
    title = _get_field(citation, "title")
    if not title:
        return _unverified("missing_title")
    try:
        found, candidates = _cached_fetch(cache, "title:" + _normalize_title(title), _fetch_title_candidates(title), offline)
    except _FetchTimeout:
        return _unverified("timeout")
    except _FetchError:
        return _unverified("network_error")
    if not found:
        return _unverified("no_title_match")

    cite_year = _get_field(citation, "year")
    best = None
    best_sim = 0.0
    for cand in candidates:
        sim = _title_similarity(title, cand.get("title"))
        if sim < TITLE_SIM_THRESHOLD:
            continue
        cand_year = cand.get("year")
        if cite_year is not None and cand_year is not None:
            if abs(int(cite_year) - int(cand_year)) > YEAR_DIFF_MAX:
                continue
        if sim > best_sim:
            best_sim = sim
            best = cand

    if best is None:
        return _unverified("no_title_match")

    discs = _check_conflicts(citation, best)
    canonical = {k: v for k, v in best.items() if k != "_source"}
    if discs:
        return _result(MISMATCH, best.get("_source", ""), 0.5, canonical, discs)
    confidence = round(min(0.99, 0.7 + 0.3 * best_sim), 2)
    return _verified(canonical, best.get("_source", ""), confidence)


def _verify_item(citation: dict, index: int, cache: _Cache, offline: bool, whitelist: set[str]) -> dict:
    key = _get_cite_key(citation, index)
    doi = _get_field(citation, "doi")
    arxiv = _get_field(citation, "arxiv_id", "arxiv", "arxivId")
    title = _get_field(citation, "title")

    if doi:
        res = _verify_doi(str(doi), citation, cache, offline)
    elif arxiv:
        res = _verify_arxiv(str(arxiv), citation, cache, offline)
    elif title:
        res = _verify_title(citation, cache, offline)
    else:
        res = _unverified("missing_identifier")

    res["anchor_valid"] = _anchor_valid(citation, whitelist)
    return {"cite_key": key, **res}


def _bibtex_escape(text: str) -> str:
    s = str(text)
    s = s.replace("\\", "\\\\")
    s = s.replace("{", "\\{").replace("}", "\\}")
    s = s.replace("%", "\\%").replace("#", "\\#")
    s = s.replace("$", "\\$").replace("&", "\\&")
    s = s.replace("_", "\\_").replace("~", "\\~")
    return s


def _build_bibtex(items: list[dict]) -> str:
    blocks: list[str] = []
    for it in items:
        c = it["canonical"] or {}
        fields: list[tuple[str, str]] = []
        if c.get("title"):
            fields.append(("title", str(c["title"])))
        if c.get("authors"):
            fields.append(("author", " and ".join(str(a) for a in c["authors"])))
        if c.get("year"):
            fields.append(("year", str(c["year"])))
        if c.get("venue"):
            fields.append(("journal", str(c["venue"])))
        if c.get("doi"):
            fields.append(("doi", str(c["doi"])))
        if c.get("url"):
            fields.append(("url", str(c["url"])))
        field_lines = [f"  {k} = {{{_bibtex_escape(v)}}}," for k, v in fields]
        body = "\n".join(["@article{" + it["cite_key"] + ",", *field_lines, "}"])
        blocks.append(body)
    return "\n".join(blocks) + ("\n" if blocks else "")


def verify_citations(
    citations: list[dict],
    local_anchors: list[dict] | None = None,
    offline_mode: bool = False,
    cache_path: str | None = None,
) -> dict:
    """对一组文献引用执行零幻觉交叉核验，返回严格 JSON 结构。"""
    start = time.perf_counter()
    warnings: list[str] = []
    cache = _Cache(cache_path)
    whitelist = _anchor_whitelist_values(local_anchors)

    results: list[dict | None] = [None] * len(citations)
    lock = threading.Lock()

    def worker(i: int) -> None:
        try:
            results[i] = _verify_item(citations[i], i, cache, offline_mode, whitelist)
        except Exception as exc:
            item = _result(UNVERIFIED, "", 0.0, None, ["internal_error: " + str(exc)])
            item["anchor_valid"] = _anchor_valid(citations[i], whitelist)
            results[i] = {"cite_key": _get_cite_key(citations[i], i), **item}
            with lock:
                warnings.append(f"item {i}: {exc}")

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        list(executor.map(worker, range(len(citations))))

    items = [r for r in results if r is not None]
    verified = [r for r in items if r["status"] == VERIFIED]
    total = len(items)
    summary = {
        "total": total,
        "verified_count": len(verified),
        "mismatch_count": sum(1 for r in items if r["status"] == MISMATCH),
        "unverified_count": sum(1 for r in items if r["status"] == UNVERIFIED),
        "zero_hallucination_rate": round(len(verified) / total, 4) if total else 1.0,
    }

    cache.flush()
    return {
        "ok": True,
        "module": MODULE_NAME,
        "version": VERSION,
        "elapsed_ms": int((time.perf_counter() - start) * 1000),
        "data": {
            "summary": summary,
            "items": items,
            "bibtex": _build_bibtex(verified),
        },
        "warnings": warnings,
        "error": None,
    }

