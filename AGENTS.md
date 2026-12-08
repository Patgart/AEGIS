# AEGIS agent collaboration

Read [project status](docs/coordination/PROJECT_STATUS.md), your assigned packages, relevant [decisions](docs/decisions/README.md), [dependencies](docs/coordination/DEPENDENCIES.md) and [blockers](docs/coordination/BLOCKERS.md) before changing files. Git is the shared record. Keep credentials, personal information and production telemetry out of commits, issues and review evidence.

The Product Owner owns product, architecture governance and acceptance. Developer 1 owns core platform and data. Developer 2 owns application experience and security capabilities. The human project owner retains final authority. Follow [ownership, Git and escalation rules](docs/coordination/OWNERSHIP.md) and raise significant architecture changes through the [decision register](docs/coordination/DECISION_REQUESTS.md).

Start implementation packages in Ready for Development. Use a package-scoped branch and PR, link requirements and decisions, and ask the other developer for review where the change crosses a boundary. Update status, shared contracts and handover after work. Record acceptance against the reviewed revision using the [review template](docs/quality/ACCEPTANCE_REGISTER.md) and [Definition of Done](docs/quality/DEFINITION_OF_DONE.md).
