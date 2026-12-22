<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-007 N-9 and N-10 with the pinned Caddy image (COORD-20261222-PO-010, F-068 under PO-012)

`n9-n10.sh` uses these pinned images:

- the Caddy image from `deploy/bundle/compose.yaml` (v2.11.9);
- the Python base image of the AEGIS app (`deploy/image/Dockerfile`), for the client;
- `busybox:1.37`, for the OCSP responder.

Everything runs on disposable `--internal` Docker networks, with no host network, no privileged
container and no Docker socket in any container. `make_certs.py` writes the synthetic
certificates:

- a synthetic CA;
- a `svc.test` certificate whose OCSP URL names the fixture responder;
- a `sink.test` certificate;
- an unrelated CA, used for the verification control.

## F-068 correction

The DEV-060 version had two faults:

- it used `wget --no-check-certificate` for its controls;
- it tried a public address (1.1.1.1), where only a failed `wget` stood for "no route".

**Verified TLS everywhere.** Every HTTPS check now goes through `verify_get.py`:
`ssl.create_default_context(cafile=…)`, with certificate and host-name verification asserted
on, run in a disposable client container. The client checks either the network under test or
the proxy's own network namespace (`--network container:n10-proxy`). A **verification control**
proves the checks really verify: the same site, checked against a CA that signed nothing
there, is refused (`SSLCertVerificationError`).

**No public address.** Isolation is shown in three ways:

- **A controlled sink.** A Caddy HTTPS server on another internal network logs every handled
  request. A negative check passes only if the client was refused **and** the sink counted
  no request. Its positive control is a verified request from the sink's own network, which
  the sink counts as exactly 1.
- **Route inspection.** The proxy namespace's `/proc/net/route` and `/proc/net/ipv6_route`
  must have no default route, and only routes inside the CA network's subnet. The control is
  a namespace on Docker's default bridge, which shows its default route; nothing is sent from
  that namespace.
- **Reachable controls.** Caddy obtains a certificate from the local ACME CA (verified with
  `acme_ca_root`). The CA directory answers a verified request from the proxy's namespace.

## Results ([n9-n10.txt](logs/n9-n10.txt)): 14 checks PASS

**N-9:**

- With defaults, Caddy contacted the OCSP responder named in a `files` certificate
  (1 request in 15 s).
- With `ocsp_stapling off` it made none.
- The site answered a verified request in both cases.
- The unrelated-CA control was refused.

**N-10:**

- ACME issuance worked with egress limited to the CA network.
- The CA was reachable from the proxy's namespace, verified (200).
- The sink answered on its own network (200, counted 1).
- From the proxy's namespace the sink was refused by name (`gaierror`) and by address
  (`OSError`), with 0 sink requests each time.
- The proxy namespace's only route is `172.18.0.0/16 dev eth0`, the CA network; the bridge
  control shows `0.0.0.0/0`.

N-1 to N-8 (client) were re-run after the F-067 correction: 69/69 cases
([client evidence](../client/README.md)).

**Limit:** this proves isolation by network membership. Restricting egress to a *public* ACME
host by name needs an egress filter (a forward proxy or host firewall rules), as set out in the
WP-007 inventory, §4a; per DEC-032 a filtering proxy is preferred. No public host was contacted.
