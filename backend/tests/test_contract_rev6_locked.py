# SPDX-License-Identifier: AGPL-3.0-only
"""Revision 6, locked (WP-004, DEC-095, COORD-20261226-PO-036).

``contracts/openapi/aegis-api-v1.yaml`` is revision 6. It equals the reviewed draft (SHA-256
06dbd41e…5c09) except for its leading comment lines and ``info.version`` (1.0.0-proposal.6).
Revision 5 is kept as ``contracts/openapi/compat/aegis-api-v1.rev5.yaml`` for the compatibility
check (``check-rev6.py``). The product URL configuration serves exactly the locked operations
except the jobs operations, which stay in the contract but unserved.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from django.urls import get_resolver

from tests import contract_rules as rules

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
LOCKED = BACKEND / "contracts/openapi/aegis-api-v1.yaml"
REV5 = BACKEND / "contracts/openapi/compat/aegis-api-v1.rev5.yaml"
REV5_SHA256 = "9040bd78f1bb5cbf3973b0596ff7060bc4ae1f4935ff4d5282aae861768775ba"
LOCKED_SHA256 = "1c922a4fce75ab4bab9632285309255d60fba651dfea9ea75e72eb7bdd290c31"
DRAFT = REPO / "docs/architecture/wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml"
DRAFT_SHA256 = "06dbd41ed444aa7c886b52ef669a79f1c29efc576342c7859796435c85eb5c09"
UNAVAILABLE = {"listJobs", "getJob", "cancelJob"}
METHODS = ("get", "post", "put", "patch", "delete")


def _body(data: bytes) -> str:
    """The document without its leading comment lines (the header)."""
    lines = data.decode("utf-8").split("\n")
    while lines and lines[0].startswith("#"):
        lines.pop(0)
    return "\n".join(lines)


def test_locked_contract_is_the_reviewed_draft_with_only_header_and_version_changed() -> None:
    draft = DRAFT.read_bytes()
    assert hashlib.sha256(draft).hexdigest() == DRAFT_SHA256
    locked = _body(LOCKED.read_bytes())
    expected = _body(draft).replace(
        "version: 1.0.0-proposal.6-draft", "version: 1.0.0-proposal.6", 1
    )
    assert locked == expected
    assert rules.load_contract(LOCKED)["info"]["version"] == "1.0.0-proposal.6"


def test_locked_contract_digest_is_recorded() -> None:
    assert hashlib.sha256(LOCKED.read_bytes()).hexdigest() == LOCKED_SHA256
    recorded = (LOCKED.parent / (LOCKED.name + ".sha256")).read_text().split()
    assert recorded == [LOCKED_SHA256, "contracts/openapi/aegis-api-v1.yaml"]


def test_revision_5_is_kept_for_the_compatibility_check() -> None:
    assert hashlib.sha256(REV5.read_bytes()).hexdigest() == REV5_SHA256
    assert rules.load_contract(REV5)["info"]["version"] == "1.0.0-proposal.5"
    recorded = (REV5.parent / (REV5.name + ".sha256")).read_text().split()
    assert recorded == [REV5_SHA256, "contracts/openapi/compat/aegis-api-v1.rev5.yaml"]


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


def test_product_serves_exactly_the_locked_operations_except_jobs() -> None:
    locked = rules.load_contract(LOCKED)
    expected: dict[str, set[str]] = {}
    for path, method, op in rules.operations(locked):
        if op["operationId"] in UNAVAILABLE:
            continue
        expected.setdefault(path, set()).add(method)
    assert _served() == expected
    assert sum(len(v) for v in expected.values()) == 11  # getApiMeta and ten identity operations
