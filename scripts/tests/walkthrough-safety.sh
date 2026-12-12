#!/usr/bin/env bash
# PO-036: the synthetic reports walkthrough (scripts/synthetic-reports-walkthrough.sh)
# stops when its project cannot be reserved, publishes the API on loopback only, and
# its normal and recovered cleanup leave unrelated volumes and their data in place.
# Needs a Docker engine and the aegis-backend:local image. Every volume this test
# writes or removes is its own (scripts/tests/lib/owned-volume.sh).
# AEGIS_SAFETY_RUN_WALKTHROUGH=1 also starts and removes two real walkthrough stacks.
set -euo pipefail
cd "$(dirname "$0")/../.."
source scripts/lib/compose-project.sh
source scripts/tests/lib/owned-volume.sh
W=scripts/synthetic-reports-walkthrough.sh

failures=0
# read_marker VOLUME: /d/marker of an existing volume, read-only. A missing volume is
# never mounted, because a mount would create it.
read_marker() {
  volume_exists "$1" || return 0
  docker run --rm --user 0 --entrypoint cat -v "$1:/d:ro" aegis-backend:local /d/marker 2>/dev/null || true
}
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failures=$((failures + 1)); }

scratch="$(mktemp -d)"
trap 'remove_owned_volumes || true; rm -rf "$scratch"' EXIT
real_docker="$(command -v docker)"
mkdir -p "$scratch/bin" "$scratch/tmp"

# Docker wrappers that record their arguments: "broken" fails every call, "busy"
# reports every project name as taken, "record" forwards to the real engine.
stub() {
  cat > "$scratch/bin/docker" <<STUB
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$scratch/calls"
case "$1" in
  broken) exit 1 ;;
  busy) [[ "\$1" == info ]] && exit 0; [[ "\$1 \$2" == "ps -aq" ]] && { echo busy; exit 0; }; exit 0 ;;
  record) exec "$real_docker" "\$@" ;;
esac
STUB
  chmod +x "$scratch/bin/docker"
  : > "$scratch/calls"
}
composed() { grep -qE '^compose( |$)|^(volume rm|rm|run|build) ' "$scratch/calls"; }

# 1. Docker unreachable or the reservation refused: nothing starts, nothing is created.
for mode in broken busy; do
  stub "$mode"
  rc=0; PATH="$scratch/bin:$PATH" TMPDIR="$scratch/tmp" "$W" up >/dev/null 2>&1 || rc=$?
  if [[ "$rc" != 0 ]] && ! composed && [[ -z "$(ls -A "$scratch/tmp")" ]]; then
    pass "up stops before any Compose command or folder when Docker is $mode"
  else
    fail "up with Docker $mode: exit $rc, folders: $(ls -A "$scratch/tmp"), calls: $(tr '\n' ';' < "$scratch/calls")"
  fi
done

# 2. down refuses names that are not walkthrough projects, before any Compose command.
stub record
for name in "" aegis aegis-reports-walkthrough-xyz "aegis-reports-walkthrough-0123456789ab;x"; do
  : > "$scratch/calls"
  rc=0; PATH="$scratch/bin:$PATH" "$W" down "$name" >/dev/null 2>&1 || rc=$?
  [[ "$rc" != 0 ]] && ! composed && pass "down refuses project name '$name'" \
    || fail "down '$name': exit $rc, calls: $(tr '\n' ';' < "$scratch/calls")"
done

# 3. A project with the walkthrough name form but without the walkthrough labels (an
#    existing Compose volume of someone else) is refused for down, cli and dns.
foreign="aegis-reports-walkthrough-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
if create_owned_volume "${foreign}_postgres-data" --label "com.docker.compose.project=$foreign" \
    && run_on_owned_volume "${foreign}_postgres-data" aegis-backend:local 'echo synthetic-keep > /d/marker'; then
  for sub in "down $foreign" "dns abcdefgh12345678"; do
    : > "$scratch/calls"
    rc=0; PATH="$scratch/bin:$PATH" "$W" $sub >/dev/null 2>&1 || rc=$?
    [[ "$rc" != 0 ]] && ! composed && pass "'$sub' refused for an unlabelled project" \
      || fail "'$sub': exit $rc, calls: $(tr '\n' ';' < "$scratch/calls")"
  done
  [[ "$(read_marker "${foreign}_postgres-data")" == synthetic-keep ]] \
    && pass "unlabelled project volume and its data survived" || fail "unlabelled project volume changed"
else
  fail "cannot prepare the unlabelled project volume"
fi

# 4. Failed start-up (PO-037). A wrapper lets the real engine answer but fails
#    `compose up` after arranging what the rollback finds. The rollback may remove the
#    database volume only when its labels prove this run created it.
rollback_stub() {
  cat > "$scratch/bin/docker" <<STUB
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$scratch/calls"
if [[ -f "$scratch/inspect-broken" && "\$1 \$2" =~ ^volume\ (ls|inspect)\$ ]]; then exit 1; fi
if [[ "\$1" == compose && " \$* " == *" up "* ]]; then
  project="\$3"; volume="\${project}_postgres-data"
  case "$1" in
    foreign)  # someone else's volume appears under the reserved name
      "$real_docker" volume create --label "aegis.test.owner=$OWNED_VOLUME_TOKEN" \
        --label "com.docker.compose.project=\$project" "\$volume" >/dev/null
      "$real_docker" run --rm --user 0 --entrypoint sh -v "\$volume:/d" aegis-backend:local \
        -c 'echo synthetic-keep > /d/marker' ;;
    owned)    # this run's own volume, as Compose would create it
      "$real_docker" volume create --label "aegis.test.owner=$OWNED_VOLUME_TOKEN" \
        --label "com.docker.compose.project=\$project" \
        --label "aegis.walkthrough.id=\$AEGIS_WALKTHROUGH_ID" \
        --label "aegis.walkthrough.dns-dir=\$AEGIS_SYNTHETIC_DNS_DIR" "\$volume" >/dev/null ;;
    inspect)  touch "$scratch/inspect-broken" ;;
  esac
  exit 1
fi
exec "$real_docker" "\$@"
STUB
  chmod +x "$scratch/bin/docker"
  : > "$scratch/calls"
  rm -f "$scratch/inspect-broken"
}
for mode in foreign inspect owned; do
  rollback_stub "$mode"
  rc=0; err="$(PATH="$scratch/bin:$PATH" AEGIS_SKIP_BUILD=1 TMPDIR="$scratch/tmp" "$W" up 2>&1 >/dev/null)" || rc=$?
  project="$(grep -o 'aegis-reports-walkthrough-[0-9a-f]\{12\}' "$scratch/calls" | head -1)"
  volume="${project}_postgres-data"
  removed_volumes="$(grep -cE '^compose .* down .*--volumes' "$scratch/calls" || true)"
  case "$mode" in
    foreign)
      kept="$(read_marker "$volume")"
      [[ "$rc" != 0 && "$removed_volumes" == 0 && "$kept" == synthetic-keep && "$err" == *"left $project in place"* ]] \
        && pass "failed start-up leaves a volume without this run's labels, and names $project" \
        || fail "foreign rollback: exit $rc, down --volumes calls $removed_volumes, marker '$kept', said: $err"
      if volume_exists "$volume"; then remove_owned_volume "$volume" || fail "cannot remove the foreign test volume"; fi ;;
    inspect)
      [[ "$rc" != 0 && -z "$(grep -E '^compose .* down' "$scratch/calls")" && "$err" == *"cannot inspect"*"$project"* ]] \
        && pass "failed start-up removes nothing when Docker inspection fails, and names $project" \
        || fail "inspection rollback: exit $rc, said: $err, calls: $(tr '\n' ';' < "$scratch/calls")" ;;
    owned)
      [[ "$rc" != 0 && "$removed_volumes" == 1 && "$err" == *"owned by this run"* ]] \
        && ! volume_exists "$volume" \
        && pass "failed start-up removes the volume it verifiably created" \
        || { fail "owned rollback: exit $rc, down --volumes calls $removed_volumes, said: $err"; remove_owned_volume "$volume" || true; } ;;
  esac
  [[ -z "$(ls -A "$scratch/tmp")" ]] && pass "$mode: the run's own DNS folder was removed" \
    || fail "$mode: DNS folders left: $(ls -A "$scratch/tmp")"
done

# 5. Real stacks: normal cleanup (down without a name, same shell) and recovered
#    cleanup (down PROJECT from a fresh environment), next to an unrelated project
#    named in COMPOSE_PROJECT_NAME and with AEGIS_API_BIND_ADDRESS=0.0.0.0 in the shell.
if [[ "${AEGIS_SAFETY_RUN_WALKTHROUGH:-0}" == "1" ]]; then
  if ! keep="$(reserve_compose_project aegis-walkthrough-keep)" \
      || ! create_owned_volume "${keep}_postgres-data" --label "com.docker.compose.project=$keep" \
      || ! run_on_owned_volume "${keep}_postgres-data" aegis-backend:local 'echo synthetic-keep > /d/marker'; then
    fail "cannot prepare the unrelated project volume"
  else
    for mode in normal recovered; do
      out="$(COMPOSE_PROJECT_NAME="$keep" COMPOSE_FILE=compose.yaml AEGIS_API_BIND_ADDRESS=0.0.0.0 \
        AEGIS_SKIP_BUILD=1 TMPDIR="$scratch/tmp" "$W" up 2>&1)" || { fail "$mode: up failed: $out"; continue; }
      project="$(sed -n 's/^project: //p' <<<"$out")"
      dir="$(sed -n 's/^synthetic DNS folder: //p' <<<"$out")"
      [[ "$project" =~ ^aegis-reports-walkthrough-[0-9a-f]{12}$ && "$project" != "$keep" ]] \
        && pass "$mode: up reserved its own project ($project), ignoring COMPOSE_PROJECT_NAME" \
        || fail "$mode: project '$project'"
      api="$(docker ps -q --filter "label=com.docker.compose.project=$project" --filter label=com.docker.compose.service=api)"
      bound="$(docker inspect -f '{{range $p, $b := .NetworkSettings.Ports}}{{range $b}}{{.HostIp}}:{{.HostPort}} {{end}}{{end}}' "$api")"
      [[ "$bound" == "127.0.0.1:8010 " ]] && pass "$mode: API published on 127.0.0.1:8010 only (shell asked for 0.0.0.0)" \
        || fail "$mode: API published on '$bound'"
      "$W" dns abcdefgh12345678 >/dev/null \
        && grep -q '"_aegis-challenge.example.com": \["abcdefgh12345678"\]' "$dir/records.json" \
        && pass "$mode: dns writes the synthetic answer" || fail "$mode: dns"
      if [[ "$mode" == normal ]]; then
        "$W" down >/dev/null 2>&1 && pass "normal: down without a name removed the only walkthrough" \
          || fail "normal: down failed"
      else
        env -i PATH="$PATH" HOME="$HOME" TMPDIR=/nonexistent bash "$W" down "$project" >/dev/null 2>&1 \
          && pass "recovered: down $project from a fresh environment" || fail "recovered: down failed"
      fi
      [[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$project")$(docker volume ls -q --filter "label=com.docker.compose.project=$project")$(docker network ls -q --filter "label=com.docker.compose.project=$project")" ]] \
        && pass "$mode: no container, volume or network of $project remains" || fail "$mode: $project left resources"
      [[ ! -e "$dir" ]] && pass "$mode: DNS folder removed" || fail "$mode: DNS folder $dir remains"
      kept="$(read_marker "${keep}_postgres-data")"
      [[ "$kept" == synthetic-keep ]] && pass "$mode: unrelated project volume and its data survived" \
        || fail "$mode: unrelated volume data '$kept'"
    done
    # A start-up failure (here: the loopback port is taken) removes what that run created.
    python3 -m http.server 8010 --bind 127.0.0.1 >/dev/null 2>&1 &
    blocker=$!
    sleep 1
    before="$(docker volume ls -q | sort)"
    rc=0; AEGIS_SKIP_BUILD=1 TMPDIR="$scratch/tmp" "$W" up >/dev/null 2>&1 || rc=$?
    kill "$blocker" 2>/dev/null || true
    [[ "$rc" != 0 && "$(docker volume ls -q | sort)" == "$before" && -z "$(ls -A "$scratch/tmp")" \
       && -z "$(docker ps -aq --filter label=aegis.walkthrough.id)" \
       && -z "$(docker volume ls -q --filter label=aegis.walkthrough.id)" ]] \
      && pass "failed start-up removes its own project and DNS folder" \
      || fail "failed start-up: exit $rc, folders $(ls -A "$scratch/tmp")"
    kept="$(read_marker "${keep}_postgres-data")"
    [[ "$kept" == synthetic-keep ]] && pass "unrelated project volume survived the failed start-up" \
      || fail "unrelated volume data '$kept'"
  fi
fi
exit "$failures"
