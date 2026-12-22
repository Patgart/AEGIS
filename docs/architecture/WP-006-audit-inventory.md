<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-006 — Audit event and sensitive data inventory (documentation only)

| Field | Value |
|---|---|
| Status | **Inventory for PO review** (DEV-056). Assignment [COORD-20261222-PO-004](../../project/AGENT_COORDINATION.md#coord-20261222-po-004--wp-006-audit-inventory). No shared schema, cryptographic design, storage, dependency or implementation is proposed for approval; WP-005 remains required before WP-006 implementation. |
| Requirements | ADM-019, ADM-021; anchors NFR-011, SEC-001, SEC-002, SEC-003 |
| Inputs | ADR-034 D4/D5/D9/D10, ADR-018 (Proposed), WP-005 design r2, `deploy/bundle/aegisctl`, `deploy/bundle/db-init/10-aegis-roles.sh` |
| Evidence | [wp-006-evidence](wp-006-evidence/): `check_inventory.py` verifies every producer claim against the code and every test claim against the tests; [generated identity event table](wp-006-evidence/inventory.md); [log](wp-006-evidence/logs/check-inventory.txt) |

## 1. Method

Claims are verified, not copied from documents. `check_inventory.py` parses `backend/identity/*.py` and finds every call that writes a `SecurityEvent.Action.<NAME>` (`SecurityEvent.objects.create`, `_event`, `_best_effort_event`); the inventory must list exactly those module/function sites, one row per action of the `EventAction` enumeration. It then checks that each test file named as asserting an event references the action in a file that queries events, and that every action listed as untested really has no such reference. Three wrong claims (wrong producer, false test claim, false gap claim) are each caught (log). Producers outside the identity package (installer, operational logs) were found by reading the code; they have no machine check yet.

## 2. Event producers

### 2.1 Identity events (`identity_securityevent`, ADR-034 D10; internal package only)

The [generated table](wp-006-evidence/inventory.md) lists all 19 actions with producer, actor, target format, outcome, client address, request id, write mode and asserting tests. Mapping to ADM-019 (actor, action, target, time, outcome):

| ADM-019 element | Column | Values today |
|---|---|---|
| Actor | `actor` (64) | account UUID, `host` (terminal commands; no operating-system user), `anonymous` (failed or refused web steps) |
| Action | `action` (64) | bounded by check constraint `identity_event_action_bounded` (19 values since `identity.0004`) |
| Target | `target` (64) | bounded formats only: `token-version:<n>`, `account:<id>`, `level:<x>`, `sessions:<n>`, `streak:<n>`, `<account id>:sessions=<n>`, `k=<key id>:a=<n>:s=<n>`, a reason class, or empty |
| Time | `occurred_at` | from the operation's clock; indexed |
| Outcome | `outcome` | `success`, `refused`, `failed` (check constraint) |
| Correlation | `request_id`, `client_address` | web request id; terminal attempt references `hr1-…`/`kr1-…`; client address from ADR-034 D7 (web only) |

Write modes: success events are written **in the same transaction** as the change they record (a rolled-back change leaves no success event); since F-062 this includes `sign-in-password-verified`, which `signin.password_step` writes in one transaction with the second-factor context (an audit failure leaves no context and the request fails closed with 503 `identity-unavailable`; §6 G8); refusal and failure events are **best effort** in a savepoint and never replace the caller's outcome (F-048).

### 2.2 Other producers (not in the identity table)

| Producer | What is recorded | Actor | Where / retention | Source |
|---|---|---|---|---|
| `aegisctl` update journal | update id, each step with UTC time, outcome; archived per update | none recorded (whoever runs the host command) | host state directory, then `evidence/<update id>/journal.json`; kept until the operator removes it | `deploy/bundle/aegisctl` (`set_journal`, `close_journal`, `archive_journal`) |
| `aegis_ops.update_marker` | update id, created, record digest, outcome, closed time | none | database (schema `aegis_ops`, written by the installer's bootstrap role; app has SELECT only) | `db-init/10-aegis-roles.sh`, `aegisctl` |
| `aegis_ops.recovery` | restored update id, dump and record digests, time | none | database | `db-init/10-aegis-roles.sh`, `aegisctl cmd_recover` |
| `aegisctl` console lines | `[aegisctl <UTC>] <message>` | none | terminal only | `aegisctl log()` |
| Operational logs `aegis.identity` | sanitised operation results and error classes (never values, F-052 rules) | none | container log driver | `backend/identity/*.py` |

The product application (`backend/src/aegis`: meta, jobs boundary, health, readiness) has **no audit producer**. No other module writes security events.

## 3. Sensitive fields and exclusions

| Item | Rule today | Verified by |
|---|---|---|
| Passwords, TOTP secrets and codes, recovery codes, enrolment tokens and their digests, session keys, user-agent strings | never in events, logs or output | `check_inventory.py` (no such event field); `test_secrets_and_view.py`, `test_sessions.py` (canaries in logs, database text, sessions, events), `test_terminal_diagnostics.py`, `test_recovery_terminal.py` |
| Usernames | not stored in events; an unknown name gives an empty target, a known one `account:<id>` | code (`signin._record_failure`) |
| Client address | personal data; stored for web events (`client_address`) | `test_boundary.py` (address values) |
| Account UUIDs in actor/target | pseudonymous identifiers, resolvable through `identity_account` | — |
| Key ids (`k=<16 hex>`) | non-secret identifiers of the K1 key | ADR-034 D4 |
| Admission refusals (429) | **excluded by design**: not recorded per request because their number is unbounded (I2 evidence) | `models.EventAction` comment |
| 403 `source-not-allowed`, 503 `identity-unavailable` | **not recorded**: `identity-unavailable` is declared but has no producer (§6 G1) | `check_inventory.py` |

## 4. Sensitive data categories (ADM-021, SEC-001–003)

| Category | Storage today | Protection | Recovery need |
|---|---|---|---|
| Password hashes | `identity_account.password` | Django PBKDF2 (ADR-034 D3) | database backup |
| TOTP secrets | `identity_totpdevice.sealed_secret` | AES-GCM under the K1 key ring outside the database (ADR-034 D4) | key ring **and** database from the same time; otherwise key ring reset + re-enrolment (I3c) |
| Recovery codes | `identity_recoverycode.digest` | keyed digest with the K1 ring | as TOTP |
| Enrolment token | `identity_enrolmentstate.token_sha256` | digest only, token shown once | none (reissue) |
| Session keys | `identity_sessionrecord.session_key_sha256` (digest); Django `django_session.session_key` holds the cookie value itself | registry digest; Django session table in the database | none (sign in again) |
| Admission keys | `identity_admissioncounter.key_digest` | HMAC under a subkey of `SECRET_KEY` | none (windows expire) |
| `SECRET_KEY`, database passwords | host secret files / environment (`AEGIS_SECRET_KEY`, `AEGIS_DB_PASSWORD_FILE`) | host file permissions | host backup set |
| Relay client CA and certificate keys | host files from `aegisctl relay-credentials` | host file permissions | host backup set |
| Integration credentials, sensitive report data (RUF) | **do not exist yet** (WP-007, WP-020+) | SEC-001/002 design pending (WP-006) | — |

## 5. Retention and recovery needs

- Identity events: ADR-034 D10 states 90 days, deleted opportunistically, but **no deletion exists** (`check_inventory.py` fails if one appears without an inventory update). Any future deletion must keep the newest `keyring-reset-completed` event (ADR-034 D10, I3c marker).
- Events are inside the database dump, so they are restored with it (I3a and I3c evidence: identical events after dump and restore). A restore therefore also restores the events of that time; events written after the dump are lost with the rest of the data.
- Installer journals and evidence live on the host and follow the host backup set; `aegis_ops` rows follow the database.
- Downgrades never discard events: reversing `identity.0003`/`0004` is refused once their events exist (fix forward, DEC-029).

## 6. Gaps (for WP-006 and earlier owners)

| ID | Gap | Owner / decision |
|---|---|---|
| G1 | `identity-unavailable` is declared but never produced; 503 answers and 403 `source-not-allowed` refusals leave no event. Under DEC-030-e they would be metrics plus sampled events, not per-request rows. | WP-006 design; WP-004 O1 |
| G2 | **Closed for the four sign-in actions by F-062 (COORD-20261222-PO-006):** `identity_tests/test_signin_audit.py` compares actor, action, target, time, outcome, client address and request id of `sign-in-password-verified`, `sign-in-completed`, `sign-in-failed` and `session-signed-out` field by field. The checker itself still only detects references (PO-005), so the other "tests" entries are references, not proven row assertions. | DEV (done for these four; PO review) |
| G3 | Restricted alteration (NFR-011) is not met: `aegis_app` has full DML on `identity_securityevent` (`migrations-pg.sh` asserts DML on every table), so the application role can change or delete events. | WP-006 storage design (needs PO approval) |
| G4 | Host actions have no attributable actor: identity events use `host`, installer journals and `aegis_ops` rows record none. | Principal decision pending (P1) |
| G5 | No retention job exists despite the 90-day statement; no export, integrity protection or access permission for events (`audit.view` is only proposed in WP-005). | WP-006 after WP-005 |
| G6 | Administrative actions of WP-005 (roles, bindings, memberships, service accounts, tokens, refusals included) have no producers yet; DEC-030-e requires full audit. | WP-005/WP-006 implementation |
| G7 | Installer producers (journals, `aegis_ops`) are not covered by the machine check. | DEV, with WP-006 |
| G8 | **Corrected by F-062:** `sign-in-password-verified` and the context are one transaction; an injected event failure leaves no context, answers 503 `identity-unavailable` and leaks neither the password nor the error text (`test_signin_audit.py`; the same test fails on the earlier code with an orphan context). | DEV (done; PO review) |

## 7. Pending principal decisions (not decided here)

- **P1** Actor for host actions: keep `host`, or record the operating-system user / an installer identity.
- **P2** Actor format for service accounts (WP-005): a principal kind prefix (`user:`/`service_account:`) or a separate column.
- **P3** Whether `anonymous` remains the actor of failed web steps once WP-005 principals exist.
- **P4** Whether the WP-006 store replaces or extends `identity_securityevent` (ADR-034 D10, DR-7).

## 8. Not done

No schema, storage, cryptography, dependency or retention job was made for WP-006. The G2 row tests and the G8 correction were made later under COORD-20261222-PO-006 (F-062).
