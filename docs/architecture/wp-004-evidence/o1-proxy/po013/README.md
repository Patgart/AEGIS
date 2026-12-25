<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Installation-owned networks (DEC-071) and the F-093 correction (COORD-20261224-PO-013)

Submitted for PO review in DEV-093; reviewed in COORD-20261225-PO-001 (DEC-072): F-093 closed, F-091 open (edge replacement, corrected in [dec072](../dec072/README.md)), F-094 new.

## 1. F-093 first: readiness evidence only from successful reads (item 1, test only)

`deploy/tests/f064-readiness.py wait` counts an attempt only when `curl` exits 0 with HTTP 200
**and** `docker logs` exits 0 **and** the read holds the recovery events (recoveries ≥ outages).
Every call has its own timeout (`--call-timeout`, default 10 s; `curl` also gets `--max-time`)
and the whole wait an overall deadline (`--deadline`, default 120 s) besides the attempt bound.
A 503, a transport failure, a timed-out call or a failed log read is reported and never counts as
evidence. No production logging change.

`deploy/tests/f064-readiness-test.py` drives `main()` of the helper against a fake world
(subprocess, clock, sleep): C1 503, C2 transport failure, C3 a failed log read with partial
output, C4 curl timeout, C5 log-read timeout, C6 delayed recovery followed by a valid success,
C7 persistent failure until the bound, C8 missing recovery events, C9 the overall deadline,
C10 an earlier recovery seen through a later failed read, plus R1–R3 and R5–R7 of DEV-092.
This revision 16/16 ([after](f093/logs/f093-after.txt)); the DEV-092 helper (807a920) 9/16
([before](f093/logs/f093-before-807a920.txt)). CI runs both and compares the before log.
Section 37 repeated on real Docker: 20/20 PASS
([log](f093/logs/local-readiness-repeat-20.log), harness
[local-readiness-repeat.sh](f093/harness/local-readiness-repeat.sh)). Commit 75433f7.

## 2. Amended option C as implemented (item 2)

Reference for operators: [deployment.md, "Installation-owned networks"](../../../../installation/deployment.md).
Short form:

- **Projection.** Every Compose command of `aegisctl` adds a generated last file
  `state/compose-networks.yaml` that declares `backend`, `edge` and `ingress` as
  `external: true, name: <project>_<key>` (`!override`). Signed bundles are not changed: an old
  bundle with Compose-managed networks (rollback, `release-add` of an older release, overlays,
  one-off `manage` commands) runs against the same installation networks. Compose never creates,
  recreates or removes them; a missing network makes `up`/`run` fail without creating one. The
  current bundle declares the networks external itself.
- **Plan.** `network_plan` is computed from the installation configuration and the bundle's
  edge allocator (`aegis_edge.py`), not from the rendered Compose file: `backend` and `edge`
  internal, `ingress` not; IPv6 only when enabled, with the configured subnets; `edge` with the
  exact IPAM of the allocator (any single IPv4 subnet for a pre-integration bundle).
  `topology_problems` compares driver, scope, config-only, internal, IPv4/IPv6 and IPAM.
- **Creation.** A per-creation intent (`secrets.token_hex(16)`) is stored durably in
  `state/networks.json` (format 2, `pending`) **before** `docker network create`; the network
  carries `org.aegis.installation`, `org.aegis.network` and `org.aegis.intent`; the returned ID is
  recorded with origin `created`. If creation fails, a network of that name is recorded only if it
  is the unique one and carries our pending intent; otherwise the intent is dropped and the
  command refused.
- **Interrupted creation.** At the next command a pending intent is confirmed only if the unique
  network of the name carries it, the installation and role labels and planned topology match and
  no container uses it (origin `recovered`); if the name is absent or the network lacks the
  intent, the intent is dropped. Anything else refuses.
- **Use.** A network is used only if its name is unique and its ID is the recorded one (origin
  `created`/`recovered`: all three labels; `legacy-attributed`: Compose's labels). Without a
  record, a network carrying AEGIS labels is refused (labels are public and copyable);
  otherwise legacy evidence is required (Compose labels plus containers of this installation),
  and it is recorded as `legacy-attributed`, used but never removed by `aegisctl`. A format 1
  record is not provenance: it is re-evaluated as legacy, and a format 1 entry naming another ID
  refuses. Any foreign container on `edge` refuses. After every `up`/`run`/`create` the live IDs,
  uniqueness, topology and the app/proxy attachments are verified again.
- **Replacement.** Only the edge network, only on an edge transition (`start`, one-off app
  commands, update), and only if its origin is `created` or `recovered`: own users stopped and
  removed by ID, the network removed by ID, a new one created. A legacy edge network that
  differs from the plan refuses with the reconciliation steps (case P). Backend and ingress are
  never replaced.
- **State binding.** `state/installation.json` ({id, home, project}) is created at `init` or
  lazily with `os.link` (never replaced). A home or project mismatch refuses ("copied, moved or
  restored"); a format 2 record naming another installation identity refuses.
- **Cleanup.** `down` does not remove the networks (they are external); the operator removes the
  recorded networks by ID after removing the installation (documented; suite helper `net_rm`).

No schema change, no new service, no dependency, no protected exposure, no K1 reset. The F-092
checks (app and proxy on `edge` in the effective configuration and live) are unchanged and run
on top. No departure from DEC-071 needed escalation; see section 5 for the limits.

## 3. Evidence (item 3)

### Probe against a Docker double

`deploy/tests/network-ownership-probe.py` (replaces `edge-ownership-probe.py`): a Docker double
with network creation, duplicate names, hooks before creation and during a Compose command, and a
fake Compose that honours external versus managed networks. Cases PN-1..PN-17, EA-1/2, EL-*:
this revision 22/22 ([after](f091/logs/probe-after.txt)); the DEV-092 installer (807a920) 3/22
([before](f091/logs/probe-before-807a920.txt)), PN-1..3 being the PO-010 reproduction (a
competing labelled network during a Compose command, on failure, success and retry, at −3 s,
−1 s and +0 s). CI runs both and compares the before log. Each case asserts that no foreign
network is recorded, attached, exempted or removed.

| PO-013 item 3 | Probe | Real engine (section 87) |
|---|---|---|
| PO-010 before/after | PN-1..3 (before 807a920 fails) | — |
| competing creation: success, failure, retry | PN-1..4 | O2 |
| duplicate names | PN-5 | O7 (engine refuses a second name) |
| copied labels | PN-6 | L, O5, O6 |
| replacement under the name | PN-7, PN-17 | K, O5 |
| interrupted creation before the record | PN-8 | O3, O4 |
| stale format 1 state | PN-9 | O1 |
| missing state | PN-10, PN-14 | O6, O8 |
| stopped neighbours | PN-11 | M (stopped neighbour, PO-010 reproduction), J (running foreign container) |
| valid legacy transitions | PN-12 | O1, P |
| failed isolation checks | PN-13 | P |
| F-092 | EA-1/2, EL-* | section 87 F-092 cases (unchanged) |
| DEC-070 case N | — | N (unchanged) |
| old bundle, rollback, overlays, one-off | PN-15 | O1 (ffail rolls back to f2 with the managed bundle), C (one-off replaces the edge) |

### Real engine (suite section 87: cases A–N rerun on the new installer, new cases O and P)

- **O** (`<project>edgeo`): an installation made by the DEV-092 `aegisctl` (fetched from
  807a920) with the managed bundle of that time (fixture `fmanaged`, f2's image) is taken over:
  O1 format 1 record left untouched by a read-only check; failed update `ffail` rolls back to f2
  (`PREVIOUS_EXACT`) whose managed bundle now runs under the projection with the same three
  network IDs; update to `fedge` on the legacy networks, none created or removed. O2 competitor
  between intent and creation. O3/O4 kill at `network-create-after`, recovered or dropped.
  O5 copied labels and intent. O6 missing records. O7 duplicate name. O8 copied home. Then
  proxy-check, `/readyz`, `/items`, protected `/api/v1/session` 404, cleanup by ID.
- **P** (`<project>edgep`): DEV-092 `aegisctl` with the pre-integration bundle (`f2pre`):
  update to `fedge` refused before any change (legacy edge differs from the plan, not removed);
  after the documented reconciliation `aegisctl` creates and later replaces its own edge;
  proxy-check, `/readyz`, protected 404.

Local runs (Docker 29.9.3, IPv4, amd64, fixture releases from `aegis-app-test:b07d2cda8107`,
harness [local-section87.sh](f091/harness/local-section87.sh)): section 87 with cases A–P,
297 steps, 297 ok, 0 mismatches on Compose 2.38.2
([summary](f091/logs/local-section87-compose-2.38.2-summary.txt),
[cases O and P](f091/logs/local-section87-compose-2.38.2-cases-O-P.log)) and on Compose 5.7.1
([summary](f091/logs/local-section87-compose-5.7.1-summary.txt),
[cases O and P](f091/logs/local-section87-compose-5.7.1-cases-O-P.log)). Two earlier 5.7.1 runs
found test defects only, both corrected before these runs: case C/D expected the edge replacement
in D although the one-off command of C already performs it; case O1 started from `f1`, so `ffail`
applied `fx_upgrade` before its failing migration and the gate correctly answered
`RESTORE_REQUIRED` instead of the intended `PREVIOUS_EXACT`; `fmanaged` now carries f2's image, and its attachment check read a Compose label instead of the live network IDs.

Hosted runs (amd64 and arm64, IPv4 and dual stack, Compose 2.38.2 on the runners, both OpenSSL
SBOM/scan checks): [dev-093.md](../../../deploy-accounting/dev-093.md).

## 4. Documentation and inventory impact (item 4)

- ADR-034 D7: status and the "Installation-owned networks" bullet.
- [deployment.md](../../../../installation/deployment.md): "Installation-owned networks"
  (projection, plan, creation, use, legacy, edge replacement, interrupted creation, state
  binding, F-092, cleanup, reconciliation, upgrade order).
- [updates-and-recovery.md](../../../../administration/updates-and-recovery.md): §1 networks
  note, §5 interrupted network creation.
- Operator documentation inputs for the PO-owned guides (`docs/installation/install-and-upgrade.md`,
  `README.md`), not edited by DEV: networks survive `down` and are removed by ID; an installation
  with a pre-integration edge needs the reconciliation of case P before updating to an integrated
  release; copying a home to another path is refused.
- Inventory: no new dependency, image, service or port; `docs/THIRD_PARTY.md` unchanged. The
  bundle gains no file; `state/` gains `installation.json` and `compose-networks.yaml`.

## 5. Limits and omitted combinations

- Real-engine cases O and P run on IPv4 only (section 87); dual stack is covered by section 85
  (fresh install, records `created` on all three networks, IPv6 topology verified) and by probe
  PN-16. Impact: legacy takeover is not repeated with IPv6 on a real engine.
- Duplicate network names cannot be produced on a single local engine (O7: Docker refuses);
  they are covered by the double (PN-5) only.
- The sandbox has no IPv6 and no arm64; those combinations are hosted only.
- Labels and intents are public; they never prove ownership alone, only together with the
  durable record of this installation's state, which an attacker with write access to the
  installation home or the Docker socket can still change (outside the threat model of DEC-071).
