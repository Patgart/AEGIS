# SPDX-License-Identifier: AGPL-3.0-only
# AEGIS PostgreSQL remediation CANDIDATE (COORD-20261214-PO-014, DEC-054 option B). Not referenced
# by the product bundle and never pushed or published; built per run by build-candidates.sh.
#
# The pinned official image with exactly two changes:
#   1. The Debian security updates for its fixable findings (glibc, OpenSSL), at exact versions,
#      from a fixed snapshot.debian.org timestamp only (no other apt source is read). apt checks
#      the archive signature (debian-archive-keyring in the image) and every package's SHA-256
#      from the signed index, so the snapshot time and the versions decide the bytes installed.
#   2. gosu removed. AEGIS runs the database as uid 999 (`user: "999:999"` in compose.yaml) and the
#      official entry point calls gosu only when started as root (docker-entrypoint.sh line 343);
#      started as root, this candidate fails closed instead of dropping privileges.
# PostgreSQL itself (18.x from apt.postgresql.org, data directory layout, entry point, defaults)
# is the official image's, unchanged.
#
# Every input that decides the image content is in this file (inputs hash, see build-candidates.sh).
FROM postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328
USER root
RUN set -eux; \
    snap=20261214T230000Z; mkdir /tmp/aegis-apt; \
    printf '%s\n' \
      "Types: deb" \
      "URIs: http://snapshot.debian.org/archive/debian-security/$snap" \
      "Suites: trixie-security" "Components: main" \
      "Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp" \
      "Check-Valid-Until: no" > /tmp/aegis-apt/aegis-candidate.sources; \
    apt_only() { apt-get -o Dir::Etc::SourceList=/dev/null -o Dir::Etc::SourceParts=/tmp/aegis-apt \
      -o Acquire::Retries=5 "$@"; }; \
    apt_only update; \
    apt_only install -y --no-install-recommends --only-upgrade --download-only \
      'libc6=2.41-12+deb13u6' 'libc-bin=2.41-12+deb13u6' 'libc-l10n=2.41-12+deb13u6' 'locales=2.41-12+deb13u6' \
      'libssl3t64=3.5.10-1~deb13u1' 'openssl=3.5.10-1~deb13u1' 'openssl-provider-legacy=3.5.10-1~deb13u1'; \
    mkdir -p /usr/share/aegis-candidate/postgres; \
    (cd /var/cache/apt/archives && sha256sum *.deb) > /usr/share/aegis-candidate/postgres/debs.sha256; \
    apt_only install -y --no-install-recommends --only-upgrade \
      'libc6=2.41-12+deb13u6' 'libc-bin=2.41-12+deb13u6' 'libc-l10n=2.41-12+deb13u6' 'locales=2.41-12+deb13u6' \
      'libssl3t64=3.5.10-1~deb13u1' 'openssl=3.5.10-1~deb13u1' 'openssl-provider-legacy=3.5.10-1~deb13u1'; \
    echo "snapshot: http://snapshot.debian.org/archive/debian-security/$snap trixie-security" \
      > /usr/share/aegis-candidate/postgres/source.txt; \
    rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*.deb /tmp/aegis-apt; \
    rm -f /usr/local/bin/gosu; \
    ! command -v gosu
LABEL org.aegis.candidate="postgres" \
      org.aegis.candidate.decision="COORD-20261214-PO-014/DEC-054" \
      org.aegis.candidate.upstream="postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328"
