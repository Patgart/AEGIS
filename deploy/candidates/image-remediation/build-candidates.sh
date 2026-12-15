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
#   provenance.json      machine-readable identities (provenance.py): per base/build image the
#                        index digest, the platform entry selected by its own platform, manifest
#                        and config digests, the local image and its saved config digest (must
#                        equal the registry's), upstream tag movement; per candidate the local id
#                        and saved config/layer digests; inputs and source archive digests
#   provenance.txt       human-readable log: inputs, changed packages, Go build information
#                        against the official binary (caddy-deps-check.py), licence index, gosu
#   caddy-candidate-source.tar.gz(.sha256), source-verified.txt
#                        corresponding source of the Caddy binary, rebuilt offline and byte-compared
#   caddy-buildinfo/     go version -m of the official and the candidate Caddy binary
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
PI_REF=$(sed -n '/^  proxy-init:/,/^  [a-z]/s/^    image: //p' "$HERE/../../bundle/compose.yaml")   # carried unchanged
PLATFORM=$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')
log(){ echo "$*" | tee -a "$P"; }
run(){ echo "\$ $*" >> "$P"; "$@" >> "$P" 2>&1; }

log "# AEGIS image remediation candidates: provenance (COORD-20261214-PO-014, DEC-054)"
log "built: $(date -u +%FT%TZ) platform: $(docker version --format '{{.Server.Os}}/{{.Server.Arch}}') docker: $(docker version --format '{{.Server.Version}}')"
log "repository: $(git -C "$HERE" rev-parse HEAD 2>/dev/null || echo unknown)"
log ""; log "## Build inputs"
for n in postgres caddy; do
  log "$(artifact "$n")"; inputs_sums "$n" | sed 's/^/  /' | tee -a "$P"
done
for ref in "$PG_BASE" "$CADDY_BASE" "$GOLANG" "$PI_REF"; do
  docker image inspect "$ref" >/dev/null 2>&1 || docker pull -q "$ref" >/dev/null
done
log ""; log "## Builds"
docker build --pull=false -t "aegis-candidate-postgres:$(inputs_hash postgres | cut -c1-12)" "$HERE/postgres" 2>&1 | tail -n 25 >> "$P"
docker build --pull=false -t "aegis-candidate-caddy:$(inputs_hash caddy | cut -c1-12)" "$HERE/caddy" 2>&1 | tail -n 40 >> "$P"
docker build --pull=false --target source -o "type=local,dest=$OUT" "$HERE/caddy" >> "$P" 2>&1
(cd "$OUT" && sha256sum -c caddy-candidate-source.tar.gz.sha256 >> "$P")
log "caddy source verification (offline rebuild from the archive, byte-compared): $(cat "$OUT/source-verified.txt" | tr '\n' ' ')"
CAND_DB=$(docker image inspect "aegis-candidate-postgres:$(inputs_hash postgres | cut -c1-12)" --format '{{.Id}}')
CAND_PROXY=$(docker image inspect "aegis-candidate-caddy:$(inputs_hash caddy | cut -c1-12)" --format '{{.Id}}')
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
log "caddy: the runtime image records the verified source: $(docker run --rm --network none --entrypoint cat "$CAND_PROXY" /usr/share/aegis-candidate/caddy/source-verified.txt | head -1)"
log ""; log "## Caddy candidate: Go build information against the official binary (F-020)"
mkdir -p "$OUT/caddy-buildinfo"
for which in official candidate; do
  img=$CADDY_BASE; [ "$which" = candidate ] && img=$CAND_PROXY
  c=$(docker create "$img"); docker cp -q "$c:/usr/bin/caddy" "$OUT/caddy-buildinfo/caddy.$which"; docker rm "$c" >/dev/null
  docker run --rm --network none -v "$OUT/caddy-buildinfo:/b:ro" --entrypoint go "$GOLANG" version -m "/b/caddy.$which" > "$OUT/caddy-buildinfo/$which.txt"
done
python3 "$HERE/caddy-deps-check.py" "$OUT/caddy-buildinfo/official.txt" "$OUT/caddy-buildinfo/candidate.txt" | tee -a "$P"
rm -f "$OUT"/caddy-buildinfo/caddy.*
log "module licence files: $(docker run --rm --network none --entrypoint sh "$CAND_PROXY" -c 'grep -vc "^$" /usr/share/licenses/aegis-caddy-candidate/INDEX.txt') ; modules without one in their own directory: $(docker run --rm --network none --entrypoint sh "$CAND_PROXY" -c 'cat /usr/share/licenses/aegis-caddy-candidate/MISSING.txt 2>/dev/null | tr "\n" " "')"

log ""; log "## Machine-readable provenance (provenance.json; fails if any identity is unavailable)"
inputs_json(){ python3 -c 'import json,sys
d = {}
for name in ("postgres", "caddy"):
    art, files = sys.argv[sys.argv.index(name) + 1], sys.argv[sys.argv.index(name) + 2]
    d[name] = {"artifact": art, "files": dict(reversed(line.split("  ", 1)) for line in files.splitlines())}
print(json.dumps(d))' postgres "$(artifact postgres)" "$(inputs_sums postgres)" caddy "$(artifact caddy)" "$(inputs_sums caddy)"; }
inputs_json > "$OUT/inputs.json"
python3 -c 'import json,sys;print(json.dumps({"archive": "caddy-candidate-source.tar.gz", "sha256": open(sys.argv[1]).read().split()[0], "verification": open(sys.argv[2]).read().strip().splitlines()}))' \
  "$OUT/caddy-candidate-source.tar.gz.sha256" "$OUT/source-verified.txt" > "$OUT/caddy-source.json"
python3 "$HERE/provenance.py" "$OUT/provenance.json" --platform "$PLATFORM" \
  --base "postgres=$PG_BASE" --base "caddy=$CADDY_BASE" --base "golang=$GOLANG" --base "busybox=$PI_REF" \
  --candidate "postgres=$CAND_DB=$(artifact postgres)" --candidate "caddy=$CAND_PROXY=$(artifact caddy)" \
  --extra "inputs=$OUT/inputs.json" --extra "caddy_source=$OUT/caddy-source.json" | tee -a "$P"
rm -f "$OUT/inputs.json" "$OUT/caddy-source.json"

cat > "$OUT/candidates.env" <<ENV
CAND_DB_IMAGE=$CAND_DB
CAND_PROXY_IMAGE=$CAND_PROXY
CAND_DB_ARTIFACT=$(artifact postgres)
CAND_PROXY_ARTIFACT=$(artifact caddy)
ENV
cat "$OUT/candidates.env" | tee -a "$P"
