"""CLI tests: python -m numeric_audit_lib --input chunks.json --out audit.json."""

import json
import subprocess
import sys
from pathlib import Path

from numeric_audit_lib import audit_document

ROOT = Path(__file__).resolve().parents[2]

CHUNKS = [
    {"anchor_id": "A1", "text": "Total N=100, Group A (n=62), Group B (n=49)."},
    {"anchor_id": "A2", "text": "The difference was significant (p = 1.25)."},
    {"anchor_id": "A3", "text": "For the secondary scale (N = 23), M = 3.45."},
]


def _run(args, cwd=ROOT):
    return subprocess.run(
        [sys.executable, "-m", "numeric_audit_lib", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def test_cli_writes_report_and_prints_summary(tmp_path):
    inp = tmp_path / "chunks.json"
    out = tmp_path / "audit.json"
    inp.write_text(json.dumps(CHUNKS, ensure_ascii=False), encoding="utf-8")

    proc = _run(["--input", str(inp), "--out", str(out)])
    assert proc.returncode == 0, proc.stderr
    assert out.exists()
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report == audit_document(CHUNKS)
    assert report["summary"]["flagged_count"] == 3
    printed = json.loads(proc.stdout.strip())
    assert printed["ok"] is True
    assert printed["total_checks"] == 3
    assert printed["forbidden_hits_after"] == 0
    assert printed["neutrality_passed"] is True


def test_cli_accepts_object_input_with_draft(tmp_path):
    inp = tmp_path / "input.json"
    out = tmp_path / "nested" / "audit.json"
    payload = {
        "chunks": CHUNKS,
        "draft_comment": "该论文存在明显造假与学术不端嫌疑，p值与样本量涉嫌篡改和伪造。",
    }
    inp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    proc = _run(["--input", str(inp), "--out", str(out)])
    assert proc.returncode == 0, proc.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["summary"]["forbidden_hits_before"] == 4
    assert report["summary"]["forbidden_hits_after"] == 0
    assert report["neutrality_passed"] is True
    assert report["neutralized_review"]["cleaned_text"] == enforce_clean(payload["draft_comment"])


def enforce_clean(text):
    from numeric_audit_lib import enforce_neutrality

    return enforce_neutrality(text)["cleaned_text"]


def test_cli_draft_file_option(tmp_path):
    inp = tmp_path / "chunks.json"
    draft = tmp_path / "draft.txt"
    out = tmp_path / "audit.json"
    inp.write_text(json.dumps(CHUNKS, ensure_ascii=False), encoding="utf-8")
    draft.write_text("该论文涉嫌抄袭与剽窃，属于学术不端。", encoding="utf-8")

    proc = _run(["--input", str(inp), "--out", str(out), "--draft", str(draft)])
    assert proc.returncode == 0, proc.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["summary"]["forbidden_hits_before"] >= 3
    assert report["summary"]["forbidden_hits_after"] == 0
    assert report["draft_findings"][0]["neutrality_passed"] is True


def test_cli_version():
    proc = _run(["--version"])
    assert proc.returncode == 0
    assert "numeric_audit_lib 1.0.0" in proc.stdout


def test_cli_missing_input_exits_nonzero(tmp_path):
    proc = _run(["--input", str(tmp_path / "missing.json"), "--out", str(tmp_path / "o.json")])
    assert proc.returncode != 0
    assert "not found" in (proc.stderr + proc.stdout)


def test_cli_invalid_json_exits_nonzero(tmp_path):
    inp = tmp_path / "bad.json"
    out = tmp_path / "out.json"
    inp.write_text("{not valid json", encoding="utf-8")
    proc = _run(["--input", str(inp), "--out", str(out)])
    assert proc.returncode != 0
    assert not out.exists()
