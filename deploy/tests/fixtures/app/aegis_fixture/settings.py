# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE settings: the product settings plus the apps of one synthetic release."""

import os
from pathlib import Path

from aegis.settings import *  # noqa: F403
from aegis.settings import INSTALLED_APPS as _PRODUCT_APPS

RELEASE = os.environ["AEGIS_FIXTURE_RELEASE"]
_R2 = ["fx_core", "fx_upgrade"]
_APPS = {
    "f1": ["fx_core"],
    "f2": _R2,
    "ffail": [*_R2, "fx_fail"],
    "fpartial": [*_R2, "fx_partial"],
    "fpartialfix": [*_R2, "fx_partial"],
    # fpartialfix's apps and migrations, shipped with a bundle that pins another database image.
    "fdbpin": [*_R2, "fx_partial"],
    "fpartialbad": [*_R2, "fx_partial"],
    "fnonatomic": [*_R2, "fx_nonatomic"],
    "fslow": [*_R2, "fx_slow"],
    # PO-006 edge integration: f2's apps and migrations, each shipped with its own bundle
    # (fedge: the product bundle; fbadcaddy / fbadedge / fnoappedge: deliberately broken proxy
    # configuration).
    "fedge": _R2,
    "fbadcaddy": _R2,
    "fbadedge": _R2,
    "fnoappedge": _R2,
}
INSTALLED_APPS = [*_PRODUCT_APPS, *(f"aegis_fixture.{a}" for a in _APPS[RELEASE])]
# A corrected release ships corrected migration files under the same names.
_CORRECTED = {
    "fpartialfix": "aegis_fixture.fx_partial.migrations_fixed",
    "fdbpin": "aegis_fixture.fx_partial.migrations_fixed",
    # Corrected 0002, but the already-applied 0001 was edited: resume must be refused.
    "fpartialbad": "aegis_fixture.fx_partial.migrations_bad",
}
MIGRATION_MODULES = {"fx_partial": _CORRECTED[RELEASE]} if RELEASE in _CORRECTED else {}
AEGIS_RELEASE_MANIFEST = Path(__file__).resolve().parent / "manifests" / f"{RELEASE}.json"
ROOT_URLCONF = "aegis_fixture.urls"
