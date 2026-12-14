#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# F-008 regression test (COORD-20261214-PO-005). Proves that replay.sh refuses (exit 64) when a
# prerequisite check or a Docker inventory command FAILS, before it creates the scratch or log
# directory and before any mutating command. Uses a Docker test double that never touches a real
# daemon: it answers only read-only queries and logs every call; any other call is recorded as
# UNEXPECTED and fails. No real Docker, network or Node is used.
# Usage: replay-preflight-test.sh <evidence-dir> <empty-work-dir-outside-checkout>
set -u
EV=$(cd "$1" && pwd -P); W=$2
[ -d "$W" ] && [ -z "$(ls -A "$W")" ] || { echo "work dir must exist and be empty"; exit 2; }
W=$(cd "$W" && pwd -P)
R="$EV/replay.sh"; fail=0
FAKE="$W/fakebin"; mkdir -p "$FAKE"; CALLS="$W/docker-calls.log"; : > "$CALLS"

cat > "$FAKE/docker" <<'EOF'
#!/usr/bin/env bash
# Docker test double. FAKE_DOCKER_FAIL selects which read-only query fails.
echo "docker $*" >> "$FAKE_DOCKER_CALLS"
f=${FAKE_DOCKER_FAIL:-}
case "$1 ${2:-}" in
  "info "*)            [ "$f" = info ] && { echo "Cannot connect to the Docker daemon" >&2; exit 1; }; echo 29.9.3 ;;
  "compose version")   [ "$f" = compose ] && { echo "docker: 'compose' is not a docker command" >&2; exit 1; }; echo "Docker Compose version v5" ;;
  "ps "*)              [ "$f" = container ] && { echo "permission denied while trying to connect" >&2; exit 1; }; exit 0 ;;
  "volume ls")         [ "$f" = volume ] && { echo "error during connect: volume ls" >&2; exit 1; }; exit 0 ;;
  "network ls")        [ "$f" = network ] && { echo "error during connect: network ls" >&2; exit 125; }; exit 0 ;;
  *)                   echo "UNEXPECTED docker $*" >> "$FAKE_DOCKER_CALLS"; exit 99 ;;
esac
EOF
for t in uv pip curl node npm; do printf '#!/bin/sh\necho "UNEXPECTED %s $*" >> "$FAKE_DOCKER_CALLS"; exit 99\n' "$t" > "$FAKE/$t"; done
chmod +x "$FAKE"/*
NOFAKE="$W/nodocker"; mkdir -p "$NOFAKE"; for t in uv pip curl; do cp "$FAKE/$t" "$NOFAKE/"; done
# System tools without any real docker binary, so the test can never reach a real daemon.
BASE="$W/sysbin"; mkdir -p "$BASE"
for d in /usr/local/bin /usr/bin /bin; do for f in "$d"/*; do
  b=$(basename "$f"); case "$b" in docker|docker-*|dockerd|containerd*) continue;; esac
  [ -e "$BASE/$b" ] || ln -s "$f" "$BASE/$b"; done; done
BASEPATH="$BASE"

case_run(){ # name, expected refusal substring, path, fail-mode, node-bin
  local name=$1 want=$2 path=$3 mode=$4 node=$5 n=$(( ++i )) out rc
  local s="$W/scratch-$n" l="$W/logs-$n"
  echo "### case $name" >> "$CALLS"
  out=$(env -i HOME="$HOME" PATH="$path" FAKE_DOCKER_CALLS="$CALLS" FAKE_DOCKER_FAIL="$mode" \
        AEGIS_PROBE_DISPOSABLE=1 NODE26_BIN="$node" bash "$R" "$EV" "$s" "$l" 2>&1); rc=$?
  if [ "$rc" -eq 64 ] && grep -q -- "$want" <<<"$out" && [ ! -e "$s" ] && [ ! -e "$l" ]; then
    echo "PASS $name (exit=$rc, no scratch/log created): $out"
  else
    echo "FAIL $name (exit=$rc, scratch exists: $([ -e "$s" ] && echo yes || echo no)): $out"; fail=1
  fi
}
i=0
case_run container-inventory-fails "docker container inventory failed" "$FAKE:$BASEPATH" container "$FAKE"
case_run volume-inventory-fails    "docker volume inventory failed"    "$FAKE:$BASEPATH" volume    "$FAKE"
case_run network-inventory-fails   "docker network inventory failed"   "$FAKE:$BASEPATH" network   "$FAKE"
case_run daemon-unreachable        "Docker daemon not reachable"       "$FAKE:$BASEPATH" info      "$FAKE"
case_run compose-missing           "docker compose plugin not available" "$FAKE:$BASEPATH" compose "$FAKE"
case_run docker-binary-missing     "required tool not found: docker"   "$NOFAKE:$BASEPATH" ""      "$FAKE"
case_run node26-bin-unset          "NODE26_BIN must name"              "$FAKE:$BASEPATH" ""        ""
case_run node26-bin-invalid        "NODE26_BIN must name"              "$FAKE:$BASEPATH" ""        "$W/no-such-dir"

if grep -q UNEXPECTED "$CALLS"; then echo "FAIL a mutating or unexpected command was invoked:"; grep UNEXPECTED "$CALLS"; fail=1
else echo "PASS only read-only queries were issued (info, compose version, ps, volume ls, network ls)"; fi
echo "--- recorded test-double calls"; cat "$CALLS"
[ "$fail" -eq 0 ] && echo "RESULT: PASS" || echo "RESULT: FAIL"
exit "$fail"
