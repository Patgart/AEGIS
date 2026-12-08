# Release checklist

All implementation, environment and release checks are pending. Apply the relevant subset at each [release gate](../product/RELEASE_PLAN.md).

- [ ] Record release revision, images, lockfiles, supported host/runtime versions, SBOM, notices and source availability.
- [ ] Record reviewed packages and passing functional, contract, accessibility, migration and tenant-isolation evidence.
- [ ] Review security findings, exceptions, data classification and report/AI optional defaults.
- [ ] Verify secrets, egress, intended ports and TLS boundary in the actual deployment environment.
- [ ] Check health, logging, audit, retention and storage growth.
- [ ] Rehearse restore and upgrade from the supported previous state. Record downtime and recovery evidence against approved targets.
- [ ] Verify operator docs, API compatibility, health/rollback instructions and known limits.
- [ ] Record Product Owner decision and obtain human approval where exposure, sensitive data or material risk requires it.
