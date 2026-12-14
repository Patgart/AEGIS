#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# TEST FIXTURE builder: signs the product image as a release and builds the synthetic fixture
# releases (fixtures/app) on top of it, each as its own image and signed release directory.
# Usage: build-fixture-releases.sh <product-image> <new-out-dir> <signing-key> [--development]
# Image remediation candidate mode (COORD-20261214-PO-014): with AEGIS_CANDIDATE_DB_IMAGE and
# AEGIS_CANDIDATE_PROXY_IMAGE set (local image ids), the product release keeps the product bundle
# (official images) and every fixture release is built from a scratch copy of the bundle whose db
# and proxy services pin the candidates, so installing the product and updating to a fixture is a
# real official-to-candidate change; fdbpin then pins the official PostgreSQL image again (rollback).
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
PROXY_REF=$(sed -n '/^  proxy:/,/^  [a-z]/s/^    image: //p' "$HERE/../bundle/compose.yaml")
FIXREL="$HERE/../release"; FIXDB=$DB_REF; CAND_SRC=
if [ -n "${AEGIS_CANDIDATE_DB_IMAGE:-}" ] || [ -n "${AEGIS_CANDIDATE_PROXY_IMAGE:-}" ]; then
  FIXDB=${AEGIS_CANDIDATE_DB_IMAGE:?both candidate images are needed}
  CAND_SRC=$(mktemp -d); cp -a "$HERE/../release" "$HERE/../bundle" "$CAND_SRC/"
  sed -i "s|^    image: $DB_REF\$|    image: $FIXDB|; s|^    image: $PROXY_REF\$|    image: ${AEGIS_CANDIDATE_PROXY_IMAGE:?both candidate images are needed}|" "$CAND_SRC/bundle/compose.yaml"
  [ "$(grep -cE "^    image: ($FIXDB|$AEGIS_CANDIDATE_PROXY_IMAGE)\$" "$CAND_SRC/bundle/compose.yaml")" = 2 ]
  FIXREL="$CAND_SRC/release"
  echo "fixture releases pin the candidates: db $FIXDB proxy $AEGIS_CANDIDATE_PROXY_IMAGE"
fi
BASE_TAG="aegis-fixture-base:${BASE_ID:7:12}"   # BuildKit's FROM needs a reference, not an id
docker tag "$BASE_ID" "$BASE_TAG"
for r in f1 f2 ffail fpartial fpartialfix fpartialbad fnonatomic fslow; do
  docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg "FIXTURE_RELEASE=$r" \
    -t "aegis-fixture:$r-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
  bash "$FIXREL/build-release.sh" "aegis-fixture:$r-${BASE_ID:7:12}" "$OUT/$r" "$KEY" $DEV
done
# Twins (F-016): validly signed, same release name and migrations, different image identity.
for r in f2 fpartialfix; do
  docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg "FIXTURE_RELEASE=$r" \
    --build-arg FIXTURE_VARIANT=twin -t "aegis-fixture:$r-twin-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
  bash "$FIXREL/build-release.sh" "aegis-fixture:$r-twin-${BASE_ID:7:12}" "$OUT/$r-twin" "$KEY" $DEV
done
# fdbpin (F-015): fpartialfix's application in a bundle whose database service pins another image
# than the other fixtures, referenced so that the container's image is known: normally the
# product's PostgreSQL image plus a fixture label (by image id); in candidate mode the official
# image itself (its pinned reference), i.e. a rollback from the candidate. Built from a scratch
# copy of the fixtures' bundle and release tooling; the product bundle is not changed.
docker image inspect "$DB_REF" >/dev/null 2>&1 || docker pull -q "$DB_REF" >/dev/null
DBPIN_SRC=$(mktemp -d); cp -a "$FIXREL/../release" "$FIXREL/../bundle" "$DBPIN_SRC/"
if [ -n "$CAND_SRC" ]; then
  DBPIN_REF=$DB_REF; DBPIN_ID=$(docker image inspect "$DB_REF" --format '{{.Id}}')
else
  printf 'FROM %s\nLABEL org.aegis.test-fixture="db-pin"\n' "$DB_REF" > "$DBPIN_SRC/Dockerfile.db"
  DBPIN_ID=$(docker build -q -f "$DBPIN_SRC/Dockerfile.db" "$DBPIN_SRC"); DBPIN_REF=$DBPIN_ID
fi
sed -i "s|^    image: $FIXDB\$|    image: $DBPIN_REF|" "$DBPIN_SRC/bundle/compose.yaml"
grep -q "^    image: $DBPIN_REF\$" "$DBPIN_SRC/bundle/compose.yaml"
docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg FIXTURE_RELEASE=fdbpin \
  -t "aegis-fixture:fdbpin-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
bash "$DBPIN_SRC/release/build-release.sh" "aegis-fixture:fdbpin-${BASE_ID:7:12}" "$OUT/fdbpin" "$KEY" $DEV
echo "$DBPIN_ID" > "$OUT/fdbpin/DB_IMAGE_ID"
rm -rf "$DBPIN_SRC" ${CAND_SRC:+"$CAND_SRC"}
echo "$REL" > "$OUT/PRODUCT_RELEASE"
