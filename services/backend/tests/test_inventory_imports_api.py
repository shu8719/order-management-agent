from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
from fastapi import FastAPI
from sqlalchemy import Engine, text

from juhacchu.auth.principal import Role
from juhacchu.testing.fakes import FakeTokenVerifier, InMemoryBlobStore

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]

CSV_HEADERS = "品番,在庫数\n"


def _h(
    verifier: FakeTokenVerifier, make_user: MakeUser, tenant: UUID, role: Role
) -> dict[str, str]:
    uid = make_user(tenant, role)
    return {"Authorization": f"Bearer {verifier.issue(uid, tenant, role)}"}


def _seed(engine: Engine, tenant: UUID) -> dict[str, UUID]:
    """P-1 在庫50、P-2 在庫50、P-3 在庫の行なし、M-1 は受注生産品。P-1 に仮引当2。"""
    ids: dict[str, UUID] = {}
    with engine.begin() as c:
        for code, kind in (
            ("P-1", "stock"),
            ("P-2", "stock"),
            ("P-3", "stock"),
            ("M-1", "make_to_order"),
        ):
            ids[code] = c.execute(
                text(
                    "INSERT INTO products (tenant_id, code, name, unit, unit_price, kind)"
                    " VALUES (:t, :c, :c, '個', 100, :k) RETURNING id"
                ),
                {"t": tenant, "c": code, "k": kind},
            ).scalar_one()
        for code in ("P-1", "P-2"):
            c.execute(
                text(
                    "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
                    " VALUES (:t, :p, 50, '2026-11-30T00:00:00+09:00')"
                ),
                {"t": tenant, "p": ids[code]},
            )
    return ids


def _seed_allocation(
    engine: Engine, tenant: UUID, product_id: UUID, make_order: Callable[[UUID], UUID]
) -> None:
    order_id = make_order(tenant)
    with engine.begin() as c:
        line_id = c.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name)"
                " VALUES (:t, :o, 1, 'x') RETURNING id"
            ),
            {"t": tenant, "o": order_id},
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO allocations (tenant_id, order_id, order_line_id, product_id, quantity)"
                " VALUES (:t, :o, :l, :p, 2)"
            ),
            {"t": tenant, "o": order_id, "l": line_id, "p": product_id},
        )


def _snapshot(engine: Engine, tenant: UUID) -> tuple[list[Any], list[Any]]:
    with engine.begin() as c:
        inv = c.execute(
            text(
                "SELECT product_id, on_hand, as_of FROM inventory WHERE tenant_id = :t ORDER BY 1"
            ),
            {"t": tenant},
        ).all()
        alloc = c.execute(
            text(
                "SELECT id, quantity, cleared_at FROM allocations WHERE tenant_id = :t ORDER BY 1"
            ),
            {"t": tenant},
        ).all()
    return [tuple(r) for r in inv], [tuple(r) for r in alloc]


def _upload(
    client: httpx.Client, headers: dict[str, str], data: bytes, name: str = "zaiko.csv"
) -> httpx.Response:
    return client.post(
        "/inventory/imports", files={"file": (name, data, "text/csv")}, headers=headers
    )


def test_upload_creates_draft_without_touching_inventory(
    api_client: httpx.Client,
    api_app: FastAPI,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
    make_order: Callable[[UUID], UUID],
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    ids = _seed(operator_engine, t)
    _seed_allocation(operator_engine, t, ids["P-1"], make_order)
    before = _snapshot(operator_engine, t)

    data = (CSV_HEADERS + "P-1,10\n").encode()
    r = _upload(api_client, h, data, "../在庫 表?.csv")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "draft"
    assert body["version"] == 1
    assert body["file_name"] == "../在庫 表?.csv"
    assert body["applied_at"] is None
    assert body["reflected_export_ids"] == []
    assert body["created_at"]
    assert _snapshot(operator_engine, t) == before

    blobs = api_app.state.deps.blobs
    assert isinstance(blobs, InMemoryBlobStore)
    ((path, (stored, ctype)),) = blobs.objects.items()
    assert path.startswith(f"tenants/{t}/inventory-imports/{body['id']}/")
    assert ".." not in path.split(body["id"])[1] and "?" not in path and " " not in path
    assert stored == data
    assert ctype

    assert api_client.get(f"/inventory/imports/{body['id']}", headers=h).json() == body


def test_diff_marks_unchanged_and_missing_current(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    ids = _seed(operator_engine, t)
    r = _upload(api_client, h, (CSV_HEADERS + "p-1,50\nP-2,60\nＰ-3,7\n").encode())
    rows = {row["product_code"]: row for row in r.json()["rows"]}
    assert rows["P-1"] == {
        "product_id": str(ids["P-1"]),
        "product_code": "P-1",
        "current": 50,
        "new": 50,
        "unchanged": True,
    }
    assert (rows["P-2"]["current"], rows["P-2"]["new"], rows["P-2"]["unchanged"]) == (50, 60, False)
    assert (rows["P-3"]["current"], rows["P-3"]["new"], rows["P-3"]["unchanged"]) == (
        None,
        7,
        False,
    )
    assert [row["product_code"] for row in r.json()["rows"]] == ["P-1", "P-2", "P-3"]


def test_unknown_codes_and_unreadable_rows_listed(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    _seed(operator_engine, t)
    r = _upload(api_client, h, (CSV_HEADERS + "P-1,10\nZ-9,5\nP-2,たくさん\n").encode())
    body = r.json()
    assert r.status_code == 200, r.text
    assert [row["product_code"] for row in body["rows"]] == ["P-1"]
    assert body["unknown_codes"] == ["Z-9"]
    assert len(body["unreadable_rows"]) == 1
    bad = body["unreadable_rows"][0]
    assert bad["row_no"] == 4
    assert "P-2" in bad["raw"]
    assert bad["reason"]


def test_make_to_order_codes_are_not_stocked(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    _seed(operator_engine, t)
    body = _upload(api_client, h, (CSV_HEADERS + "m-1,9\nP-1,1\n").encode()).json()
    assert [row["product_code"] for row in body["rows"]] == ["P-1"]
    assert body["unknown_codes"] == []
    assert [(u["row_no"], u["reason"]) for u in body["unreadable_rows"]] == [
        (2, "受注生産品のため在庫を持たない")
    ]


def test_column_map_from_settings_is_used(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    _seed(operator_engine, t)
    data = "品番,現在の数,在庫数\nP-1,77,1\n".encode()
    # 設定が無ければ見出しの候補（在庫数）から探す
    plain = _upload(api_client, h, data).json()
    assert plain["rows"][0]["new"] == 1
    settings = api_client.get("/settings", headers=h).json()
    settings["inventory_column_map"] = {"quantity": "現在の数"}
    assert api_client.put("/settings", json=settings, headers=h).status_code == 200
    mapped = _upload(api_client, h, data).json()
    assert [(r["product_code"], r["new"]) for r in mapped["rows"]] == [("P-1", 77)]


def test_rejects_xls_with_code(
    api_client: httpx.Client,
    api_app: FastAPI,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    r = _upload(api_client, h, b"\xd0\xcf\x11\xe0" + b"\x00" * 100, "old.xls")
    assert r.status_code == 400
    assert r.json() == {"code": "unsupported_type"}
    r = _upload(api_client, h, b"", "empty.csv")
    assert r.status_code == 400
    assert r.json() == {"code": "empty"}
    blobs = api_app.state.deps.blobs
    assert isinstance(blobs, InMemoryBlobStore)
    assert blobs.objects == {}  # 断ったものは保存しない
    with operator_engine.begin() as c:
        n = c.execute(
            text("SELECT count(*) FROM inventory_imports WHERE tenant_id = :t"), {"t": t}
        ).scalar_one()
    assert n == 0


def test_discard_needs_version_and_draft(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    _seed(operator_engine, t)
    draft = _upload(api_client, h, (CSV_HEADERS + "P-1,1\n").encode()).json()
    path = f"/inventory/imports/{draft['id']}/discard"
    r = api_client.post(path, json={"version": 99}, headers=h)
    assert r.status_code == 409
    assert r.json() == {"code": "version_conflict", "current_version": 1}
    r = api_client.post(path, json={}, headers=h)
    assert r.status_code == 422
    r = api_client.post(path, json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "discarded"
    assert r.json()["version"] == 2
    r = api_client.post(path, json={"version": 2}, headers=h)
    assert r.status_code == 409
    assert r.json() == {"code": "invalid_state", "current_version": 2}
    missing = "/inventory/imports/00000000-0000-0000-0000-000000000000/discard"
    assert api_client.post(missing, json={"version": 1}, headers=h).status_code == 404


def test_list_returns_newest_first_limited_to_twenty(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h = _h(verifier, make_user, t, "admin")
    _seed(operator_engine, t)
    ids = [
        _upload(api_client, h, (CSV_HEADERS + f"P-1,{n}\n").encode(), f"f{n}.csv").json()["id"]
        for n in range(22)
    ]
    # created_at は DB の now()（トランザクション開始時刻）で、順に増える
    r = api_client.get("/inventory/imports", headers=h)
    assert r.status_code == 200
    got = [d["id"] for d in r.json()]
    assert len(got) == 20
    assert got == list(reversed(ids))[:20]


def test_viewer_and_approver_cannot_import(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    t = make_tenant("A")
    for role in ("viewer", "approver"):
        h = _h(verifier, make_user, t, role)  # pyright: ignore[reportArgumentType]
        assert _upload(api_client, h, CSV_HEADERS.encode()).status_code == 403
        zero = "00000000-0000-0000-0000-000000000000"
        assert api_client.get("/inventory/imports", headers=h).status_code == 403
        assert api_client.get(f"/inventory/imports/{zero}", headers=h).status_code == 403
        r = api_client.post(f"/inventory/imports/{zero}/discard", json={"version": 1}, headers=h)
        assert r.status_code == 403
    assert _upload(api_client, {}, CSV_HEADERS.encode()).status_code == 401


def test_imports_isolated_per_tenant(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    ha = _h(verifier, make_user, a, "admin")
    hb = _h(verifier, make_user, b, "admin")
    _seed(operator_engine, a)
    draft = _upload(api_client, ha, (CSV_HEADERS + "P-1,1\n").encode()).json()
    assert api_client.get(f"/inventory/imports/{draft['id']}", headers=hb).status_code == 404
    assert api_client.get("/inventory/imports", headers=hb).json() == []
    r = api_client.post(
        f"/inventory/imports/{draft['id']}/discard", json={"version": 1}, headers=hb
    )
    assert r.status_code == 404
    assert (
        api_client.get(f"/inventory/imports/{draft['id']}", headers=ha).json()["status"] == "draft"
    )
