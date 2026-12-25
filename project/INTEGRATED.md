# Main integration ledger

Entries count only on main after the authorised squash merge. The implementation and acceptance commits are provenance. The integration PR records the resulting squash commit and its CI. No entry is a release approval.

- WP-001 [PR #4](https://github.com/Patgart/AEGIS/pull/4) · implementation `75b44e1` · acceptance snapshot `9c26584`. Bootstrap only. The repository-wide reviewed fingerprints and delivery controls are included separately.

The bootstrap has no deployment or frontend jobs. Its two upper tiers both require backend checks, dependency audit, SBOM, fast checks and the full history secret scan. Never apply this reduced job set to a deployable tree. The active development branch carries the extended matrix. Keep one accepted outcome per main PR. Check the exact merge result, require AEGIS / merge gate and a PO acceptance record, resolve review threads, then squash only with merge authority. Recheck main and reconcile before starting the next integration. Keep unaccepted work on its original branch.
