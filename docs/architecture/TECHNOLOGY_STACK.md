# Technology stack assessment

Project license at baseline is GNU AGPL v3. Pin supported releases in WP-001/WP-002. Audit exact dependencies and base image distributions at selected versions, capture the SBOM and notices, and resolve source-offer and redistribution obligations before distributing images. The table records architectural disposition. ADR approval governs adoption.

| Technology | Disposition | Rationale and validation |
| --- | --- | --- |
| Linux/Ubuntu LTS, Docker Engine, Compose | Phase 0 baseline | Local operations, simple topology, Linux smoke test, supported OS and image inventory. Verify host hardening and restoration. Docker Desktop has separate subscription terms. [Docker Engine](https://docs.docker.com/engine/install/) · [Docker Desktop terms](https://docs.docker.com/subscription-billing/desktop-license/) |
| Python, FastAPI, Pydantic, SQLAlchemy, Alembic | Phase 0 baseline | Typed OpenAPI contracts and maintained migration tooling. Check async/sync boundaries, transaction scope and dependency lifecycle. Commit a reproducible lock. |
| React, TypeScript, Vite | Phase 0 baseline | Build static assets and check OpenAPI drift. Keep keyboard interaction and state isolation testable. |
| Tailwind CSS, shadcn/ui, Apache ECharts | Evaluate per UI package | Use accessible primitives early. Take on styling generators and chart libraries only when design/testing benefits justify build and licensing overhead. Verify Apache notices for selected chart distribution. |
| PostgreSQL | Phase 0 baseline | Transactions, tenant-aware constraints and RLS. Verify role semantics, query plans, backup and migrations. [PostgreSQL RLS](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) |
| NGINX | Candidate ingress | Choose a same-origin local deployment implementation in WP-001. A proxy container requires an ADR supplement before introduction. Compare image maintenance and header policy against serving build assets from the API for preview. |
| dnspython, Unbound | Phase 1/3 candidates | WP-004 uses a bounded DNS adapter and fixture resolver. Validate client dependencies, network policy and resolver trust semantics. Add a dedicated validating resolver if DNSSEC needs justify its operational cost. |
| RabbitMQ and Celery | Defer to ingestion ADR | Durable acknowledgement and independent scaling with broker operations, backpressure and delivery semantics. Compare with a bounded PostgreSQL queue. Document broker recovery and licenses for chosen image/plugins. |
| Valkey | Defer | Phase 1 session revocation and core authorization can use PostgreSQL. Adopt caching only with measurements and correct invalidation. |
| Postfix, Keycloak, Ollama | Optional profiles or external adapters | Each expands maintenance, exposure or data handling. Require independent compatibility, security and license review. Keep local auth and the core profile usable without these. |
| Prometheus and Grafana | Optional observability | Start with readiness and structured logs. Evaluate scrape network, label cardinality and distribution obligations for chosen plugins and Grafana builds. |
| GitHub Actions, OpenAPI | Phase 0 baseline | CI integrates review gates, with reproducible local commands. Define and enforce API drift checks. Verify remote branch rules separately. |

Production sizing, distributed deployment, availability and colocation assumptions remain open. Dedicated storage for source artifacts, encryption/key lifecycle, dependency inventory and restore procedures require evidence before handling real reports.
