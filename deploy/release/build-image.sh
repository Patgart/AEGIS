#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Build the AEGIS application image from this checkout.
# Usage: build-image.sh <new-context-dir> <tag> [system|binary]
#   system (default; release builds): needs the Debian archive for the pinned libpq5.
#   binary: development only (psycopg-binary wheel, offline build). Never a release artifact;
#           build-release.sh refuses images built this way.
# Requires: docker, uv (the version pinned in backend/pyproject.toml), python3 with pip, and
# AEGIS_FRONTEND_DIST naming a frontend build (`npm run build` output, frontend/dist). The
# image serves it same-origin from /app/frontend (COORD-20261219-PO-002); there is no Node.js
# at runtime.
# Python packages are downloaded on the build host with pip --require-hashes from the hashes in
# backend/uv.lock and installed inside the build stage with --no-index --require-hashes.
set -euo pipefail
[ "$#" -ge 2 ] || { echo "usage: $0 <new-context-dir> <tag> [system|binary]" >&2; exit 64; }
CTX=$1 TAG=$2 IMPL=${3:-system}
case "$IMPL" in system|binary) ;; *) echo "implementation must be system or binary" >&2; exit 64 ;; esac
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
REPO=$(cd "$HERE/../.." && pwd -P)
[ ! -e "$CTX" ] || { echo "context dir must not exist: $CTX" >&2; exit 64; }
DIST=${AEGIS_FRONTEND_DIST:-}
[ -n "$DIST" ] && [ -d "$DIST" ] || { echo "AEGIS_FRONTEND_DIST must name a frontend build" >&2; exit 64; }
for f in index.html appearance-init.js THIRD-PARTY-NOTICES.txt third-party-inventory.json; do
  [ -f "$DIST/$f" ] && [ ! -L "$DIST/$f" ] || { echo "frontend build is incomplete: $f missing" >&2; exit 1; }
done
mkdir -p "$CTX/src" "$CTX/wheels" "$CTX/binary-wheels" "$CTX/frontend"
# The Vite manifest (.vite/) is a build artefact, not served; the shell loader refuses dot
# entries and links at start-up, so only regular files are staged.
(cd "$DIST" && find . -type f ! -path './.vite/*' -print0 | sort -z | xargs -0 -r -I{} cp --parents {} "$CTX/frontend/")
chmod -R u=rwX,go=rX "$CTX/frontend"
(cd "$CTX/frontend" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > "$CTX/frontend.sha256"
# CycloneDX fragment for the bundled npm packages (F-037): reconciled with the lock, the bundle's
# inventory and notices; shipped as /app/frontend.cdx.json (outside the served directory).
python3 -I "$REPO/deploy/release/frontend-sbom.py" generate "$CTX/frontend" "$REPO/frontend/package-lock.json" "$CTX/frontend.cdx.json"
python3 -I "$REPO/deploy/release/frontend-sbom.py" digests "$CTX/frontend" "$REPO/frontend/package-lock.json"
cp "$REPO/backend/manage.py" "$CTX/"
cp -r "$REPO/backend/src/aegis" "$CTX/src/aegis"
cp -r "$REPO/backend/identity" "$CTX/src/identity"   # WP-004 (DEC-085): identity is part of the product
find "$CTX/src" -name '__pycache__' -prune -exec rm -rf {} +
cp "$REPO/deploy/image/Dockerfile" "$REPO/deploy/image/aegis-serve" "$REPO/backend/THIRD-PARTY-NOTICES.txt" \
   "$REPO/deploy/release/k1-inventory.py" "$CTX/"
(cd "$REPO/backend" && uv export --frozen --no-dev --no-emit-project --format requirements-txt \
   --no-header -o "$CTX/requirements.lock" >/dev/null)
case "$(docker info --format '{{.Architecture}}')" in
  x86_64|amd64) ARCH=x86_64 ;; aarch64|arm64) ARCH=aarch64 ;;
  *) echo "unsupported Docker architecture" >&2; exit 1 ;;
esac
PLAT=(--platform "manylinux_2_34_$ARCH" --platform "manylinux_2_28_$ARCH" --platform "manylinux_2_17_$ARCH")
python3 -m pip download -q --no-deps --only-binary=:all: "${PLAT[@]}" --python-version 3.14 \
  --require-hashes -r "$CTX/requirements.lock" -d "$CTX/wheels"
REV=$(git -C "$REPO" rev-parse HEAD)
REL=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["release"])' "$REPO/backend/src/aegis/release_manifest.json")
ARGS=(--build-arg "PSYCOPG_IMPL=$IMPL" --build-arg "AEGIS_REVISION=$REV" --build-arg "AEGIS_RELEASE=$REL" -t "$TAG")
if [ "$IMPL" = system ]; then
  LIBPQ5_VERSION=$(tr -d '[:space:]' < "$REPO/deploy/image/libpq5.version")
  DEBIAN_UPDATES=$(grep -vE '^\s*(#|$)' "$REPO/deploy/image/debian-updates.txt" | tr '\n' ' ')
  docker build "${ARGS[@]}" --build-arg "LIBPQ5_VERSION=$LIBPQ5_VERSION" --build-arg "DEBIAN_UPDATES=$DEBIAN_UPDATES" "$CTX"
else
  echo "WARNING: development image (psycopg-binary); not a release artifact" >&2
  python3 -m pip download -q --no-deps --only-binary=:all: "${PLAT[@]}" --python-version 3.14 \
    "psycopg-binary==$(grep -oP '^psycopg==\K[0-9.]+' "$CTX/requirements.lock")" -d "$CTX/binary-wheels"
  docker build --network none "${ARGS[@]}" "$CTX"
fi
docker image inspect "$TAG" --format 'built {{.Id}} {{.Os}}/{{.Architecture}} user={{.Config.User}}'
