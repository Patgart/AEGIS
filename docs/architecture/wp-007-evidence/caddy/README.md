<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007 N-9 and N-10 with the pinned Caddy image (COORD-20261222-PO-010)

`n9-n10.sh` uses the Caddy image pinned in `deploy/bundle/compose.yaml` (v2.11.9) and
`busybox:1.37`. Everything runs on disposable `--internal` Docker networks, with no host
network, no privileged container and no Docker socket in any container. `make_certs.py` writes
a synthetic CA and a `svc.test` certificate whose OCSP URL names the fixture responder.

Results, from [n9-n10.txt](logs/n9-n10.txt): 7 checks PASS.

- **N-9:** with defaults, Caddy contacted the fixture OCSP responder named in a `files`
  certificate on start. With `ocsp_stapling off` it made no request. The site answered in both
  cases.
- **N-10:** a second Caddy, acting as the proxy, obtained a certificate from a local ACME CA
  (Caddy `acme_server`) over an internal network that holds only the CA. From the proxy, the
  following failed:
  - another network's server, by name and by address;
  - the internet (1.1.1.1).

  The CA itself was reachable (control).

**Limit:** this proves isolation by network membership. Restricting egress to a *public* ACME
host by name needs an egress filter (a forward proxy or host firewall rules), as set out in the
WP-007 inventory, §4a.
