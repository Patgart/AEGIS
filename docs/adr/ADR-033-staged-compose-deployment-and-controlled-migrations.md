<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-033 — Staged Compose deployment, proxy modes and controlled migrations

| Field | Value |
|---|---|
| Status | **Accepted for WP-002 design.** Implementation verification pending. |
| Date / proposer | 2026-12-14, DEV (r1 at `0ac011c1d401`; r2 at `0280a786eadf`, DEV-008; r3 in DEV-009) |
| Approver | PO, 2026-12-14, reviewed `fa8a88778f4228b451eb21e6f711cb722693e5095aa52fb5987c7d3a300547c5`: DEC-027 D-07 (proxy) and the WP-002 portion of DEC-028 (migration ownership and recovery). Gunicorn approved by the human project owner (DEC-053). |
| Related | ADR-001, ADR-002, ADR-005, ADR-015, ADR-019, ADR-027, ADR-029, DEC-027 D-13, DEC-032, DEC-034, DEC-050, DEC-053, ADM-012, ADM-016, NFR-001, NFR-005, NFR-010, NFR-013, SEC-005, SEC-007 |
| Evidence | [WP-002 design r3](../architecture/WP-002-deployment-design.md); [probe runner and recorded runs](../architecture/wp-002-evidence/README.md) |

## Context

ADR-002 makes Docker Compose the primary deployment. ADR-019 forbids an unrestricted Docker socket, and ADR-029 requires host-side updates. ADM-016 needs an integrated or existing proxy, custom certificates and optional ACME. NFR-013 needs controlled migrations and recovery from failed ones. PO-008 found that the r1 existing-proxy overlay gave the app egress and trusted forwarding headers without verifying the hop (F-012), and that r1 treated every failed release as needing only an image rollback (F-011).

## Decision

1. **Services for v0.1:** `db`, `migrate` (one-shot), `app` (gunicorn), `proxy` (Caddy 2) and the `proxy-init` one-shot. Worker, broker and scheduler arrive at WP-008 (D-13).
2. **Hardening for every service:** non-root, except `proxy-init` (root, only `CAP_CHOWN`, no network, no host bind, non-recursive `chown` of the two Caddy volumes, exits); read-only root filesystem; `cap_drop: ALL`; `no-new-privileges`; no Docker socket; no privileged mode. The proxy binds 443 inside its namespace through the namespaced sysctl `net.ipv4.ip_unprivileged_port_start=443`, not through a capability.
3. **Networks:** `backend` and `edge` are internal in every mode. Only the proxy joins `ingress`. No app or database port is published in any mode.
4. **Proxy modes, both through Caddy:**
   - integrated: Caddy terminates public TLS;
   - relay: the operator's proxy terminates public TLS and must present a client certificate from the installer-generated operator-proxy CA; Caddy rejects every other client in the handshake.
5. **Trust rule:** the app trusts `X-Forwarded-Proto` only because its only peer on `edge` is Caddy. Caddy has no `trusted_proxies`, replaces client `X-Forwarded-For/-Proto/-Host` and removes `Forwarded`, `X-Real-IP` and `X-Forwarded-Port`.
6. **Certificates:** exactly one source per install, selected by `AEGIS_TLS_MODE`: operator files, Caddy internal CA, or ACME with a mandatory directory URL and account email (one issuer, no implicit fallback).
7. **Migrations:** only the `migrate` job applies them, as `aegis_migrator`, under a PostgreSQL advisory lock. `/readyz` reports pending migrations as not ready. Each release ships a manifest of its migrations, marking expand-safe and non-atomic ones.
8. **Maintenance invariant:** v0.1 has no zero-downtime update. The installer stops every application writer and confirms zero runtime database sessions before capturing the update record and the backup. Writers stay stopped until the migration job succeeds, the release gate allows the previous release, or the recovery gate allows cutover. The record and the dump therefore describe one consistent recovery point.
9. **Installer-owned evidence:**
   - schema `aegis_ops`, owned by the bootstrap role and only readable by the runtime role, holds the installation ID, one marker per update and recovery attestations;
   - the migration job stores the SHA-256 of each applied migration file and refuses to run if an applied migration has none;
   - the installer writes an update record (`aegis-update-record/1`) binding update ID, installation ID, database name, OID and schema, previous and target artifacts (release, migration file hashes, manifest lists, image), applied migrations with hashes, table shape and data fingerprints, the maintenance evidence and the backup's size, SHA-256 and catalogue digest. It keeps the record's own SHA-256 separately.
10. **Update procedure (host-side, administrator-initiated):**
    1. stop writers; insert the update marker; capture the record; take and hash `pg_dump -Fc`;
    2. pull pinned and verified images;
    3. `compose run --rm migrate`;
    4. on success, `compose up -d --wait` and check readiness;
    5. on failure, run the release gate in update mode from the target image. It first validates the record against the installer's digest and the live installation, database, latest update marker, artifacts and migration integrity; any missing, stale, wrong-target or unverifiable evidence is `STOP_UNVERIFIED`. Only then it classifies: `PREVIOUS_EXACT` or `PREVIOUS_COMPATIBLE` (the previous release may start; resume needs byte-identical applied migration files) or `RESTORE_REQUIRED`.
    6. On `RESTORE_REQUIRED`: verify the dump against the record, restore it into a new database, check the catalogue, attest the restore, and run the gate in recovery mode from the previous image. Cut over and start the previous release only on `RESTORED_VERIFIED`.

    A single `compose up` is not the update path.
11. **Recovery boundary:** image rollback is never presented as schema rollback. A restore goes into a new database; the failed database is kept for analysis. Without a valid record the only path is a manual, investigated restore. Full recovery including files and keys is WP-009.

## Consequences

- **Security:**
  - App, migration job and database have no route off the host in either proxy mode. Only the proxy has egress (for ACME); restricting it further is a host firewall matter.
  - Forwarding headers cannot be injected by clients, by an untrusted local process or, in relay mode, by any peer without the operator client certificate.
  - In relay mode the app does not see end-user client addresses until Caddy is configured to trust the authenticated relay peer (not yet tested).
- **Operations:**
  - The installer generates per-principal secrets, the operator-proxy client CA and certificate, and encodes the maintenance window, the update record, the gate and the gated restore.
  - Every update is a maintenance window. A lost or altered record turns an automatic recovery into a manual one.
  - Operators of relay mode must configure a client certificate in their proxy.
  - Release engineering must maintain the migration manifest; the gate refuses to run if it differs from the migration graph.
- **Complexity:** two one-shot services, three small management commands (locked migrate, schema state, release gate), one installer-owned schema and one database init script. The data fingerprint is a full scan of the previous release's tables.

## Validation plan

Implement the probe assertions as the WP-002 deployment test suite in CI on amd64 and arm64: clean install in both proxy modes; privilege, network and egress assertions; header sanitisation and relay denial cases with a real operator proxy; ACME issuance against a local ACME CA; concurrent migrations; atomic, partial and non-atomic failures with gate decisions, resume and fresh restore gated before cutover; refusal of missing, tampered, foreign, stale, wrong-database, wrong-artifact, unattested and modified evidence and of a corrupted backup; SBOM and scan gate; and an IPv6 network test (not yet run).

Implementation evidence (DEV, for PO review; COORD-20261214-PO-011, PO-012): the suite is `deploy/tests/run-deployment-tests.sh`, run by `.github/workflows/deploy.yml` on amd64 and arm64, including IPv6. After PO-012 it also covers restart-safe finalization (interruption and retry at marker closure, selection, service start and journal closure for completed updates, previous-release restarts and restored cutovers, with writes after service start kept and no second cutover), an interrupted restore that is abandoned and never selected, release staging (a staged copy changed before verification is refused before load; later changes to the source have no effect), refusal of a validly signed twin release with the same name and migrations but another image identity before the gate or a restore, and per-image, per-architecture SBOM and scan of the app, PostgreSQL, Caddy and BusyBox images with dispositions scoped to package version, artifact and platform. Results per revision are in the DEV handoffs in `project/AGENT_COORDINATION.md`.

## PO review disposition

Approve the staged topology, proxy trust boundary and r3 recovery contract. The implementation must serialize the complete host-side maintenance operation, enforce writer shutdown before capture, protect the record and its independently stored digest from application writes, and bind the actual pinned previous and target image digests. The probe uses one image for simulated releases. Verify restore and privileges before cutover on the actual deployment. See [COORD-20261214-PO-011](../../project/AGENT_COORDINATION.md#coord-20261214-po-011--wp-002-design-approval-and-implementation-assignment).

At the first implementation review (`1e5db57ee444f76c4dd970567e053a648d8606b49d88d8785d4318a677c1e63a`), product deployment CI was approved within WP-002. F-015 and F-016 require proof of restart-safe finalization and continuous binding of the exact signed artifacts across release registration, failure decisions and recovery. No change to this ADR's accepted design. See [COORD-20261214-PO-012](../../project/AGENT_COORDINATION.md#coord-20261214-po-012--wp-002-implementation-review-and-correction).

At the correction review (`71e402b01835edb642e2371488e2c47130ab01dca5e842d92bfeb2dfadcc4ad1`), PO confirmed the staged artifact binding in source. Before implementation acceptance, verify fail-closed migration quiescence during recovery and late finalization across changed database pins. Scan every deployed image at the candidate digest. See [COORD-20261214-PO-013](../../project/AGENT_COORDINATION.md#coord-20261214-po-013--wp-002-correction-review-and-image-remediation).

At review of `70f0b2f6956157bed4135ff9c948f935ac8a260dbeb6a789100f78c6c5ad65e4`, PO verified the recovery correction in source and the derived-image smoke study logs. DEC-054 permits a disposable integration candidate. The existing deployment design and required service roles remain in force. A product image change requires review of exact digests, signed provenance, operational effect, full deployment and recovery evidence and the applicable authority. See [COORD-20261214-PO-014](../../project/AGENT_COORDINATION.md#coord-20261214-po-014--wp-002-review-and-image-candidate-assignment).

At review of `f3f777781f8d7e9e41b2f1cfada495c0e0ee6d4f24a27cb87749e0ad6f99fe71`, PO accepted the runtime evidence for the exercised fixture paths. DEC-055 selects the single-trust-root signed archive approach for an isolated multi-image candidate. Verify every mandatory image and the bundle against the signed manifest before loading, confirm offline deployment without a registry, and prove official-origin restore and cross-image transitions. Existing adopted image roles and product pins remain in force pending adoption. See [COORD-20261215-PO-001](../../project/AGENT_COORDINATION.md#coord-20261215-po-001--wp-002-candidate-review-and-signed-package-assignment).

DEC-057 supersedes bundled third-party runtime archives. The signed AEGIS bundle pins official PostgreSQL, Caddy and BusyBox images by digest for Compose pulls. Any offline pre-staging is operator-managed outside the AEGIS package and tracked under ADM-017/WP-068. Verify the selected official images, startup failure on unavailable dependencies and the update and restore paths before accepting WP-002. See [COORD-20261216-PO-001](../../project/AGENT_COORDINATION.md#coord-20261216-po-001--wp-002-official-image-review-and-assignment).

The app-only release path was reviewed in `6157e899d06fdfc0e71fdfbf16249ac43a81c17842bed7290ce720be3c242b48`. DEC-057 requires Compose to pull verified official runtime images. Correct the installer pull entry point and verify that a missing or invalid required digest prevents activation while preserving the previous release and database. See [COORD-20261216-PO-002](../../project/AGENT_COORDINATION.md#coord-20261216-po-002--wp-002-compose-pull-and-scan-recheck).

At review of `d3a0a0d8376e469258423c2058c8083e31386dff86bcee03e6883c52ac940ccc`, the installer uses Compose to retrieve missing official image pins. Before any workload or database service change, resolve the images required for the specific update or recovery phase. Test missing-image refusal and preserve the release and database selection. See [COORD-20261216-PO-003](../../project/AGENT_COORDINATION.md#coord-20261216-po-003--wp-002-resolve-preflight-and-official-image-gate).

At review of `f97a967f4d78d42566933cdf1f9539902c50358bda1991b62f2de31a5965e660`, the phase-specific image preflight was verified in sections 65 and 69 on both architectures. Continue to verify refusal and resume for any change of official database or proxy pins. Product acceptance remains blocked on the official image scan gate. See [COORD-20261216-PO-004](../../project/AGENT_COORDINATION.md#coord-20261216-po-004--wp-002-recovery-closure-and-official-image-blocker).

## Implementation notes for PO review (DEV-098, COORD-20261225-PO-010/011, DEC-076)

Not accepted; recorded so the review sees every change to decisions 9 to 11 in one place. No journal
step, record field, marker or attestation format and no outcome code changes.

- **Session invalidation before selection (decision 10 steps 4 and 6; ADR-034 D5).** On success of the
  migration job and on `RESTORED_VERIFIED`, before the journal records `finalizing`, `aegisctl` decides
  from the record's applied migrations and the selected release's signed manifest whether the selected
  database must lose every sign-in session (store transition to `identity.0005`; every restore of a
  database with identity). It runs `identity.sessions invalidate` with the selected image while writers
  are stopped, after checking that the database carries this update's open marker or recovery
  attestation, and verifies that the session tables are empty. Any failure stops before selection
  (update: exit 4, journal unchanged, `resolve` repeats it; recovery: `recovery-refused`, exit 4, a new
  `recover` uses a fresh database). It never runs once `finalizing` is recorded. Operator view and
  failure matrix: [updates-and-recovery §4a](../administration/updates-and-recovery.md).
- **F-098, recovery gate table shapes (decision 9).** PostgreSQL deparses a check constraint
  `(col)::text = ANY ((ARRAY['a'::character varying, …])::text[])` (Django `IN` on a varchar column)
  differently after `pg_dump`/`pg_restore`, so the recovery gate refused every restore of a database
  with identity (`table shapes differ from the recovery point`; seen on a real restore in suite section
  88 W). `aegis.ops.state.canonical_shape_item` rewrites exactly that form to the restored one before
  fingerprinting; every other item is compared verbatim. Tests: `backend/tests/test_state_shape.py`,
  `identity_tests/migrations-pg.sh` (fingerprints equal after a real restore, raw text differs as a
  control), suite section 88 W (five real recoveries). Cross-version effect: the recovery gate runs in
  the record's previous release (same fingerprint code as the capture), but the update-mode gate runs in
  the target image (decision 10.5). A failed update from an image without the correction to one with it,
  on a database that has such a constraint, therefore sees a shape difference and decides
  `RESTORE_REQUIRED` instead of a previous-release outcome: fail safe, never a wrong previous-release
  decision. Only identity has such constraints; the product release ships no migrations, so no product
  installation is affected (seen locally in section 88 I10 with a product image built before the
  correction; in CI every image is built from the same revision).
- **F-099 correction (PO-013 item 3, DEC-079 item 2).** The check that every session table required by
  the evidence exists (the record's applied migrations, plus the target's for a completed update) now
  runs before the "not needed" return, so an ordinary update that keeps sessions is also refused when
  such a table is missing; previously only outcomes that invalidate were checked. A new fault point
  `sessions-before-check` (after quiescence, before the binding check) lets the suite make the evidence
  wrong in the database about to be selected. Real-PostgreSQL cases in suite section 88 Y: contradictory
  session rows (identity-free capture), an update marker and a recovery row that name another record,
  missing `identity_pendingsecondfactor` on an ordinary update and missing `identity_digestsession` on a
  restore; each stops with exit 4 before selection with the journal and earlier evidence unchanged and
  nothing serving, and the retry finishes. A real browser's session from before the restore is refused
  after it. No journal step, record field, marker, attestation or exit code changes.
- **Identity key ring pairing (DEC-082, COORD-20261226-PO-001 item 4; isolated).** The record keeps
  format `aegis-update-record/1` (every existing gate reads it) and gains a field `keyring` that
  `aegisctl` alone interprets: `aegis-keyring-pairing/1` with the active selector, the complete key set
  and content digests (identity applied at capture) or `present: false`; the ring is copied to
  `evidence/<update>/keyring/`. `recover` verifies that copy before anything changes, stops when the
  live ring differs unless `--restore-keyring` is given (journal step `ring-restoring`, resumable by
  `resolve` and `recover`), and before cutover proves with `identity.keyring_check` that the restored
  database opens every sealed secret with the ring (a refusal is `recovery-refused`, exit 4). Legacy
  records without the field are accepted only when their applied migrations show no identity.
  `identity init`, `keyring-check`, `keyring-reset` and `recover <username>` are new host commands;
  every app container of a release that mounts the ring requires the ring intact. Details:
  [custody.md](../architecture/wp-004-evidence/po001/custody.md); runbook section 4b.
- **DEC-083 isolated full-build candidate (COORD-20261226-PO-002, DEV-101).** A second, disposable
  release built by the actual tooling (`deploy/candidate/build-candidate.sh`: `build-image.sh` with the
  candidate shell, the identity layer, a patched scratch bundle, `build-release.sh`), installed and
  updated by the unchanged gate, journal and recovery in suite section 88 (I, R, U). Proven on it: an
  update interrupted at `migrating` is closed by `resolve` with `PREVIOUS_EXACT` (exit 2, previous
  release restarted) and `recover` refuses without `RESTORE_REQUIRED`; an identity-bearing
  `RESTORE_REQUIRED` update is recovered with the key ring pairing and session invalidation; going
  back to a release without identity is refused by the migration gate. New host commands
  `identity setup-token` and `identity source-policy` take the installation lock and refuse during
  an open update; the configuration key `AEGIS_ADMIN_SOURCE_CIDRS` is validated on every load. No
  journal step, record field, marker, outcome or exit code changes; the product release and bundle
  are unchanged. Details: [candidate.md](../architecture/wp-004-evidence/po002/candidate.md).
- **F-106 fresh identity install (COORD-20261226-PO-003, DEC-084, DEV-102).** `install` of a release
  that needs the key ring now runs the ring check (`require_ring`, as every start) before it creates
  a network, starts the database, migrates or selects; before, a missing ring was found only at
  start, after the migration and selection, and `identity init` (first use only) then refused.
  Crash-test points `install-migrated` and `install-selected`: an install interrupted after the
  migration is run again (migrations are idempotent), one interrupted after the selection is
  completed by `start`. Proven in suite section 88 installations F and G (fresh, no prior product
  install); runbook 4c.
- **DEC-085 standard product integration (COORD-20261226-PO-004, DEV-103; for PO review, not
  activated).** The product release itself now carries identity: `build-image.sh` ships
  `backend/identity` at `/app/src/identity`, `aegis.settings` installs it, and the product manifest
  (`0.1.0.dev1`) lists the 20 expand-safe identity, account and session migrations. The product
  bundle passes `AEGIS_CLIENT_TRUST`, `AEGIS_RELAY_TRUSTED_CIDRS`, `AEGIS_ADMIN_SOURCE_CIDRS` (all
  rendered by `aegisctl`) and mounts the key ring read-only, so the ring rules above apply to every
  product install and update; the DEC-083 candidate build (`deploy/candidate/`) and its bundle
  patch are removed. Section 88 upgrades the accepted pre-integration product (`0.1.0.dev0`, built
  from `4b7d1b2` with its own build script and bundle) to the product in I, R and U and installs the
  product fresh in F and G; the core sections run `aegisctl identity init` after every `init`. No
  journal step, record field, marker, outcome or exit code changes. Operator step: runbook 4c
  ("Updating to the first product release with identity"). Evidence:
  [dec085/README.md](../architecture/wp-004-evidence/dec085/README.md).

## Rollback / reversal

Every choice above is a Compose or configuration change before v0.1 is released. After release, changing the migration ownership model, the proxy trust rule or the gate needs a new ADR.
