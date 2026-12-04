import json
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import pytest

from juhacchu.auth.principal import Role
from juhacchu.tenants.settings import DEFAULT_CSV_COLUMNS

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]
AuthHeaders = Callable[[Role], dict[str, str]]


def _valid_body(**override: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "review_criteria": {
            "extraction_confidence_min": 0.9,
            "quantity_ratio_max": 3.0,
            "match_similarity_min": 0.6,
            "match_margin_min": 0.04,
        },
        "csv_columns": ["受注番号", "品番", "数量"],
        "csv_encoding": "utf-8-sig",
        "manage_inventory": False,
        "inventory_column_map": {
            "code": "A",
            "quantity": "C",
            "sheet": None,
            "header_row": None,
        },
    }
    body.update(override)
    return body


def test_default_csv_columns_are_the_fourteen_of_the_spec() -> None:
    assert DEFAULT_CSV_COLUMNS == [
        "受注番号",
        "取引先コード",
        "取引先名",
        "注文番号",
        "受注日",
        "希望納期",
        "回答納期",
        "行番号",
        "品番",
        "品名",
        "数量",
        "単位",
        "単価",
        "金額",
    ]


def test_viewer_can_read_settings(api_client: httpx.Client, auth_headers: AuthHeaders) -> None:
    r = api_client.get("/settings", headers=auth_headers("viewer"))
    assert r.status_code == 200
    body = r.json()
    assert body["csv_columns"] == DEFAULT_CSV_COLUMNS
    assert body["csv_encoding"] == "shift_jis"
    assert body["review_criteria"]["extraction_confidence_min"] == 0.85
    assert body["review_criteria"]["match_margin_min"] == 0.05


def test_approver_cannot_put_settings(api_client: httpx.Client, auth_headers: AuthHeaders) -> None:
    r = api_client.put("/settings", json=_valid_body(), headers=auth_headers("approver"))
    assert r.status_code == 403


def test_admin_put_settings_roundtrip(api_client: httpx.Client, auth_headers: AuthHeaders) -> None:
    headers = auth_headers("admin")
    r = api_client.put("/settings", json=_valid_body(), headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == _valid_body()
    assert api_client.get("/settings", headers=headers).json() == _valid_body()


@pytest.mark.parametrize(
    "columns", [[], ["受注番号", "存在しない列"], ["受注番号", "品番", "受注番号"]]
)
def test_put_settings_rejects_unknown_or_duplicate_columns(
    api_client: httpx.Client, auth_headers: AuthHeaders, columns: list[str]
) -> None:
    r = api_client.put(
        "/settings", json=_valid_body(csv_columns=columns), headers=auth_headers("admin")
    )
    assert r.status_code == 422


@pytest.mark.parametrize(
    "criteria",
    [
        {"extraction_confidence_min": 1.1},
        {"extraction_confidence_min": -0.1},
        {"match_similarity_min": 1.5},
        {"match_similarity_min": -0.5},
        {"match_margin_min": 1.5},
        {"match_margin_min": -0.01},
        {"quantity_ratio_max": 0.9},
    ],
)
def test_put_settings_rejects_out_of_range_criteria(
    api_client: httpx.Client, auth_headers: AuthHeaders, criteria: dict[str, float]
) -> None:
    body = _valid_body()
    body["review_criteria"] = {**body["review_criteria"], **criteria}
    r = api_client.put("/settings", json=body, headers=auth_headers("admin"))
    assert r.status_code == 422


def test_settings_isolated_per_tenant(api_client: httpx.Client, auth_headers: AuthHeaders) -> None:
    admin_a, admin_b = auth_headers("admin"), auth_headers("admin")
    assert api_client.put("/settings", json=_valid_body(), headers=admin_a).status_code == 200
    r = api_client.get("/settings", headers=admin_b)
    assert r.json()["csv_columns"] == DEFAULT_CSV_COLUMNS
    assert api_client.get("/settings", headers=admin_a).json()["csv_columns"] == [
        "受注番号",
        "品番",
        "数量",
    ]


def test_put_settings_rejects_non_finite_criteria(
    api_client: httpx.Client, auth_headers: AuthHeaders
) -> None:
    body = _valid_body()
    body["review_criteria"] = {**body["review_criteria"], "quantity_ratio_max": 1e999}
    r = api_client.put(
        "/settings",
        content=json.dumps(body),
        headers={**auth_headers("admin"), "Content-Type": "application/json"},
    )
    assert r.status_code == 422


@pytest.mark.parametrize(
    "column_map",
    [
        {"code": ""},
        {"quantity": "  "},
        {"sheet": ""},
        {"header_row": 0},
        {"header_row": -1},
    ],
)
def test_settings_column_map_validation(
    api_client: httpx.Client, auth_headers: AuthHeaders, column_map: dict[str, Any]
) -> None:
    r = api_client.put(
        "/settings",
        json=_valid_body(inventory_column_map=column_map),
        headers=auth_headers("admin"),
    )
    assert r.status_code == 422


def test_column_map_is_all_optional(api_client: httpx.Client, auth_headers: AuthHeaders) -> None:
    headers = auth_headers("admin")
    r = api_client.put("/settings", json=_valid_body(inventory_column_map={}), headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["inventory_column_map"] == {
        "code": None,
        "quantity": None,
        "sheet": None,
        "header_row": None,
    }
