<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-033 — Staged Compose deployment, proxy modes and controlled migrations

| Field | Value |
|---|---|
| Status | **Proposed, revisions requested** (2026-12-14). ADR-033 is reserved for the revised deployment design. |
| Date / proposer | 2026-12-14, DEV |
| Approver | PO (pending): DEC-027 D-07 (proxy) and the WP-002 portion of DEC-028 (migration ownership) |
| Related | ADR-001, ADR-002, ADR-005, ADR-015, ADR-019, ADR-027, ADR-029, DEC-027 D-13, DEC-032, DEC-034, DEC-050, ADM-012, ADM-016, NFR-001, NFR-010, NFR-013 |
| Evidence | [WP-002 design](../architecture/WP-002-deployment-design.md); [probe runner and logs](../architecture/wp-002-evidence/README.md) |

## Context

ADR-002 makes Docker Compose the primary deployment. ADR-019 forbids an unrestricted Docker socket, and ADR-029 requires host-side updates. ADM-016 needs an integrated or existing proxy, custom certificates and optional ACME. NFR-013 needs controlled migrations and recovery from failed ones.

## Decision (proposed)

1. **Services for v0.1:** `db`, `migrate` (one-shot), `app` (gunicorn), and optional `proxy` (Caddy 2) with a `proxy-init` one-shot. Worker, broker and scheduler arrive at WP-008 (D-13).
2. **Hardening for every service:**
   - non-root, except `proxy-init`, which is root with only `CAP_CHOWN`, no network, and exits;
   - read-only root filesystem, `cap_drop: ALL`, `no-new-privileges`;
   - no Docker socket, no privileged mode;
   - `db` and `app` publish nothing in integrated mode.
3. **Networks:** `backend` and `edge` are internal. Only the proxy joins `ingress`, which carries the loopback-published port.
4. **Proxy modes:**
   - integrated Caddy (`--profile caddy`), with TLS from an operator certificate, the internal CA, or ACME with an explicit `acme_ca`;
   - an existing operator proxy reaching a loopback-only app port, which must overwrite `X-Forwarded-Proto`.
5. **Migrations:** only the `migrate` job applies them, under a PostgreSQL advisory lock. `/readyz` reports pending migrations as not ready. Migrations are expand/contract so release N−1 runs on schema N.
6. **Update order (host-side, administrator-initiated):**
   1. verified backup;
   2. pull pinned and verified images;
   3. `compose run --rm migrate`;
   4. `compose up -d --wait` only on success;
   5. readiness check.

   A single `compose up` must not be documented as the update path.
7. **Recovery boundary:**
   - a failed migration needs only a return to the previous image;
   - a successful but harmful migration is recovered by restoring the pre-update backup into a fresh database (full procedure at WP-009);
   - image rollback is never presented as schema rollback.

## Consequences

- **Security:**
  - In integrated mode the app has no egress.
  - In existing-proxy mode it has a route until WP-007 adds egress control.
  - Secrets are per-consumer files at mode 0400, with no defaults.
- **Operations:**
  - The installer and runbook must encode the update order and generate the secrets.
  - Port 443 exposure is a host decision, because the proxy listens on 8443.
- **Complexity:** one extra one-shot service (`proxy-init`), plus one small management command.

## Validation plan

Implement the probe assertions as an automated deployment test suite in CI:

- clean install in both proxy modes;
- the privilege, network and route assertions;
- concurrent migrations;
- the failing migration with rollback checks;
- migrate-first ordering;
- dump/restore;
- ACME against Pebble;
- the image scan and SBOM;
- the amd64 and arm64 matrix;
- an IPv6 network.

## PO review disposition

Retain the staged topology, one-shot migration direction, integrated Caddy candidate and limited volume initializer. Revise the existing-proxy trust and egress design and distinguish a failed migration from a fully unchanged schema. The human project owner approved Gunicorn as the production WSGI server under [DEC-053](../../project/DECISION_LOG.md#dec-053--gunicorn-production-wsgi-server-for-wp-002). Other ADR-033 design decisions remain under review. See [COORD-20261214-PO-008](../../project/AGENT_COORDINATION.md#coord-20261214-po-008--wp-002-design-review-and-correction-assignment).

## Rollback / reversal

Every choice above is a Compose or configuration change before v0.1 is released. After release, changing the migration ownership model needs a new ADR.
