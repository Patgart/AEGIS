<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-091 network provenance: design proposal (COORD-20261224-PO-011 item 1)

Status: proposed by DEV (DEV-092). **Decided by the PO in DEC-071 (COORD-20261224-PO-012): option
C with amendments** (a single plan from installation configuration and the bundle's allocator
instead of the rendered Compose file, durable per-creation intents, format 2 records, no deletion
of legacy networks, state bound to the installation). Implemented in DEV-093:
[po013](../po013/README.md). This document is kept as the proposal that was reviewed.

## 1. Problem

PO-010 (F-091 High stays open): `record_created_networks` runs in a `finally` block, so it
records a matching network that appeared during a Compose command even when the command failed,
and the creation-time test has only a lower bound. A competitor that creates an empty
`<project>_edge` with this project's Compose labels while `aegisctl` runs gets its ID recorded;
a later transition then removes it by that recorded ID. PO-011 item 1: prove
installation-specific origin before recording, reusing, excluding or removing; timing, command
success and shared Compose labels are not proof; fail closed on ambiguous provenance, including
failed and interrupted commands; cover all three networks and legitimate legacy transitions;
handle the ambiguous records DEV-091 may already have written without silent adoption or
destructive cleanup.

## 2. What Compose does with networks it manages

[`compose-network-prototype.sh`](compose-network-prototype.sh), disposable busybox projects,
Docker 29.9.3, with Compose 5.7.1 and 2.38.2 (the hosted runners' version); logs
[5.7.1](logs/compose-5.7.1.txt), [2.38.2](logs/compose-2.38.2.txt). Same result on both:

1. When the network section of the Compose file changes (for example a label is added), `up`
   removes and recreates the network (its configuration hash differs), with a running container
   on it.
2. An existing **empty network of someone else** that carries this project's Compose labels and
   another configuration hash is **removed and replaced by Compose itself** during `up`.
3. A network declared `external: true` is never created, recreated or removed by Compose: `up`
   fails if it is missing (nothing created), runs on it with fixed addresses when it exists, and
   `down` leaves it.
4. `docker network create` of a name that exists fails (`network with name … already exists`);
   there is never a second network of that name.

Consequence: as long as Compose manages the networks, no check by `aegisctl` before the Compose
command can stop Compose from removing a foreign network that appears in between (2), and
nothing Compose returns identifies who created a network it found. Any proof of origin has to
come from a creation that `aegisctl` performs itself.

## 3. Options

| | Option | Proof of origin | Remaining gap |
|---|---|---|---|
| A | Keep Compose-managed networks; record only after a successful command where the network was absent before | none (PO-010: success and labels are not proof) | a competitor in the window is recorded; Compose may remove a foreign network (2) |
| B | Keep Compose-managed networks; add an installation token label to the bundle's network definitions | the token label (only this installation knows the token) | Compose still removes a foreign labelled network in the window (2); the first `up` after the change recreates all three networks (1) |
| **C** | **`aegisctl` creates and removes the networks; the bundle declares them `external`** | **the network ID returned by `aegisctl`'s own `docker network create`, plus the token label for recovery from an interrupted creation** | **trusts the Docker daemon (as every option does)** |
| C' | Like C but networks stay Compose-managed and `aegisctl` pre-creates them with Compose's labels and configuration hash | as C | depends on Compose's internal hash format, which differs between versions |

## 4. Proposed design (option C)

- **Bundle:** `backend`, `edge` and `ingress` in `compose.yaml` and `compose.ipv6.yaml` become
  `external: true` with explicit names `${AEGIS_PROJECT}_backend`, `_edge`, `_ingress` (the names
  existing installations already use). Services, addresses and the edge plan are unchanged.
- **Token:** at `init`, or the first command of the new `aegisctl` on an existing installation,
  32 random bytes in `AEGIS_HOME/state/installation-token` (root, 0600). Every network
  `aegisctl` creates carries `org.aegis.installation=<token>` and `org.aegis.network=<key>`.
- **Creation:** before any Compose command that starts containers (install, start, one-off
  commands, migrations, gates, rollback), for each missing network `aegisctl` runs
  `docker network create` with the settings read from the effective Compose model (internal,
  IPv6, IPAM of the plan) and the labels above. The ID the daemon returns is recorded
  (`state/networks.json` format 2: name, key, ID, `created`, time), written atomically before
  any container is attached. A name conflict fails the creation: refused (exit 5), nothing
  recorded, nothing removed.
- **Interrupted creation:** a network that exists without a record but carries this
  installation's token and key, with no container outside the installation, is the result of
  an interrupted creation by this installation: recorded (`token`), logged.
- **Use, collision exemption and removal** require a format 2 record whose ID equals the live
  network (as in DEV-091); on `edge` no container outside the installation. Removal only by
  recorded ID after re-inspection; `aegisctl` never asks Compose to remove a network.
- **Legacy networks** (created by Compose before this change, by DEV-089 or DEV-091 installers):
  attributed only by the existing legacy evidence (Compose labels and at least one of this
  installation's containers using it; on `edge` no other container); recorded as
  `legacy-attributed`. `backend` and `ingress` stay in place (an external reference by name uses
  them unchanged); `edge` is replaced by an `aegisctl`-created network at the planned transition
  as today. Without legacy evidence: refused.
- **DEV-091 records (format 1):** treated as unproven, never as provenance. On the first command
  each is re-evaluated by the legacy evidence: confirmed entries are rewritten as
  `legacy-attributed`; any other entry refuses (exit 5) with the network named, and neither the
  record nor the network is changed. The operator guide gives the manual steps.
- **Compose behaviour 1** does not apply (no Compose-managed network remains); **2** cannot
  happen (Compose never removes external networks).

## 5. Verification plan (PO-011 item 2)

- Recorded-response probe (before: DEV-091 installer, after: corrected): the PO-010
  counterexample (competitor's labelled empty `aegis_edge` appearing during a simulated `up`
  that fails, at creation times −3 s, −1 s and now): no record, no removal; competing creation
  during success, failure and retry; interrupted creation (network with token, no record)
  recovered; format 1 records confirmed or refused; foreign/unlabelled/changed ID as before.
- Disposable Docker (suite section 87, IPv4; 85 dual stack): competitor network created between
  the preflight and the creation (name conflict: refused, competitor untouched); same-name
  installations; changed IDs; stopped neighbours; interrupted creation (fault point after
  `network create`, before the record) recovered by the next command; legacy transition from
  the pre-integration bundle and from a DEV-091 installation; valid update and rollback;
  F-092 cases retained.

## 6. Impact

- Bundle files `compose.yaml`, `compose.ipv6.yaml` (network section only); the pre-integration
  fixture bundle stays as it is (legacy path). No product API, schema, dependency or image change.
- New installer state file `state/installation-token`; `state/networks.json` format 2.
- `docker compose down` no longer removes the networks; `aegisctl` has no network removal
  except the planned edge replacement, so leftover networks after uninstalling are removed by
  the operator (documented).
- Limitation: the token is visible to anyone who can read Docker labels; it distinguishes
  installations and accidental collisions, not a hostile Docker administrator (who can forge
  any evidence).

## 7. Decision requested

Approve option C (recommended), choose B or C', or direct otherwise. DEV implements nothing of
item 1 until the PO decides.
