#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# DEC-083 (WP-004 isolated full-build candidate): build the candidate image and its signed release
# directory with the actual build tooling. Disposable and non-distributed: the release is signed
# with the caller's key (the deployment suite's throwaway key) and installed only into disposable
# test installations.
#   1. deploy/release/build-image.sh: the product image build from this checkout, with the
#      candidate shell (frontend/scripts/build-identity-candidate.mjs output) as its frontend;
#   2. deploy/candidate/Dockerfile: the reviewed identity chain and the candidate settings on top;
#   3. a scratch copy of the product bundle patched by deploy/candidate/patch-bundle.py;
#   4. deploy/release/build-release.sh: the signed release (aegis-release/1, DEC-057).
# Usage: build-candidate.sh <candidate-frontend-dir> <new-work-dir> <out-release-dir> <signing-key>
#        <system|binary> [--development]
set -euo pipefail
[ "$#" -ge 5 ] || { echo "usage: $0 <candidate-frontend-dir> <new-work-dir> <out-release-dir> <signing-key> <system|binary> [--development]" >&2; exit 64; }
FRONT=$1 WORK=$2 OUT=$3 KEY=$4 IMPL=$5; shift 5
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
REPO=$(cd "$HERE/../.." && pwd -P)
[ ! -e "$WORK" ] || { echo "work dir must not exist: $WORK" >&2; exit 64; }
[ -f "$FRONT/index.html" ] && grep -q 'DEC-083' "$FRONT/index.html" || { echo "not a candidate frontend build: $FRONT" >&2; exit 64; }
mkdir -p "$WORK/layer" "$WORK/bundle"
BASE_TAG="aegis-candidate-base:$(date +%s)$RANDOM"
AEGIS_FRONTEND_DIST="$FRONT" bash "$REPO/deploy/release/build-image.sh" "$WORK/image" "$BASE_TAG" "$IMPL"
cp -a "$REPO/backend/identity" "$REPO/backend/apidev" "$WORK/layer/"
cp "$HERE/Dockerfile" "$HERE/aegis-candidate-serve" "$WORK/layer/"
find "$WORK/layer" -name __pycache__ -prune -exec rm -rf {} +
BASE_ID=$(docker image inspect "$BASE_TAG" --format '{{.Id}}')
TAG="aegis-candidate:${BASE_ID:7:12}"
docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" -t "$TAG" "$WORK/layer" >/dev/null
docker rmi -f "$BASE_TAG" >/dev/null
cp -a "$REPO/deploy/bundle/." "$WORK/bundle/"
python3 -I "$HERE/patch-bundle.py" "$WORK/bundle"
bash "$REPO/deploy/release/build-release.sh" "$TAG" "$OUT" "$KEY" "$@" --bundle "$WORK/bundle"
docker image inspect "$TAG" --format 'candidate image {{.Id}} {{.Os}}/{{.Architecture}} user={{.Config.User}} version={{index .Config.Labels "org.opencontainers.image.version"}}'
