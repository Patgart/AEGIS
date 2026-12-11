# ADR-0003 queue prototype (throwaway)

Measurement code for [ADR-0003 evidence](../../docs/decisions/ADR-0003-evidence.md). Not application code; not imported or shipped. Synthetic data only.

```bash
docker run -d --name q-pg --cpus 2 --memory 1g -e POSTGRES_PASSWORD=bench-only -p 127.0.0.1:55433:5432 postgres:18-trixie
docker run -d --name q-rmq --cpus 1 --memory 512m -p 127.0.0.1:5673:5672 rabbitmq:4.2-alpine
docker exec q-rmq rabbitmqctl add_user bench bench-only && docker exec q-rmq rabbitmqctl set_permissions -p / bench ".*" ".*" ".*"
PG=postgresql://postgres:bench-only@127.0.0.1:55433/postgres
uv run --no-project --with 'psycopg[binary]' --with pika python bench.py pg --pg "$PG"
uv run --no-project --with 'psycopg[binary]' --with pika python bench.py rabbit --pg "$PG" --amqp amqp://bench:bench-only@127.0.0.1:5673/%2F
# burst scenario: add --reports 20000 --cost 2 --workers 8
docker rm -f q-pg q-rmq
```

The passwords are throwaway values for a loopback-only container. `results/` holds the 2026-12-11 sandbox output.
