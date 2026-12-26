<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007: decisions needed before a real connector (with recommendations)

Each item names the decision, the recommendation and the consequence if the PO chooses otherwise.
Nothing here is decided by this document.

| # | Decision | Recommendation | If the PO chooses otherwise |
|---|---|---|---|
| D1 | Add a closed rule `unavailable:credential` for a missing, revoked or expired reference | **Yes.** It keeps the error set closed and tells the operator that a credential, not the network, failed | Without it, a credential failure must reuse a network rule, which hides the cause |
| D2 | Credential placement in v0.1 | **Header only.** Query and body placement put values in logs and proxies | Query placement needs a separate redaction review of every log path |
| D3 | Destination allowlist storage | **PostgreSQL table with audit**, read at the start of each job | A static file blocks runtime administration and loses the audit trail |
| D4 | Egress topology | **One egress proxy**, with the client and the proxy both checking the allowlist | Per-connector egress multiplies the paths the audit must cover |
| D5 | Resolver pool size | **Keep 4** for v0.1, fixed in code | Making it an operator setting adds a configuration surface for little gain |
| D6 | CA bundle source | **Image bundle by default, operator override**, both hashed in the manifest or installation record | An image-only bundle prevents private CAs; operator-only breaks the default install |
| D7 | Offline behaviour | **Show stale data with the age of last success**, never empty substitutes | Silent empty data would hide outages from the operator |
| D8 | Redirect limit | **Keep 5** and re-check every hop (DEC-032 P5) | A higher limit adds hops that must each be checked, for no clear need |
| D9 | Credential storage | **Sealed under the ADR-036 data key**, after the amended model passes review (DEC-092) | Storing values before the review breaks the encryption gate in DEC-092 |
| D10 | Audit events for credential use | **Yes, per request**, without values, headers or paths | Without per-use events, misuse of a token is undetectable |

Decisions D1, D3, D4 and D9 change requirements or security controls and need PO approval.
D2, D5, D6, D7, D8 and D10 are design details the PO may accept by listing them in the handoff.
