"""Artifact security guard: allowlist validation and sensitive-file leak scanner.

Used by:
- deploy/update_hub.py --check
- deploy/make_source_archive.py
- scripts/export_clean_archive.py
- .github/workflows/ci.yml
- tests/test_release_321.py
"""
from __future__ import annotations

import fnmatch
import io
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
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
ALLOWED_ENV_TEMPLATES = frozenset({".env.example"})

# Credential files that must never leave the machine, in any archive or build context.
# Path rules match the repo-relative path or the same path under one wrapper folder
# (e.g. "项目协作中台/deploy/config.json" inside a whole-folder archive).
SECRET_PATHS = (
    "deploy/config.json",
    "deploy/team_credentials.json",
    "deploy/docker/.env",
    "hub/setup.key",
    "relay/relay.json",
)
SECRET_NAME_GLOBS = (".env", ".env.*", "*.pem", "*.key", "id_rsa*")
# One representative per rule; used to prove .gitignore / .dockerignore cover the list.
SECRET_SAMPLES = SECRET_PATHS + (
    ".env", ".env.production", "hub/.env.local", "certs/server.pem", "hub/tls/server.key", "keys/id_rsa", "id_rsa.pub",
)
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


def secret_violation(raw: str) -> str | None:
    """Return the matched rule if `raw` names a credential file from the forbidden list."""
    rel = normalize_relpath(raw)
    if not rel or rel.endswith("/"):
        return None
    low = rel.lower()
    name = PurePosixPath(low).name
    for secret in SECRET_PATHS:
        if low == secret or low.endswith("/" + secret):
            return secret
    if name in ALLOWED_ENV_TEMPLATES:
        return None
    for pattern in SECRET_NAME_GLOBS:
        if fnmatch.fnmatchcase(name, pattern):
            return pattern
    return None


def is_sensitive_path(raw: str, *, allowed_zips=None) -> str | None:
    """Return a human-readable violation reason if `raw` is a forbidden/sensitive artifact path."""
    rel = normalize_relpath(raw)
    if not rel or rel.endswith("/"):
        return None
    low = rel.lower()
    name = PurePosixPath(rel).name.lower()
    zips_ok = ALLOWED_ZIPS if allowed_zips is None else allowed_zips

    secret = secret_violation(rel)
    if secret:
        return f"禁止包含凭据文件（{secret}）: {rel}"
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


def _dockerignore_regex(pat: str) -> re.Pattern:
    """Translate a .dockerignore pattern the way Docker does: root-relative, `**` spans directories."""
    pat = pat.strip().replace("\\", "/")
    while pat.startswith("./"):
        pat = pat[2:]
    pat = pat.strip("/")
    out, i = [], 0
    while i < len(pat):
        c = pat[i]
        if pat.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
            continue
        if pat.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = pat.find("]", i + 1)
            if j < 0:
                out.append(re.escape(c))
            else:
                body = pat[i + 1:j]
                if body.startswith("!") or body.startswith("^"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                i = j
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("".join(out) + r"\Z")


def _match_dockerignore_pattern(rel: str, pat: str) -> bool:
    """True when `rel` or one of its parent directories matches `pat` (Docker MatchesOrParentMatches)."""
    if not pat.strip():
        return False
    rx = _dockerignore_regex(pat)
    parts = normalize_relpath(rel).split("/")
    return any(rx.match("/".join(parts[:n])) for n in range(1, len(parts) + 1))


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
            if _is_dockerignored(d_rel, rules) and not any(
                neg and (pat.startswith("*") or normalize_relpath(pat).startswith(d_rel + "/")) for neg, pat in rules
            ):
                pruned.append(d)
        for d in pruned:
            dirs.remove(d)
        for fn in files:
            rel = f"{rel_dir}/{fn}" if rel_dir else fn
            if _is_dockerignored(rel, rules):
                continue
            included.append(rel)
    return scan_artifact_paths(included)


def ignore_coverage_errors(root: str | Path) -> list[str]:
    """Check that .gitignore and .dockerignore both exclude every credential rule in SECRET_SAMPLES."""
    base = Path(root)
    errors: list[str] = []
    rules = load_dockerignore_rules(base)
    if not rules:
        errors.append(".dockerignore 缺失或为空")
    for sample in SECRET_SAMPLES:
        if rules and not _is_dockerignored(sample, rules):
            errors.append(f".dockerignore 未排除: {sample}")
    gitignore = base / ".gitignore"
    if not gitignore.is_file():
        return errors + [".gitignore 缺失"]
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=off", "check-ignore", "--no-index", "--stdin", "-v", "-n"],
        cwd=str(base), input=("\n".join(SECRET_SAMPLES) + "\n").encode("utf-8"), capture_output=True,
    )
    if proc.returncode not in (0, 1):
        return errors + [f"无法运行 git check-ignore（{proc.returncode}），请确认已安装 git"]
    for line in proc.stdout.decode("utf-8", errors="replace").splitlines():
        source, _, path = line.partition("\t")
        rule = source.split(":", 2)[-1] if source.strip() != "::" else ""
        if not rule or rule.startswith("!"):
            errors.append(f".gitignore 未排除: {path}")
    return errors
