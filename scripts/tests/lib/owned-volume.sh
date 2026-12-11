# Test-only helpers for Docker volumes that a harness run creates, writes and removes
# itself (PO-033). Source this file; it defines functions and one variable.
#
# Every volume is created by this run under a fresh name and carries the label
# aegis.test.owner=$OWNED_VOLUME_TOKEN. Before any write or removal the label is read
# back. A volume that already existed, has another owner or no owner label (for
# example an unlabelled volume with the same name), or that Docker cannot inspect, is
# never written to or removed.

OWNED_VOLUME_TOKEN="${OWNED_VOLUME_TOKEN:-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')}"
OWNED_VOLUMES=()

# volume_exists NAME: 0 when a volume named exactly NAME exists, 1 when none does,
# 2 when Docker could not be queried.
volume_exists() {
  local out
  out="$(docker volume ls -q --filter "name=$1")" || return 2
  grep -qxF -- "$1" <<<"$out" && return 0
  return 1
}

# owned_volume NAME: 0 when NAME carries this run's owner label, 1 when it carries
# another or none, 2 when it cannot be inspected.
owned_volume() {
  local owner
  owner="$(docker volume inspect -f '{{ index .Labels "aegis.test.owner" }}' "$1" 2>/dev/null)" \
    || return 2
  [[ "$owner" == "$OWNED_VOLUME_TOKEN" ]] && return 0
  return 1
}

# create_owned_volume NAME [--label K=V ...]: create NAME for this run. Refuses when
# NAME already exists or Docker cannot be inspected, and confirms the owner label
# after creation (a concurrent creator would leave its own labels in place).
create_owned_volume() {
  local name="$1" rc=0
  shift
  volume_exists "$name" || rc=$?
  case "$rc" in
    1) ;;
    0) echo "volume $name already exists; not touching it" >&2; return 1 ;;
    *) echo "cannot inspect Docker volumes for $name; not creating it" >&2; return 1 ;;
  esac
  docker volume create --label "aegis.test.owner=$OWNED_VOLUME_TOKEN" "$@" "$name" >/dev/null \
    || return 1
  if ! owned_volume "$name"; then
    echo "volume $name is not owned by this run after creation; not touching it" >&2
    return 1
  fi
  OWNED_VOLUMES+=("$name")
}

# run_on_owned_volume NAME IMAGE COMMAND...: run COMMAND with NAME mounted at /d,
# only when NAME is owned by this run.
run_on_owned_volume() {
  local name="$1" image="$2"
  shift 2
  if ! owned_volume "$name"; then
    echo "volume $name is not owned by this run (or cannot be inspected); not mounting it" >&2
    return 1
  fi
  docker run --rm --user 0 --entrypoint sh -v "$name:/d" "$image" -c "$*"
}

# remove_owned_volume NAME: remove NAME only when it carries this run's owner label.
remove_owned_volume() {
  if ! owned_volume "$1"; then
    echo "volume $1 is not owned by this run (or cannot be inspected); leaving it" >&2
    return 1
  fi
  docker volume rm "$1" >/dev/null
}

# remove_owned_volumes: remove every volume this run created; skip any it no longer owns.
remove_owned_volumes() {
  local v rc=0
  for v in "${OWNED_VOLUMES[@]}"; do
    remove_owned_volume "$v" || rc=1
  done
  OWNED_VOLUMES=()
  return "$rc"
}
