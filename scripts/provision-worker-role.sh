#!/usr/bin/env bash
# Add the report worker role (WP-008-08) to an existing AEGIS database.
#
#   AEGIS_COMPOSE_PROJECT=aegis scripts/provision-worker-role.sh
#
# New volumes get the role on first initialization (deploy/postgres/initdb). Volumes
# created before WP-008-08 need this once before migrating to revision 0008; the
# migration refuses to run without the role. Safe to repeat: an existing role only
# gets its password reset from ./secrets/aegis_db_worker_password.
set -euo pipefail
cd "$(dirname "$0")/.."
project="${AEGIS_COMPOSE_PROJECT:-aegis}"
COMPOSE=(docker compose -p "$project" -f compose.yaml)
scripts/generate-dev-secrets.sh >/dev/null
# Recreate PostgreSQL only if it does not have the worker secret mounted yet (Compose
# mounts secrets at container creation). The data volume is kept.
"${COMPOSE[@]}" up -d --wait --wait-timeout 120 postgres
"${COMPOSE[@]}" exec -T -u postgres postgres test -s /run/secrets/aegis_db_worker_password \
  || "${COMPOSE[@]}" up -d --force-recreate --wait --wait-timeout 120 postgres
"${COMPOSE[@]}" exec -T -u postgres postgres psql --no-psqlrc -q -X -U postgres -d aegis \
  -v db_name=aegis -v worker_role=aegis_worker \
  -v worker_password_file=/run/secrets/aegis_db_worker_password \
  -f /docker-entrypoint-initdb.d/provision-worker-role.psql >/dev/null
echo "provision-worker-role: aegis_worker is provisioned in project $project"
