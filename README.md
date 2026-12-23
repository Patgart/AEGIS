# AEGIS

AEGIS is an open-source, self-hosted email and DNS security posture management platform. Its guiding principle is enterprise-grade security with homelab-grade deployment simplicity. The product vision is in [project/VISION.md](project/VISION.md).

## Status

AEGIS v0.1 is in development. WP-001 is accepted. The development image has an [open security scan finding](project/AGENT_COORDINATION.md#coord-20261223-po-011--import-replay-and-image-review). Backup, inventory import and assessment replay remain design work. No supported release is available for installation or upgrade.

## Installation and upgrades

Read the [installation and upgrade guide](docs/installation/install-and-upgrade.md) for prerequisites, verification steps and recovery limits.

## Development

Canonical commands, prerequisites and CI checks are in [docs/development.md](docs/development.md).

## Licence

Copyright the AEGIS contributors.

AEGIS is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License, version 3 only (SPDX: `AGPL-3.0-only`), as published by the Free Software Foundation. See [LICENSE](LICENSE). Source files carry `SPDX-License-Identifier: AGPL-3.0-only` headers.

AEGIS is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU Affero General Public License for more details.

Third-party dependencies keep their own licences. See the [third-party software inventory](https://github.com/Patgart/AEGIS/blob/143a6eaf5e5ddfa87761a907da842942a6a67370cd9a16e42e7ccfab9807ab00/docs/THIRD_PARTY.md) for versions, licences, upstream components and outstanding checks. Datasets, feeds and compliance material need separate redistribution review before they are added.
