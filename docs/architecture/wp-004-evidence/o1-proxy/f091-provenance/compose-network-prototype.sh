#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# F-091 provenance design (COORD-20261224-PO-011 item 1): how Docker Compose treats networks, as
# input to the design decision. Disposable: busybox containers and networks under random project
# names on a test engine; removes what it creates. Not part of the product.
# Usage: compose-network-prototype.sh "<compose command>" [busybox image]
set -uo pipefail
C=$1; IMG=${2:-busybox:latest}; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
echo "compose: $($C version --short)  engine: $(docker version -f '{{.Server.Version}} (API {{.Server.APIVersion}})')"
cat > "$T/plain.yaml" <<Y
services: {s: {image: $IMG, command: [sleep, "300"], networks: [edge]}}
networks: {edge: {internal: true}}
Y
cat > "$T/label.yaml" <<Y
services: {s: {image: $IMG, command: [sleep, "300"], networks: [edge]}}
networks: {edge: {internal: true, labels: {org.aegis.installation: "\${TOKEN}"}}}
Y
cat > "$T/ext.yaml" <<Y
services: {s: {image: $IMG, command: [sleep, "300"], networks: {edge: {ipv4_address: 10.199.7.2}}}}
networks: {edge: {external: true, name: "\${P}_edge"}}
Y
echo "1. Compose-managed network, configuration changed (a label added) while a container uses it:"
P=pa$RANDOM; $C -p "$P" -f "$T/plain.yaml" up -d >/dev/null 2>&1; a=$(docker network inspect "${P}_edge" -f '{{.Id}}')
TOKEN=x $C -p "$P" -f "$T/label.yaml" up -d 2>&1 | grep -i network; b=$(docker network inspect "${P}_edge" -f '{{.Id}}')
echo "   before ${a:0:12} after ${b:0:12}: $([ "$a" = "$b" ] && echo kept || echo 'recreated by Compose (config hash differs)')"
$C -p "$P" -f "$T/label.yaml" down -t 0 >/dev/null 2>&1
echo "2. An existing empty network with this project's Compose labels but another configuration:"
P=pb$RANDOM; f=$(docker network create --internal --label "com.docker.compose.project=$P" --label com.docker.compose.network=edge --label com.docker.compose.config-hash=other "${P}_edge")
$C -p "$P" -f "$T/plain.yaml" up -d 2>&1 | grep -i network; g=$(docker network inspect "${P}_edge" -f '{{.Id}}' 2>/dev/null)
echo "   foreign ${f:0:12} now ${g:0:12}: $([ "$f" = "$g" ] && echo 'reused' || echo 'REMOVED and replaced by Compose')"
$C -p "$P" -f "$T/plain.yaml" down -t 0 >/dev/null 2>&1; docker network rm "$f" >/dev/null 2>&1
echo "3. External network: Compose never creates, recreates or removes it:"
P=pc$RANDOM; export P
$C -p "$P" -f "$T/ext.yaml" up -d >/dev/null 2>&1; echo "   up without the network: exit $? ($(docker network ls -q --filter "name=^${P}_edge$" | wc -l) network(s) created)"
id=$(docker network create --internal --label org.aegis.installation=x --subnet 10.199.7.0/24 --ip-range 10.199.7.128/25 --gateway 10.199.7.1 "${P}_edge")
$C -p "$P" -f "$T/ext.yaml" up -d >/dev/null 2>&1; echo "   up with the network created by the caller (${id:0:12}): exit $?"
echo "   container on: $(docker inspect "$P-s-1" -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{slice $v.NetworkID 0 12}} {{$v.IPAddress}}{{end}}')"
$C -p "$P" -f "$T/ext.yaml" down -t 0 >/dev/null 2>&1; echo "   after down: $(docker network ls -q --filter "id=$id" | wc -l) network(s) with that ID"
echo "4. Creating a name that exists fails (no second network, no adoption):"
docker network create "${P}_edge" 2>&1 | sed 's/^/   /'; echo "   networks named ${P}_edge: $(docker network ls -q --filter "name=^${P}_edge$" | wc -l)"
docker network rm "$id" >/dev/null
