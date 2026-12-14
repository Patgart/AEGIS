<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-033 — Staged Compose deployment, proxy modes and controlled migrations

| Field | Value |
|---|---|
| Status | **Proposed, revisions requested** (2026-12-14). DEV revision r2 resubmitted for COORD-20261214-PO-008 (F-011, F-012). |
| Date / proposer | 2026-12-14, DEV (r1 at `0ac011c1d401`; r2 in DEV-008) |
| Approver | PO (pending): DEC-027 D-07 (proxy) and the WP-002 portion of DEC-028 (migration ownership). Gunicorn approved by the human project owner (DEC-053). |
| Related | ADR-001, ADR-002, ADR-005, ADR-015, ADR-019, ADR-027, ADR-029, DEC-027 D-13, DEC-032, DEC-034, DEC-050, DEC-053, ADM-012, ADM-016, NFR-001, NFR-005, NFR-010, NFR-013, SEC-005, SEC-007 |
| Evidence | [WP-002 design r2](../architecture/WP-002-deployment-design.md); [probe runner and recorded runs](../architecture/wp-002-evidence/README.md) |

## Context

ADR-002 makes Docker Compose the primary deployment. ADR-019 forbids an unrestricted Docker socket, and ADR-029 requires host-side updates. ADM-016 needs an integrated or existing proxy, custom certificates and optional ACME. NFR-013 needs controlled migrations and recovery from failed ones. PO-008 found that the r1 existing-proxy overlay gave the app egress and trusted forwarding headers without verifying the hop (F-012), and that r1 treated every failed release as needing only an image rollback (F-011).

## Decision (proposed)

1. **Services for v0.1:** `db`, `migrate` (one-shot), `app` (gunicorn), `proxy` (Caddy 2) and the `proxy-init` one-shot. Worker, broker and scheduler arrive at WP-008 (D-13).
2. **Hardening for every service:** non-root, except `proxy-init` (root, only `CAP_CHOWN`, no network, no host bind, non-recursive `chown` of the two Caddy volumes, exits); read-only root filesystem; `cap_drop: ALL`; `no-new-privileges`; no Docker socket; no privileged mode. The proxy binds 443 inside its namespace through the namespaced sysctl `net.ipv4.ip_unprivileged_port_start=443`, not through a capability.
3. **Networks:** `backend` and `edge` are internal in every mode. Only the proxy joins `ingress`. No app or database port is published in any mode.
4. **Proxy modes, both through Caddy:**
   - integrated: Caddy terminates public TLS;
   - relay: the operator's proxy terminates public TLS and must present a client certificate from the installer-generated operator-proxy CA; Caddy rejects every other client in the handshake.
5. **Trust rule:** the app trusts `X-Forwarded-Proto` only because its only peer on `edge` is Caddy. Caddy has no `trusted_proxies`, replaces client `X-Forwarded-For/-Proto/-Host` and removes `Forwarded`, `X-Real-IP` and `X-Forwarded-Port`.
6. **Certificates:** exactly one source per install, selected by `AEGIS_TLS_MODE`: operator files, Caddy internal CA, or ACME with a mandatory directory URL and account email (one issuer, no implicit fallback).
7. **Migrations:** only the `migrate` job applies them, as `aegis_migrator`, under a PostgreSQL advisory lock. `/readyz` reports pending migrations as not ready. Each release ships a manifest of its migrations, marking expand-safe and non-atomic ones.
8. **Update procedure (host-side, administrator-initiated):**
   1. record the known state (applied migrations, table-shape fingerprints, row counts) and take a verified `pg_dump -Fc`;
   2. pull pinned and verified images;
   3. if the release manifest lists non-atomic or non-expand-safe migrations, stop the app (maintenance mode);
   4. `compose run --rm migrate`;
   5. on success, `compose up -d --wait` and check readiness;
   6. on failure, run the release gate and follow its decision: keep or restart the previous release (`PREVIOUS_EXACT`, `PREVIOUS_COMPATIBLE`), resume with a corrected release, or restore the verified dump into a new database, verify it against the record and switch (`RESTORE_REQUIRED`).

   A single `compose up` is not the update path.
9. **Recovery boundary:** image rollback is never presented as schema rollback. A restore goes into a new database; the failed database is kept for analysis. Full recovery including files and keys is WP-009.

## Consequences

- **Security:**
  - App, migration job and database have no route off the host in either proxy mode. Only the proxy has egress (for ACME); restricting it further is a host firewall matter.
  - Forwarding headers cannot be injected by clients, by an untrusted local process or, in relay mode, by any peer without the operator client certificate.
  - In relay mode the app does not see end-user client addresses until Caddy is configured to trust the authenticated relay peer (not yet tested).
- **Operations:**
  - The installer generates per-principal secrets, the operator-proxy client CA and certificate, and encodes the update procedure, the maintenance rule and the gate.
  - Operators of relay mode must configure a client certificate in their proxy.
  - Release engineering must maintain the migration manifest; the gate refuses to run if it differs from the migration graph.
- **Complexity:** two one-shot services, three small management commands (locked migrate, schema state, release gate) and one database init script.

## Validation plan

Implement the probe assertions as the WP-002 deployment test suite in CI on amd64 and arm64: clean install in both proxy modes; privilege, network and egress assertions; header sanitisation and relay denial cases with a real operator proxy; ACME issuance against a local ACME CA; concurrent migrations; atomic, partial and non-atomic failures with gate decisions, resume and verified fresh restore; SBOM and scan gate; and an IPv6 network test (not yet run).

## PO review disposition

Retain the staged topology, one-shot migration direction, integrated Caddy candidate and limited volume initializer. Revise the existing-proxy trust and egress design and distinguish a failed migration from a fully unchanged schema. The human project owner approved Gunicorn as the production WSGI server under [DEC-053](../../project/DECISION_LOG.md#dec-053--gunicorn-production-wsgi-server-for-wp-002). Other ADR-033 design decisions remain under review. See [COORD-20261214-PO-008](../../project/AGENT_COORDINATION.md#coord-20261214-po-008--wp-002-design-review-and-correction-assignment).

## Rollback / reversal

Every choice above is a Compose or configuration change before v0.1 is released. After release, changing the migration ownership model, the proxy trust rule or the gate needs a new ADR.
