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
# DEC-085: every fixture image is the product image, which carries identity; its app refuses to
# start in integrated mode without the client trust the installer renders (ADR-034 D7). The
# bundle files from before the integration (fmanaged, f2pre) never passed it to the app, so their
# scratch copies get exactly that one line (the integrated value unless the installer renders
# another); the committed fixture files stay as released.
legacy_client_trust(){
  python3 -I - "$1" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
anchor = "      AEGIS_DB_PASSWORD_FILE: /run/secrets/db_app_password\n"
assert text.count(anchor) == 1, "app anchor"
text = text.replace(anchor, anchor + "      AEGIS_CLIENT_TRUST: ${AEGIS_CLIENT_TRUST:-none}\n")
open(path, "w", encoding="utf-8").write(text)
PY
}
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
legacy_client_trust "$BAD_BUNDLE/compose.yaml"
bash "$HERE/../release/build-release.sh" "aegis-fixture:f2-${BASE_ID:7:12}" "$OUT/fmanaged" "$KEY" "$@" --bundle "$BAD_BUNDLE"
cp -a "$HERE/../bundle/." "$PRE_BUNDLE/"
cp "$HERE/fixtures/pre-edge-bundle/compose.yaml" "$HERE/fixtures/pre-edge-bundle/compose.ipv6.yaml" "$PRE_BUNDLE/"
cp "$HERE/fixtures/pre-edge-bundle/caddy/Caddyfile" "$PRE_BUNDLE/caddy/Caddyfile"
rm -f "$PRE_BUNDLE"/caddy/trust-*.caddy
legacy_client_trust "$PRE_BUNDLE/compose.yaml"
bash "$HERE/../release/build-release.sh" "aegis-fixture:f2-${BASE_ID:7:12}" "$OUT/f2pre" "$KEY" "$@" --bundle "$PRE_BUNDLE" --no-edge
# PO-004 (WP-004 isolated identity integration): fidentity is the product image plus the existing
# identity and apidev packages and a fixture settings module (fixtures/identity), shipped with a
# scratch copy of the product bundle (since DEC-085 it carries the client trust and the key ring
# mount) without the app's source policy line, which the fixture profiles never received
# (fixtures/identity/patch-bundle.py). Test-only: the product image and bundle are unchanged.
ID_CTX=$(mktemp -d); ID_BUNDLE=$(mktemp -d); trap 'rm -rf "$DBPIN_BUNDLE" "$BAD_BUNDLE" "$PRE_BUNDLE" "$ID_CTX" "$ID_BUNDLE"' EXIT
cp -a "$HERE/fixtures/identity/." "$ID_CTX/"; rm -f "$ID_CTX/patch-bundle.py"
cp -a "$HERE/../../backend/identity" "$HERE/../../backend/apidev" "$ID_CTX/"
find "$ID_CTX" -name __pycache__ -prune -exec rm -rf {} +
docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" -t "aegis-fixture:fidentity-${BASE_ID:7:12}" "$ID_CTX" >/dev/null
cp -a "$HERE/../bundle/." "$ID_BUNDLE/"
python3 -I "$HERE/fixtures/identity/patch-bundle.py" "$ID_BUNDLE"
bash "$HERE/../release/build-release.sh" "aegis-fixture:fidentity-${BASE_ID:7:12}" "$OUT/fidentity" "$KEY" "$@" --bundle "$ID_BUNDLE"
# PO-010 (DEC-076, test only): the installer's session invalidation needs an ordinary identity update
# that keeps sessions (fidnext: one expand-safe migration), an identity-bearing update that ends in
# RESTORE_REQUIRED (fidbroken: plus a non-atomic migration that commits and fails) and the identity
# release that ran Django's raw-key session engine before the digest store (fidlegacy: the fixture,
# identity and apidev exactly as reviewed in DEV-095 at LEGACY_REV, 19 migrations, renamed only).
for v in fidnext fidbroken; do
  docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" --build-arg "IDENTITY_VARIANT=$v" \
    -t "aegis-fixture:$v-${BASE_ID:7:12}" "$ID_CTX" >/dev/null
  bash "$HERE/../release/build-release.sh" "aegis-fixture:$v-${BASE_ID:7:12}" "$OUT/$v" "$KEY" "$@" --bundle "$ID_BUNDLE"
done
LEGACY_REV=79dcdcef996dd93f43a57bd43657351d2af31d2da7cc68911659bd7cab4d194f
LEGACY_CTX=$(mktemp -d); trap 'rm -rf "$DBPIN_BUNDLE" "$BAD_BUNDLE" "$PRE_BUNDLE" "$ID_CTX" "$ID_BUNDLE" "$LEGACY_CTX"' EXIT
git -C "$HERE/../.." cat-file -e "$LEGACY_REV" 2>/dev/null || git -C "$HERE/../.." fetch -q --no-tags --depth 1 origin "$LEGACY_REV"
git -C "$HERE/../.." archive "$LEGACY_REV" deploy/tests/fixtures/identity backend/identity backend/apidev backend/src/aegis | tar -x -C "$LEGACY_CTX"
mv "$LEGACY_CTX/backend/identity" "$LEGACY_CTX/backend/apidev" "$LEGACY_CTX/backend/src/aegis" "$LEGACY_CTX/deploy/tests/fixtures/identity/aegis_identity_fixture" "$LEGACY_CTX/"
# The operations package (aegis.ops: locked migration, gates, table fingerprints) is the product's
# deployment machinery, not part of the legacy identity profile: it stays the product's own, so the
# legacy release's capture and recovery gate use the same rules (F-098) as every other release.
rm -rf "${LEGACY_CTX:?}/aegis/ops"; cp -r "$HERE/../../backend/src/aegis/ops" "$LEGACY_CTX/aegis/ops"
find "$LEGACY_CTX/aegis/ops" -name __pycache__ -prune -exec rm -rf {} +
cp "$LEGACY_CTX/deploy/tests/fixtures/identity/Dockerfile" "$LEGACY_CTX/deploy/tests/fixtures/identity/identity-serve" "$LEGACY_CTX/"
python3 -I - "$LEGACY_CTX" <<'PY'
import json, pathlib, sys
ctx = pathlib.Path(sys.argv[1])
man = ctx / "aegis_identity_fixture" / "manifest.json"
data = json.loads(man.read_text())
assert data["release"] == "fidentity" and len(data["migrations"]) == 19, data
assert not any(m.startswith("identity.0005") for m in data["migrations"])
data["release"] = "fidlegacy"
man.write_text(json.dumps(data, indent=1) + "\n")
dockerfile = ctx / "Dockerfile"
text = dockerfile.read_text()
assert text.count('org.opencontainers.image.version="fidentity"') == 1
text = text.replace('image.version="fidentity"', 'image.version="fidlegacy"')
# DEC-085: the product image now ships identity (with identity.0005) and installs it in
# aegis.settings itself; the legacy identity profile adds identity on top of the product settings
# of its own revision. A COPY would merge into the product's directories (leaving 0005 and newer
# modules behind), so both are removed first and the legacy release carries that revision's aegis
# (except aegis.ops, above) and identity packages.
anchor = "COPY --chown=root:root identity/ /app/src/identity/\n"
assert text.count(anchor) == 1
legacy = ("USER root\nRUN rm -rf /app/src/identity /app/src/aegis\nUSER 10001:10001\n"
          "COPY --chown=root:root aegis/ /app/src/aegis/\n")
dockerfile.write_text(text.replace(anchor, legacy + anchor))
print("fidlegacy: 19 migrations, raw-key database sessions (aegis and identity at the legacy revision)")
PY
docker build -q --network none --build-arg "BASE_IMAGE=$BASE_TAG" -t "aegis-fixture:fidlegacy-${BASE_ID:7:12}" "$LEGACY_CTX" >/dev/null
bash "$HERE/../release/build-release.sh" "aegis-fixture:fidlegacy-${BASE_ID:7:12}" "$OUT/fidlegacy" "$KEY" "$@" --bundle "$ID_BUNDLE"
echo "$REL" > "$OUT/PRODUCT_RELEASE"
