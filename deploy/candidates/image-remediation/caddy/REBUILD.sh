#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# Rebuild the AEGIS Caddy candidate binary from its corresponding-source archive WITHOUT network
# access (COORD-20261215-PO-001): every module of the locked graph is in modcache/download (Go
# module proxy layout, as downloaded and checksum-verified at build time); go.sum is still checked.
# Toolchain: Go 1.27.5 (the pinned golang:1.27.5-trixie image named in Dockerfile; GOTOOLCHAIN=local).
# Usage: REBUILD.sh [<output-binary>]    (default ./caddy)
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
out=${1:-$here/caddy}
export CGO_ENABLED=0 GOFLAGS=-mod=readonly GOTOOLCHAIN=local GOSUMDB=off GOPROXY="file://$here/modcache/download"
export GOMODCACHE="${REBUILD_GOMODCACHE:-$here/.gomodcache}"
cd "$here"
go version
go mod download
go mod verify
cmp main.go "$GOMODCACHE/github.com/caddyserver/caddy/v2@v2.11.9/cmd/caddy/main.go"
go build -trimpath -buildvcs=false -tags nobadger,nomysql,nopgx -o "$out" .
"$out" version
