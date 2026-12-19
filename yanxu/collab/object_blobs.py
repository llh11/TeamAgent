"""Resolve file contents within the current team/project after existing authorization checks."""

from contextlib import contextmanager
from pathlib import Path

import store

from shared.object_store import ObjectUnavailable, configured_store, object_key


def write_repo(payload: bytes, digest: str, deleted: bool = False) -> bytes | None:
    backend = configured_store()
    if backend is None or deleted:
        return payload
    key = object_key(store.team_id(), store.project_id(), "repository", digest)
    backend.put_bytes(key, payload, digest)
    return None


def repo_content(row, digest: str | None = None) -> bytes:
    inline = row["content"]
    if inline is not None:
        return bytes(inline)
    digest = digest if digest is not None else row["sha"]
    if not digest:
        return b""
    backend = configured_store()
    if backend is None:
        raise ObjectUnavailable("Repository object storage is required for this revision")
    key = object_key(store.team_id(), store.project_id(), "repository", digest)
    with backend.open_verified(key, digest) as source:
        return source.read()


def write_asset(temp: Path, digest: str, size: int) -> bool:
    backend = configured_store()
    if backend is None:
        return False
    key = object_key(store.team_id(), "default", "assets", digest)
    with temp.open("rb") as source:
        backend.put(key, source, digest=digest, size=size)
    return True


@contextmanager
def open_asset(path: str, digest: str, size: int | None = None):
    legacy = Path(path)
    if legacy.is_file():
        with legacy.open("rb") as source:
            yield source
        return
    backend = configured_store()
    if backend is None:
        raise FileNotFoundError(path)
    key = object_key(store.team_id(), "default", "assets", digest)
    with backend.open_verified(key, digest, size) as source:
        yield source
