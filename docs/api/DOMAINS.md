# Domain inventory and verification API (WP-004 contract)

Status: **contract frozen for WP-005 review**; implementation in WP-004. Schemas: `backend/app/domains/schemas.py`; operations: [contracts/phase1/openapi.json](../../contracts/phase1/openapi.json); examples: [contracts/phase1/fixtures/domains.json](../../contracts/phase1/fixtures/domains.json). Requirements: AEGIS-FR-002, AC-04, SC-01/03/04.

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

Input is trimmed, one trailing dot is removed, then mapped with IDNA 2008 / UTS #46 (non-transitional) to an ASCII A-label in lower case. `name` is that form and the uniqueness key per tenant; `display_name` is its Unicode form, for display only. Rejected with 422 `invalid_domain_name`: fewer than two labels, total length over 253, a label over 63 or empty, IP literals, wildcards (`*`), underscores, and anything IDNA rejects. The same name may exist in several tenants; each tenant proves control with its own challenge.

## Challenge

- `record_name` = `_aegis-challenge.<name>`, `record_type` = `TXT`, `record_value` = `aegis-domain-verification=<token>` with a 256-bit random base64url token.
- The value is returned **only** in the 201 response; the server stores a hash bound to tenant and domain. The UI must show it right away and cannot fetch it again; issuing again creates a new value and invalidates the old one.
- Expiry: 24 hours (proposed default, configurable). `Domain.challenge_expires_at` shows the current expiry.
- A successful verification consumes the challenge (single use).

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

## Resolver policy (proposed defaults for WP-004, PO review)

- DNS reads only (TXT queries); no DNS write code path and no DNS provider credentials.
- Recursive resolvers from configuration (`AEGIS_DNS_RESOLVERS`, default: the host's), total deadline 5 s, at most 2 attempts, no caching inside AEGIS beyond the request.
- Rate limit: 10 verify calls per domain per minute, 60 per tenant per minute.
- Open questions from WP-004: challenge TTL, resolver privacy policy (which resolver learns which domains), DNSSEC validation, and whether to reject bare public suffixes (needs a public suffix list dependency).

## UI notes for WP-005

- Derive allowed actions from `capabilities` in `GET /api/v1/session`, not from role names.
- On tenant switch or sign-out, cancel in-flight requests and drop domain data; a late response for the previous tenant must not render.
- Treat 401 on any call as signed out. Treat 404 as "not available in this tenant".
