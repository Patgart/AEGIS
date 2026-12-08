from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter

from app.api.errors import ErrorResponse
from app.api.v1.memberships import MemberOut, MemberPage
from app.api.v1.session import SessionOut
from app.domains.schemas import Challenge, Domain, DomainPage, VerificationResult
from app.openapi_export import render, render_phase1

BACKEND = Path(__file__).resolve().parents[2]
CONTRACT = BACKEND / "openapi.json"
PHASE1 = BACKEND.parent / "contracts" / "phase1"

# Success body model per operation id; every non-2xx body is the error envelope.
SUCCESS_MODELS: dict[str, type[BaseModel] | None] = {
    "sign_in_api_v1_session_post": SessionOut,
    "current_api_v1_session_get": SessionOut,
    "sign_out_api_v1_session_delete": None,
    "list_memberships_api_v1_tenants__tenant_id__memberships_get": MemberPage,
    "update_membership_api_v1_tenants__tenant_id__memberships__account_id__patch": MemberOut,
    "delete_membership_api_v1_tenants__tenant_id__memberships__account_id__delete": None,
    "listDomains": DomainPage,
    "createDomain": Domain,
    "getDomain": Domain,
    "issueDomainChallenge": Challenge,
    "verifyDomain": VerificationResult,
}


def test_committed_openapi_matches_code() -> None:
    assert CONTRACT.read_text(encoding="utf-8") == render(), (
        "openapi.json is out of date: run `uv run python -m app.openapi_export > openapi.json`"
    )


def test_phase1_contract_matches_code() -> None:
    assert (PHASE1 / "openapi.json").read_text(encoding="utf-8") == render_phase1(), (
        "contracts/phase1/openapi.json is out of date: run "
        "`uv run python -m app.openapi_export --phase1 > ../contracts/phase1/openapi.json`"
    )


def test_phase1_contract_extends_the_implemented_api_unchanged() -> None:
    implemented = json.loads(render())
    phase1 = json.loads(render_phase1())
    for path, operations in implemented["paths"].items():
        assert phase1["paths"][path] == operations


def _operations() -> dict[str, dict[str, Any]]:
    doc = json.loads((PHASE1 / "openapi.json").read_text(encoding="utf-8"))
    return {
        op["operationId"]: {"method": method.upper(), "path": path, "responses": op["responses"]}
        for path, methods in doc["paths"].items()
        for method, op in methods.items()
    }


def _fixture_operations() -> list[tuple[str, dict[str, Any]]]:
    out = []
    for file in sorted((PHASE1 / "fixtures").glob("*.json")):
        data = json.loads(file.read_text(encoding="utf-8"))
        assert data["synthetic"] is True
        out += [(f"{file.stem}:{op['operation']}", op) for op in data["operations"]]
    return out


@pytest.mark.parametrize(("label", "fixture"), _fixture_operations(), ids=lambda v: str(v)[:60])
def test_fixtures_conform_to_the_contract(label: str, fixture: dict[str, Any]) -> None:
    operations = _operations()
    contract = operations[fixture["operation"]]
    assert (fixture["method"], fixture["path"]) == (contract["method"], contract["path"])
    names = [s["name"] for s in fixture["scenarios"]]
    assert len(names) == len(set(names)), "scenario names must be unique"
    for scenario in fixture["scenarios"]:
        status = scenario["response"]["status"]
        body = scenario["response"].get("body")
        assert str(status) in contract["responses"], f"{scenario['name']}: {status} undocumented"
        model = SUCCESS_MODELS[fixture["operation"]] if status < 400 else ErrorResponse
        if model is None:
            assert body is None
        else:
            TypeAdapter(model).validate_python(body, strict=False)


def test_every_contract_operation_has_fixtures() -> None:
    covered = {op["operation"] for _, op in _fixture_operations()}
    expected = {op for op in _operations() if not op.endswith("_health_live_get")}
    expected -= {"ready_health_ready_get"}
    assert covered == expected
