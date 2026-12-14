# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE image. Offline, hash-locked install; non-root runtime.
ARG BASE=python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
FROM ${BASE} AS build
COPY requirements.lock wheels/ /build/
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --no-index --require-hashes --find-links /build -r /build/requirements.lock \
 && /opt/venv/bin/pip uninstall -y pip \
 && find /opt/venv -name '__pycache__' -prune -exec rm -rf {} +

FROM ${BASE}
RUN groupadd --system --gid 10001 aegis && useradd --system --uid 10001 --gid aegis --no-create-home --shell /usr/sbin/nologin aegis
COPY --from=build /opt/venv /opt/venv
COPY --chown=root:root . /app
WORKDIR /app
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn", "deployprobe.wsgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--access-logfile", "-", "--worker-tmp-dir", "/dev/shm"]
