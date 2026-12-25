<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Compose-managed network bundle (test fixture)

`compose.yaml` and `compose.ipv6.yaml` exactly as released by DEV-089 to DEV-092 (`807a920`):
the edge plan, but networks that Compose creates and manages. `build-fixture-releases.sh` builds
release `fmanaged` (f2's image, registers as `f2`) from them to exercise legacy network
transitions and old-bundle execution under installation-owned networks (F-091, DEC-071). Not
product code.
