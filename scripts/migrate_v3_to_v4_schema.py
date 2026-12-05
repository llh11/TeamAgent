"""Stage and reconcile a v3 MySQL clone in an isolated v4 database.

The source is read-only from this tool. Rollback verifies the shadow data,
removes the imported rows and retains source tables and immutable objects.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from contextlib import closing
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shared.mysql_backend import schema_name
from shared.object_store import configured_store, object_key

MASK = (1 << 256) - 1
TENANT_ID = re.compile(r"legacy|[a-f0-9]{32}")
PROJECT_ID = re.compile(r"default|[a-f0-9]{32}")
REPO_TABLES = {"files", "file_history"}
RESERVED = {"team_id", "project_id", "v4_import_id", "v4_row_number", "v4_object_sha256", "v4_legacy_key"}


@dataclass(frozen=True)
class Scope:
    domain: str
    team: str = "legacy"
    project: str = "default"

    def key(self) -> tuple[str, str]:
        return self.team, self.project


def inventory(conn, hub: Path, relay: Path | None, extra: Path | None):
    names = set(sa.inspect(conn).get_table_names())
    scopes = {}
    kinds = ("hub", "forge_project", "forge_team")
    logical_paths = ("hub.sqlite3", "forge.sqlite3", "forge-team.sqlite3")

    def add(root, relative, scope):
        scopes[schema_name(root / relative, root)] = scope

    for domain, path in (
        ("accounts", "accounts.sqlite3"), ("site", "site-stats.sqlite3"),
        ("forge_network", "experience-network.sqlite3"),
    ):
        add(hub, Path(path), Scope(domain))
    if relay:
        add(relay, Path("billing-outbox.sqlite3"), Scope("relay"))
    team_table = f"{schema_name(hub / 'accounts.sqlite3', hub)}__teams"
    teams = {"legacy"}
    if team_table in names:
        src = sa.Table(team_table, sa.MetaData(), autoload_with=conn)
        teams.update(conn.scalars(sa.select(src.c.id)))
    for team in sorted(teams):
        if not TENANT_ID.fullmatch(team):
            raise ValueError(f"Invalid team id in registry: {team}")
        relative = Path() if team == "legacy" else Path("teams", team)
        for domain, path in zip(kinds, logical_paths):
            add(hub, relative / path, Scope(domain, team))
        projects_table = f"{schema_name(hub / relative / 'hub.sqlite3', hub)}__projects"
        if projects_table not in names:
            continue
        projects = sa.Table(projects_table, sa.MetaData(), autoload_with=conn)
        for project in conn.scalars(sa.select(projects.c.id)):
            if not PROJECT_ID.fullmatch(project) or project == "default":
                raise ValueError(f"Invalid project id in registry: {project}")
            project_path = relative / "projects" / project
            add(hub, project_path / "hub.sqlite3", Scope("hub", team, project))
            add(hub, project_path / "forge.sqlite3", Scope("forge_project", team, project))
    if extra:
        for prefix, scope in json.loads(extra.read_text(encoding="utf-8")).items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{16,28}", prefix):
                raise ValueError(f"Invalid prefix in namespace mapping: {prefix}")
            alias = Scope(**scope)
            if (alias.domain not in {"hub", "accounts", "site", "relay", "forge_project", "forge_team", "forge_network"}
                    or not TENANT_ID.fullmatch(alias.team) or not PROJECT_ID.fullmatch(alias.project)):
                raise ValueError(f"Invalid scope in namespace mapping: {prefix}")
            if prefix in scopes and scopes[prefix] != alias:
                raise ValueError(f"Cannot remap a known namespace: {prefix}")
            scopes[prefix] = alias

    out = {}
    for name in sorted(names):
        if "__" not in name:
            continue
        prefix, logical = name.split("__", 1)
        if prefix not in scopes:
            raise ValueError(f"Unknown source namespace: {prefix}. Supply an explicit namespace mapping.")
        scope = scopes[prefix]
        dest = logical if scope.domain == "hub" else f"{scope.domain}_{logical}"
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,62}", dest):
            raise ValueError(f"Invalid destination table name: {dest}")
        out[name] = (dest, logical, scope)
    if not out:
        raise ValueError("No v3 prefix tables found")
    return out


def field(name):
    return f"v3_{name}" if name in RESERVED else name


def encode(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"binary_sha256": hashlib.sha256(value).hexdigest(), "bytes": len(value)}
    if isinstance(value, (date, time, Decimal)):
        return {"type": type(value).__name__, "value": str(value)}
    raise TypeError(f"Cannot reconcile {type(value).__name__}")


def digest_rows(rows):
    count, value = 0, 0
    for row in rows:
        encoded = json.dumps(dict(row), sort_keys=True, separators=(",", ":"), default=encode, allow_nan=False)
        value = (value + int(hashlib.sha256(encoded.encode()).hexdigest(), 16)) & MASK
        count += 1
    return {"rows": count, "sha256_sum": f"{value:064x}"}


def prepare_schema(conn, source_tables, entries):
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).with_name("v4_migrations")))
    cfg.attributes["connection"] = conn
    command.upgrade(cfg, "head")
    operations = Operations(MigrationContext.configure(conn))
    existing = set(sa.inspect(conn).get_table_names())
    grouped = {}
    for name, (dest, logical, _) in entries.items():
        grouped.setdefault((dest, logical), []).append(source_tables[name])
    for (dest, logical), sources in grouped.items():
        if dest in existing:
            continue
        columns = {}
        for src in sources:
            for col in src.columns:
                if logical in REPO_TABLES and col.name == "content":
                    continue
                old = columns.setdefault(col.name, col.type)
                if str(old) != str(col.type):
                    raise ValueError(f"Incompatible column types for {dest}.{col.name}")
        pk_columns = {tuple(col.name for col in src.primary_key) for src in sources}
        if len(pk_columns) != 1:
            raise ValueError(f"Incompatible primary keys for {dest}")
        pk = pk_columns.pop()
        # Older composite VARCHAR keys can fill InnoDB's 3072 bytes before
        # the two tenant columns are added. Keep their original values and
        # use a compact deterministic key for these tables.
        wide = 256 + sum((getattr(columns[col], "length", None) or 8) * 4 for col in pk) > 3072
        scoped = [
            sa.Column("team_id", sa.String(32), nullable=False),
            sa.Column("project_id", sa.String(32), nullable=False),
            sa.Column("v4_import_id", sa.String(64), nullable=False),
        ]
        if not pk:
            scoped.append(sa.Column("v4_row_number", sa.BigInteger, nullable=False))
        if wide:
            scoped.append(sa.Column("v4_legacy_key", sa.BINARY(32), nullable=False))
        if logical in REPO_TABLES:
            scoped.append(sa.Column("v4_object_sha256", sa.String(64)))
        mapped = [sa.Column(field(name), typ, nullable=name not in pk, autoincrement=False)
                  for name, typ in columns.items()]
        if len({c.name for c in scoped + mapped}) != len(scoped + mapped):
            raise ValueError(f"Reserved column name collision in {dest}")
        operations.create_table(
            dest, *scoped, *mapped,
            sa.PrimaryKeyConstraint(
                "team_id", "project_id", *(("v4_legacy_key",) if wide else tuple(map(field, pk)) or ("v4_row_number",)),
            ),
            mysql_engine="InnoDB", mysql_row_format="DYNAMIC",
        )
        operations.create_index("ix_v4_import", dest, ["v4_import_id", "team_id", "project_id"])


def source_identity(conn):
    return tuple(conn.execute(sa.text("SELECT @@server_uuid, DATABASE()")).one())


def asset_path(hub, scope, digest):
    team = hub if scope.team == "legacy" else hub / "teams" / scope.team
    return team / "assets" / digest[:2] / digest


def copy_objects(row, logical, scope, hub, backend, upload):
    if logical in REPO_TABLES and row.get("content") is not None:
        if backend is None:
            raise ValueError("Repository BLOBs require an object store")
        payload = bytes(row["content"])
        digest = hashlib.sha256(payload).hexdigest()
        if row.get("sha") and row["sha"].lower() != digest:
            raise ValueError(f"Repository SHA-256 mismatch for {row['path']} at revision {row['rev']}")
        key = object_key(*scope.key(), "repository", digest)
        if upload:
            backend.put_bytes(key, payload, digest)
        return digest
    if logical == "assets" and not row.get("deleted"):
        if backend is None:
            raise ValueError("Attachments require an object store")
        digest, size = row["sha"], int(row["size"])
        key = object_key(scope.team, "default", "assets", digest)
        if upload:
            with asset_path(hub, scope, digest).open("rb") as source:
                backend.put(key, source, digest=digest, size=size)
        with backend.open_verified(key, digest, size):
            pass
    return None


def read_target(conn, target, source, logical, scope, run_id, backend):
    rows = conn.execution_options(stream_results=True).execute(
        sa.select(target).where(
            target.c.team_id == scope.team, target.c.project_id == scope.project,
        )
    ).mappings()
    try:
        for row in rows:
            if row["v4_import_id"] != run_id:
                raise ValueError(f"Unrecognized rows in target scope {target.name}/{scope.key()}")
            restored = {}
            for column in source.columns:
                name = column.name
                if logical in REPO_TABLES and name == "content":
                    digest = row["v4_object_sha256"]
                    if digest is None:
                        restored[name] = None
                    else:
                        key = object_key(*scope.key(), "repository", digest)
                        with backend.open_verified(key, digest) as blob:
                            restored[name] = blob.read()
                else:
                    restored[name] = row[field(name)]
            if logical == "assets" and not restored.get("deleted"):
                copy_objects(restored, logical, scope, None, backend, False)
            yield restored
    finally:
        rows.close()


def stage_rows(rows, target, src, dst, logical, scope, run_id, hub, backend):
    batch = []
    insert = dst.insert()
    fields = dst.columns.keys()
    for ordinal, row in enumerate(rows, 1):
        item = dict.fromkeys(fields)
        item.update(team_id=scope.team, project_id=scope.project, v4_import_id=run_id)
        if "v4_row_number" in fields:
            item["v4_row_number"] = ordinal
        if "v4_legacy_key" in fields:
            key = json.dumps([row[col.name] for col in src.primary_key], default=encode, ensure_ascii=False)
            item["v4_legacy_key"] = hashlib.sha256(key.encode()).digest()
        for col in src.columns:
            if logical not in REPO_TABLES or col.name != "content":
                item[field(col.name)] = row[col.name]
        digest = copy_objects(row, logical, scope, hub, backend, True)
        if logical in REPO_TABLES:
            item["v4_object_sha256"] = digest
        batch.append(item)
        if len(batch) >= 128:
            target.execute(insert, batch)
            batch.clear()
        yield row
    if batch:
        target.execute(insert, batch)


def migrate(source, target, *, hub, relay=None, mappings=None, action="plan", backend=None):
    entries = inventory(source, hub, relay, mappings)
    src_tables = {name: sa.Table(name, sa.MetaData(), autoload_with=source) for name in entries}
    src_id, dst_id = source_identity(source), source_identity(target)
    if src_id == dst_id:
        raise ValueError("Use a separate shadow database, never the v3 source")
    scopes = [(dest, scope.key()) for dest, _, scope in entries.values()]
    if len(set(scopes)) != len(scopes):
        raise ValueError("Multiple source tables resolve to the same destination scope")
    if action == "plan":
        return [{"from": name, "to": dest, "team_id": scope.team, "project_id": scope.project,
                 **digest_rows(source.execution_options(stream_results=True).execute(sa.select(src_tables[name])).mappings())}
                for name, (dest, _, scope) in entries.items()]

    if action == "apply":
        prepare_schema(target, src_tables, entries)
        target.commit()
    target_tables = {name: sa.Table(name, sa.MetaData(), autoload_with=target)
                     for name in {dest for dest, _, _ in entries.values()} | {"v4_migration_runs"}}
    control = target_tables["v4_migration_runs"]
    identity = json.dumps([src_id, sorted(entries)], separators=(",", ":")).encode()
    run_id = hashlib.sha256(identity).hexdigest()
    saved = target.scalar(sa.select(control.c.manifest).where(control.c.id == run_id))
    if saved is None and action != "apply":
        raise ValueError("No verified import exists for this source clone")
    if saved is None and target.scalar(sa.select(sa.func.count()).select_from(control)):
        raise ValueError("Shadow database already belongs to another migration")

    report = []
    for name, (dest, logical, scope) in entries.items():
        src, dst = src_tables[name], target_tables[dest]
        actual_rows = source.execution_options(stream_results=True).execute(sa.select(src)).mappings()
        with closing(actual_rows):
            before = digest_rows(
                stage_rows(actual_rows, target, src, dst, logical, scope, run_id, hub, backend)
                if saved is None else actual_rows
            )
        after = digest_rows(read_target(target, dst, src, logical, scope, run_id, backend))
        if before != after:
            raise ValueError(f"Reconciliation failed for {name}: {before} != {after}")
        report.append({"from": name, "to": dest, "team_id": scope.team, "project_id": scope.project, **before})

    manifest = {"run_id": run_id, "tables": report}
    if saved is not None and saved != manifest:
        raise ValueError("Live contents differ from the previously verified migration manifest")
    if action == "rollback":
        for dest in {dest for dest, _, _ in entries.values()}:
            t = target_tables[dest]
            target.execute(t.delete().where(t.c.v4_import_id == run_id))
        target.execute(control.delete().where(control.c.id == run_id))
    elif saved is None:
        target.execute(control.insert().values(id=run_id, manifest=manifest))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "apply", "verify", "rollback"))
    parser.add_argument("--hub-storage", type=Path, required=True)
    parser.add_argument("--relay-storage", type=Path)
    parser.add_argument("--namespace-map", type=Path)
    args = parser.parse_args()
    source_engine = sa.create_engine(os.environ["TEAMAGENT_V3_CLONE_URL"], isolation_level="REPEATABLE READ")
    target_engine = sa.create_engine(os.environ["TEAMAGENT_V4_SHADOW_URL"])
    with source_engine.connect() as source, target_engine.connect() as target:
        lock_name = "teamagent-v4:" + hashlib.sha256(str(source_identity(target)).encode()).hexdigest()[:48]
        lock = sa.text("SELECT GET_LOCK(:name, 15)")
        if target.scalar(lock, {"name": lock_name}) != 1:
            raise ValueError("Another migration holds the shadow database lock")
        try:
            result = migrate(
                source, target, hub=args.hub_storage, relay=args.relay_storage, mappings=args.namespace_map,
                action=args.action, backend=configured_store(),
            )
            target.commit()
        finally:
            # Also roll back uncommitted shadow rows before another process can take the lock.
            target.rollback()
            target.scalar(sa.text("SELECT RELEASE_LOCK(:name)"), {"name": lock_name})
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
