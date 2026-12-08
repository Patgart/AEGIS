# syntax=docker/dockerfile:1
# AEGIS backend image: API (default command), migration entry point and the built UI.
# Base images pinned by digest; update deliberately and record in the dependency inventory.
# The frontend sources come from the named build context "frontend" (../frontend):
#   docker build --build-context frontend=frontend -t aegis-backend:local backend
ARG PYTHON_IMAGE=python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
ARG NODE_IMAGE=node:24.23.0-trixie-slim@sha256:83079001d4ca6bf276035aa1c7b819b9542fc87a858a4fdc52ccc014bbf92143

FROM ${NODE_IMAGE} AS ui-build
ENV NPM_CONFIG_UPDATE_NOTIFIER=false NPM_CONFIG_FUND=false NPM_CONFIG_AUDIT=false
WORKDIR /src
COPY --from=frontend package.json package-lock.json .npmrc ./
# Exactly the locked dependencies, no install scripts. Node 24.23.0 ships npm 11.21.3,
# which engine-strict requires.
RUN --mount=type=secret,id=build_ca,required=false \
    if [ -s /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi \
 && npm ci --ignore-scripts
COPY --from=frontend index.html tsconfig.json vite.config.ts ./
COPY --from=frontend src ./src
RUN npm run build

FROM ${PYTHON_IMAGE} AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/aegis/venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
# Runtime dependencies only, exactly as locked. The optional "build_ca" secret lets
# builds behind a TLS-intercepting proxy trust its CA without baking it into a layer.
RUN --mount=type=secret,id=build_ca,required=false \
    if [ -s /run/secrets/build_ca ]; then \
      export PIP_CERT=/run/secrets/build_ca SSL_CERT_FILE=/run/secrets/build_ca; \
    fi \
 && pip install uv==0.11.32 \
 && uv sync --locked --no-dev --no-install-project

FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="aegis-backend" \
      org.opencontainers.image.source="https://github.com/Patgart/AEGIS" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/aegis/venv/bin:$PATH
RUN groupadd --system --gid 10001 aegis \
 && useradd --system --uid 10001 --gid aegis --no-create-home --shell /usr/sbin/nologin aegis
COPY --from=builder /opt/aegis/venv /opt/aegis/venv
WORKDIR /opt/aegis/backend
COPY --chown=root:root alembic.ini ./
COPY --chown=root:root app ./app
COPY --chown=root:root migrations ./migrations
COPY --from=ui-build --chown=root:root /src/dist /opt/aegis/frontend
ENV AEGIS_FRONTEND_DIST_DIR=/opt/aegis/frontend
USER 10001:10001
EXPOSE 8000
# Liveness only: readiness (DB + schema) is a separate probe so that a database outage
# does not mark the process as dead. See docs/operations/RUNTIME.md.
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).status == 200 else 1)"]
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--no-server-header", "--timeout-graceful-shutdown", "20"]
