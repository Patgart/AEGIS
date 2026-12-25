# SPDX-License-Identifier: AGPL-3.0-only
# TEST FIXTURE ONLY (COORD-20261225-PO-004, WP-004 isolated identity integration). The product
# image plus the existing identity and apidev packages (backend/identity, backend/apidev, outside
# src/aegis and never in a product image) and a fixture settings module that selects their
# test-only URL configuration. Built only by deploy/tests/build-fixture-releases.sh, signed with
# the suite's throwaway key and installed only into disposable test installations. The product
# image, its settings, URL configuration and release manifest are unchanged; there is no switch
# in the product that turns any of this on. PO-008 (DEC-075): identity's own digest-keyed session
# store (identity.sessionstore, migration identity.0005) replaces the PO-006 proof app.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
# PO-010 (DEC-076): empty for fidentity; fidnext or fidbroken select a release variant (settings.py).
ARG IDENTITY_VARIANT=
COPY --chown=root:root identity/ /app/src/identity/
COPY --chown=root:root apidev/ /app/src/apidev/
COPY --chown=root:root aegis_identity_fixture/ /app/src/aegis_identity_fixture/
COPY --chown=root:root --chmod=0555 identity-serve /app/bin/aegis-identity-serve
ENV DJANGO_SETTINGS_MODULE=aegis_identity_fixture.settings AEGIS_IDENTITY_VARIANT=${IDENTITY_VARIANT}
LABEL org.aegis.test-fixture="true" org.opencontainers.image.version="${IDENTITY_VARIANT:-fidentity}" \
      org.aegis.test-fixture-variant="identity"
CMD ["/app/bin/aegis-identity-serve"]
