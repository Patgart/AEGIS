# SPDX-License-Identifier: AGPL-3.0-only
# shellcheck shell=bash
# Preflight library for replay.sh (F-006/F-008/F-009). Sourced, not executed. Every check
# refuses with exit 64 and performs only read-only queries; nothing here creates or removes
# files or Docker resources.

refuse(){ echo "REFUSED: $*" >&2; exit 64; }

# check_out_dir <path> <repo-root>: print the absolute path of a new or empty directory that is
# not a symlink, "/", $HOME or inside the checkout. Does not create it.
check_out_dir(){
  local d=$1 repo=$2 abs parent home
  [ -L "$d" ] && refuse "$d is a symlink"
  parent=$(dirname -- "$d"); [ -d "$parent" ] || refuse "parent of $d does not exist"
  parent=$(cd "$parent" && pwd -P); abs="${parent%/}/$(basename -- "$d")"
  home=$(cd "$HOME" 2>/dev/null && pwd -P || printf '%s' "$HOME")
  case "$abs" in /|/.|/..|"$home"|"$HOME") refuse "unsafe path $abs";; esac
  case "$abs/" in "$repo"/*) refuse "$abs is inside the checkout $repo";; esac
  if [ -e "$abs" ]; then
    [ -d "$abs" ] || refuse "$abs exists and is not a directory"
    [ -z "$(ls -A "$abs")" ] || refuse "$abs exists and is not empty"
  fi
  printf '%s' "$abs"
}

# check_prerequisites: every tool the run needs is present and working (F-008).
check_prerequisites(){
  local tool
  for tool in docker python3 pip uv curl timeout od; do
    command -v "$tool" >/dev/null 2>&1 || refuse "required tool not found: $tool"
  done
  [ -n "${NODE26_BIN:-}" ] && [ -x "$NODE26_BIN/node" ] && [ -x "$NODE26_BIN/npm" ] \
    || refuse "NODE26_BIN must name a directory containing node and npm"
  docker info --format '{{.ServerVersion}}' >/dev/null 2>&1 || refuse "Docker daemon not reachable (docker info failed)"
  docker compose version >/dev/null 2>&1 || refuse "docker compose plugin not available"
}

# new_project_name: a fresh, non-reusable Compose project name with 64 bits from the kernel CSPRNG
# (F-009). Two invocations cannot obtain the same name except by a 2^-64 collision on top of
# differing epoch/PID, and no caller input influences it.
new_project_name(){
  local rnd
  rnd=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n') || return 1
  [[ "$rnd" =~ ^[0-9a-f]{16}$ ]] || return 1
  printf 'aegisprobe-%s-%s-%s' "$(date +%s)" "$$" "$rnd"
}

# check_project_unused <project>: the project owns no container, volume or network. A failed
# inventory is "unknown", never "empty" (F-006/F-008).
check_project_unused(){
  local project=$1 kind found rc
  [[ "$project" =~ ^aegisprobe-[a-z0-9-]+$ ]] || refuse "project name must match ^aegisprobe-[a-z0-9-]+$"
  for kind in container volume network; do
    if [ "$kind" = container ]; then found=$(docker ps -aq --filter "label=com.docker.compose.project=$project")
    else found=$(docker "$kind" ls -q --filter "label=com.docker.compose.project=$project"); fi
    rc=$?
    [ "$rc" -eq 0 ] || refuse "docker $kind inventory failed (exit $rc); cannot prove project $project is unused"
    [ -z "$found" ] || refuse "existing $kind(s) already use Compose project $project: $(echo "$found" | tr '\n' ' ')"
  done
}
