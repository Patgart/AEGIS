#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# TEST FIXTURE builder: signs the product image as a release and builds the synthetic fixture
# releases (fixtures/app) on top of it, each as its own image and signed release directory.
# Every release is format aegis-release/1 (DEC-057): the app image and the product bundle, whose
# runtime images are the official pins of deploy/bundle/compose.yaml.
# Usage: build-fixture-releases.sh <product-image> <new-out-dir> <signing-key> [--development]
#   AEGIS_TEST_FDBPIN_DB_REF  the official PostgreSQL reference fdbpin pins instead of the product's
#                             (default: FDBPIN_DB_REF below)
set -euo pipefail
[ "$#" -ge 3 ] || { echo "usage: $0 <product-image> <new-out-dir> <signing-key> [--development]" >&2; exit 64; }
BASE=$1 OUT=$2 KEY=$3; shift 3
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
[ ! -e "$OUT" ] || { echo "output dir must not exist: $OUT" >&2; exit 64; }
# fdbpin (F-015) pins another official PostgreSQL 18 build than the product: the trixie image the
# product pinned before the DEC-056/057 re-pin (same major version and C library), so updating to
# fdbpin and back is a real change of the database image between two official digests.
FDBPIN_DB_REF=${AEGIS_TEST_FDBPIN_DB_REF:-docker.io/library/postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328}
mkdir -p "$OUT"
BASE_ID=$(docker image inspect "$BASE" --format '{{.Id}}')
REL=$(docker run --rm --network none -e AEGIS_SECRET_KEY="$(head -c 48 /dev/urandom | base64 | tr -d '\n/+=')" "$BASE_ID" \
  python -c 'import json;print(json.load(open("/app/src/aegis/release_manifest.json"))["release"])')
bash "$HERE/../release/build-release.sh" "$BASE_ID" "$OUT/$REL" "$KEY" "$@"
BASE_TAG="aegis-fixture-base:${BASE_ID:7:12}"   # BuildKit's FROM needs a reference, not an id
docker tag "$BASE_ID" "$BASE_TAG"
for r in f1 f2 ffail fpartial fpartialfix fpartialbad fnonatomic fslow; do
  docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg "FIXTURE_RELEASE=$r" \
    -t "aegis-fixture:$r-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
  bash "$HERE/../release/build-release.sh" "aegis-fixture:$r-${BASE_ID:7:12}" "$OUT/$r" "$KEY" "$@"
done
# Twins (F-016): validly signed, same release name and migrations, different image identity.
for r in f2 fpartialfix; do
  docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg "FIXTURE_RELEASE=$r" \
    --build-arg FIXTURE_VARIANT=twin -t "aegis-fixture:$r-twin-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
  bash "$HERE/../release/build-release.sh" "aegis-fixture:$r-twin-${BASE_ID:7:12}" "$OUT/$r-twin" "$KEY" "$@"
done
# fdbpin: fpartialfix's application in a scratch copy of the product bundle whose db service pins
# FDBPIN_DB_REF; the product bundle is not changed.
DB_REF=$(sed -n '/^  db:/,/^  [a-z]/s/^    image: //p' "$HERE/../bundle/compose.yaml")
[ "$FDBPIN_DB_REF" != "$DB_REF" ] || { echo "fdbpin must pin another database image than the product" >&2; exit 1; }
DBPIN_BUNDLE=$(mktemp -d); trap 'rm -rf "$DBPIN_BUNDLE"' EXIT
cp -a "$HERE/../bundle/." "$DBPIN_BUNDLE/"
sed -i "s|^    image: $DB_REF\$|    image: $FDBPIN_DB_REF|" "$DBPIN_BUNDLE/compose.yaml"
grep -qx "    image: $FDBPIN_DB_REF" "$DBPIN_BUNDLE/compose.yaml"
docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg FIXTURE_RELEASE=fdbpin \
  -t "aegis-fixture:fdbpin-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
bash "$HERE/../release/build-release.sh" "aegis-fixture:fdbpin-${BASE_ID:7:12}" "$OUT/fdbpin" "$KEY" "$@" --bundle "$DBPIN_BUNDLE"
echo "$FDBPIN_DB_REF" > "$OUT/fdbpin.db-ref"
echo "$REL" > "$OUT/PRODUCT_RELEASE"
