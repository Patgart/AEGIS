# WP-004 design discovery evidence (COORD-20261220-PO-008)

Disposable probes for [ADR-034 (draft)](../../adr/ADR-034-local-identity-enrolment-and-sessions.md) and the [WP-004 identity design](../WP-004-identity-design.md). Not product code, not shipped in any image, and not run by CI. Synthetic data, throwaway certificates and private Docker networks only. Each probe removes what it creates.

| Probe | Command (as run) | Environment | Result |
|---|---|---|---|
| `probes/enrolment-race.py`: one-time enrolment primitive under concurrency, plus a naive check-then-insert negative control and sequential replay | `cd backend && uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/enrolment-race.py "host=127.0.0.1 port=55433 user=postgres password=<probe-only> dbname=postgres" 16 20` | Official PostgreSQL 18.7 at the Compose pin `postgres@sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1` in a disposable container; psycopg 3.3.10 from the backend lock; Python 3.14 | PASS: 20/20 rounds with exactly one administrator; control created 16 ([log](logs/enrolment-race.txt)) |
| `probes/client-address/run.sh`: client address seen by the app with the proposed `X-Aegis-Client-Ip` header, integrated and relay modes, spoofed headers, mTLS refusals, and controls without `trusted_proxies_strict` and without trusted proxies | `bash docs/architecture/wp-004-evidence/probes/client-address/run.sh docker.io/library/caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7 nginx:1.29-alpine python:3.14-slim-trixie` | Caddy v2.11.9 (Compose pin), nginx 1.29.8 (`sha256:5616878291a2…`) as operator proxy fixture, echo upstream on `python:3.14-slim-trixie` (`sha256:03d49e06b761…`); IPv4 only | PASS 11/11 ([log](logs/client-address.txt)) |
| `probes/totp-reference.py`: RFC 4226/6238 vectors with the standard library, window and replay rule | `python3 -I docs/architecture/wp-004-evidence/probes/totp-reference.py` | Python 3.13.18 (standard library only) | PASS 36/36 ([log](logs/totp-reference.txt)) |

Probe host: the DEV cloud container (Docker 29, linux/amd64), repository at merge `6d956ef` plus these uncommitted files; the submitted revision is posted on PR #3. Ruff format/check and ShellCheck 0.9.0 (`-S warning`) pass on the probe files.

Not verified by these probes: IPv6, Django integration, browser flows, more than one app replica, operator proxies other than nginx, and any product code (none exists for WP-004).
