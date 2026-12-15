#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# TEST FIXTURE builder: signs the product image as a release and builds the synthetic fixture
# releases (fixtures/app) on top of it, each as its own image and signed release directory.
# Usage: build-fixture-releases.sh <product-image> <new-out-dir> <signing-key> [--development]
# Image remediation candidate mode (COORD-20261214-PO-014, COORD-20261215-PO-001/DEC-055): with
# AEGIS_CANDIDATE_DB_IMAGE and AEGIS_CANDIDATE_PROXY_IMAGE set (local image ids), the product
# release stays format aegis-release/1 with the product bundle (official images, registry pins),
# and every fixture release is a format aegis-release/2 multi-image release that carries the
# candidates and the pinned proxy-init image as signed archives (build-release.sh --service), so
# installing the product and updating to a fixture is a real official-to-candidate change and a
# format 1 to 2 upgrade; fdbpin then carries the official PostgreSQL image again (rollback).
set -euo pipefail
[ "$#" -ge 3 ] || { echo "usage: $0 <product-image> <new-out-dir> <signing-key> [--development]" >&2; exit 64; }
BASE=$1 OUT=$2 KEY=$3 DEV=${4:-}
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
[ ! -e "$OUT" ] || { echo "output dir must not exist: $OUT" >&2; exit 64; }
mkdir -p "$OUT"
BASE_ID=$(docker image inspect "$BASE" --format '{{.Id}}')
REL=$(docker run --rm --network none -e AEGIS_SECRET_KEY="$(head -c 48 /dev/urandom | base64 | tr -d '\n/+=')" "$BASE_ID" \
  python -c 'import json;print(json.load(open("/app/src/aegis/release_manifest.json"))["release"])')
bash "$HERE/../release/build-release.sh" "$BASE_ID" "$OUT/$REL" "$KEY" $DEV
DB_REF=$(sed -n '/^  db:/,/^  [a-z]/s/^    image: //p' "$HERE/../bundle/compose.yaml")
PI_REF=$(sed -n '/^  proxy-init:/,/^  [a-z]/s/^    image: //p' "$HERE/../bundle/compose.yaml")
SVC=(); CAND=
if [ -n "${AEGIS_CANDIDATE_DB_IMAGE:-}" ] || [ -n "${AEGIS_CANDIDATE_PROXY_IMAGE:-}" ]; then
  CAND=1
  : "${AEGIS_CANDIDATE_DB_IMAGE:?both candidate images are needed}" "${AEGIS_CANDIDATE_PROXY_IMAGE:?both candidate images are needed}"
  docker image inspect "$PI_REF" >/dev/null 2>&1 || docker pull -q "$PI_REF" >/dev/null
  SVC=(--service "db=$AEGIS_CANDIDATE_DB_IMAGE" --service "proxy=$AEGIS_CANDIDATE_PROXY_IMAGE" --service "proxy-init=$PI_REF")
  echo "fixture releases (aegis-release/2) carry: db $AEGIS_CANDIDATE_DB_IMAGE proxy $AEGIS_CANDIDATE_PROXY_IMAGE proxy-init $PI_REF"
fi
BASE_TAG="aegis-fixture-base:${BASE_ID:7:12}"   # BuildKit's FROM needs a reference, not an id
docker tag "$BASE_ID" "$BASE_TAG"
for r in f1 f2 ffail fpartial fpartialfix fpartialbad fnonatomic fslow; do
  docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg "FIXTURE_RELEASE=$r" \
    -t "aegis-fixture:$r-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
  bash "$HERE/../release/build-release.sh" "aegis-fixture:$r-${BASE_ID:7:12}" "$OUT/$r" "$KEY" $DEV "${SVC[@]}"
done
# Twins (F-016): validly signed, same release name and migrations, different image identity.
for r in f2 fpartialfix; do
  docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg "FIXTURE_RELEASE=$r" \
    --build-arg FIXTURE_VARIANT=twin -t "aegis-fixture:$r-twin-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
  bash "$HERE/../release/build-release.sh" "aegis-fixture:$r-twin-${BASE_ID:7:12}" "$OUT/$r-twin" "$KEY" $DEV "${SVC[@]}"
done
# fdbpin (F-015): fpartialfix's application with another database image than the other fixtures,
# referenced so that the container's image is known. It is a format aegis-release/2 release (a
# format-1 bundle must pin registry digests): normally it carries the product's PostgreSQL image
# plus a fixture label, with the product's proxy images; in candidate mode the official PostgreSQL
# image itself with the candidate proxy, i.e. a rollback from the candidate.
docker image inspect "$DB_REF" >/dev/null 2>&1 || docker pull -q "$DB_REF" >/dev/null
docker image inspect "$PI_REF" >/dev/null 2>&1 || docker pull -q "$PI_REF" >/dev/null
docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg FIXTURE_RELEASE=fdbpin \
  -t "aegis-fixture:fdbpin-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
if [ -n "$CAND" ]; then
  DBPIN_ID=$(docker image inspect "$DB_REF" --format '{{.Id}}'); DBPIN_PROXY=$AEGIS_CANDIDATE_PROXY_IMAGE
else
  DBPIN_CTX=$(mktemp -d)
  printf 'FROM %s\nLABEL org.aegis.test-fixture="db-pin"\n' "$DB_REF" > "$DBPIN_CTX/Dockerfile"
  DBPIN_ID=$(docker build -q "$DBPIN_CTX"); rm -rf "$DBPIN_CTX"
  DBPIN_PROXY=$(sed -n '/^  proxy:/,/^  [a-z]/s/^    image: //p' "$HERE/../bundle/compose.yaml")
  docker image inspect "$DBPIN_PROXY" >/dev/null 2>&1 || docker pull -q "$DBPIN_PROXY" >/dev/null
fi
bash "$HERE/../release/build-release.sh" "aegis-fixture:fdbpin-${BASE_ID:7:12}" "$OUT/fdbpin" "$KEY" $DEV \
  --service "db=$DBPIN_ID" --service "proxy=$DBPIN_PROXY" --service "proxy-init=$PI_REF"
echo "$DBPIN_ID" > "$OUT/fdbpin/DB_IMAGE_ID"
echo "$REL" > "$OUT/PRODUCT_RELEASE"
