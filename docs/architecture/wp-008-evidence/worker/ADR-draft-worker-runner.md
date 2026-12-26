<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR draft: background job runner for WP-008 and WP-015 (DRAFT, number to be allocated by the PO)

| Field | Value |
|---|---|
| Status | **Draft recommendation.** Not accepted. Needs PO review and human approval for any new production dependency or service (DEC-033, DEC-087) |
| Evidence | [README.md](README.md) and [logs/results.json](logs/results.json) in this directory |
| Options | A. Celery 5.7 with Kombu's Redis transport against Valkey 8.1. B. PostgreSQL-only runner with `FOR UPDATE SKIP LOCKED` and leases |

## Context

ADM-013 and NFR-014 require job health. SEC-008 requires bounded queues, retries and timeouts. WP-015 defines durable job semantics. The backlog asks for Celery/Valkey, and DEC-033 requires a decision on the runner before its use.

## Decision (recommended to the PO)

Adopt **option B, the PostgreSQL-only runner, as the default for v0.1 background jobs**, subject to WP-015 durable job design. Do not add Celery, Kombu, Valkey or any other broker to the product now.

Reasons, from the measurements in the README:

1. **No new production dependency or service.** Option A adds Celery, Kombu, billiard, vine, a Redis-protocol client and a Valkey container to the image, Compose and release manifest. Option B uses the PostgreSQL service and driver that the product already runs.
2. **Same redelivery semantics.** A killed worker's job is redelivered after its lease (18.0 s at a 10 s lease). Celery needs `acks_late`, a tuned restore sweep to reach 23.5 s, and loses the job without `acks_late` (control).
3. **Transactional enqueue.** A job can be written in the same transaction as the business change. Option A needs an outbox table to achieve that, which removes its simplicity.
4. **Comparable throughput at this scale**, 616 to 703 jobs/s against 747 to 945 jobs/s for 500 no-op jobs. Neither is a capacity claim.
5. **Bounded queue by construction.** A table can carry a CHECK or a count limit inside the enqueue transaction. Celery's Redis transport has no bound, so one must be added around it.

## Consequences

- Option B needs its own tests: lease expiry, duplicate execution after a lost acknowledgement, dead letter, backoff, and a database outage. WP-015 owns these.
- If a later requirement needs fan-out, throughput far above the measured range, or a broker-side scheduler, option A must be reopened. It then needs: `acks_late`, `unacked_restore_interval=1`, `unacked_restore_throttle=1`, an atomic producer-side bound, idempotent tasks, the `redis` client, and a PO-approved service entry for Valkey 8.1 or later.
- Kombu 5.7 has no native Valkey transport. Any Valkey use goes through the Redis transport and must be re-verified on each Kombu release.
- The Celery root warning and the single-host setup are test conditions, not product settings.

## Open items for the PO

1. Accept option B as the direction for WP-015, or keep option A open pending a throughput requirement.
2. Confirm that the PostgreSQL runner's correctness claims are tested in WP-015 rather than in this stream.
3. Allocate the ADR number and the DEC entry. This draft does not allocate either.
4. Run the evidence on Windows and WSL if the PO requires both platforms for the record.
