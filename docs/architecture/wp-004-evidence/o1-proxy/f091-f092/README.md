<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-004 F-091 and F-092: edge network ownership and attachment (DEV-091, COORD-20261224-PO-009)

Corrections to the O1 proxy integration (DEV-089, [README](../README.md)) after the PO review
DEC-069 ([COORD-20261224-PO-008](../../../../../project/AGENT_COORDINATION.md#coord-20261224-po-008--edge-and-job-review)).
DEV-093 note: `deploy/tests/edge-ownership-probe.py` named below was replaced by
`network-ownership-probe.py` ([po013](../po013/README.md)); retrieve it at 807a920 to rerun this
evidence. Installer (`deploy/bundle/aegisctl`), suite and fixtures only: no protected route, application
trust activation, schema, dependency, contract change, K1 reset, production access or release.
Submitted for PO review; not accepted.

## 1. Findings and corrections

| Finding | DEV-089 behaviour | Correction |
|---|---|---|
| **F-091 High** | `taken_networks` exempted `<project>_edge` by name; `settle_edge_network` removed a mismatched, empty network of that name and the project's stopped containers (by project label) without proving ownership. | Ownership is positive evidence only (`Install.owned_network`): (a) the network's immutable ID recorded in `AEGIS_HOME/state/networks.json` when one of this installation's Compose commands created it (`record_created_networks`: absent or another ID before, Compose's labels for this project and network, created during the command); or (b) for a network from before the record, Compose's project and network labels **and** at least one of this installation's containers using it (Compose working directory = `AEGIS_HOME`, first Compose file a release bundle under `AEGIS_HOME/releases`; an operator overlay may follow it, see section 3.1). On `edge`, any other container (running or stopped) refuses; a recorded name with another ID refuses. Applied before every network-creating Compose command (`up`, `run`, `create`: install, start, one-off commands, migrations, rollback), in the install, update and start preflights (before the journal), in the collision check (the own network is excepted by ID only) and before removal. Removal re-inspects the network, compares the ID, and removes the stopped containers (all verified as this installation's) and the network by their IDs. Stopped containers of this installation that reference a removed edge network are removed by ID so `start` recovers. |
| **F-092 Medium** | The effective check accepted a Compose model without `services.app.networks.edge`; the live check looked at IPAM and the proxy only. | `edge_config_problems` requires both `app` and `proxy` on `edge`; `edge_running_problems` requires the network to be this installation's and exactly one running proxy and app, each a member of that network ID (`NetworkSettings.Networks[<name>].NetworkID`). `proxy-check` reports drift (exit 1), `start` fails on it and Compose's `up` reattaches a disconnected container. |

`backend`, `edge` and `ingress` are all checked before Compose reuses them. On `backend` and
`ingress` another container does not refuse (the updater's foreign-writer handling stays as it
was); the network's own evidence (record, labels, this installation's containers) decides.

## 2. Before and after: recorded Docker responses

`deploy/tests/edge-ownership-probe.py` loads an `aegisctl` from a path, replaces its `run` with a
Docker double (networks and containers in memory, every command recorded, nothing reaches an
engine) and runs 13 cases: EO-1 the PO's reproduction (unlabelled `aegis_edge`,
`10.174.91.0/24`, gateway `.1`, no range, no endpoints); EO-2 same name and labels, another
installation's stopped containers; EO-3/3b this installation's legacy network (attributed,
removed with its own stopped containers by ID, a stopped neighbour on another network
untouched); EO-4 a foreign running container; EO-5 recorded ID differs; EO-6 own recorded
network equal to the plan (kept); EA-1/2 effective app without edge (IPv4, dual stack); EL
live app on the wrong network ID, detached, valid; EO-7 an own container recreated with an
operator overlay after the bundle (own) and one whose first file is the overlay (refused).

| Installer | Result | Log |
|---|---|---|
| DEV-089 (`git show 8b3555a:deploy/bundle/aegisctl`) | 3/13: EO-1 collision list empty and `docker network rm aegis_edge` recorded; EO-2 the other installation's containers and network removed; EA-1/2 and EL accept the missing attachment; EO-7 accepts the overlay-first container | [probe-before.txt](logs/probe-before.txt) |
| this revision | 13/13 | [probe-after.txt](logs/probe-after.txt) |

CI runs both: the probe must pass on this checkout, and fail on the DEV-089 installer with output
identical to the recorded before log.

## 3. Real Docker cases (deployment suite)

Section 87 (IPv4, amd64 and arm64 on hosted runners) adds, with real containers and networks:

| Case | What is asserted |
|---|---|
| D legacy transition | the ownership record is deleted (as after an earlier `aegisctl`); `update fedge` attributes backend, edge and ingress by this installation's containers, the pre-integration edge network is replaced and the new one recorded; then the existing D checks (planned network, Caddy `.2`, app range, app pair, no app port, whoami, protected 404) |
| I absent app edge | fixture `fnoappedge` (app on `backend` only): update refused at the preflight, no journal, `fedge` still serving |
| I wrong live network | app disconnected from `edge`: `proxy-check` exit 1 naming the network ID; `start` restores; app and proxy on the same network ID |
| J running neighbour | a foreign container on `edge`: `proxy-check` and `update` refuse (exit 5), no journal, the intruder untouched |
| K changed ID | the recorded edge network replaced by one with the same name, labels and IPAM: `start` refuses, impostor and containers untouched; after the operator removes the impostor, `start` removes only this installation's stale stopped containers and serves |
| L same name across installations | a third installation with the same project name: `install` refuses on the first existing network, the first installation's networks and containers unchanged, nothing installed |
| M foreign, unlabelled, labelled without record, wrong labels | the PO's reproduction on a real engine (unlabelled network on the planned subnet with a stopped neighbour), a correctly labelled network with no record and no container of the installation, and a network labelled as `backend`: `install` refuses, network and neighbour untouched, no container, no journal |

Section 85 (dual stack): the three networks recorded by ID, `fnoappedge` refused before the
journal, a disconnected app reported by `proxy-check` and restored by `start` on the same ID.
Sections 25–38, 70, 86, 90 and 95 are unchanged and run as before; the hosted results are
reconciled in [dev-091.md](../../../deploy-accounting/dev-091.md).

### 3.1 Hosted run at b3754be: section 37 regression and correction

The first hosted run of this change (b3754be) failed section 37 on all three amd64 jobs with 4
new mismatches: section 37 recreates the app with a test overlay (`-f scratch/api-preview.yaml`
after the release bundle), so the app's `config_files` label also named a file outside
`AEGIS_HOME/releases`, the rule "every config file under releases" judged the installation's own
app foreign, and `ca start` refused on `edge` (exit 5; the two following relay-mode checks then
passed where they expected a refusal). Nothing was removed. The rule now requires the **first**
Compose file to be a release bundle of this installation (Compose keeps the order given, checked
with Docker Compose 5.7.1: `a.yaml,b.yaml`); later files are overlays of the same project in the
same home. Case EO-7 pins both sides. Accounting: [dev-091.md](../../../deploy-accounting/dev-091.md).

Local runs of section 87 (helpers and section text taken verbatim from the suite, fixture
releases from `build-fixture-releases.sh aegis-app-test:b07d2cda8107 … --development`, Docker 29,
IPv4 only): 147 ok, 0 mismatches with Compose 2.38.2 (the hosted runners' version) and with
5.7.1 ([2.38.2 summary](logs/local-section87-compose-2.38.2-summary.txt),
[2.38.2 section log](logs/local-section87-compose-2.38.2.log),
[5.7.1 summary](logs/local-section87-compose-5.7.1-summary.txt)).

## 4. Commands

```sh
python3 -I -B deploy/tests/edge-ownership-probe.py
git show 8b3555a:deploy/bundle/aegisctl > /tmp/aegisctl-dev089
python3 -I -B deploy/tests/edge-ownership-probe.py --aegisctl /tmp/aegisctl-dev089   # FAIL expected
AEGIS_TEST_DISPOSABLE=1 AEGIS_TEST_FRONTEND_DIST=frontend/dist deploy/tests/run-deployment-tests.sh <work> <logs>
```

## 5. Operator impact and recovery

- First command after the update of `aegisctl`: networks without a record are attributed by
  this installation's containers and recorded (logged). An installation whose containers were
  all removed by hand while its networks remained has no evidence left: `aegisctl` refuses until
  the operator removes the leftover networks (they hold no data). This is the intended refusal on
  ambiguity.
- Refusals are exit 5 before any change; the operator guide (`docs/installation/deployment.md`,
  section 2, network ownership) describes the recovery: inspect, remove a foreign or impostor
  network yourself or choose another project or subnet, then `aegisctl start`.
- No new setting, dependency or file format other than `state/networks.json` (name, key, ID,
  how and when it was recorded).

## 6. Residual limits

- Attribution trusts Docker's own labels and endpoint data and the host's Docker API: anyone
  with access to the Docker socket can forge labels or create containers that look like this
  installation's. The record makes a later replacement visible; it cannot stop a host
  administrator.
- `record_created_networks` accepts a network created during the command (2 s clock slack) with
  the right labels; a foreign creator racing the command on the same host under the same name is
  not excluded.
- A live edge failure after an update's cutover leaves the journal at `finalizing`; `resolve`
  repeats the start. It does not restore the previous release by itself (that remains the
  migration gate's job). The edge-specific refusals (ownership, attachment, plan, Caddy) all
  happen before the journal.
- Volumes are still reused by name (deployment guide section 7).
- Dual stack is exercised on hosted runners only; Windows and rootless Docker are not tested.
