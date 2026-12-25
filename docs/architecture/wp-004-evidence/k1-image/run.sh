#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Disposable K1 runtime-image probe (COORD-20261220-PO-010). Not product code; nothing is
# pushed or published. Builds ./Dockerfile on the native platform from the product base image
# with the exact hash-locked wheels of ../k1-probe/requirements.txt, then:
#   A. key lifecycle as the non-root product principal (UID 10001), read-only root filesystem,
#      no capabilities, no network: init, seal, rotate, backup, rewrap, retire, restore;
#      fail-closed cases: data restored without its ring, mismatched ring, other principal;
#   B. SBOM with the pinned Syft: is the OpenSSL statically linked into cryptography visible?
#   C. explicit inventory: a CycloneDX component for that OpenSSL (version read at runtime),
#      merged into the SBOM; scanned with the pinned Grype; a control with an old OpenSSL
#      version proves the scanner assesses the component;
#   D. the SEC-009 policy gate (deploy/security/check-scan.py) on the merged scan.
# Usage (repository root): bash docs/architecture/wp-004-evidence/k1-image/run.sh <out dir>
set -uo pipefail
out=$(realpath -m "${1:?usage: run.sh <out dir>}")
mkdir -p "$out"
REPO=$(git rev-parse --show-toplevel)
# shellcheck source=/dev/null
. "$REPO/deploy/security/scanners.env"
BASE=$(sed -n 's/^ARG BASE=//p' "$REPO/deploy/image/Dockerfile")
PLATFORM=$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}')
IMG=aegis-k1-probe:local
P=k1p$$
fail=0
note() { printf '\n## %s\n' "$*"; }
expect() { # expect <exit code> <command...>
  local want=$1 rc
  shift
  printf '+ %s\n' "$*"
  "$@"
  rc=$?
  if [ "$rc" = "$want" ]; then echo "PASS exit $rc (expected $want)"; else echo "FAIL exit $rc (expected $want)"; fail=1; fi
}
cleanup() {
  docker volume rm -f "$P-keys" "$P-data" "$P-keys-bak" "$P-data-bak" "$P-keys-res" "$P-data-res" "$P-empty" >/dev/null 2>&1
  docker image rm -f "$IMG" >/dev/null 2>&1
}
trap cleanup EXIT
SEC=(--rm --read-only --cap-drop ALL --security-opt no-new-privileges --network none)
k1() { # k1 <keys volume> <data volume> <args...> as the image's principal (10001)
  local kv=$1 dv=$2
  shift 2
  docker run "${SEC[@]}" -v "$kv:/run/aegis-k1" -v "$dv:/data" "$IMG" "$@"
}

note "build ($PLATFORM, base $BASE, HEAD $(git -C "$REPO" rev-parse HEAD))"
CTX=$(mktemp -d)
EV="$REPO/docs/architecture/wp-004-evidence"
cp "$EV/k1-image/Dockerfile" "$EV/k1-image/k1_runtime.py" "$EV/k1-probe/requirements.txt" "$CTX/"
case "${PLATFORM#linux/}" in amd64) M=x86_64 ;; arm64) M=aarch64 ;; *) echo "unsupported $PLATFORM"; exit 1 ;; esac
PYV=$(docker run --rm --network none --entrypoint python3 "$BASE" -c 'import sys;print(f"{sys.version_info[0]}{sys.version_info[1]}")') \
  || { echo "FAIL base image not available"; exit 1; }
echo "+ pip download (hash-checked, binary only) for cp$PYV on $M"
python3 -m pip download -q --disable-pip-version-check --require-hashes --only-binary=:all: --no-deps \
  --implementation cp --python-version "$PYV" --platform "manylinux_2_34_$M" --platform "manylinux_2_28_$M" \
  --platform "manylinux_2_17_$M" --platform "manylinux2014_$M" -d "$CTX/wheels" -r "$CTX/requirements.txt" \
  || { echo "FAIL wheel download"; exit 1; }
(cd "$CTX/wheels" && sha256sum ./*.whl)
expect 0 docker build -q -f "$CTX/Dockerfile" --build-arg "BASE=$BASE" -t "$IMG" "$CTX"
rm -rf "$CTX"
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "FAIL build; stopping"; exit 1; }
docker image inspect "$IMG" --format 'image {{.Id}} user {{.Config.User}} platform {{.Os}}/{{.Architecture}}'
for v in keys data keys-bak data-bak keys-res data-res empty; do docker volume create "$P-$v" >/dev/null; done
# Volume preparation only (root, then never again): hand the empty volumes to UID 10001.
docker run --rm --user 0 --entrypoint chown -v "$P-keys:/a" -v "$P-data:/b" -v "$P-keys-bak:/c" -v "$P-data-bak:/d" \
  -v "$P-keys-res:/e" -v "$P-data-res:/f" -v "$P-empty:/g" "$IMG" 10001:10001 /a /b /c /d /e /f /g

note "A. key lifecycle as the non-root runtime principal"
expect 0 k1 "$P-keys" "$P-data" report
expect 0 k1 "$P-keys" "$P-data" init
expect 0 k1 "$P-keys" "$P-data" seal 20
expect 0 k1 "$P-keys" "$P-data" open
expect 0 k1 "$P-keys" "$P-data" rotate
expect 0 k1 "$P-keys" "$P-data" seal 5
expect 0 k1 "$P-keys" "$P-data" open
echo "+ backup: key ring and data copied together by the runtime principal"
docker run "${SEC[@]}" --entrypoint cp -v "$P-keys:/s/k:ro" -v "$P-keys-bak:/t/k" "$IMG" -a /s/k/. /t/k/
docker run "${SEC[@]}" --entrypoint cp -v "$P-data:/s/d:ro" -v "$P-data-bak:/t/d" "$IMG" -a /s/d/. /t/d/
expect 0 k1 "$P-keys" "$P-data" rewrap
expect 0 k1 "$P-keys" "$P-data" retire
expect 0 k1 "$P-keys" "$P-data" open
echo "+ restore the backup into new volumes"
docker run "${SEC[@]}" --entrypoint cp -v "$P-keys-bak:/s/k:ro" -v "$P-keys-res:/t/k" "$IMG" -a /s/k/. /t/k/
docker run "${SEC[@]}" --entrypoint cp -v "$P-data-bak:/s/d:ro" -v "$P-data-res:/t/d" "$IMG" -a /s/d/. /t/d/
expect 0 k1 "$P-keys-res" "$P-data-res" open
echo "+ restored data without its key ring: must fail closed"
expect 3 k1 "$P-empty" "$P-data-res" open
echo "+ restored (pre-rotation) data with the live, retired ring: must fail closed"
expect 3 k1 "$P-keys" "$P-data-res" open
echo "+ another non-root principal (10002) cannot read the ring: must fail closed"
expect 3 docker run "${SEC[@]}" --user 10002:10002 -v "$P-keys:/run/aegis-k1" -v "$P-data:/data" "$IMG" open
docker run "${SEC[@]}" --entrypoint ls -v "$P-keys:/run/aegis-k1:ro" "$IMG" -ln /run/aegis-k1

note "B. SBOM of the probe image with the pinned Syft"
docker save -o "$out/k1-image.tar" "$IMG"
expect 0 docker run --rm --network none -v "$out:/work" "$SYFT_IMAGE" docker-archive:/work/k1-image.tar \
  -o cyclonedx-json=/work/k1-image.cdx.json -o syft-table=/work/k1-image.syft.txt
grep -iE '^(NAME|cryptography|cffi|pycparser|openssl|libssl)' "$out/k1-image.syft.txt"
python3 - "$out/k1-image.cdx.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
comps = d.get("components", [])
def loc(c):
    return [p["value"] for p in c.get("properties", []) if p.get("name", "").endswith(":location:0:path")]
crypt = [c for c in comps if c.get("name") == "cryptography"]
ossl = [c for c in comps if "openssl" in c.get("name", "").lower() or "libssl" in c.get("name", "").lower()]
in_wheel = [c for c in comps if any("/opt/k1/" in p and "cryptography" in p and p.endswith(".so") for p in loc(c))]
print("cryptography components:", [(c.get("name"), c.get("version"), c.get("purl")) for c in crypt])
print("openssl/libssl components:", [(c.get("name"), c.get("version"), loc(c)) for c in ossl])
print("components located in the cryptography native module:", [(c.get("name"), c.get("version")) for c in in_wheel])
print("VISIBILITY:", "bundled OpenSSL catalogued" if in_wheel else
      "bundled OpenSSL NOT catalogued by Syft (only the Debian libssl of the base, if any, is listed)")
PY

note "C. explicit inventory of the bundled OpenSSL, merged and scanned"
expect 0 k1 "$P-keys" "$P-data" inventory /data/openssl.cdx.json
docker run "${SEC[@]}" --entrypoint cat -v "$P-data:/data:ro" "$IMG" /data/openssl.cdx.json > "$out/openssl.cdx.json"
python3 - "$out" <<'PY'
import json, sys, copy
out = sys.argv[1]
sbom = json.load(open(f"{out}/k1-image.cdx.json"))
frag = json.load(open(f"{out}/openssl.cdx.json"))["components"][0]
merged = copy.deepcopy(sbom)
merged["components"].append(frag)
json.dump(merged, open(f"{out}/k1-image+openssl.cdx.json", "w"))
ctrl = copy.deepcopy(sbom)
old = copy.deepcopy(frag)
old.update({"bom-ref": "control-openssl-3.0.0", "version": "3.0.0", "purl": "pkg:generic/openssl@3.0.0",
            "cpe": "cpe:2.3:a:openssl:openssl:3.0.0:*:*:*:*:*:*:*"})
ctrl["components"] = [old]
json.dump(ctrl, open(f"{out}/control-openssl-3.0.0.cdx.json", "w"))
print("inventory component:", frag["name"], frag["version"], frag["purl"], frag["cpe"])
PY
docker volume create "$P-grypedb" >/dev/null
G=(docker run --rm -e GRYPE_DB_CACHE_DIR=/cache -v "$P-grypedb:/cache" -v "$out:/work" "$GRYPE_IMAGE")
expect 0 "${G[@]}" sbom:/work/k1-image.cdx.json -o json --file /work/k1-image.grype.json
expect 0 "${G[@]}" sbom:/work/k1-image+openssl.cdx.json -o json --file /work/k1-image+openssl.grype.json
expect 0 "${G[@]}" sbom:/work/control-openssl-3.0.0.cdx.json -o json --file /work/control.grype.json
docker volume rm -f "$P-grypedb" >/dev/null
python3 - "$out" <<'PY'
import collections, json, os, sys
out = sys.argv[1]
def load(n):
    return json.load(open(f"{out}/{n}"))
if not all(os.path.getsize(f"{out}/{n}") for n in ("k1-image.grype.json", "k1-image+openssl.grype.json", "control.grype.json")):
    print("NOT RUN: scanner produced no result")
    sys.exit(1)
for name in ("k1-image.grype.json", "k1-image+openssl.grype.json", "control.grype.json"):
    d = load(name)
    db = d.get("descriptor", {}).get("db", {})
    built = db.get("built") or db.get("status", {}).get("built")
    sev = collections.Counter(m["vulnerability"]["severity"] for m in d["matches"])
    print(f"{name}: {len(d['matches'])} matches {dict(sev)}; grype {d.get('descriptor', {}).get('version')}; db built {built}")
    for pkg in ("cryptography", "cffi", "pycparser", "openssl"):
        ms = [m for m in d["matches"] if m["artifact"]["name"] == pkg]
        if ms or pkg == "openssl":
            print(f"  {pkg}: {len(ms)} matches", sorted({(m['vulnerability']['id'], m['vulnerability']['severity'], m['artifact']['version']) for m in ms})[:12])
ctrl = [m for m in load("control.grype.json")["matches"] if m["artifact"]["name"] == "openssl"]
print("CONTROL:", "PASS scanner matches the inventory component by CPE" if ctrl else
      "FAIL scanner did not match an old OpenSSL component: inventory not assessed")
sys.exit(0 if ctrl else 1)
PY
[ $? = 0 ] || fail=1

note "D. SEC-009 policy gate on the merged scan"
if [ ! -s "$out/k1-image+openssl.grype.json" ]; then
  echo "NOT RUN: no scan result (the vulnerability database could not be loaded)"
  fail=1
  note "result"
  echo "k1 image probe: FAIL (scan steps not run)"
  exit 1
fi
docker pull -q "$BASE" >/dev/null
docker save -o "$out/base.tar" "$BASE"
expect 0 docker run --rm --network none -v "$out:/work" "$SYFT_IMAGE" docker-archive:/work/base.tar -o cyclonedx-json=/work/base.cdx.json
ART="aegis-app/base=$BASE;libpq5=$(cat "$REPO/deploy/image/libpq5.version")"
echo "+ check-scan.py (merged SBOM, artifact scope of the app image's base; libpq5 is not installed in the probe image,"
echo "  so libpq5-scoped dispositions are reported as stale; they do not fail the gate)"
gated() { grep -E '^(Critical|High) .*(fix=fixed|disposition=-)|^fixable Critical/High|^artifact:|^grype db:' || true; }
python3 "$REPO/deploy/security/check-scan.py" "$out/k1-image+openssl.grype.json" "$REPO/deploy/security/vulnerability-dispositions.json" \
  "$ART" "$PLATFORM" system "$out/base.cdx.json" > "$out/gate-probe.txt"
gate=$?
gated < "$out/gate-probe.txt"
echo "policy gate exit $gate (probe image, merged SBOM)"
echo "+ the same gate on the unmodified base image, to attribute any gated finding"
docker volume create "$P-grypedb" >/dev/null
expect 0 "${G[@]}" sbom:/work/base.cdx.json -o json --file /work/base.grype.json
docker volume rm -f "$P-grypedb" >/dev/null
python3 "$REPO/deploy/security/check-scan.py" "$out/base.grype.json" "$REPO/deploy/security/vulnerability-dispositions.json" \
  "$ART" "$PLATFORM" system "$out/base.cdx.json" > "$out/gate-base.txt"
base_gate=$?
gated < "$out/gate-base.txt"
echo "policy gate exit $base_gate (base image alone)"
python3 - "$out/gate-probe.txt" "$out/gate-base.txt" <<'PY'
import sys
def fixable(p):
    return {l.split(" fix=")[0] for l in open(p) if l.startswith(("Critical", "High")) and "fix=fixed" in l}
probe, base = fixable(sys.argv[1]), fixable(sys.argv[2])
print("fixable Critical/High only in the probe image:", sorted(probe - base) or "none")
print("fixable Critical/High inherited from the base image:", sorted(probe & base) or "none")
print("(the product image installs deploy/image/debian-updates.txt over the base; this probe image does not)")
PY
python3 - "$out/k1-image+openssl.grype.json" "$out/base.cdx.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
base = {(c.get("name"), c.get("version")) for c in json.load(open(sys.argv[2])).get("components", [])}
added = [m for m in d["matches"] if (m["artifact"]["name"], m["artifact"]["version"]) not in base]
print("matches on components the probe adds to the base:", len(added),
      sorted({(m["artifact"]["name"], m["artifact"]["version"], m["vulnerability"]["id"], m["vulnerability"]["severity"]) for m in added})[:20])
PY
rm -f "$out/k1-image.tar" "$out/base.tar"
sha256sum "$out"/*.json
note "result"
if [ "$fail" = 0 ]; then echo "k1 image probe: PASS (policy gate exit $gate reported separately)"; else echo "k1 image probe: FAIL"; fi
exit "$fail"
