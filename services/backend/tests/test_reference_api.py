from collections.abc import Callable
from uuid import UUID

import httpx
from sqlalchemy import Engine, text

from juhacchu.auth.principal import Role
from juhacchu.testing.fakes import FakeTokenVerifier

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]


def _headers(verifier: FakeTokenVerifier, uid: str, tenant: UUID, role: Role) -> dict[str, str]:
    return {"Authorization": f"Bearer {verifier.issue(uid, tenant, role)}"}


def _user(
    engine: Engine, tenant: UUID, uid: str, email: str, role: Role, *, active: bool = True
) -> None:
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, role, display_name, active)"
                " VALUES (:id, :t, :e, :r, :n, :a)"
            ),
            {"id": uid, "t": tenant, "e": email, "r": role, "n": uid, "a": active},
        )


def test_viewer_lists_users_sorted(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    _user(operator_engine, t, "u-v", "b-viewer@example.com", "viewer")
    _user(operator_engine, t, "u-v2", "a-viewer@example.com", "viewer")
    _user(operator_engine, t, "u-ap", "z-approver@example.com", "approver")
    _user(operator_engine, t, "u-ad", "y-admin@example.com", "admin", active=False)
    r = api_client.get("/users", headers=_headers(verifier, "u-v", t, "viewer"))
    assert r.status_code == 200
    body = r.json()
    assert [u["email"] for u in body] == [
        "y-admin@example.com",
        "z-approver@example.com",
        "a-viewer@example.com",
        "b-viewer@example.com",
    ]
    assert body[0] == {
        "uid": "u-ad",
        "email": "y-admin@example.com",
        "role": "admin",
        "display_name": "u-ad",
        "active": False,
    }


def test_users_of_other_tenant_not_listed(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    operator_engine: Engine,
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    _user(operator_engine, a, "u-a", "a@example.com", "viewer")
    _user(operator_engine, b, "u-b", "b@example.com", "admin")
    r = api_client.get("/users", headers=_headers(verifier, "u-a", a, "viewer"))
    assert [u["uid"] for u in r.json()] == ["u-a"]


def test_viewer_lists_customers_and_products(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    uid = make_user(a, "viewer")
    with operator_engine.begin() as c:
        for tenant, code, name in (
            (a, "C20", "二番商事"),
            (a, "C10", "一番商事"),
            (b, "C05", "他社"),
        ):
            c.execute(
                text(
                    "INSERT INTO customers (tenant_id, code, name, fax, email)"
                    " VALUES (:t, :c, :n, '03-0000-0000', NULL)"
                ),
                {"t": tenant, "c": code, "n": name},
            )
        for tenant, code in ((a, "P-2"), (a, "P-1"), (b, "P-0")):
            c.execute(
                text(
                    "INSERT INTO products (tenant_id, code, name, unit, unit_price, kind,"
                    " lead_time_days) VALUES (:t, :c, :c, '個', 100, 'stock', NULL)"
                ),
                {"t": tenant, "c": code},
            )
    h = _headers(verifier, uid, a, "viewer")
    customers = api_client.get("/customers", headers=h)
    assert customers.status_code == 200
    assert [c["code"] for c in customers.json()] == ["C10", "C20"]
    assert customers.json()[0]["name"] == "一番商事"
    assert customers.json()[0]["fax"] == "03-0000-0000"
    assert customers.json()[0]["email"] is None
    products = api_client.get("/products", headers=h)
    assert products.status_code == 200
    assert [p["code"] for p in products.json()] == ["P-1", "P-2"]
    assert products.json()[0]["unit_price"] == 100
    assert products.json()[0]["kind"] == "stock"


def test_put_products_still_501(
    api_client: httpx.Client, auth_headers: Callable[[Role], dict[str, str]]
) -> None:
    r = api_client.put("/products", json=[], headers=auth_headers("admin"))
    assert r.status_code == 501
