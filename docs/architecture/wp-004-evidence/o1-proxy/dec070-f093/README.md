<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# DEC-070 option A on real updates and the F-093 readiness evidence (COORD-20261224-PO-011 items 3 and 4)

Submitted for PO review in DEV-092; not accepted.

## 1. DEC-070 option A: resolve forward after the cutover (item 3)

Suite section 87, case N (`deploy/tests/run-deployment-tests.sh`), a disposable installation
`<project>edgez` (integrated proxy, planned edge `10.174.104.0/24`), releases `f1`, `fedge`,
`fnoappedge`:

| Step | What is asserted |
|---|---|
| N1 preflight refusal | `update fnoappedge` exits 5 (app not on `edge`); no journal; release, database, markers, migrations, items and evidence identical; `f1` still answers `/readyz` and `/items` |
| N2 interruption after selection | `update fedge` (applies `fx_upgrade` 0001) killed at `finalize-after-select` (exit 137): journal `finalizing` with outcome `completed`, marker closed `completed`, `fedge` and its database selected, services not started; `fx_core` 1 and `fx_upgrade` 1 migration rows |
| N3 live edge failure | a container outside the installation joins the edge network; `resolve` exits 5 naming the network, its ID and the container; `status` shows the open `finalizing` journal; state identical to N2; `/readyz` does not answer |
| N4 retry while broken | `resolve` again exits 5; `start` exits 5 (update open at `finalizing`); state identical; the foreign container untouched |
| N5 repair and resolve | after the operator removes the container, `resolve` exits 0 ("finalized: completed; release fedge on database …"), the journal is closed and archived; release, database, marker, migration rows (count and digest of every row with its applied time), items, databases on the server and evidence files identical to N2 (no second migration, restore or selection); `proxy-check` without live problems; `/readyz`, `/items` 200; protected `/api/v1/session` 404 |

Local run (Docker 29.9.3, Compose 5.7.1, IPv4, fixture releases from the image
`aegis-app-test:b07d2cda8107`): section 87 185 ok, 0 mismatches
([summary](logs/local-section87-compose-5.7.1-summary.txt),
[case N section log](logs/local-section87-case-N.log), harness
[local-section87.sh](harness/local-section87.sh)). Hosted runs: [dev-092.md](../../../deploy-accounting/dev-092.md).

## 2. F-093: readiness recovery evidence (item 4, test only)

Job 159640625898 failed `f064_ready` with one worker down and no recovery: the suite stopped
polling at the first 200, which another worker had answered, and its fixed 4 s pause sent no
requests. Each worker keeps its own readiness state and logs `readiness.changed` once per
change (DEC-033); the events carry no worker identity and no production logging change is
made. Every worker that logged `not-ready` logs exactly one `not-ready -> ready` on its next
ready answer, so recovery evidence is complete when recoveries reach outages.

- `deploy/tests/f064-readiness.py wait` sends bounded `/readyz` requests (60, paced 1 s) and
  reads the app log after each until that holds, or fails printing the events seen; then the
  unchanged F-064 limits (1–4 outages, all `database-unavailable`, 1–2 recoveries, at most 8
  events) plus recoveries ≥ outages. The fixed pause is gone.
- `deploy/tests/f064-readiness-test.py`: a model of workers with worker-local state and a
  request schedule. R1 both workers recover in turn; R2 the PO's case, the affected worker
  answers only after three requests to the other: passes after 4; R3 missing recovery fails
  after the bound; R4 no outage fails; R5 the failed job's log fails; R6 wrong reason class
  fails; R7 three recoveries fail the limit. This revision 7/7
  ([after](logs/f093-after.txt)); the earlier procedure (`--legacy`) 2/7
  ([before](logs/f093-before.txt)). CI runs both and compares the before log.
- Repeated real outages: 20 rounds against a two-worker app (fixture image with this
  checkout's `aegis` package mounted, because the local fixture image predates the JSON events;
  without it the wait failed closed with no events, as it should): 20/20 PASS; in all 20 rounds
  the first 200 after the database returned came with only one of the two recoveries logged,
  the second followed on the next request
  ([log](logs/local-readiness-repeat-20.log), harness
  [local-readiness-repeat.sh](harness/local-readiness-repeat.sh)).

## 3. Limits

- Case N runs on IPv4 in section 87; the dual-stack section 85 does not repeat it.
- The readiness wait relies on each worker logging its own recovery; with more workers than
  requests in the bound it fails (diagnostic), never passes.
