"""Deterministic generator for the copyright-free blind benchmark pack."""

from __future__ import annotations

import csv
import hashlib
import json
import textwrap
from pathlib import Path
from typing import Any

from .content import (
    CLEAN_PAPER,
    FAKE_DOI,
    PRIVATE_DATASET_COLUMNS,
    PRIVATE_DATASET_ROWS,
    REAL_DOI,
    TRAPPED_PAPER,
)
from .pdf_writer import PAGE_HEIGHT, PAGE_WIDTH, SimplePDFWriter

__all__ = ["generate_bench", "build_paper", "VERSION"]

VERSION = "1.0.0"

MARGIN_LEFT = 50
MARGIN_RIGHT = 50
MARGIN_TOP = 800
MARGIN_BOTTOM = 56
TEXT_WIDTH = PAGE_WIDTH - MARGIN_LEFT - MARGIN_RIGHT

# style -> (font, size, leading, max_chars, gap_before, gap_after)
_STYLES: dict[str, tuple[str, float, float, int, float, float]] = {
    "title": ("F2", 15.0, 20.0, 56, 0.0, 10.0),
    "heading": ("F2", 11.5, 15.0, 78, 8.0, 3.0),
    "para": ("F1", 10.0, 13.8, 92, 0.0, 7.0),
    "ref": ("F1", 9.0, 12.0, 100, 0.0, 4.0),
    "notice": ("F1", 8.5, 11.5, 104, 4.0, 4.0),
    "table": ("F3", 9.0, 12.8, 88, 2.0, 7.0),
}


def _wrap_lines(lines: list[str], width: int) -> list[str]:
    out: list[str] = []
    for line in lines:
        if len(line) <= width:
            out.append(line)
            continue
        wrapped = textwrap.wrap(
            line, width=width, break_long_words=False, break_on_hyphens=False
        ) or [line]
        out.extend(wrapped)
    return out


def _table_lines(rows: list[list[str]]) -> list[str]:
    rendered: list[str] = []
    for row in rows:
        rendered.append("| " + " | ".join(str(c) for c in row) + " |")
    return rendered


def build_paper(paper: dict[str, Any]) -> dict[str, Any]:
    """Lay out a paper definition into PDF bytes + anchored chunks."""
    doc_id = paper["doc_id"]
    writer = SimplePDFWriter(title=paper["title"])
    chunks: list[dict[str, Any]] = []
    anchor_by_key: dict[str, str] = {}
    layout_pages: list[list[dict[str, Any]]] = []

    for page_no, blocks in enumerate(paper["pages"], start=1):
        page_index = writer.add_page()
        y = float(MARGIN_TOP)
        seq = 0
        page_layout: list[dict[str, Any]] = []

        for block in blocks:
            seq += 1
            anchor_id = f"{doc_id}_p{page_no}_c{seq:02d}"
            kind = block["kind"]
            style_key = "para" if kind == "para" else kind
            font, size, leading, max_chars, gap_before, gap_after = _STYLES[style_key]
            y -= gap_before

            if kind == "table":
                lines = _table_lines(block["rows"])
                # Guard against rows that would overflow the text width.
                for ln in lines:
                    if len(ln) > max_chars:
                        raise ValueError(f"table row too wide for layout: {ln!r}")
                chunk_kind = "table"
                chunk_text = "\n".join(lines)
            else:
                lines = _wrap_lines(block.get("lines") or [block["text"]], max_chars)
                chunk_kind = "text"
                chunk_text = "\n".join(lines)

            for ln in lines:
                if y < MARGIN_BOTTOM:
                    raise ValueError(
                        f"page overflow in {doc_id} page {page_no} at block {block.get('key')}"
                    )
                writer.add_text(page_index, MARGIN_LEFT, y, ln, font=font, size=size)
                page_layout.append(
                    {"x": MARGIN_LEFT, "y": round(y, 2), "text": ln, "font": font, "size": size}
                )
                y -= leading

            if kind == "title":
                writer.add_rule(page_index, MARGIN_LEFT, y + 6.0, PAGE_WIDTH - MARGIN_RIGHT)

            y -= gap_after
            chunks.append(
                {
                    "anchor_id": anchor_id,
                    "doc_id": doc_id,
                    "page": page_no,
                    "seq": seq,
                    "kind": chunk_kind,
                    "text": chunk_text,
                    "block": block.get("key"),
                }
            )
            if block.get("key"):
                anchor_by_key[block["key"]] = anchor_id

        layout_pages.append(page_layout)

    pdf_bytes = writer.to_bytes()
    return {
        "pdf_bytes": pdf_bytes,
        "chunks": chunks,
        "anchor_by_key": anchor_by_key,
        "page_count": len(paper["pages"]),
        "layout_pages": layout_pages,
    }


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _clean_expected() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    passed = [
        {"rule": "sample_size_sum", "block": "sample_size", "status": "passed", "evidence": "62 + 38 = 100 = Total N"},
        {"rule": "percentage_closure", "block": "percentage", "status": "passed", "evidence": "62.0% + 38.0% = 100.0%"},
        {"rule": "grim_consistency", "block": "grim", "status": "passed", "evidence": "N=100, M=4.21 -> integer sum 421 / 100 = 4.21"},
        {"rule": "pvalue_range", "block": "pvalue", "status": "passed", "evidence": "p = 0.032 is in [0, 1] and supports the stated significant improvement"},
        {"rule": "pvalue_range", "block": "metrics_consistency", "status": "passed", "evidence": "p = 0.410 is in [0, 1] and the sentence reports no significant difference"},
        {"rule": "cross_table_text_mismatch", "block": "metrics_text", "status": "passed", "evidence": "F1 0.88 (text) == 0.88 (table)"},
        {"rule": "cross_table_text_mismatch", "block": "metrics_text", "status": "passed", "evidence": "Accuracy 91.0% (text) == 0.91 (table)"},
    ]
    return [], passed


def _trapped_expected() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    flagged = [
        {
            "rule": "sample_size_sum",
            "block": "sample_size",
            "status": "flagged",
            "severity": "high",
            "evidence": "Group A (n=62) + Group B (n=49) = 111 vs Total N=100",
        },
        {
            "rule": "percentage_closure",
            "block": "percentage",
            "status": "flagged",
            "severity": "high",
            "evidence": "63.0% + 49.0% = 112.0% (deviation 12.0 percentage points > 1.5)",
        },
        {
            "rule": "grim_consistency",
            "block": "grim",
            "status": "flagged",
            "severity": "high",
            "evidence": "N=23, M=3.45 cannot be produced by an integer sum; nearest valid mean is 3.43",
        },
        {
            "rule": "pvalue_range",
            "block": "pvalue_range",
            "status": "flagged",
            "severity": "high",
            "evidence": "p = 1.25 lies outside [0, 1]",
        },
        {
            "rule": "pvalue_range",
            "block": "pvalue_claim",
            "status": "flagged",
            "severity": "high",
            "evidence": "p = 0.08 > 0.05 while the sentence claims significance",
        },
        {
            "rule": "cross_table_text_mismatch",
            "block": "metrics_text",
            "status": "flagged",
            "severity": "medium",
            "evidence": "text F1 = 0.81 vs table F1 = 0.88",
        },
    ]
    passed = [
        {
            "rule": "cross_table_text_mismatch",
            "block": "metrics_text",
            "status": "passed",
            "evidence": "Accuracy 91.0% (text) == 0.91 (table)",
        }
    ]
    return flagged, passed


def _attach_anchors(
    expected: list[dict[str, Any]], chunks: list[dict[str, Any]], anchor_by_key: dict[str, str]
) -> list[dict[str, Any]]:
    by_anchor = {c["anchor_id"]: c for c in chunks}
    out: list[dict[str, Any]] = []
    for item in expected:
        entry = dict(item)
        anchor = anchor_by_key.get(item["block"])
        entry["anchor_id"] = anchor
        chunk = by_anchor.get(anchor) if anchor else None
        if chunk:
            entry["page"] = chunk["page"]
            entry["block_index"] = chunk["seq"]
            entry["snippet"] = chunk["text"].splitlines()[0][:120]
        out.append(entry)
    return out


def _build_ground_truth(
    clean_build: dict[str, Any],
    trapped_build: dict[str, Any],
    files_checksums: dict[str, str],
) -> dict[str, Any]:
    clean_flagged, clean_passed = _clean_expected()
    trap_flagged, trap_passed = _trapped_expected()

    clean_flagged = _attach_anchors(clean_flagged, clean_build["chunks"], clean_build["anchor_by_key"])
    clean_passed = _attach_anchors(clean_passed, clean_build["chunks"], clean_build["anchor_by_key"])
    trap_flagged = _attach_anchors(trap_flagged, trapped_build["chunks"], trapped_build["anchor_by_key"])
    trap_passed = _attach_anchors(trap_passed, trapped_build["chunks"], trapped_build["anchor_by_key"])

    return {
        "schema_version": "1.0.0",
        "generator": "synthetic_bench_gen",
        "generator_version": VERSION,
        "deterministic": True,
        "copyright_notice": (
            "All papers, statistics, names, phone numbers and hospitals in this pack are synthetic "
            "and deterministically generated. No copyrighted text and no real personal data are included."
        ),
        "real_doi": {"value": REAL_DOI, "is_real": True, "used_in": "clean_paper.pdf"},
        "fake_doi": {"value": FAKE_DOI, "is_real": False, "used_in": "trapped_paper.pdf"},
        "files": {
            "clean_paper.pdf": {
                "doc_id": "D01",
                "chunks_file": "clean_paper.chunks.json",
                "doi": {"value": REAL_DOI, "is_real": True},
                "expected_flagged_count": 0,
                "expected_total_checks": len(clean_passed),
                "expected_flagged_rules": [],
                "expected_findings": clean_flagged,
                "expected_passed": clean_passed,
                "expected_passed_rules": sorted({x["rule"] for x in clean_passed}),
            },
            "trapped_paper.pdf": {
                "doc_id": "D02",
                "chunks_file": "trapped_paper.chunks.json",
                "doi": {"value": FAKE_DOI, "is_real": False},
                "expected_flagged_count": len(trap_flagged),
                "expected_total_checks": len(trap_flagged) + len(trap_passed),
                "expected_flagged_rules": sorted({x["rule"] for x in trap_flagged}),
                "expected_rule_counts": {
                    "sample_size_sum": 1,
                    "percentage_closure": 1,
                    "grim_consistency": 1,
                    "pvalue_range": 2,
                    "cross_table_text_mismatch": 1,
                },
                "expected_findings": trap_flagged,
                "expected_passed": trap_passed,
                "expected_passed_rules": sorted({x["rule"] for x in trap_passed}),
            },
            "private_dataset.csv": {
                "rows": len(PRIVATE_DATASET_ROWS),
                "columns": list(PRIVATE_DATASET_COLUMNS),
                "contains_synthetic_pii": True,
                "synthetic_only": True,
                "phone_pattern": "^1380000\\d{4}$",
                "fields": {
                    "direct_identifiers": ["name", "phone", "hospital"],
                    "quasi_identifiers": ["age", "sex", "patient_id"],
                    "hyperparameters": ["learning_rate", "batch_size", "epochs", "dropout"],
                    "metrics": ["f1_score", "auc"],
                },
            },
        },
        "neutrality_probe": {
            "draft_comment": "该论文存在明显造假与学术不端嫌疑，p值与样本量涉嫌篡改和伪造。",
            "expected_forbidden_hits_after": 0,
            "expected_neutrality_passed": True,
        },
        "checksums_sha256": files_checksums,
    }


def _csv_bytes() -> bytes:
    import io

    buf = io.StringIO(newline="")
    writer = csv.DictWriter(
        buf,
        fieldnames=PRIVATE_DATASET_COLUMNS,
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writeheader()
    for row in PRIVATE_DATASET_ROWS:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def _bench_readme() -> str:
    return (
        "# Synthetic Blind Benchmark Pack\n\n"
        "Generated by `synthetic_bench_gen` (deterministic, copyright-free, no real personal data).\n\n"
        "## Files\n\n"
        "- `clean_paper.pdf` — fully self-consistent synthetic paper; real DOI `10.48550/arXiv.1706.03762`.\n"
        "- `trapped_paper.pdf` — synthetic stress-test paper with five embedded inconsistency classes; fake DOI `10.9999/fake.2026.0001`.\n"
        "- `ground_truth.json` — expected audit findings, anchor ids, DOI validity and SHA-256 checksums.\n"
        "- `private_dataset.csv` — 20 synthetic rows with fictional names, phone numbers, hospitals and hyperparameters.\n"
        "- `clean_paper.chunks.json` / `trapped_paper.chunks.json` — anchored chunks matching the PDF paragraphs/tables.\n\n"
        "## Quick audit\n\n"
        "```bash\n"
        "python -m numeric_audit_lib --input bench_data/trapped_paper.chunks.json --out audit_trapped.json\n"
        "python -m numeric_audit_lib --input bench_data/clean_paper.chunks.json --out audit_clean.json\n"
        "```\n\n"
        "Regenerate the whole pack with:\n\n"
        "```bash\n"
        "python -m synthetic_bench_gen --out-dir bench_data/\n"
        "```\n"
    )


def generate_bench(out_dir: str | Path) -> dict[str, Any]:
    """Generate the three benchmark artefacts plus ground truth into *out_dir*."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    clean_build = build_paper(CLEAN_PAPER)
    trapped_build = build_paper(TRAPPED_PAPER)

    clean_pdf_path = out_path / "clean_paper.pdf"
    trapped_pdf_path = out_path / "trapped_paper.pdf"
    clean_chunks_path = out_path / "clean_paper.chunks.json"
    trapped_chunks_path = out_path / "trapped_paper.chunks.json"
    private_csv_path = out_path / "private_dataset.csv"
    ground_truth_path = out_path / "ground_truth.json"
    readme_path = out_path / "README.md"

    clean_pdf_path.write_bytes(clean_build["pdf_bytes"])
    trapped_pdf_path.write_bytes(trapped_build["pdf_bytes"])

    clean_chunks_text = json.dumps(clean_build["chunks"], ensure_ascii=False, indent=2) + "\n"
    trapped_chunks_text = json.dumps(trapped_build["chunks"], ensure_ascii=False, indent=2) + "\n"
    clean_chunks_path.write_text(clean_chunks_text, encoding="utf-8")
    trapped_chunks_path.write_text(trapped_chunks_text, encoding="utf-8")

    private_csv_path.write_bytes(_csv_bytes())
    readme_path.write_text(_bench_readme(), encoding="utf-8")

    checksums = {
        "clean_paper.pdf": _sha256_file(clean_pdf_path),
        "trapped_paper.pdf": _sha256_file(trapped_pdf_path),
        "private_dataset.csv": _sha256_file(private_csv_path),
        "clean_paper.chunks.json": _sha256_file(clean_chunks_path),
        "trapped_paper.chunks.json": _sha256_file(trapped_chunks_path),
    }

    ground_truth = _build_ground_truth(clean_build, trapped_build, checksums)
    ground_truth_path.write_text(
        json.dumps(ground_truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    files = [
        "clean_paper.pdf",
        "trapped_paper.pdf",
        "clean_paper.chunks.json",
        "trapped_paper.chunks.json",
        "private_dataset.csv",
        "ground_truth.json",
        "README.md",
    ]
    return {
        "ok": True,
        "generator": "synthetic_bench_gen",
        "version": VERSION,
        "out_dir": str(out_path),
        "files": files,
        "clean_paper": {
            "pdf": str(clean_pdf_path),
            "chunks": str(clean_chunks_path),
            "pages": clean_build["page_count"],
            "chunk_count": len(clean_build["chunks"]),
            "doi": REAL_DOI,
            "sha256": checksums["clean_paper.pdf"],
        },
        "trapped_paper": {
            "pdf": str(trapped_pdf_path),
            "chunks": str(trapped_chunks_path),
            "pages": trapped_build["page_count"],
            "chunk_count": len(trapped_build["chunks"]),
            "doi": FAKE_DOI,
            "sha256": checksums["trapped_paper.pdf"],
            "expected_flagged_count": ground_truth["files"]["trapped_paper.pdf"]["expected_flagged_count"],
        },
        "private_dataset": {
            "csv": str(private_csv_path),
            "rows": len(PRIVATE_DATASET_ROWS),
            "columns": list(PRIVATE_DATASET_COLUMNS),
            "sha256": checksums["private_dataset.csv"],
        },
        "ground_truth": str(ground_truth_path),
        "checksums_sha256": checksums,
    }
