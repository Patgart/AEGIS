# Identity key ring custody in the installer (DEC-082, COORD-20261226-PO-001 item 4)

DEV, 2026-12-26 (DEV-100). Implements the amended custody design of DEC-082 items 1 to 4 for
**isolated verification only**: the product release does not mount a key ring, no product
route exists, identity is not activated and revision 5 stays public (DEC-079 item 1). Only
releases whose signed bundle mounts the ring (today the test fixtures `fidentity`, `fidnext`,
`fidbroken`, `fidlegacy`) use it. K1 policy (ADR-034 D4, DR-19) and the D9 reset semantics
are unchanged; full backup stays with WP-009. The earlier proposal is
[key-custody-proposal.md](../po013/key-custody-proposal.md); this page records what was built
and where it differs.

Code: `deploy/bundle/aegisctl` (custody helpers, `identity` commands, capture and recover),
`backend/identity/keyring_check.py`, `deploy/tests/fixtures/identity/patch-bundle.py`.
Tests: `deploy/tests/identity-custody-test.py` (offline, root), `backend/identity_tests/test_keyring_check.py`,
suite section 88 installation Z (`deploy/tests/identity-integration.sh`), adapters
`deploy/tests/identity-host-reset.py` and `identity-host-recovery.py`.

## 1. Storage, ownership and mounts (DEC-082 item 1)

| Path (under the installation home) | Owner and mode | Who sees it |
|---|---|---|
| `identity/` | root:root 0700 | host root only; UID 10001, the proxy and database UIDs cannot traverse it (Z1 `z_uids`) |
| `identity/store/` | root:root 0700; **10001:10001 0700 only while `aegisctl identity keyring-reset` runs** | the one-off reset container, through a dedicated rw bind at `/run/aegis-identity-store` |
| `identity/store/keyring/` (live ring) | 10001:10001 0700, keys 0600, optional `active` 0600 | the app service only, read-only bind at `/run/aegis-identity-keyring` |
| `identity/store/.keyring.reset-*`, `.xid`, `.keyring.retired-*`, `.keyring.lost-*.xid` | as `identity.keyring_reset` leaves them (0700/0600, UID 10001) | nobody while services run |
| `identity/store/.keyring.init`, `.keyring.restore-<update>` | staging of `init` and of a ring restore | transient, nobody while services run |
| `identity/retained/` | root:root 0700; entries keep their owner and mode | host root only |
| `evidence/<update>/keyring/` | root:root 0700, files 0400 | host root only; outside every mount |

- **Explicit creation.** `aegisctl identity init` creates the directories (never following a
  link, never widening a mode) and a one-key ring from the kernel CSPRNG (`O_EXCL`, fsync of
  file and directories, rename into place). It refuses when a ring exists. `install`, `start`,
  `update` and `recover` never create a ring: every command that creates an app container of a
  release that mounts the ring first validates the layout and the ring and refuses (exit 5)
  otherwise (Docker would otherwise create a missing bind source as an empty root directory).
- **Strict ring description.** The directory and every entry must belong to the expected owner
  (UID and GID), the directory 0700, every entry a regular file with one link, 0600 or 0400,
  either `<id>.key` with 32 bytes whose SHA-256 starts with `<id>` or the `active` selector naming
  one of them. Links, hard links, other entries, a missing selector with several keys, a selector
  naming no key and a corrupt key are refused with the condition and at most a file name.
- **Bundle rule.** A bundle may mention `<home>/identity` only once: the app's
  `${AEGIS_HOME}/identity/store/keyring:/run/aegis-identity-keyring:ro`. Any other service, a
  writable mount, the store, the retained directory or a second mount refuses the release.
- **No broad permissions or privilege.** No socket, no privileged container, no new capability;
  the reset container is the selected release's own app service (same user 10001, same
  hardening) with the ring bind replaced (Compose `!override`) by the store bind.
- **Diagnostics.** Messages and `keyring-check` show key ids (the first 16 hex digits of the
  key's SHA-256, as the database already stores them), counts, file names, owners and modes.
  Never key material; the canary scans of section 88 cover the home and the logs.

## 2. Pairing with the update capture (DEC-082 item 2)

At capture (writers stopped, lock held) the record gains `keyring`:

- identity applied at capture (the record's mandatory `state.applied` names an `identity.*`
  migration): `{"format": "aegis-keyring-pairing/1", "present": true, "dir": "keyring",
  "active": <id>, "selector": "single"|"file", "active_sha256": <digest of the selector bytes or
  null>, "keys": {<id>: <sha256 of the key file>}}`, and the live ring is copied to
  `evidence/<update>/keyring/` (root 0700/0400, synced) and the copy verified against the
  live description. The record's digest (bound to the update marker in the database) therefore
  binds installation, update, dump, selector, complete key set and content digests.
- identity-free capture: `{"format": "aegis-keyring-pairing/1", "present": false}`.
- The record format string stays `aegis-update-record/1`, so the release gate of every
  existing image still reads it; the pairing is interpreted by `aegisctl` only, which accepts
  exactly `aegis-keyring-pairing/1` (compatible reader) and refuses any other.
- **Legacy records** (written before DEC-082, no `keyring` field): accepted only when
  `state.applied` names no identity migration. An identity-bearing legacy record stops recovery
  (exit 4, nothing changed). Absence of the field is never read as absence of identity; a
  pairing that contradicts `state.applied` stops as well.

At `aegisctl recover`, before anything is selected or stopped:

1. the evidence copy is described strictly (owner root) and must equal the record's pairing:
   missing, extra, linked, substituted (other content under the same id) or corrupt material
   and a different valid ring are refused (exit 4, journal unchanged). The copy is never moved
   or changed ("never consume");
2. the live ring is compared with the pairing. Equal: nothing to do. Different, missing or
   invalid: **stop** (exit 4, both key sets named, nothing changed) unless the operator passes
   `--restore-keyring`. There is no restoration by id and no automatic reset;
3. with `--restore-keyring` (after quiescence): journal `ring-restoring`; a verified copy of the
   evidence ring is staged in the store (`.keyring.restore-<update>`, 10001 0700/0600, synced and
   re-verified); the live ring, if any, is renamed to `identity/retained/superseded-<update>[-n]`
   (synced, recorded in the journal); the staged copy is renamed into place and verified. Every
   step is resumable: `resolve` returns an interrupted attempt to `restore-required`, and the
   next `recover` continues from what the file system shows (the flag is remembered in the
   journal). Both versions are kept;
4. after the restore and the recovery gate, and after the session invalidation of DEC-076, the
   restored database must be able to use the ring: `python -m identity.keyring_check` in the
   selected release (read-only) must report `usable` (the ring holds every key a TOTP device or
   unused recovery code names, the newest reset's key is active, **and every sealed TOTP secret
   opens**). Otherwise the attempt is a refused recovery (exit 4, nothing selected).

During an open update every command except `status`, `resolve` and `recover` refuses, and
`keyring-reset` requires no open update, so the live ring cannot legitimately change between
capture and recovery; a differing live ring means loss or tampering and needs the operator.

## 3. Commands (DEC-082 item 3)

| Command | Behaviour |
|---|---|
| `aegisctl identity init` | Explicit creation (above). Interrupted after staging: the next run completes the staged ring if it is intact, otherwise refuses naming the staging directory. Refuses during an open update or maintenance. |
| `aegisctl identity keyring-check` | Read-only, takes the installation lock (refuses while another operation runs). Reports the layout, the live ring (ids, selector), the inventory of retained material by name, owner and mode, every paired evidence ring (intact or not, equal to the live ring or not; legacy and identity-free records) and, when the selected release mounts the ring and no update is open, `identity.keyring_check` against the live database. Exit 0 usable, 3 not usable. Restores and resets nothing. |
| `aegisctl identity keyring-reset [--declare-lost ATTEMPT \| --check REFERENCE]` | Terminal only. Requires no open update. Writes `state/identity-maintenance.json` (every command that creates an app container refuses while it exists), quiesces (app, proxy, jobs, writer sessions), opens the store to 10001, runs the existing `python -m identity.keyring_reset_cmd` of the selected release on the terminal (installation id typed back, D9), closes the store to root, verifies the new ring, removes the maintenance record and starts the services. A usable ring is never reset (`not changed (ring-usable)`). Exit 1 of the command with an unchanged ring ends the maintenance (exit 5); any other result keeps services stopped and the maintenance open: run the command again (D9 resumes, `--check`/`--declare-lost` pass through). |
| `aegisctl identity recover <username>` | Terminal only, running app, no open update or maintenance, verified ring; runs `python -m identity.recover <username>` in the app container on that terminal. Credentials appear only there. |

Sessions: the reset removes every session in its commit (D9); the suite proves an old session
is refused afterwards, the account needs re-enrolment (no device, no code) and re-enrols through
the wrapper (Z7). A recovery restores the backup's credentials together with its paired ring and
invalidates every session before cutover (DEC-076); it never restores silently: a live ring that
differs from the pairing stops until the operator chooses `--restore-keyring`, and the replaced
ring stays in `identity/retained`.

## 4. Retained material and inventory (DEC-082 item 4)

`aegisctl` never deletes custody material. `keyring-check` lists by name (no content):
`store/.keyring.retired-<attempt>` (rings retired by a reset), `store/.keyring.lost-<attempt>.xid`,
interrupted stagings, and `retained/superseded-<update>[-n]` (rings replaced by a recovery),
plus every `evidence/<update>/keyring` with its pairing state. Disposal is an explicit offline
operator step after a backup dependency review (runbook section 4b). No residual risk is accepted
here.

## 5. Trust boundaries

| Boundary | Control | Evidence |
|---|---|---|
| Host root ↔ other host users | `identity/` root 0700; evidence root 0700/0400 | Z1 `z_uids`, Z3 |
| Host ↔ app container | only the live ring, read-only; app cannot write it or see the store | Z1 `z_uids` |
| App ↔ other services (db, proxy, jobs) | bundle rule refuses any other mount | offline `BundleMount`, Z1 mount listing |
| Offline maintenance | store writable by 10001 only inside the reset run; maintenance record blocks starts | Z7 (interrupted with the store open) |
| Evidence ↔ live ring | copy never consumed; strict comparison with the record | Z4, Z5 |
| Record reader | exact pairing format; legacy identity-bearing records refused | offline `Pairing`, Z6 |
| Database ↔ ring | `identity.keyring_check` opens every sealed secret | `test_keyring_check.py`, Z1, Z5 |

## 6. Test matrix (assignment item 4)

| Requirement | Where |
|---|---|
| Permissions as the actual UIDs | Z1 `z_layout`, `z_uids` (app 10001:10001, host UIDs 10001/10002/999 refused) |
| Denied services and links | offline `BundleMount`; Z1 mounts; Z2 symlink, hard link, extra entry, mode, owner |
| Key replacement under identical ids | offline `test_corrupt_and_replaced_key_under_the_same_id`; Z4 evidence; `test_same_key_ids_but_a_sealed_value_that_does_not_open` |
| Mismatched evidence, missing keys | Z4 (extra, missing, substituted, other ring, link); Z5 live ring differs |
| Power interruption at every durable boundary | `ring-init-recorded`, `ring-init-staged`, `ring-init-renamed` (Z1), `ring-captured` (Z3), `ring-staged`, `ring-superseded`, `ring-installed` (Z5), `reset-store-opened` (Z7); the existing `restored`, `sessions-*`, `finalize-*` points (W) |
| Legacy records, retry, preservation | offline `Pairing`; Z6; Z5 retries and `retained/`; evidence unchanged (Z4, Z5) |
| Reset and revoked sessions | Z7 (old session 401, re-enrolment required, retired ring kept) |
| Terminal-only handling | Z7 (`keyring-reset` and `recover` refused without a terminal; adapters on a pty) |
| Invalid custody parents, stale and changed maintenance records (F-103) | offline `CustodyChain`, `FirstUseAndMaintenance`; Z8 |
| First use versus loss (F-104) | offline `FirstUseAndMaintenance`; Z1, Z9 |

## 7. Limits and differences from the proposal

- The reset mount of the proposal (`<home>/identity` rw) was rejected by DEC-082; the store
  subdirectory and the temporary ownership change replace it.
- Key files are 0600 (as `identity.keyring_reset` stages them), not 0400; the app mount is
  read-only either way.
- A rotation command does not exist (ADR-034 D4: I3); a multi-key ring with `active` is
  described, paired and restored like any other.
- No IPv6-only or real port 443 run; Docker rootless was not tested.
- WP-009 full backup of `identity/` together with the database remains out of scope.

## 8. Corrections F-103 and F-104 (COORD-20261226-PO-002, DEC-083)

**F-103: pinned custody chain.** `aegisctl` opens the installation home, `identity/` and
`identity/store/` (and `identity/retained/` when used) one component at a time with
`O_NOFOLLOW | O_DIRECTORY`, relative to the parent's descriptor, and checks each through the
descriptor: a directory, owner and group root (the store also 10001 only while a reset it is
resuming holds it), mode exactly 0700; the home root-owned and not group or other writable. The
`(device, inode)` of every component is pinned (`Custody`). Before each write, owner change,
rename, staging and compose run, `recheck()` compares every path (by `lstat`, no link followed)
with the pinned identity, owner and mode; a moved, replaced, linked or widened component refuses.
Owner changes go through the pinned descriptor (`fchown`/`fchmod`), renames through the pinned
directory descriptors (`renameat`). A parent problem is never a ring problem:

| Operation | Invalid parent (type, owner, mode, link, changed path) |
|---|---|
| `install`, `start`, `update`, `resolve`, `recover` (any app container of a ring release) | `require_ring`: exit 5 `identity custody refused: <component> ...`, nothing started |
| update capture | the capture stops (`RuntimeError`), as for a ring problem |
| `recover` ring decision, with or without `--restore-keyring`, and its resume | exit 4 `REFUSED: identity custody is not as required (...)`, before the journal or anything else changes (the old code read this as an invalid live ring and permitted replacement) |
| ring restore | the chain is opened and pinned before the journal changes; every rename rechecks |
| `identity init` | exit 5 `identity custody directory refused`, nothing created |
| `identity keyring-check` | exit 3, `identity custody: ...`; nothing below the invalid parent is listed or followed |
| `identity keyring-reset` | exit 5 before the maintenance record, the quiesce or the owner change |

**F-103: maintenance binding.** The maintenance record is
`{"format": "aegis-identity-maintenance/1", "operation": "keyring-reset", "installation",
"release", "image", "db"}`. A reset resumes (and only then accepts the store owned by 10001) only
when the open record equals the record of the selected installation, release, image and
database; a stale, foreign, earlier-format or unreadable record refuses before any change
(exit 5, "stale or foreign"). After the compose run the store goes back to root through the
pinned descriptor even when the chain changed meanwhile (then exit 4, services stay stopped).

**F-104: affirmative first use.** `state/identity-custody.json`
(`aegis-identity-custody/1`: installation id, status, key id, by) is written as `initialising`
before any key exists and `established` once the ring is in place; a confirmed reset and a paired
restore rewrite it with the new active key. `identity init` proceeds only when:

| Situation | Result |
|---|---|
| no record, no history | first use: record, stage, rename, establish |
| record `initialising` (interrupted init) | resumes from what the store shows: staged ring verified, ring already renamed, or nothing staged |
| record `established`, ring missing | refused: restore the paired ring or confirm the loss with `keyring-reset` |
| no record, but any history sign | refused (signs: retained ring material; an update record that captured identity or paired a ring, unreadable records count; the selected release serves identity) |
| record of another installation, unknown format or status, unreadable | refused as ambiguous |
| a staging directory without an `initialising` record | refused, named |
| a ring exists | refused |

Installations initialised by the DEV-100 `aegisctl` have a ring and no record: `init` refuses
(the ring exists) and, after a loss, the history signs refuse; `keyring-check` reports
`custody record: none`. A reset or restore writes the record.

**Fixture evidence.** Offline (`identity-custody-test.py`, 26 cases): `CustodyChain` (created
chain private; parent mode, owner, links, a file; path changed after pinning, owner change
refused through a changed path; `_ring_decision` and `_restore_ring` refuse an invalid parent
with and without the explicit request and leave store and evidence unchanged) and
`FirstUseAndMaintenance` (records, history signs, maintenance binding per field). Section 88:
Z1 interrupts init after the record, after staging and after the rename; Z8 makes seven parents
invalid in turn (store mode and owner, identity mode and owner, identity and store as links, the
store as a file) and runs reset, check and start against each: exit 5 or 3 naming the parent,
the custody tree, evidence tree and state listing unchanged, the running app container neither
stopped nor restarted, then after the exact reversal the same commands work; a stale record
changes nothing; an interrupted reset with its record changed in each field (database, release,
installation, image) or with an invalid parent refuses with the store still 10001 and the
record unchanged; the restored record resumes and completes. Z9 proves init refuses after a loss
with the record, without it (history) and with another installation's record, creating nothing.
