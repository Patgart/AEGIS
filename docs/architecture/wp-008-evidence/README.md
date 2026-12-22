<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-008 synthetic failure probe (COORD-20261222-PO-010)

`failure_probe.py` runs the product's gunicorn command (the flags of `deploy/image/aegis-serve`)
with `aegis.settings` on 127.0.0.1. All configuration is synthetic: a generated secret key, a
canary database password, and a database that is either refused or silent. The probe then
reads `/livez`, `/readyz` and the logs. The result is in [failure-probe.txt](logs/failure-probe.txt).

Each line is one of:

- PASS: a control that is present;
- GAP: a missing control confirmed by the probe;
- FAIL: something unexpected.

The inventory is [WP-008-operational-health-inventory.md](../WP-008-operational-health-inventory.md).
