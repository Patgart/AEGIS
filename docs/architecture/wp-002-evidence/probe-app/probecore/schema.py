# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE - not product code.
# Live schema inspection used by schema_state and release_gate (F-011). Reads only catalogs and
# django_migrations, so it runs with the runtime role.
import hashlib
import json

from django.db import connection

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


def table_fingerprints() -> dict[str, str]:
    rows: dict[str, list[str]] = {}
    with connection.cursor() as cur:
        cur.execute(TABLE_SHAPE)
        for table, item in cur.fetchall():
            rows.setdefault(table, []).append(item)
    return {t: hashlib.sha256("\n".join(sorted(v)).encode()).hexdigest() for t, v in sorted(rows.items())}


def applied_migrations() -> list[str]:
    with connection.cursor() as cur:
        cur.execute("SELECT to_regclass('django_migrations') IS NOT NULL")
        if not cur.fetchone()[0]:
            return []
        cur.execute("SELECT app || '.' || name FROM django_migrations ORDER BY app, name")
        return [r[0] for r in cur.fetchall()]


def state(release: str) -> dict:
    with connection.cursor() as cur:
        cur.execute("SELECT current_database(), current_schema()")
        db, schema = cur.fetchone()
    return {"release": release, "database": db, "schema": schema,
            "applied": applied_migrations(), "tables": table_fingerprints()}


def dumps(obj) -> str:
    return json.dumps(obj, indent=1, sort_keys=True)
