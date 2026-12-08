# Project status

Updated 2026-12-08. Initial inspection of `main` at `2a77d08ecbcf3d7b90870b7fac4cf3548e590f490c861a256e8067bfec2e4162` found a clean checkout with one commit and two tracked files. The [README](../../README.md) contains a product synopsis and [LICENSE](../../LICENSE) contains GNU AGPL v3. No application, dependencies, Docker definitions, CI, tests, architectural decisions, or security-control implementation existed in the inspected checkout. GitHub branch rules and developer access were not verified.

The runtime includes WP-001, WP-003 identity and the WP-002 static frontend. Shared Linux frontend CI and Compose smoke passed at edf5fb7. ADR-0002 is approved. Developer 2 signed off on the corrected Phase 1 fixtures at d118377. WP-004 domain routes are mounted. WP-005 is Ready for Review with passing fixture and integrated AC-05 browser evidence on the live API, PostgreSQL and controlled DNS. Phase 2 follows the Phase 1 core preview.

[Backlog](../product/BACKLOG.md) · [Blockers](BLOCKERS.md) · [Decision requests](DECISION_REQUESTS.md) · [Initialization report](INITIALIZATION_REPORT.md)
