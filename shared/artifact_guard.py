"""Artifact security guard: allowlist validation and sensitive-file leak scanner.

Used by:
- deploy/update_hub.py --check
- scripts/export_clean_archive.py
- .github/workflows/ci.yml
- tests/test_release_321.py
"""
from __future__ import annotations

import fnmatch
import io
import os
from pathlib import Path, PurePosixPath
import zipfile

ALLOWED_ARCHIVE_TOP_DIRS = frozenset({
    "hub", "relay", "shared", "client", "deploy", "docs", "scripts", "tests", ".github",
})
ALLOWED_ARCHIVE_ROOT_FILES = frozenset({
    "README.md", "DESIGN.md", "AGENTS.md", "pyproject.toml", ".gitignore", ".dockerignore",
})
ALLOWED_ZIPS = frozenset({
    "client/agent-studio.ui.zip",
    "client/design-library.zip",
    "client/frontend-design.skill.zip",
    "hub/client_dist.zip",
    "agent-studio.ui.zip",
    "design-library.zip",
    "frontend-design.skill.zip",
})
ALLOWED_ENV_TEMPLATES = frozenset({
    ".env.example", ".env.sample", ".env.template",
})
SENSITIVE_EXACT_NAMES = frozenset({
    "config.json",
    "team_credentials.json",
    "setup.key",
    "relay.json",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
})
PRIVATE_KEY_EXTS = (".pem", ".key", ".p12", ".pfx", ".jks", ".ppk")
SQLITE_EXTS = (".sqlite3", ".sqlite3-wal", ".sqlite3-shm")
FORBIDDEN_ARCHIVE_EXTS = (".7z", ".rar", ".tar.gz", ".tgz")
TEMP_SCREENSHOTS = frozenset({"d1.png", "d2.png", "d3.png", "m1.png", "m2.png", "m3.png"})
FORBIDDEN_DIR_PREFIXES = (
    "deploy/backups/",
    "hub/data/",
    "relay/data/",
    ".playwright-mcp/",
    "former/",
)


def normalize_relpath(raw: str) -> str:
    p = str(raw or "").replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


def is_sensitive_path(raw: str, *, allowed_zips=None) -> str | None:
    """Return a human-readable violation reason if `raw` is a forbidden/sensitive artifact path."""
    rel = normalize_relpath(raw)
    if not rel or rel.endswith("/"):
        return None
    low = rel.lower()
    name = PurePosixPath(rel).name.lower()
    zips_ok = ALLOWED_ZIPS if allowed_zips is None else allowed_zips

    if name == ".env" or (name.startswith(".env.") and name not in ALLOWED_ENV_TEMPLATES):
        return f"禁止包含环境变量凭据文件: {rel}"
    if name in SENSITIVE_EXACT_NAMES:
        return f"禁止包含敏感配置或密钥文件: {rel}"
    if any(name.endswith(ext) for ext in PRIVATE_KEY_EXTS):
        return f"禁止包含私钥文件: {rel}"
    if any(name.endswith(ext) for ext in SQLITE_EXTS):
        return f"禁止包含运行时数据库文件: {rel}"
    if name in TEMP_SCREENSHOTS:
        return f"禁止包含临时调试截图: {rel}"
    for prefix in FORBIDDEN_DIR_PREFIXES:
        if low.startswith(prefix) or f"/{prefix}" in f"/{low}":
            return f"禁止包含受限运行时/备份目录文件: {rel}"
    if any(name.endswith(ext) for ext in FORBIDDEN_ARCHIVE_EXTS):
        return f"禁止包含历史备份压缩包: {rel}"
    if name.endswith(".zip") and rel not in zips_ok and name not in zips_ok:
        return f"禁止包含未列入允许清单的压缩包: {rel}"
    return None


def scan_artifact_paths(
    paths,
    *,
    allowed_top_dirs=None,
    allowed_root_files=None,
    allowed_zips=None,
) -> list[str]:
    """Check an iterable of relative paths against sensitivity rules and optional top-level allowlists."""
    violations: list[str] = []
    for raw in paths:
        rel = normalize_relpath(raw)
        if not rel or rel.endswith("/"):
            continue
        parts = PurePosixPath(rel).parts
        if ".." in parts:
            violations.append(f"非法路径穿越: {rel}")
            continue
        reason = is_sensitive_path(rel, allowed_zips=allowed_zips)
        if reason:
            violations.append(reason)
            continue
        if allowed_top_dirs is not None or allowed_root_files is not None:
            if len(parts) == 1:
                if allowed_root_files is not None and parts[0] not in allowed_root_files:
                    violations.append(f"根目录文件不在允许清单内: {rel}")
            else:
                if allowed_top_dirs is not None and parts[0] not in allowed_top_dirs:
                    violations.append(f"顶级目录不在允许清单内: {rel}")
    return violations


def scan_zip_bytes(
    data: bytes,
    *,
    allowed_top_dirs=None,
    allowed_root_files=None,
    allowed_zips=None,
    check_nested: bool = True,
) -> list[str]:
    """Scan a zip archive (and optionally nested zips like client_dist.zip) for sensitive files."""
    violations: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        names = zf.namelist()
        violations.extend(
            scan_artifact_paths(
                names,
                allowed_top_dirs=allowed_top_dirs,
                allowed_root_files=allowed_root_files,
                allowed_zips=allowed_zips,
            )
        )
        if check_nested:
            for name in names:
                if name.lower().endswith(".zip") and not name.endswith("/"):
                    nested = zf.read(name)
                    try:
                        with zipfile.ZipFile(io.BytesIO(nested), "r") as nzf:
                            nested_violations = scan_artifact_paths(
                                nzf.namelist(),
                                allowed_zips=allowed_zips,
                            )
                            violations.extend(f"{name} -> {v}" for v in nested_violations)
                    except zipfile.BadZipFile:
                        violations.append(f"嵌套压缩包损坏: {name}")
    return violations


def _match_dockerignore_pattern(rel: str, pat: str) -> bool:
    pat = pat.strip().replace("\\", "/").lstrip("/")
    if not pat:
        return False
    is_dir_pat = pat.endswith("/")
    pat = pat.rstrip("/")
    parts = rel.split("/")
    if "/" not in pat:
        if fnmatch.fnmatch(parts[-1], pat) or any(fnmatch.fnmatch(p, pat) for p in parts[:-1]):
            return True
    if fnmatch.fnmatch(rel, pat) or rel.startswith(pat + "/"):
        return True
    if not is_dir_pat and fnmatch.fnmatch(rel, pat + "/*"):
        return True
    return False


def _is_dockerignored(rel: str, rules: list[tuple[bool, str]]) -> bool:
    ignored = False
    for negate, pat in rules:
        if _match_dockerignore_pattern(rel, pat):
            ignored = not negate
    return ignored


def load_dockerignore_rules(root: str | Path) -> list[tuple[bool, str]]:
    p = Path(root) / ".dockerignore"
    if not p.is_file():
        return []
    rules: list[tuple[bool, str]] = []
    for raw in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            rules.append((True, line[1:].strip()))
        else:
            rules.append((False, line))
    return rules


def scan_docker_context(root: str | Path) -> list[str]:
    """Walk the Docker build context respecting .dockerignore and verify no sensitive files enter."""
    base = Path(root).resolve()
    rules = load_dockerignore_rules(base)
    included: list[str] = []
    for cur, dirs, files in os.walk(base):
        rel_dir = Path(cur).resolve().relative_to(base).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        # Prune unconditionally ignored heavy directories like .git
        pruned = []
        for d in list(dirs):
            d_rel = f"{rel_dir}/{d}" if rel_dir else d
            if d in (".git", "__pycache__", ".venv", "venv", ".pytest_cache", ".playwright-mcp"):
                pruned.append(d)
                continue
            if _is_dockerignored(d_rel, rules) and not any(neg for neg, _ in rules):
                pruned.append(d)
        for d in pruned:
            dirs.remove(d)
        for fn in files:
            rel = f"{rel_dir}/{fn}" if rel_dir else fn
            if _is_dockerignored(rel, rules):
                continue
            included.append(rel)
    return scan_artifact_paths(included)
