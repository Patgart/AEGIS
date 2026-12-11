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
exit "$failures"
