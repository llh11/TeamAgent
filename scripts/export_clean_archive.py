"""Export a clean, allowlisted distribution archive using `git archive` + sensitive-file gate.

Usage:
    python scripts/export_clean_archive.py --output dist/teamagent-clean.zip
    python scripts/export_clean_archive.py --check-only
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared"))
import artifact_guard  # noqa: E402


def build_clean_archive_bytes(repo_root: Path = ROOT, ref: str = "HEAD") -> tuple[bytes, int]:
    """Run `git archive --format=zip <ref>`, filter by allowlist, and verify zero sensitive files."""
    proc = subprocess.run(
        ["git", "archive", "--format=zip", ref],
        cwd=str(repo_root),
        capture_output=True,
        check=False,
    )
    if proc.returncode:
        reason = proc.stderr.decode("utf-8", errors="replace").strip()[-600:]
        raise RuntimeError(f"git archive failed ({proc.returncode}): {reason}")
    raw_zip = proc.stdout
    out_buf = io.BytesIO()
    kept_names: list[str] = []
    skipped_unlisted: list[str] = []

    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as src, zipfile.ZipFile(
        out_buf, "w", zipfile.ZIP_DEFLATED
    ) as dst:
        for info in src.infolist():
            rel = artifact_guard.normalize_relpath(info.filename)
            if not rel or info.is_dir():
                continue
            reason = artifact_guard.is_sensitive_path(rel)
            if reason:
                raise RuntimeError(f"git archive 中检测到敏感文件，拒绝打包: {reason}")
            parts = Path(rel).parts
            if len(parts) == 1:
                if parts[0] not in artifact_guard.ALLOWED_ARCHIVE_ROOT_FILES:
                    skipped_unlisted.append(rel)
                    continue
            else:
                if parts[0] not in artifact_guard.ALLOWED_ARCHIVE_TOP_DIRS:
                    skipped_unlisted.append(rel)
                    continue
            dst.writestr(info, src.read(info.filename))
            kept_names.append(rel)

    payload = out_buf.getvalue()
    violations = artifact_guard.scan_zip_bytes(
        payload,
        allowed_top_dirs=artifact_guard.ALLOWED_ARCHIVE_TOP_DIRS,
        allowed_root_files=artifact_guard.ALLOWED_ARCHIVE_ROOT_FILES,
        check_nested=True,
    )
    if violations:
        raise RuntimeError("归档允许清单扫描失败:\n" + "\n".join(violations))
    return payload, len(kept_names)


def export_clean_archive(output: Path | None, *, repo_root: Path = ROOT, ref: str = "HEAD", check_only: bool = False) -> dict:
    payload, count = build_clean_archive_bytes(repo_root=repo_root, ref=ref)
    sha = hashlib.sha256(payload).hexdigest()
    if not check_only:
        if output is None:
            raise ValueError("必须指定 --output 或使用 --check-only")
        output.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(dir=str(output.parent), prefix=".archive-", suffix=".tmp", delete=False) as tf:
                tmp_path = Path(tf.name)
                tf.write(payload)
            os.replace(tmp_path, output)
        finally:
            if tmp_path and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
    return {
        "ok": True,
        "ref": ref,
        "files": count,
        "bytes": len(payload),
        "sha256": sha,
        "output": str(output) if output and not check_only else None,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="Git ref to export (default: HEAD)")
    parser.add_argument("--output", "-o", type=Path, help="Destination zip path")
    parser.add_argument("--check-only", action="store_true", help="Verify clean archive without writing to disk")
    args = parser.parse_args(argv)
    if not args.check_only and not args.output:
        parser.error("请指定 --output <path> 或 --check-only")
    try:
        res = export_clean_archive(args.output, repo_root=ROOT, ref=args.ref, check_only=args.check_only)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    print(f"Clean archive verified: files={res['files']} bytes={res['bytes']} sha256={res['sha256']}")
    if res["output"]:
        print(f"Written to: {res['output']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
