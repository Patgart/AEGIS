# ADR-0003 queue prototype (throwaway)

Measurement code for [ADR-0003 evidence](../../docs/decisions/ADR-0003-evidence.md). Not application code; not imported or shipped. Synthetic data only.

```bash
prototypes/adr-0003-queue/run.sh [OUT_DIR]          # REPEATS=3 by default; needs Docker and uv
prototypes/adr-0003-queue/cleanup-check.sh [OUT_DIR] # P2-01: success and interrupted runs leave nothing behind
```

`run.sh` refuses a dirty working tree (set `ALLOW_DIRTY=1` for local experiments) and records the exact commit and dirty state in `environment.txt` and in every result file. It starts two containers that only this run owns (pinned PostgreSQL 18 and RabbitMQ 4.2 images, random loopback ports, a per-run label and random throwaway passwords) and runs:

1. a safety self-check (unsafe targets refused, unrelated table and queue survive);
2. the restore-and-resubmission check (P2-05): `bench.py restore-prepare` submits a workload and applies half; `pg_dump` backs up the run's schema without `pending_payload` data; `pg_restore` loads it into a fresh run-owned database; `bench.py restore-verify` parks the byte-less pending intakes, lets 8 concurrent clients resubmit identical bytes while workers run, and requires exactly one requeue and one analytics effect per parked intake;
3. the benchmark scenarios, each with a worker killed after a recorded client acknowledgment.

On exit, including SIGINT and SIGTERM, it removes only the containers with its label together with their anonymous volumes (`docker rm -f -v`), verifies that none of them remain, writes `cleanup.txt` and exits non-zero if cleanup failed. `cleanup-check.sh` proves this against an unrelated container with a named and an anonymous volume, for one completed and one interrupted run.

`bench.py` refuses non-loopback targets and databases with an AEGIS schema (exit 3), works only in a new `bench_<run id>` schema and `bench.<run id>` queue, and drops only those. Its exit status is non-zero when any check fails.

`results/2026-12-11-po024/` holds the run used in the evidence, made from the clean commit named in its `environment.txt`. `results/2026-12-11-rerun/` is the earlier PO-023 run, kept for comparison; its revision line is the base commit, not the measured code.
