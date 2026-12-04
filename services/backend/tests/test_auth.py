from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute

from juhacchu.auth import verifier as verifier_module
from juhacchu.auth.principal import Role
from juhacchu.auth.verifier import FirebaseTokenVerifier, InvalidToken
from juhacchu.testing.fakes import FakeTokenVerifier

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]
AuthHeaders = Callable[[Role], dict[str, str]]

RANK: dict[Role, int] = {"viewer": 0, "approver": 1, "admin": 2}

# 設計書9章の「権限」の列
REQUIRED_ROLE: dict[tuple[str, str], Role] = {
    ("POST", "/documents"): "approver",
    ("GET", "/orders"): "viewer",
    ("GET", "/orders/{order_id}"): "viewer",
    ("POST", "/orders/approve-batch"): "approver",
    ("POST", "/orders/{order_id}/approve"): "approver",
    ("POST", "/orders/{order_id}/reject"): "approver",
    ("POST", "/orders/{order_id}/retry"): "approver",
    ("POST", "/exports"): "approver",
    ("GET", "/exports"): "approver",
    ("GET", "/exports/{export_id}.csv"): "approver",
    ("GET", "/products"): "viewer",
    ("PUT", "/products"): "admin",
    ("GET", "/inventory"): "viewer",
    ("PUT", "/inventory"): "admin",
    ("GET", "/customers"): "viewer",
    ("PUT", "/customers"): "admin",
    ("POST", "/inventory/imports"): "admin",
    ("GET", "/inventory/imports"): "admin",
    ("POST", "/inventory/imports/{import_id}/discard"): "admin",
    ("GET", "/inventory/imports/{import_id}"): "admin",
    ("POST", "/inventory/imports/{import_id}/apply"): "admin",
    ("GET", "/settings"): "viewer",
    ("PUT", "/settings"): "admin",
    ("GET", "/users"): "viewer",
    ("POST", "/users/invite"): "admin",
    ("POST", "/users/{uid}/deactivate"): "admin",
}

SAMPLE_ID = "00000000-0000-0000-0000-000000000001"


def _concrete(path: str) -> str:
    for name in ("order_id", "export_id", "import_id", "uid"):
        path = path.replace("{" + name + "}", SAMPLE_ID)
    return path


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _get_orders(client: httpx.Client, token: str) -> int:
    return client.get("/orders", headers=_bearer(token)).status_code


def test_missing_token_is_401(api_client: httpx.Client) -> None:
    r = api_client.get("/orders")
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_non_bearer_scheme_is_401(api_client: httpx.Client) -> None:
    assert api_client.get("/orders", headers={"Authorization": "Basic abc"}).status_code == 401


def test_invalid_token_is_401(api_client: httpx.Client) -> None:
    assert _get_orders(api_client, "not-a-token") == 401


def test_valid_user_reaches_handler(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    t = make_tenant("A")
    uid = make_user(t, "viewer")
    assert _get_orders(api_client, verifier.issue(uid, t, "viewer")) == 200


def test_claims_without_tenant_is_401(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    t = make_tenant("A")
    uid = make_user(t, "approver")
    assert _get_orders(api_client, verifier.issue(uid, None, "approver")) == 401


def test_claims_without_role_is_401(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    t = make_tenant("A")
    uid = make_user(t, "approver")
    assert _get_orders(api_client, verifier.issue(uid, t, None)) == 401


@pytest.mark.parametrize(("tenant", "role"), [("not-a-uuid", "approver"), (None, "owner")])
def test_malformed_claims_are_401(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    tenant: str | None,
    role: str,
) -> None:
    t = make_tenant("A")
    uid = make_user(t, "approver")
    token = verifier.issue(uid, t, role)
    if tenant is not None:
        verifier.tokens[token]["tenantId"] = tenant
    assert _get_orders(api_client, token) == 401


def test_claims_without_user_row_is_unauthorized(
    api_client: httpx.Client, verifier: FakeTokenVerifier, make_tenant: MakeTenant
) -> None:  # Review Focus 3
    t = make_tenant("A")
    token = verifier.issue("u-ghost", t, "approver")
    r = api_client.get("/orders", headers=_bearer(token))
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_inactive_user_is_401(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    t = make_tenant("A")
    uid = make_user(t, "approver", active=False)
    assert _get_orders(api_client, verifier.issue(uid, t, "approver")) == 401


def test_claim_tenant_mismatch_with_user_row_is_401(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    uid = make_user(a, "approver")
    assert _get_orders(api_client, verifier.issue(uid, b, "approver")) == 401


def test_claim_role_mismatch_with_user_row_is_401(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    # クレームが admin でも、users の行が viewer なら通さない（行を正とする）
    t = make_tenant("A")
    uid = make_user(t, "viewer")
    assert _get_orders(api_client, verifier.issue(uid, t, "admin")) == 401


def test_viewer_cannot_call_approver_endpoint(
    auth_headers: AuthHeaders, api_client: httpx.Client
) -> None:
    r = api_client.post(
        "/documents",
        files={"file": ("o.pdf", b"%PDF", "application/pdf")},
        headers=auth_headers("viewer"),
    )
    assert r.status_code == 403


def test_admin_can_call_approver_endpoint(
    auth_headers: AuthHeaders, api_client: httpx.Client
) -> None:
    r = api_client.post("/exports", headers=auth_headers("admin"))
    assert r.status_code == 409  # 権限は通った（出力する注文が無い）


def test_permission_table_covers_every_route(api_app: FastAPI) -> None:
    routes = {
        (method, r.path)
        for r in api_app.routes
        if isinstance(r, APIRoute) and r.path != "/health"
        for method in r.methods or set[str]()
    }
    assert routes == set(REQUIRED_ROLE)


@pytest.mark.parametrize(("method", "path"), sorted(REQUIRED_ROLE))
def test_every_route_requires_token(api_client: httpx.Client, method: str, path: str) -> None:
    assert api_client.request(method, _concrete(path)).status_code == 401


@pytest.mark.parametrize(("method", "path"), sorted(REQUIRED_ROLE))
def test_every_route_enforces_spec_role(
    api_client: httpx.Client, auth_headers: AuthHeaders, method: str, path: str
) -> None:
    required = REQUIRED_ROLE[(method, path)]
    for role in ("viewer", "approver", "admin"):
        status = api_client.request(method, _concrete(path), headers=auth_headers(role)).status_code
        if RANK[role] >= RANK[required]:
            assert status not in (401, 403), (role, status)
        else:
            assert status == 403, (role, status)


def test_health_needs_no_token(api_client: httpx.Client) -> None:
    assert api_client.get("/health").status_code == 200


# ---- FirebaseTokenVerifier（本物の Firebase は呼ばず、firebase_admin の関数を差し替える） ----


def test_firebase_verifier_maps_custom_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_verify(token: str, **_: Any) -> dict[str, Any]:
        return {"uid": "u1", "tenantId": SAMPLE_ID, "role": "viewer", "email": "x@example.com"}

    monkeypatch.setattr(verifier_module.firebase_auth, "verify_id_token", fake_verify)
    assert FirebaseTokenVerifier().verify("t") == {
        "uid": "u1",
        "tenantId": SAMPLE_ID,
        "role": "viewer",
    }


def test_firebase_verifier_missing_claims_are_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_verify(token: str, **_: Any) -> dict[str, Any]:
        return {"uid": "u1", "role": 3}

    monkeypatch.setattr(verifier_module.firebase_auth, "verify_id_token", fake_verify)
    assert FirebaseTokenVerifier().verify("t") == {"uid": "u1", "tenantId": None, "role": None}


@pytest.mark.parametrize(
    "error",
    [
        verifier_module.firebase_auth.InvalidIdTokenError("bad"),
        verifier_module.firebase_auth.ExpiredIdTokenError("expired", cause=None),
        ValueError("empty"),
    ],
)
def test_firebase_verifier_raises_invalid_token(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def fake_verify(token: str, **_: Any) -> dict[str, Any]:
        raise error

    monkeypatch.setattr(verifier_module.firebase_auth, "verify_id_token", fake_verify)
    with pytest.raises(InvalidToken):
        FirebaseTokenVerifier().verify("t")
