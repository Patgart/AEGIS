# Test strategy

| Layer | Contents | Evidence |
| --- | --- | --- |
| Local unit and protocol | Role policy, domain normalization, DNS fixture results, parser bounds and standards/legacy fixtures as modules land | Per-package run commands, deterministic inputs, expected results and relevant requirement IDs |
| PostgreSQL integration | Real runtime and migration roles, tenant A/B, absent tenant, denied writes, connection reuse, transactions, migrations and concurrency | CI output with PostgreSQL version, actual role identity and commit SHA |
| OpenAPI and browser integration | Contract drift, login/session, keyboard and themes, role denial, tenant switch and late responses, domain proof using fake DNS | Generated contract validation, browser reports and manual keyboard results |
| Runtime and operational | Clean Compose install, endpoint health, DB outage, port map, restore and recovery, retention and upgrades | Linux host/engine/image facts, timed runbook results and synthetic data manifests |
| Security verification | Threat-linked coverage, input limits, CSRF, access, outbound boundaries, secrets/logging, SBOM, licenses and dependency scans | Test or inspection identifiers with objective results and tracked findings |

Test Phase 1 in CI with synthetic values and fake DNS. CI validates contracts and reports checks from the same commit slated for merge. Preserve evidence links and exact reproduction commands. Exercise protocol adapters and future workers in isolated environments. Validate production thresholds with a declared host, dataset, concurrency, error rate and independent tenant workload before release.
