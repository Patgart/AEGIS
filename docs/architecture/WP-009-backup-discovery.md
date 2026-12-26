# WP-009 backup and recovery discovery (offline)

| Field | Value |
|---|---|
| Assignment | [COORD-20261222-PO-015](../../project/AGENT_COORDINATION.md#coord-20261222-po-015--wp-009-backup-discovery) (offline discovery only); F-070 correction under [COORD-20261222-PO-018](../../project/AGENT_COORDINATION.md#coord-20261222-po-018--wp-009-discovery-correction) (DEV-067); F-071/F-072 correction and DEC-031/034 D3/D10/D11 under [COORD-20261222-PO-022](../../project/AGENT_COORDINATION.md#coord-20261222-po-022--wp-009-discovery-corrections) (DEV-069) |
| Requirements | ADM-008, NFR-002, NFR-012, SEC-001, TGT-004 |
| Decisions and records | DEC-031 (key lifecycle, open), DEC-034 (backup consistency and key recovery, open), ADR-033 (installer, updates), ADR-034 D4/D9/D10 (key ring, reset, events) |
| Risks | RSK-008, RSK-016, RSK-017, RSK-028 |
| Status | DEV discovery for PO review. **No design is approved.** No product tooling, schema, dependency, cryptographic implementation, real data, live backup or restore is part of this document. WP-008 (worker quiescence) and PO design approval remain prerequisites for implementation. |
| Evidence | [wp-009-evidence/](wp-009-evidence/README.md): synthetic manifests, an offline checker of the rules proposed in section 5, the F-070 and F-071/F-072 mutation regressions, and the E1 (age) dependency evidence ([e1-age/](wp-009-evidence/e1-age/README.md)) |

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
| I-11 | Identity key ring (K1): live keys `<key_id>.key` and the `active` file | `AEGIS_HOME/identity/store/keyring/` (0700, keys 0600; mounted read-only into the app as `AEGIS_IDENTITY_KEYRING_DIR`, `deploy/bundle/aegisctl` `RING_MOUNT`; host path fixed by the identity release, was open under O1) | F, D (`keyring.tar`, live ring) | **Key material** | Must be the ring that matches the dump (P-10: a pre-rotation dump with a later ring fails closed). Key ids are the first 16 hex characters of SHA-256 over the key bytes (`identity/keyring.py`), a file whose name does not match is refused |
| I-12 | Key ring reset artefacts: `.<ring>.reset-<attempt>/` staging, `.<ring>.reset-<attempt>.xid` (pending activation), `.<ring>.lost-<attempt>.xid` (loss declaration), `.<ring>.retired-<attempt>/` (retired ring) | ring parent directory (`identity/keyring_reset.py`, ADR-034 D9, DEC-029/033) | F, key-material class | **Key material** (retired and staged keys) | See section 3 (pending, declared, retired) |
| I-13 | Restricted-permission state (WP-006 NOLOGIN roles, grants, owner settings) | cluster roles and catalogs (WP-006 proposal; not implemented) | F, D (roles are cluster-level, **not** in a per-database dump) | Integrity data | Roles are re-created by the installer (`db-init/10-aegis-roles.sh`), grants come from migrations; the dump's ACL section must be checked against them |
| I-14 | Audit retention pins (newest completed reset event, open attempts, enrolment evidence pinned until migration disposition) | inside I-1 (ADR-034 D10 note, DEC-029/033, WP-006 P1–P4) | F, D | Integrity data | Must survive a restore unchanged; no retention may run between dump and restore |
| I-15 | Future report data, RUF bodies, evidence files, worker queues | not yet existing (WP-008, WP-025, WP-067) | F, D (and file store) | **Sensitive** (RSK-028) | Gap G-5: file store and retention-aware backup are future work |
| I-16 | Installation identity `state/installation.json` (installation id that binds dump, ring and configuration) | `AEGIS_HOME/state/` (`aegisctl` `INSTALLATION_FILE`, created by `identity init`) | F, C | Integrity data | Must be restored unchanged; a restore into an installation with another id is refused (foreign installation). A missing file on a legacy install is created by `identity init` only before first use (F-107) |
| I-17 | Identity custody record `state/identity-custody.json` (format `aegis-identity-custody/1`, F-104 first-use evidence, installation-bound) | `AEGIS_HOME/state/` (`aegisctl` `CUSTODY_FILE`) | F, C | Integrity data | Carries the key ids the ring must hold. Restore it with the ring; a record without its installation id is refused (F-108). Never edited by hand |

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

**All three kinds in v0.1 (DEC-031/034 D10).** ADM-008 requires full, database and configuration
backups; `full` is the default and the only kind for a fresh host. The partial kinds have
prerequisites, checked before anything is restored (R10, `inconsistent-pairing`):

| Kind | Restore target | Refused pairings |
|---|---|---|
| `full` | A fresh installation: no database selected and no installation identity yet | Any target that already has a database or an installation identity |
| `database` | The installation the set was taken from (same installation id, existing configuration and cluster roles); restored into a **new** database, the previous one stays selected until cutover | Another installation; a fresh host (its configuration and role verifiers do not belong to the dump) |
| `configuration` | The installation the set was taken from (its database stays as it is) | Another installation; a fresh host (a configuration never pairs with another installation's database) |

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

**DEV recommendation for D-3 (DEV-065, historical):** E1, subject to the human owner's
dependency approval and a provenance check of the pinned binary; E2 only with an independent
cryptographic review of the framing. D-3 is now decided for E1 (section 4.4.1).

**E1 decision evidence (DEC-031/034 D3, PO-022; historical: age has since been selected, not installed, section 4.4.1).** One concrete candidate,
measured: [e1-age/README.md](wp-009-evidence/e1-age/README.md).

- *Candidate:* age **v1.4.0** (`filippo.io/age`, tag commit `27282b6f4fee…`, published
  2026-12-01), the upstream release binaries `age`, `age-keygen`, `age-inspect` for linux/amd64 and
  linux/arm64. Not added to any image, lock or host prerequisite.
- *Provenance (verified here):* module zip h1 hash computed locally equals the Go checksum
  database entry; the release archives' Sigsum proofs verify with the key published in the
  checksum-verified module's `SIGSUM.md` (`sigsum-verify` v0.13.1, policy
  `sigsum-generic-2025-1`) on both architectures, and a one-byte change fails.
- *Licences:* age BSD-3-Clause (copyright The age Authors, Google LLC, Filippo Valsorda); runtime
  modules `filippo.io/edwards25519` v1.2.0, `filippo.io/hpke` v0.4.0, `filippo.io/nistec` v0.0.4,
  `golang.org/x/crypto` v0.55.0, `golang.org/x/sys` v0.47.0, `golang.org/x/term` v0.45.0: each
  BSD-3-Clause text (The Go Authors). The static binaries also contain the Go standard library
  and runtime (BSD-3-Clause) of the release toolchain; notices would ship with any adoption.
- *Recipient trust:* age encrypts to recipients and does **not** authenticate the sender: anyone
  with the public recipient can produce an archive that decrypts (probe A4). Origin and the
  expected set identity therefore come from the protected operator record (D11, rule R0), not
  from successful decryption. v1.4.0 keys are hybrid post-quantum (`mlkem768x25519` stanzas).
- *Bounded processing:* peak RSS about 15.5 MiB for encrypt and decrypt of 8 MiB and 256 MiB
  inputs (no growth); ciphertext overhead about 0.03 % (64 KiB chunks). Tampering (flipped byte,
  truncation, appended byte, swapped chunks, header MAC) is refused with a non-zero exit; for
  trailing data the complete plaintext has already been written when age refuses, so the
  integration must decrypt into a private temporary file and use it only after exit 0.
- *Recovery:* the binary and the off-host identity file alone decrypt (empty environment, no
  AEGIS code or network); any implementation of the public format can too.
- *Update and rollback:* new versions arrive as Go module versions with checksum-database entries
  and signed (Sigsum) binaries; an update is a pin change re-verified with the same two checks;
  the format is versioned (`age-encryption.org/v1`), so archives written by v1.4.0 stay readable
  by later and earlier v1 readers for X25519 recipients. Post-quantum recipients need a reader
  that supports them (v1.3.0 or later): rollback below v1.3.0 is not possible for such archives.
- *Support:* single-maintainer open-source project with releases in 2024 (v1.2.0, v1.2.1), 2025
  (v1.3.0, v1.3.1) and 2026 (v1.3.2, v1.4.0); no support contract. Not checked here: the upstream
  vulnerability-reporting route and advisories (GitHub API access to the upstream repository is
  not available from the DEV container) and distribution packages (Debian archive host not
  reachable).

### 4.4.1 D3 decided: age selected, not installed (COORD-20261223-PO-004, DEV-079)

**Approved selection versus installation.** The human project owner approved **age** as the
backup encryption dependency (DEC-031/034 D3 E1, recorded by the PO 2026-12-23T09:55:35Z). That
approval selects the tool and the format (`age-encryption.org/v1`). It does **not** select a
pin, install anything or change any runtime pin: no image, lock, bundle or host prerequisite
contains age at this revision. The exact version is chosen under DEC-056 at implementation
(latest stable release that passes the gates); v1.4.0 above is the evaluated candidate and its
evidence ([e1-age](wp-009-evidence/e1-age/README.md)) stays as the historical evaluation. The
synthetic manifests still carry `"scheme": "D3-open"` as an inert label (the checker does not
read it).

**Delivery: verified host binary versus on-demand tool container.**

| Criterion | H: verified host binary, delivered in the signed release bundle | C: on-demand tool container (age added to the AEGIS app image, run one-shot) |
|---|---|---|
| Compose simplicity | No service, no image change; the backup and restore commands of aegisctl call the binary on the host | No service either (`docker compose run --rm --no-deps --network none`), but the shipped runtime image gains a tool the server never uses |
| Independent recovery (D12, T-8) | Strongest: the binary and the offline identity decrypt on any Linux host without Docker, AEGIS or network; any other v1 implementation can replace it | Needs Docker and an AEGIS image of a compatible release on the recovery host; if the lost host held the only image, recovery waits for a release download |
| Provenance | Release build verifies the upstream module hash against the Go checksum database and the Sigsum proof of each architecture's binary; the signed release manifest pins their SHA-256; aegisctl (standard library) verifies that SHA-256 before installing and before every use | Same build checks, then the binary is a layer of the app image and inherits the image signature |
| Scans and inventory | Separate Grype scan of each binary (Go module cataloguer) in the deployment suite; inventory entry under host-side shipped software | Inside the existing app-image scan; but the image SBOM grows and every age advisory becomes an app-image finding |
| Upgrade | Pin change in a new release; installed side by side in a versioned, root-owned directory (not on `PATH`); the previous version stays until no retained archive needs it | Follows every app-image update, coupled to the application release cadence |
| Rollback | Select the previous versioned directory; reader floor below (no rollback below the version that wrote retained archives) | Roll back the whole app image; same reader floor |
| Both architectures | Upstream release binaries for linux/amd64 and linux/arm64 | Built into each architecture's image |
| DEC-057 fit | Bundle carries one more verified file set; no derived or additional image | No new image, but adds a non-server tool to the runtime image |

**DEV recommendation: H.** It keeps the runtime image unchanged, gives the strongest
independent recovery path (the D12 requirement) and keeps age findings separate from the app
image's SEC-009 gate. aegisctl gains no dependency: it compares SHA-256 digests from the signed
manifest with the standard library; the Sigsum and checksum-database verification runs at
release build time and is recorded in the release evidence.

**Supported reader policy.** (1) Writer: the pinned version of the installed release, hybrid
post-quantum recipients (`mlkem768x25519`) plus, as a decision for the PO, an optional classic
X25519 escrow recipient. (2) Reader floor: v1.3.0, the first version that reads hybrid
recipients; a rollback or replacement reader below the floor is refused. (3) Every release
keeps reading every archive format and recipient type written by any release whose backups are
still retained; the restore preflight refuses an archive whose header names a recipient type
the installed reader does not support (`format-unsupported`) before decryption. (4) A pin change
is accepted only after a compatibility test decrypts archives written by the previous pin on
both architectures.

**Plan before implementation acceptance** (no step executed in this assignment):

| Area | Evidence to produce |
|---|---|
| Provenance | Checksum-database and Sigsum verification of the chosen pin for amd64 and arm64 at release build; SHA-256 in the signed manifest; aegisctl refuses a mismatching binary (negative test) |
| Licences and notices | BSD-3-Clause texts of age and its Go modules and the Go standard library shipped with the bundle; `docs/THIRD_PARTY.md` entry moved from "approved, not installed" to shipped |
| SBOM and scans | Per-architecture SBOM of the binaries (Go build information) and a Grype gate in the deployment suite |
| Execution | Encrypt and decrypt on amd64 and arm64 hosts in the deployment suite (sizes up to the staging budget, bounded memory) |
| Failure disposal | The quarantine rules of step 1 against real age failures: wrong identity, truncation, appended data, header tampering (output discarded) |
| Reader compatibility | Archives of the previous pin decrypt with the new one; a reader below the floor is refused |
| Key custody | Offline identity generation, at least two independently protected identities (redundancy), rotation that keeps old identities until every archive encrypted to them has expired, documented loss: losing every usable identity makes the archives unrecoverable (RSK-017) |
| Independent restore | T-8 drill on a fresh host per architecture with only the archive, the off-host operator record, the binary and one identity; D12 origin checks still apply before decryption |

### 4.5 Fresh-install restore and verification

Restore target: a **fresh installation** (`aegisctl init` on a new host, same or newer release)
for `full`; the same installation for the partial kinds (4.3, D10).
Each step refuses without changing the selected database:

0. **selection and origin (D11, D12, R0):** the operator names the set explicitly (`set_id`);
   nothing is chosen by recency. Its **operator record** is read from both custody locations
   (D12): the installer's state directory (root, directory 0700, file 0600, written atomically
   by the backup command) and the separately protected off-host copy whose write control is
   independent of the host. The off-host copy must be readable and identical
   (`trust-record-unavailable` if it cannot be read, `origin-conflict` if the copies differ);
   the local copy must also match, except on a fresh host where it is absent. Before
   decryption, the archive's SHA-256 must equal the record's (`origin-unverified`). After
   decryption the manifest's `set_id`, `kind`, `created`, installation, approved recipient
   policy digest and release binding (release manifest digest and pinned image id) must equal
   the record's (`set-identity-mismatch`, `recipient-policy-mismatch`, `release-mismatch`).
   Decryption success alone proves nothing about origin (E1 probe A4);
1. **decrypt into quarantine (D12):** decrypt the container (D-3) into a private, size-bounded
   quarantine (0700, on the target's state volume, never a pipe into `pg_restore` or `tar`).
   The output is used only if the decryption process exited 0 within the bound; any failure or
   overflow discards the whole output before any member is read (`decrypt-failed`; output kept
   after a failure is `decrypt-output-retained`). The bound matters because age writes the
   complete plaintext before reporting trailing data (E1 probe A3). The quarantine is released
   to step 2 only after the decryption completes and cleared after cutover or refusal.
   **Counts (F-077):** the bound is the restore host's trusted staging budget, an operator
   setting outside the archive (model: positive and at most 64 GiB); the observed plaintext size
   must be positive, within the bound and a whole number of 10240-byte tar records, and after
   the member check it must equal the canonical tar of `manifest.json` (1 byte to 1 MiB) and
   exactly the members found (512-byte header per member, data padded to 512 bytes, two end
   blocks, padded to whole records). Any other count is an impossible observation: the output
   is unusable and discarded (`decrypt-failed`); a malformed count is `format-unsupported`.
   The installer writes the tar itself, so the layout is fixed by the product, not by the host;
2. apply R1 to R10 (section 5) to the manifest and to what was found in the container (**preflight**);
3. restore `config.tar` with modes and owners and `keyring.tar` with 0700/0600, keeping the live ring and historical custody in their separate paths;
4. reconstruct cluster roles separately (D1/D2): the installer's `db-init/10-aegis-roles.sh` creates `aegis_migrator` and `aegis_app` with the **restored** passwords; grants come from migrations, not from the dump's owner commands;
5. create a new database, `pg_restore --exit-on-error` with the pinned Compose client, record `aegis_ops.recovery` (as `cmd_recover` does), run `release_gate --mode recovery`;
6. **ACL and role verification (F-071):** the database ACL digest (`schema_state` `acl`) equals the digest the target release's migrations produce. Cluster roles are measured (all non-`pg_*` roles with LOGIN, SUPERUSER, CREATEROLE, CREATEDB, REPLICATION, BYPASSRLS) and must equal the model by name, in any order: `aegis_bootstrap` (the image's superuser, Compose `POSTGRES_USER`, used by the installer), `aegis_migrator` and `aegis_app` (LOGIN, no other attribute), plus required WP-006 NOLOGIN roles when implemented. Any extra role, LOGIN or not, a missing role or a changed attribute is `acl-mismatch`;
7. **access and credential verification (F-071):** access is measured per role and path, separately from the LOGIN attribute: `aegis_bootstrap` must authenticate over the container-local socket and **must be refused** over the database network (pg_hba); `aegis_migrator` and `aegis_app` must authenticate over the network with their restored secrets. A required access that fails is `credential-check-failed`; a refused access that succeeds is `acl-mismatch`. For kinds with a dump, the K1 self-test opens one sealed secret per live-referenced key id with the live ring only (`credential-check-failed` otherwise);
8. **revocation (D6):** before access, delete every restored session (`SessionRecord`, Django sessions), pending second-factor challenges (`PendingSecondFactor`), outstanding enrolment authority and host recovery authority; verify each count is zero (`revocation-incomplete` otherwise);
9. only then select the database and start the service (**cutover**).

Steps 6 to 8 are rule R11. They are measured on the restored target, not taken from the
manifest; the fixtures model their measured results in a `post_restore` section bound to the
set (`set_id`). **Preflight and cutover are separate decisions (F-072):** preflight (R0 to R10)
only allows restoring into a new database; cutover needs R0 to R11, and missing R11 evidence
(`verification-missing`) or malformed evidence (`verification-invalid`: unknown or duplicate
role entries, non-boolean flags, malformed digests, evidence of another set) never authorises
it. Revocation and the K1 self-test do not apply to a `configuration` set (no dump restored).

## 5. Manifest rules (proposed) and synthetic examples

The [synthetic manifests](wp-009-evidence/manifests/), the offline checker
[check_manifests.py](wp-009-evidence/check_manifests.py) and the F-070 regression
[f070_mutations.py](wp-009-evidence/f070_mutations.py) exercise these rules (no real data; all
digests are synthetic). Rules are applied in order; the first failing rule decides.

| Rule | Check | Refusal class |
|---|---|---|
| R0 | Operator record of the explicitly selected set present; off-host copy readable and identical, local copy identical unless the target is fresh and it is absent; archive SHA-256 equals the record's (before decryption). Then decryption output quarantined and used only after exit 0 within the bound, otherwise discarded; the bound is positive and within the trusted staging budget, the plaintext size positive and in whole tar records, and (after R2) equal to the canonical tar of `manifest.json` and the members found (F-077) | `origin-unverified`, `origin-conflict`, `trust-record-unavailable`, `decrypt-failed`, `decrypt-output-retained` |
| R1 | `format` is `aegis-backup/1`; `kind` is `full`, `database` or `configuration`; `set_id`, `created`, `binding`, `members`, `observed` and the kind's sections present; `set_id` and installation ids canonical lowercase non-nil UUIDs, `created` and observation times real UTC calendar instants `YYYY-MM-DDThh:mm:ssZ`, every digest exactly 64 lowercase hex (whole-string match), release image id `sha256:` plus 64 hex; types as specified. Then `set_id`, `kind`, `created`, installation, recipient policy digest and release binding equal the operator record | `format-unsupported`, `set-identity-mismatch`, `recipient-policy-mismatch`, `release-mismatch` |
| R2 | Member names unique in the manifest and in the container; both sets equal the kind's required set; sizes and SHA-256 equal | `archive-duplicate`, `archive-unexpected`, `archive-incomplete`, `archive-corrupt` |
| R3 | Consistency prerequisites recorded as real booleans `true` (journal `none`): installer lock held, writers stopped, workers quiesced, proxy stopped, host mutations blocked (D1); **and** the observations taken under the lock before and after capture (lock held, journal `none`, 0 writers, 0 workers, proxy stopped, host mutations blocked), with before ≤ capture start ≤ capture end ≤ after (D11) | `inconsistent-set` |
| R4 | `binding.installation_id` equals the installation id in each part the kind contains (dump, configuration) | `mixed-set` |
| R5 | Newest completed reset event in the dump equals the ring's `marker_event`, and its key id equals `active_id` | `stale-pair` |
| R6 | Ring found in `keyring.tar` equals the manifest's; live and historical ids disjoint and unique; `active_id` is a live id | `keyring-mismatch`, `keyring-inconsistent`, `active-key-not-live` |
| R7 | Every live-referenced key id is a live id; every historical-referenced key id is live or historical | `missing-key` (D7: no bypass) |
| R8 | No pending activation; every declared loss carried with its lost record | `pending-activation` |
| R9 | Schema state: exactly the target release's apps, each at a state the target explicitly supports (integers; no empty map, unknown app or boolean) | `incompatible-release` |
| R10 | A restore journal on the target must be absent or `completed`; the target suits the kind (D10, section 4.3) | `interrupted-restore`, `inconsistent-pairing` |
| R11 | Cutover only: fresh-install verification after restore (section 4.5 steps 6 to 8), present and bound to this set | `verification-missing`, `verification-invalid`, `acl-mismatch`, `credential-check-failed`, `revocation-incomplete` |

F-071/F-072 correction (DEV-069): R0 and the R1 identity check are new; R3, R9, R10 and R11 are
stricter; every manifest now states the outcome per stage (`preflight`, `cutover`). The 23
manifests of DEV-067 keep their refusal; the seven accepted ones keep `preflight` `ok`, and
the six without R11 evidence now give `cutover` `verification-missing`. 12 manifests were added
(three kinds through cutover including a valid older set, bootstrap network and local access,
privilege drift, three pairings, three origin cases). The PO's seven reproductions are the first
cases of [f071_f072_mutations.py](wp-009-evidence/f071_f072_mutations.py); with the DEV-067
checker they give `acl-mismatch` for the valid bootstrap role and `ok` for the other six
([legacy log](wp-009-evidence/logs/f071-f072-legacy.txt)).

F-072 correction (DEV-073, PO-025): R0 adds the D12 custody checks (both record copies,
conflict, unavailable off-host copy) and the decryption quarantine; R1 validates calendar
instants (`strptime`, not only the shape), rejects empty, nil and upper-case ids, requires whole
digests (`fullmatch`: the DEV-069 checker accepted a digest followed by a newline) and checks
the recipient policy and release binding against the operator record. Four manifests were added
(39). [f072_kinds_mutations.py](wp-009-evidence/f072_kinds_mutations.py) applies 22 mutations to
all three kinds through cutover; the DEV-069 checker returned `ok` for 19 of them in every kind
([legacy log](wp-009-evidence/logs/f072-kinds-legacy-010495e.txt)), the corrected checker
refuses all 66 ([log](wp-009-evidence/logs/f072-kinds-mutations.txt)). No previous outcome of
the 35 manifests, 41 F-071/F-072 or 27 F-070 mutations changed.

**Recovery reader compatibility:** a release reads the archive formats in its
`READABLE_FORMATS` list (today only `aegis-backup/1`); a later release that changes the format
must keep reading every format it lists, so retained sets stay restorable. An unlisted format
is `format-unsupported` before any member is read. The decryption tool is a host prerequisite
(D-3 recommendation: age v1.4.0); the age v1 file format is the compatibility boundary, so a
newer age that still reads v1 files is acceptable, and the release notes must state the tested
version.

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

Prerequisites and refused pairings of the partial kinds: section 4.3 (D10).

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
| T-8 independent recovery (D12): fresh host, the archive, its off-host operator record and the offline recipient identity; no local record, nothing from the lost host | service ready, one synthetic TOTP opens, audit chain intact, pins unchanged; without the off-host record refused `trust-record-unavailable` before decryption | ADM-008, TGT-004 | `full-ok.json` (fresh target, local record absent), `origin-offhost-unavailable.json` | All (drill) |
| T-9 pending activation at backup time | backup refused | DEC-029 | i3c pending tests (F-061) | Backup-side check |
| T-10 declared loss and retired rings carried | restored with marker and lost record together; retired rings 0700 | DEC-029/033 | `test_keyring_reset_declaration.py` | Archive carriage |
| T-11 restricted permissions after restore | ACL digest equals the migrated state; NOLOGIN roles present | WP-006 | `schema_state` `acl`; WP-006 SQL proof | Roles are cluster-level |
| T-13 F-070 manifest integrity: keys only in retired custody, required member missing from both lists, duplicate member, any consistency prerequisite false | refused `active-key-not-live`, `archive-incomplete`, `archive-duplicate`, `inconsistent-set` | ADM-008, NFR-012 | `f070_mutations.py` (27 synthetic cases) | Real archive reader |
| T-14 fresh-install verification: ACL drift, extra LOGIN role, role credential, K1 self-test, residual sessions or recovery authority | refused before cutover (R11) | WP-006, D6, SEC-001 | `restored-*.json` fixtures | Real restore |
| T-12 RPO: scheduled backup every 24 h; RTO drill under 2 h | measured | TGT-004 | — | Scheduler and drill |
| T-15 F-071 roles: bootstrap local only, service roles network; extra role, missing role, attribute drift in any order | cutover refused (R11) | SEC-001, ADM-008 | `restored-bootstrap-*.json`, `restored-privilege-drift.json`, `f071_f072_mutations.py` | Real cluster measurement |
| T-16 F-072 strict evidence: malformed set identity, non-boolean prerequisites, digests, migration states; missing or foreign R11 evidence | refused; never cutover | ADM-008, NFR-012 | `f071_f072_mutations.py` (41 cases + base) | Real archive reader |
| T-17 D11/D12 origin: no operator record, digest differs, record of another set or kind, off-host copy unavailable, copies in conflict | refused before decryption or before restore | ADM-008, SEC-001 | `origin-*.json` | Installer implementation of the record |
| T-19 D12 decryption disposal: decryption fails, exceeds the bound, or its output is streamed onward or kept after failure; impossible counts (negative, zero, over the trusted budget, not whole tar records, inconsistent with the named members; F-077) | refused before any member is restored; output discarded; exact limit and budget accepted | ADM-008, SEC-001 | `decrypt-*.json`, `f072_kinds_mutations.py`, `f077_count_mutations.py` | Real quarantine |
| T-20 F-072 strict identity in every kind: impossible dates and times, empty, nil or non-canonical ids, padded or short digests, malformed or other release pins, changed recipient policy, record conflicts | refused at preflight and cutover | ADM-008, NFR-012 | `f072_kinds_mutations.py` (66 cases) | Real archive reader |
| T-18 D10 pairings: full onto an existing installation, partial kinds onto another installation or a fresh host | refused (R10) | ADM-008 | `*-other-installation.json`, `*-fresh-target.json`, `full-existing-target.json` | Real targets |

## 8. Decisions

PO directions of 2026-12-22 (DEC-031/034, [PO-016](../../project/AGENT_COORDINATION.md#coord-20261222-po-016--image-and-backup-review)) are reflected above. Status as DEV understands it; the PO's records are authoritative.

| ID | Decision | State | DEV note |
|---|---|---|---|
| D-1 | Consistency boundary | Directed: maintenance window covering all writers, workers, proxy state and host mutations | R3 prerequisites |
| D-2 | Dump client | Directed: pinned Compose database client; roles and grants reconstructed separately | Section 4.5 step 4 |
| D-3 | Archive encryption | **Decided:** age selected by the human owner (DEC-031/034 D3, COORD-20261223-PO-004); pin under DEC-056 at implementation; delivery method open (DEV recommends H, section 4.4.1) | E1 evidence for age v1.4.0 in section 4.4 and [e1-age](wp-009-evidence/e1-age/README.md) (historical evaluation); selection versus installation, delivery comparison, reader policy and plan in section 4.4.1 |
| D-4 | Key-material custody | Directed: one authenticated encrypted full set including key material; split optional with verified pairing | `set_id` binds a split pair |
| D-5 | Caddy state | Directed: included in the full set | `caddy.tar` required for `full` |
| D-6 | Sessions and authority after restore | Directed: revoke sessions, invalidate enrolment and recovery authority before access | R11 revocation |
| D-7 | Missing key | Directed: refuse; operator reset separate | R7, no bypass |
| D-8 | Retired rings | Directed: retain restricted until audited disposal after proving backup recoverability | Historical custody in `keyring.tar` |
| D-9 | Retention and off-host copies | Directed: operator controls; record outcomes, no automatic deletion | — |
| D-10 | Backup kinds in v0.1 | Directed (DEC-031/034 D10): full, database and configuration; full is the default; document partial prerequisites, refuse inconsistent pairings | Section 4.3 table; R10 `inconsistent-pairing` |
| D-11 | Consistency metadata and origin | Directed (DEC-031/034 D11): metadata inside the authenticated set; actual lock and quiescence observations before and through capture; origin and expected set identity from protected operator records | R3 observations; R0 and the R1 identity check; target state verified before cutover (R11) |
| D-12 | Storage and protection of the operator record (D11) | Directed (DEC-031/034 D12, PO-024): installer writes it atomically (root 0700 directory, 0600 file) with archive and approved recipient-policy digests, set and installation ids, kind, creation time and release binding; separately protected off-host copy with independent write control; explicit set selection; missing, stale or conflicting evidence refused; origin verified before decryption; bounded private quarantine, failed output discarded, no streaming into restore | R0 custody and quarantine, R1 identity; section 4.5 steps 0 and 1; T-8, T-17, T-19 |

## 9. Gaps and limits of this discovery

- G-1 no backup command, scheduler or archive format exists; G-2 no restore-to-fresh path
  (only `recover` within an installation); G-3 worker quiescence depends on WP-008; G-4 the key
  ring host path and O1 wiring are not fixed; G-5 future file stores (reports, evidence) are not
  inventoried; G-6 cluster-level roles are outside a per-database dump.
- G-7 (F-071/F-072): role attributes and access are modelled, not measured on a real cluster;
  the operator record and the quarantine are modelled from D12, not implemented; the
  off-host copy's independent write control is an operator duty the product can document and
  check for presence and equality, not enforce.
- G-8 (F-077) what the product can verify versus operator custody. The restore tool can verify:
  the operator record's presence and equality in both locations, the archive digest against
  the record before decryption, the decryption exit status, the plaintext size against its own
  bound and against the tar of the members it reads, and every R1 to R11 rule. It cannot verify:
  that the off-host copy's write control is really independent of the host, that the offline
  recipient identity was kept offline and is the only copy holder, that the staging budget suits
  the host's free space (it refuses beyond the bound, it does not size the disk), or that a
  restore drill was carried out. Operator custody checks to document in the runbook: keep the
  off-host record and the recipient identity in separately controlled locations; confirm their
  readability before a restore (dry preflight); set the staging budget to at most the free space
  of the quarantine volume; run a periodic restore drill to a disposable host (T-8).
- Verified here: the inventory against the repository sources named in each row; the manifest
  rules against synthetic examples (checker, 39 manifests, both stages; the F-077 count mutations, 93 cases, and the DEV-073 checker's 45 old false passes in [logs/f077-count-legacy-1929cb6.txt](wp-009-evidence/logs/f077-count-legacy-1929cb6.txt); the F-072 kinds mutations, 66 cases, and the DEV-069 checker's 57 old false passes in [logs/f072-kinds-legacy-010495e.txt](wp-009-evidence/logs/f072-kinds-legacy-010495e.txt)), the F-071/F-072
  mutations (41 cases plus the base; the DEV-067 checker's old outcomes in
  [logs/f071-f072-legacy.txt](wp-009-evidence/logs/f071-f072-legacy.txt)), the E1 age
  provenance and probe (6/6, amd64) and the F-070 mutations (27 cases;
  the first submission's checker accepted all four PO reproductions, see
  [logs/f070-legacy.txt](wp-009-evidence/logs/f070-legacy.txt)). Not verified: any real backup, restore, timing,
  size or encryption behaviour.

## 10. Proposed ADR (draft for PO design review; not accepted)

- **Status:** Proposed by DEV (DEV-065, corrected in DEV-067, DEV-069, DEV-073 and DEV-077; D-3 applied in DEV-079). Approver: PO; D-3 dependency approved by the human owner (age, COORD-20261223-PO-004).
- **Context:** ADM-008 and TGT-004 need an encrypted, restorable backup; the only existing mechanism is the unencrypted pre-update dump (section 1). Key material and the database must be restored as one consistent pair (P-10, ADR-034 D4/D9/D10).
- **Decision (proposed):** archives use the age format (D-3, approved selection; delivery as a verified host binary recommended, section 4.4.1); the set is selected explicitly and its origin established from the operator record (D12: local copy written atomically by the installer, root 0700/0600; separately protected off-host copy with independent write control; both must agree, the off-host copy is mandatory) before decryption; decryption output goes to a bounded private quarantine and is discarded on any failure; one authenticated encrypted set per backup, of kind `full` (default), `database` or `configuration` (D10), taken inside a maintenance window (D1) with observations before and after capture (D11) and the pinned Compose client (D2); members and kinds as in section 4.3; live key custody separate from historical custody; origin and expected set identity from a protected operator record (D11, R0); restore of `full` only to a fresh installation and of the partial kinds only to their own installation (R10); preflight (R0 to R10) before restoring into a new database, cutover only after R11 (role model with local and network access, ACL and credential verification, revocation of sessions and authority, D6); missing keys refused (D7).
- **Alternatives:** online dump (4.1 B), app-image or physical dump client (4.2 B/C), encryption options E1/E2/E3 (4.4; E3 alone rejected).
- **Security consequences:** the archive holds every secret and the key ring, so its protection equals the decryption credential's custody off host (D4); historical rings stay restricted until audited disposal (D8); the consistency record is trusted only inside the authenticated container and the set's origin only through the protected operator record, because recipient encryption (E1) authenticates no sender (D11).
- **Operational consequences:** downtime for the dump duration; operator keeps the decryption credential and off-host copies (D9); restore needs a fresh installation of the same or a newer release.
- **Validation plan:** T-1 to T-20 (section 7), implemented against real archives in the WP-009 implementation after design approval; the offline checker remains a specification aid only.
- **Rollback:** not applicable until implemented; a backup command adds no schema change. A restore never changes the previously selected database (section 4.5).
- **Prerequisites before implementation:** D-3 decided (age approved by the human owner, COORD-20261223-PO-004); PO decision on the delivery method (DEV recommends a verified host binary in the signed release bundle, section 4.4.1) and the reader policy; the pin chosen under DEC-056 with the section 4.4.1 evidence; F-077 review, WP-008 quiescence, O1 key ring paths, PO design approval.
