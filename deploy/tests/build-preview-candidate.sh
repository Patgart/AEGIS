#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# TEST ONLY (COORD-20261217-PO-011): builds the disposable packaged-preview candidate from an app
# image and a frontend build (npm run build output). No network during the build.
# Usage: build-preview-candidate.sh <app-image> <frontend-dist> <new-context-dir> <tag>
set -euo pipefail
[ "$#" -eq 4 ] || { echo "usage: $0 <app-image> <frontend-dist> <new-context-dir> <tag>" >&2; exit 64; }
APP=$1 DIST=$2 CTX=$3 TAG=$4
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
[ ! -e "$CTX" ] || { echo "context dir must not exist: $CTX" >&2; exit 64; }
for f in index.html appearance-init.js THIRD-PARTY-NOTICES.txt third-party-inventory.json; do
  [ -f "$DIST/$f" ] || { echo "frontend build is incomplete: $f missing" >&2; exit 1; }
done
mkdir -p "$CTX/frontend"
# The Vite manifest is a build artefact, not served; the shell loader refuses dot entries.
(cd "$DIST" && find . -type f ! -path './.vite/*' -print0 | sort -z | xargs -0 -I{} cp --parents {} "$CTX/frontend/")
chmod -R u=rwX,go=rX "$CTX/frontend"
cp "$HERE/fixtures/api-preview/candidate.Dockerfile" "$CTX/Dockerfile"
(cd "$CTX/frontend" && find . -type f | sort | xargs sha256sum) > "$CTX/frontend.sha256"
docker build --network none --build-arg "APP_IMAGE=$APP" -t "$TAG" "$CTX" >&2
docker image inspect "$TAG" --format 'candidate {{.Id}} {{.Os}}/{{.Architecture}} user={{.Config.User}}'
cat "$CTX/frontend.sha256"
