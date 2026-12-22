#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-007 N-9 (Caddy OCSP behaviour for a `files` certificate) and N-10 (proxy egress limited to
# the ACME CA) with the pinned Caddy image, on disposable internal Docker networks. No
# privileged container, no host network, no Docker socket in any container, no internet.
#   bash n9-n10.sh            (needs docker, the pinned images present, /tmp/idk1/bin/python)
set -u
here=$(cd "$(dirname "$0")" && pwd)
caddy=$(sed -n 's/^ *image: \(docker.io\/library\/caddy:.*\)$/\1/p' "$here/../../../../deploy/bundle/compose.yaml")
busybox=busybox:1.37
work=$(mktemp -d /tmp/wp007-caddy.XXXX); chmod 755 "$work"
fail=0
pass() { echo "PASS $*"; }
bad() { echo "FAIL $*"; fail=1; }
cleanup() {
  docker rm -f n9-ocsp n9-caddy n10-ca n10-proxy n10-other >/dev/null 2>&1
  docker network rm n9 n10-acme n10-app >/dev/null 2>&1
}
trap cleanup EXIT
cleanup
echo "caddy image: $caddy"
echo "caddy version: $(docker run --rm "$caddy" caddy version)"

# ---------- N-9 ----------
/tmp/idk1/bin/python -I -B "$here/make_certs.py" "$work"; chmod 644 "$work"/*
docker network create --internal n9 >/dev/null
docker run -d --name n9-ocsp --network n9 --network-alias ocsp.test "$busybox" httpd -f -vv -p 8080 >/dev/null
n9_run() { # $1 = label, $2 = global options
  docker rm -f n9-caddy >/dev/null 2>&1
  printf '{\n\tadmin off\n%s}\nhttps://svc.test:8443 {\n\ttls /certs/leaf.pem /certs/leaf.key\n\trespond "ok"\n}\n' "$2" > "$work/Caddyfile.$1"
  chmod 644 "$work/Caddyfile.$1"
  before=$(docker logs n9-ocsp 2>&1 | grep -c "GET /ocsp\|POST /ocsp\|/ocsp")
  docker run -d --name n9-caddy --network n9 --network-alias svc.test --read-only --tmpfs /data --tmpfs /config \
    --cap-drop ALL --security-opt no-new-privileges -v "$work:/certs:ro" "$caddy" \
    caddy run --config "/certs/Caddyfile.$1" --adapter caddyfile >/dev/null
  sleep 15
  after=$(docker logs n9-ocsp 2>&1 | grep -c "/ocsp")
  echo "$1: OCSP responder requests during 15 s after start: $((after - before))"
  docker logs n9-caddy 2>&1 | grep -io '"msg":"[^"]*ocsp[^"]*"[^}]*' | head -3 | sed "s/^/  caddy log: /"
  docker run --rm --network n9 "$busybox" wget -q -O /dev/null --no-check-certificate https://svc.test:8443/ 2>&1 \
    && echo "  site answers" || echo "  site did not answer"
  echo $((after - before)) > "$work/hits.$1"
}
n9_run default ""
n9_run off $'\tocsp_stapling off\n'
default_hits=$(cat "$work/hits.default"); off_hits=$(cat "$work/hits.off")
[ "$default_hits" -gt 0 ] && pass "N-9 default: Caddy contacts the OCSP URL named in a files certificate ($default_hits requests)" \
  || echo "INFO N-9 default: no OCSP request observed in 15 s"
[ "$off_hits" -eq 0 ] && pass "N-9 ocsp_stapling off: no OCSP request" || bad "N-9 ocsp_stapling off: $off_hits OCSP requests"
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
docker run -d --name n10-other --network n10-app --network-alias other.test "$busybox" httpd -f -p 80 >/dev/null
printf '{\n\tadmin off\n\temail ops@example.invalid\n\tacme_ca https://acme.test/acme/local/directory\n\tacme_ca_root /cfg/acme-root.crt\n\tocsp_stapling off\n}\nsite.test {\n\trespond "ok"\n}\n' > "$work/Caddyfile.proxy"
chmod 644 "$work/Caddyfile.proxy"
docker run -d --name n10-proxy --network n10-acme --network-alias site.test --cap-drop ALL --cap-add NET_BIND_SERVICE \
  --security-opt no-new-privileges -v "$work:/cfg:ro" "$caddy" caddy run --config /cfg/Caddyfile.proxy --adapter caddyfile >/dev/null
issued=no
for _ in $(seq 60); do
  docker logs n10-proxy 2>&1 | grep -q '"certificate obtained successfully"' && { issued=yes; break; }
  sleep 1
done
[ "$issued" = yes ] && pass "N-10 ACME against the local CA works with egress limited to the CA network" \
  || { bad "N-10 no certificate from the local ACME CA in 60 s"; docker logs n10-proxy 2>&1 | tail -5; }
docker exec n10-proxy wget -q -T 3 -O /dev/null http://other.test/ 2>/dev/null && bad "N-10 proxy reached other.test" \
  || pass "N-10 proxy cannot reach a destination on another network (other.test)"
ip=$(docker inspect -f '{{(index .NetworkSettings.Networks "n10-app").IPAddress}}' n10-other)
docker exec n10-proxy wget -q -T 3 -O /dev/null "http://$ip/" 2>/dev/null && bad "N-10 proxy reached $ip by address" \
  || pass "N-10 proxy cannot reach that destination by address either ($ip)"
docker exec n10-proxy wget -q -T 3 -O /dev/null http://1.1.1.1/ 2>/dev/null && bad "N-10 proxy reached the internet" \
  || pass "N-10 proxy has no route to the internet (1.1.1.1)"
docker exec n10-proxy wget -q -T 3 -O /dev/null --no-check-certificate https://acme.test/acme/local/directory 2>/dev/null \
  && pass "N-10 control: the CA itself is reachable" || bad "N-10 control: the CA is not reachable"
echo "WP-007 N-9/N-10 Caddy fixtures: $([ $fail = 0 ] && echo PASS || echo FAIL)"
exit $fail
