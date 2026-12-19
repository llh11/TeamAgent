"""doc_anchor_lib 核心实现：多文献解析与段落锚点库。"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

MODULE_NAME = "doc_anchor_lib"
VERSION = "1.0.0"
DEFAULT_MAX_TOKENS = 800000
SUPPORTED_EXTS = {".pdf", ".md", ".txt", ".docx"}

SECTION_KEYWORDS = (
    "abstract",
    "method",
    "methods",
    "methodology",
    "results",
    "conclusion",
    "conclusions",
)
NUMERIC_TABLE_MIN_DIGIT_RATIO = 0.3
MAX_CHUNK_CHARS = 1500

REF_PATTERNS = [
    re.compile(r"(?i)\bdoi\s*[:=]\s*([^\s,;]+)"),
    re.compile(r"(?i)\barxiv\s*[:=]\s*([0-9]{4}\.[0-9]{4,5}(?:v[0-9]+)?)"),
    re.compile(r"@\w+\s*\{.*?\}", re.S),
    re.compile(r"(?m)^\s*\[\d{1,3}\]\s*.+$"),
]


def _import_fitz():
    try:
        import fitz
        return fitz
    except Exception:
        return None


def _import_pdfplumber():
    try:
        import pdfplumber
        return pdfplumber
    except Exception:
        return None


def _import_pypdf():
    try:
        from pypdf import PdfReader
        return PdfReader
    except Exception:
        return None


def _read_docx(path: Path) -> str:
    """Pure fallback DOCX extractor: python-docx if present, else zip/XML."""
    try:
        import docx  # type: ignore
        doc = docx.Document(str(path))
        blocks: list[str] = []
        for para in doc.paragraphs:
            txt = (para.text or "").strip()
            if txt:
                blocks.append(txt)
        for tbl in doc.tables:
            rows = []
            for row in tbl.rows:
                rows.append(" | ".join((c.text or "").strip() for c in row.cells))
            if rows:
                blocks.append("\n".join(rows))
        if blocks:
            return "\n\n".join(blocks)
    except Exception:
        pass
    import zipfile
    from xml.etree import ElementTree as ET
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml")
        root = ET.fromstring(xml)
        paras = []
        for pnode in root.findall(".//w:p", ns):
            text = "".join(t.text or "" for t in pnode.findall(".//w:t", ns)).strip()
            if text:
                paras.append(text)
        return "\n\n".join(paras)
    except Exception:
        return ""


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    words = len(re.findall(r"[A-Za-z0-9_]+", text))
    return cjk + (words + 3) // 4


def _doc_id(path: Path) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]", "_", path.stem)

def _discover_files(input_dir: str) -> list[Path]:
    root = Path(input_dir)
    files: list[Path] = []
    if not root.exists():
        return files
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            files.append(p)
    return files


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _split_paragraphs(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"\n\s*\n+", text or "") if p.strip()]
    chunks: list[str] = []
    buf = ""
    for part in parts:
        if not buf:
            buf = part
        elif len(buf) + len(part) + 2 <= MAX_CHUNK_CHARS:
            buf += "\n\n" + part
        else:
            chunks.append(buf)
            buf = part
    if buf:
        chunks.append(buf)
    return chunks


def _priority(text: str, is_numeric_table: bool = False) -> str:
    low = (text or "").lower()
    if any(re.search(r"\b" + kw + r"\b", low) for kw in SECTION_KEYWORDS):
        return "high"
    if is_numeric_table:
        return "high"
    return "low"


def _is_numeric_table(text: str) -> bool:
    if not text:
        return False
    digits = len(re.findall(r"\d", text))
    total = len(text)
    return total > 0 and (digits / total) >= NUMERIC_TABLE_MIN_DIGIT_RATIO


def _format_table(rows: list) -> str:
    lines = []
    for row in rows:
        cells = [str(c) if c is not None else "" for c in row]
        lines.append(" | ".join(cells))
    return "\n".join(lines)


def _extract_refs(text: str, doc_id: str, anchor: str) -> list[dict]:
    refs: list[dict] = []
    for pat in REF_PATTERNS:
        for m in pat.finditer(text or ""):
            refs.append({"doc_id": doc_id, "anchor": anchor, "ref": m.group(0).strip()})
    seen: set[tuple] = set()
    out: list[dict] = []
    for r in refs:
        key = (r["doc_id"], r["anchor"], r["ref"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out

def _extract_pdf(path: Path):
    """返回 (pages_text, tables_by_page, status, warning)。绝不抛异常。"""
    fitz = _import_fitz()
    if fitz is not None:
        return _extract_pdf_fitz(fitz, path)
    pdfplumber = _import_pdfplumber()
    if pdfplumber is not None:
        return _extract_pdf_pdfplumber(pdfplumber, path)
    pdf_reader = _import_pypdf()
    if pdf_reader is not None:
        return _extract_pdf_pypdf(pdf_reader, path)
    return [], [], "partial_or_scanned", "PDF backend (pymupdf/pdfplumber/pypdf) not installed"


def _extract_pdf_pypdf(pdf_reader, path: Path):
    try:
        reader = pdf_reader(str(path))
        pages_text: list[str] = []
        tables_by_page: list[list[str]] = []
        text_len = 0
        for page in reader.pages:
            text = page.extract_text() or ""
            pages_text.append(text)
            text_len += len(text.strip())
            tables_by_page.append([])
    except Exception as exc:
        return [], [], "partial_or_scanned", f"damaged PDF: {exc}"
    status = "ok" if text_len > 20 else "partial_or_scanned"
    warning = None if status == "ok" else "PDF has little or no extractable text (scanned PDF needs OCR)"
    return pages_text, tables_by_page, status, warning


def _extract_pdf_fitz(fitz, path: Path):
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        return [], [], "partial_or_scanned", f"damaged PDF: {exc}"
    pages_text: list[str] = []
    tables_by_page: list[list[str]] = []
    text_len = 0
    image_count = 0
    try:
        for page in doc:
            text = page.get_text("text") or ""
            pages_text.append(text)
            text_len += len(text.strip())
            image_count += len(page.get_images() or [])
            tables: list[str] = []
            try:
                finder = page.find_tables()
                for tbl in finder.tables:
                    rows = tbl.extract()
                    if rows:
                        tables.append(_format_table(rows))
            except Exception:
                pass
            tables_by_page.append(tables)
    except Exception as exc:
        return [], [], "partial_or_scanned", f"PDF extraction failed: {exc}"
    finally:
        try:
            doc.close()
        except Exception:
            pass
    status = "ok" if text_len > 20 else "partial_or_scanned"
    warning = None
    if status == "partial_or_scanned":
        warning = "scanned image PDF (no extractable text)" if (text_len == 0 and image_count > 0) else "PDF has little or no extractable text"
    return pages_text, tables_by_page, status, warning


def _extract_pdf_pdfplumber(pdfplumber, path: Path):
    try:
        with pdfplumber.open(str(path)) as pdf:
            pages_text: list[str] = []
            tables_by_page: list[list[str]] = []
            text_len = 0
            image_count = 0
            for page in pdf.pages:
                text = page.extract_text() or ""
                pages_text.append(text)
                text_len += len(text.strip())
                image_count += len(page.images or [])
                tables: list[str] = []
                try:
                    for tbl in page.extract_tables() or []:
                        if tbl:
                            tables.append(_format_table(tbl))
                except Exception:
                    pass
                tables_by_page.append(tables)
    except Exception as exc:
        return [], [], "partial_or_scanned", f"damaged PDF: {exc}"
    status = "ok" if text_len > 20 else "partial_or_scanned"
    warning = None
    if status == "partial_or_scanned":
        warning = "scanned image PDF (no extractable text)" if (text_len == 0 and image_count > 0) else "PDF has little or no extractable text"
    return pages_text, tables_by_page, status, warning

def _make_chunk(doc_id: str, page: int, seq: int, text: str, is_table: bool = False, tables: list[str] | None = None) -> dict:
    numeric = is_table and _is_numeric_table(text)
    return {
        "anchor": f"{doc_id}_p{page}_c{seq:02d}",
        "doc_id": doc_id,
        "page": page,
        "seq": seq,
        "text": text,
        "tokens_est": _estimate_tokens(text),
        "is_table": is_table,
        "is_numeric_table": numeric,
        "tables": tables or [],
        "priority": _priority(text, numeric),
    }


def _parse_document(path: Path, input_dir: str):
    fmt = path.suffix.lower().lstrip(".")
    doc = {
        "doc_id": _doc_id(path),
        "file": str(path.relative_to(input_dir)),
        "format": fmt,
        "parse_status": "ok",
        "pages": 0,
        "chunks": 0,
        "tokens_est": 0,
        "tables": 0,
        "warnings": [],
    }
    chunks: list[dict] = []
    seq = 0

    if fmt == "pdf":
        pages_text, tables_by_page, status, warning = _extract_pdf(path)
        doc["parse_status"] = status
        if warning:
            doc["warnings"].append(warning)
        doc["pages"] = len(pages_text)
        doc["tables"] = sum(len(t) for t in tables_by_page)
        for idx, text in enumerate(pages_text, start=1):
            for piece in _split_paragraphs(text):
                seq += 1
                chunks.append(_make_chunk(doc["doc_id"], idx, seq, piece))
            tables = tables_by_page[idx - 1] if idx - 1 < len(tables_by_page) else []
            for tbl in tables:
                seq += 1
                chunks.append(_make_chunk(doc["doc_id"], idx, seq, tbl, is_table=True, tables=[tbl]))
    elif fmt in ("md", "txt"):
        try:
            text = _read_text(path)
        except Exception as exc:
            doc["parse_status"] = "partial_or_scanned"
            doc["warnings"].append(f"failed to read text: {exc}")
            text = ""
        doc["pages"] = 1
        for piece in _split_paragraphs(text):
            seq += 1
            chunks.append(_make_chunk(doc["doc_id"], 1, seq, piece))
    elif fmt == "docx":
        try:
            text = _read_docx(path)
        except Exception as exc:
            doc["parse_status"] = "partial_or_scanned"
            doc["warnings"].append(f"failed to read docx: {exc}")
            text = ""
        doc["pages"] = 1
        if not text.strip():
            doc["parse_status"] = "partial_or_scanned"
            doc["warnings"].append("docx has no extractable text")
        for piece in _split_paragraphs(text):
            seq += 1
            chunks.append(_make_chunk(doc["doc_id"], 1, seq, piece))
    else:
        doc["parse_status"] = "unsupported"
        doc["warnings"].append(f"unsupported format: {fmt}")

    doc["chunks"] = len(chunks)
    doc["tokens_est"] = sum(c["tokens_est"] for c in chunks)
    return doc, chunks


def _apply_budget(chunks: list[dict], max_tokens: int):
    total = sum(c["tokens_est"] for c in chunks)
    if total <= max_tokens:
        return chunks, total, True, None

    high = [c for c in chunks if c.get("priority") == "high"]
    low = [c for c in chunks if c.get("priority") != "high"]
    high_tokens = sum(c["tokens_est"] for c in high)

    if high_tokens >= max_tokens:
        kept = list(high)
        dropped = list(low)
    else:
        kept = list(high)
        remaining = max_tokens - high_tokens
        dropped: list[dict] = []
        for c in low:
            if c["tokens_est"] <= remaining:
                kept.append(c)
                remaining -= c["tokens_est"]
            else:
                dropped.append(c)

    kept_tokens = sum(c["tokens_est"] for c in kept)
    plan = {
        "strategy": "priority-section-and-numeric-table",
        "max_tokens": max_tokens,
        "total_tokens_est": total,
        "kept_tokens_est": kept_tokens,
        "dropped_tokens_est": total - kept_tokens,
        "kept": [c["anchor"] for c in kept],
        "dropped": [c["anchor"] for c in dropped],
    }
    return kept, total, False, plan


def parse_corpus(input_dir: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> dict:
    """解析目录下 .pdf/.md/.txt，输出带段落锚点的统一信封。"""
    start = time.perf_counter()
    warnings: list[str] = []
    try:
        files = _discover_files(input_dir)
        if not files:
            warnings.append(f"no supported files (.pdf/.md/.txt) found in {input_dir}")

        docs: list[dict] = []
        all_chunks: list[dict] = []
        extracted_refs: list[dict] = []
        for path in files:
            doc, chunks = _parse_document(path, input_dir)
            docs.append(doc)
            all_chunks.extend(chunks)
            for chunk in chunks:
                extracted_refs.extend(_extract_refs(chunk["text"], chunk["doc_id"], chunk["anchor"]))

        kept_chunks, total_tokens, within_budget, budget_plan = _apply_budget(all_chunks, max_tokens)
        data = {
            "doc_count": len(docs),
            "total_tokens_est": total_tokens,
            "within_budget": within_budget,
            "docs": docs,
            "chunks": kept_chunks,
            "extracted_refs": extracted_refs,
            "budget_plan": budget_plan,
        }
        return {
            "ok": True,
            "module": MODULE_NAME,
            "version": VERSION,
            "elapsed_ms": int((time.perf_counter() - start) * 1000),
            "data": data,
            "warnings": warnings,
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "module": MODULE_NAME,
            "version": VERSION,
            "elapsed_ms": int((time.perf_counter() - start) * 1000),
            "data": {
                "doc_count": 0,
                "total_tokens_est": 0,
                "within_budget": True,
                "docs": [],
                "chunks": [],
                "extracted_refs": [],
                "budget_plan": None,
            },
            "warnings": warnings,
            "error": str(exc),
        }
