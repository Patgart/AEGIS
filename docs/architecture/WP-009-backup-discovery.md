# WP-009 backup and recovery discovery (offline)

| Field | Value |
|---|---|
| Assignment | [COORD-20261222-PO-015](../../project/AGENT_COORDINATION.md#coord-20261222-po-015--wp-009-backup-discovery) (offline discovery only); F-070 correction under [COORD-20261222-PO-018](../../project/AGENT_COORDINATION.md#coord-20261222-po-018--wp-009-discovery-correction) (DEV-067) |
| Requirements | ADM-008, NFR-002, NFR-012, SEC-001, TGT-004 |
| Decisions and records | DEC-031 (key lifecycle, open), DEC-034 (backup consistency and key recovery, open), ADR-033 (installer, updates), ADR-034 D4/D9/D10 (key ring, reset, events) |
| Risks | RSK-008, RSK-016, RSK-017, RSK-028 |
| Status | DEV discovery for PO review. **No design is approved.** No product tooling, schema, dependency, cryptographic implementation, real data, live backup or restore is part of this document. WP-008 (worker quiescence) and PO design approval remain prerequisites for implementation. |
| Evidence | [wp-009-evidence/](wp-009-evidence/README.md): synthetic manifests, an offline checker of the rules proposed in section 5 and the F-070 mutation regression |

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
| I-11 | Identity key ring (K1): active key, `active` file | `AEGIS_IDENTITY_KEYRING_DIR` (ADR-034 D4; host path to be fixed by O1) | F, D (`keyring.tar`, live ring) | **Key material** | Must be the ring that matches the dump (P-10: a pre-rotation dump with a later ring fails closed) |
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
manifest records the newest reset event id at dump time. **Directed: A** (DEC-031/034 D1: the window covers all writers, workers, proxy state and host
mutations; recorded as the R3 prerequisites). B stays a later optimisation once all key changes
are lock-protected.

### 4.2 Supported dump client

| Option | Pros | Cons |
|---|---|---|
| **A. `pg_dump`/`pg_restore` inside the pinned `db` container** (as `update` does today) | Client version = server version (PostgreSQL 18 pin); no new image; already tested (sections 25, 65, 66) | Ties the archive to the server major; a fresh install on a newer major restores with a newer `pg_restore` (supported direction) |
| B. Client in the app image (`postgresql-client` Debian package) | Independent of the db container | New runtime packages in the app image (scan surface), version skew with the server pin |
| C. Physical backup (`pg_basebackup`) | Fast, point-in-time capable | Same major only, larger, more operator complexity; not homelab-simple |

**Directed: A** (D2), custom format (`-Fc`), `--no-owner` is **not** used (owners are part of
the restricted-permission state); the manifest records server and client version and the TOC
digest (already computed by `toc_digest`).

### 4.3 Backup kinds, archive names and members

F-070 correction: completeness is defined by the **backup kind**, not by the manifest's own
member list. A manifest that omits a member and an archive that omits the same member agree with
each other; they must still be refused when the kind requires that member.

**Archive name.** One file per set, `aegis-backup-<kind>-<installation id>-<UTC yyyymmddThhmmssZ>.<ext>`,
where `<ext>` names the D-3 container (not chosen). The whole set is one authenticated encrypted
container (DEC-031/034 D4/D5); **nothing is parsed before authentication**, including the
manifest. This replaces the earlier wording "the manifest is the only member read before
decryption", which assumed an unauthenticated outer layer.

**Inner members.** After authentication and decryption the container is a tar with exactly these
regular-file members, each name at most once, no directories, links or paths:

| Kind | Required members (nothing else allowed) | Use |
|---|---|---|
| `full` (default, D4/D5) | `manifest.json`, `db.dump`, `config.tar`, `keyring.tar`, `caddy.tar` | Restore to a fresh installation |
| `database` | `manifest.json`, `db.dump`, `keyring.tar` | Database with the ring it needs (D7: a dump is never restorable without its keys) |
| `configuration` | `manifest.json`, `config.tar` | Settings, signers, secrets and certificates only |

- `db.dump`: `pg_dump -Fc` by the pinned Compose database client (D1/D2).
- `config.tar`: `config/aegis.env`, `config/allowed_signers`, `secrets/*`, `certs/*` with recorded modes and owners (I-3 to I-6).
- `keyring.tar`: the **live ring** (active key file and the keys the K1 loader holds) and, as separate entries, **historical custody**: retired rings `.<ring>.retired-<attempt>/` and lost records `.<ring>.lost-<attempt>.xid` (I-11, I-12). Pending-activation and never-committed staging artefacts are never present (section 3, E-5).
- `caddy.tar`: Caddy data and config volumes (I-7), for internal CA continuity (D5).

The earlier names `keys.enc` and `config/…` are withdrawn; `keys.enc` implied a separately
encrypted part, which D4 replaces by one authenticated set (split custody stays optional, with
the pair bound by `set_id` and verified, D4). The manifest lists every member except itself with
size and SHA-256; `format: "aegis-backup/1"`, `kind` and `set_id` are mandatory. Example:
[full manifest](wp-009-evidence/manifests/full-ok.json).

**Live and historical key custody (F-070).** The manifest's `keyring` section keeps them apart:
`active_id` and `live_ids` describe what the K1 loader will load after restore; `historical`
lists retired attempts and their key ids. A key id is in exactly one of the two. A retired copy
never stands in for the live ring: the active id must be a live id, and every key id referenced
by a **live credential** (a sealed secret that the restored service must open, for example TOTP
seeds of accounts not marked `needs_reenrolment`) must be a live id. Key ids referenced only by
**historical records** (audit events, superseded secrets) may be live or historical. The ring
found in `keyring.tar` must equal the manifest's description.

### 4.4 Key custody and encryption options (D-3 comparison)

The archive contains secrets (I-5, I-6, I-7) and key material (I-11, I-12); ADM-008 requires
encrypted archives. DEC-031/034 rejects E3 alone and asks for E1 and E2 to be compared. **No
cryptographic design or dependency is proposed for approval here**; the comparison below is
based on public format documentation and the installed K1 library, and was not verified against
an implementation.

| Criterion | E1: maintained authenticated archive tool (age format, X25519 recipients) | E2: existing K1 (`cryptography` 51.0.1) with an operator passphrase |
|---|---|---|
| New dependency | Yes: a host or image binary (reference implementation in Go, or a compatible one); production dependency needs **human approval** (AGENTS.md section 6) | No: K1 is already in the image (DR-19) |
| Provenance | Must be pinned by digest and its release provenance verified at decision time (not done here); inventory entry in `docs/THIRD_PARTY.md` | Already inventoried and scanned (C-15i, F-069) |
| Construction | Public, versioned file format with a chunked streaming AEAD (64 KiB chunks) and header MAC; no AEGIS cryptographic design | `cryptography` offers only one-shot AEAD (`AESGCM`, `ChaCha20Poly1305`, checked in the K1 environment); a streaming archive needs an **AEGIS-designed chunk framing** (nonce derivation, chunk order, truncation detection) plus scrypt parameters: new cryptographic design |
| Bounded resource use | Streaming: memory independent of archive size | One-shot over a whole dump is unbounded in memory; only bounded with the custom framing above |
| Recovery | Any implementation of the public format can decrypt with the offline identity file; independent of AEGIS and of the image | Needs AEGIS's tool (the image or an exported script) and the passphrase; a lost image version plus an undocumented framing would block recovery |
| Custody | Recipient public keys on the host, private identity off host (D4: independently recoverable off host); multiple recipients for redundancy | Passphrase held by the operator; strength and KDF cost are operator- and design-dependent |
| Independent review need | Integration only (invocation, recipient policy binding, failure handling) | Specialist review of the framing and KDF design before use (AGENTS.md section 6: cryptography design) |
| Recipient policy binding (D4) | Manifest records the recipient policy digest; verified after decryption | Manifest records KDF parameters; verified after decryption |

**DEV recommendation for D-3:** E1, subject to the human owner's dependency approval and a
provenance check of the pinned binary; E2 only with an independent cryptographic review of the
framing. Until D-3 is decided, the fixtures carry `"scheme": "D3-open"`.

### 4.5 Fresh-install restore and verification

Restore target: a **fresh installation** (`aegisctl init` on a new host, same or newer release).
Each step refuses without changing the selected database:

1. authenticate and decrypt the container (D-3); refuse any failure as `archive-corrupt` before reading members;
2. apply R1 to R10 (section 5) to the manifest and to what was found in the container;
3. restore `config.tar` with modes and owners and `keyring.tar` with 0700/0600, keeping the live ring and historical custody in their separate paths;
4. reconstruct cluster roles separately (D1/D2): the installer's `db-init/10-aegis-roles.sh` creates `aegis_migrator` and `aegis_app` with the **restored** passwords; grants come from migrations, not from the dump's owner commands;
5. create a new database, `pg_restore --exit-on-error` with the pinned Compose client, record `aegis_ops.recovery` (as `cmd_recover` does), run `release_gate --mode recovery`;
6. **ACL verification:** the database ACL digest (`schema_state` `acl`) equals the digest the target release's migrations produce; the only LOGIN roles are `aegis_migrator` and `aegis_app`; required NOLOGIN roles (WP-006, when implemented) exist (`acl-mismatch` otherwise);
7. **credential verification:** each login role authenticates with its restored secret; the K1 self-test opens one sealed secret per live-referenced key id with the live ring only (`credential-check-failed` otherwise);
8. **revocation (D6):** before access, delete every restored session (`SessionRecord`, Django sessions), pending second-factor challenges (`PendingSecondFactor`), outstanding enrolment authority and host recovery authority; verify each count is zero (`revocation-incomplete` otherwise);
9. only then select the database and start the service.

Steps 6 to 8 are rule R11. They are measured on the restored target, not taken from the
manifest; the fixtures model their measured results in a `post_restore` section.

## 5. Manifest rules (proposed) and synthetic examples

The [synthetic manifests](wp-009-evidence/manifests/), the offline checker
[check_manifests.py](wp-009-evidence/check_manifests.py) and the F-070 regression
[f070_mutations.py](wp-009-evidence/f070_mutations.py) exercise these rules (no real data; all
digests are synthetic). Rules are applied in order; the first failing rule decides.

| Rule | Check | Refusal class |
|---|---|---|
| R1 | `format` is `aegis-backup/1`; `kind` is `full`, `database` or `configuration`; `set_id`, `created`, `binding`, `members`, `observed` and the kind's sections present; types as specified | `format-unsupported` |
| R2 | Member names unique in the manifest and in the container; both sets equal the kind's required set; sizes and SHA-256 equal | `archive-duplicate`, `archive-unexpected`, `archive-incomplete`, `archive-corrupt` |
| R3 | Consistency prerequisites recorded true: installer lock held, journal `none`, writers stopped, workers quiesced, proxy stopped, host mutations blocked (D1) | `inconsistent-set` |
| R4 | `binding.installation_id` equals the installation id in each part the kind contains (dump, configuration) | `mixed-set` |
| R5 | Newest completed reset event in the dump equals the ring's `marker_event`, and its key id equals `active_id` | `stale-pair` |
| R6 | Ring found in `keyring.tar` equals the manifest's; live and historical ids disjoint and unique; `active_id` is a live id | `keyring-mismatch`, `keyring-inconsistent`, `active-key-not-live` |
| R7 | Every live-referenced key id is a live id; every historical-referenced key id is live or historical | `missing-key` (D7: no bypass) |
| R8 | No pending activation; every declared loss carried with its lost record | `pending-activation` |
| R9 | Schema state supported by the target release | `incompatible-release` |
| R10 | A restore journal on the target must be absent or `completed` | `interrupted-restore` |
| R11 | Fresh-install verification after restore, before cutover (section 4.5 steps 6 to 8) | `acl-mismatch`, `credential-check-failed`, `revocation-incomplete` |

Mapping to the first submission: old R1 to R1; old R2 split into R2 (now against the kind) and
new R3; old R3 to R4; old R4 to R5; old R5 split into R6 and R7 (live vs historical); old R6 to
R8; old R7 to R9; old R8 to R10; R11 is new.

Expectation changes for the 13 original manifests: none of the outcomes changed. Their shape
changed (members `keys.enc` renamed `keyring.tar`, `caddy.tar` added for the `full` kind, ring
split into `live_ids`/`historical`, references split into live/historical, the four new
maintenance prerequisites recorded true, `observed.members` a list so duplicates are visible).
`missing-key.json` still refuses: its key is referenced by a historical record and is in
neither the live ring nor historical custody.

## 6. Partial restores: what each cannot recover

| Restore of | Recovers | Cannot recover |
|---|---|---|
| Database kind (dump with its ring) | All application rows, audit events, sealed identity secrets (opened by the carried live ring) | Secrets and verifiers (role passwords must be re-generated and the roles reset); TLS; Caddy internal CA. A dump without its ring is not a valid set (R2, D7) |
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
| T-13 F-070 manifest integrity: keys only in retired custody, required member missing from both lists, duplicate member, any consistency prerequisite false | refused `active-key-not-live`, `archive-incomplete`, `archive-duplicate`, `inconsistent-set` | ADM-008, NFR-012 | `f070_mutations.py` (27 synthetic cases) | Real archive reader |
| T-14 fresh-install verification: ACL drift, extra LOGIN role, role credential, K1 self-test, residual sessions or recovery authority | refused before cutover (R11) | WP-006, D6, SEC-001 | `restored-*.json` fixtures | Real restore |
| T-12 RPO: scheduled backup every 24 h; RTO drill under 2 h | measured | TGT-004 | — | Scheduler and drill |

## 8. Decisions

PO directions of 2026-12-22 (DEC-031/034, [PO-016](../../project/AGENT_COORDINATION.md#coord-20261222-po-016--image-and-backup-review)) are reflected above. Status as DEV understands it; the PO's records are authoritative.

| ID | Decision | State | DEV note |
|---|---|---|---|
| D-1 | Consistency boundary | Directed: maintenance window covering all writers, workers, proxy state and host mutations | R3 prerequisites |
| D-2 | Dump client | Directed: pinned Compose database client; roles and grants reconstructed separately | Section 4.5 step 4 |
| D-3 | Archive encryption | **Open**: E3 alone rejected; E1 vs E2 compared in section 4.4 | E1 subject to human dependency approval; E2 only with independent cryptographic review |
| D-4 | Key-material custody | Directed: one authenticated encrypted full set including key material; split optional with verified pairing | `set_id` binds a split pair |
| D-5 | Caddy state | Directed: included in the full set | `caddy.tar` required for `full` |
| D-6 | Sessions and authority after restore | Directed: revoke sessions, invalidate enrolment and recovery authority before access | R11 revocation |
| D-7 | Missing key | Directed: refuse; operator reset separate | R7, no bypass |
| D-8 | Retired rings | Directed: retain restricted until audited disposal after proving backup recoverability | Historical custody in `keyring.tar` |
| D-9 | Retention and off-host copies | Directed: operator controls; record outcomes, no automatic deletion | — |
| D-10 | Whether `database` and `configuration` kinds are offered at all, or only `full` | **New, open** | DEV: offer `full` only in v0.1; keep the other kinds specified for later |
| D-11 | Recording of consistency prerequisites: manifest self-report authenticated by the container (proposed) or a separate signed record | **New, open** | Self-report inside the authenticated set; the backup command refuses before writing when a prerequisite fails |

## 9. Gaps and limits of this discovery

- G-1 no backup command, scheduler or archive format exists; G-2 no restore-to-fresh path
  (only `recover` within an installation); G-3 worker quiescence depends on WP-008; G-4 the key
  ring host path and O1 wiring are not fixed; G-5 future file stores (reports, evidence) are not
  inventoried; G-6 cluster-level roles are outside a per-database dump.
- Verified here: the inventory against the repository sources named in each row; the manifest
  rules against synthetic examples (checker, 23 manifests) and the F-070 mutations (27 cases;
  the first submission's checker accepted all four PO reproductions, see
  [logs/f070-legacy.txt](wp-009-evidence/logs/f070-legacy.txt)). Not verified: any real backup, restore, timing,
  size or encryption behaviour.

## 10. Proposed ADR (draft for PO design review; not accepted)

- **Status:** Proposed by DEV (DEV-065, corrected in DEV-067). Approver: PO; D-3 dependency: human owner.
- **Context:** ADM-008 and TGT-004 need an encrypted, restorable backup; the only existing mechanism is the unencrypted pre-update dump (section 1). Key material and the database must be restored as one consistent pair (P-10, ADR-034 D4/D9/D10).
- **Decision (proposed):** one authenticated encrypted set per backup (`full` by default) taken inside a maintenance window (D1) with the pinned Compose client (D2); members and kinds as in section 4.3; live key custody separate from historical custody; restore only to a fresh installation through rules R1 to R11, with role reconstruction, ACL and credential verification and revocation of sessions and authority before access (D6); missing keys refused (D7).
- **Alternatives:** online dump (4.1 B), app-image or physical dump client (4.2 B/C), encryption options E1/E2/E3 (4.4; E3 alone rejected).
- **Security consequences:** the archive holds every secret and the key ring, so its protection equals the decryption credential's custody off host (D4); historical rings stay restricted until audited disposal (D8); the consistency record is trusted only inside the authenticated container (D-11).
- **Operational consequences:** downtime for the dump duration; operator keeps the decryption credential and off-host copies (D9); restore needs a fresh installation of the same or a newer release.
- **Validation plan:** T-1 to T-14 (section 7), implemented against real archives in the WP-009 implementation after design approval; the offline checker remains a specification aid only.
- **Rollback:** not applicable until implemented; a backup command adds no schema change. A restore never changes the previously selected database (section 4.5).
- **Prerequisites before implementation:** D-3 decision, WP-008 quiescence, O1 key ring paths, PO design approval.
