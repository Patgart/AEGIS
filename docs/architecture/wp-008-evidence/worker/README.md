<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-008 worker compatibility evidence (COORD-20261226-PO-015, DEC-033 input)

| Field | Value |
|---|---|
| Stream | WP-008, isolated implementation (DEC-087). Not in the product settings, URLs, `backend/uv.lock`, image, Compose or release manifest |
| Recommendation | See [ADR-draft-worker-runner.md](ADR-draft-worker-runner.md). Decided by the owner on 2026-12-26: PostgreSQL only for v0.1 (DEC-090). Celery and Valkey are not used in the product |
| Date and host | 2026-12-26, DEV cloud container, Linux 6.18 x86_64, Python 3.14.11 (uv 0.13.15 with `uv.lock` in this directory) |
| Disposable services | `valkey/valkey:8.1-alpine` (server 8.1.13, `appendonly yes`, no RDB) on 127.0.0.1:6390; `postgres:18-alpine` on 127.0.0.1:5439. Synthetic payloads only |
| Reproduce | `uv run --frozen python run_evidence.py [versions audit redelivery pgredelivery broker bounded throughput pgthroughput]`. Raw output: [logs/results.json](logs/results.json), [logs/run-2.log](logs/run-2.log), worker logs in `logs/` |
| Not run here | Windows platform (the stream asks for both platforms: CI or the PO must run `run_evidence.py` on Windows/WSL). Docker Hub 429 limits did not occur in this session |

## 1. Versions, licences and known vulnerabilities

| Package | Version | Licence (metadata) |
|---|---|---|
| celery | 5.7.0 | BSD-3-Clause |
| kombu | 5.7.0 | BSD-3-Clause |
| billiard | 4.3.2 | BSD |
| vine | 5.1.0 | BSD |
| redis (client used by Kombu's Redis transport) | 8.2.1 | MIT |
| valkey (valkey-py client, not used by Kombu) | 6.2.0 | MIT |
| psutil (evidence only) | 7.2.2 | BSD-3-Clause |
| psycopg, psycopg-binary (evidence only: PostgreSQL runner) | 3.3.11 | LGPL-3.0-only (already in the product) |

- `pip-audit` 2.10.1 against the 21 locked packages: **no known vulnerabilities** (exit 0, [pip-audit.json](logs/pip-audit.json)). The advisory source is the PyPI index, not an independent OSV run, so the result is a point-in-time check.
- Kombu 5.7.0 has **no native Valkey transport**: `kombu.transport` lists `redis`, `rediss` and `sentinel` only. `celery[valkey]` does not exist for 5.7.0. Celery therefore reaches Valkey through the Redis transport and the `redis` client. This is wire compatible in these tests, not a Valkey-specific integration.

## 2. Results

Each scenario ran against the disposable Valkey or PostgreSQL container with one prefork worker (`--concurrency=1`, `prefetch=1`).

| Scenario | Result | Meaning |
|---|---|---|
| Worker process group killed with SIGKILL during an 8 s job, `acks_late` on, Kombu default restore sweep | Job **redelivered**: attempts 2, done 1, **108.4 s** from kill to completion (visibility timeout 15 s) | At-least-once delivery holds. Default recovery is slow (about 100 s sweep, see §3) |
| Same, with `unacked_restore_interval=1` and `unacked_restore_throttle=1` | Redelivered: attempts 2, done 1, **23.5 s** | Tuning the sweep is required for any sub-minute recovery target |
| Same, `acks_late` off (control) | **Lost**: attempts 1, done 0 after 120 s | The message is acknowledged before it runs. A crash loses the job |
| PostgreSQL-only runner, `FOR UPDATE SKIP LOCKED` claim with a 10 s lease, same kill | Redelivered: attempts 2, done 1, **18.0 s** | Same delivery semantics; recovery bounded by the lease |
| Valkey stopped for the duration of a publish (`docker stop`, then start) | Publish during outage raised kombu `OperationalError` after **0.6 s** (retry policy 2 retries). The job was **not** queued, and the producer must treat this as a failed enqueue. Five jobs before the outage and five after the restart all completed, 0 duplicate done markers | No silent loss on the producer side, and the worker reconnects after restart with AOF on |
| Bounded queue | Kombu/Redis transport has **no queue length limit**: 10,000 messages accepted, queue length 10,000. Producer-side check (`LLEN` before publish, limit 1,000): 1,000 accepted, 2,000 refused | A bound has to be implemented in the product. The message envelope costs about **3.6 KB per message** for a 1 KiB payload (`used_memory` delta over 10,000 messages) |
| Throughput, 500 no-op jobs, Celery | Run 1: 944.7 jobs/s (0.53 s). Run 2 (final): 746.7 jobs/s (0.67 s) | Small sample, one worker, local network |
| Throughput, 500 no-op jobs, PostgreSQL runner | Run 1: 703.4 jobs/s. Run 2 (final): 615.7 jobs/s (0.81 s) | Same order as Celery at this scale. Not a capacity test |
| Worker memory (Celery prefork tree, peak RSS during throughput) | **111 MiB** (run 2) | Single worker and one child |

Raw values: [logs/results.json](logs/results.json). Each scenario ran once except throughput (two runs, both listed).

## 3. Findings

1. **Default Celery recovery is about 100 s.** Kombu's async restore sweep runs every `unacked_restore_interval × unacked_restore_throttle` = 10 × 10 s. The 90 s first attempt in this session missed the restore; the value was confirmed from the Kombu source and by a 200 s wait. Both values are Kombu transport options (`broker_transport_options`), and the tuned setting gives 23.5 s here.
2. **`acks_late` is mandatory for at-least-once.** With it off, a killed worker loses the job silently (control scenario).
3. **Celery has no queue bound.** A producer-side check is needed, and it must be atomic with the enqueue to be exact. This test used a non-atomic check, which is sufficient only for a single producer.
4. **Broker outage is visible to the producer but not to the queue.** The job is refused, so the web request must return a failure and the user must retry. No job is queued while the broker is down.
5. **The PostgreSQL-only runner matched redelivery semantics** and needs no broker service. Its enqueue can share the transaction with the business write, which Celery cannot do without an outbox.
6. The runner here is **evidence code only**. A product runner needs the WP-015 durable job design (retries, backoff, dead letter, operator status) and is not covered by these numbers.

## 4. Limits of this evidence

- Single host, single worker, single broker node, no TLS, no Valkey cluster or replication, no authentication on the test broker.
- Celery ran as root inside the container (Celery printed a security warning and continued). The product image runs as a non-root user, so the root warning does not affect the result.
- Throughput samples are 500 jobs. They are not a capacity or latency claim.
- The PostgreSQL runner was not tested with a database outage (the `pgredelivery` scenario runs against a healthy database).
- Windows and WSL runs are not in this directory yet.

## 5. PO-019 additions (F-126): Beat and PostgreSQL runner gaps

Raw: [logs/po019.json](logs/po019.json), scenario script [po019.py](po019.py), runner [pg_runner.py](pg_runner.py) (renewal and fencing switches, reconnect loop). Linux amd64 only here; the CI job `wp008-telemetry` runs the telemetry tests on amd64 and arm64, the evidence does not yet run on arm64.

| Scenario | Result | Meaning |
|---|---|---|
| Celery Beat, 2 s schedule, one scheduler | 7 runs in 15 s; 0 while no scheduler runs for 10 s | Beat does not backfill missed ticks |
| Two Beat schedulers at once (no leader election) | 14 runs in 15 s | Duplicate enqueue. One scheduler must be enforced outside Beat |
| PostgreSQL runner, lease 2 s, job 6 s, two runners, no renewal, no fencing | 2 attempts, 2 committed completions | Duplicate execution and duplicate commit |
| Same, fencing only | 5 attempts, 0 committed completions | Livelock: each claim expires before the job ends, so nothing commits |
| Same, renewal and fencing | 1 attempt, 1 committed completion | The required combination |
| Two competing runners, 300 short jobs, renewal and fencing | 300 completions, each committed once, max 1 attempt | Exactly-once commit with competing workers |
| Enforced queue limit in the enqueue transaction (advisory lock, count, insert) | 1,000 accepted, 2,000 refused of 3,000 | The bound holds inside PostgreSQL |
| PostgreSQL stopped during an enqueue, then started | Enqueue refused in under 0.1 s; all rows done after restart | The first runner version exited on connection loss and did not recover. The reconnect loop fixed it |

Not done: Beat scheduling for the PostgreSQL runner (no scheduler built; a single-leader lock with a schedule table would be needed and is not measured), the runner under a database outage with a job in flight, and the same matrix on arm64.

## 6. PO-020 additions (F-126): database outage with a job in flight, and arm64

| Scenario | Result | Meaning |
|---|---|---|
| PostgreSQL stopped 1 s after a 6 s job starts, restarted after 8 s (lease 3 s, renewal and fencing on) | Side-effect starts 2, committed completions 1, row attempts 2, reconnects 7, restart to completion 6.0 s | At-least-once execution: the first attempt ran to the end while the database was down, its completion write failed, and the job ran again after the lease expired. Exactly one commit. The first attempt's side effect cannot be undone by the runner, so job handlers must be idempotent |

**Both platforms (CI run [51964679780](https://github.com/Patgart/AEGIS/actions/runs/51964679780), commit d7cbe41).** This DEV container is amd64 only, so the record comes from the disposable CI job `wp008-worker-evidence` on ubuntu-24.04 (x86_64) and ubuntu-24.04-arm (aarch64), with Python 3.14.10 and 3.14.11, Valkey 8.1.13 and PostgreSQL 18. Both platforms agree on every correctness result:

| Result | amd64 | arm64 |
|---|---|---|
| Celery redelivery, default sweep | 108.4 s, attempts 2, done 1 | 108.5 s, attempts 2, done 1 |
| Celery redelivery, tuned sweep and acks off | in `results.json` of the run artifact (not transcribed here) | same |
| PostgreSQL runner redelivery (lease 10 s) | 18.0 s | 18.1 s |
| Valkey outage: publish refused, jobs after restart, duplicates | 0.6 s, all done, 0 | 0.6 s, all done, 0 |
| Bounded queue (producer check): accepted of 3,000 | 1,000 | 1,000 |
| Celery throughput, 500 jobs (jobs/s) | 865 | 608 |
| PostgreSQL runner throughput, 500 jobs (jobs/s) | 117 | 130 |
| Beat, one scheduler / none / two | 7 / 0 / 14 runs in 15 s | 7 / 0 / 14 |
| PO-019 lease matrix, competing runners, outage, queue limit | as §5 | as §5, all pass |

The PostgreSQL runner was 4 to 7 times slower than Celery on CI at 500 jobs. Its claim loop polls every 0.05 s when idle, commits each job separately and round-trips for every state change. That cost is a finding for PO-021: the production runner must batch claims and wake on notification, and it must be measured again. The correctness results are not affected.

The CI job is removed after this record (DEC-090 is decided; the runner tests replace it). Reproduce commands use digests: `valkey/valkey@sha256:082126f460d612af52b7266ca1b20e870a2f03487c680fabd1d6c053f6d2d6b1` and `postgres@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5`.
