# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE - not product code.
# Live database inspection used by schema_state and release_gate (F-011, F-014). Reads catalogs,
# django_migrations, the migration integrity table, the installer's aegis_ops tables and the
# recorded business tables, so it runs with the runtime role.
import hashlib
import importlib
import json

from django.db import connection
from django.db.migrations.loader import MigrationLoader

INTEGRITY_TABLE = "aegis_migration_integrity"

TABLE_SHAPE = """
SELECT c.relname, 'col ' || a.attname || ' ' || format_type(a.atttypid, a.atttypmod) || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped
UNION ALL
SELECT c.relname, 'con ' || pg_get_constraintdef(k.oid)
  FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = current_schema()
UNION ALL
SELECT tablename, 'idx ' || regexp_replace(indexdef, '^.* USING ', '') FROM pg_indexes WHERE schemaname = current_schema()
"""


def _one(sql, params=None):
    with connection.cursor() as cur:
        cur.execute(sql, params or [])
        row = cur.fetchone()
    return row[0] if row else None


def table_fingerprints() -> dict[str, str]:
    rows: dict[str, list[str]] = {}
    with connection.cursor() as cur:
        cur.execute(TABLE_SHAPE)
        for table, item in cur.fetchall():
            rows.setdefault(table, []).append(item)
    return {t: hashlib.sha256("\n".join(sorted(v)).encode()).hexdigest() for t, v in sorted(rows.items())}


def data_fingerprints(tables) -> dict[str, dict]:
    """Row count and an order-independent content digest per table (full scan; probe scale)."""
    out = {}
    with connection.cursor() as cur:
        for t in sorted(tables):
            q = connection.ops.quote_name(t)
            cur.execute(f"SELECT count(*), coalesce(md5(string_agg(r::text, E'\\n' ORDER BY r::text)), '') FROM {q} r")
            n, digest = cur.fetchone()
            out[t] = {"rows": n, "md5": digest}
    return out


def applied_migrations() -> list[str]:
    if not _one("SELECT to_regclass('django_migrations') IS NOT NULL"):
        return []
    with connection.cursor() as cur:
        cur.execute("SELECT app || '.' || name FROM django_migrations ORDER BY app, name")
        return [r[0] for r in cur.fetchall()]


def integrity_rows() -> dict[str, str]:
    if not _one("SELECT to_regclass(%s) IS NOT NULL", [INTEGRITY_TABLE]):
        return {}
    with connection.cursor() as cur:
        cur.execute(f"SELECT app || '.' || name, sha256 FROM {INTEGRITY_TABLE} ORDER BY 1")
        return dict(cur.fetchall())


def artifact_migrations() -> dict[str, str]:
    """SHA-256 of every migration file of this image's release (the artifact's migration set)."""
    loader = MigrationLoader(None, ignore_no_migrations=True)
    out = {}
    for (app, name), mig in loader.disk_migrations.items():
        path = importlib.import_module(mig.__module__).__file__
        with open(path, "rb") as f:
            out[f"{app}.{name}"] = hashlib.sha256(f.read()).hexdigest()
    return dict(sorted(out.items()))


def identity() -> dict:
    """Where this connection points: installation, database and the installer's update marker."""
    ident = {"database": _one("SELECT current_database()"), "schema": _one("SELECT current_schema()"),
             "database_oid": _one("SELECT oid::bigint FROM pg_database WHERE datname = current_database()"),
             "installation_id": None, "update_id": None, "recovery": []}
    if _one("SELECT to_regclass('aegis_ops.installation') IS NOT NULL"):
        ident["installation_id"] = str(_one("SELECT installation_id FROM aegis_ops.installation"))
        ident["update_id"] = _one("SELECT update_id::text FROM aegis_ops.update_marker ORDER BY created_at DESC LIMIT 1")
        with connection.cursor() as cur:
            cur.execute("SELECT update_id::text, dump_sha256 FROM aegis_ops.recovery ORDER BY restored_at")
            ident["recovery"] = [{"update_id": u, "dump_sha256": d} for u, d in cur.fetchall()]
    return ident


def state(release: str) -> dict:
    tables = table_fingerprints()
    return {"release": release, "identity": identity(), "applied": applied_migrations(),
            "integrity": integrity_rows(), "tables": tables, "data": data_fingerprints(tables)}


def dumps(obj) -> str:
    return json.dumps(obj, indent=1, sort_keys=True)
