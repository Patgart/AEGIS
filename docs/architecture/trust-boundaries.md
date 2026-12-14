# AEGIS — Initial component and trust-boundary map (draft)

| Field | Value |
|---|---|
| Status | **Draft for PO review, revision 2** (WP-001 deliverable 2; F-003 corrections). Target design, not approved. Section 2a records what the probe actually rendered; sections 2 onwards describe the **target**. |
| Author / date | DEV, 2026-12-14 |
| Basis | VISION.md section 7, DEC-052, ADR-015/016/019/028, probe evidence in [wp-001-evidence/](wp-001-evidence/README.md) |
| Decision request | [COORD-20261214-DEV-001](../../project/AGENT_COORDINATION.md#coord-20261214-dev-001--dec-027-decision-request-bootstrap-stack-dependency-policy-and-ci) |

## 1. Components and roles

| Service | Image | Role | Introduced (proposal D-13) |
|---|---|---|---|
| `aegis-proxy` | Caddy | Only published service. TLS termination, HTTP→HTTPS, security headers, forwards to `aegis-app`. Replaceable by an operator proxy (ADM-016). | WP-002 |
| `aegis-app` | AEGIS image | Django/DRF API, compiled SPA assets, authentication, authorisation, audit writes. No outbound access in v0.1; a possible identity back-channel is unresolved (section 3a, WP-055). | WP-002 |
| `aegis-migrate` | AEGIS image (one-shot) | Single-instance `migrate` step run before `app`/`worker` start (NFR-013). Exits after success. | WP-002 |
| `aegis-db` | PostgreSQL | Authoritative store: configuration, users, job records, results, findings, audit. | WP-002 |
| `aegis-worker` | AEGIS image | Executes assessments, report ingestion and collectors. The only role that needs controlled outbound access. | WP-008 |
| `aegis-scheduler` | AEGIS image | Celery Beat emitting fixed ticks; due-job selection reads PostgreSQL. Exactly one instance. | WP-008 |
| `aegis-broker` | Valkey | Transient task transport only. Not authoritative (probe T5). | WP-008 |
| `aegis-mta-sts` (optional) | Static host | Serves the last approved MTA-STS policy; no core DB access and no inbound path to the core (ADR-016). | WP-033 |

## 2a. Observed probe topology (rendered, not target)

From `docker compose -f compose.yaml -f compose.proxy.yaml config` at replay commit `425af2b24a48` (`logs/replay-425af2b/20-celery.log`):

| Service | Networks | Published ports | User | Read-only root | cap_drop ALL | no-new-privileges |
|---|---|---|---|---|---|---|
| proxy | edge, **backend** | 127.0.0.1:8443→443 | 10002 | yes | yes | yes |
| app | backend, edge | none | image default 10001 | yes | yes | yes |
| worker | backend | none | image default 10001 | yes | yes | yes |
| broker | backend | none | 999 | yes | yes | yes |
| db | backend | none | image default (root entrypoint) | **no** | **no** | **no** |

`backend` was `internal: true` (no route out; a resolver lookup from app failed as intended). `edge` was a normal bridge. Deviations from the target: the proxy was also on `backend`, there was no `egress` network, and the database was unhardened. These are probe shortcuts, not design proposals.

## 2. Target diagram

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
    subgraph egress["network: egress (worker; proxy only if ACME is enabled)"]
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
| TB-2 | Proxy → app | Plain HTTP on `edge`. Target membership: proxy on `edge` only; app on `edge` and `backend` (it must reach db and broker). | App trusts forwarded headers only from the proxy; `ALLOWED_HOSTS` and CSRF trusted origins are explicit; only proxy and app on `edge`; proxy never on `backend` (probe deviation, section 2a). |
| TB-3 | App/worker → database | SQL on `backend` | Network internal, no published port; separate credentials for app/worker vs migration owner where practical; least-privilege roles decided at DEC-028. |
| TB-4 | App/scheduler/worker → broker | Redis protocol on `backend` | Authentication mandatory (probe: protected mode denied unauthenticated clients); ACL user limited to queue commands; credentials from a secret file, not command-line arguments (visible in `ps`). Messages carry job IDs, never secrets or report contents. |
| TB-5 | Outbound traffic | See section 3a | Central outbound destination validation, resolved-address checks, IPv4/IPv6, rebinding, redirect checks, rate limits, kill switch (DEC-032, DEC-044). `backend` stays internal (probe-verified); every outbound path is explicit and gated. |
| TB-6 | Untrusted payloads → parsers | Reports, archives, provider data inside the worker | Bounded sizes, hardened XML, safe archive extraction, isolated failed payloads (DEC-037). |
| TB-7 | Secrets and keys → processes | Master key outside the database | Mounted read-only file or Docker secret; never in the image, DB or logs; rotation and recovery per DEC-031. |
| TB-8 | Host/operator → stack | `docker compose`, backups, updates | Host-side, administrator-initiated updates; no Docker socket in any AEGIS container (ADR-019); pre-update backup and migration checks. |
| TB-9 | Optional MTA-STS host | Publication from core to DMZ | Push-only, authenticated, atomic publication; host has no route back to core (DEC-043). |

## 3a. Outbound paths (target, with owning gates)

| Path | Initiator | Needed for | Status / gate |
|---|---|---|---|
| Assessments: DNS, HTTP(S), SMTP/TLS checks | worker | v0.2+ monitoring | Proposed via `egress`; design and controls gated by DEC-032 at WP-007, extended at WP-014 |
| Report collectors: IMAP, Microsoft Graph | worker | WP-021, WP-056 | Same egress policy; gated by WP-007 and the connector contract |
| Notifications: SMTP relay, Teams, Syslog | worker (proposed) | WP-024, WP-062 | **Unresolved**: proposed to run in worker so app keeps no egress; confirm at WP-024 |
| ACME certificate issuance | proxy | Optional integrated HTTPS (ADM-016) | **Unresolved**: proxy would need an outbound path to the ACME CA only when ACME is enabled; operator-provided certificates need none. Decide at WP-002 |
| OIDC/Entra/SAML/LDAP back-channel | app (token exchange, discovery) or worker | WP-055 | **Unresolved**: back-channel calls happen during login in the request path; options are a narrowly scoped app egress or a broker-mediated design. Decide at WP-055 with DEC-032 |
| Intelligence feeds, RDAP/WHOIS | worker | WP-045 | Gated by DEC-045 and DEC-032 |
| Image/package updates | host operator | Updates | Outside the containers (TB-8) |

No outbound path is approved by this document.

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

PO approved staged introduction (DEC-027 D-13): proxy, app, migrate and database at WP-002; broker, worker and scheduler at WP-008 with their reliability tests. Idle memory readings are descriptive only (proposal section 5.2, T7).
