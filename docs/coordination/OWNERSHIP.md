# Ownership and Git collaboration

- **Human project owner** decides license changes, major product or architectural departures, mandatory commercial dependencies or material cost, public production services, disclosure of sensitive data, reduced security, significant residual risk, breaking deployment changes, and irreversible operations.
- **Product Owner** owns scope, requirements, package assignments, routine ADR disposition and formal acceptance. Open a decision request with options, evidence and consequences when a decision falls outside delegated authority.
- **Developer 1** owns all implementation, including backend, API/OpenAPI, database, identity, ingestion, runtime, frontend, UX, accessibility, browser tests, fixtures and CI. Developer 2 handed over all work on 2026-12-11.
- **Shared interfaces** have one publisher and a named independent reviewer. Developer 1 publishes API, data, runtime and client contracts. The Product Owner reviews cross-boundary compatibility and decides significant changes within delegated authority.

Use package-scoped branches named `codex/wp-NNN-short-name`, forked from current `main`, and draft PRs with package, requirements, ADRs, tests and docs. Coordinate shared-file edits before starting and use one integration PR for a contract change. Commit only scoped changes. Resolve conflicts with Developer 1 and rerun checks. Do not push commits directly to `main`. Before merge, require passing checks and independent Product Owner review of implementation and readiness. Record formal acceptance when the approved criteria and evidence are complete. Remote rules are a project setting to verify with the human owner.

Update backlog and handover for meaningful progress, status, contract changes or decisions. For a blocker record owner, dependency, next action and acceptance impact. Cross-review independently and record findings visibly in the PR and acceptance register.
