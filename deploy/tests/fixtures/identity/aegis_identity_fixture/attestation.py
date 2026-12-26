# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE ONLY (COORD-20261225-PO-006, DEC-074 D-5): the client-address attestation derived
from the installer's rendering. The rule moved unchanged to ``apidev.attestation`` (DEC-083), which
the candidate profile uses too; the fixture image carries ``apidev``, so this module re-exports it.
"""

from apidev.attestation import ATTESTED, UNATTESTED, AttestationError, derive

__all__ = ["ATTESTED", "UNATTESTED", "AttestationError", "derive"]
