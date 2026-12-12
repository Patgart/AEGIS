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

# 4. Volume ownership at start-up (PO-037/038). A wrapper forwards to the real engine
#    but arranges what the script meets around its own volume creation, and fails
#    `compose up` so the rollback runs. Fixture volumes are created and written only
#    through the owned-volume helpers, with this test's owner label.
real_dir="$(dirname "$real_docker")"
start_stub() {
  cat > "$scratch/bin/docker" <<STUB
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$scratch/calls"
fixture() {  # an owned fixture volume with a marker, created through the helpers
  PATH="$real_dir:/usr/bin:/bin" OWNED_VOLUME_TOKEN="$OWNED_VOLUME_TOKEN" bash -c '
    source scripts/tests/lib/owned-volume.sh
    create_owned_volume "\$1" --label "com.docker.compose.project=\${1%_postgres-data}" \
      && run_on_owned_volume "\$1" aegis-backend:local "echo synthetic-keep > /d/marker"' _ "\$1" \
    >/dev/null 2>&1
}
last="\${!#}"
case "$1:\$1 \$2" in
  existing:"volume ls")     [[ "\$*" == *_postgres-data* && ! -f "$scratch/once" ]] \
                              && touch "$scratch/once" && fixture "\${last#name=}" ;;
  race:"volume create")     fixture "\$last" ;;
  createfail:"volume create") exit 1 ;;
  inspectfail:"volume create") touch "$scratch/inspect-broken" ;;
esac
[[ -f "$scratch/inspect-broken" && "\$1 \$2" == "volume inspect" ]] && exit 1
[[ "\$1" == compose && " \$* " == *" up "* ]] && exit 1
exec "$real_docker" "\$@"
STUB
  chmod +x "$scratch/bin/docker"
  : > "$scratch/calls"
  rm -f "$scratch/once" "$scratch/inspect-broken"
}
for mode in existing race createfail inspectfail owned; do
  start_stub "$mode"
  rc=0; err="$(PATH="$scratch/bin:$PATH" AEGIS_SKIP_BUILD=1 TMPDIR="$scratch/tmp" "$W" up 2>&1 >/dev/null)" || rc=$?
  project="$(grep -o 'aegis-reports-walkthrough-[0-9a-f]\{12\}' "$scratch/calls" | head -1)"
  volume="${project}_postgres-data"
  ups="$(grep -cE '^compose .* up( |$)' "$scratch/calls" || true)"
  writes="$(grep -cE '^(run|volume rm)( |$)|^compose .* (up|down|run)( |$)' "$scratch/calls" || true)"
  case "$mode" in
    existing|race)
      kept="$(read_marker "$volume")"
      [[ "$rc" != 0 && "$writes" == 0 && "$kept" == synthetic-keep ]] \
        && pass "$mode volume under the reserved name: start-up stops, no mount, write or removal, marker kept" \
        || fail "$mode: exit $rc, writes $writes, marker '$kept', said: $err"
      if owned_volume "$volume"; then remove_owned_volume "$volume" || fail "$mode: cannot remove the fixture"
      elif volume_exists "$volume"; then fail "$mode: $volume exists but is not the fixture"; fi ;;
    createfail)
      [[ "$rc" != 0 && "$ups" == 0 && "$err" == *"could not create"* ]] && ! volume_exists "$volume" \
        && pass "failed volume creation stops start-up before Compose" \
        || fail "createfail: exit $rc, ups $ups, said: $err" ;;
    inspectfail)
      [[ "$rc" != 0 && "$writes" == 0 && "$err" == *"cannot inspect"*"$project"* ]] \
        && pass "failed inspection after creation: no Compose start, no removal, $project named" \
        || fail "inspectfail: exit $rc, writes $writes, said: $err"
      # The script's own volume, left because it could not be verified: remove it here
      # only if it points at this test's scratch folder.
      if volume_exists "$volume"; then
        d="$(docker volume inspect -f '{{index .Labels "aegis.walkthrough.dns-dir"}}' "$volume")"
        [[ "$d" == "$scratch/tmp/"* ]] && docker volume rm "$volume" >/dev/null \
          || fail "inspectfail: $volume is not this test's"
      fi ;;
    owned)
      [[ "$rc" != 0 && "$err" == *"owned by this run"* ]] && grep -qx "volume rm $volume" "$scratch/calls" \
        && ! volume_exists "$volume" && ! grep -qE '^run( |$)' "$scratch/calls" \
        && pass "failed start-up removes the volume it verifiably created" \
        || fail "owned: exit $rc, said: $err, calls: $(tr '\n' ';' < "$scratch/calls")" ;;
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
