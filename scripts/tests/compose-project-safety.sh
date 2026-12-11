#!/usr/bin/env bash
# Regression for PO-018: benchmark cleanup may only remove resources its own run
# created. Needs a Docker engine. Every volume this harness writes or removes is
# created by this run under a fresh name and checked for its owner label first
# (PO-033, scripts/tests/lib/owned-volume.sh).
set -euo pipefail
cd "$(dirname "$0")/../.."
source scripts/lib/compose-project.sh
source scripts/tests/lib/owned-volume.sh

failures=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failures=$((failures + 1)); }

# read_marker NAME: print /d/marker from NAME read-only; never auto-creates a missing volume.
read_marker() {
  volume_exists "$1" || return 0
  docker run --rm --user 0 --entrypoint cat -v "$1:/d:ro" aegis-backend:local /d/marker 2>/dev/null || true
}

stub="$(mktemp -d)"
trap 'remove_owned_volumes || true; rm -rf "$stub"' EXIT

occupied="$(reserve_compose_project aegis-safety)" || { echo "cannot reserve a fixture project" >&2; exit 1; }
create_owned_volume "${occupied}_data" --label "com.docker.compose.project=$occupied" \
  || { echo "cannot create the fixture volume" >&2; exit 1; }

compose_project_in_use "$occupied" && pass "existing labelled volume detected" || fail "existing volume not detected"
compose_project_in_use "${occupied}-other" && fail "unrelated name reported in use" || pass "unused name reported free"

a="$(reserve_compose_project aegis-ac10)"; b="$(reserve_compose_project aegis-ac10)"
[[ "$a" =~ ^aegis-ac10-[0-9a-f]{12}$ && "$a" != "$b" ]] && pass "reserved names are fresh ($a, $b)" || fail "reserved names: $a $b"

# The benchmark must not accept a project name from the environment, and must only
# clean up after it has reserved its own project.
if grep -nE 'AC10_PROJECT|-p "\$\{' scripts/ac10-domain-list.sh; then
  fail "ac10-domain-list.sh takes a project name from the environment"
else
  pass "ac10-domain-list.sh has no project-name override"
fi
grep -q 'PROJECT="$(reserve_compose_project aegis-ac10)"' scripts/ac10-domain-list.sh \
  && pass "ac10-domain-list.sh reserves its project" || fail "ac10-domain-list.sh does not reserve its project"
grep -q 'trap cleanup EXIT' scripts/ac10-domain-list.sh \
  && awk '/reserve_compose_project aegis-ac10/{r=NR} /trap cleanup EXIT/{t=NR} END{exit !(r && t && r < t)}' scripts/ac10-domain-list.sh \
  && pass "cleanup is registered only after the reservation" || fail "cleanup registered before the reservation"

docker volume inspect "${occupied}_data" >/dev/null 2>&1 && pass "pre-existing volume untouched" || fail "pre-existing volume removed"

# Docker inspection fails: no name is reserved, and the benchmark exits before it
# can run any Compose command, cleanup included. A stub docker that fails every
# call records its arguments.
cat > "$stub/docker" <<STUB
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$stub/calls"
exit 1
STUB
chmod +x "$stub/docker"
touch "$stub/calls"
rc=0; got="$(PATH="$stub:$PATH" reserve_compose_project aegis-ac10 2>/dev/null)" || rc=$?
[[ "$rc" != 0 && -z "$got" ]] && pass "failed Docker inspection reserves nothing" || fail "reserved '$got' although Docker inspection failed"
rc=0; PATH="$stub:$PATH" bash -c 'source scripts/lib/compose-project.sh; compose_project_in_use x' || rc=$?
[[ "$rc" == 2 ]] && pass "failed listing reported as error (2), not as unused" || fail "failed listing returned $rc"
: > "$stub/calls"
rc=0; PATH="$stub:$PATH" AC10_OUT="$stub/out" scripts/ac10-domain-list.sh >/dev/null 2>&1 || rc=$?
if [[ "$rc" != 0 ]] && ! grep -qE '(^| )(compose|down|rm|prune)( |$)' "$stub/calls"; then
  pass "benchmark stops before any Compose command or cleanup ($(wc -l < "$stub/calls") inspection calls)"
else
  fail "benchmark exit $rc, Docker calls: $(tr '\n' ';' < "$stub/calls")"
fi
# PO-032: the worker health check reserves its own project the same way, and an
# unrelated project (here under the name its old override defaulted to) keeps its data.
if grep -nE 'AEGIS_WORKER_HEALTH_PROJECT|-p "\$\{' scripts/tests/worker-health.sh; then
  fail "worker-health.sh takes a project name from the environment"
else
  pass "worker-health.sh has no project-name override"
fi
awk '/PROJECT="\$\(reserve_compose_project aegis-worker-health\)"/{r=NR} /trap cleanup EXIT/{t=NR} /down --volumes/{d=d?d:NR} END{exit !(r && t && r < t && r < d)}' scripts/tests/worker-health.sh \
  && pass "worker-health.sh reserves its project before cleanup exists" || fail "worker-health.sh cleanup precedes the reservation"
: > "$stub/calls"
rc=0; PATH="$stub:$PATH" AEGIS_SKIP_BUILD=1 scripts/tests/worker-health.sh >/dev/null 2>&1 || rc=$?
if [[ "$rc" != 0 ]] && ! grep -qE '(^| )(compose|down|rm|prune)( |$)' "$stub/calls"; then
  pass "worker-health.sh stops before any Compose command when Docker cannot be inspected"
else
  fail "worker-health.sh exit $rc, Docker calls: $(tr '\n' ';' < "$stub/calls")"
fi

# PO-033: the harness itself never writes to or removes a volume it did not create.
# A volume with the harness's next name that already exists without Compose labels
# (here created by this run, seen by a second run with another owner token) is
# invisible to the label-based project check, so the ownership check must refuse it.
foreign="aegis-safety-foreign-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
if create_owned_volume "$foreign" && run_on_owned_volume "$foreign" aegis-backend:local 'echo synthetic-keep > /d/marker'; then
  compose_project_in_use "$foreign" && fail "fixture unexpectedly carries Compose labels" \
    || pass "unlabelled volume is invisible to the Compose label check"
  other=(env OWNED_VOLUME_TOKEN="other-$OWNED_VOLUME_TOKEN" bash -c '
    set -u; source scripts/tests/lib/owned-volume.sh
    create_owned_volume "$1" && exit 11
    run_on_owned_volume "$1" aegis-backend:local "echo overwritten > /d/marker" && exit 12
    remove_owned_volume "$1" && exit 13
    exit 0' _ "$foreign")
  rc=0; "${other[@]}" 2>/dev/null || rc=$?
  [[ "$rc" == 0 ]] && pass "existing unlabelled volume refused for create, write and removal" \
    || fail "second run touched the existing volume (exit $rc)"
  kept="$(read_marker "$foreign")"
  [[ "$kept" == "synthetic-keep" ]] && pass "existing unlabelled volume and its data survived" \
    || fail "existing volume data: '$kept'"
else
  fail "cannot create the unlabelled fixture volume"
fi

# Docker inspection fails: the helpers neither create, mount nor remove anything.
: > "$stub/calls"
rc=0; PATH="$stub:$PATH" OWNED_VOLUME_TOKEN="$OWNED_VOLUME_TOKEN" bash -c '
  source scripts/tests/lib/owned-volume.sh
  create_owned_volume "$1" && exit 11
  run_on_owned_volume "$1" aegis-backend:local "true" && exit 12
  remove_owned_volume "$1" && exit 13
  OWNED_VOLUMES=("$1"); remove_owned_volumes && exit 14
  exit 0' _ "${occupied}_data" 2>/dev/null || rc=$?
if [[ "$rc" == 0 ]] && ! grep -qE '^(volume (create|rm)|run)( |$)' "$stub/calls"; then
  pass "inspection errors prevent every volume write and removal ($(wc -l < "$stub/calls") inspection calls)"
else
  fail "helpers exit $rc with failing Docker, calls: $(tr '\n' ';' < "$stub/calls")"
fi
docker volume inspect "${occupied}_data" >/dev/null 2>&1 && pass "fixture volume survived failed inspection" \
  || fail "fixture volume removed"

if [[ "${AEGIS_SAFETY_RUN_WORKER_HEALTH:-0}" == "1" ]]; then
  # A fresh, reserved project stands in for unrelated data. The worker health check
  # is pointed at it through every former override and must leave it intact.
  if ! victim="$(reserve_compose_project aegis-worker-health-keep)"; then
    fail "cannot reserve the unrelated project"
  elif ! create_owned_volume "${victim}_postgres-data" --label "com.docker.compose.project=$victim" \
      || ! run_on_owned_volume "${victim}_postgres-data" aegis-backend:local 'echo synthetic-keep > /d/marker'; then
    fail "cannot prepare the unrelated project volume"
  else
    if AEGIS_WORKER_HEALTH_PROJECT="$victim" COMPOSE_PROJECT_NAME="$victim" AEGIS_SKIP_BUILD=1 \
        scripts/tests/worker-health.sh; then
      pass "worker-health.sh passed with an unrelated project present"
    else
      fail "worker-health.sh failed"
    fi
    kept="$(read_marker "${victim}_postgres-data")"
    [[ "$kept" == "synthetic-keep" ]] && pass "unrelated project volume and its data survived" || fail "unrelated volume data: '$kept'"
  fi
fi
exit "$failures"
