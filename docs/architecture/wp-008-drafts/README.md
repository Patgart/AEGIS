# WP-008 drafts (PO-047): documents for the shared slot

Not in the product and not merged. Each file is a draft against the base 46be153 and is changed
only when the slot passes to WP-008.

| File | What it is | Integration step |
|---|---|---|
| `0001_background_jobs.py` | Migration N: the runner tables from `backend/jobs/schema.sql` and the grants for `aegis_app`, with a reverse | Location, number and dependency on the WP-006 migration are set at integration |
| `compose.aegis-worker.draft.yaml` | The `aegis-worker` service (worker and scheduler), for `deploy/bundle/compose.yaml` | Merged under the existing anchors at the slot; limits and the DSN helper set then |

Audit names for the runner, from the WP-006 list (DEC-096): `job-cancelled` for a cancellation that
ends a job, and `schedule-changed` for a change to a schedule. Both carry the outcome column for
refusals (PO-039). Retention is 30 days (PO-044).
