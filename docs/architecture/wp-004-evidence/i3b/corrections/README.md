# WP-004 I3b corrections: F-056, F-057 and value-level denial evidence (DEV-051)

Assignment: [COORD-20261221-PO-011](../../../../../project/AGENT_COORDINATION.md#coord-20261221-po-011--wp-004-source-policy-corrections) (review of [DEV-050](../README.md), DECISION_LOG DEC-029 I3b boundary review). Internal identity profile only (`backend/identity`, `apidev.identity_*`, outside the image). No migration, dependency, product setting, product route, product Caddyfile, Compose file, `aegisctl`, key ring reset, contract change, merge or publication.

- Tested revision: `4150fff9a53bbea83ca5900a39ef4789e98b100f1c46c1e2b118479b069bfae4`
- Base: `f94546e` (DEV-050 submission `c9cd185` + PO commit `54b37e8`, merged; conflict only in queue rows)
- Exact source diff `git diff f94546e 4150fff` (7 files, all under `backend/`): `identity/{boundary,signin,views}.py`, `identity_tests/{caddy_boundary,test_boundary}.py`, new `identity_tests/{denial,test_source_corrections}.py`. No `.gitleaksignore` or workflow change.

## 1. Corrections

| Finding | Before (DEV-050) | After |
|---|---|---|
| **F-056** (idle refresh on denial) | `signin.resolve` wrote `last_seen_at` (once a minute) while resolving the session, before the level, CSRF and source checks, so a refused session read, TOTP start or confirmation kept the session alive. | `signin.resolve` only validates (an expired row is still revoked). `signin.record_activity(record, now)` extends the idle timeout, still at most once a minute, and the views call it only after authentication, CSRF, the body and the address boundary admitted the request (`getCurrentSession` 200, `startTotpEnrolment`, `confirmTotpEnrolment`). Error precedence unchanged: 401 → CSRF 403 → 415 → body 400 → address 400/403 → admission 429 → verification. |
| **F-057** (missing address allowed without a policy) | `boundary.source_allowed` returned True when no policy was set, before looking at the address, so `getCurrentSession` and `startTotpEnrolment` accepted an absent, comma-joined or malformed `X-Aegis-Client-Ip` with a valid session. | Required and optional checks are separate. `views.request_address` returns the one valid address or None (D7: header only, single canonical value, admission key computable); `boundary.source_allowed(boundary, address: str)` is CIDR membership of a validated address only and parses it again (an unvalidated value raises: fail closed). Without a valid address: `getCurrentSession` 401 (revision 5), `startTotpEnrolment` 403 `source-not-allowed` (the draft declares no 400), every other credential/session operation 400 `validation-error`, with or without `AEGIS_ADMIN_SOURCE_CIDRS`. Nothing about the session is returned, no activity, event or device is written. |
| **Evidence** (row counts only) | `test_boundary.py` and `caddy_boundary.py` compared numbers of rows. | `identity_tests/denial.py` reads values: admission attempts per kind, key and window; budget usage; password-verified context attempts; events; account streak, credential version and active flag; TOTP devices (state, last accepted step, confirmation); recovery code use; session registry (level, last activity, expiry, credential version). Denial tests first seed existing admission rows for the keys the denied request would use (`denial.seed`), so a wrong increment changes a value instead of adding a row. `test_the_denial_check_fails_on_an_increment_without_a_new_row` proves it: four increments (address attempts, account budget, session activity, account streak) leave every row count unchanged and are each reported by the value comparison. Event and credential assertions are kept. |

DEC-029 (b)–(e) needed no code change beyond F-057 (CSRF bootstrap and coarse setup state stay available while unattested; fixed 503 for disabled credential operations; relay CIDR cross-check; degraded readiness; deployment check plus WSGI start-up gate). DEC-029 (a): the peer-verification and N2-guard proposal for O1 is in [ADR-034 D7](../../../../adr/ADR-034-local-identity-enrolment-and-sessions.md#d7-client-address-and-relay-refusal) (not implemented; no product setting added).

## 2. Tests

New `identity_tests/test_source_corrections.py` (32 tests, PostgreSQL, controlled clock, K1 ring):

- `test_a_denial_at_minute_29_leaves_the_idle_expiry_unchanged` (9 cases): authenticated and `restricted-recovery` sessions; session read, TOTP start and TOTP confirmation; outside the policy, without an address (no policy) and wrong level. At minute 29 the denial leaves the whole snapshot (incl. `last_seen_at`) unchanged; 90 s later the session is gone (401, row revoked) even from an allowed address: the original 30-minute expiry holds.
- `test_permitted_activity_at_minute_29_still_extends_the_session` (2): permitted read/TOTP start at minute 29 records activity and the session survives minute 30.5.
- `test_sign_out_from_outside_or_without_an_address_still_ends_the_session`.
- `test_authentication_and_csrf_still_come_first`: 401 without a session (also without an address), `csrf-failed` before the source check, nothing changed.
- `test_a_session_without_one_valid_address_has_no_capability` (18 = 9 values × with/without policy): absent, empty, two comma-joined values, a duplicated value, `999.1.1.1`, `%eth0` zone, leading space, IPv6 zone, `unknown`: read 401 without session data, TOTP start 403 without a secret, confirmation 400, nothing changed, no pending device; then the same session from a valid address works (control).
- `test_the_denial_check_fails_on_an_increment_without_a_new_row` (self-check of the comparison).

`test_boundary.py`: the denial assertions now use the value snapshot with seeded rows.

Real Caddy (`identity_tests/caddy_boundary.py`, 25 cases; was 16): refused cases now seed and compare values; new app `D` (integrated, no policy) behind a Caddy without the overwrite (`.25`) and a normal one (`.26`); session cases S0–S6: a synthetic administrator (enrolled by a subprocess with a throwaway key ring) signs in through the integrated Caddy, then its session, with last activity set five minutes back before each request, is used through the Caddy without `header_up` (A with policy, D without) and from outside the policy, plus controls that must record activity.

## 3. Before and after

| Check | DEV-050 code (`1e007f2`) | Corrected (`4150fff`) |
|---|---|---|
| `test_source_corrections.py` | 28 failed, 4 passed ([before-probe.txt](logs/before-probe.txt)): every denial refreshed `sessions`; read/start without an address returned 200 without a policy; TOTP start created a pending device | 32 passed |
| Caddy fixture (new version, run from a worktree of `1e007f2` with only the fixture and `denial.py` copied in) | 19/25 ([caddy-before.txt](logs/caddy-before.txt)): S2–S5 changed `sessions` (activity refresh); without a policy, S2 returned 200 and S3 returned 200 with a new pending TOTP device | 25/25 |

The before-probe used the committed test file before two lint-only edits (line length, an S608 `noqa`); the first probe run also had a test defect (`restricted_recovery` instead of the stored `restricted-recovery`), corrected before the recorded run.

## 4. Verification at `4150fff`

Environment: DEV container, Docker 29, PostgreSQL 18.7 (`wp004pg`, Compose pin), Python 3.14.6, uv 0.13.15, K1 environment (`identity_tests/k1-env.sh`), synthetic data.

| Check | Result |
|---|---|
| Identity tests (`pytest -v identity_tests --ds=apidev.identity_settings`) | [identity-tests-local.txt](logs/identity-tests-local.txt): 338 passed, 2 failed. The two failures are I3a pty tests unchanged by DEV-051, `test_recovery_terminal.py::test_early_endings_change_nothing[ctrl-c-password-interrupted]` and `[ctrl-c-before-commit-interrupted]`: the terminal driver's 60 s `finish()` deadline expired after Ctrl-C ("the command did not end") in a run that took 286 s instead of the usual ~145 s. Rerun of only that test three times: 5 passed each ([terminal-rerun.txt](logs/terminal-rerun.txt)); an earlier full run of the same tree (before the commit, no file changed since) gave 340 passed; CI gave 340 passed. Disclosed as a possible timing flake of the I3a terminal test under load, not investigated further in this assignment. |
| `migrations-pg.sh wp004pg` | [migrations-pg-local.txt](logs/migrations-pg-local.txt): 50 PASS, 0 FAIL (no migration in I3b; plan unchanged at 18) |
| Caddy fixture (`python -m identity_tests.caddy_boundary --caddy <pinned> --nginx nginx:1.29-alpine`) | [caddy-boundary-local.txt](logs/caddy-boundary-local.txt): "I3b Caddy boundary: PASS (25/25)", Caddy v2.11.9 (pinned official digest), nginx 1.29.8 |
| Baseline (ruff, format, mypy both environments, product pytest, schema parity rev 5, `uv lock --check`, fresh `k1-env.sh`, revision 6 draft check) | [baseline-local.txt](logs/baseline-local.txt): ruff clean, 119 files formatted, mypy 118 files clean in both environments, 611 passed + 1 skipped (no DSN), parity 5 passed, lock check ok, K1 cryptography 51.0.1, revision 6 draft PASS |
| CI at `4150fff` | ci [50870454956](https://github.com/Patgart/AEGIS/actions/runs/50870454956) success, 8 of 8 jobs (backend-postgres: 340 identity tests passed, migration evidence PASS, "I3b Caddy boundary: PASS (25/25)"); postgres-major-comparison [50870455074](https://github.com/Patgart/AEGIS/actions/runs/50870455074) success; deploy [50870454893](https://github.com/Patgart/AEGIS/actions/runs/50870454893): 807 ok per platform (amd64 job 157015621999, arm64 job 157015622491), only the F-018 gates (`image-db.grype`, `image-proxy.grype`), so both jobs conclude failure as on every head since F-018 |

**Not run / not applicable:** IPv6 through real Caddy (no IPv6 on the DEV container or the CI Docker networks; IPv6 parsing and zones covered at HTTP level); the O1 peer verification and Caddyfile guard (proposal only); operator wiring, load, independent specialist review.
