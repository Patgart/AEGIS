# SPDX-License-Identifier: AGPL-3.0-only
"""Live database inspection for the update record, the release gate and readiness (ADR-033).

Everything here reads catalogs, ``django_migrations``, the migration integrity table, the
installer-owned ``aegis_ops`` tables and the application tables, so it runs with the runtime
role. Nothing here writes.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
from pathlib import Path
from typing import Any

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader

INTEGRITY_TABLE = "aegis_migration_integrity"
# Written by the migration job by design; excluded from "changed content" comparisons.
META_TABLES = frozenset({"django_migrations", INTEGRITY_TABLE})

_TABLE_SHAPE = """
SELECT c.relname, 'col ' || a.attname || ' ' || format_type(a.atttypid, a.atttypmod)
       || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p') AND a.attnum > 0
   AND NOT a.attisdropped
UNION ALL
SELECT c.relname, 'con ' || pg_get_constraintdef(k.oid)
  FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = current_schema()
UNION ALL
SELECT tablename, 'idx ' || regexp_replace(indexdef, '^.* USING ', '')
  FROM pg_indexes WHERE schemaname = current_schema()
"""

# Ownership and privileges that a restore must reproduce before cutover: the database ACL,
# the three schemas, every relation in the application and installer schemas, and default
# privileges. Role names are stable across databases of one cluster; OIDs are not compared.
_ACL = """
SELECT 'database', '', pg_get_userbyid(datdba) || ' ' || coalesce(datacl::text, '')
  FROM pg_database WHERE datname = current_database()
UNION ALL
SELECT 'schema', nspname, pg_get_userbyid(nspowner) || ' ' || coalesce(nspacl::text, '')
  FROM pg_namespace WHERE nspname IN ('aegis', 'aegis_ops', 'public')
UNION ALL
SELECT 'relation', n.nspname || '.' || c.relname,
       c.relkind::text || ' ' || pg_get_userbyid(c.relowner) || ' ' || coalesce(c.relacl::text, '')
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname IN ('aegis', 'aegis_ops') AND c.relkind IN ('r', 'p', 'S', 'v', 'm')
UNION ALL
SELECT 'default',
       pg_get_userbyid(defaclrole) || ' ' || coalesce(defaclnamespace::regnamespace::text, ''),
       defaclobjtype::text || ' ' || defaclacl::text
  FROM pg_default_acl
"""


def _one(sql: str, params: list[Any] | None = None) -> Any:
    with connection.cursor() as cur:
        cur.execute(sql, params or [])
        row = cur.fetchone()
    return row[0] if row else None


def _exists(relation: str) -> bool:
    return bool(_one("SELECT to_regclass(%s) IS NOT NULL", [relation]))


# F-098 (PO-010): PostgreSQL does not deparse every CHECK constraint to a fixed point. Django's
# ``field IN (...)`` on a varchar column is stored as ``(col)::text = ANY ((ARRAY['a'::character
# varying, ...])::text[])``; pg_dump emits that text, and its restore stores the same condition as
# ``ANY (ARRAY[('a'::character varying)::text, ...])``, which deparses differently. Both forms are
# the same condition on the same column types, so the first is rewritten to the second (the form a
# restore produces and keeps) before fingerprinting. Nothing else is normalised: any other change
# of a constraint, a column, a type or an index still changes the fingerprint.
_VARCHAR_LITERAL = r"'(?:[^']|'')*'::character varying"
_VARCHAR_ARRAY_TO_TEXT = re.compile(
    rf"\(ARRAY\[((?:{_VARCHAR_LITERAL})(?:, {_VARCHAR_LITERAL})*)\]\)::text\[\]"
)
_VARCHAR_ELEMENT = re.compile(_VARCHAR_LITERAL)


def canonical_shape_item(item: str) -> str:
    """The restore-stable form of one shape item (only CHECK constraints are ever rewritten)."""
    if not item.startswith("con CHECK "):
        return item
    return _VARCHAR_ARRAY_TO_TEXT.sub(
        lambda m: (
            "ARRAY["
            + ", ".join(f"({e.group(0)})::text" for e in _VARCHAR_ELEMENT.finditer(m.group(1)))
            + "]"
        ),
        item,
    )


def table_fingerprints() -> dict[str, str]:
    rows: dict[str, list[str]] = {}
    with connection.cursor() as cur:
        cur.execute(_TABLE_SHAPE)
        for table, item in cur.fetchall():
            rows.setdefault(table, []).append(canonical_shape_item(item))
    return {
        t: hashlib.sha256("\n".join(sorted(v)).encode()).hexdigest()
        for t, v in sorted(rows.items())
    }


def data_fingerprints(tables: list[str]) -> dict[str, dict[str, Any]]:
    """Row count and an order-independent content digest per table (full scan)."""
    out: dict[str, dict[str, Any]] = {}
    with connection.cursor() as cur:
        for table in sorted(tables):
            q = connection.ops.quote_name(table)
            # The table name comes from the catalog and is quoted; no user input.
            agg = "count(*), coalesce(md5(string_agg(r::text, E'\\n' ORDER BY r::text)), '')"
            sql = f"SELECT {agg} FROM {q} r"  # noqa: S608
            cur.execute(sql)
            row = cur.fetchone()
            if row is None:  # pragma: no cover - an aggregate always returns one row
                raise RuntimeError(f"no fingerprint row for {table}")
            out[table] = {"rows": row[0], "md5": row[1]}
    return out


def acl_fingerprint() -> dict[str, str]:
    with connection.cursor() as cur:
        cur.execute(_ACL)
        return {f"{kind}:{name}": value for kind, name, value in sorted(cur.fetchall())}


def applied_migrations() -> list[str]:
    if not _exists("django_migrations"):
        return []
    with connection.cursor() as cur:
        cur.execute("SELECT app || '.' || name FROM django_migrations ORDER BY app, name")
        return [r[0] for r in cur.fetchall()]


def integrity_rows() -> dict[str, str]:
    if not _exists(INTEGRITY_TABLE):
        return {}
    with connection.cursor() as cur:
        cur.execute(f"SELECT app || '.' || name, sha256 FROM {INTEGRITY_TABLE} ORDER BY 1")  # noqa: S608
        return {k: v.strip() for k, v in cur.fetchall()}


def artifact_migrations() -> dict[str, str]:
    """SHA-256 of every migration file shipped in this image (no database access)."""
    loader = MigrationLoader(None, ignore_no_migrations=True)
    out: dict[str, str] = {}
    for (app, name), migration in loader.disk_migrations.items():
        path = importlib.import_module(migration.__module__).__file__
        if path is None:
            raise RuntimeError(f"migration {app}.{name} has no source file")
        out[f"{app}.{name}"] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return dict(sorted(out.items()))


def release_manifest() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(Path(settings.AEGIS_RELEASE_MANIFEST).read_text("utf-8"))
    return data


def artifact() -> dict[str, Any]:
    """This image's release: name, migration file hashes and the manifest's declarations."""
    manifest = release_manifest()
    return {
        "release": manifest["release"],
        "migrations": artifact_migrations(),
        "manifest_migrations": sorted(manifest["migrations"]),
        "expand_safe": sorted(manifest["expand_safe"]),
        "non_atomic": sorted(manifest["non_atomic"]),
    }


def pending_migrations() -> list[str]:
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    return [f"{m.app_label}.{m.name}" for m, _ in plan]


def identity() -> dict[str, Any]:
    """Where this connection points: installation, database and the installer's records."""
    ident: dict[str, Any] = {
        "database": _one("SELECT current_database()"),
        "schema": _one("SELECT current_schema()"),
        "database_oid": _one(
            "SELECT oid::bigint FROM pg_database WHERE datname = current_database()"
        ),
        "installation_id": None,
        "update": None,
        "recovery": [],
    }
    if not _exists("aegis_ops.installation"):
        return ident
    ident["installation_id"] = _one("SELECT installation_id::text FROM aegis_ops.installation")
    with connection.cursor() as cur:
        cur.execute(
            "SELECT update_id::text, record_sha256, outcome FROM aegis_ops.update_marker "
            "ORDER BY created_at DESC, update_id DESC LIMIT 1"
        )
        row = cur.fetchone()
        if row:
            ident["update"] = {"update_id": row[0], "record_sha256": row[1], "outcome": row[2]}
        cur.execute(
            "SELECT update_id::text, dump_sha256, record_sha256 FROM aegis_ops.recovery "
            "ORDER BY restored_at"
        )
        ident["recovery"] = [
            {"update_id": u, "dump_sha256": d, "record_sha256": r} for u, d, r in cur.fetchall()
        ]
    return ident


def live_state() -> dict[str, Any]:
    tables = table_fingerprints()
    return {
        "identity": identity(),
        "applied": applied_migrations(),
        "integrity": integrity_rows(),
        "tables": tables,
        "data": data_fingerprints(list(tables)),
        "acl": acl_fingerprint(),
    }


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=1, sort_keys=True)
