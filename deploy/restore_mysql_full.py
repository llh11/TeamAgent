"""Verified full restore for TeamAgent MySQL 8.0 + CLOUDPIVOT_STORAGE artifacts (v3.2.2).

Validates every SHA-256 entry in `manifest.json` before touching the target database
or storage directory, restores the SQL dump into an isolated or target MySQL database,
and extracts + re-verifies all artifact files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import zipfile


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def verify_backup_archive(backup_path: Path) -> dict:
    """Validate archive integrity and every file's SHA-256 against manifest.json."""
    if not backup_path.is_file():
        raise FileNotFoundError(f"备份文件不存在: {backup_path}")
    with zipfile.ZipFile(backup_path, "r") as zf:
        if "manifest.json" not in zf.namelist():
            raise ValueError("备份包缺少 manifest.json")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        files_meta = manifest.get("files") or {}
        if "mysql/dump.sql" not in files_meta:
            raise ValueError("manifest.json 缺少 mysql/dump.sql 记录")
        for rel, meta in files_meta.items():
            if rel.startswith("/") or ".." in Path(rel).parts:
                raise ValueError(f"备份包包含非法路径: {rel}")
            raw = zf.read(rel)
            actual_sha = _sha256_bytes(raw)
            if actual_sha != meta.get("sha256"):
                raise ValueError(f"备份文件校验值不匹配: {rel} (expected={meta.get('sha256')}, actual={actual_sha})")
    return manifest


def restore_mysql_backup(
    *,
    backup_path: Path,
    host: str,
    port: int,
    user: str,
    password: str,
    target_db: str,
    target_storage: Path,
    mysql_bin: str = "mysql",
    create_db: bool = True,
    verify_only: bool = False,
) -> dict:
    t0 = time.time()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", target_db):
        raise ValueError(f"目标数据库名非法: {target_db}")

    manifest = verify_backup_archive(backup_path)
    if verify_only:
        return {
            "ok": True,
            "verify_only": True,
            "backup": str(backup_path),
            "version": manifest.get("version"),
            "created_at_utc": manifest.get("created_at_utc"),
            "verified_files": len(manifest.get("files") or {}),
            "elapsed_sec": round(time.time() - t0, 3),
        }

    exe = shutil.which(mysql_bin) or mysql_bin
    if not Path(exe).exists() and not shutil.which(exe):
        raise FileNotFoundError(f"找不到 mysql 客户端可执行文件: {mysql_bin}")

    env = dict(os.environ)
    if password:
        env["MYSQL_PWD"] = password
    else:
        env.pop("MYSQL_PWD", None)

    base_args = [exe, f"--host={host}", f"--port={port}", f"--user={user}", "--default-character-set=utf8mb4"]

    if create_db:
        sql_create = (
            f"CREATE DATABASE IF NOT EXISTS `{target_db}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
        )
        p_db = subprocess.run([*base_args, "-e", sql_create], env=env, capture_output=True)
        if p_db.returncode != 0:
            raise RuntimeError(f"创建目标数据库失败: {p_db.stderr.decode('utf-8', errors='replace').strip()}")

    with zipfile.ZipFile(backup_path, "r") as zf:
        dump_bytes = zf.read("mysql/dump.sql")
        p_imp = subprocess.run([*base_args, target_db], input=dump_bytes, env=env, capture_output=True)
        if p_imp.returncode != 0:
            raise RuntimeError(f"导入 SQL 失败: {p_imp.stderr.decode('utf-8', errors='replace').strip()}")

        target_storage.mkdir(parents=True, exist_ok=True)
        restored_files = 0
        for rel, meta in (manifest.get("files") or {}).items():
            if not rel.startswith("storage/"):
                continue
            sub_rel = rel[len("storage/"):]
            dest = (target_storage / sub_rel).resolve()
            if not dest.is_relative_to(target_storage.resolve()):
                raise ValueError(f"拒绝写入目标目录外部路径: {rel}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = zf.read(rel)
            dest.write_bytes(data)
            if _sha256_file(dest) != meta["sha256"]:
                raise RuntimeError(f"恢复后成果文件校验失败: {dest}")
            restored_files += 1

    # Count tables in restored database
    p_cnt = subprocess.run(
        [*base_args, "-N", "-e", f"SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='{target_db}';"],
        env=env,
        capture_output=True,
    )
    table_count = int(p_cnt.stdout.decode("utf-8", errors="replace").strip() or "0") if p_cnt.returncode == 0 else -1

    return {
        "ok": True,
        "backup": str(backup_path),
        "target_db": target_db,
        "target_storage": str(target_storage),
        "restored_tables": table_count,
        "restored_storage_files": restored_files,
        "dump_sha256": manifest.get("dump_sha256"),
        "elapsed_sec": round(time.time() - t0, 3),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", "-b", type=Path, required=True, help="Backup .zip path")
    parser.add_argument("--host", default=os.environ.get("TEAMAGENT_MYSQL_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("TEAMAGENT_MYSQL_PORT", "3306")))
    parser.add_argument("--user", default=os.environ.get("TEAMAGENT_MYSQL_USER", "TeamAgent"))
    parser.add_argument("--password", default=os.environ.get("TEAMAGENT_MYSQL_PASSWORD", ""))
    parser.add_argument("--target-db", required=True, help="Target MySQL database name (use an isolated DB for drills)")
    parser.add_argument("--target-storage", type=Path, required=True, help="Target CLOUDPIVOT_STORAGE directory")
    parser.add_argument("--mysql-bin", default="mysql", help="Path to mysql client executable")
    parser.add_argument("--no-create-db", action="store_true", help="Do not run CREATE DATABASE IF NOT EXISTS")
    parser.add_argument("--verify-only", action="store_true", help="Only verify archive manifest and SHA-256")
    args = parser.parse_args(argv)
    try:
        res = restore_mysql_backup(
            backup_path=args.backup,
            host=args.host,
            port=args.port,
            user=args.user,
            password=args.password,
            target_db=args.target_db,
            target_storage=args.target_storage,
            mysql_bin=args.mysql_bin,
            create_db=not args.no_create_db,
            verify_only=args.verify_only,
        )
    except Exception as exc:
        print(f"[RESTORE FAILED] {exc}", file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
