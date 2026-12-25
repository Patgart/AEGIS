<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Pre-integration bundle files (TEST FIXTURE)

`compose.yaml`, `compose.ipv6.yaml` and `caddy/Caddyfile` exactly as released before the WP-004
O1 proxy integration (COORD-20261224-PO-006), taken from `8b031cd`. `build-fixture-releases.sh`
overlays them on a scratch copy of the product bundle, without `aegis_edge.py` and the `trust-*`
Caddy files, to build the `fpre` release: an installation from before the integration, so that
the deployment suite can update it to the integrated bundle, roll back to it after a failed update
and update it again (edge network recreated with the plan). Not shipped.
