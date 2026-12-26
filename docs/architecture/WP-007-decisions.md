<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007: decisions needed before a real connector (with recommendations)

Each item names the decision, the recommendation and the consequence if the PO chooses otherwise.

**Status after DEC-093 (PO-027, 2026-12-26):** D1, D2, D5, D6, D7, D8 approved as proposed. D9
approved after the ADR-036 model passes review. D3 approved with amendments (below). D4 not
approved: a mandatory proxy is a new service, and the human owner decides it before the first real
connector. D10 approved with an amendment. Nothing else is decided by this document.

| # | Decision | Recommendation | If the PO chooses otherwise |
|---|---|---|---|
| D1 | Add a closed rule `unavailable:credential` for a missing, revoked or expired reference | **Yes.** It keeps the error set closed and tells the operator that a credential, not the network, failed | Without it, a credential failure must reuse a network rule, which hides the cause |
| D2 | Credential placement in v0.1 | **Header only.** Query and body placement put values in logs and proxies | Query placement needs a separate redaction review of every log path |
| D3 | Destination allowlist storage | **PostgreSQL table with audit**, read at the start of each job. **Amended (DEC-093):** loopback, link-local, metadata and AEGIS's own networks can never be authorised. Other internal ranges need organisation scope, a fresh second factor and their own audit event | A static file blocks runtime administration and loses the audit trail |
| D4 | Egress topology | **One egress proxy** (**not approved**: needs a comparison and the owner's decision before the first real connector) | Per-connector egress multiplies the paths the audit must cover |
| D5 | Resolver pool size | **Keep 4** for v0.1, fixed in code | Making it an operator setting adds a configuration surface for little gain |
| D6 | CA bundle source | **Image bundle by default, operator override**, both hashed in the manifest or installation record | An image-only bundle prevents private CAs; operator-only breaks the default install |
| D7 | Offline behaviour | **Show stale data with the age of last success**, never empty substitutes | Silent empty data would hide outages from the operator |
| D8 | Redirect limit | **Keep 5** and re-check every hop (DEC-032 P5) | A higher limit adds hops that must each be checked, for no clear need |
| D9 | Credential storage | **Sealed under the ADR-036 data key**, after the amended model passes review (DEC-092) | Storing values before the review breaks the encryption gate in DEC-092 |
| D10 | Audit events for credential use | **One event per job and credential with counts** (**amended**), without values, headers or paths | Without per-use events, misuse of a token is undetectable |

## Comparison for D4 (to be decided before the first real connector; no proxy is built)

| Option | What it gives | Cost and risk |
|---|---|---|
| A. Mandatory egress proxy container (CONNECT, allowlist at the proxy) | A second check independent of the client; one place to audit traffic | A new service and image to certify; a new trust boundary; DEC-032 does not approve it |
| B. Host firewall rules on the egress network, per container address | No new service; enforcement by the host | Depends on host configuration outside the release; harder to test in CI |
| C. Separate Docker network per connector with no route except to the host client | Only the client has a route | Does not stop a process inside the client from reaching other destinations unless the host enforces it |
| D. Client-only enforcement (today) | Already built and tested | A process that bypasses the client is not stopped |

Recommendation: no decision now. Keep D until the first real connector is proposed, then choose
between A and B with a tested configuration. No enforcement component reads the database directly.

## PO-030 (Changes Requested at 8343bd0, COORD-20261226-PO-030)

Applied in the isolated administration package; no product wiring.

- F-140 (High): organisation scope needs `outbound.organisation.authority` from the permission port.
- F-141 (High): embedded IPv4 forms are judged by the inner address and refused as ranges; AEGIS networks are a required argument.
- F-142 (Medium): column-level grants, fixed binding identity, final revocation, never ranges refused in the database.
- F-143 (Medium): versioned policy snapshot with a revision; revocation method; disabling needs no second factor.
- F-144 (Medium): DSN required (no skip); CI PostgreSQL 18 service; schema `aegis`; roles `aegis_migrator` and `aegis_app`; closed error codes.

Decisions D1 to D10 and D4 are unchanged by this review.
