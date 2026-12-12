#!/usr/bin/env bash
# WP-009-04: disposable loopback stack for the synthetic reports walkthrough
# (docs/operations/PHASE1_PREVIEW.md). Synthetic data only (DR-002).
#
#   up                 reserve a fresh project, start PostgreSQL, API and worker on
#                      127.0.0.1:${AEGIS_WALKTHROUGH_PORT:-8010}, print the project
#   cli ARGS...        run the operator CLI (python -m app.cli ARGS) in that project
#   dns VALUE          publish VALUE as the synthetic TXT answer for example.com
#   status             list walkthrough projects on this Docker engine
#   down [PROJECT]     remove the walkthrough stack, its volume and its DNS folder
#
# Safety (PO-036). The project name is always a fresh reservation from
# scripts/lib/compose-project.sh and is never taken from the environment
# (COMPOSE_PROJECT_NAME, COMPOSE_FILE and COMPOSE_PROFILES are ignored). If the
# reservation or any Docker inspection fails, nothing is started or removed. The
# script creates the database volume itself, labelled with a random walkthrough id
# and the DNS folder (which holds the same id), and reads the labels back before
# Compose may start PostgreSQL on it; Compose uses it as an external volume and never
# creates or removes it. cli, dns and down act only on a project whose name
# has the walkthrough form and whose volume carries the id; down removes the DNS
# folder only when its marker matches and it holds nothing else. The API is published
# on 127.0.0.1 only (AEGIS_API_BIND_ADDRESS is overridden) and up verifies the listener.
set -euo pipefail
cd "$(dirname "$0")/.."
unset COMPOSE_FILE COMPOSE_PROFILES COMPOSE_PROJECT_NAME
source scripts/lib/compose-project.sh

PREFIX=aegis-reports-walkthrough
NAME_RE="^${PREFIX}-[0-9a-f]{12}\$"
ID_RE='^[0-9a-f]{32}$'
DIR_RE='^/([^/]+/)*aegis-walkthrough-dns\.[A-Za-z0-9]{8}$'
MARKER=.aegis-walkthrough-id

die() { echo "error: $*" >&2; exit 1; }

# compose PROJECT ID DIR PORT ARGS...: Compose for exactly this walkthrough project.
compose() {
  local project="$1" id="$2" dir="$3" port="$4"
  shift 4
  AEGIS_ENVIRONMENT=development AEGIS_REPORT_INTAKE_ENABLED=true \
    AEGIS_API_BIND_ADDRESS=127.0.0.1 AEGIS_API_PORT="$port" \
    AEGIS_PUBLIC_ORIGIN="http://127.0.0.1:$port" \
    AEGIS_WALKTHROUGH_ID="$id" AEGIS_SYNTHETIC_DNS_DIR="$dir" \
    AEGIS_WALKTHROUGH_VOLUME="${project}_postgres-data" \
    docker compose -p "$project" -f compose.yaml -f deploy/compose.synthetic-reports.yaml \
      --profile reports "$@"
}

# owned PROJECT: verify the project is a walkthrough created by this script and set
# W_ID, W_DIR and W_PORT from its volume labels. Exits on any doubt.
owned() {
  local project="$1" labels
  [[ "$project" =~ $NAME_RE ]] || die "\"$project\" is not a walkthrough project ($PREFIX-<12 hex>)"
  labels="$(docker volume inspect -f \
    '{{index .Labels "com.docker.compose.project"}}|{{index .Labels "aegis.walkthrough.id"}}|{{index .Labels "aegis.walkthrough.dns-dir"}}|{{index .Labels "aegis.walkthrough.port"}}' \
    "${project}_postgres-data" 2>/dev/null)" \
    || die "cannot inspect the volume ${project}_postgres-data; not touching $project"
  IFS='|' read -r W_PROJECT W_ID W_DIR W_PORT <<<"$labels"
  [[ "$W_PROJECT" == "$project" && "$W_ID" =~ $ID_RE && "$W_DIR" =~ $DIR_RE \
     && "$W_DIR" != *..* && "$W_PORT" =~ ^[0-9]{2,5}$ ]] \
    || die "${project}_postgres-data does not carry walkthrough labels; not touching $project"
}

# resolve [PROJECT]: the given project, or the only walkthrough project on this engine.
resolve() {
  if [[ $# -gt 0 ]]; then printf '%s\n' "$1"; return; fi
  local found
  found="$(docker volume ls -q --filter label=aegis.walkthrough.id)" \
    || die "cannot list Docker volumes"
  found="$(sed -n 's/_postgres-data$//p' <<<"$found")"
  case "$(grep -c . <<<"$found" || true)" in
    0) die "no walkthrough project found" ;;
    1) printf '%s\n' "$found" ;;
    *) die "several walkthrough projects; name one: $(tr '\n' ' ' <<<"$found")" ;;
  esac
}

# run_volume_state VOLUME ID DIR: 0 when VOLUME carries exactly this run's id and DNS
# folder, 1 when it does not exist, 2 when it exists without them, 3 when Docker
# cannot be inspected.
run_volume_state() {
  local listed labels
  listed="$(docker volume ls -q --filter "name=$1" 2>/dev/null)" || return 3
  grep -qxF -- "$1" <<<"$listed" || return 1
  labels="$(docker volume inspect -f \
    '{{index .Labels "aegis.walkthrough.id"}}|{{index .Labels "aegis.walkthrough.dns-dir"}}' \
    "$1" 2>/dev/null)" || return 3
  [[ "$labels" == "$2|$3" ]] && return 0
  return 2
}

dns_dir_owned() {  # DIR ID: the folder exists and holds this walkthrough's marker
  [[ -d "$1" && ! -L "$1" && -f "$1/$MARKER" && "$(cat "$1/$MARKER")" == "$2" ]]
}

cmd_up() {
  port="${AEGIS_WALKTHROUGH_PORT:-8010}"  # globals: the EXIT trap below reads them
  [[ "$port" =~ ^[0-9]{2,5}$ ]] || die "AEGIS_WALKTHROUGH_PORT must be a port number"
  docker info >/dev/null 2>&1 || die "cannot reach Docker; nothing was started"
  # A separate assignment, so a failed reservation stops here (set -e); an
  # `export X="$(...)"` would hide the failure.
  project="$(reserve_compose_project "$PREFIX")" \
    || die "could not reserve a fresh Compose project; nothing was started"
  [[ "$project" =~ $NAME_RE ]] || die "unexpected project name \"$project\"; nothing was started"
  id="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  dir="$(mktemp -d "${TMPDIR:-/tmp}/aegis-walkthrough-dns.XXXXXXXX")" \
    || die "cannot create the synthetic DNS folder; nothing was started"
  [[ "$dir" =~ $DIR_RE ]] || { rmdir "$dir"; die "unexpected DNS folder path $dir"; }
  chmod 755 "$dir"
  printf '%s\n' "$id" > "$dir/$MARKER"
  echo '{}' > "$dir/records.json"
  chmod 644 "$dir/$MARKER" "$dir/records.json"

  # Until start-up is verified, a failure removes what this run created (PO-037). The
  # database volume goes only when its labels carry this run's id and DNS folder; a
  # volume without them, or any inspection error, leaves the project in place and
  # names it for recovery.
  volume="${project}_postgres-data"
  started=0
  undo() {
    [[ "$started" == 1 ]] && return
    local state=0
    echo "start-up failed" >&2
    run_volume_state "$volume" "$id" "$dir" || state=$?
    case "$state" in
      0)
        echo "removing $project and its volume (owned by this run)" >&2
        compose "$project" "$id" "$dir" "$port" down --remove-orphans >/dev/null 2>&1 || true
        run_volume_state "$volume" "$id" "$dir" && docker volume rm "$volume" >/dev/null 2>&1 || true ;;
      1)
        echo "removing $project (no database volume was created)" >&2
        compose "$project" "$id" "$dir" "$port" down --remove-orphans >/dev/null 2>&1 || true ;;
      2)
        echo "volume $volume is not verifiably this run's; left $project in place." >&2
        echo "Check it, then remove it with: $0 down $project" >&2 ;;
      *)
        echo "cannot inspect Docker volumes; left $project in place." >&2
        echo "Check it, then remove it with: $0 down $project" >&2 ;;
    esac
    if dns_dir_owned "$dir" "$id"; then
      rm -f "$dir/$MARKER" "$dir/records.json"
      rmdir "$dir" 2>/dev/null || true
    fi
  }
  trap undo EXIT

  scripts/generate-dev-secrets.sh >/dev/null
  if [[ "${AEGIS_SKIP_BUILD:-0}" != "1" ]]; then
    if [[ -n "${AEGIS_BUILD_CA_FILE:-}" ]]; then
      docker build -q --secret "id=build_ca,src=$AEGIS_BUILD_CA_FILE" \
        --build-context frontend=frontend -t aegis-backend:local backend >/dev/null
    else
      compose "$project" "$id" "$dir" "$port" build migrate
    fi
  fi
  # The database volume: created here under the reserved name and proven to be this
  # run's before anything can mount it (PO-038). An existing volume, a failed create
  # or a failed inspection stops start-up without touching it.
  local pre=0
  run_volume_state "$volume" "$id" "$dir" || pre=$?
  case "$pre" in
    1) ;;
    3) die "cannot inspect Docker volumes; not creating $volume" ;;
    *) die "volume $volume already exists; not touching it" ;;
  esac
  docker volume create \
    --label "com.docker.compose.project=$project" \
    --label "aegis.walkthrough.id=$id" --label "aegis.walkthrough.dns-dir=$dir" \
    --label "aegis.walkthrough.port=$port" "$volume" >/dev/null \
    || die "could not create $volume"
  run_volume_state "$volume" "$id" "$dir" \
    || die "volume $volume does not carry this run's labels after creation; not starting"
  compose "$project" "$id" "$dir" "$port" up -d --wait --wait-timeout 180
  owned "$project"
  [[ "$W_ID" == "$id" && "$W_DIR" == "$dir" ]] || die "volume labels do not match this run"
  local bound api
  api="$(compose "$project" "$id" "$dir" "$port" ps -q api)"
  bound="$(docker inspect -f '{{range $p, $b := .NetworkSettings.Ports}}{{range $b}}{{.HostIp}}:{{.HostPort}} {{end}}{{end}}' "$api")"
  [[ "$bound" == "127.0.0.1:$port " ]] || die "API is published on '$bound', expected 127.0.0.1:$port only"
  curl -fsS "http://127.0.0.1:$port/health/ready" >/dev/null || die "API is not ready"
  started=1
  trap - EXIT
  cat <<INFO
project: $project
url: http://127.0.0.1:$port
listener: 127.0.0.1:$port (loopback only)
synthetic DNS folder: $dir
Remove it with: scripts/synthetic-reports-walkthrough.sh down $project
INFO
}

cmd_cli() {
  local project
  project="$(resolve)"
  owned "$project"
  compose "$project" "$W_ID" "$W_DIR" "$W_PORT" run --rm api python -m app.cli "$@"
}

cmd_dns() {
  [[ $# -eq 1 && "$1" =~ ^[A-Za-z0-9_.+/=-]{8,255}$ ]] \
    || die "usage: dns VALUE (the Record value shown in the browser)"
  local project
  project="$(resolve)"
  owned "$project"
  dns_dir_owned "$W_DIR" "$W_ID" || die "DNS folder $W_DIR is missing or not this walkthrough's"
  printf '{"_aegis-challenge.example.com": ["%s"]}\n' "$1" > "$W_DIR/records.json"
  echo "published the synthetic TXT answer for _aegis-challenge.example.com"
}

cmd_status() {
  local found p
  found="$(docker volume ls -q --filter label=aegis.walkthrough.id)" || die "cannot list Docker volumes"
  for p in $(sed -n 's/_postgres-data$//p' <<<"$found"); do echo "$p"; done
}

cmd_down() {
  local project left
  project="$(resolve "$@")"
  owned "$project"
  compose "$project" "$W_ID" "$W_DIR" "$W_PORT" down --remove-orphans
  # The volume is external to Compose: remove it here, after the same check.
  run_volume_state "${project}_postgres-data" "$W_ID" "$W_DIR" \
    || die "${project}_postgres-data changed ownership or cannot be inspected; left in place"
  docker volume rm "${project}_postgres-data" >/dev/null
  left="$(docker volume ls -q --filter "label=com.docker.compose.project=$project")" \
    || die "cannot verify the removal"
  [[ -z "$left" ]] || die "volumes of $project remain: $left"
  if dns_dir_owned "$W_DIR" "$W_ID"; then
    rm -f "$W_DIR/$MARKER" "$W_DIR/records.json"
    rmdir "$W_DIR" || echo "warning: $W_DIR holds other files; left in place" >&2
  elif [[ -e "$W_DIR" ]]; then
    echo "warning: $W_DIR is not this walkthrough's DNS folder; left in place" >&2
  fi
  echo "removed $project"
}

case "${1:-}" in
  up) shift; cmd_up "$@" ;;
  cli) shift; cmd_cli "$@" ;;
  dns) shift; cmd_dns "$@" ;;
  status) shift; cmd_status ;;
  down) shift; cmd_down "$@" ;;
  *) sed -n '2,13p' "$0" >&2; exit 2 ;;
esac
