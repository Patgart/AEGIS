<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Safe edge replacement and operator reconciliation (DEC-072, COORD-20261225-PO-002)

Submitted for PO review in DEV-094; not accepted. F-091 (High) and F-094 (Medium) stay open
until the PO decides. F-093 was closed in DEC-072; its regressions are kept unchanged
(`deploy/tests/f064-readiness-test.py`, CI step and suite section 37).

## 1. F-091: a fixed, verified set of containers (items 1 and 2)

PO-001 showed that `settle_edge_network` (DEV-093) verified the edge network's users in one
container snapshot (`owned_network`) and then selected the containers to stop and remove from a
second snapshot that it never checked. A container of another owner that joined in between was
stopped and removed.

`deploy/bundle/aegisctl` `settle_edge_network` now:

1. refuses unless the record says `aegisctl` created the network (`created`/`recovered`) with this
   ID (unchanged, DEC-071);
2. takes **one** snapshot of all containers, runs the ownership check on it and derives the
   approved set from that same snapshot: the containers that reference the network. Any member
   not verified as this installation's (Compose project, working directory `AEGIS_HOME`, first
   Compose file a bundle under `AEGIS_HOME/releases`), or an endpoint of the network that is not
   in the snapshot, refuses before anything changes. The set never grows afterwards;
3. inspects the network (by ID) and all containers again **before stopping**, **before removing
   the containers** and **before removing the network**. The members must equal the approved set
   (before the network removal: no members at all), each still this installation's, and the
   network must have the same ID and name. Otherwise it refuses at that step, names what joined,
   left or changed and what it already did, and keeps the record;
4. stops and removes only IDs from the approved set; nothing else is stopped, removed or
   disconnected (no `--force`, no `network disconnect`);
5. if Docker refuses the network removal (a running container joined after the last check), it
   reports the daemon's message and keeps the record; the next `start` or `resolve` retries once
   the container's owner removed it;
6. Docker removes a network that only stopped containers reference and offers no conditional
   removal. A stopped container that joins between the last check and the removal is found right
   after the removal, reported (refusal) and left alone.

During an update the replacement runs after the cutover, so a refusal leaves the journal at
`finalizing` and `resolve` retries (DEC-070 option A, unchanged).

Fault points for the suite (`AEGIS_TEST_FAULT=stop:<point>` pauses the process; they can only end
or pause it, never skip a check): `edge-replace-checked`, `edge-replace-before-stop`,
`edge-replace-stopped`, `edge-replace-before-rm`, `edge-replace-removed`,
`edge-replace-before-network-rm`.

### Probe (Docker double)

`deploy/tests/network-ownership-probe.py` gains one-shot hooks before or after a `stop`, `rm` or
`network rm`, and three cases:

- **PN-18** late container of another owner, running and stopped, at six moments: right after the
  ownership check returned (the PO-001 timing, by wrapping `owned_network`), before the stop,
  after the stop, before the container removal, after it, and before the network removal. Each
  must refuse with no state-changing command naming the newcomer and the newcomer's record (ID,
  state, labels, networks) identical; at the last moment a running newcomer makes Docker refuse
  the removal (record kept) and a stopped one is reported after the removal.
- **PN-19** changed IDs: the network replaced under its name before the stop; a new container of
  this installation (another ID) joining before the removal; a verified container removed by
  someone else between stop and removal. All refuse; no stop or removal names anything outside
  the verified set.
- **PN-20** valid transitions: no other container; a stopped one-off container of this
  installation on the old network (verified and removed with the services); a refusal caused by a
  late running container, its removal by the owner, then a successful retry.

| Installer | Result | Log |
|---|---|---|
| this revision | 25/25 PASS | [probe-after.txt](logs/probe-after.txt) |
| DEV-093 (`ea29a9a`) | 22/25: PN-18, PN-19, PN-20 fail. At the PO-001 timing the running newcomer is stopped and removed (2 commands name it), a stopped one removed; a later newcomer makes the old code fail with an unhandled error or remove the network under it | [probe-before-ea29a9a.txt](logs/probe-before-ea29a9a.txt) |
| DEV-092 (`807a920`) | 3/25 | [probe-before-807a920.txt](logs/probe-before-807a920.txt) |

CI runs this revision and compares both before logs.

### Real engine: suite section 87, case Q

An installation made by this `aegisctl` with the pre-integration bundle (`f2pre`, Docker's edge
layout, edge network origin `created`) is updated to `fedge`; the replacement runs at
`finalizing`. `aegisctl` is paused at a fault point (`SIGSTOP`), a container of another owner
joins the old edge network, and `aegisctl` continues. A PATH shim records every docker call that
`aegisctl` makes.

| Step | Moment | Newcomer | Expected and asserted |
|---|---|---|---|
| Q1 | `edge-replace-checked` (PO-001 timing) | running, data in its tmpfs | `update` exit 5 "changed before stopping … nothing was stopped or removed"; newcomer same ID, status, start time, network ID and data; no stop, rm, kill or network call names it; journal `finalizing`, record kept |
| Q2 | retry with the newcomer present | running | `resolve` exit 5 (foreign container on edge); newcomer unchanged |
| Q3 | `edge-replace-stopped` (between stop and removal) | created, never started, data copied in | exit 5 "changed before removing containers … stopped, none removed"; newcomer unchanged; only this installation's container was stopped |
| Q4 | `edge-replace-before-network-rm` | running | exit 5 "Docker refused to remove edge network …"; newcomer unchanged; network and record kept; journal `finalizing` |
| Q5 | after the owner removed the newcomer | — | `resolve` completes: old network removed, new one created and recorded, journal closed, `proxy-check` clean, `/readyz` 200, protected `/api/v1/session` 404 |

Between the steps the test (the newcomer's owner) removes its container. Cases A–P (F-091/F-092,
DEC-070 case N, legacy takeover, update, rollback) run unchanged; two expectations follow the new
log text ("removed with N verified container(s)").

Local runs (Docker 29.9.3, IPv4, amd64, fixture releases from `aegis-app-test:b07d2cda8107`,
harness [local-section87.sh](harness/local-section87.sh)): section 87 cases A–Q, 333 steps,
333 ok, 0 mismatches on Compose 5.7.1
([summary](logs/local-section87-compose-5.7.1-summary.txt),
[case Q](logs/local-section87-compose-5.7.1-case-Q.log)) and on Compose 2.38.2
([summary](logs/local-section87-compose-2.38.2-summary.txt),
[case Q](logs/local-section87-compose-2.38.2-case-Q.log)). A first 5.7.1 run had case Q passing
and two mismatches in cases C and P, whose expectations still had the old log text; corrected
before the recorded runs. Hosted runs at `4fcea0d` (amd64 and
arm64, IPv4 and dual stack, Compose 2.38.2, both OpenSSL controls): 1236 ok / 4 known gates / 16
info on all six jobs, section 87 +36 (case Q), all other sections unchanged
([dev-094.md](../../../deploy-accounting/dev-094.md)).

## 2. F-094: operator reconciliation (item 3)

The DEV-093 reference told the operator to "remove it yourself if appropriate" for someone
else's network and grouped an impostor that replaced a recorded network with a verified legacy
network ("verify the network, remove it by ID"); the legacy refusal message in `aegisctl` said the
same. Corrected:

- [deployment.md](../../../../installation/deployment.md), "Reconciliation after a network
  refusal": a table from the refusal text to the case (foreign container, replaced, unknown,
  verified legacy, installer-created, copied state) and the action. No name, label, record or
  familiar-looking inspection authorises a deletion; foreign, replaced and unknown resources are
  left to their owner (stop, involve the host's administrators, or choose another project or
  subnet). Only a verified legacy network is removed by the installation's operator, after
  checking the record (exact ID, origin `legacy-attributed`), Compose's labels and every
  container that uses it (`docker ps -a --filter network=<id>`, which lists stopped and created
  containers too, checked on Docker 29.9.3); if any check fails it is unknown. Cleanup at
  uninstall checks the live ID and that no container uses the network.
- "Edge replacement" bullet rewritten for the fixed set and the three checks.
- [updates-and-recovery.md](../../../../administration/updates-and-recovery.md): §1 networks note
  and §5 finalizing bullet (the owner removes a foreign container; a refused replacement says what
  it already did; `resolve` continues).
- `aegisctl`: the legacy refusal at an edge replacement no longer tells the operator to remove the
  network; all network refusals point to "network reconciliation".
- Suite case P (verified legacy edge, removed by its operator after `stop --all`) is the
  legitimate legacy procedure; O2 removes a verified legacy edge the same way; every other
  removal in cases O and Q is done by the test as the owner of the network or container it
  created itself.

ADR-034 D7 implementation status updated.

## 3. Operator impact and limits

- No new command, state file, format, dependency or service. An edge replacement can now refuse
  in the middle (after stopping or removing this installation's own containers): the service is
  down until the foreign container's owner acts and the command is repeated, as for any DEC-070
  finalizing failure.
- Residual: a stopped container that joins in the moment between the last check and the network
  removal is not protected by Docker; it is reported and left alone, but its reference to the
  removed network must be repaired by its owner. Host administrators and the Docker daemon stay
  trusted (DEC-071).
- Case Q runs on IPv4 only (dual stack: section 85 and the probe); Compose 5.7.1 only locally on
  amd64.
