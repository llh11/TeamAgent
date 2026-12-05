"""Build a source archive from git-tracked files only, or check an existing archive for credential files.

Distribute source code ONLY with this script. Never zip the whole working folder: it holds
deploy/config.json, deploy/team_credentials.json and other local credentials.

Usage:
    python deploy/make_source_archive.py                     # writes dist/TeamAgent-source-<commit>.zip
    python deploy/make_source_archive.py -o out.zip --ref v4.0.0
    python deploy/make_source_archive.py --check old.zip other.7z

The check reads archive directories only. It never extracts, reads or prints file contents.
Exit codes: 0 clean, 1 forbidden files found, 2 archive could not be read.
"""
from __future__ import annotations

import argparse
import io
import lzma
import os
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared"))
import artifact_guard  # noqa: E402


class ArchiveUnreadable(Exception):
    """The archive's file list could not be read (corrupt, encrypted headers, unsupported format)."""


# ---------------------------------------------------------------- 7z directory reader (stdlib only)

_7Z_SIGNATURE = b"7z\xbc\xaf\x27\x1c"
K_END, K_HEADER, K_ARCHIVE_PROPS, K_ADDITIONAL_STREAMS, K_MAIN_STREAMS, K_FILES = 0, 1, 2, 3, 4, 5
K_PACK_INFO, K_UNPACK_INFO, K_SUBSTREAMS, K_SIZE, K_CRC, K_FOLDER = 6, 7, 8, 9, 10, 11
K_CODERS_UNPACK_SIZE, K_NUM_UNPACK_STREAM, K_NAME, K_ENCODED_HEADER = 12, 13, 17, 23
CODER_COPY, CODER_LZMA, CODER_LZMA2, CODER_AES = b"\x00", b"\x03\x01\x01", b"\x21", b"\x06\xf1\x07\x01"


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def byte(self) -> int:
        if self.pos >= len(self.data):
            raise ArchiveUnreadable("7z 目录意外结束")
        self.pos += 1
        return self.data[self.pos - 1]

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise ArchiveUnreadable("7z 目录意外结束")
        self.pos += n
        return self.data[self.pos - n:self.pos]

    def number(self) -> int:
        first, mask, value = self.byte(), 0x80, 0
        for i in range(8):
            if not first & mask:
                return value | ((first & (mask - 1)) << (8 * i))
            value |= self.byte() << (8 * i)
            mask >>= 1
        return value

    def bits(self, count: int) -> list[bool]:
        out, cur, mask = [], 0, 0
        for _ in range(count):
            if not mask:
                cur, mask = self.byte(), 0x80
            out.append(bool(cur & mask))
            mask >>= 1
        return out

    def defined(self, count: int) -> list[bool]:
        return [True] * count if self.byte() else self.bits(count)


def _skip_digests(r: _Reader, count: int) -> None:
    r.take(4 * sum(r.defined(count)))


def _read_folder(r: _Reader) -> dict:
    coders, total_in, total_out = [], 0, 0
    for _ in range(r.number()):
        flag = r.byte()
        if flag & 0x80:
            raise ArchiveUnreadable("不支持的 7z 编码器格式")
        coder_id = r.take(flag & 0x0F)
        n_in, n_out = (r.number(), r.number()) if flag & 0x10 else (1, 1)
        props = r.take(r.number()) if flag & 0x20 else b""
        coders.append((coder_id, props))
        total_in, total_out = total_in + n_in, total_out + n_out
    for _ in range(total_out - 1):
        r.number(), r.number()
    packed = total_in - (total_out - 1)
    if packed > 1:
        for _ in range(packed):
            r.number()
    return {"coders": coders, "outs": total_out}


def _read_streams_info(r: _Reader) -> dict:
    info = {"pack_pos": 0, "pack_sizes": [], "folders": [], "unpack_sizes": []}
    prop = r.byte()
    if prop == K_PACK_INFO:
        info["pack_pos"] = r.number()
        count = r.number()
        prop = r.byte()
        while prop != K_END:
            if prop == K_SIZE:
                info["pack_sizes"] = [r.number() for _ in range(count)]
            elif prop == K_CRC:
                _skip_digests(r, count)
            else:
                raise ArchiveUnreadable("7z 打包信息格式异常")
            prop = r.byte()
        prop = r.byte()
    if prop == K_UNPACK_INFO:
        if r.byte() != K_FOLDER:
            raise ArchiveUnreadable("7z 目录格式异常")
        count = r.number()
        if r.byte():
            raise ArchiveUnreadable("不支持外部存放的 7z 目录")
        info["folders"] = [_read_folder(r) for _ in range(count)]
        if r.byte() != K_CODERS_UNPACK_SIZE:
            raise ArchiveUnreadable("7z 目录格式异常")
        for folder in info["folders"]:
            sizes = [r.number() for _ in range(folder["outs"])]
            info["unpack_sizes"].append(sizes[-1])
        prop = r.byte()
        if prop == K_CRC:
            _skip_digests(r, count)
            prop = r.byte()
        if prop != K_END:
            raise ArchiveUnreadable("7z 目录格式异常")
        prop = r.byte()
    if prop == K_SUBSTREAMS:
        streams = [1] * len(info["folders"])
        prop = r.byte()
        if prop == K_NUM_UNPACK_STREAM:
            streams = [r.number() for _ in info["folders"]]
            prop = r.byte()
        if prop == K_SIZE:
            for n in streams:
                for _ in range(max(n - 1, 0)):
                    r.number()
            prop = r.byte()
        if prop == K_CRC:
            _skip_digests(r, sum(streams))
            prop = r.byte()
        if prop != K_END:
            raise ArchiveUnreadable("7z 目录格式异常")
        prop = r.byte()
    if prop != K_END:
        raise ArchiveUnreadable("7z 目录格式异常")
    return info


def _decode_header(fh, info: dict) -> bytes:
    if len(info["folders"]) != 1 or len(info["folders"][0]["coders"]) != 1 or not info["pack_sizes"]:
        raise ArchiveUnreadable("不支持的 7z 目录压缩方式")
    coder_id, props = info["folders"][0]["coders"][0]
    size = info["unpack_sizes"][0]
    fh.seek(32 + info["pack_pos"])
    packed = fh.read(info["pack_sizes"][0])
    if coder_id == CODER_AES:
        raise ArchiveUnreadable("文件名已加密，需要密码才能检查；请用 7-Zip 打开后手动核对")
    if coder_id == CODER_COPY:
        return packed[:size]
    if coder_id == CODER_LZMA and len(props) == 5:
        d = props[0]
        filt = {"id": lzma.FILTER_LZMA1, "dict_size": struct.unpack("<I", props[1:5])[0],
                "lc": d % 9, "lp": (d // 9) % 5, "pb": d // 45}
    elif coder_id == CODER_LZMA2 and len(props) == 1:
        p = props[0]
        filt = {"id": lzma.FILTER_LZMA2, "dict_size": 0xFFFFFFFF if p >= 40 else (2 | (p & 1)) << (p // 2 + 11)}
    else:
        raise ArchiveUnreadable("不支持的 7z 目录压缩方式")
    try:
        out = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[filt]).decompress(packed, max_length=size)
    except lzma.LZMAError as exc:
        raise ArchiveUnreadable("7z 目录解压失败，文件可能已损坏") from exc
    if len(out) != size:
        raise ArchiveUnreadable("7z 目录长度不符，文件可能已损坏")
    return out


def _read_names(header: bytes) -> list[str]:
    r = _Reader(header)
    if r.byte() != K_HEADER:
        raise ArchiveUnreadable("7z 目录格式异常")
    prop = r.byte()
    if prop == K_ARCHIVE_PROPS:
        while r.byte() != K_END:
            r.take(r.number())
        prop = r.byte()
    if prop == K_ADDITIONAL_STREAMS:
        _read_streams_info(r)
        prop = r.byte()
    if prop == K_MAIN_STREAMS:
        _read_streams_info(r)
        prop = r.byte()
    if prop == K_END:
        return []
    if prop != K_FILES:
        raise ArchiveUnreadable("7z 目录格式异常")
    count, names = r.number(), []
    while True:
        kind = r.number()
        if kind == K_END:
            break
        body = r.take(r.number())
        if kind == K_NAME:
            if not body or body[0]:
                raise ArchiveUnreadable("不支持外部存放的 7z 文件名")
            names = body[1:].decode("utf-16-le", errors="replace").split("\x00")[:count]
    return names


def list_7z_names(path: str | Path) -> list[str]:
    """Return member names of a .7z archive by parsing its directory only (no extraction)."""
    with open(path, "rb") as fh:
        start = fh.read(32)
        if len(start) < 32 or start[:6] != _7Z_SIGNATURE:
            raise ArchiveUnreadable("不是有效的 7z 文件")
        offset, size = struct.unpack("<QQ", start[12:28])
        if size == 0:
            return []
        fh.seek(32 + offset)
        header = fh.read(size)
        if len(header) != size:
            raise ArchiveUnreadable("7z 文件不完整")
        for _ in range(4):
            if header[:1] != bytes([K_ENCODED_HEADER]):
                return _read_names(header)
            r = _Reader(header)
            r.byte()
            header = _decode_header(fh, _read_streams_info(r))
        raise ArchiveUnreadable("7z 目录嵌套过深")


# ---------------------------------------------------------------- archive checks

def list_archive_names(path: str | Path) -> list[str]:
    """List member names of a zip / 7z / tar archive. Nested zips inside a zip are listed as `outer -> inner`."""
    p = Path(path)
    if not p.is_file():
        raise ArchiveUnreadable("找不到该文件")
    with open(p, "rb") as fh:
        magic = fh.read(6)
    if magic == _7Z_SIGNATURE:
        return list_7z_names(p)
    if zipfile.is_zipfile(p):
        names: list[str] = []
        try:
            with zipfile.ZipFile(p) as zf:
                for info in zf.infolist():
                    names.append(info.filename)
                    if info.filename.lower().endswith(".zip") and not info.is_dir():
                        try:
                            with zipfile.ZipFile(io.BytesIO(zf.read(info))) as inner:
                                names.extend(f"{info.filename} -> {n}" for n in inner.namelist())
                        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
                            continue
        except zipfile.BadZipFile as exc:
            raise ArchiveUnreadable("zip 文件已损坏") from exc
        return names
    if tarfile.is_tarfile(p):
        try:
            with tarfile.open(p) as tf:
                return tf.getnames()
        except tarfile.TarError as exc:
            raise ArchiveUnreadable("tar 文件已损坏") from exc
    raise ArchiveUnreadable("只支持检查 zip、7z 和 tar 归档")


def forbidden_names(names) -> list[str]:
    """Names (as stored in the archive) that match the credential deny list."""
    hits = []
    for name in names:
        member = name.rsplit(" -> ", 1)[-1]
        if artifact_guard.secret_violation(member):
            hits.append(name)
    return hits


def check_archive(path: str | Path) -> list[str]:
    return forbidden_names(list_archive_names(path))


# ---------------------------------------------------------------- building

def _git(*args: str, repo: Path = ROOT) -> bytes:
    proc = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=str(repo), capture_output=True)
    if proc.returncode:
        raise RuntimeError(f"git {args[0]} 失败: " + proc.stderr.decode("utf-8", "replace").strip()[-400:])
    return proc.stdout


def tracked_violations(repo: Path = ROOT) -> list[str]:
    """Git-tracked files that hit the credential deny list (should always be empty)."""
    names = _git("ls-files", "-z", repo=repo).decode("utf-8").split("\0")
    return forbidden_names(n for n in names if n)


def build_source_archive(repo: Path = ROOT, ref: str = "HEAD") -> tuple[bytes, list[str], list[str]]:
    """Return (zip bytes, kept names, violations). Bytes are empty when any violation is found."""
    raw = _git("archive", "--format=zip", ref, repo=repo)
    violations: list[str] = []
    kept: list[str] = []
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            rel = artifact_guard.normalize_relpath(info.filename)
            if not rel or info.is_dir():
                continue
            reason = artifact_guard.is_sensitive_path(rel)
            if reason:
                violations.append(reason)
                continue
            parts = rel.split("/")
            allowed = (parts[0] in artifact_guard.ALLOWED_ARCHIVE_ROOT_FILES if len(parts) == 1
                       else parts[0] in artifact_guard.ALLOWED_ARCHIVE_TOP_DIRS)
            if allowed:
                dst.writestr(info, src.read(info.filename))
                kept.append(rel)
    if violations:
        return b"", kept, violations
    payload = out.getvalue()
    second = artifact_guard.scan_zip_bytes(
        payload,
        allowed_top_dirs=artifact_guard.ALLOWED_ARCHIVE_TOP_DIRS,
        allowed_root_files=artifact_guard.ALLOWED_ARCHIVE_ROOT_FILES,
    )
    return (b"" if second else payload), kept, second


def _write_atomic(output: Path, payload: bytes) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(output.parent), prefix=".source-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
        os.replace(tmp, output)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", nargs="+", metavar="ARCHIVE", help="检查已有 zip / 7z / tar 中是否含禁止文件")
    parser.add_argument("--ref", default="HEAD", help="要打包的 git 提交（默认 HEAD）")
    parser.add_argument("-o", "--output", type=Path, help="输出路径（默认 dist/TeamAgent-source-<提交>.zip）")
    args = parser.parse_args(argv)

    if args.check:
        status, found = 0, False
        for path in args.check:
            try:
                hits = check_archive(path)
            except (ArchiveUnreadable, OSError) as exc:
                print(f"[无法检查] {path}: {exc}", file=sys.stderr)
                status = max(status, 2)
                continue
            if hits:
                print(f"[禁止] {path} 含 {len(hits)} 个凭据类文件，不能外发：")
                for name in hits:
                    print(f"  - {name}")
                status, found = max(status, 1), True
            else:
                print(f"[通过] {path}")
        if found:
            print("处理办法：删除该归档或移到不会外传的位置，并轮换其中仍有效的密码和 Key；"
                  "重新分发请用 python deploy/make_source_archive.py 生成。")
        return status

    try:
        tracked = tracked_violations()
        payload, kept, violations = build_source_archive(ref=args.ref)
    except RuntimeError as exc:
        print(f"[失败] {exc}", file=sys.stderr)
        return 2
    violations = sorted(set(violations) | {f"git 已跟踪凭据文件: {n}" for n in tracked})
    if violations:
        print("[失败] 源码中含禁止文件，未生成归档：", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        print("处理办法：git rm --cached 这些文件并提交，再重新运行。", file=sys.stderr)
        return 1
    commit = _git("rev-parse", "--short", args.ref).decode().strip()
    output = args.output or ROOT / "dist" / f"TeamAgent-source-{commit}.zip"
    _write_atomic(output, payload)
    hits = check_archive(output)
    if hits:
        output.unlink()
        print("[失败] 复检命中禁止文件，已删除输出：\n" + "\n".join(f"  - {h}" for h in hits), file=sys.stderr)
        return 1
    if _git("status", "--porcelain", "--untracked-files=no").strip() and args.ref == "HEAD":
        print("[提示] 工作区有未提交改动，归档只包含已提交的内容。")
    print(f"[完成] {output}  提交 {commit}，{len(kept)} 个文件，已复检通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
