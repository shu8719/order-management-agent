from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from juhacchu.auth.principal import Role
from juhacchu.contract.api_schemas import InventoryEdit
from juhacchu.masters.service import put_inventory
from juhacchu.testing.fakes import FakeTokenVerifier

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]


def _h(
    verifier: FakeTokenVerifier, make_user: MakeUser, tenant: UUID, role: Role
) -> dict[str, str]:
    uid = make_user(tenant, role)
    return {"Authorization": f"Bearer {verifier.issue(uid, tenant, role)}"}


def _product(code: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "code": code,
        "name": f"品名{code}",
        "unit": "個",
        "unit_price": 100,
        "kind": "stock",
        "lead_time_days": None,
    }
    return base | kw


def _customer(code: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "code": code,
        "name": f"取引先{code}",
        "fax": None,
        "email": None,
    }
    return base | kw


def test_put_products_upserts_by_code_and_keeps_missing(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    r = api_client.put("/products", json=[_product("P-1"), _product("P-2")], headers=h)
    assert r.status_code == 200, r.text
    first = {p["code"]: p for p in r.json()}
    assert set(first) == {"P-1", "P-2"}
    r = api_client.put(
        "/products", json=[_product("P-1", unit_price=250, kind="make_to_order")], headers=h
    )
    assert r.status_code == 200, r.text
    body = {p["code"]: p for p in r.json()}
    assert set(body) == {"P-1", "P-2"}  # 送られなかった P-2 は残る
    assert body["P-1"]["unit_price"] == 250
    assert body["P-1"]["kind"] == "make_to_order"
    assert body["P-1"]["id"] == first["P-1"]["id"]  # code で更新（id は変わらない）
    assert api_client.get("/products", headers=h).json() == r.json()

    r = api_client.put("/customers", json=[_customer("C-1", fax="03-0000-0000")], headers=h)
    assert r.status_code == 200, r.text
    r = api_client.put("/customers", json=[_customer("C-1", name="改名", fax=None)], headers=h)
    assert [(c["code"], c["name"], c["fax"]) for c in r.json()] == [("C-1", "改名", None)]


def test_put_products_rejects_duplicates_and_bad_kind(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    body = [
        _product("P-1"),
        _product("P-1"),
        _product(" ", name=""),
        _product("P-3", unit_price=-1),
        _product("P-4", lead_time_days=-2),
    ]
    r = api_client.put("/products", json=body, headers=h)
    assert r.status_code == 422
    locs = {(tuple(e["loc"]), e["msg"]) for e in r.json()["detail"]}
    assert (("body", 1, "code"), "code が 1 件目と重なっています") in locs
    assert (("body", 2, "code"), "code が空です") in locs
    assert (("body", 2, "name"), "name が空です") in locs
    assert any(loc == ("body", 3, "unit_price") for loc, _ in locs)
    assert any(loc == ("body", 4, "lead_time_days") for loc, _ in locs)

    r = api_client.put("/products", json=[_product("P-9", kind="bogus")], headers=h)
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", 0, "kind"]
    r = api_client.put("/customers", json=[_customer("C"), _customer("C")], headers=h)
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", 1, "code"]
    # 何も書かれていない
    assert api_client.get("/products", headers=h).json() == []


def test_renaming_a_product_clears_its_embedding(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    api_client.put("/products", json=[_product("P-1"), _product("P-2")], headers=h)
    vec = "[" + ",".join(["0.1"] * 768) + "]"
    with operator_engine.begin() as c:
        c.execute(
            text(
                "UPDATE products SET embedding = CAST(:v AS vector), embedded_text = 'x'"
                " WHERE tenant_id = :t"
            ),
            {"v": vec, "t": t},
        )
    api_client.put(
        "/products", json=[_product("P-1", name="新しい名前"), _product("P-2")], headers=h
    )
    with operator_engine.connect() as c:
        rows = {
            r[0]: (r[1], r[2])
            for r in c.execute(
                text(
                    "SELECT code, embedding IS NULL, embedded_text IS NULL FROM products"
                    " WHERE tenant_id = :t"
                ),
                {"t": t},
            )
        }
    assert rows["P-1"] == (True, True)
    assert rows["P-2"] == (False, False)  # 変えていない行は残る


def _seed_inventory(engine: Engine, tenant: UUID) -> dict[str, UUID]:
    ids: dict[str, UUID] = {}
    with engine.begin() as c:
        for code in ("P-1", "P-2", "P-3"):
            ids[code] = c.execute(
                text(
                    "INSERT INTO products (tenant_id, code, name, unit, unit_price, kind)"
                    " VALUES (:t, :c, :c, '個', 100, 'stock') RETURNING id"
                ),
                {"t": tenant, "c": code},
            ).scalar_one()
        for code in ("P-1", "P-2"):  # P-3 は在庫の行なし
            c.execute(
                text(
                    "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
                    " VALUES (:t, :p, 50, '2026-11-30T00:00:00+09:00')"
                ),
                {"t": tenant, "p": ids[code]},
            )
        # 今日 (2026-12-01 JST) 以降だけ。日付順
        for day, qty in (("2026-12-05", 7), ("2026-11-30", 99), ("2026-12-01", 3)):
            c.execute(
                text(
                    "INSERT INTO inbound_schedules (tenant_id, product_id, date, quantity)"
                    " VALUES (:t, :p, :d, :q)"
                ),
                {"t": tenant, "p": ids["P-1"], "d": day, "q": qty},
            )
    return ids


def test_inventory_lists_provisional_and_future_incoming(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    make_order: Callable[[UUID], UUID],
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    ids = _seed_inventory(operator_engine, t)
    order = make_order(t)
    with operator_engine.begin() as c:
        line = c.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name)"
                " VALUES (:t, :o, 1, 'x') RETURNING id"
            ),
            {"t": t, "o": order},
        ).scalar_one()
        for qty, cleared in ((10, False), (5, False), (30, True)):
            c.execute(
                text(
                    "INSERT INTO allocations (tenant_id, order_id, order_line_id, product_id,"
                    " quantity, cleared_at) VALUES (:t, :o, :l, :p, :q,"
                    " CASE WHEN :c THEN now() END)"
                ),
                {"t": t, "o": order, "l": line, "p": ids["P-1"], "q": qty, "c": cleared},
            )
    h = _h(verifier, make_user, t, "viewer")
    r = api_client.get("/inventory", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["product_id"] for i in body] == [str(ids["P-1"]), str(ids["P-2"])]
    assert body[0]["on_hand"] == 50
    assert body[0]["provisional"] == 15  # 有効な仮引当だけ
    assert body[0]["incoming"] == [
        {"date": "2026-12-01", "quantity": 3},
        {"date": "2026-12-05", "quantity": 7},
    ]
    assert body[0]["as_of"].startswith("2026-11-29T15:00:00")  # 日時（UTC）
    assert body[1]["provisional"] == 0
    assert body[1]["incoming"] == []


def test_put_inventory_upserts_and_rejects_negative(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    ids = _seed_inventory(operator_engine, t)
    h = _h(verifier, make_user, t, "admin")
    r = api_client.put(
        "/inventory",
        json=[{"product_id": str(ids["P-1"]), "on_hand": -1, "as_of": None}],
        headers=h,
    )
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", 0, "on_hand"]
    unknown = "11111111-1111-1111-1111-111111111111"
    dup = {"product_id": str(ids["P-1"]), "on_hand": 1, "as_of": None}
    r = api_client.put(
        "/inventory",
        json=[{"product_id": unknown, "on_hand": 1, "as_of": None}, dup, dup],
        headers=h,
    )
    assert r.status_code == 422
    assert {tuple(e["loc"]) for e in r.json()["detail"]} == {
        ("body", 0, "product_id"),
        ("body", 2, "product_id"),
    }

    r = api_client.put(
        "/inventory",
        json=[
            {"product_id": str(ids["P-3"]), "on_hand": 12, "as_of": None},
            {"product_id": str(ids["P-1"]), "on_hand": 0, "as_of": "2026-12-02T10:00:00+09:00"},
        ],
        headers=h,
    )
    assert r.status_code == 200, r.text
    by = {i["product_id"]: i for i in r.json()}
    assert set(by) == {str(ids[c]) for c in ("P-1", "P-2", "P-3")}
    assert by[str(ids["P-3"])]["on_hand"] == 12
    assert by[str(ids["P-3"])]["as_of"].startswith("2026-12-01T00:00:00")  # as_of 無し = 今
    assert by[str(ids["P-1"])]["on_hand"] == 0
    assert by[str(ids["P-1"])]["as_of"].startswith("2026-12-02T01:00:00")
    assert r.json() == api_client.get("/inventory", headers=h).json()


def test_viewer_cannot_put_masters(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "viewer")
    for path in ("/products", "/customers", "/inventory"):
        assert api_client.put(path, json=[], headers=h).status_code == 403
    h = _h(verifier, make_user, t, "approver")
    assert api_client.put("/products", json=[], headers=h).status_code == 403


def test_masters_isolated_per_tenant(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    ha = _h(verifier, make_user, a, "admin")
    hb = _h(verifier, make_user, b, "admin")
    api_client.put("/products", json=[_product("SAME", name="A社")], headers=ha)
    api_client.put("/customers", json=[_customer("SAME", name="A社")], headers=ha)
    # 同じ code でも別の会社の行は触らない
    r = api_client.put("/products", json=[_product("SAME", name="B社")], headers=hb)
    assert [p["name"] for p in r.json()] == ["B社"]
    assert [p["name"] for p in api_client.get("/products", headers=ha).json()] == ["A社"]
    assert api_client.get("/customers", headers=hb).json() == []
    ids_b = _seed_inventory(operator_engine, b)
    r = api_client.put(
        "/inventory",
        json=[{"product_id": str(ids_b["P-1"]), "on_hand": 1, "as_of": None}],
        headers=ha,
    )
    assert r.status_code == 422  # 他社の品番は「無い」扱い
    assert api_client.get("/inventory", headers=ha).json() == []


def test_put_without_id_is_accepted_and_trims_text(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    h = _h(verifier, make_user, make_tenant("A"), "admin")
    row = {
        "code": " P-1 ",
        "name": "  品名 ",
        "unit": " 個 ",
        "unit_price": None,
        "kind": "stock",
        "lead_time_days": None,
    }
    r = api_client.put("/products", json=[row], headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()[0]["code"], r.json()[0]["name"], r.json()[0]["unit"]) == ("P-1", "品名", "個")
    r = api_client.put(
        "/customers", json=[{"code": "C", "name": " 社 ", "fax": None, "email": None}], headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json()[0]["name"] == "社"


class _RecordingSession:
    """put_inventory が DB に送る文を記録する（品番の確かめは全件が見える扱い）。"""

    def __init__(self, known: list[UUID]) -> None:
        self.known = known
        self.upserted: list[UUID] = []

    def execute(self, stmt: Any, params: dict[str, Any]) -> Any:
        if "product_id" in params:
            self.upserted.append(params["product_id"])
            return None
        return _Scalars(self.known)


class _Scalars:
    def __init__(self, values: list[UUID]) -> None:
        self.values = values

    def scalars(self) -> list[UUID]:
        return self.values


def test_put_inventory_updates_rows_in_product_id_order() -> None:
    """在庫の行は品番IDの順に書く（在庫係の FOR UPDATE と同じ順。デッドロックしない）。"""
    ids = [uuid4() for _ in range(5)]
    session = _RecordingSession(ids)
    rows = [InventoryEdit(product_id=p, on_hand=1) for p in reversed(sorted(ids))]

    put_inventory(cast(Session, session), uuid4(), rows, datetime(2026, 12, 4, tzinfo=UTC))

    assert session.upserted == sorted(ids)
