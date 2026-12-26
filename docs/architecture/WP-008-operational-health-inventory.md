<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-008: Operational health inventory (COORD-20261222-PO-010)

| Field | Value |
|---|---|
| Status | **Offline inventory** (DEV, 2026-12-22). Documentation and a local synthetic probe only. No product code, configuration, dependency or job runner was added. |
| Assignment | [COORD-20261222-PO-010](../../project/AGENT_COORDINATION.md), WP-008 part |
| Requirements | ADM-013 (health, readiness, worker and job status, integration health, storage metrics), ADM-014 (sanitised diagnostic bundles, Prometheus-compatible metrics), NFR-006, NFR-014 (structured, redacted logs, metrics, job health), SEC-003 (no credential leakage in logs and bundles), SEC-008 (bounded concurrency, queues, retries, timeouts) |
| Method | Reading of `backend/src/aegis`, `backend/identity`, `deploy/bundle`, `deploy/image` at the revision of this file, plus [failure_probe.py](wp-008-evidence/failure_probe.py), which runs the product's gunicorn command locally against an unreachable and a silent database ([log](wp-008-evidence/logs/failure-probe.txt)) |

## 1. What exists

| # | Control | Source | Behaviour | Tests |
|---|---|---|---|---|
| H-1 | Liveness `/livez` | `backend/src/aegis/ops/views.py` (`livez`), `urls.py` | `{"status":"alive"}`, no dependency | `tests/test_bootstrap.py`; deployment sections 37/38; probe F1 |
| H-2 | Readiness `/readyz` | `ops/views.py` (`readyz`), `ops/readiness.py` (`not_ready_reasons`) | 503 with reason names. The reasons are: no database; database unavailable (class name only); installation record missing; update open; pending migrations; migration mismatch | `test_bootstrap.py`; deployment sections 20–69; probes F2, F4 and F7 |
| H-3 | Identity readiness member (development profile) | `backend/identity/readiness.py` | Adds the boundary state (`identity` member) | `identity_tests/test_boundary.py` |
| H-4 | Start-up gate | `deploy/image/aegis-serve` (`serve_check`), `ops/management/commands/serve_check.py` | Refuses to serve during an open update, or with pending or mismatched migrations | deployment sections 40–69 |
| H-5 | Container health checks | `deploy/bundle/compose.yaml` | `db`: `pg_isready`. `app`: `/readyz` with the site's Host header (timeout 5 s, 20 retries). `proxy`: **none** | deployment section 35 and later (`docker inspect` health) |
| H-6 | Restart policy | `compose.yaml` | `unless-stopped` for db, app and proxy | – |
| H-7 | Database timeouts | `settings.py` (`connect_timeout: 5`, `CONN_MAX_AGE: 0`) | A silent database gives 503 after 5.1 s (probe F7) | probe F7 |
| H-8 | Application logging | `settings.py` `LOGGING` (console, INFO) | Plain text. The messages are bounded by convention: error class names and counts; reason codes for CSRF (F-034, `api/boundary.py`); `KeyRingUnavailableError` texts without paths (`identity/keyring.py`) | `identity_tests/test_terminal_diagnostics.py` (secret canary); F-034 tests |
| H-9 | Secret fields hidden from `repr` | `identity/recovery.py`, `identity/keyring_reset.py` (`field(repr=False)`) | Key ring, secrets, codes and passwords are never shown | `test_terminal_diagnostics.py` |
| H-10 | Access log | `deploy/image/aegis-serve` (`--config python:aegis.ops.gunicorn_conf`), `aegis/api/request_id.py`, `aegis/ops/logs.py` | **Corrected for F-064 (PO-012).** gunicorn's access log is off. The app writes one bounded JSON `http.request` event per non-health request: status, duration and the server request ID. Before the correction, the gunicorn default format logged the query string, Referer and User-Agent verbatim | `tests/test_logs.py`, probe F5/F8–F11, deployment section 37 |
| H-11 | Operator status | `deploy/bundle/aegisctl` `status` | JSON with the home, the current release and the update journal (steps with times; no secrets in the journal by construction) | deployment sections 40–69 |
| H-12 | Request limits | `api/problems.py` (429 with `Retry-After`), `identity` admission budget | Bounded per window | API and identity tests |

## 2. What does not exist (missing controls)

| # | Requirement | Missing | Evidence |
|---|---|---|---|
| M-1 | ADM-013, NFR-014 | **Job runner and job health.** There is no Celery, Valkey or queue (`pyproject.toml`, `compose.yaml`), and job routes are unregistered (`api/urls.py` docstring). The "job" in `tests/test_pg_contention.py` is the migration job lock | grep: no `celery`, `valkey` or `redis` |
| M-2 | ADM-014, NFR-014 | **Metrics.** No Prometheus endpoint, no counters | grep: no `prometheus` |
| M-3 | ADM-014, SEC-003 | **Diagnostic bundle.** No collector and no redaction pass. `aegisctl status` is the only operator view | `aegisctl` subcommands |
| M-4 | SEC-003, NFR-014 | **Closed by F-064 (see H-10).** Was: **access-log redaction.** The query string, Referer and User-Agent are logged verbatim (probe F5, GAP). Today no endpoint takes a secret in the query (the enrolment and sign-in secrets are in bodies), but nothing enforces that | probe F5 |
| M-5 | NFR-014 | **Partly closed by F-064:** all web service lines are JSON with allowlisted fields and the server request ID on access events. Still open: a request ID on other app lines and a log schema document. Was: **structured logs.** Logs are plain text, with no request id in the app's own lines (the CSRF line has one), and no log schema | `settings.LOGGING` |
| M-6 | ADM-013 | **Closed by F-064:** `readiness.changed` is logged once per worker per change, with reason classes (probe F6, deployment section 37 outage and recovery). Was: **readiness failures are not logged** by the app; only the access-log status shows the 503 (probe F6, GAP). An operator sees the reason only by calling `/readyz` | probe F6 |
| M-7 | ADM-013 | **Proxy health check.** The `proxy` service has none, and Caddy's certificate state (ACME failure, expiry) is not surfaced | `compose.yaml` |
| M-8 | ADM-013 | **Storage metrics.** No database size, volume use or free-space signal | – |
| M-9 | ADM-013, NFR-019 | **Integration health.** There are no connectors yet. The WP-007 prototype's `Health` shape (`unavailable` + last success) is the proposal | [WP-007 §4a](WP-007-outbound-inventory.md) |
| M-10 | SEC-008, NFR-014 | **Log volume bound.** No `logging:` options in `compose.yaml`, so the Docker daemon default applies (operator-dependent rotation) | `compose.yaml` |
| M-11 | ADM-013 | **Health timeout equals the database connect timeout.** The app health check timeout (5 s) equals `connect_timeout` (5 s): with a silent database, the check times out (probe F7, 5.1 s) instead of reading the 503 reason. It is unhealthy either way | probe F7 |
| M-12 | SEC-008 | **Statement timeouts.** No `statement_timeout` or `lock_timeout` for web requests (the identity host commands set `lock_timeout` themselves) | `settings.py` |

## 3. Synthetic failure tests

**F-064 update (PO-012):** the probe now runs the launcher's own gunicorn options and fails on
any canary. Results are in [f064](wp-008-evidence/f064/README.md): 11/11 PASS after the
correction; FAIL against the `d94cbe8` tree and against the old launcher.

**First run, at DEV-060** ([failure-probe.txt](wp-008-evidence/logs/failure-probe.txt)): 9 probes; 5 PASS and 4 confirmed GAP.

- F1 liveness without a database;
- F2 readiness with the database refused (503 in 0.01 s, class name only);
- F3 the database password does not appear in stdout or stderr;
- F4 readiness gives no host, port or DSN;
- F5 the access log keeps the query, Referer and User-Agent (3 GAP);
- F6 the app does not log readiness failures (GAP);
- F7 a silent database gives 503 after 5.1 s.

**Proposed for the implementation** (each needs the component first):

| # | Test | Requirement |
|---|---|---|
| T-1 | Seeded secret canaries in settings, the database password, request bodies, the query and headers: the diagnostic bundle, every log line and metrics labels contain none | SEC-003, ADM-014 |
| T-2 | Worker killed mid-job: the job is reported as interrupted, retried at most N times with backoff, and the queue length stays bounded | ADM-013, SEC-008 |
| T-3 | Queue broker unavailable: readiness names it; the web keeps serving read-only paths | ADM-013, NFR-006 |
| T-4 | Metric scrape: Prometheus text format, no personal or secret label values, bounded cardinality | ADM-014 |
| T-5 | Database full or read-only: readiness and a storage metric report it | ADM-013 |
| T-6 | Proxy certificate expiry or ACME failure: surfaced in health | ADM-013 |
| T-7 | Log flood: rotation or bound in place | SEC-008 |

## 4. Open decisions

1. Access-log format: drop the query string, Referer and User-Agent, or keep a redacted form
   (M-4).
2. Structured log format and request id in every line (M-5).
3. Where health is exposed for operators (an `aegisctl health` command, an authenticated
   endpoint, or both), and whether metrics are served on a separate local port.
4. Job runner choice and its WP-007 dependency (Celery/Valkey per the backlog acceptance
   criterion), which needs PO approval for the dependency.

## 5. Implementation status (DEV-801 to DEV-899, isolated stream)

Isolated implementation of the health foundation, not activated. Code in `backend/telemetry/`
(standard library only; no product setting, URL, image or manifest change):

| Item | Code | Evidence |
|---|---|---|
| T-1 seeded canaries | `telemetry/redact.py`, `telemetry/diagnostics.py`, `telemetry/tests/test_redaction.py` | 22 tests in `backend/telemetry/tests` pass, including the bundle canary test |
| T-4 scrape format and bounded cardinality | `telemetry/metrics.py`, `telemetry/tests/test_metrics.py` | Label values allowlisted, unknown values collapse to `other`, 128-series cap per metric |
| T-5 database or volume read-only or full | `telemetry/signals.py`, `telemetry/tests/test_storage.py` | Reason codes `database_read_only`, `storage_low`, `database_full`; read-only collection |
| M-2, M-3, M-8 (metrics, bundle, storage) | as above | Library only. No endpoint, route or CLI is wired (excluded from this stream) |
| M-1 and T-2, T-3 (job runner, broker) | `docs/architecture/wp-008-evidence/worker/` | Recommendation in `ADR-draft-worker-runner.md`; not approved |

### 5a. Proposed health API and diagnostic bundle (ADM-013, ADM-014; proposal, not implemented)

- **API fragment:** `docs/architecture/wp-008-evidence/openapi/wp-008-health-fragment.yaml` (0.1.0-draft).
  Operations: system health, worker status, job list and job read, job cancellation (`jobs.manage`,
  audit `job-cancelled`, 409 `job-finished`), storage signals and integration health. Integration
  health is a reference to WP-007 `OutboundHealth`, not a copy. Permission names are placeholders
  for the PO to align with WP-005.
- **Diagnostic bundle (`aegis-diagnostics/1`):** built from an allowlist only. Contents: schema
  and generation time; three settings (`product_version`, `migration_state`, `worker_mode`);
  readiness reason codes; integer and boolean storage signals; the metrics text, redacted; request
  counts per route template, method and status class (no concrete URL, query or header); the last
  200 log lines, redacted. Every string passes the Redactor (T-1). Limits: 200 log lines, metrics
  text bounded by the Redactor bound, no request bodies, no environment.
- **Where it is written:** a proposed `aegisctl diagnostics bundle --out <file>` writes one file
  with mode 0600, refuses an existing path, makes no network call and never reads the database
  password file. Not wired here (excluded from this stream). The test that seeds canaries at run
  time is `telemetry/tests/test_redaction.py::test_diagnostic_bundle_contains_no_canary_from_any_input`.

### 5b. Open cases T-6 and T-7 (proposals; not started in code)

- **T-6 proxy certificate expiry or ACME failure.** The proxy has no health check (M-7). Proposal:
  a read-only probe of the certificate file expiry, with `warning` under 14 days and `unhealthy`
  after expiry, plus a reason code `proxy_certificate_failed` when the proxy logs an ACME failure.
  Test: a fixture certificate expiring in 10 days gives `warning`; an expired one gives `unhealthy`;
  a fixture log line gives the reason. Constraint: the pinned Caddy contacts OCSP for file
  certificates unless `ocsp_stapling off` is set, so the fixture needs the internal network only.
  Owner: slot holder for `deploy/` (Compose and Caddy), with the probe in `telemetry/`.
- **T-7 log flood.** No log bound exists in the Compose file (SEC-008). Proposal: a `json-file`
  logging driver with `max-size` and `max-file` on every service, and an application-side cap on
  log lines per second in the worker. Test: write 100 MiB of lines to one container and assert the
  retained bytes stay at or below `max-size` times `max-file`. Owner: slot holder for `deploy/`.

Still open: T-6 and T-7 implementation, the wiring of these modules into the product and
`aegisctl`, and the CI step for `backend/telemetry/tests` (the PO or the slot holder adds it with
the integration).
