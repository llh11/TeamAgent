"""第 01 步：源码归档只取 git 已跟踪文件，归档 / 构建上下文按凭据禁止清单检查。"""
import contextlib
import io
import lzma
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "shared"), str(ROOT / "deploy")]
import artifact_guard  # noqa: E402
import make_source_archive as msa  # noqa: E402

SECRET_MARKER = "SECRET-CONTENT-MUST-NOT-PRINT"

# One path per deny-list rule, plus the same file inside a wrapper folder.
FORBIDDEN = [
    "deploy/config.json",
    "deploy/team_credentials.json",
    ".env",
    ".env.production",
    "hub/.env.local",
    "deploy/docker/.env",
    "hub/setup.key",
    "relay/relay.json",
    "certs/server.pem",
    "hub/tls/server.key",
    "keys/id_rsa",
    "id_rsa.pub",
    "项目协作中台/deploy/config.json",
    "项目协作中台/deploy/team_credentials.json",
]
ALLOWED = [
    "deploy/docker/.env.example",
    ".env.example",
    "deploy/config.example.json",
    "hub/web/tsconfig.json",
    "hub/app.py",
    "README.md",
]


def _num(v: int) -> bytes:
    if v < 0x80:
        return bytes([v])
    if v < 0x4000:
        return bytes([0x80 | (v >> 8), v & 0xFF])
    assert v < 0x200000
    return bytes([0xC0 | (v >> 16), v & 0xFF, (v >> 8) & 0xFF])


def make_7z(files: dict, header_mode: str = "plain") -> bytes:
    """Minimal 7z writer: Copy-coded content; header plain, LZMA-encoded or AES-marked."""
    names = list(files)
    blobs = [files[n] for n in names]
    content = b"".join(blobs)
    total = len(content)
    name_body = b"\x00" + b"".join(n.encode("utf-16-le") + b"\x00\x00" for n in names)
    header = (
        b"\x01\x04"
        + b"\x06" + _num(0) + _num(1) + b"\x09" + _num(total) + b"\x00"
        + b"\x07\x0b" + _num(1) + b"\x00" + _num(1) + b"\x01\x00" + b"\x0c" + _num(total) + b"\x00"
        + b"\x08\x0d" + _num(len(names)) + b"\x09" + b"".join(_num(len(b)) for b in blobs[:-1]) + b"\x00"
        + b"\x00"
        + b"\x05" + _num(len(names)) + b"\x11" + _num(len(name_body)) + name_body + b"\x00"
        + b"\x00"
    )
    body = content
    if header_mode == "plain":
        next_header = header
    else:
        if header_mode == "lzma":
            props = bytes([3 + 0 * 9 + 2 * 45]) + struct.pack("<I", 1 << 16)
            packed = lzma.compress(header, format=lzma.FORMAT_RAW, filters=[
                {"id": lzma.FILTER_LZMA1, "dict_size": 1 << 16, "lc": 3, "lp": 0, "pb": 2}])
            coder = b"\x23\x03\x01\x01" + _num(len(props)) + props
        else:  # aes: encrypted header, cannot be listed without a password
            packed = b"\x00" * 32
            coder = b"\x24\x06\xf1\x07\x01" + _num(1) + b"\x00"
        body = content + packed
        next_header = (
            b"\x17"
            + b"\x06" + _num(len(content)) + _num(1) + b"\x09" + _num(len(packed)) + b"\x00"
            + b"\x07\x0b" + _num(1) + b"\x00" + _num(1) + coder + b"\x0c" + _num(len(header)) + b"\x00"
            + b"\x00"
        )
    tail = struct.pack("<QQI", len(body), len(next_header), zlib.crc32(next_header))
    return b"7z\xbc\xaf\x27\x1c\x00\x04" + struct.pack("<I", zlib.crc32(tail)) + tail + body + next_header


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = msa.main(list(argv))
    return rc, out.getvalue() + err.getvalue()


class DenyListTests(unittest.TestCase):
    def test_every_forbidden_category_is_caught(self):
        for path in FORBIDDEN:
            with self.subTest(path=path):
                self.assertTrue(artifact_guard.secret_violation(path))
                self.assertTrue(artifact_guard.is_sensitive_path(path))
        self.assertEqual(msa.forbidden_names(FORBIDDEN), FORBIDDEN)

    def test_templates_and_lookalikes_pass(self):
        for path in ALLOWED:
            with self.subTest(path=path):
                self.assertIsNone(artifact_guard.secret_violation(path))
        self.assertEqual(artifact_guard.scan_artifact_paths(ALLOWED), [])


class ArchiveCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _zip(self, name, members):
        path = self.dir / name
        with zipfile.ZipFile(path, "w") as zf:
            for member, data in members.items():
                zf.writestr(member, data)
        return path

    def test_zip_with_fake_config_fails_and_lists_name_only(self):
        path = self._zip("leak.zip", {"hub/app.py": "ok", "deploy/config.json": SECRET_MARKER})
        rc, output = run_cli("--check", str(path))
        self.assertEqual(rc, 1)
        self.assertIn("deploy/config.json", output)
        self.assertNotIn(SECRET_MARKER, output)

    def test_zip_covers_every_forbidden_category(self):
        path = self._zip("all.zip", {p: SECRET_MARKER for p in FORBIDDEN + ALLOWED})
        self.assertEqual(sorted(msa.check_archive(path)), sorted(FORBIDDEN))

    def test_nested_zip_is_listed(self):
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as zf:
            zf.writestr("deploy/team_credentials.json", SECRET_MARKER)
        path = self._zip("outer.zip", {"former/old.zip": inner.getvalue(), "hub/app.py": "ok"})
        self.assertEqual(msa.check_archive(path), ["former/old.zip -> deploy/team_credentials.json"])

    def test_7z_plain_and_lzma_headers(self):
        files = {"项目协作中台/hub/app.py": b"print(1)\n", "项目协作中台/deploy/config.json": SECRET_MARKER.encode(),
                 "项目协作中台/relay/relay.json": b"{}"}
        for mode in ("plain", "lzma"):
            with self.subTest(mode=mode):
                path = self.dir / f"leak-{mode}.7z"
                path.write_bytes(make_7z(files, mode))
                self.assertEqual(msa.list_7z_names(path), list(files))
                rc, output = run_cli("--check", str(path))
                self.assertEqual(rc, 1)
                self.assertIn("项目协作中台/deploy/config.json", output)
                self.assertIn("项目协作中台/relay/relay.json", output)
                self.assertNotIn(SECRET_MARKER, output)
        clean = self.dir / "clean.7z"
        clean.write_bytes(make_7z({"hub/app.py": b"x", "deploy/docker/.env.example": b"A="}, "lzma"))
        self.assertEqual(run_cli("--check", str(clean))[0], 0)

    def test_encrypted_7z_header_is_reported_not_passed(self):
        path = self.dir / "locked.7z"
        path.write_bytes(make_7z({"hub/app.py": b"x"}, "aes"))
        rc, output = run_cli("--check", str(path))
        self.assertEqual(rc, 2)
        self.assertIn("密码", output)

    def test_tar_and_unreadable_files(self):
        tar_path = self.dir / "src.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tf:
            data = SECRET_MARKER.encode()
            info = tarfile.TarInfo("hub/setup.key")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        self.assertEqual(msa.check_archive(tar_path), ["hub/setup.key"])
        junk = self.dir / "junk.zip"
        junk.write_bytes(b"not an archive")
        self.assertEqual(run_cli("--check", str(junk))[0], 2)
        self.assertEqual(run_cli("--check", str(self.dir / "missing.7z"))[0], 2)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "test")
        (self.repo / ".gitignore").write_text("deploy/config.json\n", encoding="utf-8")
        for rel, text in {"hub/app.py": "ok", "README.md": "# t", "deploy/config.example.json": "{}"}.items():
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text(text, encoding="utf-8")
        (self.repo / "deploy/config.json").write_text(SECRET_MARKER, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "init")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def test_clean_repo_archive_passes_check_and_skips_untracked_secret(self):
        payload, kept, violations = msa.build_source_archive(repo=self.repo)
        self.assertEqual(violations, [])
        self.assertIn("hub/app.py", kept)
        out = self.repo / "out.zip"
        out.write_bytes(payload)
        self.assertEqual(msa.check_archive(out), [])
        with zipfile.ZipFile(out) as zf:
            self.assertNotIn("deploy/config.json", zf.namelist())

    def test_tracked_secret_blocks_build(self):
        self.git("add", "-f", "deploy/config.json")
        self.git("commit", "-qm", "oops")
        self.assertEqual(msa.tracked_violations(self.repo), ["deploy/config.json"])
        payload, _, violations = msa.build_source_archive(repo=self.repo)
        self.assertEqual(payload, b"")
        self.assertTrue(any("deploy/config.json" in v for v in violations))

    def test_real_repo_archive_is_clean(self):
        self.assertEqual(msa.tracked_violations(), [])
        payload, kept, violations = msa.build_source_archive()
        self.assertEqual(violations, [])
        self.assertGreater(len(kept), 100)
        out = self.repo / "real.zip"
        out.write_bytes(payload)
        self.assertEqual(msa.check_archive(out), [])


class BuildContextTests(unittest.TestCase):
    def test_docker_patterns_are_root_relative(self):
        match = artifact_guard._match_dockerignore_pattern
        self.assertTrue(match("a.pem", "*.pem"))
        self.assertFalse(match("hub/a.pem", "*.pem"))
        self.assertTrue(match("hub/tls/a.pem", "**/*.pem"))
        self.assertTrue(match("hub/data/x/y.json", "hub/data"))
        self.assertTrue(match("hub/web/node_modules/x/index.js", "**/node_modules"))

    def test_nested_secret_escapes_root_only_dockerignore(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "hub/tls").mkdir(parents=True)
            (base / "hub/tls/server.pem").write_text(SECRET_MARKER, encoding="utf-8")
            (base / ".dockerignore").write_text("*.pem\n", encoding="utf-8")
            self.assertTrue(any("server.pem" in v for v in artifact_guard.scan_docker_context(base)))
            (base / ".dockerignore").write_text("**/*.pem\n", encoding="utf-8")
            self.assertEqual(artifact_guard.scan_docker_context(base), [])

    def test_repo_ignore_files_cover_deny_list(self):
        self.assertEqual(artifact_guard.ignore_coverage_errors(ROOT), [])
        self.assertEqual(artifact_guard.scan_docker_context(ROOT), [])

    def test_weak_ignore_files_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=base, check=True)
            (base / ".gitignore").write_text("deploy/config.json\n", encoding="utf-8")
            (base / ".dockerignore").write_text("*.pem\n", encoding="utf-8")
            errors = artifact_guard.ignore_coverage_errors(base)
            self.assertTrue(any(".gitignore" in e and "hub/setup.key" in e for e in errors))
            self.assertTrue(any(".dockerignore" in e and "certs/server.pem" in e for e in errors))
            self.assertFalse(any("deploy/config.json" in e and ".gitignore" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
