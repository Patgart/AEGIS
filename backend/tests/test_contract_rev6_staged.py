# SPDX-License-Identifier: AGPL-3.0-only
"""Revision 6 staged for the product (DEC-085, COORD-20261226-PO-004).

The staged copy is byte-identical to the reviewed draft (SHA-256 06dbd41e…5c09); revision 5
(``contracts/openapi/aegis-api-v1.yaml``) stays the locked, authoritative contract until the PO
locks revision 6 after reviewing actual product parity (DEC-079). The product URL configuration
serves exactly the staged operations except the jobs operations, which stay unavailable.
Compatibility (revision 5 unchanged, additive only) is ``check-rev6.py`` on this copy.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from django.urls import get_resolver

from tests import contract_rules as rules

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
STAGED = BACKEND / "contracts/openapi/staged/aegis-api-v1.rev6.yaml"
DRAFT = REPO / "docs/architecture/wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml"
DRAFT_SHA256 = "06dbd41ed444aa7c886b52ef669a79f1c29efc576342c7859796435c85eb5c09"
UNAVAILABLE = {"listJobs", "getJob", "cancelJob"}
METHODS = ("get", "post", "put", "patch", "delete")


def test_staged_copy_is_the_reviewed_draft() -> None:
    data = STAGED.read_bytes()
    assert hashlib.sha256(data).hexdigest() == DRAFT_SHA256
    assert data == DRAFT.read_bytes()
    recorded = (STAGED.parent / (STAGED.name + ".sha256")).read_text().split()
    assert recorded == [DRAFT_SHA256, "contracts/openapi/staged/aegis-api-v1.rev6.yaml"]
    assert rules.load_contract(STAGED)["info"]["version"] == "1.0.0-proposal.6-draft"


def _served() -> dict[str, set[str]]:
    """Product routes under /api/v1 and the methods their views implement."""
    out: dict[str, set[str]] = {}
    for pattern in get_resolver("aegis.urls").url_patterns:
        route = str(pattern.pattern)
        if not route.startswith("api/v1/"):
            continue
        view = pattern.callback.view_class  # type: ignore[union-attr]
        out["/" + route] = {m for m in METHODS if hasattr(view, m)}
    return out


def test_product_serves_exactly_the_staged_operations_except_jobs() -> None:
    staged = rules.load_contract(STAGED)
    expected: dict[str, set[str]] = {}
    for path, method, op in rules.operations(staged):
        if op["operationId"] in UNAVAILABLE:
            continue
        expected.setdefault(path, set()).add(method)
    assert _served() == expected
    assert sum(len(v) for v in expected.values()) == 11  # getApiMeta and ten identity operations
