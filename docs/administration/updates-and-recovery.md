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
   default privileges) must equal the record;
5. only on `RESTORED_VERIFIED`: journal `finalizing`, close the marker as `restored` in the new
   database, switch `current.json` to it, start the previous release, exit 0. Otherwise journal
   `recovery-refused`, exit 4.

Before restoring, `recover` checks that `current.json` still selects the failed database and
stops the app, proxy and any leftover job, with the same fail-closed quiescence check as `resolve`. Each attempt uses a new database name (`aegis_r<id>`, then
`aegis_r<id>_1`, ...); interrupted or refused attempts are never reused or selected.

The failed database is not dropped. Drop it manually once you no longer need it for analysis.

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
  are, the update is finalized as completed (exit 0); otherwise the gate runs as in section 3;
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
`gate-update-<n>.json` and `gate-recovery-<database>.json` (the gate decisions, when a gate ran) and the final journal. They contain the full database contents.
Keep them as long as you might need to recover to that point, and protect them like the
database itself; `aegisctl` never deletes them.
