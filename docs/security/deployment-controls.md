# Deployment security controls and their tests (WP-002)

Each control below is implemented in `deploy/` or `backend/src/aegis/ops/` and exercised by
`deploy/tests/run-deployment-tests.sh`. The section names refer to that suite's log files
(`<section>.log` in the `deploy` workflow artifacts and job log). Results per revision and
architecture are recorded in the DEV handoff in `project/AGENT_COORDINATION.md`.

| Control | Implementation | Suite section |
|---|---|---|
| Non-root services, no capabilities, read-only root, `no-new-privileges`; no Docker socket, privileged mode or host network | `deploy/bundle/compose.yaml` (`x-hardening`, users 10001/999/10002; `proxy-init` keeps only `CAP_CHOWN` and has no network) | 35-containers-and-network |
| App, migration job and database on internal networks only; only the proxy's HTTPS port is published | `backend` and `edge` networks are `internal: true`; ports only on `proxy` | 35, 85-ipv6 (IPv6 egress) |
| Separate bootstrap, migrator and runtime database roles; each container holds only its own credential; the runtime role cannot change the schema; the bootstrap superuser cannot log in over the network | `deploy/bundle/db-init/10-aegis-roles.sh`, `role_check` command, compose secrets | 30-database-principals, 65 (restored database) |
| Trusted forwarding: client-supplied forwarding headers are ignored or removed; Django trusts only the proxy's `X-Forwarded-Proto`; strict `Host` validation | `deploy/bundle/caddy/Caddyfile`, `backend/src/aegis/settings.py` | 25-upgrade, 70-relay-mode |
| Relay mode: only the operator proxy with the installer-issued client certificate reaches Caddy; others fail in the TLS handshake | `site-relay.caddy` (`require_and_verify`), `aegisctl relay-credentials` | 70-relay-mode |
| Readiness gating: the app is not ready, and refuses to start, with no database, an open update, a pending migration or applied migrations that do not match the release | `aegis.ops.readiness`, `serve_check`, `aegis-serve`, compose health checks | 20-install, 40, 65 |
| Explicit certificate source, no fallback; refusal when the selected source is incomplete | `aegisctl` `validate`/`check_certificate_source`, `tls-*.caddy` | 20-install, 70, 75-internal-ca, 80-acme-local-ca |
| Signed releases: untrusted signer, wrong namespace, edited manifest, altered image or bundle are refused before anything is loaded or started | `aegisctl release-add` (`ssh-keygen -Y verify`, SHA-256 of archives, image IDs from the archive) | 15-release-verification |
| Serialized update; capture refused with live writers; concurrent and interrupted updates cannot bypass the sequence | `aegisctl` lock and journal, unique open-marker index, `serve_check` | 40-serialization-and-interruption, 45-capture-refusal |
| Evidence bound to installation, update, database, image digests, migration contents and backup; stale, foreign, tampered or wrong-mode evidence refused | `aegis.ops.gate`, `aegisctl _capture` | 60-evidence-binding, 65 |
| Atomic, partial (resume) and non-atomic failures; verified restore into a new database before cutover; corrupted dump refused | `aegisctl update/resolve/recover`, `migrate_locked` | 50, 55, 65 |
| Image contains no build inputs, wheels or package installers; system libpq pinned | `deploy/image/Dockerfile` | 10-build |
| SBOM and vulnerability gate: no fixable Critical/High, every unfixed Critical/High has a disposition | Syft/Grype, `deploy/security/check-scan.py`, `vulnerability-dispositions.json` | 90-sbom-and-scan |

All test data, keys and certificate authorities are synthetic and created per run. The ACME
test uses a local ACME CA container on the ingress network; no public CA is contacted.

Known limitations are listed in `docs/installation/deployment.md` section 7.
