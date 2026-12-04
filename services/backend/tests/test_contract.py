import json
import sys
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import FastAPI

from juhacchu.auth.principal import Role

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from export_contract import write_contract  # noqa: E402

ENDPOINTS = [
    "/documents",
    "/orders",
    "/orders/{order_id}",
    "/orders/{order_id}/approve",
    "/orders/approve-batch",
    "/orders/{order_id}/reject",
    "/orders/{order_id}/retry",
    "/exports",
    "/exports/{export_id}.csv",
    "/products",
    "/inventory",
    "/customers",
    "/inventory/imports",
    "/inventory/imports/{import_id}",
    "/inventory/imports/{import_id}/apply",
    "/inventory/imports/{import_id}/discard",
    "/settings",
    "/users/invite",
    "/users/{uid}/deactivate",
]


def test_openapi_lists_every_spec_endpoint(api_app: FastAPI) -> None:
    paths = api_app.openapi()["paths"]
    for p in ENDPOINTS:
        assert p in paths, p


def test_unimplemented_endpoints_return_501(
    api_client: httpx.Client, auth_headers: Callable[[Role], dict[str, str]]
) -> None:
    r = api_client.post(
        f"/inventory/imports/{uuid4()}/apply",
        json={"rows": [], "as_of": "2026-12-01", "reflected_export_ids": []},
        headers=auth_headers("admin"),
    )
    assert r.status_code == 501


def test_order_summary_has_batch_approvable(api_app: FastAPI) -> None:
    schema = api_app.openapi()["components"]["schemas"]["OrderSummaryOut"]
    assert "id" in schema["properties"] and "batch_approvable" in schema["properties"]


def test_firestore_schema_has_all_docs(tmp_path: Path) -> None:
    write_contract(tmp_path)
    defs = json.loads((tmp_path / "firestore.schema.json").read_text())["$defs"]
    assert set(defs) == {"OrderSummaryDoc", "ActivityDoc", "MemberDoc", "StatsDoc"}
    assert "batchApprovable" in defs["OrderSummaryDoc"]["properties"]


def test_firestore_docs_forbid_extra_fields_and_have_no_property_titles(tmp_path: Path) -> None:
    write_contract(tmp_path)
    defs = json.loads((tmp_path / "firestore.schema.json").read_text())["$defs"]
    for name, d in defs.items():
        assert d["additionalProperties"] is False, name
        assert all("title" not in p for p in d["properties"].values()), name


def test_exported_contract_is_up_to_date(tmp_path: Path) -> None:
    write_contract(tmp_path)
    for name in ("openapi.json", "firestore.schema.json"):
        committed = (ROOT.parents[1] / "contract" / name).read_text()
        assert (tmp_path / name).read_text() == committed, f"{name} is stale: run `make contract`"


def test_batch_skipped_reason_is_an_enum(api_app: FastAPI) -> None:
    schema = api_app.openapi()["components"]["schemas"]["BatchSkipped"]
    assert set(schema["properties"]["reason"]["enum"]) == {
        "not_found",
        "version_conflict",
        "not_batch_approvable",
        "error",
    }
