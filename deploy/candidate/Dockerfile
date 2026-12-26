# SPDX-License-Identifier: AGPL-3.0-only
# DEC-083 (WP-004 isolated full-build candidate): the candidate profile's application image.
# BASE_IMAGE is the product image built by deploy/release/build-image.sh from this checkout with
# the candidate shell (frontend/scripts/build-identity-candidate.mjs) as its frontend, so the
# frontend, its component record and every other file come from the product build itself. This
# layer adds only the reviewed identity chain (backend/identity, migrations through
# identity.0005, the digest session store and the invalidator) and backend/apidev (the identity
# profile settings, URL configuration and WSGI entry, the installer-derived attestation and
# candidate_settings) and selects them. Disposable and non-distributed: built only by
# deploy/candidate/build-candidate.sh for test installations; the product image, settings,
# routes and revision 5 contract are unchanged.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
COPY --chown=root:root identity/ /app/src/identity/
COPY --chown=root:root apidev/ /app/src/apidev/
COPY --chown=root:root --chmod=0555 aegis-candidate-serve /app/bin/aegis-candidate-serve
ENV DJANGO_SETTINGS_MODULE=apidev.candidate_settings
LABEL org.aegis.candidate="DEC-083 isolated candidate, not for distribution" \
      org.opencontainers.image.version="candidate"
CMD ["/app/bin/aegis-candidate-serve"]
