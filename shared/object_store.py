"""Tenant-scoped, SHA-256-addressed objects for the Hub and migration tools."""

import hashlib
import io
import os
import re
import shutil
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from typing import BinaryIO


class ObjectUnavailable(OSError):
    """A referenced object could not be retrieved or verified."""


def object_key(team: str, project: str, kind: str, digest: str) -> str:
    if kind not in ("repository", "assets", "repro") or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Invalid object kind or SHA-256")
    if not re.fullmatch(r"default|legacy|[a-f0-9]{32}", team) or not re.fullmatch(
        r"default|[a-f0-9]{32}", project
    ):
        raise ValueError("Invalid object tenant")
    return f"v4/{team}/{project}/{kind}/{digest[:2]}/{digest}"


class DirectoryBackend:
    def __init__(self, root: Path):
        self.root = root

    def open(self, key: str) -> BinaryIO:
        return self.root.joinpath(*key.split("/")).open("rb")

    def put(self, key: str, source: BinaryIO, size: int) -> None:
        destination = self.root.joinpath(*key.split("/"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
            temp = Path(output.name)
            try:
                shutil.copyfileobj(source, output, 1 << 20)
                output.flush()
                os.fsync(output.fileno())
                output.close()
                os.replace(temp, destination)
            finally:
                output.close()
                temp.unlink(missing_ok=True)


class S3Backend:
    def __init__(self, bucket: str, endpoint: str | None):
        import boto3
        from botocore.config import Config

        self.bucket = bucket
        self.client = boto3.client(
            "s3", endpoint_url=endpoint,
            config=Config(s3={"addressing_style": "path"} if endpoint else None),
        )

    def open(self, key: str) -> BinaryIO:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"]

    def put(self, key: str, source: BinaryIO, size: int) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=source, ContentLength=size)


class OssBackend:
    def __init__(self, bucket: str, endpoint: str):
        import oss2

        auth = oss2.Auth(os.environ["OSS_ACCESS_KEY_ID"], os.environ["OSS_ACCESS_KEY_SECRET"])
        self.bucket = oss2.Bucket(auth, endpoint, bucket)

    def open(self, key: str) -> BinaryIO:
        return self.bucket.get_object(key)

    def put(self, key: str, source: BinaryIO, size: int) -> None:
        self.bucket.put_object(key, source, headers={"Content-Length": str(size)})


class ObjectStore:
    def __init__(self, backend: DirectoryBackend | S3Backend | OssBackend):
        self.backend = backend

    def put(self, key: str, source: BinaryIO, *, digest: str, size: int) -> None:
        # Validate the exact stream before publishing it under a content-addressed key.
        offset = source.tell()
        h = hashlib.sha256()
        while chunk := source.read(1 << 20):
            h.update(chunk)
        if h.hexdigest() != digest or source.tell() - offset != size or key.rsplit("/", 1)[-1] != digest:
            raise ObjectUnavailable("Object payload does not match its SHA-256 or size")
        source.seek(offset)
        try:
            self.backend.put(key, source, size)
        except Exception as exc:
            raise ObjectUnavailable("Object could not be written") from exc

    def put_bytes(self, key: str, payload: bytes, digest: str) -> None:
        self.put(key, io.BytesIO(payload), digest=digest, size=len(payload))

    @contextmanager
    def open_verified(self, key: str, digest: str, size: int | None = None):
        with tempfile.SpooledTemporaryFile(max_size=4 << 20) as result:
            try:
                h = hashlib.sha256()
                with closing(self.backend.open(key)) as source:
                    while chunk := source.read(1 << 20):
                        h.update(chunk)
                        result.write(chunk)
                        if size is not None and result.tell() > size:
                            raise ObjectUnavailable("Object exceeds its recorded size")
                if h.hexdigest() != digest or (size is not None and result.tell() != size):
                    raise ObjectUnavailable("Object does not match its recorded SHA-256 or size")
            except ObjectUnavailable:
                raise
            except Exception as exc:
                raise ObjectUnavailable("Object could not be read") from exc
            result.seek(0)
            yield result


def configured_store() -> ObjectStore | None:
    backend = os.environ.get("TEAMAGENT_OBJECT_BACKEND", "").lower().strip()
    if not backend:
        return None
    if backend == "fs":
        return ObjectStore(DirectoryBackend(Path(os.environ["TEAMAGENT_OBJECT_DIRECTORY"]).resolve()))
    if backend in ("s3", "minio"):
        endpoint = os.environ.get("TEAMAGENT_OBJECT_ENDPOINT")
        if backend == "minio" and not endpoint:
            raise ValueError("MinIO requires TEAMAGENT_OBJECT_ENDPOINT")
        return ObjectStore(S3Backend(os.environ["TEAMAGENT_OBJECT_BUCKET"], endpoint))
    if backend == "oss":
        return ObjectStore(OssBackend(os.environ["TEAMAGENT_OBJECT_BUCKET"], os.environ["TEAMAGENT_OBJECT_ENDPOINT"]))
    raise ValueError("TEAMAGENT_OBJECT_BACKEND must be fs, s3, minio or oss")
