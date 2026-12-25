# Main integration ledger

Entries count only on main after the authorised squash merge. The implementation and acceptance commits are provenance. The integration PR records the resulting squash commit and its CI. No entry is a release approval.

- WP-001 [PR #4](https://github.com/Patgart/AEGIS/pull/4) · implementation `75b44e1` · acceptance snapshot `9c26584`. Bootstrap only. The repository-wide reviewed fingerprints and delivery controls are included separately.
- WP-002 · deployment, controlled migrations and recovery from f97a967 with F-031 runtime notices from c03ea9b scoped to the installed distributions and the F-064 log controls from 8b031cd. Only the request ID middleware precedes WP-003. The two metadata-specific log tests follow with their endpoint. WP-001 landed as f604d95.
- WP-003 · packaged shell, browser preferences, revision 5 API and public metadata from 913ff75 with reviewed logging and PostgreSQL test corrections from 8b031cd. No identity registration, protected operations or job activation.

## Verification

[DEC-067](https://github.com/Patgart/AEGIS/blob/59578375f925ee7ebe811efd008fb307b5fc75d03bc22f78fc94db6a5feed430/project/DECISION_LOG.md#dec-067--foundation-acceptance-and-wp-004-integration) records functional acceptance. Check the extracted tree independently. Historical reviews and evidence remain at the source revision. Project status snapshots from bootstrap are historical. See the [development queue](https://github.com/Patgart/AEGIS/blob/claude/project-thread-phgq1p/project/AGENT_COORDINATION.md) for active assignments.

Drafts run fast checks, history scan and backend, backend-postgres, frontend. Ready candidates additionally require both deployment runners. Require the exact main-target merge gate, resolved discussions, PO review and merge authority before squash. Recheck main afterwards. If deployment fails, hold integration. No release approval. WP-004 K1 and its wheel remain outside these trees. Keep both OpenSSL inventories and scans with the wheel when it enters scope. F-076 remains with WP-010 and F-018 applies only to WP-075 commit and v1.0.
