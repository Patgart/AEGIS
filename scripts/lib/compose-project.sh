# Shared helpers for scripts that create their own Compose project and remove it
# afterwards. Source this file; it defines functions only.
#
# A cleanup that runs `docker compose -p NAME down --volumes` must only ever see a
# project this run created. So the name is generated here, never taken from the
# environment, and it is refused if Docker already has anything labelled with it.

# compose_project_in_use NAME: exit 0 when any container, volume or network carries
# the Compose project label NAME.
compose_project_in_use() {
  local label="com.docker.compose.project=$1"
  [[ -n "$(docker ps -aq --filter "label=$label")" ]] && return 0
  [[ -n "$(docker volume ls -q --filter "label=$label")" ]] && return 0
  [[ -n "$(docker network ls -q --filter "label=$label")" ]] && return 0
  return 1
}

# reserve_compose_project PREFIX: print a fresh, unused project name PREFIX-<random>.
# Fails rather than return a name that already has resources.
reserve_compose_project() {
  local name
  name="$1-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
  if compose_project_in_use "$name"; then
    echo "Compose project $name already has resources; refusing to use it" >&2
    return 1
  fi
  printf '%s\n' "$name"
}
