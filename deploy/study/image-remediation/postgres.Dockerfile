# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE STUDY ONLY (COORD-20261214-PO-013, F-018 fallback). Not a product image, not
# referenced by the bundle, never published. The pinned official image with:
#   - the Debian security updates for the fixable findings (glibc, OpenSSL) from trixie-security;
#   - gosu removed: AEGIS runs the database as uid 999 (`user: "999:999"` in compose.yaml), and
#     the official entrypoint calls gosu only when started as root.
ARG UPSTREAM
FROM ${UPSTREAM}
USER root
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends --only-upgrade \
      libc6 libc-bin libc-l10n locales libssl3t64 openssl openssl-provider-legacy; \
    rm -rf /var/lib/apt/lists/*; \
    rm -f /usr/local/bin/gosu
LABEL org.aegis.study="F-018 derived PostgreSQL" org.aegis.study.upstream="${UPSTREAM}"
