# ADR-0003 queue prototype (throwaway)

Measurement code for [ADR-0003 evidence](../../docs/decisions/ADR-0003-evidence.md). Not application code; not imported or shipped. Synthetic data only.

```bash
prototypes/adr-0003-queue/run.sh [OUT_DIR]   # REPEATS=3 by default; needs Docker and uv
```

`run.sh` starts two containers that only this run owns (pinned PostgreSQL 18 and RabbitMQ 4.2 images, random loopback ports, a per-run label and random throwaway passwords). It runs a safety self-check and the benchmark scenarios, then removes only the containers with its label. `bench.py` refuses non-loopback targets and databases with an AEGIS schema (exit 3), works only in a new `bench_<run id>` schema and `bench.<run id>` queue, and drops only those. Its exit status is non-zero when any check fails.

`results/2026-12-11-rerun/` holds the run used in the evidence: environment, self-check and one JSON file per run. The environment file's revision is the base commit; the measured code is the commit that added these results.
