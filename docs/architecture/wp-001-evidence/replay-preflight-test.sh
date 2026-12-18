#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# F-008/F-009 regression test (COORD-20261214-PO-005/PO-006). Proves that replay.sh refuses (exit 64) when a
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
  *) if [ "$f" = stop ]; then  # F-009 namespace cases: record the run's project, then stop it
       echo "STOP project=${COMPOSE_PROJECT_NAME:-<unset>} docker $*" >> "$FAKE_DOCKER_CALLS"; kill -TERM "$PPID"; exit 99
     fi
     echo "UNEXPECTED docker $*" >> "$FAKE_DOCKER_CALLS"; exit 99 ;;
esac
EOF
for t in uv pip curl node npm; do
  printf '#!/bin/sh\nif [ "$FAKE_DOCKER_FAIL" = stop ]; then echo "STOP project=${COMPOSE_PROJECT_NAME:-<unset>} %s $*" >> "$FAKE_DOCKER_CALLS"; kill -TERM "$PPID"; exit 99; fi\necho "UNEXPECTED %s $*" >> "$FAKE_DOCKER_CALLS"; exit 99\n' "$t" "$t" > "$FAKE/$t"
done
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

# ---------- F-009: project namespace cannot be chosen or shared ----------
n=$(( ++i )); echo "### case project-override" >> "$CALLS"
out=$(env -i HOME="$HOME" PATH="$FAKE:$BASEPATH" FAKE_DOCKER_CALLS="$CALLS" AEGIS_PROBE_DISPOSABLE=1 NODE26_BIN="$FAKE" \
      AEGIS_PROBE_PROJECT=aegisprobe-shared bash "$R" "$EV" "$W/scratch-$n" "$W/logs-$n" 2>&1); rc=$?
calls=$(sed -n '/^### case project-override$/,$p' "$CALLS" | grep -vc '^###')
if [ "$rc" -eq 64 ] && grep -q "AEGIS_PROBE_PROJECT is not supported" <<<"$out" && [ "$calls" -eq 0 ] && [ ! -e "$W/scratch-$n" ]; then
  echo "PASS project-override (exit=$rc, no Docker call, nothing created): $out"
else echo "FAIL project-override (exit=$rc, docker calls=$calls): $out"; fail=1; fi

# Concurrent and repeated invocations. The double lets the preflight pass on an empty daemon,
# then records the project of the first real call and stops that runner, so nothing mutating
# ever runs. Each invocation must have generated its own project and used only that project.
NS="$W/ns-calls.log"; : > "$NS"
ns_run(){ env -i HOME="$HOME" PATH="$FAKE:$BASEPATH" FAKE_DOCKER_CALLS="$NS" FAKE_DOCKER_FAIL=stop \
          AEGIS_PROBE_DISPOSABLE=1 NODE26_BIN="$FAKE" bash "$R" "$EV" "$W/ns-scratch-$1" "$W/ns-logs-$1" > "$W/ns-out-$1.txt" 2>&1; }
ns_run 1 & p1=$!; ns_run 2 & p2=$!; wait "$p1" "$p2"
for k in 3 4 5 6 7 8 9 10; do ns_run "$k"; done
projects=(); ok=1
for k in 1 2 3 4 5 6 7 8 9 10; do
  pr=$(sed -n 's/^Compose project for this run: //p' "$W/ns-out-$k.txt")
  [[ "$pr" =~ ^aegisprobe-[0-9]+-[0-9]+-[0-9a-f]{16}$ ]] || { echo "FAIL ns-$k: no generated project (got '$pr')"; ok=0; continue; }
  stops=$(grep -c "^STOP project=$pr " "$NS")
  [ "$stops" -eq 1 ] || { echo "FAIL ns-$k: expected exactly one stopped call under $pr, got $stops"; ok=0; }
  projects+=("$pr")
done
uniq=$(printf '%s\n' "${projects[@]}" | sort -u | wc -l)
others=$(grep '^STOP ' "$NS" | grep -vc -F -f <(printf 'project=%s \n' "${projects[@]}"))
if [ "$ok" -eq 1 ] && [ "${#projects[@]}" -eq 10 ] && [ "$uniq" -eq 10 ] && [ "$others" -eq 0 ]; then
  echo "PASS distinct-namespaces: 10 invocations (2 concurrent) generated 10 distinct projects; each used only its own"
  printf '  %s\n' "${projects[@]}"
else echo "FAIL distinct-namespaces: projects=${#projects[@]} unique=$uniq foreign-calls=$others"; fail=1; fi

# Static: every Compose call in the runner is scoped to this run's project (teardown included).
unscoped=$(grep -n 'docker compose' "$R" | grep -v -e 'docker compose -p "\$PROJECT"' -e 'docker compose version' || true)
downs=$(grep -n 'down -v' "$R" | grep -v -e '^[0-9]*: *#' -e '^[0-9]*: *step dc down -v' -e '^[0-9]*:step compose -f .* down -v' || true)
if [ -z "$unscoped" ] && [ -z "$downs" ]; then echo "PASS every Compose call and teardown is scoped with -p \"\$PROJECT\""
else echo "FAIL unscoped Compose calls: $unscoped $downs"; fail=1; fi

if grep -q UNEXPECTED "$CALLS" "$NS"; then echo "FAIL a mutating or unexpected command was invoked:"; grep UNEXPECTED "$CALLS"; fail=1
else echo "PASS only read-only queries were issued (info, compose version, ps, volume ls, network ls)"; fi
echo "--- recorded test-double calls (failure cases)"; cat "$CALLS"
echo "--- recorded test-double calls (namespace cases)"; cat "$NS"
[ "$fail" -eq 0 ] && echo "RESULT: PASS" || echo "RESULT: FAIL"
exit "$fail"
