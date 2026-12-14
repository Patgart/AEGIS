# SPDX-License-Identifier: AGPL-3.0-only
# TEST FIXTURE ONLY. Synthetic AEGIS releases for the deployment tests: the product image plus
# a fixture package whose Django apps and migrations differ per release. Each release is a
# separate image with its own image id. Never a product artifact.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG FIXTURE_RELEASE
COPY --chown=root:root aegis_fixture/ /app/src/aegis_fixture/
ENV DJANGO_SETTINGS_MODULE=aegis_fixture.settings AEGIS_FIXTURE_RELEASE=${FIXTURE_RELEASE}
LABEL org.aegis.test-fixture="true" org.opencontainers.image.version="${FIXTURE_RELEASE}"
