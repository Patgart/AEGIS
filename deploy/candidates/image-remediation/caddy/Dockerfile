# SPDX-License-Identifier: AGPL-3.0-only
# AEGIS Caddy remediation CANDIDATE (COORD-20261214-PO-014, DEC-054 option B). Not referenced by the
# product bundle and never pushed or published; built per run by build-candidates.sh.
#
# Caddy v2.11.9, the version in the pinned official image, built unchanged from the locked module
# graph in go.mod/go.sum (go.sum = module checksums; `go mod verify` and the Go checksum database
# check every download). Differences from the graph upstream's v2.11.9 go.mod selects: the two
# modules with fixable findings, golang.org/x/net v0.60.0 -> v0.62.0 and klauspost/compress
# v1.20.1 -> v1.20.2, and the minimum versions x/net v0.62.0 requires: x/crypto v0.58.0, x/sync
# v0.24.0, x/sys v0.49.0, x/term v0.47.0, x/text v0.43.0. Nothing else. The runtime stage is
# the pinned official image itself, so user, paths, defaults and the Caddyfile layout stay
# upstream's; only the Alpine packages with fixable findings are raised to exact versions.
#
# Every input that decides the image content is in this directory (inputs hash, see
# build-candidates.sh): both base images are pinned by digest here, not passed as build arguments.
FROM golang:1.27.5-trixie@sha256:0927a69e8e51ee2a7c8a9eebd81faf0dc9b363f3192a7e84f8c9b41635565f3c AS build
ENV CGO_ENABLED=0 GOFLAGS=-mod=readonly GOTOOLCHAIN=local
WORKDIR /src
COPY go.mod go.sum main.go ./
RUN set -eux; \
    go mod download; \
    go mod verify; \
    go build -trimpath -ldflags '-s -w' -o /out/caddy .; \
    /out/caddy version; \
    go version -m /out/caddy > /out/buildinfo.txt; \
    cp go.mod go.sum main.go /out/
# Licence notices of every module linked into the binary, and of the Go standard library.
RUN set -eu; \
    mkdir -p /out/licenses; cp "$(go env GOROOT)/LICENSE" /out/licenses/go-stdlib.LICENSE; \
    go list -deps -f '{{with .Module}}{{.Path}}@{{.Version}} {{.Dir}}{{end}}' . | sort -u | \
    while read -r mod dir; do \
      [ "${mod%@}" != "$mod" ] && continue; \
      files=$(find "$dir" -maxdepth 1 -type f \( -iname 'LICEN[CS]E*' -o -iname 'COPYING*' -o -iname 'NOTICE*' \) | sort); \
      if [ -z "$files" ]; then echo "$mod" >> /out/licenses/MISSING.txt; continue; fi; \
      mkdir -p "/out/licenses/$mod"; for f in $files; do cp "$f" "/out/licenses/$mod/"; done; \
    done; \
    find /out/licenses -type f | sort | sed 's|^/out/licenses/||' > /out/licenses/INDEX.txt; \
    if [ -s /out/licenses/MISSING.txt ]; then echo "modules without a licence file in their own directory:"; cat /out/licenses/MISSING.txt; fi

# Corresponding source of the binary (module sources as vendored by the locked graph), exported
# by build-candidates.sh with --target source; not part of the runtime image.
FROM build AS source-archive
RUN set -eux; go mod vendor; \
    tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -cf - go.mod go.sum main.go vendor \
      | gzip -n > /out/caddy-candidate-source.tar.gz
FROM scratch AS source
COPY --from=source-archive /out/caddy-candidate-source.tar.gz /

FROM caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7
# Exact versions: Alpine keeps only the newest build of a package in a branch, so the build
# fails (instead of drifting) once one of these is superseded; that is an update trigger.
RUN set -eux; \
    apk add --no-cache \
      'libssl3=3.5.10-r0' 'libcrypto3=3.5.10-r0' \
      'busybox=1.37.0-r32' 'busybox-binsh=1.37.0-r32' 'ssl_client=1.37.0-r32' \
      'zlib=1.4-r0'; \
    mkdir -p /usr/share/aegis-candidate/caddy; \
    apk list --installed > /usr/share/aegis-candidate/caddy/apk-installed.txt 2>/dev/null
COPY --from=build /out/caddy /usr/bin/caddy
COPY --from=build /out/buildinfo.txt /out/go.mod /out/go.sum /out/main.go /usr/share/aegis-candidate/caddy/
COPY --from=build /out/licenses /usr/share/licenses/aegis-caddy-candidate/
LABEL org.aegis.candidate="caddy" \
      org.aegis.candidate.decision="COORD-20261214-PO-014/DEC-054" \
      org.aegis.candidate.upstream="caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7"
