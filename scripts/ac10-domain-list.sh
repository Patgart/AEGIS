#!/usr/bin/env bash
# Proposed AC-10 domain-list measurement (WP-007, Developer 1 runtime and query evidence).
#
# Starts an isolated Compose project on host loopback, seeds synthetic tenants and
# domains, then records for one revision:
#   - host, engine and dataset (tenants x domains per tenant)
#   - p50/p95/p99 latency, throughput and error rate of signed-in cursor walks over
#     GET /api/v1/tenants/{tenant}/domains (scripts/perf/domain_list_load.py)
#   - the query plan of the first and a deep page, as the runtime role with tenant
#     context, so the RLS predicate and index use are visible
# Thresholds are NOT judged: AC-10 needs the approved reference host and signed-off
# thresholds (DR-001). The plan query mirrors app/domains/service.py list_domains. This only produces the proposed, reproducible measurement.
#
# Knobs (environment): AC10_TENANTS (20), AC10_DOMAINS (2000 per tenant),
# AC10_CONCURRENCY (8), AC10_DURATION (30 s), AC10_PAGE_SIZE (50),
# AEGIS_API_PORT (8020), AC10_OUT (output directory), KEEP_STACK=1 to keep it.
# The project name is generated per run (aegis-ac10-<random>) and printed.
# All data is synthetic (*.ac10.example). The stack and its volume are removed
# afterwards.
set -euo pipefail
cd "$(dirname "$0")/.."

unset COMPOSE_FILE COMPOSE_PROFILES
export AEGIS_API_PORT="${AEGIS_API_PORT:-8020}"
export AEGIS_API_BIND_ADDRESS=127.0.0.1
source scripts/lib/compose-project.sh
# Always a fresh project with no existing resources: cleanup removes volumes, so it
# must only ever see what this run created (PO-018). No environment override.
PROJECT="$(reserve_compose_project aegis-ac10)"
COMPOSE=(docker compose -p "$PROJECT" -f compose.yaml)
API="http://127.0.0.1:$AEGIS_API_PORT"
export AEGIS_PUBLIC_ORIGIN="$API"  # sign-in checks Origin against it
TENANTS="${AC10_TENANTS:-20}"
DOMAINS="${AC10_DOMAINS:-2000}"
OUT="${AC10_OUT:-$(mktemp -d /tmp/aegis-ac10.XXXXXX)}"
mkdir -p "$OUT"

cleanup() {
  if [[ "${KEEP_STACK:-0}" != "1" ]]; then
    "${COMPOSE[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
  else
    echo "stack kept: docker compose -p $PROJECT -f compose.yaml down --volumes"
  fi
}
trap cleanup EXIT
psql_su() { "${COMPOSE[@]}" exec -T -u postgres postgres psql -U postgres -d aegis -v ON_ERROR_STOP=1 "$@"; }

echo "== environment"
{
  echo "revision: $(git rev-parse HEAD)$(git diff --quiet HEAD -- backend scripts compose.yaml || echo ' (dirty)')"
  echo "host: $(uname -srm), $(nproc) CPUs, $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo)"
  echo "cpu: $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2- | sed 's/^ //')"
  docker version --format 'docker: Engine {{.Server.Version}}'
  echo "dataset: $TENANTS tenants x $DOMAINS domains (+1 measured tenant with $DOMAINS)"
  echo "workload: concurrency ${AC10_CONCURRENCY:-8}, ${AC10_DURATION:-30}s, page size ${AC10_PAGE_SIZE:-50}"
} | tee "$OUT/environment.txt"

echo "== start isolated stack ($PROJECT on 127.0.0.1:$AEGIS_API_PORT)"
scripts/generate-dev-secrets.sh
if [[ -n "${AEGIS_BUILD_CA_FILE:-}" ]]; then
  docker build -q --secret "id=build_ca,src=$AEGIS_BUILD_CA_FILE" \
    --build-context frontend=frontend -t aegis-backend:local backend >/dev/null
else
  "${COMPOSE[@]}" build
fi
"${COMPOSE[@]}" up -d --wait --wait-timeout 180 postgres api
bind="$("${COMPOSE[@]}" port api 8000)"
[[ "$bind" == 127.0.0.1:* ]] || { echo "API bound to $bind, refusing to continue" >&2; exit 1; }

echo "== seed synthetic data"
pw="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
printf '%s\n' "$pw" | "${COMPOSE[@]}" run --rm -T --no-deps api python -m app.cli bootstrap --login ac10-admin >/dev/null
tenant_out="$(printf '%s\n' "$pw" | "${COMPOSE[@]}" run --rm -T --no-deps api python -m app.cli create-tenant --as ac10-admin --name 'AC-10 measured' --admin ac10-admin)"
tenant="$(grep -oE '[0-9a-f-]{36}' <<<"$tenant_out" | head -n 1)"
[[ -n "$tenant" ]] || { echo "tenant creation failed" >&2; exit 1; }
# Superuser seeding bypasses RLS on purpose: it is test data, not an application path.
psql_su -q -v tenant="$tenant" -v tenants="$TENANTS" -v domains="$DOMAINS" <<'SQL'
INSERT INTO aegis.tenants (id, name)
  SELECT gen_random_uuid(), 'AC-10 noise ' || g FROM generate_series(1, :tenants) g;
INSERT INTO aegis.domains (id, tenant_id, name, display_name)
  SELECT gen_random_uuid(), t.id, n, n
  FROM aegis.tenants t
  CROSS JOIN LATERAL (
    SELECT 'd' || lpad(g::text, 6, '0') || '.t' || left(t.id::text, 8) || '.ac10.example' AS n
    FROM generate_series(1, :domains) g) s
  WHERE t.name LIKE 'AC-10 noise %' OR t.id = :'tenant';
ANALYZE aegis.tenants;
ANALYZE aegis.domains;
SQL
psql_su -tAc "SELECT 'domains seeded: ' || count(*) || ' across ' || count(DISTINCT tenant_id) || ' tenants' FROM aegis.domains" | tee -a "$OUT/environment.txt"

echo "== warm-up and measurement"
AEGIS_PERF_PASSWORD="$pw" python3 scripts/perf/domain_list_load.py --base-url "$API" \
  --login ac10-admin --tenant "$tenant" --concurrency 2 --duration 5 >/dev/null || true
status=0
AEGIS_PERF_PASSWORD="$pw" python3 scripts/perf/domain_list_load.py --base-url "$API" \
  --login ac10-admin --tenant "$tenant" --concurrency "${AC10_CONCURRENCY:-8}" \
  --duration "${AC10_DURATION:-30}" --page-size "${AC10_PAGE_SIZE:-50}" \
  | tee "$OUT/result.json" || status=$?

echo "== query plans (runtime role, tenant context)"
deep="$(psql_su -tAc "SELECT name FROM aegis.domains WHERE tenant_id = '$tenant' ORDER BY name OFFSET $((DOMAINS / 2)) LIMIT 1")"
psql_su -v tenant="$tenant" -v deep="$deep" -v lim="$(( ${AC10_PAGE_SIZE:-50} + 1 ))" <<'SQL' | tee "$OUT/plans.txt"
SET ROLE aegis_runtime;
SELECT set_config('aegis.tenant_id', :'tenant', false) IS NOT NULL AS tenant_context_set;
\echo '-- first page'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
  SELECT d.id, d.name, d.display_name, d.status, d.created_at, d.verified_at, c.expires_at
  FROM aegis.domains d LEFT JOIN aegis.domain_challenges c ON c.domain_id = d.id
  WHERE d.name > '' ORDER BY d.name LIMIT :lim;
\echo '-- middle page'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
  SELECT d.id, d.name, d.display_name, d.status, d.created_at, d.verified_at, c.expires_at
  FROM aegis.domains d LEFT JOIN aegis.domain_challenges c ON c.domain_id = d.id
  WHERE d.name > :'deep' ORDER BY d.name LIMIT :lim;
SQL

if "${COMPOSE[@]}" logs --no-color api | grep -qF "$pw"; then
  echo "FAIL password found in API logs" >&2; status=1
fi
echo "== evidence written to $OUT"
exit "$status"
