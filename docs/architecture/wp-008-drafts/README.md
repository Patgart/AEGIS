# WP-008 drafts (PO-047): documents for the shared slot

Not in the product and not merged. Each file is a draft against the base 46be153 and is changed
only when the slot passes to WP-008.

| File | What it is | Integration step |
|---|---|---|
| `0001_background_jobs.sql` | Migration N as SQL: the runner tables without `IF NOT EXISTS`, then the explicit least-privilege grants for `aegis_app` (the product's default privileges are revoked first) | Run by `aegis_migrator` in schema `aegis`; proven by `jobs_tests/test_migration_draft.py` |
| `0001_background_jobs.py` | Django wrapper of the SQL, irreversible (no `reverse_sql`) | Location, number and dependency on the WP-006 migration are set at integration |
| `compose.aegis-worker.draft.yaml` | The `aegis-worker` service (worker and scheduler), read-only root, `/tmp` as the only tmpfs, the start-up check and handlers as literal module paths | Merged under the existing anchors at the slot; limits and the DSN helper set then |

Proofs (PO-055): the migration runs as `aegis_migrator` in schema `aegis` with the product's default
privileges, and `aegis_app` then has exactly the rights listed (`test_migration_draft.py`). The entry
point runs in a `python:3.14-slim` container with `--read-only`, an empty `--tmpfs /tmp`, the
dependencies mounted read-only; it creates `/tmp/aegis-worker`, writes the health file, processes a
queued job and exits 0 on SIGTERM. That container run used the database superuser, not `aegis_app`.

Audit names for the runner, from the WP-006 list (DEC-096): `job-cancelled` for a cancellation that
ends a job, and `schedule-changed` for a change to a schedule. Both carry the outcome column for
refusals (PO-039). Retention is 30 days (PO-044).
