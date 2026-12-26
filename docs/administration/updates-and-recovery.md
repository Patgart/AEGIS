# Updating and recovering AEGIS (`aegisctl update`, `resolve`, `recover`)

Status: WP-002 implementation for PO review (COORD-20261214-PO-011). Contract: ADR-033 r3
decisions 1-11 and design section 5. Installation, ports and ownership:
`docs/installation/deployment.md`.

Replacing the image alone never reverses a database migration. An update is therefore one
serialized host-side operation: stop writers, capture, back up, migrate, gate, cut over. A
failed update either restarts the previous release, when the evidence proves the database is
still compatible with it, or stops and requires a verified restore.

## 1. Before an update

1. Copy the new release directory to the host and run `aegisctl release-add <dir>`. aegisctl
   first copies the four release files into a root-only staging directory under
   `AEGIS_HOME/releases`, then verifies only those copies: the signature over the exact manifest
   bytes it parses, the platform, the bundle digest, the image archive digest and the image's
   content digests, which the signed manifest lists. Only then is the staged archive loaded.
   An untrusted signer or any change after signing is refused (exit 5); a change to your source
   directory after staging has no effect. Every later command re-verifies the registered
   manifest and bundle and uses the image only under one of its signed digests.

   **Runtime images (DEC-057).** A release contains only the AEGIS application image and the
   deployment bundle. PostgreSQL, Caddy and BusyBox are the official Docker Hub images, pinned
   in the signed bundle as `docker.io/library/<name>:<tag>@sha256:<digest>`. Before it changes
   anything, `aegisctl` has Docker Compose pull each pin that is not present, using the verified
   bundle's own configuration (`docker compose pull --policy missing <service>`); starting a
   service never pulls (`pull_policy: never`). This preflight runs in `release-add`, `install`,
   `start`, `update`, `resolve` and `recover`; if it fails, a running installation keeps its
   selected release, containers and database. The host therefore needs access to Docker
   Hub (`registry-1.docker.io`, `auth.docker.io` and its blob storage) when you add a release or
   when a pinned image has been removed; a registry mirror configured in Docker works the same
   way. If a pin cannot be pulled (registry unreachable, wrong or unknown digest), or the bundle
   names any other image, the command is refused (exit 5) and nothing changes. Starting and restarting need no registry while the images stay
   on the host, so do not prune them. Hosts without registry access are not supported yet
   (ADM-017, planned for WP-068).
2. Make sure `AEGIS_HOME/evidence` has room for one full `pg_dump` of the database.
   Networks (F-091, DEC-071): `aegisctl` owns the three Docker networks; the update preflight
   (before the journal) refuses a network that is not provably this installation's, a second
   network of the same name, or one that differs from the target's plan and that `aegisctl` did not
   create (for example a Compose-created `edge` network from before the edge integration). Such a
   refusal changes nothing; reconcile as described in the deployment reference (installation-owned
   networks, reconciliation): only a verified legacy network of this installation is removed by its
   operator; a foreign, replaced or unknown network or container is left to its owner. Then repeat
   the update. Use the `aegisctl` of this revision for releases whose bundle
   declares external networks.
3. Expect downtime: the app is stopped for the whole update.

## 2. What `aegisctl update <release>` does

Every step runs under an exclusive lock on `AEGIS_HOME/state/lock`. A second `aegisctl`
command refuses with "another aegisctl operation is running" (exit 5). Before each step the
journal `state/journal.json` is written atomically.

| Journal step | Action |
|---|---|
| `stopping-writers` | Re-verify both releases, stop the app and any leftover one-off containers. If any database session of `aegis_app` or `aegis_migrator` is still active, restart the previous release, write `state/refused-<update-id>.json` and refuse (exit 5). Capture never runs with a live writer. |
| `capturing` | Insert an update marker into `aegis_ops.update_marker` (a unique index allows only one open marker, so a second concurrent update is refused by the database too). Read the schema, data and privilege state with the previous image. Write `backup.dump` (`pg_dump -Fc`, 0600). Write the update record `record.json` and its digest `record.sha256` (0400, created exclusively) and store the same digest with the marker. |
| `migrating` | Run the migration job of the target image as `aegis_migrator`. It takes an advisory lock, refuses migration files that differ from the image's signed manifest or from what was applied before, and records an integrity hash after each migration. |
| (sessions) | Success only: before `finalizing`, the identity session check of section 4a runs (DEC-076). It changes nothing for an installation without identity and for an ordinary update. |
| `finalizing` | Success: the journal records the intended end state (outcome, release, database) before anything changes; then the marker is closed as `completed`, `state/current.json` switched, the target release started and the journal archived into the evidence directory. Exit 0. |
| `gate` | On failure, the release gate of the previous image compares the live database with the record (see 3). |

The update record binds: installation ID, database name and OID, update ID, previous and target
release names, signed and local image IDs and release-manifest digests, the migration files and
their hashes of both releases, the writer-stop evidence (0 sessions), the backup's size, SHA-256
and table-of-contents digest, and the captured schema, data and privilege fingerprints.

## 3. Outcomes after a failed migration

| Gate decision | Meaning | aegisctl |
|---|---|---|
| `PREVIOUS_EXACT` | The database is unchanged (an atomic migration rolled back). | Journal `finalizing`; close marker `previous-allowed`, restart previous release, exit 2. |
| `PREVIOUS_COMPATIBLE` | Only migrations the previous release's manifest declares expand-safe were applied; data, other tables and privileges are unchanged. | As above, exit 2. A later corrected release resumes from there; the migration job refuses if an applied migration file was edited. |
| `RESTORE_REQUIRED` | Anything else: a non-atomic migration ran, a migration not declared expand-safe was applied, tables, data or grants changed. | Journal `restore-required`, nothing started, exit 3. Run `aegisctl recover`. |
| `STOP_UNVERIFIED` | The evidence cannot be trusted or does not match: missing, edited or foreign record, record digest not equal to the installer's or the marker's, wrong database or installation, record of a closed update, writers not stopped, artifacts not matching. | Journal `stopped`, nothing started, exit 4. Investigate; no automatic path. |

Before any gate, restore, start or cutover, aegisctl re-verifies both registered releases and
compares them with the record: release name, signed image ID, local image ID and signed manifest
digest. A different artifact, even one validly signed with the same release name and the same
migration files, stops the command (exit 4) without changing the journal; restore the recorded
release registration and run the command again. The gate repeats the same comparison and
records it in its decision.

## 4. Recovery (`aegisctl recover`)

Allowed only after `restore-required` (or a refused recovery attempt). It:

1. re-checks the record against the installer's digest and the backup against the recorded size,
   SHA-256 and table of contents; a corrupted or replaced dump is refused (exit 4);
2. creates a **new** database `aegis_r<first 8 hex digits of the update ID>` (or `--database`); an existing database of that name is refused, revokes public access and
   restores the backup into it with `pg_restore --exit-on-error`; the failed database is kept
   unchanged for investigation;
3. writes a recovery attestation (update ID, dump digest, record digest) into the new database;
4. runs the recovery gate with the previous image: applied migrations and their integrity
   hashes, table shapes, data fingerprints and privileges (database, schemas, relations,
   default privileges) must equal the record. A check constraint that PostgreSQL prints
   differently after a dump and restore (a list of allowed values on a text column, as identity
   uses) is compared in the form a restore produces; any real difference still refuses (F-098);
5. on `RESTORED_VERIFIED`, if the restored database can hold identity sessions, removes every
   session from it with the previous release's image before anything starts (section 4a); a
   failure there is a refused recovery (journal `recovery-refused`, exit 4, the attempt's database
   kept, nothing started; run `recover` again);
6. only then: journal `finalizing`, close the marker as `restored` in the new
   database, switch `current.json` to it, start the previous release, exit 0. Otherwise journal
   `recovery-refused`, exit 4.

Before restoring, `recover` checks that `current.json` still selects the failed database and
stops the app, proxy and any leftover job, with the same fail-closed quiescence check as `resolve`. Each attempt uses a new database name (`aegis_r<id>`, then
`aegis_r<id>_1`, ...); interrupted or refused attempts are never reused or selected.

The failed database is not dropped. Drop it manually once you no longer need it for analysis.

## 4a. Sign-in sessions after an update or a recovery (DEC-075 P-2/P-3, DEC-076)

Status: implemented for PO review in COORD-20261225-DEV-098, corrected under PO-013 (F-099);
exercised with the test-only identity fixture releases (suite section 88 W, X and Y) and, since DEC-085 (DEV-103), with the
standard product release, which carries identity through `identity.0005` (section 88 I, R, U, F and G). For the
pre-integration product release (no identity) this step always reports "not needed".

A restored database contains the sign-in sessions that were valid when the backup was taken, and
the change to the digest-keyed session store (identity migration `identity.0005`) leaves sessions in
the old raw-key table that the new release no longer manages. In both cases `aegisctl` removes
every session from the database it is about to select, **before** it records `finalizing`,
switches `current.json` or starts anything. Everyone signs in again afterwards. Nothing else
changes: accounts, authenticators, recovery codes, admission counters, enrolment state and
security events stay as they are.

**When it runs.** The decision uses only verified evidence: the update record's applied migrations
at capture (`state.applied`, bound by the record digest) and the selected release's signed manifest.

| Situation | Evidence | Action |
|---|---|---|
| Installation without identity (no `identity.*` or `sessions.*` migration at capture) | record | Not needed; if session rows exist anyway, stop (exit 4): contradictory evidence. |
| Ordinary update of an identity release (`identity.0005` already applied at capture) | record + target manifest | Not needed; sessions are kept. Every session table the evidence requires must still exist (F-099), otherwise stop (exit 4). |
| Store transition: identity at capture without `identity.0005`, target manifest has it | record + target manifest | Invalidate with the **target** release, after its migrations completed. |
| Identity release at capture, target without `identity.0005` | record + target manifest | Not needed; sessions kept (no store change). |
| Recovery (`aegisctl recover`) of a backup with identity | record | Invalidate in the **restored** database with the **previous** release, after the recovery gate. |
| Previous release allowed (`PREVIOUS_EXACT`/`PREVIOUS_COMPATIBLE`), aborted update | — | Not run: the database was neither restored nor changed in its session store. |

**How it runs.** With every writer stopped (the same quiescence check as section 5) and the
database container of the selected release running: (1) the database must be the update's own:
its open marker (update) or its recovery attestation (recover) carries this update ID and record
digest; (2) no session rows where the record shows no identity, and every session table that the
evidence requires exists (also when no invalidation is planned, F-099); (3) the selected release's
image must contain the invalidation command (`identity.sessions`); (4) `python -m identity.sessions
invalidate` runs as a one-off container of that release: one transaction, exclusive locks on the
four session tables, at most 5 seconds of lock wait; (5) afterwards every session table must be
empty. Output: `sessions invalidated: registry=N, pending=N, digest=N, legacy=N` (counts only).

**Failures (fail closed; nothing is selected or started).**

| Failure | Update path (`update`, `resolve`) | Recovery path (`recover`) | What to do |
|---|---|---|---|
| Database not bound to this update | exit 4 `STOP_UNVERIFIED`, journal unchanged (`migrating`) | exit 4, journal `recovery-refused`, attempt database kept | Investigate; do not select by hand. |
| Required session table missing (also on an ordinary update that keeps sessions), or session rows where the record shows no identity | as above; message `lacks the session tables [...] its evidence requires` or `holds session rows` | as above | Investigate (contradictory evidence). The journal and every earlier evidence file are kept; after the cause is removed, `aegisctl resolve` (update) or `aegisctl recover` (recovery, a fresh restore) retries. |
| Selected release has no invalidation command | exit 4 `REFUSED`, journal unchanged | exit 4 `REFUSED`, `recovery-refused` | See "Unsupported rollback" below. |
| Lock wait exceeded (another transaction holds a session table), command failure | exit 4 `STOP_UNVERIFIED`; the command reports `nothing was changed, retry` | exit 4, `recovery-refused` | End the competing work (`pg_stat_activity`), then `aegisctl resolve` (update) or `aegisctl recover` (recovery). |
| Rows remain after the command | exit 4 `STOP_UNVERIFIED` | exit 4, `recovery-refused` | Investigate. |
| Interruption (crash, power loss) before `finalizing` | `resolve` repeats the invalidation on the never-served database, then finalizes | `resolve` abandons the attempt (back to `restore-required`, exit 3); `recover` restores and invalidates a fresh database | Run the command named. |
| Interruption after `finalizing` (selection or start done) | `resolve` finishes; **no second invalidation**; sessions created after the start are kept | same | Run `aegisctl resolve`. |

**Unsupported rollback.** A recovery to a release whose image lacks `identity.sessions` (for
example an identity release from before this change) is refused, because its restored sessions
could not be removed. The installation stays stopped in `recovery-refused` with the attempt's
database kept. There is no supported way forward in this revision; do not select the database by
hand. Whether such recoveries need another path is an open product decision (DEV-098 decision list).

**Operator steps.** 1. Run the update or recovery as usual. 2. If it ends with exit 4 and names the
session invalidation, read the reason: for a lock wait, find and end the competing transaction;
then run the command it names (`aegisctl resolve` or `aegisctl recover`). 3. After exit 0, every user
(including the administrator) signs in again. 4. If an administrator cannot sign in (lost password
or authenticator), use host recovery (`python -m identity.recover <user>` in the app container on
a terminal; the `aegisctl identity recover` wrapper is not implemented yet).

## 4b. Identity key ring custody (DEC-082; the product since DEC-085)

Status: implemented and verified for releases whose signed bundle mounts the identity key ring:
since DEC-085 (DEV-103) the standard product release (`0.1.0.dev1` and later) and the test
fixtures. Not activated publicly. Design,
trust boundaries and evidence: [custody.md](../architecture/wp-004-evidence/po001/custody.md).

**Layout.** `AEGIS_HOME/identity/` (root 0700) holds `store/` (root 0700) with the live ring
`store/keyring/` (UID 10001, 0700, one 32-byte `<id>.key` per key, 0600) and `retained/` (root
0700). Only the app service sees the live ring, read-only. Update evidence keeps a root-only copy
in `evidence/<update-id>/keyring/`. Do not change owners or modes by hand: every start refuses a
ring that is not exactly as described, naming the condition.

**Custody directories.** `identity/` and `identity/store/` must be real directories (not links),
owned by root:root with mode 0700. Every identity command refuses (exit 5, or exit 4 during a
recovery) when one of them is not, naming the directory, before it writes, changes an owner,
mounts or starts anything; running services keep running. Put the directory back as described
(no `chmod -R`, no link) and run the command again.

**Create the ring once, explicitly.** On a new installation, before installing or updating to a
release with identity: `aegisctl identity init`. It writes `state/identity-custody.json` (this
installation's key ring record) and never replaces a ring. If it was interrupted, run it again:
it completes its own initialisation or names what to inspect. It refuses after a loss: when the
record says the ring was established, when there is no record but the installation has used
identity (update evidence with identity, retained ring material, a selected release with
identity), and on a record of another installation. After a loss, restore the ring paired with
a backup (`aegisctl recover --restore-keyring`) or confirm the loss with
`aegisctl identity keyring-reset`; both rewrite the record.

**Check without changing anything.** `aegisctl identity keyring-check` (exit 0 usable, 3 not
usable) reports the layout, the live ring's key ids, retained material by name, every paired
evidence ring and whether the live database can use the live ring.

**Updates.** With identity applied, the update pairs the live ring with its backup (record field
`keyring`, evidence copy). An update refuses to start when the ring is not usable.

**Recovery and the ring.**

- `aegisctl recover` verifies the evidence ring against the record before anything changes;
  damaged evidence stops it (exit 4). Restore the evidence directory from your own copy; never
  edit it.
- If the live ring is not the ring paired with the backup (lost, replaced, damaged), recover stops
  (exit 4) and names both key sets. Decide:
  - the live ring was damaged or replaced by mistake and the backup's ring is the right one: run
    `aegisctl recover --restore-keyring`. The live ring is moved to
    `identity/retained/superseded-<update-id>` (kept), the paired ring is restored from a verified
    copy, and the restored database must open every sealed secret with it before it is selected.
    Credentials revoked after the backup was taken come back with that backup (sessions do not:
    every session is invalidated). Review the security events afterwards;
  - otherwise investigate first: `aegisctl` never restores a ring by key id and never resets on its
    own.
- An interrupted `recover` (also during the ring restore) is finished by `aegisctl resolve`
  (back to `restore-required`) and `aegisctl recover` again; the ring restore continues where it
  stopped.
- A record written before DEC-082 with identity applied has no paired ring: recover stops (exit 4).
  Such records exist only on test installations; do not try to pair a ring by hand.

**Confirmed loss: offline reset.** Only when no copy of the ring that opens the database exists
(no matching evidence ring, no backup): on the host terminal run `aegisctl identity keyring-reset`.
It stops the app and proxy, runs the ADR-034 D9 reset on that terminal (type the installation id
it shows), and starts the services again. Every TOTP secret, recovery code and session is revoked;
then re-enrol each account with `aegisctl identity recover <username>` (terminal only). A usable
ring is never reset. If the reset is interrupted or ends with "run the command again", every
service stays stopped and every start is refused until `aegisctl identity keyring-reset` (with the
reference or `--declare-lost` it printed, if any) completes. The open reset is recorded in
`state/identity-maintenance.json` for this installation, release, image and database; a record
that names anything else (stale or foreign) is never resumed: the command refuses without
changing anything, and you inspect the record before removing it. Rolling back a reset is not possible:
the old ring is retired, and an older backup restores the older credentials only together with its
own paired ring.

**Retained material and disposal.** `store/.keyring.retired-*`, `store/.keyring.lost-*.xid`,
`retained/superseded-*` and every `evidence/*/keyring` stay until you remove them. Before removing
one, confirm with `keyring-check` that no backup or evidence you still keep needs that ring (a dump
can only be used with the ring paired with it). Remove offline (services stopped) as root; nothing
is removed automatically.

**Conflicting operations.** All of these commands take the installation lock: a second command
refuses while one runs. `keyring-reset` refuses during an open update; `init`, `start`, `update`
and `recover` refuse while a reset is open.

## 4c. First administrator and sign-in source policy (DEC-083; the product since DEC-085)

Status: implemented and verified for the standard product release since DEC-085 (DEV-103; suite
section 88: upgrade from the pre-integration product in installations I, R and U, fresh
installation in F and G). Before DEC-085 the same steps were verified on the disposable DEC-083
candidate. On a release without identity these commands refuse because no identity release is
selected. Nothing here is activated publicly. Evidence:
[dec085/README.md](../architecture/wp-004-evidence/dec085/README.md),
[fresh-install.md](../architecture/wp-004-evidence/po003/fresh-install.md).

**Updating to the first product release with identity (`0.1.0.dev1`, DEC-085).** The release
mounts the key ring, so run `aegisctl identity init` once before `aegisctl update 0.1.0.dev1`;
without it the update refuses before stopping anything (exit 5) and the installation keeps
serving the previous release. An installation set up by an earlier aegisctl has no identity
yet: `identity init` gives it one at this point (F-107), once, and refuses with no change when
the installation shows earlier identity use or copied state. The update applies the 20 identity, account and session migrations
(all expand-safe). Afterwards setup is open with no token: create the first administrator as
below. Going back to `0.1.0.dev0` is refused by the migration gate (section 3); it needs the
pre-update backup. A new installation of `0.1.0.dev1` follows the fresh-installation order
below.

**Fresh installation with an identity release (F-106).** Tested order on an empty host
directory, with no earlier product install:

1. `aegisctl init ...` and the certificate source, as for any installation (sections 1 and 2).
2. `aegisctl release-add <identity release>`.
3. `aegisctl identity init` (key ring custody, first use, section 4b). Without it
   `aegisctl install` refuses (exit 5) before it creates a network, starts the database, runs a
   migration or selects the release: nothing exists afterwards and init can still run. If init is
   interrupted, run it again: it resumes its own record (`aegisctl identity keyring-check` then
   verifies the ring); a second init after success refuses.
4. `aegisctl install <identity release>`. If it is interrupted after the migrations and before the
   release is selected, nothing is selected and `aegisctl start` refuses (not installed): run
   `aegisctl install` again (the migrations are idempotent). If it is interrupted after the
   release is selected, `aegisctl install` refuses (already installed): run `aegisctl start`.
5. The first administrator, below. Setup is open with no token and no account; without a
   session every identity read is `401` and protected routes are absent (`404`).

**First administrator.** After `aegisctl install` or `aegisctl update` to an identity release,
setup is open with no token.

1. On the host, as root, in a terminal: `aegisctl identity setup-token [--ttl-hours 1..72]`
   (default 24). The token is generated on the host and shown only on that terminal; the app
   receives only its SHA-256. It is never logged, written to a file or passed as an argument. A
   second run replaces the previous token (the old one stops working).
2. Open `https://<site>/setup` in a browser and enter the token, then the administrator's name,
   password and authenticator code. Keep the recovery codes the page shows once.

Refusals (nothing is issued): no terminal, an open update or key ring maintenance, no usable key
ring, or the app not running (the message names the condition); setup already complete (exit 3:
sign in, or use `aegisctl identity recover <username>` for lost access). A failure of the app
command is exit 4, nothing changed.

**Sign-in source policy (ADR-034 D8).** `aegisctl identity source-policy` shows the policy;
`--set "<network> [<network> ...]"` replaces it; `--clear` removes it (every source may sign in).
Networks are comma or space separated, at most 64, IPv4 or IPv6, host bits zero, never `/0`. The
installer applies the app's own rule (they are tested to agree case by case) and refuses before
writing anything; the app validates the rendered value again and refuses to start on any
difference. The change takes effect on the next `aegisctl start` (the app is recreated). The
address compared is the client address the app sees: in integrated mode the TCP peer of the proxy
(for connections through a published port on the host, Docker's address on the ingress network,
not the browser's own address), in relay mode the address the trusted relay appended. Identity
requests from other sources get `403 source-not-allowed` before any credential is checked. `aegisctl init --admin-source-cidrs` sets it at initialisation.

**Interruptions and limits.** An update to an identity release that is interrupted before its
migrations ran is closed by `aegisctl resolve`, which restarts the previous release (exit 2; run
the update again). `aegisctl recover` serves only an update whose gate decided `RESTORE_REQUIRED`;
it restores the pre-update backup with its key ring pairing and signs every user out before
anything is served. Going back from an identity release to a release without identity is refused
by the migration gate; it needs the pre-update backup of that release.

## 5. Interrupted updates (`aegisctl resolve`)

If `aegisctl` was interrupted, the journal remains and every mutating command except `resolve`
and `recover` refuses.

**Writer quiescence (fail closed).** Before it classifies anything, restores, selects or starts a
release, `aegisctl` stops leftover writers (an interrupted migration job, gate runs and, except
during finalization, the app and proxy) and then proves that none remains: no such container is
still running in the project, and the running database has no session of `aegis_migrator` (nor of
`aegis_app`, except during finalization once the selected release may already run). Sessions left
behind by a stopped container (PostgreSQL keeps a backend busy until its current statement ends)
are terminated with `pg_terminate_backend`, which rolls back their open transaction; the gate then
classifies what remains committed. If a container is still running, the sessions cannot be
counted, or a writer session keeps coming back during the last 5 of 15 seconds (a client outside
this installation's containers), the command stops with exit 4 and **leaves the journal as it
was**. Find and stop that writer (`pg_stat_activity` shows its address), then run `aegisctl
resolve` again.

**Database pin.** Every step uses the Compose bundle of the release it is acting for: before
finalization the update's previous release (whose selection `resolve` checks first), during
finalization the release being finalized. A retry after the services started therefore never
restarts the database container with another release's database image.

`resolve` then continues by journal step:

- interrupted before the migration job started (`stopping-writers`, `capturing`): close the
  marker as `aborted` and restart the previous release (exit 2);
- interrupted while or after the migration job ran (`captured`, `migrating`): the target image
  checks, read only, whether all its migrations are applied with matching integrity. If they
  are, the session check of section 4a runs (again, if it already ran) and the update is
  finalized as completed (exit 0); otherwise the gate runs as in section 3;
- interrupted during the gate: the gate runs again;
- interrupted during finalization (`finalizing`): finalization is repeated. Each step checks
  the state it would produce: a marker already closed with the intended outcome is kept, the
  selection is rewritten only if it differs, `docker compose up` leaves running services
  running, and the journal is archived. There is no second restore or cutover, and writes made
  after the services started are kept;
- failing during finalization after the release selection (DEC-070 option A, resolve
  forward), for example a refused edge network or a live edge difference at the start: the
  command fails (exit 5 for a refusal, 1 for a live difference), the journal stays at
  `finalizing`, the marker stays closed and the selected release and database stay selected; the
  services do not run until the cause is fixed. There is no automatic return to the previous
  release. Have what the message names fixed by whoever owns it (for example the owner of a
  foreign container on the edge network removes it; `aegisctl` never stops, removes or disconnects
  it, and neither should the operator without the owner), then run `aegisctl resolve` again; every
  retry while the cause remains fails the same way and changes nothing else. A refused edge
  replacement says which of this installation's verified containers it already stopped or removed
  (DEC-072, suite section 87 case Q); `resolve` continues from there. The journal closes only when the start succeeds; no migration,
  restore or selection is repeated (suite section 87 case N);
- interrupted while `aegisctl` creates a network (any command): the pending intent in
  `state/networks.json` is resolved by the next command, inside `resolve` too. A network that
  carries exactly that intent, this installation and role, equals the plan and has no containers
  is recorded (`recovered`); if the name is free or held by a network without the intent, the
  intent is dropped and nothing foreign is adopted (suite section 87 case O3/O4);
- interrupted after the journal was marked closed: it is archived (exit as the outcome);
- interrupted during a restore (`restoring`, `recovery-gate`): the attempt's database is
  recorded as abandoned and never selected; the update returns to `restore-required` (exit 3)
  and `recover` restores again into a fresh database;
- `restore-required`, `stopped` or `recovery-refused`: refuse; use `recover` or investigate.

Bypassing `aegisctl` does not help: with an open marker or a pending migration the app's
start-up check refuses to serve, and the readiness endpoint reports `maintenance`.

## 6. Evidence retention

`AEGIS_HOME/evidence/<update-id>/` keeps `record.json`, `record.sha256`, `backup.dump`,
`gate-update-<n>.json` and `gate-recovery-<database>.json` (the gate decisions, when a gate ran), the final journal and, with identity, `keyring/` (the paired key ring, section 4b). They contain the full database contents.
Keep them as long as you might need to recover to that point, and protect them like the
database itself; `aegisctl` never deletes them.
