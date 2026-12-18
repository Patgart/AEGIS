#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: demo-against-9e70fc2.sh <evidence-dir-of-a-9e70fc2-checkout> <empty-work-dir> <path-to-replay-preflight-test.sh>
# F-009 pre-fix demonstration against 9e70fc2: two concurrent invocations with the same allowed
# override both pass preflight and enter the run under one Compose project. Uses the same Docker
# test double (stop mode): each runner is stopped at its first post-preflight call.
set -u
EVOLD=$1; W=$2; NEWTEST=$3
# Reuse the double from the new test by running its setup portion: build fakebin + sysbin.
FAKE="$W/fakebin"; mkdir -p "$FAKE"
sed -n "/^cat > \"\$FAKE\/docker\" <<'EOF'/,/^EOF$/p" "$NEWTEST" | sed '1d;$d' > "$FAKE/docker"
printf '#!/bin/sh\necho "STOP project=${COMPOSE_PROJECT_NAME:-<unset>} tool $*" >> "$FAKE_DOCKER_CALLS"; kill -TERM "$PPID"; exit 99\n' > "$FAKE/stub"
for t in uv pip curl node npm; do cp "$FAKE/stub" "$FAKE/$t"; done; chmod +x "$FAKE"/*
BASE="$W/sysbin"; mkdir -p "$BASE"
for d in /usr/local/bin /usr/bin /bin; do for f in "$d"/*; do b=$(basename "$f"); case "$b" in docker|docker-*|dockerd|containerd*) continue;; esac; [ -e "$BASE/$b" ] || ln -s "$f" "$BASE/$b"; done; done
NS="$W/calls.log"; : > "$NS"
run(){ env -i HOME="$HOME" PATH="$FAKE:$BASE" FAKE_DOCKER_CALLS="$NS" FAKE_DOCKER_FAIL=stop AEGIS_PROBE_DISPOSABLE=1 \
  NODE26_BIN="$FAKE" AEGIS_PROBE_PROJECT=aegisprobe-shared bash "$EVOLD/replay.sh" "$EVOLD" "$W/s$1" "$W/l$1" > "$W/out$1.txt" 2>&1; echo "invocation $1 exit=$?"; }
run 1 & a=$!; run 2 & b=$!; wait $a $b
for k in 1 2; do echo "invocation $k: $(grep '^Compose project' "$W/out$k.txt")"; done
echo "--- test-double calls"; cat "$NS"
