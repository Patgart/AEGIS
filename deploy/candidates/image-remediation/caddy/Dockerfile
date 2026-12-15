# SPDX-License-Identifier: AGPL-3.0-only
# AEGIS Caddy remediation CANDIDATE (COORD-20261214-PO-014, DEC-054 option B). Not referenced by the
# product bundle and never pushed or published; built per run by build-candidates.sh.
#
# Caddy v2.11.9, the version in the pinned official image, built the way upstream builds its
# release binary (the official image ships that binary): upstream's own cmd/caddy/main.go, copied
# verbatim with its Apache-2.0 header (the build fails unless it is byte-identical to the file in
# the pinned, checksum-verified caddy module), in a separate main module named `caddy` (go 1.27
# directive, so no older GODEBUG defaults are embedded, as in the official binary), with upstream's
# build tags (nobadger,nomysql,nopgx), -trimpath, CGO_ENABLED=0 and -buildvcs=false (no VCS stamp,
# so the corresponding-source archive rebuilds the identical binary). The locked graph in
# go.mod/go.sum (`go mod verify` and the Go checksum database check every download) differs from
# the official binary's linked modules only in: golang.org/x/net v0.60.0 -> v0.65.0,
# github.com/klauspost/compress v1.20.1 -> v1.21.0 (the two modules with fixable findings, at
# their latest stable releases under DEC-056) and the golang.org/x modules x/net requires or that
# are released with it (x/crypto v0.61.0, x/sync v0.25.0, x/sys v0.51.0, x/term v0.49.0, x/text
# v0.45.0). build-candidates.sh checks this against the official binary (caddy-deps-check.py). The runtime stage is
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
    cmp main.go "$(go env GOMODCACHE)/github.com/caddyserver/caddy/v2@v2.11.9/cmd/caddy/main.go"; \
    go build -trimpath -buildvcs=false -tags nobadger,nomysql,nopgx -o /out/caddy .; \
    /out/caddy version; \
    go version -m /out/caddy > /out/buildinfo.txt; \
    cp go.mod go.sum main.go /out/
# Licence notices of every module linked into the binary, and of the Go standard library.
RUN set -eu; \
    mkdir -p /out/licenses; cp "$(go env GOROOT)/LICENSE" /out/licenses/go-stdlib.LICENSE; \
    go list -deps -tags nobadger,nomysql,nopgx -f '{{with .Module}}{{.Path}}@{{.Version}} {{.Dir}}{{end}}' . | sort -u | \
    while read -r mod dir; do \
      [ "${mod%@}" != "$mod" ] && continue; \
      files=$(find "$dir" -maxdepth 1 -type f \( -iname 'LICEN[CS]E*' -o -iname 'COPYING*' -o -iname 'NOTICE*' \) | sort); \
      if [ -z "$files" ]; then echo "$mod" >> /out/licenses/MISSING.txt; continue; fi; \
      mkdir -p "/out/licenses/$mod"; for f in $files; do cp "$f" "/out/licenses/$mod/"; done; \
    done; \
    find /out/licenses -type f | sort | sed 's|^/out/licenses/||' > /out/licenses/INDEX.txt; \
    if [ -s /out/licenses/MISSING.txt ]; then echo "modules without a licence file in their own directory:"; cat /out/licenses/MISSING.txt; fi

# Corresponding source of the binary (F-019/DEC-055): this directory's Dockerfile, go.mod, go.sum,
# main.go and REBUILD.sh, Caddy's LICENSE and the Go module download cache of the locked graph
# (proxy layout: every module zip, go.mod and info file the build used). Exported by
# build-candidates.sh with --target source; not part of the runtime image.
FROM build AS source-archive
COPY Dockerfile REBUILD.sh /src/
RUN set -eux; d=/stage/caddy-candidate-source; mkdir -p "$d/modcache"; \
    cp /src/Dockerfile /src/REBUILD.sh /src/go.mod /src/go.sum /src/main.go "$d/"; \
    cp "$(go env GOMODCACHE)/github.com/caddyserver/caddy/v2@v2.11.9/LICENSE" "$d/LICENSE.caddy"; \
    cp -a "$(go env GOMODCACHE)/cache/download" "$d/modcache/"; rm -rf "$d/modcache/download/sumdb"; \
    go version > "$d/TOOLCHAIN.txt"; \
    tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C /stage -cf - caddy-candidate-source \
      | gzip -n > /out/caddy-candidate-source.tar.gz; \
    sha256sum /out/caddy-candidate-source.tar.gz | sed 's| /out/| |' > /out/caddy-candidate-source.tar.gz.sha256
# Source verification: the archive alone, with NO network, rebuilds a byte-identical binary.
FROM golang:1.27.5-trixie@sha256:0927a69e8e51ee2a7c8a9eebd81faf0dc9b363f3192a7e84f8c9b41635565f3c AS source-verify
COPY --from=source-archive /out/caddy-candidate-source.tar.gz /out/caddy-candidate-source.tar.gz.sha256 /verify/
COPY --from=build /out/caddy /verify/caddy.image
RUN --network=none set -eux; cd /verify; tar -xzf caddy-candidate-source.tar.gz; \
    sh caddy-candidate-source/REBUILD.sh /verify/caddy.rebuilt; \
    cmp caddy.image caddy.rebuilt; \
    { echo "source archive: $(cat caddy-candidate-source.tar.gz.sha256)"; \
      echo "rebuilt offline from it: $(sha256sum caddy.rebuilt | cut -d' ' -f1) = image binary $(sha256sum caddy.image | cut -d' ' -f1)"; } > /verify/source-verified.txt; \
    cat /verify/source-verified.txt
FROM scratch AS source
COPY --from=source-archive /out/caddy-candidate-source.tar.gz /out/caddy-candidate-source.tar.gz.sha256 /
COPY --from=source-verify /verify/source-verified.txt /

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
# The verification record ties the runtime image to the verified source archive (the stage must run).
COPY --from=source-verify /verify/source-verified.txt /usr/share/aegis-candidate/caddy/
LABEL org.aegis.candidate="caddy" \
      org.aegis.candidate.decision="COORD-20261214-PO-014/DEC-054" \
      org.aegis.candidate.upstream="caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7"
