#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# F-006 guard test (COORD-20261214-PO-004; prerequisites per PO-005; F-009 per PO-006). Proves that replay.sh refuses unsafe runs
# BEFORE it creates or removes any Docker resource or file. Does not run the probes.
# Usage: replay-guard-test.sh <evidence-dir> <empty-work-dir-outside-checkout>
# Creates only a labelled decoy volume + stopped container with a unique name, and removes
# exactly those decoys (by ID) at the end after proving they survived every refusal.
set -u
EV=$(cd "$1" && pwd -P); W=$2
[ -d "$W" ] && [ -z "$(ls -A "$W")" ] || { echo "work dir must exist and be empty"; exit 2; }
W=$(cd "$W" && pwd -P)
R="$EV/replay.sh"; fail=0
# Occupied-project checks call the preflight library directly: since F-009 a real run cannot be
# pointed at a chosen project name. The library only runs read-only inventory queries.
expect_lib_refusal(){ # name, expected-substring, project
  local out rc; out=$(bash -c '. "$1"; check_project_unused "$2"' _ "$EV/replay-lib.sh" "$3" 2>&1); rc=$?
  if [ "$rc" -eq 64 ] && grep -q -- "$2" <<<"$out"; then echo "PASS $1 (exit=$rc): $out"
  else echo "FAIL $1 (exit=$rc, wanted 64 + '$2'): $out"; fail=1; fi
}
DECOY="aegisprobe-guardtest-$(date +%s)-$$"
expect_refusal(){ # name, expected-substring, env..., -- args...
  local name=$1 want=$2; shift 2; local envs=(); while [ "$1" != -- ]; do envs+=("$1"); shift; done; shift
  local out rc; out=$(env "${envs[@]}" bash "$R" "$@" 2>&1); rc=$?
  if [ "$rc" -eq 64 ] && grep -q -- "$want" <<<"$out"; then echo "PASS $name (exit=$rc): $out"
  else echo "FAIL $name (exit=$rc, wanted 64 + '$want'): $out"; fail=1; fi
}
echo "decoy project: $DECOY"
VOL=$(docker volume create --label "com.docker.compose.project=$DECOY" "${DECOY}_data")
CID=$(docker create --label "com.docker.compose.project=$DECOY" --name "${DECOY}-c" --network none busybox:latest true 2>/dev/null \
      || docker create --label "com.docker.compose.project=$DECOY" --name "${DECOY}-c" --network none python:3.14-slim true)
echo "decoy volume=$VOL container=${CID:0:12}"
mkdir -p "$W/nonempty" && echo keep > "$W/nonempty/sentinel"
# The F-008 prerequisite check needs NODE26_BIN. Every case here refuses before Node is used, so
# non-executing stubs suffice when no real Node 26 directory is supplied.
if [ -z "${NODE26_BIN:-}" ]; then
  mkdir -p "$W/node-stub"; for t in node npm; do printf '#!/bin/sh\nexit 99\n' > "$W/node-stub/$t"; chmod +x "$W/node-stub/$t"; done
  export NODE26_BIN="$W/node-stub"
fi

expect_refusal no-disposable-flag "AEGIS_PROBE_DISPOSABLE=1" -- "$EV" "$W/s1" "$W/l1"
expect_lib_refusal existing-project-resources "existing container" "$DECOY"
VDECOY="${DECOY}-vonly"; VOL2=$(docker volume create --label "com.docker.compose.project=$VDECOY" "${VDECOY}_data")
expect_lib_refusal existing-project-volume-only "existing volume" "$VDECOY"
expect_lib_refusal bad-project-name "must match" "aegis_prod"
expect_refusal project-override-refused "AEGIS_PROBE_PROJECT is not supported" AEGIS_PROBE_DISPOSABLE=1 AEGIS_PROBE_PROJECT="$DECOY" -- "$EV" "$W/s3" "$W/l3"
expect_refusal compose-project-env-refused "unset COMPOSE_PROJECT_NAME" AEGIS_PROBE_DISPOSABLE=1 COMPOSE_PROJECT_NAME="$DECOY" -- "$EV" "$W/s3b" "$W/l3b"
expect_refusal nonempty-scratch "not empty" AEGIS_PROBE_DISPOSABLE=1 -- "$EV" "$W/nonempty" "$W/l4"
expect_refusal scratch-in-checkout "inside the checkout" AEGIS_PROBE_DISPOSABLE=1 -- "$EV" "$EV/scratch" "$W/l5"
expect_refusal scratch-is-home "unsafe path" AEGIS_PROBE_DISPOSABLE=1 -- "$EV" "$HOME" "$W/l6"
ln -s "$W/nonempty" "$W/link"
expect_refusal scratch-symlink "is a symlink" AEGIS_PROBE_DISPOSABLE=1 -- "$EV" "$W/link" "$W/l7"
expect_refusal same-scratch-and-log "must differ" AEGIS_PROBE_DISPOSABLE=1 -- "$EV" "$W/same" "$W/same"

# Nothing was created or destroyed by the refused runs.
docker volume inspect "$VOL2" >/dev/null 2>&1 && echo "PASS volume-only decoy survived" || { echo "FAIL volume-only decoy gone"; fail=1; }
docker volume inspect "$VOL" >/dev/null 2>&1 && echo "PASS decoy volume survived" || { echo "FAIL decoy volume gone"; fail=1; }
docker container inspect "$CID" >/dev/null 2>&1 && echo "PASS decoy container survived" || { echo "FAIL decoy container gone"; fail=1; }
[ -f "$W/nonempty/sentinel" ] && echo "PASS sentinel file survived" || { echo "FAIL sentinel gone"; fail=1; }
left=$(find "$W" -mindepth 1 -maxdepth 1 ! -name nonempty ! -name link ! -name node-stub -printf '%f ')
[ -z "$left" ] && echo "PASS no scratch/log dirs created" || { echo "FAIL created: $left"; fail=1; }
[ ! -e "$EV/scratch" ] && echo "PASS nothing created in checkout" || { echo "FAIL checkout scratch created"; fail=1; }

docker rm "$CID" >/dev/null && docker volume rm "$VOL" "$VOL2" >/dev/null && echo "decoys removed by ID"
[ "$fail" -eq 0 ] && echo "RESULT: PASS" || echo "RESULT: FAIL"
exit "$fail"
