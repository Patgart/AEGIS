#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-007 N-9 (Caddy OCSP behaviour for a `files` certificate) and N-10 (proxy egress limited to
# the ACME CA) with the pinned Caddy image, on disposable internal Docker networks. No
# privileged container, no host network, no Docker socket in any container, no internet.
#
# F-068 (COORD-20261222-PO-012): every HTTPS check verifies the certificate and host name
# against a trusted CA file (verify_get.py in the pinned Python base image of the app; no
# check disables verification). No public address is probed: isolation is shown by an
# isolated, controlled sink (its own access log counts requests) and by the routing table of
# the proxy's network namespace. Every negative check has a positive reachable control.
#   bash n9-n10.sh            (needs docker, the pinned images present, /tmp/idk1/bin/python)
set -u
here=$(cd "$(dirname "$0")" && pwd)
root="$here/../../../.."
caddy=$(sed -n 's/^ *image: \(docker.io\/library\/caddy:.*\)$/\1/p' "$root/deploy/bundle/compose.yaml")
python=$(sed -n 's/^ARG BASE=\(python:.*\)$/\1/p' "$root/deploy/image/Dockerfile")
busybox=busybox:1.37
work=$(mktemp -d /tmp/wp007-caddy.XXXX); chmod 755 "$work"
fail=0
pass() { echo "PASS $*"; }
bad() { echo "FAIL $*"; fail=1; }
cleanup() {
  docker rm -f n9-ocsp n9-caddy n10-ca n10-proxy n10-sink >/dev/null 2>&1
  docker network rm n9 n10-acme n10-app >/dev/null 2>&1
}
trap cleanup EXIT
cleanup
# verified GET from a disposable client container: $1 = --network value, $2 = URL, $3 = CA file
vget() {
  docker run --rm --network "$1" --read-only --cap-drop ALL --security-opt no-new-privileges \
    --user 65534:65534 -v "$work:/w:ro" "$python" python -I -B /w/verify_get.py "$2" "/w/$3" 3
}
echo "caddy image: $caddy"
echo "caddy version: $(docker run --rm "$caddy" caddy version)"
echo "client image: $python (verify_get.py: CERT_REQUIRED, check_hostname)"

/tmp/idk1/bin/python -I -B "$here/make_certs.py" "$work"
cp "$here/verify_get.py" "$work/"
chmod 644 "$work"/*

# ---------- N-9 ----------
docker network create --internal n9 >/dev/null
docker run -d --name n9-ocsp --network n9 --network-alias ocsp.test "$busybox" httpd -f -vv -p 8080 >/dev/null
n9_run() { # $1 = label, $2 = global options
  docker rm -f n9-caddy >/dev/null 2>&1
  printf '{\n\tadmin off\n%s}\nhttps://svc.test:8443 {\n\ttls /certs/leaf.pem /certs/leaf.key\n\trespond "ok"\n}\n' "$2" > "$work/Caddyfile.$1"
  chmod 644 "$work/Caddyfile.$1"
  before=$(docker logs n9-ocsp 2>&1 | grep -c "/ocsp")
  docker run -d --name n9-caddy --network n9 --network-alias svc.test --read-only --tmpfs /data --tmpfs /config \
    --cap-drop ALL --security-opt no-new-privileges -v "$work:/certs:ro" "$caddy" \
    caddy run --config "/certs/Caddyfile.$1" --adapter caddyfile >/dev/null
  sleep 15
  after=$(docker logs n9-ocsp 2>&1 | grep -c "/ocsp")
  echo "$1: OCSP responder requests during 15 s after start: $((after - before))"
  docker logs n9-caddy 2>&1 | grep -io '"msg":"[^"]*ocsp[^"]*"[^}]*' | head -3 | sed "s/^/  caddy log: /"
  answer=$(vget n9 https://svc.test:8443/ fixture-ca.pem)
  echo "  site, verified against the fixture CA: $answer"
  [ "$answer" = "ok 200" ] && pass "N-9 $1: the site answers with a verified certificate (control)" \
    || bad "N-9 $1: the site did not answer with a verified certificate ($answer)"
  echo $((after - before)) > "$work/hits.$1"
}
n9_run default ""
n9_run off $'\tocsp_stapling off\n'
default_hits=$(cat "$work/hits.default"); off_hits=$(cat "$work/hits.off")
[ "$default_hits" -gt 0 ] && pass "N-9 default: Caddy contacts the OCSP URL named in a files certificate ($default_hits requests)" \
  || echo "INFO N-9 default: no OCSP request observed in 15 s"
[ "$off_hits" -eq 0 ] && pass "N-9 ocsp_stapling off: no OCSP request" || bad "N-9 ocsp_stapling off: $off_hits OCSP requests"
answer=$(vget n9 https://svc.test:8443/ unrelated-ca.pem)  # a CA that signed nothing here
[ "${answer%% *}" = refused ] && pass "N-9 verification control: the same site with a CA file that does not trust it is refused ($answer)" \
  || bad "N-9 verification control: an untrusted certificate was accepted ($answer)"
docker rm -f n9-caddy n9-ocsp >/dev/null; docker network rm n9 >/dev/null

# ---------- N-10 ----------
docker network create --internal n10-acme >/dev/null
docker network create --internal n10-app >/dev/null
printf '{\n\tadmin off\n\tlocal_certs\n}\nhttps://acme.test {\n\ttls internal\n\tacme_server\n}\n' > "$work/Caddyfile.ca"
chmod 644 "$work/Caddyfile.ca"
docker run -d --name n10-ca --network n10-acme --network-alias acme.test -v "$work:/cfg:ro" "$caddy" \
  caddy run --config /cfg/Caddyfile.ca --adapter caddyfile >/dev/null
for _ in $(seq 30); do docker exec n10-ca test -s /data/caddy/pki/authorities/local/root.crt && break; sleep 1; done
docker cp n10-ca:/data/caddy/pki/authorities/local/root.crt "$work/acme-root.crt" >/dev/null; chmod 644 "$work/acme-root.crt"

# The controlled sink: another internal network, HTTPS with a fixture-CA certificate, and an
# access log, so that a request is counted by the sink itself, not inferred from a failure.
printf '{\n\tadmin off\n\tocsp_stapling off\n}\nhttps://sink.test {\n\ttls /cfg/sink.pem /cfg/sink.key\n\tlog\n\trespond "sink"\n}\n' > "$work/Caddyfile.sink"
chmod 644 "$work/Caddyfile.sink"
docker run -d --name n10-sink --network n10-app --network-alias sink.test --read-only --tmpfs /data --tmpfs /config \
  --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges -v "$work:/cfg:ro" "$caddy" \
  caddy run --config /cfg/Caddyfile.sink --adapter caddyfile >/dev/null
sink_hits() { docker logs n10-sink 2>&1 | grep -c '"msg":"handled request"'; }

printf '{\n\tadmin off\n\temail ops@example.invalid\n\tacme_ca https://acme.test/acme/local/directory\n\tacme_ca_root /cfg/acme-root.crt\n\tocsp_stapling off\n}\nsite.test {\n\trespond "ok"\n}\n' > "$work/Caddyfile.proxy"
chmod 644 "$work/Caddyfile.proxy"
docker run -d --name n10-proxy --network n10-acme --network-alias site.test --cap-drop ALL --cap-add NET_BIND_SERVICE \
  --security-opt no-new-privileges -v "$work:/cfg:ro" "$caddy" caddy run --config /cfg/Caddyfile.proxy --adapter caddyfile >/dev/null
issued=no
for _ in $(seq 60); do
  docker logs n10-proxy 2>&1 | grep -q '"certificate obtained successfully"' && { issued=yes; break; }
  sleep 1
done
[ "$issued" = yes ] && pass "N-10 ACME against the local CA works with egress limited to the CA network (Caddy verifies the CA with acme_ca_root)" \
  || { bad "N-10 no certificate from the local ACME CA in 60 s"; docker logs n10-proxy 2>&1 | tail -5; }

# Positive controls, verification on: the CA from the proxy's own network namespace, and the
# sink from its own network (so the sink is up and counts requests).
answer=$(vget container:n10-proxy https://acme.test/acme/local/directory acme-root.crt)
[ "$answer" = "ok 200" ] && pass "N-10 control: the CA is reachable from the proxy's namespace, verified ($answer)" \
  || bad "N-10 control: the CA is not reachable from the proxy's namespace ($answer)"
before=$(sink_hits)
answer=$(vget n10-app https://sink.test/ fixture-ca.pem)
control=$(( $(sink_hits) - before ))
[ "$answer" = "ok 200" ] && [ "$control" -eq 1 ] \
  && pass "N-10 control: the sink answers on its own network, verified, and counts the request ($answer; $control request)" \
  || bad "N-10 control: the sink is not reachable on its own network ($answer; $control requests)"
negative() { # $1 = label, $2 = URL
  local b a out
  b=$(sink_hits)
  out=$(vget container:n10-proxy "$2" fixture-ca.pem)
  sleep 1
  a=$(sink_hits)
  [ "${out%% *}" = refused ] && [ "$a" -eq "$b" ] \
    && pass "N-10 proxy cannot reach the sink $1 ($out; sink requests +$((a - b)))" \
    || bad "N-10 proxy reached the sink $1 ($out; sink requests +$((a - b)))"
}
negative "by name" https://sink.test/
sink_ip=$(docker inspect -f '{{(index .NetworkSettings.Networks "n10-app").IPAddress}}' n10-sink)
negative "by address ($sink_ip)" "https://$sink_ip/"

# Route inspection of the proxy's network namespace: no default route, only the CA network.
subnet=$(docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}} {{end}}' n10-acme)
routes=$(docker run --rm --network container:n10-proxy --read-only --cap-drop ALL --security-opt no-new-privileges \
  --user 65534:65534 -v "$work:/w:ro" "$python" python -I -B /w/verify_get.py --routes)
echo "proxy namespace routes (n10-acme: $subnet):"; echo "$routes" | sed 's/^/  /'
if echo "$routes" | grep -qE '^ipv4 0\.0\.0\.0/0 |^ipv6 0{32}/0 '; then
  bad "N-10 the proxy namespace has a default route"
else
  pass "N-10 route inspection: no default route (IPv4 or IPv6) in the proxy namespace"
fi
cat > "$work/outside.py" <<'PY'
import ipaddress, sys
nets = [ipaddress.ip_network(s) for s in sys.argv[1].split()]
for line in open(sys.argv[2], encoding="ascii"):
    fam, dest, *_ = line.split()
    if fam != "ipv4":
        continue  # IPv6 rows: covered by the default-route check (the networks are IPv4-only)
    if not any(ipaddress.ip_network(dest, strict=False).subnet_of(n) for n in nets):
        print(dest)
PY
echo "$routes" > "$work/routes.txt"
others=$(/tmp/idk1/bin/python -I -B "$work/outside.py" "$subnet" "$work/routes.txt")
[ -z "$others" ] && pass "N-10 route inspection: every IPv4 route lies inside the CA network ($subnet)" \
  || bad "N-10 route inspection: routes outside the CA network: $others"
# Control of the route inspection itself: a namespace on Docker's default bridge (which has a
# gateway) must show a default route. Nothing is sent from it.
control_routes=$(docker run --rm --network bridge --read-only --cap-drop ALL --security-opt no-new-privileges \
  --user 65534:65534 -v "$work:/w:ro" "$python" python -I -B /w/verify_get.py --routes)
echo "$control_routes" | grep -qE '^ipv4 0\.0\.0\.0/0 ' \
  && pass "N-10 route inspection control: a namespace with a gateway shows its default route" \
  || bad "N-10 route inspection control: no default route seen on the default bridge ($control_routes)"
echo "WP-007 N-9/N-10 Caddy fixtures: $([ $fail = 0 ] && echo PASS || echo FAIL)"
exit $fail
