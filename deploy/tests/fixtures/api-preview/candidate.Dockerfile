# SPDX-License-Identifier: AGPL-3.0-only
# TEST FIXTURE ONLY (COORD-20261217-PO-011): a disposable app candidate = the app image built by
# the suite from this revision plus the built frontend bundle (frontend/dist without the Vite
# manifest), read-only and root-owned. Static files only: no Node.js, npm or source at runtime.
# Never pushed, signed or packaged; the release image and bundle are unchanged.
ARG APP_IMAGE
FROM ${APP_IMAGE}
COPY --chown=root:root frontend/ /app/frontend/
LABEL org.opencontainers.image.description="AEGIS disposable packaged-preview candidate (test only)"
