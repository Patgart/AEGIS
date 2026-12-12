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

The [synthetic reports walkthrough](../operations/PHASE1_PREVIEW.md#walk-through-synthetic-reports-and-analytics) lets an operator repeat the AC-06 manual upload and AC-08 checks by hand.

[`scripts/synthetic-reports-walkthrough.sh`](../../scripts/synthetic-reports-walkthrough.sh) (`up`, `cli`, `dns`, `status`, `down`) runs it on a disposable stack:
- The project name is newly reserved, and its database volume is labelled with a walkthrough id.
- The API is published on loopback only.
- [`deploy/compose.synthetic-reports.yaml`](../../deploy/compose.synthetic-reports.yaml) answers domain verification from the walkthrough's own synthetic DNS folder.

The operator signs in at the exact origin, verifies `example.com`, uploads both fixtures, compares the totals with the expected table and removes the stack.

**Isolation (PO-036).** [`scripts/tests/walkthrough-safety.sh`](../../scripts/tests/walkthrough-safety.sh) runs in the CI compose smoke job with `AEGIS_SAFETY_RUN_WALKTHROUGH=1`. It passed 35/35 locally on this revision:
- **Stops early:** `up` stops before any Compose command or folder when Docker is unreachable or the reservation is refused.
- **Refuses foreign projects:** `down` refuses invalid names, and `down` and `dns` refuse a project that has the walkthrough name form but lacks the walkthrough labels, whose volume and data survive.
- **Ignores the shell:** two real stacks ignored `COMPOSE_PROJECT_NAME` and `AEGIS_API_BIND_ADDRESS=0.0.0.0` from the shell, and each was published on `127.0.0.1:8010` only.
- **Normal cleanup:** `down` without a name, in the same shell, removed every container, network and volume of the project and its DNS folder.
- **Recovered cleanup:** `down <project>` from a fresh environment with a different `TMPDIR` did the same.
- **Volume ownership before any mount (PO-038):** the script creates the database volume itself and reads its labels back before Compose may start PostgreSQL. Compose uses it as an external volume.
  - An owned fixture volume that existed under the reserved name, or appeared there during creation, kept its marker. The script attempted no Compose start, container run or removal.
  - A failed create or a failed inspection after creation started nothing.
  - Fixture volumes are created and written only through the owned-volume helpers.
  - A mutant without the checks before start-up fails three of these cases.
- **Failed start-up (PO-037):** the rollback removes the database volume only when its labels carry this run's id and DNS folder.
  - A volume without those labels, or a failed inspection, leaves the project in place and names it.
  - A start-up that failed because the port was taken removed only what it had created.
- **Unrelated data:** a separate Compose project's volume and its marker survived every case.

**Rehearsal of the corrected runbook (branch merged with `main` at `6e7fca6`, 2026-12-12, Chromium, sandbox).** The script commands were run as documented, a script drove the browser steps, and the shell was set to `COMPOSE_PROJECT_NAME=<unrelated project>` and `AEGIS_API_BIND_ADDRESS=0.0.0.0`.

- **Stack:** `up` reserved its own project and reported listener `127.0.0.1:8010`, and `docker port` showed `8000/tcp -> 127.0.0.1:8010` only.
- **Origin:** sign-in at `localhost:8010` was refused with "Your session could not authorize this request." Sign-in at `127.0.0.1:8010` succeeded.
- **Domain:** `dns` published the TXT value, and `example.com` was verified.
- **Uploads:** both fixtures were processed within about 2 s. A repeated upload was reported as already uploaded, and no row was added.
- **Analytics for 2026-12-11:** 172 messages, 160 pass, 12 fail and 2 reports. Disposition was 42/120/7/3 and sources were 160/7/3/2, with 2 evidence records for 192.0.2.10. Escape returned focus to the evidence button.
- **Removal:** `down` left no container, network or volume of the project, and the DNS folder was deleted. The unrelated project's volume and its marker survived.

One step differs in the sandbox: the image was built with the proxy CA secret (`AEGIS_SKIP_BUILD=1` for `up`) instead of `docker compose build migrate`. It is the same Dockerfile and build context.

**CI.** Main run [48889064755](https://github.com/Patgart/AEGIS/actions/runs/48889064755) passed the [Chromium manual upload and analytics](https://github.com/Patgart/AEGIS/actions/runs/48889064755/job/150350529610) and [Firefox exact-origin sign-in](https://github.com/Patgart/AEGIS/actions/runs/48889064755/job/150350529664) suites. The CI run of this PR adds the walkthrough safety test.
