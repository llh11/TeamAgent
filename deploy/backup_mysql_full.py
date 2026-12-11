"""Consistent full backup for TeamAgent MySQL 8.0 + CLOUDPIVOT_STORAGE artifacts (v3.2.2).

Uses `mysqldump --single-transaction --routines --triggers --hex-blob` paired with
the `CLOUDPIVOT_STORAGE` artifact directory, producing an atomic ZIP archive with
a SHA-256 verified `manifest.json` and RPO/RTO metadata.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

TEAMAGENT_VERSION = "3.2.2"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def create_mysql_backup(
    *,
    output: Path,
    host: str,
    port: int,
    user: str,
    password: str,
    database: str,
    storage_dir: Path,
    mysqldump_bin: str = "mysqldump",
) -> dict:
    t0 = time.time()
    exe = shutil.which(mysqldump_bin) or mysqldump_bin
    # 第 16 段：MariaDB 的 mysqldump 不认识 --set-gtid-purged，只对 MySQL 版加这个参数
    try:
        _ver = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        _ver = ""
    _gtid = [] if "MariaDB" in _ver else ["--set-gtid-purged=OFF"]
    if not Path(exe).exists() and not shutil.which(exe):
        raise FileNotFoundError(f"找不到 mysqldump 可执行文件: {mysqldump_bin}")

    dump_flags = [
        *_gtid,
        "--single-transaction",
        "--routines",
        "--triggers",
        "--hex-blob",
        "--default-character-set=utf8mb4",
        f"--host={host}",
        f"--port={port}",
        f"--user={user}",
        database,
    ]
    env = dict(os.environ)
    if password:
        env["MYSQL_PWD"] = password
    else:
        env.pop("MYSQL_PWD", None)

    proc = subprocess.run([exe, *dump_flags], env=env, capture_output=True)
    if proc.returncode != 0:
        err_text = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"mysqldump 执行失败 (exit={proc.returncode}): {err_text}")
    dump_bytes = proc.stdout
    dump_sha = _sha256_bytes(dump_bytes)

    manifest_files: dict[str, dict] = {
        "mysql/dump.sql": {"size": len(dump_bytes), "sha256": dump_sha},
    }
    storage_files: list[tuple[Path, str]] = []
    storage_bytes = 0
    if storage_dir.is_dir():
        for root_d, dirs, files in os.walk(storage_dir):
            dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", ".tmp"))
            for fn in sorted(files):
                if fn.endswith((".tmp", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm")):
                    continue
                full = Path(root_d) / fn
                rel = "storage/" + full.relative_to(storage_dir).as_posix()
                size = full.stat().st_size
                sha = _sha256_file(full)
                manifest_files[rel] = {"size": size, "sha256": sha}
                storage_files.append((full, rel))
                storage_bytes += size

    manifest = {
        "schema": "teamagent.mysql-backup/1",
        "version": TEAMAGENT_VERSION,
        "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "created_ts": round(time.time(), 3),
        "database": database,
        "storage_dir": str(storage_dir),
        "mysqldump_flags": ["--single-transaction", "--routines", "--triggers", "--hex-blob"],
        "rpo": {
            "consistency": "InnoDB single-transaction snapshot + storage directory snapshot",
            "recommended_schedule": "hourly incremental / daily full (target RPO <= 1h)",
        },
        "rto": {
            "target_minutes": 15,
            "restore_script": "deploy/restore_mysql_full.py",
        },
        "dump_sha256": dump_sha,
        "dump_bytes": len(dump_bytes),
        "storage_file_count": len(storage_files),
        "storage_total_bytes": storage_bytes,
        "files": manifest_files,
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")

    output.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=str(output.parent), prefix=".mysql-backup-", suffix=".tmp", delete=False) as tf:
            tmp_path = Path(tf.name)
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("mysql/dump.sql", dump_bytes)
            for full, rel in storage_files:
                zf.write(full, rel)
            zf.writestr("manifest.json", manifest_bytes)
        os.replace(tmp_path, output)
        tmp_path = None
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    archive_sha = _sha256_file(output)
    return {
        "ok": True,
        "output": str(output),
        "archive_bytes": output.stat().st_size,
        "archive_sha256": archive_sha,
        "dump_sha256": dump_sha,
        "dump_bytes": len(dump_bytes),
        "storage_file_count": len(storage_files),
        "storage_total_bytes": storage_bytes,
        "elapsed_sec": round(time.time() - t0, 3),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", "-o", type=Path, required=True, help="Output backup .zip path")
    parser.add_argument("--host", default=os.environ.get("TEAMAGENT_MYSQL_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("TEAMAGENT_MYSQL_PORT", "3306")))
    parser.add_argument("--user", default=os.environ.get("TEAMAGENT_MYSQL_USER", "TeamAgent"))
    parser.add_argument("--password", default=os.environ.get("TEAMAGENT_MYSQL_PASSWORD", ""))
    parser.add_argument("--database", default=os.environ.get("TEAMAGENT_MYSQL_DATABASE", "teamagent"))
    parser.add_argument("--storage", type=Path, default=Path(os.environ.get("CLOUDPIVOT_STORAGE", "hub/data")))
    parser.add_argument("--mysqldump-bin", default="mysqldump", help="Path to mysqldump executable")
    args = parser.parse_args(argv)
    try:
        res = create_mysql_backup(
            output=args.output,
            host=args.host,
            port=args.port,
            user=args.user,
            password=args.password,
            database=args.database,
            storage_dir=args.storage,
            mysqldump_bin=args.mysqldump_bin,
        )
    except Exception as exc:
        print(f"[BACKUP FAILED] {exc}", file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
