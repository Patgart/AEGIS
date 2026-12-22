# WP-009 backup and recovery discovery (offline)

| Field | Value |
|---|---|
| Assignment | [COORD-20261222-PO-015](../../project/AGENT_COORDINATION.md#coord-20261222-po-015--wp-009-backup-discovery) (offline discovery only) |
| Requirements | ADM-008, NFR-002, NFR-012, SEC-001, TGT-004 |
| Decisions and records | DEC-031 (key lifecycle, open), DEC-034 (backup consistency and key recovery, open), ADR-033 (installer, updates), ADR-034 D4/D9/D10 (key ring, reset, events) |
| Risks | RSK-008, RSK-016, RSK-017, RSK-028 |
| Status | DEV discovery for PO review. **No design is approved.** No product tooling, schema, dependency, cryptographic implementation, real data, live backup or restore is part of this document. WP-008 (worker quiescence) and PO design approval remain prerequisites for implementation. |
| Evidence | [wp-009-evidence/](wp-009-evidence/README.md): synthetic manifests and an offline checker of the rules proposed in section 5 |

## 1. What exists today

AEGIS has one backup-like mechanism: the **pre-update database dump** of `aegisctl update`
(ADR-033). It is taken with the writers stopped, bound to an update marker row and a signed
record, and restored only by `aegisctl recover` into a new database of the same installation.
It is not a backup product:

- database only (no configuration, secrets, certificates, Caddy state or key ring);
- unencrypted at rest (`AEGIS_HOME/evidence/<update-id>/backup.dump`, 0600 in a 0700 directory;
  [deployment.md section 6](../installation/deployment.md#6-ownership-of-keys-backups-and-evidence));
- usable only on the same installation and while its release records exist;
- no schedule (TGT-004 RPO 24 h is not met by it), no retention, no off-host copy.

Sources: `deploy/bundle/aegisctl` (`_capture`, `toc_digest`, `cmd_recover`), deploy suite
sections 25, 50, 55, 65, 66 and 68.

## 2. Inventory of backup inputs

"Class" says which backup kind must contain the item: **F** full, **D** database, **C**
configuration. "Restore" is what a restore to a fresh installation needs from it.

| # | Item | Location (source) | Class | Sensitivity | Restore note |
|---|---|---|---|---|---|
| I-1 | Application database (all schemas: Django `public`, `aegis_ops`, identity tables when installed) | Docker volume `<project>_dbdata`, database named in `state/current.json` (`compose.yaml` `dbdata`; `aegisctl` `current_file`) | F, D | Secret-bearing: identity secrets are sealed with K1 (ADR-034 D4); sessions; audit events; future reports | Logical dump (section 4.2); restored into a new database, never over the live one |
| I-2 | `aegis_ops.update_marker`, `aegis_ops.recovery`, installation identity | inside I-1 (`release_gate`, `schema_state`) | F, D | Integrity data | Carries the installation id that binds dump, ring and configuration (section 5) |
| I-3 | Installation settings `config/aegis.env` | `AEGIS_HOME/config/` (`aegisctl` `cmd_init`) | F, C | Low (site name, modes, ports) | Verbatim |
| I-4 | Trusted release signers `config/allowed_signers` | `AEGIS_HOME/config/` | F, C | Public keys; integrity-critical | Verbatim; a restore must not widen trust silently (compare with the operator's copy) |
| I-5 | Generated secrets: `aegis_secret_key`, `db_bootstrap_password`, `db_{migrator,app}_password`, `db_{migrator,app}_verifier` | `AEGIS_HOME/secrets/` 0700, files 0400 with owner UID 10001 or 999 (`generate_secrets`) | F, C | **Secret** | Verbatim with modes and owners; the database's role verifiers (in I-1 and the cluster) must match these passwords |
| I-6 | TLS material: operator certificate and key, ACME root, relay client CA | `AEGIS_HOME/certs/` (operator-owned) | F, C | **Secret** (keys) | Verbatim; may be re-issued instead (ACME) |
| I-7 | Caddy state: ACME account and certificates, internal CA root/intermediate keys | Docker volumes `caddydata`, `caddyconfig` (`compose.yaml`) | F | **Secret** (CA and ACME keys) | Optional: re-issuable; losing the internal CA changes the trust anchor clients pinned |
| I-8 | Registered releases (`release.json`, signature, bundle) and the loaded image | `AEGIS_HOME/releases/<release>/` 0700; Docker image store | F (reference) | Public artefacts | Back up the **reference** (release name, manifest SHA-256, image ID); re-obtain and re-verify the artefacts on restore rather than archive them (size) |
| I-9 | Installer state `state/current.json`, `state/journal.json` | `AEGIS_HOME/state/` 0700 | F | Integrity data | `current.json` is re-created by the restore; an **open journal blocks a backup** (section 3) |
| I-10 | Update evidence (`backup.dump`, `record.json`, `record.sha256`) | `AEGIS_HOME/evidence/<update-id>/` | Excluded by default (E-3) | **Secret** (full database) | Not needed for a fresh-install restore; retained on the host by policy |
| I-11 | Identity key ring (K1): active key, `active` file | `AEGIS_IDENTITY_KEYRING_DIR` (ADR-034 D4; host path to be fixed by O1) | F, separately protected (section 4.4) | **Key material** | Must be the ring that matches the dump (P-10: a pre-rotation dump with a later ring fails closed) |
| I-12 | Key ring reset artefacts: `.<ring>.reset-<attempt>/` staging, `.<ring>.reset-<attempt>.xid` (pending activation), `.<ring>.lost-<attempt>.xid` (loss declaration), `.<ring>.retired-<attempt>/` (retired ring) | ring parent directory (`identity/keyring_reset.py`, ADR-034 D9, DEC-029/033) | F, key-material class | **Key material** (retired and staged keys) | See section 3 (pending, declared, retired) |
| I-13 | Restricted-permission state (WP-006 NOLOGIN roles, grants, owner settings) | cluster roles and catalogs (WP-006 proposal; not implemented) | F, D (roles are cluster-level, **not** in a per-database dump) | Integrity data | Roles are re-created by the installer (`db-init/10-aegis-roles.sh`), grants come from migrations; the dump's ACL section must be checked against them |
| I-14 | Audit retention pins (newest completed reset event, open attempts, enrolment evidence pinned until migration disposition) | inside I-1 (ADR-034 D10 note, DEC-029/033, WP-006 P1–P4) | F, D | Integrity data | Must survive a restore unchanged; no retention may run between dump and restore |
| I-15 | Future report data, RUF bodies, evidence files, worker queues | not yet existing (WP-008, WP-025, WP-067) | F, D (and file store) | **Sensitive** (RSK-028) | Gap G-5: file store and retention-aware backup are future work |

Exclusions (proposed):

| # | Excluded | Reason |
|---|---|---|
| E-1 | Container images and release bundles (I-8 artefacts) | Re-obtained from the signed release; the archive records the reference and digests |
| E-2 | Logs (stdout JSON logs, DEC-033) | Not authoritative; held by the operator's log system |
| E-3 | Update evidence dumps (I-10) | Same content as I-1 at an older point; doubling secret data in the archive |
| E-4 | Caddy state (I-7) in the **configuration** backup | Re-issuable; included only in the full backup, operator-selectable |
| E-5 | Staging directories of never-committed reset attempts | Contain unused keys; handled by the D9 operator review, never archived automatically |
| E-6 | Broker or cache contents (future Valkey) | Not authoritative (AGENTS.md section 7) |

## 3. States that a backup must refuse or carry

| State | Where it is visible | Proposal |
|---|---|---|
| Open update journal (`state/journal.json` not finished) | installer | **Refuse** the backup: the selected database may be about to change (ADR-033 stop states) |
| Pending key ring activation (`.<ring>.reset-<attempt>.xid` present; reset committed, ring not activated or not confirmed, F-061) | ring parent + newest `keyring-reset-completed` event | **Refuse** the backup until the reset run confirms activation; otherwise the archive pairs a dump that needs the new key with a ring that may hold the old one |
| Declared loss (`.<ring>.lost-<attempt>.xid`, DEC-029/033 exit 4) | ring parent | **Carry** it in the key-material part (it records why the previous marker exists) and record it in the manifest; restore keeps it with the lost record (DEC-029: keep marker and lost record together) |
| Retired rings (`.<ring>.retired-<attempt>/`) | ring parent | **Carry** them, restricted like the ring, until an explicit audited disposal exists (DEC-029: retired rings restricted until audited disposal; none implemented). They are needed to open any older dump |
| Ambiguous reset attempt (unknown or malformed staging/xid evidence, F-060) | ring parent | **Refuse** (the reset itself refuses such states; operator review of ADR-034 D9 first) |
| Maintenance exclusion not held / writers running | `pg_stat_activity`, compose state | **Refuse** a consistent backup (section 4.1); future workers must be quiesced (WP-008 prerequisite) |
| Restricted-permission drift (grants differ from migrations) | catalogs | **Record** the ACL digest (`schema_state` `acl`); restore gate compares it |

## 4. Proposals

### 4.1 Consistency boundary

The unit of consistency is **one backup set** = {database dump, key-material part,
configuration part, manifest}, all taken inside one **maintenance window** of the
installation:

1. take the installer lock (`aegisctl` `locked()`), refuse on an open journal;
2. stop writers: app and (future) workers and scheduler quiesced, the same way `update`
   quiesces (`inst.quiesce()`); WP-008 must provide a worker drain with a bounded wait and a
   visible state;
3. refuse on a pending ring activation or an ambiguous reset attempt (section 3);
4. read the ring (active key id, all key ids, retired and declared artefacts) and the newest
   completed reset event from the database; they must agree with the K1 loader's view (the same
   rule as `keyring-reset-incomplete`);
5. dump, copy configuration and key material, write the manifest with every digest;
6. restart.

Alternative B: online dump (`pg_dump` is a consistent snapshot by itself) while the app runs,
ring copied under the same advisory lock the reset uses. Shorter downtime, but the ring and the
dump can still straddle a rotation or reset unless every key change takes that lock and the
manifest records the newest reset event id at dump time. **DEV recommends A for v0.1** (simple,
matches the update path; the downtime is the dump duration) and B as a later optimisation once
all key changes are lock-protected.

### 4.2 Supported dump client

| Option | Pros | Cons |
|---|---|---|
| **A. `pg_dump`/`pg_restore` inside the pinned `db` container** (as `update` does today) | Client version = server version (PostgreSQL 18 pin); no new image; already tested (sections 25, 65, 66) | Ties the archive to the server major; a fresh install on a newer major restores with a newer `pg_restore` (supported direction) |
| B. Client in the app image (`postgresql-client` Debian package) | Independent of the db container | New runtime packages in the app image (scan surface), version skew with the server pin |
| C. Physical backup (`pg_basebackup`) | Fast, point-in-time capable | Same major only, larger, more operator complexity; not homelab-simple |

**Recommendation: A**, custom format (`-Fc`), `--no-owner` is **not** used (owners are part of
the restricted-permission state); the manifest records server and client version and the TOC
digest (already computed by `toc_digest`).

### 4.3 Archive format and version

A single archive file `aegis-backup-<installation>-<UTC>.tar` (uncompressed tar of
already-compressed members) containing `manifest.json`, `db.dump`, `config/…`,
`keys.enc` (section 4.4). `manifest.json` carries `format: "aegis-backup/1"`; a reader refuses
unknown major formats and unknown fields in security-relevant sections. The manifest is the only
member read before decryption and integrity checks. Example: [full manifest](wp-009-evidence/manifests/full-ok.json).

### 4.4 Key custody and encryption options

The archive contains secrets (I-5, I-6, I-7) and key material (I-11, I-12); ADM-008 requires
encrypted archives. **No cryptographic implementation is proposed here** (out of scope);
options for the PO and the human owner:

| Option | Description | Custody | Notes |
|---|---|---|---|
| **E1. age (X25519 recipients)** | Archive encrypted to one or more operator public keys; private key held offline | Operator, off-host | Small, auditable tool; new host dependency (decision); recipient list in the manifest |
| E2. K1 (`cryptography`) AES-256-GCM with a backup key derived from an operator passphrase (scrypt) | Uses the approved K1 library already in the image | Operator passphrase | No new dependency; passphrase strength and KDF parameters become a security decision; implementation needs specialist review |
| E3. Operator-supplied encryption (no AEGIS encryption; documented requirement to store on encrypted media) | Simplest | Operator | Does not meet ADM-008 "encrypt archives" by itself |

Separate custody of key material: the **key ring must never be protected only by a key that is
stored inside the same archive or on the same host**. Proposal: one archive, key-material part
(`keys.enc`) encrypted to the same recipients, plus an optional split where the operator keeps
the ring backup on separate media (manifest records the ring digest so the pair is verifiable).
**DEV recommends E1** with the recipient public key in `config/` and the private key offline,
subject to the dependency decision; E2 if no new host dependency is acceptable.

### 4.5 Fresh-install restore validation

Restore target: a **fresh installation** (`aegisctl init` on a new host, same or newer release).
Proposed order, each step refusing without change:

1. decrypt; verify every member digest against the manifest; verify the manifest format;
2. check the installation binding: the manifest's installation id, dump TOC digest, newest
   completed reset event id, ring active key id and key ids **all come from the same set**
   (stale or mixed pairs refused, section 5);
3. check release compatibility: the archive's schema state (applied migrations) must be
   supported by the target release (same or newer; newer migrates forward through the normal
   gate, ADR-033); a newer archive on an older release is refused;
4. restore secrets and configuration with modes and owners; restore the ring and retained
   artefacts with 0700/0600;
5. create a new database, `pg_restore --exit-on-error`, record `aegis_ops.recovery` (as
   `cmd_recover` does);
6. run `release_gate --mode recovery` and a K1 self-test (open one sealed secret per key id
   referenced) before cutover; only then select the database;
7. identity sessions: whether restored sessions stay valid is **decision D-6** (DEV recommends revoking all).

## 5. Manifest rules (proposed) and synthetic examples

The [synthetic manifests](wp-009-evidence/manifests/) and the offline checker
[check_manifests.py](wp-009-evidence/check_manifests.py) exercise these rules (no real data;
all digests are synthetic):

| Rule | Refusal class |
|---|---|
| R1 format major is `aegis-backup/1`; required sections present | `format-unsupported` |
| R2 every listed member has size and SHA-256; archive member set equals the listed set | `archive-incomplete` / `archive-corrupt` |
| R3 `binding.installation_id` equals the dump's `aegis_ops` installation id and the configuration's | `mixed-set` |
| R4 `binding.newest_reset_event` in the database equals the ring's `marker_event`; ring active key id equals the event's key id | `stale-pair` |
| R5 every key id the database references is present in the ring or the retained retired rings | `missing-key` |
| R6 no pending activation (`pending_activation` empty); declared losses carried with their lost record | `pending-activation` |
| R7 schema state supported by the target release (same or older migrations than the target knows) | `incompatible-release` |
| R8 a restore journal must reach `completed`; any other recorded step on start refuses a second restore into the same target and leaves the previous selection | `interrupted-restore` |

## 6. Partial restores: what each cannot recover

| Restore of | Recovers | Cannot recover |
|---|---|---|
| Database only (D) | All application rows, audit events, sealed identity secrets (still sealed) | Secrets and verifiers (role passwords must be re-generated and the roles reset); TLS; **identity second factors without the matching ring** (fail closed; then key ring reset + host recovery per account, ADR-034 D9) |
| Configuration only (C) | Settings, signers, secrets, certificates | Any data; the database roles' verifiers live in the cluster |
| Key material only | Ring and retired rings | Nothing on its own; useful only with the dump of the same set |
| Database + configuration without key material | Service starts | All TOTP and recovery codes (every account `needs_reenrolment` after a reset) |
| Full set on a newer release | Everything, migrated forward | Rollback to the older release (ADR-033: an image revert does not reverse a migration) |

## 7. Test plan

| Case | Expected | Requirement | Existing evidence | Gap |
|---|---|---|---|---|
| T-1 stale pair: dump after a key ring reset, ring from before | refused `stale-pair`, no change | NFR-012, SEC-001 | P-10 (pre-rotation dump with later ring fails closed); `test_keyring_reset_restore.py` (real dump/restore) | Archive-level binding check (R4) not implemented |
| T-2 mixed set: dump of installation A, configuration of B | refused `mixed-set` | NFR-012 | `cmd_recover` binds dump to record/installation | Configuration binding |
| T-3 missing key: a referenced key id absent from ring and retired rings | refused `missing-key`; with `--accept-loss` (decision) a reset path | NFR-012, SEC-001 | K1 loader fails closed (`identity_tests`) | Pre-restore check (R5) |
| T-4 corrupt archive: one byte changed in `db.dump` | refused `archive-corrupt` before any write | ADM-008 | `cmd_recover` digest and TOC checks (section 65) | Archive container check |
| T-5 incomplete archive: member missing or truncated | refused `archive-incomplete` | ADM-008 | — | All |
| T-6 interrupted restore: kill at each step of 4.5 | target unchanged or resumable; previous selection kept | NFR-012, RSK-016 | sections 55, 65 (interrupted update/recovery) | Restore journal |
| T-7 compatible upgrade: archive from release N restored on N+1 | migrated forward through the gate | NFR-012, ADR-033 | section 66 (cross-image restore) | Fresh-install path |
| T-8 independent recovery: fresh host, archive and offline recipient key only | service ready, one synthetic TOTP opens, audit chain intact, pins unchanged | ADM-008, TGT-004 | — | All (drill) |
| T-9 pending activation at backup time | backup refused | DEC-029 | i3c pending tests (F-061) | Backup-side check |
| T-10 declared loss and retired rings carried | restored with marker and lost record together; retired rings 0700 | DEC-029/033 | `test_keyring_reset_declaration.py` | Archive carriage |
| T-11 restricted permissions after restore | ACL digest equals the migrated state; NOLOGIN roles present | WP-006 | `schema_state` `acl`; WP-006 SQL proof | Roles are cluster-level |
| T-12 RPO: scheduled backup every 24 h; RTO drill under 2 h | measured | TGT-004 | — | Scheduler and drill |

## 8. Decisions needed

| ID | Decision | DEV recommendation |
|---|---|---|
| D-1 | Consistency boundary: maintenance window (A) or online (B) | A for v0.1 |
| D-2 | Dump client: db container (A), app image (B), physical (C) | A |
| D-3 | Archive encryption: age (E1, new host dependency), K1 passphrase (E2), operator-only (E3) | E1, else E2 |
| D-4 | Key-material custody: same archive with same recipients, or mandatory split | Same archive, optional split, ring digest in manifest |
| D-5 | Caddy state in the full backup by default | Yes (internal CA continuity); excluded from C |
| D-6 | Sessions after restore: keep or revoke all | Revoke all (fresh installation, new secret key unless restored) |
| D-7 | Missing-key restore: refuse only, or offer a documented reset path | Refuse; reset is a separate operator step (ADR-034 D9) |
| D-8 | Retired-ring disposal policy (needed before archives can age out) | Separate audited procedure (DEC-029) |
| D-9 | Retention and off-host copy of archives (RSK-028) | Operator policy; AEGIS records, never deletes |

## 9. Gaps and limits of this discovery

- G-1 no backup command, scheduler or archive format exists; G-2 no restore-to-fresh path
  (only `recover` within an installation); G-3 worker quiescence depends on WP-008; G-4 the key
  ring host path and O1 wiring are not fixed; G-5 future file stores (reports, evidence) are not
  inventoried; G-6 cluster-level roles are outside a per-database dump.
- Verified here: the inventory against the repository sources named in each row; the manifest
  rules against synthetic examples (checker). Not verified: any real backup, restore, timing,
  size or encryption behaviour.
