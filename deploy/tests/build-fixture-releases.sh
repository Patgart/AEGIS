#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# TEST FIXTURE builder: signs the product image as a release and builds the synthetic fixture
# releases (fixtures/app) on top of it, each as its own image and signed release directory.
# Every release is format aegis-release/1 (DEC-057): the app image and the product bundle, whose
# runtime images are the official pins of deploy/bundle/compose.yaml.
# fidentity (PO-004, test only) adds the identity app (backend/identity, backend/apidev) to the product
# image under a test-only settings module and URL configuration, with a scratch copy of the bundle that
# passes the client-address attestation and a synthetic key ring to the app; see fixtures/identity.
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
# PO-006 (WP-004 O1 proxy integration), each f2's apps and migrations in its own image:
#   fedge      the product bundle (edge plan), a good update target from f2pre
#   fbadcaddy  a scratch bundle whose Caddyfile no longer sets X-Aegis-Client-Ip (guard must refuse)
#   fbadedge   a scratch bundle that puts Caddy on the edge gateway address (plan check must refuse)
#   fnoappedge a scratch bundle whose app joins only the backend network (F-092 attachment check must refuse)
#   f2pre      f2's image with the bundle files from before the integration, without aegis_edge.py
#   fmanaged   f2's image (registers as f2) with the bundle files of DEV-089 to DEV-092: the edge
#              plan, but networks that Compose manages (F-091 / DEC-071 legacy transitions)
for r in fedge fbadcaddy fbadedge fnoappedge; do
  docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg "FIXTURE_RELEASE=$r" \
    -t "aegis-fixture:$r-${BASE_ID:7:12}" "$HERE/fixtures/app" >/dev/null
done
bash "$HERE/../release/build-release.sh" "aegis-fixture:fedge-${BASE_ID:7:12}" "$OUT/fedge" "$KEY" "$@"
BAD_BUNDLE=$(mktemp -d); PRE_BUNDLE=$(mktemp -d); trap 'rm -rf "$DBPIN_BUNDLE" "$BAD_BUNDLE" "$PRE_BUNDLE"' EXIT
cp -a "$HERE/../bundle/." "$BAD_BUNDLE/"
grep -q '^		header_up X-Aegis-Client-Ip {client_ip}$' "$BAD_BUNDLE/caddy/Caddyfile"
sed -i '/^		header_up X-Aegis-Client-Ip {client_ip}$/d' "$BAD_BUNDLE/caddy/Caddyfile"
if grep -q 'X-Aegis-Client-Ip {client_ip}' "$BAD_BUNDLE/caddy/Caddyfile"; then exit 1; fi
bash "$HERE/../release/build-release.sh" "aegis-fixture:fbadcaddy-${BASE_ID:7:12}" "$OUT/fbadcaddy" "$KEY" "$@" --bundle "$BAD_BUNDLE"
rm -rf "${BAD_BUNDLE:?}"/* && cp -a "$HERE/../bundle/." "$BAD_BUNDLE/"
sed -i 's|ipv4_address: ${AEGIS_PROXY_PEER4:?set by aegisctl}|ipv4_address: ${AEGIS_EDGE_GATEWAY4:?set by aegisctl}|' "$BAD_BUNDLE/compose.yaml"
grep -q 'ipv4_address: ${AEGIS_EDGE_GATEWAY4' "$BAD_BUNDLE/compose.yaml"
bash "$HERE/../release/build-release.sh" "aegis-fixture:fbadedge-${BASE_ID:7:12}" "$OUT/fbadedge" "$KEY" "$@" --bundle "$BAD_BUNDLE"
rm -rf "${BAD_BUNDLE:?}"/* && cp -a "$HERE/../bundle/." "$BAD_BUNDLE/"
[ "$(grep -c '^    networks: \[backend, edge\]$' "$BAD_BUNDLE/compose.yaml")" = 1 ]
sed -i 's|^    networks: \[backend, edge\]$|    networks: [backend]|' "$BAD_BUNDLE/compose.yaml"
bash "$HERE/../release/build-release.sh" "aegis-fixture:fnoappedge-${BASE_ID:7:12}" "$OUT/fnoappedge" "$KEY" "$@" --bundle "$BAD_BUNDLE"
rm -rf "${BAD_BUNDLE:?}"/* && cp -a "$HERE/../bundle/." "$BAD_BUNDLE/"
cp "$HERE/fixtures/managed-net-bundle/compose.yaml" "$HERE/fixtures/managed-net-bundle/compose.ipv6.yaml" "$BAD_BUNDLE/"
grep -q '^    external: true$' "$BAD_BUNDLE/compose.yaml" && exit 1
bash "$HERE/../release/build-release.sh" "aegis-fixture:f2-${BASE_ID:7:12}" "$OUT/fmanaged" "$KEY" "$@" --bundle "$BAD_BUNDLE"
cp -a "$HERE/../bundle/." "$PRE_BUNDLE/"
cp "$HERE/fixtures/pre-edge-bundle/compose.yaml" "$HERE/fixtures/pre-edge-bundle/compose.ipv6.yaml" "$PRE_BUNDLE/"
cp "$HERE/fixtures/pre-edge-bundle/caddy/Caddyfile" "$PRE_BUNDLE/caddy/Caddyfile"
rm -f "$PRE_BUNDLE"/caddy/trust-*.caddy
bash "$HERE/../release/build-release.sh" "aegis-fixture:f2-${BASE_ID:7:12}" "$OUT/f2pre" "$KEY" "$@" --bundle "$PRE_BUNDLE" --no-edge
# PO-004 (WP-004 isolated identity integration): fidentity is the product image plus the existing
# identity and apidev packages and a fixture settings module (fixtures/identity), shipped with a
# scratch bundle whose app also receives the installer-rendered client trust and a test key ring
# mount (fixtures/identity/patch-bundle.py). Test-only: the product image and bundle are unchanged.
ID_CTX=$(mktemp -d); ID_BUNDLE=$(mktemp -d); trap 'rm -rf "$DBPIN_BUNDLE" "$BAD_BUNDLE" "$PRE_BUNDLE" "$ID_CTX" "$ID_BUNDLE"' EXIT
cp -a "$HERE/fixtures/identity/." "$ID_CTX/"; rm -f "$ID_CTX/patch-bundle.py"
cp -a "$HERE/../../backend/identity" "$HERE/../../backend/apidev" "$HERE/../../backend/identity_sessionproof" "$ID_CTX/"
find "$ID_CTX" -name __pycache__ -prune -exec rm -rf {} +
docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" -t "aegis-fixture:fidentity-${BASE_ID:7:12}" "$ID_CTX" >/dev/null
cp -a "$HERE/../bundle/." "$ID_BUNDLE/"
python3 -I "$HERE/fixtures/identity/patch-bundle.py" "$ID_BUNDLE"
bash "$HERE/../release/build-release.sh" "aegis-fixture:fidentity-${BASE_ID:7:12}" "$OUT/fidentity" "$KEY" "$@" --bundle "$ID_BUNDLE"
echo "$REL" > "$OUT/PRODUCT_RELEASE"
