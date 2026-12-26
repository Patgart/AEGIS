# SPDX-License-Identifier: AGPL-3.0-only
"""Re-export of :mod:`identity.attestation` (DEC-085: the attestation is part of the product).

Kept so that the test fixtures and evidence scripts written against ``apidev.attestation``
(DEV-096 to DEV-102) keep importing the same code.
"""

from identity.attestation import ATTESTED, UNATTESTED, AttestationError, derive

__all__ = ["ATTESTED", "UNATTESTED", "AttestationError", "derive"]
