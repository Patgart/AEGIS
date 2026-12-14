<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-002 deployment design probe (disposable)

This is discovery evidence for COORD-20261214-PO-007. It is not product code and not a release artifact. All data, secrets and certificates are synthetic and generated per run.

## Contents

| Path | Purpose |
|---|---|
| `probe.sh` | Runner. It reuses the WP-001 fail-closed preflight from `../wp-001-evidence/replay-lib.sh`: generated, unchoosable project name, refusal on failed inventory, per-run scratch. It removes only its own project and image tag |
| `probe-app/` | Synthetic Django 6.1.4 project. `requirements.lock` is hash-locked for Python 3.14. The `Dockerfile` builds offline as non-root. `migrate_locked` is the advisory-lock migration command. `PROBE_RELEASE=1/2/fail` simulates successive releases |
| `probe-stack/` | Candidate `compose.yaml`, `compose.external-proxy.yaml` and `Caddyfile` |
| `logs/run-41f7876/` | Raw logs of the recorded run (sections 00–99), `console.txt` and the Syft package table |

## Recorded run

- **Revision:** `41f78761a38ff8896ef4ca71852c75b0ef1c822db329f3bccbd8105e03353b5d`, from a fresh `git clone`.
- **Date:** 2026-12-14, 15:12–15:14 UTC.
- **Host:** disposable cloud container, Ubuntu 24.04, Docker 29.9.3, Compose v5, amd64, IPv4 only.
- **Command:**

```sh
AEGIS_PROBE_DISPOSABLE=1 bash <clone>/docs/architecture/wp-002-evidence/probe.sh \
  <clone>/docs/architecture/wp-002-evidence /tmp/wp2final-scratch /tmp/wp2final-logs
```

The scratch and log directories must be new and outside the checkout.

| Section | Result |
|---|---|
| 10 build | PASS: offline hashed build, `user=10001:10001`, 305 MB; Python 3.14.11, Django 6.1.4, psycopg 3.3.10 binary (libpq 180007), gunicorn 27.0.1 |
| 30 clean install, integrated Caddy, custom certificate | PASS: `/readyz` 200 over HTTPS with the synthetic CA, `secure_request: true`; without the CA curl exit 60 |
| 40 privilege and network | PASS for all five services (non-root except one-shot `proxy-init` with `CAP_CHOWN`, read-only, `cap_drop ALL`, no-new-privileges, no socket, only `127.0.0.1:8443` published). `backend` and `edge` internal; app has no default route; external name lookup fails; DB port not published or reachable |
| 50 concurrent migrations | PASS: second job waited for the lock, both exit 0, no duplicate migration rows |
| 60 upgrade 1→2 | PASS: backup taken, migration applied, data migration ran, 200 |
| 70 failed migration | PASS: migrate-first left the old app serving (200); full rollback (no partial table, 0 mutated rows, not recorded); failed-release process 503 with pending migration. **Finding:** a plain `compose up` of the failing release left the app `created` and the site at **502** until recovery; recovery to release 2 returned 200 |
| 75 restore | PASS: release-1 dump restored into a scratch database with release-1 rows and no release-2 table |
| 80 existing-proxy mode | PASS: 200 with `X-Forwarded-Proto` (`secure_request: true`), `false` without it, 400 for a foreign Host. **Finding:** app has a default route in this mode |
| 85 internal CA | PASS: 200 with the extracted Caddy root |
| 86 ACME | Configuration only: offline `caddy adapt` shows Let's Encrypt and ZeroSSL issuers. No issuance |
| 90 SBOM / scan | SBOM PASS: Syft CycloneDX, 2,777 components; raw file SHA-256 `6fe8bbd245992f71a44e75715a98e19b9f803bbe0e78acf17d6c12d8e900a5b1`, not committed. The psycopg bundled libraries appear only as files. Scan **BLOCKED**: Grype database host refused by the environment proxy |
| 99 teardown | PASS: no containers or volumes left for the project; image tag removed |

## Issues found and fixed during development runs (before the recorded run)

1. The app health check used Host `127.0.0.1`, which strict `ALLOWED_HOSTS` rejected. It now sends the first allowed host.
2. `proxy-init` used `chown -R`, which failed on the second start because root without `CAP_DAC_OVERRIDE` cannot traverse Caddy's 0700 directories. It is now non-recursive.
3. With `edge` as a normal bridge, the app had a default route and resolved external names. `edge` is now internal and the proxy has a separate `ingress` network.

## Not run

ARM64, IPv6, ACME issuance (Pebble image unavailable), vulnerability scan, the Debian-`libpq5` driver build (Debian mirrors unreachable), a real operator proxy (nginx/Traefik), rootless Docker/Podman, and performance sizing.
