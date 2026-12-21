# WP-004 internal increment I1: accounts and first-administrator enrolment

| Field | Value |
|---|---|
| Assignment | [COORD-20261221-PO-001](../../../../project/AGENT_COORDINATION.md#coord-20261221-po-001--wp-004-internal-bootstrap-slice) (I1 only); K1 approval [COORD-20261221-PO-002](../../../../project/AGENT_COORDINATION.md#coord-20261221-po-002--k1-dependency-approval-and-image-verification) |
| Design | [ADR-034 r3](../../../adr/ADR-034-local-identity-enrolment-and-sessions.md) D1, D2, D3, D10; [design r3](../../WP-004-identity-design.md) sections 4, 7, 9 |
| Tested revision | `533cbc67e6135e9c0405e126a9448c03c7e58f70503a9d5496099a96e01db518` |
| Data | Synthetic only; disposable PostgreSQL databases and roles |

## 1. What I1 contains

| Part | Location | Notes |
|---|---|---|
| Identity app (label `identity`) | [backend/identity/](../../../../backend/identity/) | Outside `src/aegis`: the image's `COPY src/aegis/` does not include it. Moves to `aegis.identity` at O1 with the same label and migration names. |
| Models and migration | `models.py`, `migrations/0001_initial.py` | `Account` (custom user model, no `PermissionsMixin`, folded username, later-increment columns), `EnrolmentState` (singleton, 5 check constraints), `SecurityEvent` (bounded action and outcome). The migration inserts the enrolment row as `open` with no token. |
| Services | `enrolment.py` | `issue` (issue and reissue), `begin_setup`, `complete`, `state`; one row lock, injectable clock, generic refusal, rollback. Password policy D3 through Django's validators. |
| One-shot command | `enrol.py` | `python -m identity.enrol issue [--ttl-hours N]` (digest on stdin) and `state`. Exit 0, 2 (invalid input), 3 (completed). |
| Internal view | `views.py`, registered only in [apidev/identity_urls.py](../../../../backend/apidev/identity_urls.py) | `getSetupState`: 200 `{state: open}` or 404 `setup-unavailable`, `Cache-Control: no-store`. |
| Development settings | [apidev/identity_settings.py](../../../../backend/apidev/identity_settings.py) | `apidev.settings` + contenttypes, auth, sessions, identity; `AUTH_USER_MODEL = identity.Account`; D3 validators. |

Unchanged: `aegis.settings`, `aegis.urls`, `apidev.urls` (revision 5 parity set), contract revision 5 and its digest, `release_manifest.json`, the installer, the image and the deployment suite.

**Test doubles.** Completion's second-factor step (`SecondFactorProvisioner`) has no production implementation in I1. The tests use `RecordingSecondFactor`, `FailingSecondFactor`, `DuplicateAccountSecondFactor`, `Blocking` and `NoSecondFactor`, each labelled TEST DOUBLE in [identity_tests](../../../../backend/identity_tests/). The real TOTP and recovery-code provisioning is I2.

**Not in I1** (PO-001 scope): TOTP and recovery codes, session issuance, admission (D6) and its 429, client address and relay refusal, admin source policy, host recovery and key ring, `aegisctl enrol` (host token generation), product URL registration, revision 6 lock, K1 adoption.

## 2. Acceptance evidence (revision-linked)

Local results: DEV container, PostgreSQL 18.7 at the Compose pin, Python 3.14.6, revision `533cbc67…`. CI: see section 3.

| PO-001 verification | AC (design §4) | Evidence | Local | CI |
|---|---|---|---|---|
| Protected paths unavailable with the default settings | AC-01 (I1 part) | [tests/test_identity_isolation.py](../../../../backend/tests/test_identity_isolation.py): product settings install no identity/auth app; `/api/v1/setup`, `/api/v1/setup/token`, `/api/v1/session` do not resolve and answer 404 `not-found`; no migration shipped, manifest empty; the Dockerfile copies neither `identity` nor `apidev` | PASS (6) | PASS |
| Exactly one account can complete onboarding | AC-03 (service level) | `test_concurrent_completions_create_exactly_one_administrator` (5 rounds × 16 completers at a barrier: 1 enrolled, 15 refused); `test_reissue_racing_completion_never_accepts_a_superseded_token` (10 randomised rounds, 5 completers + 3 reissuers) | PASS | PASS |
| Token rotation and expiry | AC-02, AC-06 | Reissue supersedes at commit; wrong, truncated, extended, digest-as-token and random tokens get the same reasonless refusal; superseded context refused with either token; expiry with a controlled clock (token at 60 min, context at 15 min); deterministic reissue blocked by an in-flight completion and then refused; issue after completion refused | PASS | PASS |
| Rollback preserves state | AC-07 | Failure in the second-factor step and a database error after the lock: no account, same state, version, digest and expiry; the same token completes afterwards; `enrolment-completion-failed` event | PASS | PASS |
| Setup credentials stay out of logs | AC-04, AC-50 (I1 paths) | `test_setup_secrets_appear_nowhere`: per-run token and password canaries absent from captured logs, command output and every database table; the digest absent from logs, output and (after completion) the database; `migrations-pg.sh` checks that the command run as `aegis_app` prints neither token nor digest | PASS | PASS |
| Policy | D2, D3 | Folded username and charset (two DB constraints); password minimum 12, maximum 256, common-password and similarity validators; refusals change nothing | PASS | PASS |
| Schema privileges; fresh, upgrade and restore traceable | AC-60, AC-61 (I1 part) | [identity_tests/migrations-pg.sh](../../../../backend/identity_tests/migrations-pg.sh), 27 checks: plan = 16 migrations; `makemigrations --check`; fresh; upgrade from the baseline (product settings, no `django_migrations`); tables owned by `aegis_migrator`, `aegis_app` DML only, no CREATE on the schema; 11 identity check constraints; enrolment row `open:0:-:-` after fresh install and upgrade; `identity.enrol issue` and `state` as `aegis_app`; `pg_dump`/`pg_restore` keeps the applied set, privileges and enrolment state | PASS ([log](logs/migrations-pg-local.txt)) | PASS |
| Planned product migration and manifest reconciliation | AC-60 (plan) | [planned-manifest.json](logs/planned-manifest.json): the 16 migration names and file hashes that the first identity release must list in `migrations` and `expand_safe` (`non_atomic` empty); the shipped manifest stays `[] [] []` and the product settings ship no migration | PASS | PASS |
| Contract parity (internal operation) | design §6 | `getSetupState` responses validated against the revision 6 draft schemas (`SetupState`, `Problem`, the `SetupUnavailable` example), `no-store`, `X-Request-ID`; unsafe methods refused; the draft's 429 is deferred to I2 (admission) and asserted as a recorded gap | PASS | PASS |
| Baseline regressions | — | ruff, ruff format, mypy (86 files), backend pytest 605 passed + 1 skipped (PostgreSQL contention, no DSN locally), schema parity 5 passed, `uv lock --check` ([log](logs/baseline-local.txt)) | PASS | PASS |

Full local test output: [identity-tests-local.txt](logs/identity-tests-local.txt) (48 passed).

**Recorded deviation.** The command name is `python -m identity.enrol` instead of ADR-034 D1's `aegis.identity.enrol`, because the package stays outside `src/aegis` until O1.

**Before O1** (PO-001, not started): real release migration through `aegisctl update` with the planned manifest; key ring reset interruption and restart safety across filesystem and database ordering; hardened host-only recovery and source policy; real K1 handling and C-15i on the exact image; contract parity for every revision 6 operation; both proxy modes; the relay half of AC-61.

## 3. CI

All on the tested revision `533cbc67…`:

- ci push run [50749687742](https://github.com/Patgart/AEGIS/actions/runs/50749687742): success.
  - `backend-postgres` (job 156603507947, official PostgreSQL 18.7 service at the Compose pin): identity tests 48 passed; `migrations-pg.sh` PASS (27 checks); the earlier WP-004 probes and the revision 6 draft check PASS ([extract](logs/ci-backend-postgres.txt)).
  - `backend checks` (job 156603508374): ruff, format, mypy (86 files), pytest 605 passed + 1 skipped including the 6 isolation tests, schema parity 5 passed.
  - secret scan, frontend checks, `k1-probe` and `k1-image-probe` on amd64 and arm64: success.
- deploy push run [50749687663](https://github.com/Patgart/AEGIS/actions/runs/50749687663): 807 ok on amd64 (job 156603507981) and arm64 (job 156603508282); the only mismatches are the two F-018 gates (`image-db.grype`, `image-proxy.grype`), as before I1.
- postgres-major-comparison run 50749687609: success.

## 4. Reproduce

From `backend/` with uv 0.13.15 and a disposable PostgreSQL (for example the Compose pin `docker.io/library/postgres:18-trixie@sha256:768da55b…` published on 127.0.0.1:55433):

```sh
AEGIS_TEST_PG_DSN="host=127.0.0.1 port=55433 user=postgres password=<throwaway> dbname=postgres" \
  uv run pytest -v -rA -p no:cacheprovider identity_tests --ds=apidev.identity_settings
PG_PORT=55433 bash identity_tests/migrations-pg.sh <postgres container>
uv run pytest -v   # product settings, includes tests/test_identity_isolation.py
```
