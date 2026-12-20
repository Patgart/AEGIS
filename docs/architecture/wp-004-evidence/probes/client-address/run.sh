#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# Disposable WP-004 design probe (COORD-20261220-PO-008): which client address the app would see
# in integrated and relay mode, with client-supplied forwarding headers. Not product code: it
# uses the pinned official Caddy image, an nginx operator-proxy fixture, a Python echo upstream,
# throwaway certificates and private probe networks, and removes all of them at the end.
# Usage: run.sh <caddy image> <nginx image> <python image>
set -euo pipefail
CADDY=$1 NGINX=$2 PY=$3
here=$(cd "$(dirname "$0")" && pwd)
P=wp004ca
work=$(mktemp -d)
cleanup() {
  docker rm -f $P-app $P-int $P-strict $P-loose $P-current $P-nginx >/dev/null 2>&1 || true
  docker network rm $P-front $P-edge >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
cleanup; work=$(mktemp -d)

# Throwaway PKI: server CA, operator-client CA, and a rogue CA that Caddy does not trust.
cd "$work"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 -subj /CN=probe-ca -keyout ca.key -out ca.pem 2>/dev/null
openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj /CN=aegis.test -keyout server.key -out server.csr 2>/dev/null
printf 'subjectAltName=DNS:aegis.test\n' > san.ext
openssl x509 -req -in server.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days 1 -extfile san.ext -out server.pem 2>/dev/null
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 -subj /CN=operator-client-ca -keyout opca.key -out operator-client-ca.pem 2>/dev/null
openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj /CN=operator-proxy -keyout client.key -out client.csr 2>/dev/null
openssl x509 -req -in client.csr -CA operator-client-ca.pem -CAkey opca.key -CAcreateserial -days 1 -out client.pem 2>/dev/null
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 -subj /CN=rogue -keyout rogue.key -out rogue.pem 2>/dev/null
chmod 0644 ./*.key ./*.pem
cp "$here"/Caddyfile.* "$here"/upstream.caddy "$here"/nginx.conf "$here"/echo.py .

docker network create --subnet 172.31.250.0/24 $P-front >/dev/null
docker network create --internal --subnet 172.31.251.0/24 $P-edge >/dev/null
docker run -d --name $P-app --network $P-edge --ip 172.31.251.5 --network-alias app -v "$work/echo.py:/echo.py:ro" "$PY" python3 -I /echo.py >/dev/null
caddy_run() { # name ip caddyfile
  docker run -d --name "$P-$1" --network $P-front --ip "$2" -e AEGIS_RELAY_TRUSTED_CIDRS=172.31.250.10/32 \
    -v "$work:/certs:ro" -v "$work/$3:/etc/caddy/Caddyfile:ro" -v "$work/upstream.caddy:/etc/caddy/upstream.caddy:ro" "$CADDY" >/dev/null
  docker network connect $P-edge "$P-$1"
}
caddy_run int 172.31.250.21 Caddyfile.integrated
caddy_run strict 172.31.250.22 Caddyfile.relay
caddy_run loose 172.31.250.23 Caddyfile.relay-loose
caddy_run current 172.31.250.24 Caddyfile.relay-current
docker run -d --name $P-nginx --network $P-front --ip 172.31.250.10 --add-host relay-strict:172.31.250.22 \
  --add-host relay-loose:172.31.250.23 --add-host relay-current:172.31.250.24 \
  -v "$work:/certs:ro" -v "$work/nginx.conf:/etc/nginx/nginx.conf:ro" "$NGINX" >/dev/null
sleep 4

fails=0
# case <name> <client ip> <expected X-Aegis-Client-Ip or "TLS-FAIL"> <curl args...>
case_() {
  local name=$1 ip=$2 want=$3; shift 3
  local out rc=0
  if [ "$ip" = 172.31.250.10 ]; then # the operator proxy's own address: run inside that container
    out=$(docker exec $P-nginx curl -sS --max-time 10 --cacert /certs/ca.pem "$@" 2>&1) || rc=$?
  else
    out=$(docker run --rm --network $P-front --ip "$ip" -v "$work:/certs:ro" --entrypoint curl "$NGINX" \
      -sS --max-time 10 --cacert /certs/ca.pem "$@" 2>&1) || rc=$?
  fi
  local got
  if [ "$rc" -eq 35 ] || [ "$rc" -eq 56 ]; then got="TLS-FAIL(curl $rc)"
  elif [ "$rc" -ne 0 ]; then got="ERROR(rc $rc: ${out:0:120})"; else
    got=$(printf '%s' "$out" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(",".join(d["x_aegis_client_ip"] or ["-"]))'); fi
  local verdict=FAIL
  case "$want" in TLS-FAIL) [[ $got == TLS-FAIL* ]] && verdict=PASS ;; *) [ "$got" = "$want" ] && verdict=PASS ;; esac
  [ $verdict = PASS ] || fails=$((fails + 1))
  printf '%-4s %-58s client=%-14s want=%-14s got=%s\n' "$verdict" "$name" "$ip" "$want" "$got"
  [ "$rc" -ne 0 ] || printf '     upstream saw: %s\n' "$out"
}
SPOOF=(-H 'X-Forwarded-For: 203.0.113.7' -H 'X-Aegis-Client-Ip: 198.51.100.9' -H 'Forwarded: for=192.0.2.1')
INT=(--resolve aegis.test:443:172.31.250.21 https://aegis.test/)
NGX=(--resolve aegis.test:443:172.31.250.10)

echo "== integrated mode (Caddy is the public endpoint)"
case_ "I1 plain request" 172.31.250.30 172.31.250.30 "${INT[@]}"
case_ "I2 spoofed XFF, X-Aegis-Client-Ip, Forwarded" 172.31.250.30 172.31.250.30 "${SPOOF[@]}" "${INT[@]}"
echo "== relay mode, proposed (trusted_proxies = operator proxy /32, strict)"
case_ "R1 via operator proxy" 172.31.250.30 172.31.250.30 "${NGX[@]}" https://aegis.test/strict/
case_ "R2 via operator proxy, spoofed headers" 172.31.250.30 172.31.250.30 "${SPOOF[@]}" "${NGX[@]}" https://aegis.test/strict/
case_ "R3 direct with operator client cert (not trusted source)" 172.31.250.31 172.31.250.31 "${SPOOF[@]}" \
  --cert /certs/client.pem --key /certs/client.key --resolve aegis.test:443:172.31.250.22 https://aegis.test/
case_ "R4 direct without client certificate" 172.31.250.31 TLS-FAIL --resolve aegis.test:443:172.31.250.22 https://aegis.test/
case_ "R5 direct with rogue client certificate" 172.31.250.31 TLS-FAIL --cert /certs/rogue.pem --key /certs/rogue.key \
  --resolve aegis.test:443:172.31.250.22 https://aegis.test/
case_ "R6 from trusted source address, spoofed XFF, no cert" 172.31.250.10 TLS-FAIL "${SPOOF[@]}" \
  --resolve aegis.test:443:172.31.250.22 https://aegis.test/
echo "== controls (expected to show the hazards the design avoids)"
case_ "C1 relay WITHOUT strict: left-most spoofed value wins" 172.31.250.30 203.0.113.7 "${SPOOF[@]}" "${NGX[@]}" https://aegis.test/loose/
case_ "C2 current relay (no trusted_proxies): every client = proxy" 172.31.250.30 172.31.250.10 "${NGX[@]}" https://aegis.test/current/
case_ "C3 current relay, second client shares the address" 172.31.250.32 172.31.250.10 "${NGX[@]}" https://aegis.test/current/
echo "caddy: $(docker exec $P-int caddy version)  nginx: $(docker exec $P-nginx nginx -v 2>&1)"
echo "client address probe: $([ $fails -eq 0 ] && echo PASS || echo "FAIL ($fails)")"
[ $fails -eq 0 ]
