# Identity key custody and host wrapper: proposal (PO-013 item 4, DEC-079 item 4)

DEV, 2026-12-26. **Proposal for PO review; nothing here is implemented.** DEC-079 item 4 approved
installer-managed custody outside the database as direction and requires location, permissions,
backup pairing, recovery and reset wrapper design before implementation. K1 policy (DR-19,
`cryptography` 51.0.1, C-15i records) is unchanged; full backup stays with WP-009.

## Today (test fixture only)

The identity code reads a key ring directory named by `AEGIS_IDENTITY_KEYRING_DIR`
(`backend/identity/keyring.py`: one 32-byte `<key id>.key` per key, 0600, directory not accessible
to others, optional `active`; any deviation refuses the whole ring, answered 503
`identity-unavailable`). In suite section 88 the fixture bundle (`deploy/tests/fixtures/identity/
patch-bundle.py`) binds a throwaway `<home>/identity-test-keyring` read-only into the app at
`/run/aegis-identity-keyring`. The reset (`identity.keyring_reset_cmd`, ADR-034 D9) and host recovery
(`identity.recover`) commands exist; no `aegisctl` command creates, backs up or resets the ring.

## Proposed custody

| Item | Proposal |
|---|---|
| Location | `<home>/identity/keyring/` on the host, inside the installation home that `aegisctl` owns; reset artefacts (`.keyring.reset-<attempt>/`, `.xid`, `.keyring.retired-<attempt>/`, `.keyring.lost-<attempt>.xid`) in `<home>/identity/`, the same filesystem, so activation is one `rename` |
| Ownership and modes | `<home>/identity/` root:root 0700; `keyring/` 10001:10001 0700, key files 10001:10001 0400, `active` 0400. The app (uid 10001) can read only through the mount below; no other container or host user can read it |
| Mount | app service only: `<home>/identity/keyring:/run/aegis/identity-keyring:ro`; worker, scheduler, proxy and database get no mount. One-off reset runs get `<home>/identity:/run/aegis/identity:rw` and run as 10001 |
| Creation | `aegisctl identity init` (new, host): refuses if a ring exists; key from the kernel CSPRNG written with `O_EXCL` and fsync on the host, never through a container argument, environment or log. Run by `install` of the first identity-bearing release (the release manifest declares that it needs a ring), so `start` never creates one implicitly |
| Startup | the app refuses to start on contradictory trust (DEC-079 item 5): ring configured but unreadable or not private is a startup refusal, distinct from intentionally unavailable identity |

## Pairing with update capture and recovery

| Event | Proposal |
|---|---|
| Update capture (`aegisctl update`) | when the record shows identity, copy the live ring into `evidence/<update id>/keyring/` (0700/0400) and record its key IDs and file digests in the update record (`state.keyring`), bound by the record digest like the dump |
| Recovery (`aegisctl recover`) | restore the paired ring together with the dump before the recovery gate: the current ring moves to `<home>/identity/.keyring.superseded-<update id>/` (kept), the evidence copy becomes the ring; the gate refuses if the ring's key IDs differ from the record |
| Key rotation or reset after capture | the record's ring is the one that opens the restored dump; the newer ring stays superseded, never deleted by `aegisctl` |
| WP-009 full backup | out of scope here; this pairing covers only the installer's own pre-update state (DEC-070, DEC-079 item 9) |

**Record format change.** `state.keyring` adds a field to the update record and the recovery path
gains one restore step. Both change durable recovery semantics, so DEV stops here until the PO approves
or amends this design (PO-013 item 5).

## Loss and reset

1. Ring missing, invalid or not matching the database: identity answers 503 `identity-unavailable`
   (unchanged). Nothing falls back to passwords only.
2. Preferred: restore the paired ring from the newest update evidence whose key IDs match the
   database (`aegisctl identity keyring-check` lists the candidates; read only).
3. Confirmed loss: `aegisctl identity keyring-reset` (host terminal, typed installation confirmation)
   stops writers (`quiesce`), runs the existing `python -m identity.keyring_reset_cmd` as a one-off
   container of the selected release with the rw mount above, then starts the app. The reset itself
   is unchanged (ADR-034 D9: every account re-enrols TOTP and recovery codes, all sessions removed,
   one `keyring-reset-completed` event; retired ring kept).
4. Retired and superseded rings are never deleted by `aegisctl`; removal is an explicit operator step
   after a backup review (documented, not automated).

## Host recovery wrapper

`aegisctl identity recover <username>`: refuses without a terminal on stdin and stdout, refuses
when the app is not running, then runs `docker compose exec -it app python -m identity.recover
<username>` for the installation's project. The new password, TOTP secret and recovery codes are
entered and shown only on that terminal (the command's existing behaviour, F-052); `aegisctl` adds
no argument, environment variable or log line containing them. Suite evidence today: section 88 W9
with the test adapter `deploy/tests/identity-host-recovery.py` against the raw command.

## Decisions requested

1. Location, ownership and mount as in the custody table.
2. Ring pairing in the update record (`state.keyring`) and restore of the paired ring by `recover`.
3. The three `aegisctl identity` commands (`init`, `keyring-check`, `keyring-reset`) and `recover`.
4. Retired and superseded rings kept until an explicit operator removal.
