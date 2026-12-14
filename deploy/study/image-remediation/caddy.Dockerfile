# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE STUDY ONLY (COORD-20261214-PO-013, F-018 fallback). Not a product image, not
# referenced by the bundle, never published. Caddy v2.11.9 (the version in the pinned official
# image) rebuilt with the two Go modules that have fixable findings raised to their first fixed
# versions, on the pinned official image with Alpine package updates.
ARG UPSTREAM
ARG GOLANG
FROM ${GOLANG} AS build
ARG CADDY_VERSION=v2.11.9
ARG X_NET=v0.62.0
ARG KLAUSPOST_COMPRESS=v1.20.2
ENV CGO_ENABLED=0 GOFLAGS=-trimpath GOTOOLCHAIN=local
WORKDIR /src
RUN set -eux; \
    go mod init aegis.study/caddy; \
    printf '%s\n' 'package main' '' 'import (' \
      '	caddycmd "github.com/caddyserver/caddy/v2/cmd"' \
      '	_ "github.com/caddyserver/caddy/v2/modules/standard"' ')' '' \
      'func main() { caddycmd.Main() }' > main.go; \
    go get "github.com/caddyserver/caddy/v2@${CADDY_VERSION}"; \
    go get "golang.org/x/net@${X_NET}" "github.com/klauspost/compress@${KLAUSPOST_COMPRESS}"; \
    go mod tidy; \
    go build -ldflags '-s -w' -o /out/caddy .; \
    cp go.mod go.sum /out/; \
    /out/caddy version

FROM ${UPSTREAM}
ARG UPSTREAM
RUN apk upgrade --no-cache
COPY --from=build /out/caddy /usr/bin/caddy
COPY --from=build /out/go.mod /out/go.sum /usr/share/aegis-study/caddy-build/
LABEL org.aegis.study="F-018 derived Caddy" org.aegis.study.upstream="${UPSTREAM}"
