# Installing AEGIS v0.1 (Docker Compose, `aegisctl`)

Status: WP-002 implementation, submitted for PO review (COORD-20261214-PO-011). Design: ADR-005,
ADR-033 r3 and `docs/architecture/WP-002-deployment-design.md`. This page describes what the
code in `deploy/` does; it is not a release announcement. No AEGIS release has been published.

AEGIS runs as one Docker Compose project that only `aegisctl` operates. `aegisctl` is a single
Python file (standard library only) shipped inside every signed release bundle.

## 1. Supported platforms and preconditions

| Item | Requirement | Verified by |
|---|---|---|
| Architecture | linux/amd64, linux/arm64 | `deploy` workflow on `ubuntu-24.04` and `ubuntu-24.04-arm` |
| Container engine | Docker Engine 27 or later with the Compose v2 plugin (`docker compose`) and BuildKit; classic and containerd image stores | CI runners (classic store), DEV host Docker 29 (containerd store) |
| Host Python | 3.9.17+, 3.10.12+, 3.11.4+ or 3.12+ (needs `tarfile` extraction filters) | DEV host 3.11 and 3.13, CI 3.12 |
| OpenSSH | `ssh-keygen` 8.1+ (`-Y verify` for release signatures) | CI and DEV host |
| OpenSSL | `openssl` CLI, only for `aegisctl relay-credentials` | CI and DEV host |
| Privilege | root, or an administrator who owns `AEGIS_HOME` and may use Docker. Root is needed to give secret files their consumers' UIDs (10001 app, 999 PostgreSQL). | CI (root) |
| Memory and disk | Not yet measured. The suite runs on 4-vCPU/16 GB hosted runners. The update backup needs free space for one `pg_dump` per update in `AEGIS_HOME/evidence`. | Sizing is an open limitation (section 7) |

Not supported in v0.1: rootless Docker, Podman, Docker Desktop, Swarm or Kubernetes. Rootless
Docker was not tested; its port publishing and UID mapping differ, so treat it as unsupported.

## 2. What runs

| Service | Image (pinned by digest) | User | Networks | Published |
|---|---|---|---|---|
| `db` | `postgres:18-trixie` | 999 | `backend` (internal) | nothing |
| `migrate` (one-shot, only during install/update) | AEGIS app image | 10001 | `backend` | nothing |
| `app` (Gunicorn, port 8000) | AEGIS app image | 10001 | `backend`, `edge` (both internal) | nothing |
| `proxy-init` (one-shot `chown` of the proxy volumes) | `busybox:1.37` | 0, only `CAP_CHOWN` | none | nothing |
| `proxy` (Caddy 2) | `caddy:2` | 10002 | `edge`, `ingress` | `AEGIS_HTTPS_BIND:AEGIS_HTTPS_PORT -> 443/tcp` |

Every service runs with a read-only root filesystem, `cap_drop: [ALL]` and `no-new-privileges`.
No service mounts the Docker socket, runs privileged or uses host networking. The proxy binds
443 inside its own network namespace through the namespaced sysctl
`net.ipv4.ip_unprivileged_port_start=443`, not through a capability.

Ports: only the proxy's HTTPS port is published (default `0.0.0.0:443`, set with
`--https-bind/--https-port`; with `--ipv6` also `[::]` or `--https-bind6`). There is no plain HTTP
listener: HTTP-01 ACME is disabled, so port 80 is not needed. PostgreSQL 5432 and Gunicorn 8000
are reachable only on internal Docker networks; the app, the migration job and the database have
no route off the host.

Edge network (WP-004 O1 proxy integration, COORD-20261224-PO-006). Releases whose bundle contains
`aegis_edge.py` (a copy of `backend/identity/edge.py`) give the internal `edge` network between
Caddy and the app a planned address layout instead of a Docker-assigned one:

| Setting (`AEGIS_HOME/config/aegis.env`, `init` option) | Default | Rule |
|---|---|---|
| `AEGIS_IPV4_EDGE` (`--ipv4-edge`) | `10.174.91.0/24` | a network (host bits zero) inside `10.0.0.0/8`, `172.16.0.0/12` or `192.168.0.0/16`, `/16` to `/29` |
| `AEGIS_IPV6_EDGE` (`--ipv6-edge`, only with `--ipv6`) | `fd00:ae91:5:2::/64` | inside `fd00::/8`, `/48` to `/124` |

From each subnet `aegisctl` derives the gateway (network + 1), Caddy's fixed address (network + 2)
and Docker's dynamic range (the upper half, so no other container can take Caddy's address). The
app receives the same plan as `AEGIS_PROXY_PEERS` and `AEGIS_PROXY_EDGE_SUBNETS`. A subnet that
overlaps another Docker network, a host route or a relay range is refused (exit 5) before anything
changes. Before `install`, `start` and `update` (while the previous release still runs) `aegisctl`
checks the effective Compose configuration and runs `caddy adapt` on the bundle's Caddyfile in the
pinned Caddy image (offline, read-only, unprivileged); after start it compares the live network and
Caddy's addresses with the plan. Changing an edge setting on an existing installation recreates the
`edge` network at the next `start` or `update`. `aegisctl proxy-check` prints the plan and the live
comparison without changing anything. The application does not yet use these values for any
operation: no identity or other protected route exists.

Installation-owned networks (F-091, F-092; DEC-071, COORD-20261224-PO-013). `aegisctl` creates,
records, verifies and, in one planned case, replaces the three networks
`<AEGIS_PROJECT>_backend`, `_edge` and `_ingress`; Compose only attaches services to them and
never creates, changes or removes them.

- **Projection.** Every Compose command that `aegisctl` runs gets a generated last file,
  `AEGIS_HOME/state/compose-networks.yaml`, that declares the three networks `external` under these
  names. Bundles of this revision declare them external themselves; older signed bundles (with
  Compose-managed networks) run unchanged under the projection, their files are not modified.
  Before `install`, `start`, `update`, `resolve` and `proxy-check` the rendered model
  (`docker compose config`, profile `jobs` included) must attach services only to these three
  external networks: no other network, no network Compose would manage, no `network_mode` other
  than `none`.
- **One plan.** Isolation, IPv6 and addresses come from the installation's configuration and, for
  `edge`, the signed bundle's allocator, never from the rendered Compose file: `backend` and `edge`
  internal, `ingress` not; with `AEGIS_IPV6=1` the unique-local subnets `AEGIS_IPV6_BACKEND`
  (default `fd00:ae91:5:1::/64`), `AEGIS_IPV6_EDGE` and `AEGIS_IPV6_INGRESS` (default
  `fd00:ae91:5:3::/64`); `edge` with the planned subnets, gateways and dynamic ranges (a bundle from
  before the integration accepts any single IPv4 subnet). Driver (`bridge`, local scope),
  isolation, IPv6 and IPAM of every live network are compared with the plan before and after
  each start; a difference refuses (exit 5).
- **Creation.** A missing network is created by `aegisctl` (`docker network create`) with the
  plan and three labels: `org.aegis.installation` (this installation's random identity),
  `org.aegis.network` (the role) and `org.aegis.intent` (random, per creation). Before the call
  the intent is written to `state/networks.json` (format 2) as pending; afterwards the ID that
  Docker returned replaces it as the record (origin `created`). If the creation fails (for example
  because another owner took the name in between), nothing is recorded and the other network is
  left alone.
- **Use.** A network is used only as the unique network of its name (a second network of the
  same name refuses) and with one of these origins: `created` (record ID equals the live ID and
  all three labels match), `recovered` (see interrupted creation) or `legacy-attributed`. The
  labels are public identifiers and never authority on their own: a network carrying this
  installation's labels without a matching record (a copy, another installation's, or lost
  state) refuses. On `edge` any container outside the installation, running or stopped, refuses.
  After each Compose command the same IDs must still be there.
- **Legacy networks** (created by Compose for an `aegisctl` before this revision, including a
  format 1 `networks.json` of DEV-091/092, which is not provenance): attributed for use only if
  they carry Compose's labels for this project and role and at least one of this installation's
  containers (Compose working directory `AEGIS_HOME`, first Compose file a bundle under
  `AEGIS_HOME/releases`) uses them; then recorded as `legacy-attributed`. A format 1 entry naming
  another ID refuses. `aegisctl` never removes a legacy network. A legacy network that differs
  from the plan (in particular the Docker-assigned `edge` network of a release from before the
  edge integration, when updating to an integrated release) refuses before the update journal;
  see reconciliation below.
- **Edge replacement (DEC-072).** When the release about to start needs another `edge` layout and
  the network is `aegisctl`'s own (`created` or `recovered`), `aegisctl` checks the network's ID,
  labels and members in one snapshot and fixes the set of containers it may touch: only members
  verified as this installation's (any other member refuses before anything changes). It then
  inspects the network and all containers again before each step: before stopping, before
  removing the containers and before removing the network. A member outside the fixed set, a
  verified member that left or no longer belongs to the installation, or a changed network ID
  refuses at that step; nothing outside the set is ever stopped, removed or disconnected, and the
  record is kept. If Docker refuses the network removal (a container joined at the last moment)
  the refusal says so; if a stopped container of someone else joined between the last check and
  the removal (Docker removes a network that only stopped containers reference, and has no
  conditional removal), the command reports it after the removal and leaves the container alone.
  Compose recreates this installation's containers on the new network. This happens only on
  `start` (also inside `update`, `resolve` and rollback) and one-off app commands, not for the
  database or migration job. During an update the replacement runs after the cutover: a refusal
  leaves the journal at `finalizing` and `aegisctl resolve` retries (DEC-070).
- **Interrupted creation.** A pending intent without a record is resolved by the next command:
  if the unique network of the name carries exactly that intent, this installation and role,
  equals the plan and no container references it, it is recorded (`recovered`); if no network or
  one without the intent has the name, the intent is dropped and that network is judged on its
  own evidence (refused unless it is this installation's). Anything else refuses.
- **State binding.** `state/installation.json` (created by `init`, or by the first command of this
  revision on an existing installation) binds the identity to `AEGIS_HOME` and `AEGIS_PROJECT`;
  `networks.json` names that identity. State copied, moved or restored to another home or project
  refuses before any network is used or created. Keep both files with the installation state
  (0600, root) and in backups.
- **F-092 attachment.** Both the app and Caddy must be attached to the `edge` network in the
  effective configuration, and after a start both running containers must be members of the same
  network ID. A target whose configuration fails this is refused before the update journal, so
  the previous release keeps serving. A live difference after a start fails the command (exit 1);
  `aegisctl start` reattaches a disconnected app or proxy. During an update this happens after
  the cutover: the journal stays at `finalizing` and `aegisctl resolve` repeats the start; it does
  not return to the previous release (DEC-070 option A, resolve forward; see the update runbook,
  section 5).
- **Cleanup.** `docker compose down` (and `aegisctl stop`) leaves the networks in place; the next
  start uses them again. To uninstall, stop the installation and remove its containers, then
  remove the networks recorded in `state/networks.json` by their IDs (`docker network rm <id>`)
  after checking that each live network still has that ID and that no container uses it
  (`docker ps -a --filter network=<id>` empty); a network with another ID or with another owner's
  container is not this installation's to remove (see reconciliation).

Reconciliation after a network refusal (F-094, DEC-071/072). A refusal (exit 5) names the network,
its ID and the reason; it changes nothing, except where an edge replacement says which of this
installation's own containers it already stopped or removed. Neither a network's name, its
labels, a record in `state/networks.json`, nor an inspection that looks familiar gives anyone
authority to delete a network or a container: only its owner decides. Do not edit or delete
`state/networks.json` or `state/installation.json` to bypass a refusal (without them nothing is
adopted). Find the case from the refusal text:

| Refusal says | Case | What to do |
|---|---|---|
| `container(s) outside this installation use it`, `joined it`, `still reference it`, `Docker refused to remove edge network` | **Foreign container** on this installation's network | Do not stop, remove or disconnect it. Find its owner (`docker inspect <container>`: name, labels, image) and ask them to remove it or move it to another network. Then repeat the command (`aegisctl start`, or `aegisctl resolve` for an open update). |
| `this installation recorded ID …; the network was replaced outside aegisctl` | **Replaced**: another network now holds the recorded name | Do not remove it: the record shows only what this installation created, not who created the replacement. Stop the installation (`aegisctl stop --all`) and involve the host's administrators to find its owner (for example `docker events`, the host's audit records). Only the owner removes it; then `aegisctl start` creates the network as planned. |
| `has no record of it and none of its containers uses it`, `carries AEGIS installation labels, but this installation has no creation record`, `Docker networks are named` (duplicates), `carries its intent but cannot be confirmed`, a backend or ingress network that `differs from the plan` | **Unknown** origin (another installation's, a copy, lost state, a substitution) | Stop and involve whoever administers Docker on the host. Do not delete by name. If the network belongs to someone else and must stay, give this installation another `AEGIS_PROJECT` (a new installation) or `edge` subnet. |
| `differs from the plan … it was not created by this aegisctl (legacy-attributed) and is not removed automatically` | **Verified legacy** network of this installation (created by Compose for an earlier `aegisctl`; attributed by Compose's labels and this installation's containers) | The one case for a manual removal, by the installation's operator: `aegisctl stop --all`; check that `state/networks.json` records this exact ID with origin `legacy-attributed`; check with `docker network inspect <id>` and `docker ps -a --filter network=<id>` that every container that uses it carries this installation's Compose labels (project `AEGIS_PROJECT`, working directory `AEGIS_HOME`) and that it carries Compose's labels for this project and role; then `docker network rm <id>` and `aegisctl start` (then repeat the update). If any check fails, treat it as unknown. |
| (no refusal) | **Installer-created** (`created`, `recovered`) | `aegisctl` replaces and verifies these itself; never remove them by hand while the installation exists (see cleanup for uninstalling). |
| `the state was copied, moved or restored elsewhere` | **Copied state** | A copied home is not a new installation: create one with `aegisctl init`. |

After a legacy removal, this installation's stopped containers that still reference the removed
network are removed (verified as this installation's) and recreated by Compose.

Upgrade order: use the `aegisctl` of this revision before registering a release whose bundle
declares external networks; an earlier `aegisctl` cannot start it (Compose refuses the missing
external networks before creating anything).

### Logs (DEC-033, F-064)

`docker logs <project>-app-1` shows one JSON object per line. The fields come from a fixed
allowlist (`backend/src/aegis/ops/logs.py`): `time`, `severity`, `logger`, `event` and, per
event, bounded values. The app logs no request line, path, query, header, body, client address,
client-supplied identifier or exception text.

| Event | Fields | When |
|---|---|---|
| `http.request` | `status`, `duration_ms`, `request_id` (server-generated, also sent as `X-Request-ID`) | Every request except the health probes `/livez` and `/readyz` |
| `readiness.changed` | `state`, `previous`, `reasons` (`no-database`, `database-unavailable`, `installation-missing`, `update-open`, `migrations-pending`, `migrations-mismatch`, `other`) | Once per worker when readiness changes, not on every probe |
| `log` (Django, gunicorn) | `status` and `error_class` where present; `message` only for gunicorn start-up/shutdown templates and AEGIS's own bounded messages | Server errors, denied hosts, worker start and stop |

Gunicorn's own access log is off (`aegis.ops.gunicorn_conf`). To match a user report to a log
line, use the response's `X-Request-ID`. Rotation of the Docker log files is the operator's
Docker daemon setting (WP-008 M-10). The one plain-text line, `serve check passed`, comes
from the start-up check before gunicorn starts.

## 3. Proxy and certificate modes

Choose exactly one proxy mode and one certificate source at `init`. There is no implicit
default and no fallback between sources: if the selected source is incomplete, `install`,
`start` and `update` refuse (exit 5) and nothing starts.

| `--proxy-mode` | Meaning |
|---|---|
| `integrated` | Caddy is the public TLS endpoint. |
| `relay` | Your existing reverse proxy is the public endpoint and forwards to Caddy over TLS with a client certificate. Caddy rejects any client without a certificate from the installation's operator CA during the TLS handshake. Requires `--tls-mode files`. |

| `--tls-mode` | Certificate source | Files in `AEGIS_HOME/certs/` |
|---|---|---|
| `files` | Operator-supplied certificate and key | `cert.pem`, `key.pem` |
| `internal` | Caddy's own local CA (clients must trust the root exported from the proxy volume) | none |
| `acme` | ACME, TLS-ALPN-01 on port 443, against a CA your host trusts publicly | none; `--acme-directory https://...` and `--acme-email` required |
| `acme-private` | ACME against a CA whose root you provide (for example an internal ACME CA) | `acme-root.pem`; directory and email required |

Relay mode additionally needs `operator-client-ca.pem`, written by
`aegisctl relay-credentials <out-dir>`. That command creates an EC P-256 client CA and one client
certificate/key for your operator proxy in `<out-dir>`, and copies the CA certificate into
`certs/`. Configure your proxy to present that client certificate and to verify the AEGIS server
certificate (`cert.pem`'s CA); never disable verification. `deploy/tests/fixtures/operator-proxy/nginx.conf`
is the nginx example the tests use.

Forwarding: by default Caddy is configured without `trusted_proxies`, so it ignores any
`X-Forwarded-*` header a client sends, sets `X-Forwarded-Proto: https` itself and strips
`Forwarded`, `X-Real-IP` and `X-Forwarded-Port`. Caddy also replaces any client-supplied
`X-Aegis-Client-Ip` with the address it determined itself (`{client_ip}`, exactly one value).
Django trusts only `X-Forwarded-Proto` and does not use forwarded host or port.

Relay client address (optional, relay mode only): `AEGIS_RELAY_TRUSTED_CIDRS`
(`--relay-trusted-cidrs`, space- or comma-separated) names the source ranges from which Caddy
accepts the operator proxy's `X-Forwarded-For` (`trusted_proxies static …` with
`trusted_proxies_strict`). Each entry must be a network with zero host bits, at most 64 entries,
nothing wider than IPv4 `/16` or IPv6 `/48` and no `0.0.0.0/0` or `::/0`; anything else, or the
setting in integrated mode, is refused (exit 5). Name the range from which your proxy reaches
Caddy as Caddy sees it (with Docker port publishing this is usually the `ingress` network's
subnet, not the proxy's own address). Without the setting `X-Aegis-Client-Ip` carries the
operator proxy's address.

## 4. Installation

```sh
# 1. Trust the AEGIS release key (allowed_signers format, identity "aegis-release").
#    Obtain the key fingerprint through a channel you trust; aegisctl refuses unsigned releases.
printf 'aegis-release namespaces="aegis-release" %s\n' "$(cat aegis-release.pub)" > allowed_signers

# 2. Extract aegisctl from a release bundle and verify the release with it (release-add verifies
#    the signature, the platform and the digests of the image and bundle archives).
sudo ./aegisctl --home /opt/aegis init --site aegis.example.org --proxy-mode integrated \
     --tls-mode files --trusted-signers ./allowed_signers
sudo install -m 0444 cert.pem /opt/aegis/certs/cert.pem
sudo install -m 0400 -o 10002 key.pem /opt/aegis/certs/key.pem
sudo ./aegisctl --home /opt/aegis release-add ./aegis-0.1.0
sudo ./aegisctl --home /opt/aegis install 0.1.0
sudo ./aegisctl --home /opt/aegis status
```

A release directory contains `release.json`, `release.json.sig`, `image.tar` and `bundle.tar`.
`release-add` copies these files into a root-only staging directory and verifies and loads only
the copies. It refuses (exit 5) a release whose signature is missing, made with another key or
namespace, or whose manifest, image archive, image digests or bundle archive changed after
signing. The signed manifest lists the image's content digests; aegisctl only ever runs the
image under one of them. A release
built with `--development` (psycopg binary wheels instead of Debian's system libpq) is labelled
`"development": true` and must not be installed outside a test host.

`init` creates `AEGIS_HOME` (mode 0700) with `config/aegis.env`, the trusted signers, generated
secrets (`secrets/`, one file per principal, mode 0400, owned by its consumer) and empty
`certs/`, `releases/`, `state/` and `evidence/` directories. `install` starts PostgreSQL (the
init script creates the bootstrap, migrator and runtime roles), runs the locked migration job
as `aegis_migrator`, then starts the app and proxy and waits until every health check passes.

## 5. Lifecycle commands, signals and stop states

| Command | Effect | Exit |
|---|---|---|
| `aegisctl start` | Re-verify the current release and start db, app, proxy; wait for health | 0/1/5 |
| `aegisctl stop [--all]` | Stop proxy and app (with `--all` also the database) | 0/1/5 |
| `aegisctl status` | Print the current release, database and any open update journal | 0 |
| `aegisctl proxy-check` | Print the edge plan (subnets, Caddy's addresses, app peers, client trust) and compare it with the running network and proxy; read-only | 0/1/5 |
| `aegisctl update <release>` | Serialized update (see `docs/administration/updates-and-recovery.md`) | 0/2/3/4/5 |
| `aegisctl resolve` | Finish an interrupted update | 0/2/3/4/5 |
| `aegisctl recover` | Restore the pre-update backup into a new database and cut over after verification | 0/4/5 |

Exit status: 0 success; 1 error; 2 update failed, previous release restarted; 3 restore
required; 4 stopped, evidence not usable, no release started; 5 refused, nothing changed;
64 usage.

Signals: Docker stops `app` with SIGTERM and Gunicorn finishes in-flight requests within its
25 s graceful timeout (30 s stop grace period). PostgreSQL gets SIGTERM (smart shutdown) with a
60 s grace period. Interrupting `aegisctl` (Ctrl-C, SIGTERM or SIGKILL) during an update leaves
the update journal in place; the app then refuses to start and every mutating command except
`resolve` and `recover` refuses until the update is resolved.

Restart policy: `db`, `app` and `proxy` use `restart: unless-stopped`; after a host reboot
Docker restarts them. While an update is open the app's start-up check refuses to serve, so
a reboot during an update cannot bring a half-updated release online.

Do not use plain `docker compose up/down` for routine work. It is not the update path; the app
refuses to start while an update is open, a migration is pending or the applied migrations do
not match the release's files.

### Bundled cryptography library (K1, PO-014)

The app image contains `cryptography` 51.0.1 (with `cffi` and `pycparser`). Its wheel carries
its own OpenSSL (4.1.1), separate from the Debian OpenSSL of the base image; Debian updates do
not patch it, a `cryptography` release does. `/app/k1.cdx.json` in the image records the wheel
and that OpenSSL; the release suite merges it into the image SBOM and scans it. No running AEGIS
code uses the library yet. To roll back the integration, install the previous release (no
database migration or host state depends on it).

Checking the record (release maintainers, from a repository checkout at the release revision;
read-only, no network for the image):

```
docker run --rm --network none --entrypoint cat <image> /app/k1.cdx.json > k1.cdx.json
python3 -I -B deploy/release/k1-inventory.py validate k1.cdx.json
```

`validate` refuses (exit 1) unless the record has exactly the wheel and its OpenSSL with the
canonical scanner identifiers (`pkg:generic/openssl@<version>`,
`cpe:2.3:a:openssl:openssl:<version>:*:*:*:*:*:*:*`), the wheel name, tags, SHA-256 property and
CycloneDX hash agree, and that SHA-256 is the one `backend/uv.lock` and the DR-19 pins admit
(F-069). It does not contact a scanner; the release suite (deployment section 90) additionally
proves that the scanner matched this component. Exit 64 is a usage error.

## 6. Ownership of keys, backups and evidence

| Material | Location | Owner | Notes |
|---|---|---|---|
| Release signing key | Release builder's offline key store, never on the AEGIS host | Release manager | The host only holds `config/allowed_signers`. Rotation: add the new public key to `allowed_signers` before installing releases signed with it, then remove the old key. |
| Django secret key, database credentials | `AEGIS_HOME/secrets/` | Installer (`aegisctl init`) | Generated on the host, never printed or logged. PostgreSQL receives SCRAM verifiers for the migrator and runtime roles, not the passwords. |
| TLS certificate and key, ACME root, relay client CA | `AEGIS_HOME/certs/` | Operator | Caddy-managed ACME and internal-CA keys live in the `caddydata` volume. |
| Relay client key | The `<out-dir>` of `relay-credentials` | Operator (operator proxy host) | Move it to the operator proxy and delete the local copy. |
| Registered releases (`release.json`, signature, bundle; the image is in Docker) | `AEGIS_HOME/releases/<release>/` (0700) | Installer (`aegisctl release-add`) | Re-verified before every use. Do not edit or replace; a replaced release is refused during an open update. |
| Update backup (`backup.dump`) and update record | `AEGIS_HOME/evidence/<update-id>/` (0700; files 0600/0400) | Installer (`aegisctl`) | Contains all database contents. Protect and retain them like the database; they are not encrypted at rest. `aegisctl` never deletes them. |
| Database volume | Docker volume `<project>_dbdata` | Operator | Regular backups beyond the per-update dump are WP-009 scope. |

## 7. Limitations of this revision

- Public ACME was not exercised: tests use a local ACME CA on the ingress network (no public CA
  call, by policy). Public ACME needs inbound 443 from the internet and DNS for the site.
- Relay mode propagates the original client address (`X-Aegis-Client-Ip`) only with
  `AEGIS_RELAY_TRUSTED_CIDRS`; the application does not use the client address yet.
- Releases from before the edge integration (no `aegis_edge.py` in the bundle) get a
  Docker-assigned `edge` subnet when `aegisctl` creates the network for them; `proxy-check`
  refuses them. Updating to an integrated release replaces an `aegisctl`-created `edge` network
  once; rolling back to such a release keeps the planned network (any single IPv4 subnet
  satisfies its plan). A Compose-created legacy `edge` network needs the reconciliation above.
- Ownership is proved for networks only (F-091). Volumes (`dbdata`, `caddydata`, `caddyconfig`)
  are still reused by name, as Compose does; two installations on one host need different
  `AEGIS_PROJECT` values.
- Host egress filtering is out of scope: internal networks have no route off the host, but the
  proxy's `ingress` network and the host firewall are the operator's to restrict.
- Rootless Docker, sizing and resource limits are not yet validated.
- IPv6 is verified on hosted runners only (the DEV container has no IPv6 stack).
