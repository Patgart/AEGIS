# Backup, restore and recovery runbook (WP-006)

Scope: the Compose core profile ([RUNTIME.md](RUNTIME.md)). Requirements AEGIS-OPS-001 and AEGIS-SEC-001; security controls SC-05 and SC-07. Phase 1 covers synthetic data only. Real-data retention, offsite storage and RPO/RTO targets are out of scope until the first pilot (see [Known limits](#known-limits)).

## What is backed up

`scripts/backup.sh` takes a logical `pg_dump` of the `aegis` database in custom format. The dump covers the schema, its data, ownership and grants. It runs as the PostgreSQL superuser inside the container, so row-level security does not hide any rows.

The dump does **not** include:

- **The database roles and their passwords.** They are cluster-wide. The target environment's initdb creates them again from its own `./secrets`.
- **Submitted report bytes awaiting processing** (`report_pending_payloads` rows; the table itself is included). Intakes that were still `pending` at backup time have no bytes after a restore: `scripts/restore.sh` parks them and the tenant resubmits identical bytes ([REPORTS.md](../api/REPORTS.md#restore-parking-wp-008-03)).
- **The Docker secrets.**
- **The backup key.**

The dump streams from the container straight into `gpg --symmetric` (AES-256). The plaintext never touches the host disk. Every backup writes two files:

| File | Content |
| --- | --- |
| `aegis-<UTC stamp>-<random>.dump.gpg` | Encrypted dump |
| `aegis-<UTC stamp>-<random>.json` | Manifest with the format, SHA-256 and size of the `.gpg` file, the schema revision, the PostgreSQL version, the dump duration and the per-table row counts. It contains no data. |

Each run reserves a unique name. Both files are written under `.partial` names and published (dump first, then manifest, never overwriting) only after both writes succeed, so concurrent backups cannot clobber each other and a manifest always sits next to a complete dump.

The row counts are read right after the dump. On a quiet instance they match the dump exactly. Under concurrent writes they are only indicative. Stop the `api` service first when exact counts matter.

## Keys and secrets

| Secret | Where it lives | Needed for |
| --- | --- | --- |
| Backup key (passphrase file, `AEGIS_BACKUP_KEY_FILE`) | Off the backup host, for example in a password manager or secrets store, with an offline copy. Use mode `600` or `400`, owned by the user who runs the scripts. Both `backup.sh` and `restore.sh` refuse a key file with any group or other permission bit, or one owned by another user. | Taking and restoring backups |
| `secrets/aegis_db_*_password` | Each environment's own `./secrets` (`scripts/generate-dev-secrets.sh`) | Starting PostgreSQL, migrations and the API |

To create a key, run: `umask 077; head -c 32 /dev/urandom | base64 > /secure/aegis-backup.key`.

A lost key makes every backup taken with it unrecoverable. Never store the key next to the backups.

## Take a backup

```bash
AEGIS_BACKUP_KEY_FILE=/secure/aegis-backup.key scripts/backup.sh            # project "aegis" -> ./backups
AEGIS_COMPOSE_PROJECT=other AEGIS_BACKUP_KEY_FILE=... scripts/backup.sh /mnt/backup-target
```

The `./backups` directory is git-ignored. Take a backup before every upgrade (`docker compose build && docker compose up -d`).

## Restore

A restore always goes into a **new Compose project with an empty volume**. The script refuses a database that already has the `aegis` schema. Restoring into a new project never touches the volume of the instance you are replacing.

```bash
AEGIS_BACKUP_KEY_FILE=/secure/aegis-backup.key \
AEGIS_COMPOSE_PROJECT=aegis-restore AEGIS_API_PORT=8001 \
  scripts/restore.sh backups/aegis-<stamp>-<random>.dump.gpg
```

Prerequisites:

- The `aegis-backend:local` image must be at the backup's schema revision or newer. Migrations run forward after the restore; a downgrade is not supported.
- The `./secrets` files must exist.
- `gpg` and `jq` must be installed on the host.

`scripts/restore.sh` runs these steps:

1. Verifies the SHA-256 against the manifest.
2. Starts PostgreSQL. initdb creates `aegis_migrator`, `aegis_runtime` and `aegis_worker`.
3. Pipes `gpg --decrypt` into `pg_restore --exit-on-error --single-transaction`. A failed restore leaves an empty database, never a partial one.
4. Revokes every restored session, so all users sign in again.
5. Records an `instance.restored` audit event (actor `system`).
6. Runs `migrate`, which is a no-op at the same revision.
7. Parks pending reports whose bytes the backup did not carry (`python -m app.cli park-pending` in the `migrate` service). Each becomes `needs_resubmission` until the tenant uploads the same file again ([REPORTS.md](../api/REPORTS.md#restore-parking-wp-008-03)). The script prints `parked_reports=<n>`.
8. Starts the API **on host loopback only**, then waits for `/health/ready` to return 200. The script:
   - forces `AEGIS_API_BIND_ADDRESS=127.0.0.1` and ignores any other value from the shell or `.env`;
   - uses `compose.yaml` alone (`-f compose.yaml`; `COMPOSE_FILE` and `compose.override.yaml` are ignored);
   - refuses to start when the effective configuration publishes any port other than the API on 127.0.0.1;
   - checks the bindings again after start, and stops the API if that check or the start fails.

### Cutover (a separate operator step)

A restore never makes the instance reachable by users. Verify the restored instance on `http://127.0.0.1:<port>` first: readiness, sign-in, the expected tenants and domains, and the audit trail. Then cut over deliberately:

1. Stop the old project.
2. Do one of the following:
   - Point the reverse proxy or the published port at the restored project, recreating its `api` with the intended `AEGIS_API_BIND_ADDRESS`.
   - Restore again under the live project name after `docker compose down --volumes` on that project.

Only use `down --volumes` once a rehearsal has verified the backup.

**Downtime.** The instance is unavailable from the moment the old one stops until the restored API reports ready. In the rehearsal below, that time was about 10 s for synthetic data, plus the time to stop the old stack. Changes made after the backup are lost. The recovery point is the last backup.

## Rehearsal and timed evidence

`scripts/restore-rehearsal.sh` runs in CI as the `restore-rehearsal` job, which writes its evidence to the job summary. It runs these steps:

1. Builds the image. Each run uses unique Compose project names (`aegis-rh-<run>-src` and `aegis-rh-<run>-restore`), and cleanup removes only the containers and volumes of that run.
2. Loads synthetic data into a source stack: two tenants, admins, a viewer and a denied action. With report intake enabled (the stacks run as `development` for that, because production refuses intake while DR-002 is open), it submits one synthetic report that the worker applies and a second one that stays pending at backup time. It also claims a domain, issues a challenge, and publishes the TXT value on a controlled DNS responder (`scripts/rehearsal/compose.dns.yaml`, source stack only). It then verifies the domain through the real `servers` resolver adapter, first `pending` and then `verified`.
3. Backs the source up with a throwaway key, and runs two more backups concurrently into one directory to check that they produce two distinct, complete pairs.
4. **Destroys the source stack and its volume.**
5. Restores into an isolated project on port 8011.
6. Checks the restored instance:
   - Schema revision and per-table row counts match the manifest.
   - Readiness returns 200.
   - The restored API is published on 127.0.0.1 only and PostgreSQL publishes no port, although the rehearsal runs the restore with `AEGIS_API_BIND_ADDRESS=0.0.0.0` inherited, a `COMPOSE_FILE` overlay publishing extra ports and (if the checkout has none) a `compose.override.yaml` doing the same.
   - Application roles have no superuser, BYPASSRLS, CREATEROLE or CREATEDB attributes.
   - Every table is owned by the migrator, and RLS is both enabled and forced on `tenants` and on every table with a `tenant_id` column.
   - Restored sessions are revoked.
   - Users can sign in with their restored passwords.
   - Tenant separation holds: the other tenant's memberships and domains return 404, the other tenant's admin cannot see the restored domain, and memberships are kept exactly.
   - The restored domain is still `verified`, and the audit trail keeps the verification result.
   - All three domain tables keep RLS enabled and forced.
   - Reports: the manifest shows 1 pending payload at backup time; the restored database has none and does not contain the pending report's bytes; `restore.sh` parked exactly that report; the worker claims nothing before resubmission; identical resubmission returns `requeued` once and then `duplicate`; the worker applies it, leaving two applied reports, one requeue event and no pending bytes.
   - CSRF still protects mutations.
   - The audit trail is complete. No password appears in the source or restored logs or the audit trail, and the challenge value appears nowhere in those or in the restored database. The scans read collected files, never pipes, and a failed or empty collection fails the check.
7. Writes Markdown evidence to `$AEGIS_EVIDENCE_DIR` (default `backups/evidence`).

Reference run (sandbox, Linux 6.18, Docker Engine 29.9.3, Compose 5.7.1, PostgreSQL 18.7, schema revision 0005 with a verified domain, 2026-12-08):

| Measure | Value |
| --- | --- |
| Encrypted backup size | 11.8 kB |
| pg_dump + gpg | 0.51 s |
| Decrypt + pg_restore (single transaction) | 0.21 s |
| Restore start to readiness 200 | 9.00 s |
| Checks | 50 / 50 passed |

CI's first green rehearsal measured 8.99 s from restore start to readiness on the pre-domain schema. The Product Owner uses the CI result as the baseline. These numbers come from synthetic data.

## Recovery targets (candidates, DR-001 and DR-002 open)

The Product Owner proposes these pilot candidates. The human project owner approves them after a representative rehearsal on the target host:

| Target | Candidate |
| --- | --- |
| RPO | ≤ 24 hours |
| RTO | ≤ 4 hours |
| Schedule | Encrypted backup every 12 hours |
| Monitoring | Alert on a failed or stale backup |

Measure RTO from the declaration of the incident until the application checks pass. That span covers retrieving the key and the backup, the restore, reapplying retention, and the checks. Agree backup retention, key custody and backup storage before any real data is admitted (DR-002).

## Lost administrator: `recover-admin`

Use this when no one can sign in as an instance administrator, for example after a lost password, a lockout, or a disabled last admin. The command needs the **migrator** credentials, so it runs in the `migrate` service. It refuses to run with the runtime role.

```bash
printf '%s\n' "$NEW_PASSWORD" | docker compose run --rm -T migrate python -m app.cli recover-admin --login admin
```

Inside one transaction, while holding the same instance-admin lock as `disable-account`, the command does the following:

1. Sets the new password hash on the account and makes it an active instance administrator. If no account has that login, it creates one.
2. Revokes the account's sessions.
3. Clears its login lockouts.
4. Records `instance.admin_recovered` (actor `operator_cli`, `details.reason` = `existing_account` | `new_account`).

The command never grants tenant access, because instance admins hold no implicit tenant membership. To recover a tenant whose admins are all disabled, an instance administrator runs `enable-account` or `add-member`.

## Rotate a database role password

Role passwords live in the volume; initdb set them once. To rotate the runtime role's password:

```bash
umask 077; head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n' > secrets/aegis_db_runtime_password.new
docker compose exec -T -u postgres postgres psql -X -U postgres -d aegis -v ON_ERROR_STOP=1 \
  -c "ALTER ROLE aegis_runtime PASSWORD '$(cat secrets/aegis_db_runtime_password.new)'"
mv secrets/aegis_db_runtime_password.new secrets/aegis_db_runtime_password && chmod 644 secrets/aegis_db_runtime_password
docker compose up -d --force-recreate api
```

The password briefly appears in the `psql` process arguments inside the container. Run the rotation on a host where only operators have shell access. For the migrator, use the same steps with `aegis_migrator` and `secrets/aegis_db_migrator_password`, and nothing to recreate: the migrator connects only during `migrate`. Running sessions are unaffected, but connections opened after the `ALTER` need the new password, so expect API errors between the `ALTER` and the recreate.

## Reading the audit trail

Audit events are append-only. The runtime role has `INSERT, SELECT` only, and RLS is forced. A runtime connection sees only the tenant set in its request context. Instance-scope events are visible to the database superuser only.

For the synthetic preview, reading the audit trail is an authorized host-operator procedure. An operator with host access reads it like this:

```bash
docker compose exec -T -u postgres postgres psql -X -U postgres -d aegis -c \
  "SELECT occurred_at, scope, tenant_id, actor_type, actor_id, action, outcome, request_id, details
   FROM aegis.audit_events ORDER BY id DESC LIMIT 50"
```

`request_id` matches the `request_id` field in the API's JSON logs and the `X-Request-ID` response header.

### Recorded events

| Action | Outcome | Actor |
| --- | --- | --- |
| `instance.bootstrapped` | success | operator CLI |
| `account.created`, `account.password_changed`, `account.disabled`, `account.enabled`, `tenant.created` | success | operator CLI (instance admin) |
| `membership.created` | success | operator CLI (instance admin) |
| `membership.role_changed`, `membership.removed` | success | API account |
| `membership.role_changed`, `membership.removed` | failed, with `reason: last_admin` | API account |
| `membership.list`, `membership.role_changed`, `membership.removed` | denied, with `capability` (missing capability) | API account |
| `session.login` | success | API account |
| `session.login` | failed, with `reason` (bad credentials or locked) | anonymous; `actor_id` is set when the login exists |
| `session.logout` | success | API account |
| `instance.admin_recovered` | success | operator CLI (migrator) |
| `instance.restored` | success | system |

`details` holds only allow-listed keys. It never holds passwords, hashes, tokens or session material.

## Known limits

- These are logical backups only. There is no point-in-time recovery (WAL archiving), and the recovery point is the last backup.
- Scheduling, retention and offsite copies are left to the operator. A real-data backup policy is out of scope for WP-006.
- Restore works forward only. A backup from a newer schema than the image is not supported.
- The `audit:read` capability is reserved and exposes no endpoint. The PO deferred a read-only, paginated tenant audit endpoint to Phase 5 (Security Operations), with capability enforcement, tenant isolation and redaction tests. Instance-wide audit stays operator-only.
