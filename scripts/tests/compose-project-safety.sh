#!/usr/bin/env bash
# Regression for PO-018: benchmark cleanup may only remove resources its own run
# created. Needs a Docker engine; creates and removes one labelled volume.
set -euo pipefail
cd "$(dirname "$0")/../.."
source scripts/lib/compose-project.sh

failures=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failures=$((failures + 1)); }

occupied="aegis-safety-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
docker volume create --label "com.docker.compose.project=$occupied" "${occupied}_data" >/dev/null
trap 'docker volume rm -f "${occupied}_data" >/dev/null 2>&1 || true' EXIT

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
stub="$(mktemp -d)"
trap 'docker volume rm -f "${occupied}_data" >/dev/null 2>&1 || true; rm -rf "$stub"' EXIT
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
exit "$failures"
