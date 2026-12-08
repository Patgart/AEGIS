# Release plan

| Gate | Audience | Required evidence |
| --- | --- | --- |
| Foundation | Developers | Approved foundation ADR, Linux smoke and CI evidence, documented toolchain, shared contract ownership |
| Core preview | Internal project owner using synthetic data | Accepted Phase 1 packages and AC-01–05 evidence. Install, tenant, domain verification and recovery walkthrough. |
| MVP pilot | Explicitly approved pilot operators | All MVP acceptance results, approved retention and handling of pilot data, documented known limits and rollback. Approval covers the specific environment and exposure. |
| Production | Supported self-hosted deployments | Phase 10 release checklist and human acceptance of material residual risk. Publish supported versions and operating limits, image provenance and source obligations. |

Use immutable release artifacts associated with the reviewed commit. Preserve restore evidence and compatible upgrade/rollback instructions for each version, including data recovery when schema downgrade is unsafe. Schedule only after dependencies and operating targets are agreed.
