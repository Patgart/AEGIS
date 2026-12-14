# AEGIS — Initial component and trust-boundary map (draft)

| Field | Value |
|---|---|
| Status | **Draft for PO review** (WP-001 deliverable 2). Not an approved design. |
| Author / date | DEV, 2026-12-14 |
| Basis | VISION.md section 7, DEC-052, ADR-015/016/019/028, probe evidence in [wp-001-evidence/](wp-001-evidence/README.md) |
| Decision request | [COORD-20261214-DEV-001](../../project/AGENT_COORDINATION.md#coord-20261214-dev-001--dec-027-decision-request-bootstrap-stack-dependency-policy-and-ci) |

## 1. Components and roles

| Service | Image | Role | Introduced (proposal D-13) |
|---|---|---|---|
| `aegis-proxy` | Caddy | Only published service. TLS termination, HTTP→HTTPS, security headers, forwards to `aegis-app`. Replaceable by an operator proxy (ADM-016). | WP-002 |
| `aegis-app` | AEGIS image | Django/DRF API, compiled SPA assets, authentication, authorisation, audit writes. No outbound internet access needed. | WP-002 |
| `aegis-migrate` | AEGIS image (one-shot) | Single-instance `migrate` step run before `app`/`worker` start (NFR-013). Exits after success. | WP-002 |
| `aegis-db` | PostgreSQL | Authoritative store: configuration, users, job records, results, findings, audit. | WP-002 |
| `aegis-worker` | AEGIS image | Executes assessments, report ingestion and collectors. The only role that needs controlled outbound access. | WP-008 |
| `aegis-scheduler` | AEGIS image | Celery Beat emitting fixed ticks; due-job selection reads PostgreSQL. Exactly one instance. | WP-008 |
| `aegis-broker` | Valkey | Transient task transport only. Not authoritative (probe T5). | WP-008 |
| `aegis-mta-sts` (optional) | Static host | Serves the last approved MTA-STS policy; no core DB access and no inbound path to the core (ADR-016). | WP-033 |

## 2. Diagram

```mermaid
flowchart LR
  subgraph Internet_or_LAN["Untrusted: users, Internet, report senders, providers"]
    U[Browser / API client]
    EXT[DNS, HTTP, IMAP, Graph, intel sources]
  end
  subgraph Host["Single Docker host (operator-trusted)"]
    subgraph edge["network: edge"]
      P[aegis-proxy]
    end
    subgraph backend["network: backend (internal: true)"]
      A[aegis-app]
      M[aegis-migrate]
      W[aegis-worker]
      S[aegis-scheduler]
      DB[(aegis-db)]
      B[(aegis-broker)]
    end
    subgraph egress["network: egress (worker only)"]
      W
    end
    V1[(db volume)]
    V2[(files volume: raw reports, evidence)]
    V3[(broker volume, AOF)]
    V4[(proxy volume: TLS keys, ACME account)]
    K[[master key file, mounted read-only]]
  end
  U -- HTTPS 443 --> P -- HTTP --> A
  A --> DB
  A -- enqueue --> B
  S -- tick --> B
  W -- consume --> B
  W --> DB
  W -- central egress policy (DEC-032) --> EXT
  M --> DB
  DB --- V1
  A --- V2
  W --- V2
  B --- V3
  P --- V4
  K -.-> A
  K -.-> W
```

## 3. Trust boundaries

| # | Boundary | Crossing | Controls (required, to be implemented in the owning WP) |
|---|---|---|---|
| TB-1 | Clients → proxy | HTTPS from users and API clients | TLS with trusted or operator-provided certificates; only 443 (and 80 for redirect/ACME) published; HSTS once HTTPS is confirmed; request size limits. |
| TB-2 | Proxy → app | Plain HTTP on `edge` | App trusts forwarded headers only from the proxy; `ALLOWED_HOSTS` and CSRF trusted origins are explicit; no other service on `edge`. |
| TB-3 | App/worker → database | SQL on `backend` | Network internal, no published port; separate credentials for app/worker vs migration owner where practical; least-privilege roles decided at DEC-028. |
| TB-4 | App/scheduler/worker → broker | Redis protocol on `backend` | Authentication mandatory (probe: protected mode denied unauthenticated clients); ACL user limited to queue commands; credentials from a secret file, not command-line arguments (visible in `ps`). Messages carry job IDs, never secrets or report contents. |
| TB-5 | Worker → external targets | DNS/HTTP/IMAP/Graph | Central outbound destination validation, resolved-address checks, IPv4/IPv6, rebinding, redirect checks, rate limits, kill switch (DEC-032, DEC-044). `egress` is the only network with a route out (probe: `backend` has none). |
| TB-6 | Untrusted payloads → parsers | Reports, archives, provider data inside the worker | Bounded sizes, hardened XML, safe archive extraction, isolated failed payloads (DEC-037). |
| TB-7 | Secrets and keys → processes | Master key outside the database | Mounted read-only file or Docker secret; never in the image, DB or logs; rotation and recovery per DEC-031. |
| TB-8 | Host/operator → stack | `docker compose`, backups, updates | Host-side, administrator-initiated updates; no Docker socket in any AEGIS container (ADR-019); pre-update backup and migration checks. |
| TB-9 | Optional MTA-STS host | Publication from core to DMZ | Push-only, authenticated, atomic publication; host has no route back to core (DEC-043). |

## 4. Persistent stores and keys

| Store | Content | Authoritative? | Backup / recovery note |
|---|---|---|---|
| PostgreSQL volume | All state, job records, audit | Yes | Logical or physical backup; consistency with files volume decided at DEC-034. |
| Files volume | Raw reports, evidence (ADR-024) | Yes (with DB references) | Back up with DB in one consistent set; encrypted at rest per category. |
| Broker volume | Queued messages (AOF) | No | Not required for recovery if reconciliation re-enqueues from DB (to be proven at WP-008). |
| Proxy volume | TLS private keys, ACME account | Yes for TLS continuity | Include in backup or document re-issuance. |
| Master key file | Key-encryption key | Yes, outside DB | Backed up separately with protected procedure (DEC-031/034). |

## 5. Upgrade and recovery boundaries

1. Operator takes a pre-update backup (DB + files + config + key reference).
2. Operator pulls new, verified images on the host (signature verification from DEC-050 onward).
3. `aegis-migrate` runs once; `app`, `worker` and `scheduler` start only after it succeeds (`depends_on: condition: service_completed_successfully`).
4. On migration failure, services stay down and the previous images plus the pre-update backup are the recovery path. Reverting images alone never reverses a migration.

## 6. HA readiness (ADR-028) without clustering

Kept as extension points, not built: stateless app containers (no local session state), one scheduler instance enforced by deployment, DB and broker reachable by service name so an operator could point at external instances later, and job leasing in PostgreSQL so more workers can be added. Failure modes to document at WP-008: scheduler down (no new periodic jobs, visible in health), broker down (enqueue fails, jobs stay `queued` in DB), worker down (jobs age, visible in health), DB down (app and workers not ready).

## 7. Smallest staged deployment compared with the six-service baseline

See proposal section 6.4. The staged path starts with proxy, app, migrate and database, then adds broker, worker and scheduler at WP-008 together with their reliability tests. Both paths converge on the same topology. Probe idle memory for the full set was about 350 MiB.
