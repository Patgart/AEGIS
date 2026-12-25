# AEGIS

AEGIS is an open-source, self-hosted email and DNS security posture management platform. Its guiding principle is enterprise-grade security with homelab-grade deployment simplicity. The product vision is in [project/VISION.md](project/VISION.md).

## Status

AEGIS v0.1 is in development. WP-001 through WP-003 are accepted for their assigned scope. The development build serves the application shell and public API metadata. The proposed installer update has an [open risk of removing unrelated containers during network changes](project/AGENT_COORDINATION.md#coord-20261225-po-001--network-transition-review). Operator sign-in and protected routes remain unavailable. The development image has an [open security scan finding](project/AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review). Backup, inventory import, assessment replay and active assessment controls remain design work. No supported release is available for installation or upgrade.

## Installation and upgrades

Read the [installation and upgrade guide](docs/installation/install-and-upgrade.md) for prerequisites, verification steps and recovery limits.

## Development

Canonical commands, prerequisites and CI checks are in [docs/development.md](docs/development.md).

## Licence

Copyright the AEGIS contributors.

AEGIS is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License, version 3 only (SPDX: `AGPL-3.0-only`), as published by the Free Software Foundation. See [LICENSE](LICENSE). Source files carry `SPDX-License-Identifier: AGPL-3.0-only` headers.

AEGIS is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU Affero General Public License for more details.

Third-party dependencies keep their own licences. See the [third-party software inventory](https://github.com/Patgart/AEGIS/blob/3c9eae8122031ef3c655891e7b49053697d2c0f0cac680d80dde5e2b43ef8e7d/docs/THIRD_PARTY.md) for versions, licences, upstream components and outstanding checks. Datasets, feeds and compliance material need separate redistribution review before they are added.
