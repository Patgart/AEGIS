# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE image. Hash-locked Python install; non-root runtime.
# PSYCOPG_VARIANT=system (design candidate, F-013): pure-Python psycopg loading the Debian
#   libpq5 package at an exact version from the base image's signed Debian archive. The
#   runtime stage then needs network access for apt; build-time APT signature checking applies.
# PSYCOPG_VARIANT=binary: psycopg-binary wheel with bundled libraries. Local offline debugging
#   only (no Debian mirror reachable from the DEV container); not design evidence.
ARG BASE=python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
ARG PSYCOPG_VARIANT=system

FROM ${BASE} AS build
ARG PSYCOPG_VARIANT
COPY requirements.lock requirements-binary.lock /build/
COPY wheels/ /build/wheels/
RUN set -eu; lock=/build/requirements.lock; [ "$PSYCOPG_VARIANT" = system ] || lock=/build/requirements-binary.lock; \
    python -m venv /opt/venv; \
    /opt/venv/bin/pip install --no-cache-dir --no-index --require-hashes --find-links /build/wheels -r "$lock"; \
    /opt/venv/bin/pip uninstall -y pip; \
    find /opt/venv -name '__pycache__' -prune -exec rm -rf {} +

FROM ${BASE} AS runtime-system
ARG LIBPQ5_VERSION
RUN set -eu; [ -n "${LIBPQ5_VERSION:-}" ] || { echo "LIBPQ5_VERSION is required" >&2; exit 1; }; \
    apt-get update; \
    apt-get install -y --no-install-recommends "libpq5=${LIBPQ5_VERSION}"; \
    apt-mark hold libpq5 >/dev/null; \
    rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*.deb

FROM ${BASE} AS runtime-binary

FROM runtime-${PSYCOPG_VARIANT}
# The application runs from /opt/venv; the base image's own pip and its bundled ensurepip wheel
# are unused at runtime and are removed (fewer components to scan and patch).
RUN python -m pip uninstall -y -q pip && rm -rf /usr/local/lib/python3*/ensurepip
RUN groupadd --system --gid 10001 aegis && useradd --system --uid 10001 --gid aegis --no-create-home --shell /usr/sbin/nologin aegis
COPY --from=build /opt/venv /opt/venv
# Explicit file list: application code only. Build inputs (wheels, lock files, Dockerfile)
# stay in the build context and stages; the probe checks that they are absent.
COPY --chown=root:root manage.py /app/
COPY --chown=root:root deployprobe/ /app/deployprobe/
COPY --chown=root:root probecore/ /app/probecore/
COPY --chown=root:root probeupgrade/ /app/probeupgrade/
COPY --chown=root:root probefail/ /app/probefail/
COPY --chown=root:root probepartial/ /app/probepartial/
COPY --chown=root:root probenonatomic/ /app/probenonatomic/
WORKDIR /app
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn", "deployprobe.wsgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--access-logfile", "-", "--worker-tmp-dir", "/dev/shm"]
