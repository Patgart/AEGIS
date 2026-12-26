# SPDX-License-Identifier: AGPL-3.0-only
# AEGIS application image (WP-002, ADR-005, ADR-033). Built by deploy/release/build-image.sh
# from a staged context: the backend source, a hash-locked requirements file exported from
# backend/uv.lock, the wheels it names (downloaded and hash-checked on the build host), and the
# static frontend build (frontend/dist without .vite/, served same-origin by aegis.web.shell).
#   PSYCOPG_IMPL=system (release builds): pure-Python psycopg loading Debian libpq5 at an exact
#     version from the base image's signed Debian archive (APT verifies the signed InRelease).
#   K1 (DR-19, COORD-20261222-PO-014): the runtime closure includes cryptography 51.0.1, whose
#     wheel bundles OpenSSL; the build stage records it explicitly in /app/k1.cdx.json.
#   PSYCOPG_IMPL=binary: development builds without access to the Debian archive only. Refused
#     by the release build script; never a release artifact.
ARG BASE=python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
ARG PSYCOPG_IMPL=system

FROM ${BASE} AS build
ARG PSYCOPG_IMPL
COPY requirements.lock /build/requirements.lock
COPY wheels/ /build/wheels/
COPY binary-wheels/ /build/binary-wheels/
COPY k1-inventory.py /build/k1-inventory.py
RUN set -eu; python -m venv /opt/venv; \
    /opt/venv/bin/pip install --no-cache-dir --no-index --require-hashes --no-deps \
      --find-links /build/wheels -r /build/requirements.lock; \
    if [ "$PSYCOPG_IMPL" = binary ]; then \
      /opt/venv/bin/pip install --no-cache-dir --no-index --no-deps /build/binary-wheels/*.whl; fi; \
    /opt/venv/bin/pip uninstall -y pip; \
    /opt/venv/bin/python -I -B /build/k1-inventory.py generate /build/wheels /build/requirements.lock /build/k1.cdx.json; \
    find /opt/venv -name '__pycache__' -prune -exec rm -rf {} +

FROM ${BASE} AS runtime-system
ARG LIBPQ5_VERSION
# DEBIAN_UPDATES: space-separated package=version security updates (deploy/image/debian-updates.txt)
ARG DEBIAN_UPDATES=
RUN set -eu; [ -n "${LIBPQ5_VERSION:-}" ] || { echo "LIBPQ5_VERSION is required" >&2; exit 1; }; \
    apt-get update; \
    apt-get install -y --no-install-recommends "libpq5=${LIBPQ5_VERSION}" ${DEBIAN_UPDATES}; \
    apt-mark hold libpq5 $(echo "${DEBIAN_UPDATES}" | sed "s/=[^ ]*//g") >/dev/null; \
    rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*.deb

FROM ${BASE} AS runtime-binary

FROM runtime-${PSYCOPG_IMPL}
ARG PSYCOPG_IMPL
ARG AEGIS_REVISION=unknown
ARG AEGIS_RELEASE=unknown
# The application runs from /opt/venv; the base image's own pip and its bundled ensurepip wheel
# are unused at runtime and are removed (fewer components to scan and patch).
RUN python -m pip uninstall -y -q pip && rm -rf /usr/local/lib/python3*/ensurepip
RUN groupadd --system --gid 10001 aegis \
 && useradd --system --uid 10001 --gid aegis --no-create-home --shell /usr/sbin/nologin aegis
COPY --from=build /opt/venv /opt/venv
# Explicit file list: application code, the entry point and the runtime notices. Build inputs (wheels, lock
# files, Dockerfile) stay in the build stage and context; the deployment tests check this.
COPY --chown=root:root manage.py /app/manage.py
COPY --chown=root:root src/aegis/ /app/src/aegis/
COPY --chown=root:root src/identity/ /app/src/identity/
COPY --chown=root:root --chmod=0555 aegis-serve /app/bin/aegis-serve
# Licence texts of the runtime closure (backend/THIRD-PARTY-NOTICES.txt, checked against the
# installed distributions by the deployment suite; F-031).
COPY --chown=root:root --chmod=0444 THIRD-PARTY-NOTICES.txt /app/THIRD-PARTY-NOTICES.txt
# Static frontend (COORD-20261219-PO-002): root-owned, read-only to the app user (staged 0644
# files / 0755 directories). It carries its own THIRD-PARTY-NOTICES.txt and inventory.
COPY --chown=root:root frontend/ /app/frontend/
# Component record of the bundled npm packages (CycloneDX 1.6, F-037); not served.
COPY --chown=root:root --chmod=0444 frontend.cdx.json /app/frontend.cdx.json
# Component record of the K1 cryptography wheel and the OpenSSL statically linked into it
# (C-15i, COORD-20261222-PO-014): written in the build stage from the hash-checked wheel and the
# loaded module by deploy/release/k1-inventory.py; merged into the image SBOM and scanned by the
# deployment suite (section 90). Not served.
COPY --from=build --chown=root:root --chmod=0444 /build/k1.cdx.json /app/k1.cdx.json
WORKDIR /app
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src DJANGO_SETTINGS_MODULE=aegis.settings AEGIS_PSYCOPG_IMPL=${PSYCOPG_IMPL} \
    AEGIS_FRONTEND_DIR=/app/frontend
LABEL org.opencontainers.image.title="AEGIS" \
      org.opencontainers.image.licenses="AGPL-3.0-only" \
      org.opencontainers.image.revision="${AEGIS_REVISION}" \
      org.opencontainers.image.version="${AEGIS_RELEASE}"
USER 10001:10001
EXPOSE 8000
STOPSIGNAL SIGTERM
CMD ["/app/bin/aegis-serve"]
