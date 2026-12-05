"""Verify the opt-in 4.0 boundaries through existing Hub entry points."""
import base64
import hashlib
import io
import json
import shutil
import subprocess
from pathlib import Path
import sys

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "hub")]
import test_release_330 as base
from shared.object_store import DirectoryBackend, ObjectStore, ObjectUnavailable, object_key


@pytest.fixture
def workspace():
    fixture = base.Release330AcceptanceTests("test_01_git_issue_bind_signoff_writeback_and_delivery_ledger")
    try:
        fixture.setUp()
        yield fixture
    finally:
        fixture.doCleanups()


def test_chunked_object_roundtrip_and_corruption(tmp_path):
    payload = b"content-addressed analysis result" * 90_000
    digest = hashlib.sha256(payload).hexdigest()
    key = object_key("legacy", "default", "repository", digest)
    backend = ObjectStore(DirectoryBackend(tmp_path))
    backend.put_bytes(key, payload, digest)
    with backend.open_verified(key, digest, len(payload)) as blob:
        assert blob.read() == payload
    with pytest.raises(ObjectUnavailable):
        backend.put_bytes(key, b"changed", digest)
    (tmp_path / key).write_bytes(b"corrupt")
    with pytest.raises(ObjectUnavailable):
        with backend.open_verified(key, digest):
            raise AssertionError("corrupt bytes must never reach the consumer")


def test_repository_and_attachment_api_keep_legacy_reads(workspace, monkeypatch, tmp_path):
    fixture = workspace
    author, token = fixture.owner, fixture.owner_tok
    def push(data, rev):
        response = fixture._api(author, "/api/repo/push", {"files": [
            {"path": "src/p.txt", "base_rev": rev, "content_b64": base64.b64encode(data).decode()},
        ]}, token)
        return response["accepted"][0]

    first = push(b"existing v3", 0)
    monkeypatch.setenv("TEAMAGENT_OBJECT_BACKEND", "fs")
    monkeypatch.setenv("TEAMAGENT_OBJECT_DIRECTORY", str(tmp_path))
    second = push(b"new v4", first["rev"])
    with base.store.team_scope(fixture.team_id), base.store.project_scope(fixture.project_id):
        import repo
        assert base.store.row("SELECT content FROM files WHERE path='src/p.txt'")["content"] is None
        rows = repo.delivery_files([first, second])
        assert [row["content"] for row in rows] == [b"existing v3", b"new v4"]
    result = fixture._api(author, "/api/repo/file?path=src/p.txt", token=token)
    assert base64.b64decode(result["file"]["content_b64"]) == b"new v4"
    headers = {"Authorization": f"Bearer {token}", "X-Project-ID": fixture.project_id}
    uploaded = author.post(
        "/api/assets", headers=headers,
        data={"scope": "project", "file": (io.BytesIO(b"verified data"), "data.txt")},
    )
    assert uploaded.status_code == 200
    aid = uploaded.get_json()["assets"][0]["id"]
    response = author.get(f"/api/assets/{aid}/file", headers=headers)
    assert response.data == b"verified data"


def test_project_auditor_cannot_write_and_cannot_escalate(workspace):
    fixture = workspace
    fixture._api(fixture.owner, "/api/enterprise/roles", {
        "member_id": fixture.worker_id, "role": "auditor",
    }, fixture.owner_tok)
    assert fixture._api(fixture.worker, "/api/enterprise/roles", token=fixture.worker_tok)["role"] == "auditor"
    fixture._api(fixture.worker, "/api/repo/push", {"files": []}, fixture.worker_tok, code=403)
    fixture._api(fixture.worker, "/api/enterprise/roles", {
        "member_id": fixture.worker_id, "role": "project_owner",
    }, fixture.worker_tok, code=403)
    assert fixture._api(fixture.worker, "/api/enterprise/roles", token=fixture.worker_tok, project="default")["role"] == "member"


def test_native_bare_mirror_keeps_scope_and_fast_forwards(workspace, monkeypatch, tmp_path):
    git = shutil.which("git")
    if not git:
        pytest.skip("native mirror requires the real git binary")
    fixture = workspace
    monkeypatch.setenv("TEAMAGENT_GIT_MIRROR_DIRECTORY", str(tmp_path))
    rev = 0
    heads = []
    for payload in (b"before", b"after"):
        push = fixture._api(fixture.owner, "/api/repo/push", {"files": [{
            "path": "src/mirror.txt", "base_rev": rev, "content_b64": base64.b64encode(payload).decode(),
        }]}, fixture.owner_tok)
        rev = push["accepted"][0]["rev"]
        mirror = fixture._api(fixture.owner, "/api/git/mirror-bare", {}, fixture.owner_tok)
        path = tmp_path / fixture.team_id / (fixture.project_id + ".git")
        heads.append(mirror["head_sha"])
        args = [git, "--git-dir", str(path)]
        assert subprocess.check_output(args + ["show", f"{heads[-1]}:src/mirror.txt"]) == payload
    assert subprocess.check_output(args + ["rev-parse", heads[-1] + "^"]).strip().decode() == heads[0]
    fixture._api(fixture.worker, "/api/git/mirror-bare", {}, fixture.worker_tok, code=403)


def test_signed_audit_and_project_owner_scope(workspace, monkeypatch, tmp_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    fixture = workspace
    key = Ed25519PrivateKey.generate()
    key_path = tmp_path / "audit.pem"
    key_path.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    monkeypatch.setenv("TEAMAGENT_AUDIT_SIGNING_KEY", str(key_path))
    fixture._api(fixture.owner, "/api/enterprise/roles", {
        "member_id": fixture.worker_id, "role": "project_owner",
    }, fixture.owner_tok)
    fixture._api(fixture.worker, "/api/projects/" + fixture.project_id, {"priority": 7}, fixture.worker_tok)
    fixture._api(fixture.worker, "/api/projects/" + fixture.project_id, {"state": "paused"}, fixture.worker_tok, code=400)
    fixture._api(fixture.worker, "/api/projects/default", {"priority": 7}, fixture.worker_tok, code=403)
    fixture._api(fixture.owner, "/api/enterprise/roles", {
        "member_id": fixture.worker_id, "role": "auditor",
    }, fixture.owner_tok)
    headers = {"Authorization": f"Bearer {fixture.worker_tok}", "X-Project-ID": fixture.project_id}
    result = fixture.worker.get("/api/enterprise/audit/export", headers=headers)
    assert result.status_code == 200
    doc = result.get_json()
    assert doc["payload"]["project_id"] == fixture.project_id and doc["payload"]["entries"]
    assert all(row["project"] == fixture.project_id for row in doc["payload"]["entries"])
    canonical = json.dumps(doc["payload"], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    key.public_key().verify(base64.b64decode(doc["signature"]), canonical)
