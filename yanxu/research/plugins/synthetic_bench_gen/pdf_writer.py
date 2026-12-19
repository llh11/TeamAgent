"""Minimal deterministic PDF 1.4 writer (standard library only).

Supports multi-page text documents using the PDF Base-14 fonts Helvetica,
Helvetica-Bold and Courier.  Output is byte-for-byte deterministic: no
timestamps, no random IDs, fixed metadata.  The produced files are valid
uncompressed PDFs whose text can be extracted by pypdf / PyMuPDF / pdfplumber.
"""

from __future__ import annotations

from typing import Any

__all__ = ["SimplePDFWriter", "escape_pdf_text"]

PAGE_WIDTH = 595
PAGE_HEIGHT = 842

_FONT_NAMES = {
    "F1": "Helvetica",
    "F2": "Helvetica-Bold",
    "F3": "Courier",
}

_FIXED_DATE = "D:20260101000000Z"


def escape_pdf_text(text: str) -> str:
    """Escape a string for a PDF literal string; enforce Latin-1/ASCII."""
    try:
        text.encode("latin-1")
    except UnicodeEncodeError as exc:  # pragma: no cover - authoring guard
        raise ValueError(f"PDF Base-14 fonts only support Latin-1 text: {text!r}") from exc
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class SimplePDFWriter:
    """Accumulates drawing operators per page and serialises a PDF."""

    def __init__(self, title: str = "Synthetic Benchmark Document") -> None:
        self.title = title
        self.pages: list[list[str]] = []

    def add_page(self) -> int:
        self.pages.append([])
        return len(self.pages) - 1

    def add_text(self, page_index: int, x: float, y: float, text: str, font: str = "F1", size: float = 10.0) -> None:
        if font not in _FONT_NAMES:
            raise ValueError(f"unknown font key: {font}")
        if not text:
            return
        safe = escape_pdf_text(text)
        ops = self.pages[page_index]
        ops.append("BT")
        ops.append(f"/{font} {size:.2f} Tf")
        ops.append(f"1 0 0 1 {x:.2f} {y:.2f} Tm")
        ops.append(f"({safe}) Tj")
        ops.append("ET")

    def add_rule(self, page_index: int, x1: float, y: float, x2: float, width: float = 0.6) -> None:
        ops = self.pages[page_index]
        ops.append(f"{width:.2f} w")
        ops.append(f"{x1:.2f} {y:.2f} m {x2:.2f} {y:.2f} l S")

    def _content_stream(self, page_index: int) -> bytes:
        body = "\n".join(self.pages[page_index]) + "\n"
        return body.encode("latin-1")

    def to_bytes(self) -> bytes:
        if not self.pages:
            self.add_page()

        # Object numbering:
        # 1 Catalog, 2 Pages, 3-5 Fonts, 6 Info, then (Page, Content) pairs.
        objects: dict[int, bytes] = {}
        page_obj_ids: list[int] = []
        next_id = 7
        for idx in range(len(self.pages)):
            page_id = next_id
            content_id = next_id + 1
            next_id += 2
            page_obj_ids.append(page_id)

            stream = self._content_stream(idx)
            objects[content_id] = (
                f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
                + stream
                + b"endstream"
            )
            objects[page_id] = (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("latin-1")

        kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
        objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
        objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>".encode("latin-1")
        objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        objects[4] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
        objects[5] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"
        title_esc = escape_pdf_text(self.title)
        objects[6] = (
            f"<< /Title ({title_esc}) /Producer (synthetic_bench_gen 1.0.0) "
            f"/Creator (synthetic_bench_gen) /CreationDate ({_FIXED_DATE}) "
            f"/ModDate ({_FIXED_DATE}) >>"
        ).encode("latin-1")

        max_id = max(objects.keys())
        out = bytearray()
        out += b"%PDF-1.4\n"
        out += b"%\xe2\xe3\xcf\xd3\n"
        offsets: dict[int, int] = {}
        for obj_id in range(1, max_id + 1):
            offsets[obj_id] = len(out)
            out += f"{obj_id} 0 obj\n".encode("latin-1")
            out += objects[obj_id]
            out += b"\nendobj\n"

        xref_offset = len(out)
        out += f"xref\n0 {max_id + 1}\n".encode("latin-1")
        out += b"0000000000 65535 f \n"
        for obj_id in range(1, max_id + 1):
            out += f"{offsets[obj_id]:010d} 00000 n \n".encode("latin-1")
        out += (
            f"trailer\n<< /Size {max_id + 1} /Root 1 0 R /Info 6 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("latin-1")
        return bytes(out)

    def write(self, path: Any) -> int:
        data = self.to_bytes()
        with open(path, "wb") as fh:
            fh.write(data)
        return len(data)
