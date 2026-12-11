# Shared helpers for scripts that create their own Compose project and remove it
# afterwards. Source this file; it defines functions only.
#
# A cleanup that runs `docker compose -p NAME down --volumes` must only ever see a
# project this run created. So the name is generated here, never taken from the
# environment, and it is refused if Docker already has anything labelled with it.

# compose_project_in_use NAME: exit 0 when any container, volume or network carries
# the Compose project label NAME, 1 when none does, and 2 when Docker could not be
# queried. A failed listing is never treated as an empty one (PO-018 follow-up).
compose_project_in_use() {
  local label="com.docker.compose.project=$1" found
  found="$(docker ps -aq --filter "label=$label")" || return 2
  [[ -n "$found" ]] && return 0
  found="$(docker volume ls -q --filter "label=$label")" || return 2
  [[ -n "$found" ]] && return 0
  found="$(docker network ls -q --filter "label=$label")" || return 2
  [[ -n "$found" ]] && return 0
  return 1
}

# reserve_compose_project PREFIX: print a fresh, unused project name PREFIX-<random>.
# Fails when the name has resources or when Docker cannot be inspected.
reserve_compose_project() {
  local name rc=0
  name="$1-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
  compose_project_in_use "$name" || rc=$?
  case "$rc" in
    1) printf '%s\n' "$name" ;;
    0) echo "Compose project $name already has resources; refusing to use it" >&2; return 1 ;;
    *) echo "Cannot inspect Docker resources for $name; refusing to continue" >&2; return 1 ;;
  esac
}
