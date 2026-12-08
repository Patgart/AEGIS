# Domain inventory and verification API (WP-004 contract)

Status: **implemented in WP-004** (routes `backend/app/api/v1/domains.py`, logic `backend/app/domains/`, migration `0005_domains`). Real lookups use dnspython against operator-configured resolvers (owner decision 2026-12-08). Schemas: `backend/app/domains/schemas.py`; operations: [contracts/phase1/openapi.json](../../contracts/phase1/openapi.json); examples: [contracts/phase1/fixtures/domains.json](../../contracts/phase1/fixtures/domains.json). Requirements: AEGIS-FR-002, AC-04, SC-01/03/04.

## Operations

All paths are under `/api/v1/tenants/{tenant_id}/domains`. Reads need `domains:read` (tenant admin, viewer); writes need `domains:manage` (tenant admin) plus `Origin` and `X-CSRF-Token`. Unknown tenant, non-member tenant and another tenant's domain id all return the same 404.

| Operation | Success | Errors |
| --- | --- | --- |
| `GET ""` list | 200 `DomainPage`, ordered by `name`, `limit` 1–200 (default 50), opaque `cursor` | 401, 404, 422 bad cursor |
| `POST ""` create | 201 `Domain` with `status: pending` | 403, 404, 409 `domain_exists`, 422 `invalid_domain_name` |
| `GET /{id}` | 200 `Domain` | 401, 404 |
| `POST /{id}/challenge` | 201 `Challenge` | 403, 404, 409 `already_verified` |
| `POST /{id}/verify` | 200 `VerificationResult` | 403, 404, 409 `no_active_challenge`, 429 `rate_limited` (+`Retry-After`), 503 `dns_unavailable` |

## Name normalization

Input is trimmed, one trailing dot is removed, then mapped with IDNA 2008 / UTS #46 (non-transitional) to an ASCII A-label in lower case. `name` is that form and the uniqueness key per tenant; `display_name` is its Unicode form, for display only. Rejected with 422 `invalid_domain_name`: fewer than two labels, a normalized name longer than **236 octets** (the challenge owner name `_aegis-challenge.<name>` adds 17 and must fit the 253-octet DNS limit, RFC 1035), checked after IDNA conversion, a label over 63 or empty, IP literals, wildcards (`*`), underscores, and anything IDNA rejects. The same name may exist in several tenants; each tenant proves control with its own challenge.

## Challenge

- `record_name` = `_aegis-challenge.<name>`, `record_type` = `TXT`, `record_value` = `aegis-domain-verification=<token>` with a 256-bit random base64url token.
- The value is returned **only** in the 201 response; the server stores a hash bound to tenant and domain. The UI must show it right away and cannot fetch it again; issuing again creates a new value and invalidates the old one.
- Expiry: 24 hours (approved default, configurable). `Domain.challenge_expires_at` shows the current expiry.
- A successful verification consumes the challenge (single use).

## Storage and concurrency

`domains`, `domain_challenges` and `domain_verification_attempts` are tenant-scoped with forced row-level security. Only a SHA-256 hash of the TXT value is stored, bound to tenant and domain (`aegis-domain-challenge-v1:<tenant>:<domain>:<value>`), so a value published for one tenant's claim cannot verify another tenant's claim of the same name. Verification locks the domain row, so concurrent calls serialize: one returns `verified`, the rest `already_verified`. The lookup runs inside that lock and is bounded by the 5 s deadline. Rate-limit ledger rows and the audit record of a failed lookup are committed even when the response is 409, 429 or 503. Audit actions: `domain.created`, `domain.challenge_issued`, `domain.verification` (details `outcome`), plus denied attempts. The challenge value is never stored or logged.

## Verification

One bounded lookup of TXT records at `record_name` per call. The result is in `outcome`:

| Outcome | Meaning | State change |
| --- | --- | --- |
| `verified` | Exact current value found | pending → verified, `verified_at` set, challenge consumed, audited |
| `already_verified` | Verified earlier (replay or a concurrent call won) | none |
| `pending` | No TXT record at the name yet (often DNS propagation) | none |
| `mismatch` | TXT records exist, none equals the current value (for example a replaced value) | none |
| `expired` | Current challenge expired; issue a new one | none |

Resolver failure or timeout returns 503 `dns_unavailable` (retryable), never an outcome. Concurrent verify calls: exactly one returns `verified`, the others `already_verified`.

## Resolver policy (approved by the PO for the synthetic preview, 2026-12-08)

- DNS reads only (TXT queries); no DNS write code path and no DNS provider credentials.
- Real lookups only through an explicitly configured, operator-approved resolver. There is no implicit fallback to the host's resolver; without configuration (`AEGIS_DNS_RESOLVER=none`, the default), verification answers 503 `dns_unavailable`. CI uses a fake resolver only.
- **Implemented adapters:** `none`, `servers` and `fake`. `AEGIS_DNS_RESOLVER=servers` with `AEGIS_DNS_RESOLVER_ADDRESSES=<ip>[,<ip>...]` (and optionally `AEGIS_DNS_RESOLVER_PORT`) sends TXT queries only to those IP addresses; dnspython is created without host configuration, so `/etc/resolv.conf` is never read and nothing is cached. NXDOMAIN and NODATA count as a successful lookup without records (`pending`); SERVFAIL, timeouts and network errors are `dns_unavailable`. The API container needs UDP/TCP 53 egress to exactly those addresses (see the network architecture). `AEGIS_DNS_RESOLVER=fake` with `AEGIS_DNS_FAKE_RECORDS_FILE=<json>` answers from a file that is re-read on every lookup: `{"_aegis-challenge.example.com": ["<value>"], "down.example": "unavailable", "slow.example": "slow"}`. It is refused when `AEGIS_ENVIRONMENT=production`, and is meant for tests and for Developer 2's controlled-resolver browser runs. 
- Overall lookup deadline 5 s, at most 2 attempts, no caching inside AEGIS beyond the request.
- Rate limits: 10 verify calls per domain per minute, 60 per tenant per minute (429 with `Retry-After`).
- A resolver failure (503 `dns_unavailable`) stays distinct from a successful lookup without a matching record (`pending` / `mismatch`).
- Deferred to their designated scope: DNSSEC validation, public-suffix policy, resolver privacy policy for real data.

## UI notes for WP-005

- Unsafe requests send `X-CSRF-Token` (declared in OpenAPI) and the browser's `Origin`.
- Derive allowed actions from `capabilities` in `GET /api/v1/session`, not from role names.
- On tenant switch or sign-out, cancel in-flight requests and drop domain data; a late response for the previous tenant must not render.
- Treat 401 on any call as signed out. Treat 404 as "not available in this tenant".
