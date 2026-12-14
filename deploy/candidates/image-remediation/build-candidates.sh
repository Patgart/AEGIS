#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Builds the AEGIS image remediation CANDIDATES (COORD-20261214-PO-014, DEC-054 option B) on the
# local Docker engine for its own platform, and records their provenance. Nothing is tagged for a
# registry, pushed or published; the product bundle keeps the official images.
#
# Usage: build-candidates.sh <new-out-dir>     build both candidates, write provenance
#        build-candidates.sh --inputs           print the candidate scan artifacts (inputs hashes)
#
# Output (<out-dir>):
#   candidates.env       CAND_DB_IMAGE / CAND_PROXY_IMAGE (local image ids) and the scan artifacts
#   provenance.txt       base and build image pins (index digest, platform image id, upstream tag
#                        digest today), inputs hashes, changed packages and their hashes, Go build
#                        information, module licence index, gosu check, image ids and sizes
#   caddy-candidate-source.tar.gz(.sha256)   corresponding source of the Caddy binary
#
# The scan artifact of a candidate is "aegis-candidate/<name>@inputs-sha256:<hash>", the SHA-256 of
# its build inputs (sha256sum lines of the files in <name>/, sorted). The images are not bit-for-bit
# reproducible (package installation time stamps), so dispositions are scoped to the inputs and the
# platform, and every scan report records the real image id it was made from.
set -euo pipefail
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
inputs_sums(){ local f; (cd "$HERE/$1" && mapfile -t f < <(LC_ALL=C find . -maxdepth 1 -type f -printf '%f\n' | LC_ALL=C sort) && LC_ALL=C sha256sum "${f[@]}"); }
inputs_hash(){ inputs_sums "$1" | sha256sum | cut -d' ' -f1; }
artifact(){ echo "aegis-candidate/$1@inputs-sha256:$(inputs_hash "$1")"; }
if [ "${1:-}" = --inputs ]; then artifact postgres; artifact caddy; exit 0; fi
[ "$#" -eq 1 ] || { echo "usage: $0 <new-out-dir> | --inputs" >&2; exit 64; }
[ ! -e "$1" ] || { echo "output dir must not exist: $1" >&2; exit 64; }
mkdir -p "$1"; OUT=$(cd "$1" && pwd -P); P="$OUT/provenance.txt"
from_refs(){ sed -n 's/^FROM \([^ ]*@sha256:[0-9a-f]\{64\}\).*/\1/p' "$HERE/$1/Dockerfile"; }
PG_BASE=$(from_refs postgres); CADDY_BASE=$(from_refs caddy | tail -1); GOLANG=$(from_refs caddy | head -1)
log(){ echo "$*" | tee -a "$P"; }
run(){ echo "\$ $*" >> "$P"; "$@" >> "$P" 2>&1; }

log "# AEGIS image remediation candidates: provenance (COORD-20261214-PO-014, DEC-054)"
log "built: $(date -u +%FT%TZ) platform: $(docker version --format '{{.Server.Os}}/{{.Server.Arch}}') docker: $(docker version --format '{{.Server.Version}}')"
log "repository: $(git -C "$HERE" rev-parse HEAD 2>/dev/null || echo unknown)"
log ""; log "## Build inputs"
for n in postgres caddy; do
  log "$(artifact "$n")"; inputs_sums "$n" | sed 's/^/  /' | tee -a "$P"
done
log ""; log "## Pinned base and build images (index digest -> image on this platform)"
for ref in "$PG_BASE" "$CADDY_BASE" "$GOLANG"; do
  docker image inspect "$ref" >/dev/null 2>&1 || docker pull -q "$ref" >/dev/null
  log "$ref"
  log "  local image: $(docker image inspect "$ref" --format '{{.Id}} {{.Os}}/{{.Architecture}}{{if .Variant}}/{{.Variant}}{{end}}')"
  # Per-platform manifest digests of the pinned index (registry metadata; informational offline).
  docker buildx imagetools inspect "$ref" 2>/dev/null | sed -n 's/^ *\(Name\|Platform\): */  \1: /p' | paste -d' ' - - | sed 's/^/ /' | tee -a "$P" || true
  tag=${ref%@*}
  now=$(docker buildx imagetools inspect "$tag" 2>/dev/null | sed -n 's/^Digest: *//p' | head -1)
  log "  upstream tag $tag today: ${now:-unknown (registry not reachable)}$([ -n "$now" ] && { [ "$now" = "${ref#*@}" ] && echo ' (unchanged)' || echo ' (MOVED: check whether the official image now passes; see the return path)'; })"
done

log ""; log "## Builds"
docker build --pull=false -t "aegis-candidate-postgres:$(inputs_hash postgres | cut -c1-12)" "$HERE/postgres" 2>&1 | tail -n 25 >> "$P"
docker build --pull=false -t "aegis-candidate-caddy:$(inputs_hash caddy | cut -c1-12)" "$HERE/caddy" 2>&1 | tail -n 40 >> "$P"
docker build --pull=false --target source -o "type=local,dest=$OUT" "$HERE/caddy" >> "$P" 2>&1
CAND_DB=$(docker image inspect "aegis-candidate-postgres:$(inputs_hash postgres | cut -c1-12)" --format '{{.Id}}')
CAND_PROXY=$(docker image inspect "aegis-candidate-caddy:$(inputs_hash caddy | cut -c1-12)" --format '{{.Id}}')
(cd "$OUT" && sha256sum caddy-candidate-source.tar.gz > caddy-candidate-source.tar.gz.sha256)
log "postgres candidate: $CAND_DB size=$(docker image inspect "$CAND_DB" --format '{{.Size}}')"
log "caddy candidate:    $CAND_PROXY size=$(docker image inspect "$CAND_PROXY" --format '{{.Size}}')"
log "caddy corresponding source: $(cat "$OUT/caddy-candidate-source.tar.gz.sha256") ($(stat -c %s "$OUT/caddy-candidate-source.tar.gz") bytes)"

log ""; log "## PostgreSQL candidate: Debian packages that differ from the official image"
pkgs(){ docker run --rm --network none --entrypoint dpkg-query "$1" -W -f '${Package}:${Architecture} ${Version} source=${source:Package}/${source:Version}\n' | sort; }
diff <(pkgs "$PG_BASE") <(pkgs "$CAND_DB") | grep '^[<>]' | tee -a "$P" || true
run docker run --rm --network none --entrypoint sh "$CAND_DB" -c 'cat /usr/share/aegis-candidate/postgres/source.txt /usr/share/aegis-candidate/postgres/debs.sha256; for p in libc6 libssl3t64 openssl; do sha256sum /usr/share/doc/$p/copyright; done'
log "PostgreSQL: official $(docker run --rm --network none --entrypoint postgres "$PG_BASE" --version) / candidate $(docker run --rm --network none --entrypoint postgres "$CAND_DB" --version)"
log "gosu: official $(docker run --rm --network none --entrypoint sh "$PG_BASE" -c 'command -v gosu || echo absent') / candidate $(docker run --rm --network none --entrypoint sh "$CAND_DB" -c 'command -v gosu || echo absent')"
run docker run --rm --network none --entrypoint grep "$CAND_DB" -n gosu /usr/local/bin/docker-entrypoint.sh
log ""; log "## Caddy candidate: Alpine packages that differ from the official image"
apks(){ docker run --rm --network none --entrypoint sh "$1" -c 'apk list --installed 2>/dev/null' | sort; }
diff <(apks "$CADDY_BASE") <(apks "$CAND_PROXY") | grep '^[<>]' | tee -a "$P" || true
log "caddy: official $(docker run --rm --network none "$CADDY_BASE" caddy version) / candidate $(docker run --rm --network none "$CAND_PROXY" caddy version)"
if diff <(docker run --rm --network none "$CADDY_BASE" caddy list-modules) <(docker run --rm --network none "$CAND_PROXY" caddy list-modules) >> "$P"; then
  log "caddy modules: identical to the official image ($(docker run --rm --network none "$CAND_PROXY" caddy list-modules | grep -c '^[a-z]') listed)"
else log "caddy modules: DIFFER from the official image (see above)"; fi
run docker run --rm --network none --entrypoint cat "$CAND_PROXY" /usr/share/aegis-candidate/caddy/buildinfo.txt
log "module licence files: $(docker run --rm --network none --entrypoint sh "$CAND_PROXY" -c 'grep -vc "^$" /usr/share/licenses/aegis-caddy-candidate/INDEX.txt') ; modules without one in their own directory: $(docker run --rm --network none --entrypoint sh "$CAND_PROXY" -c 'cat /usr/share/licenses/aegis-caddy-candidate/MISSING.txt 2>/dev/null | tr "\n" " "')"

cat > "$OUT/candidates.env" <<ENV
CAND_DB_IMAGE=$CAND_DB
CAND_PROXY_IMAGE=$CAND_PROXY
CAND_DB_ARTIFACT=$(artifact postgres)
CAND_PROXY_ARTIFACT=$(artifact caddy)
ENV
cat "$OUT/candidates.env" | tee -a "$P"
