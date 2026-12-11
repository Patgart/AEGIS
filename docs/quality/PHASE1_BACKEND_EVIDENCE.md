# Phase 1 backend evidence (WP-007, Developer 1 part)

WP-007 is Developer 2's integration package. Developer 1 supplies the runtime and query evidence it needs: backend tests mapped to AC IDs, a pass/fail report per revision, the outbound-traffic check for AC-04 and the proposed AC-10 domain-list measurement. Browser evidence for AC-05 and the operator walkthrough stay with Developer 2.

## Pass/fail per criterion

[phase1-traceability.json](phase1-traceability.json) maps AC-01 to AC-05 and the WP-006 recovery subset of AC-09 to backend tests (`file::function`) and CI jobs. `backend/tests/unit/test_traceability.py` fails when a mapped test is renamed or removed.

The CI backend job writes a JUnit report and appends the table to the job summary. A criterion is **PASS** only when every mapped test ran and passed; a skipped PostgreSQL test makes it **INCOMPLETE**, and the step fails (`--strict`). To reproduce locally:

```bash
cd backend
AEGIS_TEST_PG_ADMIN_URL=postgresql://postgres@127.0.0.1:5432/postgres AEGIS_TEST_REQUIRE_PG=1 \
  uv run pytest --junitxml=junit.xml
python3 ../scripts/phase1_evidence.py --junit junit.xml --revision "$(git rev-parse HEAD)" --strict
```

CI jobs named in the map (compose smoke, restore rehearsal, frontend browser) are separate evidence: their status on the same revision is read from the CI run.

## AC-04 outbound traffic

`backend/tests/unit/test_outbound_boundary.py` checks statically that only `app/domains/resolver.py` imports network modules, and only `dns.resolver`, `dns.rdatatype` and `dns.exception`. A second test checks that the server resolver sends TXT queries only, without search domains, to the configured servers. The restore rehearsal adds the runtime check: verification reaches only the controlled DNS responder.

## Proposed AC-10 domain-list measurement

Thresholds await sign-off (DR-001) and the approved reference host. This is the proposed workload and how to reproduce it, not a verdict.

```bash
scripts/ac10-domain-list.sh   # knobs: AC10_TENANTS AC10_DOMAINS AC10_CONCURRENCY AC10_DURATION AC10_PAGE_SIZE AC10_OUT
```

It starts an isolated Compose project on `127.0.0.1:8020` under a freshly reserved name (`aegis-ac10-<random>`, refused if Docker already has resources with that label, cleaned up only after the reservation), seeds synthetic tenants and domains (`*.ac10.example`), signs in one session per worker and walks `GET /api/v1/tenants/{tenant}/domains` with cursors. It writes `environment.txt` (revision, host, dataset), `result.json` (requests, error rate, p50/p95/p99) and `plans.txt` (EXPLAIN ANALYZE of the first and a middle page as `aegis_runtime` with tenant context), then removes the stack.

Sandbox run, 2026-12-11, revision 859e287 (main), not the reference host:

| Item | Value |
|---|---|
| Host | Linux 6.18 x86_64, 4 vCPU Xeon 2.1 GHz, 15.7 GiB; Docker Engine 29.9.3; API limit 1 CPU / 512 MiB |
| Dataset | 21 tenants x 2,000 domains = 42,000 rows; measured tenant 2,000 |
| Workload | 8 concurrent sessions, 30 s, page size 50 |
| Result | 4,069 requests, 135.6 req/s, error rate 0.0 |
| Latency | p50 58.8 ms, p95 77.6 ms, p99 101.1 ms, max 167.0 ms |
| Query plan | Index scan on `domains_tenant_id_name_key` with the RLS tenant predicate as index condition; first and middle page execute in about 0.2 ms |

The database is not the bottleneck: the plan cost is flat with cursor depth, and latency is dominated by the single API process at 1 CPU. Proposed criterion for DR-001: p95 under 250 ms and error rate under 0.1% at 8 concurrent sessions with 2,000 domains per tenant on the reference host.

## Finding during measurement

With 8 sign-ins at once, the API container was OOM-killed at its 512 MiB limit: each Argon2id verification uses 64 MiB, and sign-ins run in parallel without a bound. The measurement script now signs in sequentially. The runtime fix (bounded concurrent password hashing) is a separate Developer 1 PR.

## AC-05 live browser suite in shared CI

The `live browser (AC-05, integrated Chromium)` job runs Developer 2's `npm run test:live` on Linux for every PR and push to main. It writes its verdict with the revision to the job summary and uploads Playwright failure context on failure.

## Firefox sign-in diagnosis

The API now logs the two facts needed to tell the likely causes apart, without credentials, cookies or tokens:

- `origin_rejected` (403 `csrf_failed`): `configured_origin` and `observed_origin`. A mismatch such as `localhost` versus `127.0.0.1` shows up directly.
- `session_rejected` (401): `session_presented` false means the browser did not send the `Secure`, `__Host-` session cookie; true means the session itself was not valid.

`docs/operations/RUNTIME.md` (failure diagnosis) has the operator steps. The exact-origin and CSRF controls are unchanged.

## Not covered here

- AC-05 verdict and the Firefox report: Developer 2.
- The AC-10 aggregate analytics workload: Phase 2.
