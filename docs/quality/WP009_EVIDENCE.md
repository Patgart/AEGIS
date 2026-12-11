# WP-009 evidence: analytics API, manual upload and analytics UI

Status: **accepted for synthetic scope under [PO-032](ACCEPTANCE_REGISTER.md#po-032--analytics-and-live-upload-acceptance)** (WP-009-01 [#34](https://github.com/Patgart/AEGIS/pull/34), WP-009-02 and WP-009-03 [#35](https://github.com/Patgart/AEGIS/pull/35)). Synthetic data only while DR-002 is open. Contracts: [ANALYTICS.md](../api/ANALYTICS.md), [WP009_CONSUMER_CONTRACT.md](../api/WP009_CONSUMER_CONTRACT.md), [REPORTS.md](../api/REPORTS.md). Reviews: [PO-031](ACCEPTANCE_REGISTER.md#po-031--wp-009-analytics-and-manual-upload-review) · [PO-032](ACCEPTANCE_REGISTER.md#po-032--analytics-and-live-upload-acceptance).

## Criteria and checked-in evidence

| Criterion (scope here) | Evidence | CI job |
| --- | --- | --- |
| AC-06, manual route: both approved fixtures submitted through the browser upload, processed by the real worker, counted exactly; duplicate bytes not counted twice; a report for an unverified domain not counted | `frontend/tests/live/reports.spec.ts`: "both fixtures uploaded in the browser…", "a report for an unverified domain is not counted" | live browser (AC-06/AC-08, manual upload and analytics) |
| AC-06, API route (WP-008) | `docs/quality/wp008-traceability.json` | backend |
| AC-08, exact totals for the fixed fixtures: 172 messages, 160 pass, 12 fail, disposition 42/120/7/3, sources 160/7/3/2, evidence drill-down with 2 records for the leading source | live: "both fixtures uploaded in the browser…"; API: `backend/tests/integration/test_analytics.py::test_fixture_totals_are_exact` | live reports; backend |
| AC-08, alternate tenant: the same bytes count separately per tenant; the first tenant's totals are unchanged | live: "tenant separation…"; API: `test_tenants_see_only_their_own_copies`, `test_unverified_domain_and_foreign_ids_are_not_found` | live reports; backend |
| AC-08, viewer: reads upload state and analytics, has no upload control | live: "a viewer reads uploads and analytics…"; fixtures: `frontend/tests/browser/reports.spec.ts` "viewer reads uploads…"; API: `test_viewer_reads_and_non_member_is_not_found` | live reports; frontend; backend |
| AC-08, filters and accessible states: verified-domain and UTC-day filters, keyboard drill-down and focus return, loading/empty/error states, 360 px layout, contrast | `frontend/tests/browser/reports.spec.ts` (10 cases); API boundaries `test_utc_day_boundaries_use_begin_at_only`, `test_366_day_range_is_accepted`, `test_invalid_ranges_are_rejected`, `test_last_representable_day_is_counted_without_overflow` | frontend; backend |
| Exact counts above 2^53−1 | API `test_counts_above_the_javascript_safe_integer_are_exact`; UI "counts above JavaScript's safe integer keep every digit" | backend; frontend |

## Operating steps (reproduce locally)

Docker and Node from `frontend/.node-version` are required.

```bash
cd frontend
npm ci
npm exec -- playwright install --only-shell chromium
npm run test:live -- chromium reports
```

The runner builds the checked-out API and UI image and starts a disposable loopback Compose project with a random name. It uses the `development` environment, synthetic report intake, the `reports` worker profile and the fake DNS resolver. It provisions per-run passwords and tenants ("WP009 Reports", "WP009 Other", "WP009 Unverified", "WP009 Viewer"). The browser verifies `example.com` through the fake TXT record and uploads `backend/tests/fixtures/reports/*.xml`. Afterwards the runner removes the stack, its volumes, image and temporary files. Nothing else is needed: no real reports, credentials or external DNS.

## Local result for this revision

`npm run test:live -- chromium reports`: 4 passed (Chromium, sandbox, 2026-12-11). The existing `npm run test:live` administration suite still passed 5/5 with the shared runner changes. CI records its verdict in the job summary for each revision. The [retargeted run](https://github.com/Patgart/AEGIS/actions/runs/48831865732) verifies the candidate against the merged analytics API.

## Operator walkthrough (WP-009-04)

The [synthetic reports walkthrough](../operations/PHASE1_PREVIEW.md#walk-through-synthetic-reports-and-analytics) lets an operator repeat the AC-06 manual upload and AC-08 checks by hand. It starts a disposable loopback stack under a newly reserved Compose project with the `reports` profile. [`deploy/compose.synthetic-reports.yaml`](../../deploy/compose.synthetic-reports.yaml) supplies a synthetic TXT answer file. The operator signs in at the exact origin, verifies `example.com`, uploads both fixtures, compares the totals with the expected table and removes the stack.

**Rehearsal on `main` at `35bc320` (2026-12-11, Chromium, sandbox).** The commands were run as documented, and a script drove the browser steps.

- **Stack:** PostgreSQL, API and worker were healthy after `up --wait`, and readiness returned `ready`.
- **Origin:** sign-in at `localhost:8010` was refused with 403 and "Your session could not authorize this request." Sign-in at `127.0.0.1:8010` succeeded.
- **Domain:** the TXT step verified `example.com`.
- **Uploads:** both fixtures were processed within about 2 s. A repeated upload was reported as already uploaded, and no row was added.
- **Analytics for 2026-12-11:** 172 messages, 160 pass, 12 fail and 2 reports. Disposition was 42/120/7/3 and sources were 160/7/3/2, with 2 evidence records for 192.0.2.10. Escape returned focus to the evidence button.
- **Removal:** `down --volumes` left no container, network or volume of the project, and the synthetic DNS folder was deleted.

One step differs in the sandbox: the image was built with the proxy CA secret instead of `docker compose build migrate`. It is the same Dockerfile and build context.

**CI on the same revision.** Main run [48889064755](https://github.com/Patgart/AEGIS/actions/runs/48889064755) passed both browser runs:

- [Chromium manual upload and analytics](https://github.com/Patgart/AEGIS/actions/runs/48889064755/job/150350529610) (`npm run test:live -- chromium reports`);
- [Firefox exact-origin sign-in](https://github.com/Patgart/AEGIS/actions/runs/48889064755/job/150350529664) (`npm run test:live -- firefox`).

