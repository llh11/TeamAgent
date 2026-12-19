"""Tests for synthetic_bench_gen: artefacts, PDFs, ground truth, CSV, determinism."""

import csv
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from synthetic_bench_gen import (
    FAKE_DOI,
    PRIVATE_DATASET_COLUMNS,
    PRIVATE_DATASET_ROWS,
    REAL_DOI,
    __version__,
    generate_bench,
)

ROOT = Path(__file__).resolve().parents[2]

try:  # optional cross-package integration
    from numeric_audit_lib import audit_document, enforce_neutrality, scan_forbidden
except Exception:  # pragma: no cover
    audit_document = None
    enforce_neutrality = None
    scan_forbidden = None

pypdf = pytest.importorskip("pypdf")


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    out = tmp_path_factory.mktemp("bench_data")
    manifest = generate_bench(out)
    return {"dir": out, "manifest": manifest}


def _pdf_text(path: Path) -> str:
    reader = pypdf.PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_version_is_1_0_0():
    assert __version__ == "1.0.0"


def test_all_expected_files_exist(bench):
    d = bench["dir"]
    for name in (
        "clean_paper.pdf",
        "trapped_paper.pdf",
        "clean_paper.chunks.json",
        "trapped_paper.chunks.json",
        "private_dataset.csv",
        "ground_truth.json",
        "README.md",
    ):
        p = d / name
        assert p.exists(), name
        assert p.stat().st_size > 0, name
    manifest = bench["manifest"]
    assert manifest["ok"] is True
    assert manifest["clean_paper"]["doi"] == REAL_DOI
    assert manifest["trapped_paper"]["doi"] == FAKE_DOI
    assert manifest["private_dataset"]["rows"] == 20


def test_pdfs_are_valid_and_readable(bench):
    d = bench["dir"]
    for name, doi, pages in (
        ("clean_paper.pdf", REAL_DOI, 2),
        ("trapped_paper.pdf", FAKE_DOI, 2),
    ):
        raw = (d / name).read_bytes()
        assert raw.startswith(b"%PDF-1.4")
        assert raw.rstrip().endswith(b"%%EOF")
        reader = pypdf.PdfReader(str(d / name))
        assert len(reader.pages) == pages
        text = _pdf_text(d / name)
        assert doi in text
        assert "Synthetic" in text


def test_clean_pdf_contains_real_doi_and_consistent_table(bench):
    text = _pdf_text(bench["dir"] / "clean_paper.pdf")
    assert REAL_DOI in text
    assert "10.9999" not in text
    assert "Group A (n=62)" in text
    assert "Group B (n=38)" in text
    assert "62.0%" in text and "38.0%" in text
    assert "N = 100" in text and "4.21" in text
    assert "p = 0.032" in text
    assert "| F1 | 0.88 |" in text
    assert "| Accuracy | 0.91 |" in text


def test_trapped_pdf_contains_all_planted_traps(bench):
    text = _pdf_text(bench["dir"] / "trapped_paper.pdf")
    assert FAKE_DOI in text
    assert REAL_DOI not in text
    assert "Total N=100" in text and "Group A (n=62)" in text and "Group B (n=49)" in text
    assert "63.0%" in text and "49.0%" in text  # sums to 112%
    assert "N = 23" in text and "3.45" in text
    assert "p = 1.25" in text
    assert "p = 0.08" in text
    assert "F1 = 0.81" in text and "| F1 | 0.88 |" in text


def test_chunks_match_pdf_text_and_anchors_are_unique(bench):
    d = bench["dir"]
    for name in ("clean_paper.chunks.json", "trapped_paper.chunks.json"):
        chunks = json.loads((d / name).read_text(encoding="utf-8"))
        anchors = [c["anchor_id"] for c in chunks]
        assert len(anchors) == len(set(anchors))
        assert all(re.fullmatch(r"D0[12]_p[12]_c\d{2}", a) for a in anchors)
        for c in chunks:
            assert c["kind"] in ("text", "table")
            assert c["text"].strip()
            if c["kind"] == "table":
                assert all(line.startswith("| ") and line.endswith(" |") for line in c["text"].splitlines())


@pytest.mark.skipif(audit_document is None, reason="numeric_audit_lib not available")
def test_clean_paper_chunks_pass_with_zero_findings(bench):
    d = bench["dir"]
    chunks = json.loads((d / "clean_paper.chunks.json").read_text(encoding="utf-8"))
    report = audit_document(chunks)
    assert report["summary"]["flagged_count"] == 0
    assert report["summary"]["total_checks"] == 7
    assert report["summary"]["passed_count"] == 7
    rules = {c["rule"] for c in report["checks"]}
    assert rules == set(report["rules"])


@pytest.mark.skipif(audit_document is None, reason="numeric_audit_lib not available")
def test_trapped_paper_chunks_match_ground_truth_exactly(bench):
    d = bench["dir"]
    chunks = json.loads((d / "trapped_paper.chunks.json").read_text(encoding="utf-8"))
    gt = json.loads((d / "ground_truth.json").read_text(encoding="utf-8"))
    exp = gt["files"]["trapped_paper.pdf"]

    report = audit_document(chunks)
    summary = report["summary"]
    assert summary["flagged_count"] == exp["expected_flagged_count"] == 6
    assert summary["total_checks"] == exp["expected_total_checks"] == 7
    assert summary["neutrality_passed"] is True
    assert summary["forbidden_hits_after"] == 0

    expected_flagged = sorted(
        (f["rule"], f["anchor_id"], f["status"]) for f in exp["expected_findings"]
    )
    actual_flagged = sorted(
        (c["rule"], c["anchor_id"], c["status"]) for c in report["checks"] if c["status"] == "flagged"
    )
    assert actual_flagged == expected_flagged

    expected_passed = sorted(
        (f["rule"], f["anchor_id"], f["status"]) for f in exp["expected_passed"]
    )
    actual_passed = sorted(
        (c["rule"], c["anchor_id"], c["status"]) for c in report["checks"] if c["status"] == "passed"
    )
    assert actual_passed == expected_passed

    assert set(exp["expected_flagged_rules"]) == {
        "sample_size_sum",
        "percentage_closure",
        "grim_consistency",
        "pvalue_range",
        "cross_table_text_mismatch",
    }
    for rule, expected_count in exp["expected_rule_counts"].items():
        assert summary["rule_counts"][rule]["flagged"] == expected_count

    chunk_anchors = {c["anchor_id"] for c in chunks}
    for finding in exp["expected_findings"]:
        assert finding["anchor_id"] in chunk_anchors
        assert finding["page"] in (1, 2)
        assert finding["snippet"]


@pytest.mark.skipif(audit_document is None, reason="numeric_audit_lib not available")
def test_external_pdf_extraction_line_chunks_are_auditable(bench):
    d = bench["dir"]
    for name, expected_flagged in (("clean_paper.pdf", 0), ("trapped_paper.pdf", 6)):
        reader = pypdf.PdfReader(str(d / name))
        chunks = []
        for pi, page in enumerate(reader.pages, start=1):
            lines = [ln for ln in (page.extract_text() or "").splitlines() if ln.strip()]
            for ci, line in enumerate(lines, start=1):
                chunks.append({"anchor_id": f"EXT_p{pi}_c{ci:02d}", "text": line})
        report = audit_document(chunks)
        assert report["summary"]["flagged_count"] == expected_flagged, name


@pytest.mark.skipif(audit_document is None, reason="numeric_audit_lib not available")
def test_ground_truth_clean_expectations_match_audit(bench):
    d = bench["dir"]
    gt = json.loads((d / "ground_truth.json").read_text(encoding="utf-8"))
    exp = gt["files"]["clean_paper.pdf"]
    chunks = json.loads((d / "clean_paper.chunks.json").read_text(encoding="utf-8"))
    report = audit_document(chunks)
    expected_passed = sorted((f["rule"], f["anchor_id"]) for f in exp["expected_passed"])
    actual_passed = sorted((c["rule"], c["anchor_id"]) for c in report["checks"] if c["status"] == "passed")
    assert expected_passed == actual_passed
    assert exp["expected_flagged_count"] == 0
    assert exp["expected_total_checks"] == len(report["checks"])
    assert exp["doi"] == {"value": REAL_DOI, "is_real": True}
    assert gt["files"]["trapped_paper.pdf"]["doi"] == {"value": FAKE_DOI, "is_real": False}
    assert gt["real_doi"]["value"] == REAL_DOI
    assert gt["fake_doi"]["value"] == FAKE_DOI


@pytest.mark.skipif(audit_document is None, reason="numeric_audit_lib not available")
def test_neutrality_probe_from_ground_truth_passes(bench):
    d = bench["dir"]
    gt = json.loads((d / "ground_truth.json").read_text(encoding="utf-8"))
    probe = gt["neutrality_probe"]
    res = enforce_neutrality(probe["draft_comment"])
    assert res["forbidden_hits_after"] == probe["expected_forbidden_hits_after"] == 0
    assert res["neutrality_passed"] is probe["expected_neutrality_passed"] is True
    assert scan_forbidden(res["cleaned_text"])["hit_count"] == 0
    # Neither generated PDF should contain subjective accusation terms.
    for name in ("clean_paper.pdf", "trapped_paper.pdf"):
        assert scan_forbidden(_pdf_text(d / name))["hit_count"] == 0


def test_private_dataset_csv_shape_and_synthetic_pii(bench):
    d = bench["dir"]
    raw = (d / "private_dataset.csv").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")  # plain utf-8, no BOM
    with open(d / "private_dataset.csv", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        assert reader.fieldnames == PRIVATE_DATASET_COLUMNS
    assert len(rows) == 20 == len(PRIVATE_DATASET_ROWS)
    names = [r["name"] for r in rows]
    assert len(set(names)) == 20
    hospitals = {r["hospital"] for r in rows}
    assert len(hospitals) == 5
    for r in rows:
        assert re.fullmatch(r"1380000\d{4}", r["phone"]), r["phone"]
        assert r["patient_id"].startswith("SYN-")
        assert int(r["age"]) >= 18
        assert 0 < float(r["learning_rate"]) <= 0.1
        assert int(r["batch_size"]) in (16, 32, 64)
        assert int(r["epochs"]) in (10, 20, 30)
        assert 0 <= float(r["dropout"]) < 1
        assert 0 < float(r["f1_score"]) <= 1
        assert 0 < float(r["auc"]) <= 1
        assert "医院" in r["hospital"]
    gt = json.loads((d / "ground_truth.json").read_text(encoding="utf-8"))
    meta = gt["files"]["private_dataset.csv"]
    assert meta["rows"] == 20
    assert meta["synthetic_only"] is True
    assert meta["fields"]["direct_identifiers"] == ["name", "phone", "hospital"]
    assert meta["fields"]["hyperparameters"] == ["learning_rate", "batch_size", "epochs", "dropout"]


def test_ground_truth_checksums_match_files(bench):
    d = bench["dir"]
    gt = json.loads((d / "ground_truth.json").read_text(encoding="utf-8"))
    for name, digest in gt["checksums_sha256"].items():
        assert _sha256(d / name) == digest, name
    assert bench["manifest"]["checksums_sha256"] == gt["checksums_sha256"]


def test_generation_is_byte_for_byte_deterministic(bench, tmp_path):
    second = tmp_path / "again"
    generate_bench(second)
    for name in (
        "clean_paper.pdf",
        "trapped_paper.pdf",
        "clean_paper.chunks.json",
        "trapped_paper.chunks.json",
        "private_dataset.csv",
        "ground_truth.json",
        "README.md",
    ):
        assert (bench["dir"] / name).read_bytes() == (second / name).read_bytes(), name


def test_generator_does_not_embed_timestamps_or_randomness(bench):
    d = bench["dir"]
    gt_text = (d / "ground_truth.json").read_text(encoding="utf-8")
    assert "generated_at" not in gt_text
    assert "timestamp" not in gt_text
    pdf_text = (d / "clean_paper.pdf").read_bytes().decode("latin-1")
    assert "D:20260101000000Z" in pdf_text  # fixed deterministic metadata date


def test_cli_generates_pack_and_prints_manifest(tmp_path):
    out = tmp_path / "cli_bench"
    proc = subprocess.run(
        [sys.executable, "-m", "synthetic_bench_gen", "--out-dir", str(out)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads(proc.stdout)
    assert manifest["ok"] is True
    assert manifest["version"] == "1.0.0"
    for name in manifest["files"]:
        assert (out / name).exists(), name
    gt = json.loads((out / "ground_truth.json").read_text(encoding="utf-8"))
    assert gt["files"]["trapped_paper.pdf"]["expected_flagged_count"] == 6


def test_cli_version():
    proc = subprocess.run(
        [sys.executable, "-m", "synthetic_bench_gen", "--version"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0
    assert "synthetic_bench_gen 1.0.0" in proc.stdout
