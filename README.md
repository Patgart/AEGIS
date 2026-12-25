# AEGIS

AEGIS is an open-source, self-hosted email and DNS security posture management platform. Its guiding principle is enterprise-grade security with homelab-grade deployment simplicity. The product vision is in [project/VISION.md](project/VISION.md).

## Status

Development only. This tree includes Compose deployment and controlled migrations plus the application shell and public metadata API. No production release is approved. See the [integration ledger](project/INTEGRATED.md), [deployment guide](docs/installation/deployment.md) and [update and recovery procedure](docs/administration/updates-and-recovery.md).

## Development

Canonical commands, prerequisites and CI checks are in [docs/development.md](docs/development.md).

## Licence

Copyright the AEGIS contributors.

AEGIS is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License, version 3 only (SPDX: `AGPL-3.0-only`), as published by the Free Software Foundation. See [LICENSE](LICENSE). Source files carry `SPDX-License-Identifier: AGPL-3.0-only` headers.

AEGIS is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU Affero General Public License for more details.

Third-party dependencies keep their own licences; the backend runtime lockfile SBOM produced by CI lists them. Datasets, feeds and compliance material need separate redistribution review before they are added.
