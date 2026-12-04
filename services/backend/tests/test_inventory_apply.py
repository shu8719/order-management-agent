"""在庫の取り込みの反映（設計書9章・11.5）。

反映は1つのトランザクションで、取り込みの行 → 選んだ出力の行 → その出力の注文の行 → 在庫の行
（品番IDの順）の順にロックし、在庫数を書き、選んだ出力の注文の有効な仮引当だけを片付け、出力に
「反映済み」の印を付ける。
"""

import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import World
from sqlalchemy import Engine, text
from test_allocation import A, _wait_for_lock_waiters  # pyright: ignore[reportPrivateUsage]

from juhacchu.auth.principal import Role
from juhacchu.contract.api_schemas import ApplyImportRequest, InventoryEdit, InventoryImportDraft
from juhacchu.db.engine import tenant_session
from juhacchu.inventory import imports as inventory_imports
from juhacchu.masters import service as masters_service
from juhacchu.pipeline.build import build_handlers
from juhacchu.pipeline.stages import Stage
from juhacchu.testing.fakes import FakeTokenVerifier, FixedClock, InMemoryBlobStore, ScriptedLlm

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]
MakeOrder = Callable[[UUID], UUID]

CSV_HEADERS = "品番,在庫数\n"
NOW = FixedClock().now()  # api_app の時計
EARLIER = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)


def _h(
    verifier: FakeTokenVerifier, make_user: MakeUser, tenant: UUID, role: Role
) -> tuple[dict[str, str], str]:
    uid = make_user(tenant, role)
    return {"Authorization": f"Bearer {verifier.issue(uid, tenant, role)}"}, uid


def _seed(engine: Engine, tenant: UUID) -> dict[str, UUID]:
    """P-1 在庫50、P-2 在庫50、P-3 在庫の行なし、M-1 は受注生産品。"""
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


def _order(
    engine: Engine,
    make_order: MakeOrder,
    tenant: UUID,
    product_id: UUID,
    quantity: int,
    *,
    status: str = "confirmed",
    cleared: bool = False,
) -> UUID:
    """明細1行と、その仮引当（`cleared` なら戻し済み）を持つ注文。"""
    order_id = make_order(tenant)
    with engine.begin() as c:
        stage = "done" if status == "confirmed" else "allocation"
        c.execute(
            text("UPDATE orders SET status = :s, stage = :st WHERE id = :o"),
            {"s": status, "st": stage, "o": order_id},
        )
        line_id = c.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, quantity,"
                " product_id, allocation_outcome) VALUES (:t, :o, 1, 'x', :q, :p, 'allocated')"
                " RETURNING id"
            ),
            {"t": tenant, "o": order_id, "q": quantity, "p": product_id},
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO allocations (tenant_id, order_id, order_line_id, product_id,"
                " quantity, cleared_at) VALUES (:t, :o, :l, :p, :q, :c)"
            ),
            {
                "t": tenant,
                "o": order_id,
                "l": line_id,
                "p": product_id,
                "q": quantity,
                "c": EARLIER if cleared else None,
            },
        )
    return order_id


def _export(engine: Engine, tenant: UUID, uid: str, order_ids: list[UUID]) -> UUID:
    with engine.begin() as c:
        export_id = c.execute(
            text(
                "INSERT INTO exports (tenant_id, created_by, encoding, columns, order_count)"
                " VALUES (:t, :u, 'utf-8-sig', '[]', :n) RETURNING id"
            ),
            {"t": tenant, "u": uid, "n": len(order_ids)},
        ).scalar_one()
        for o in order_ids:
            c.execute(
                text("UPDATE orders SET export_id = :e WHERE id = :o"), {"e": export_id, "o": o}
            )
    return export_id


def _upload(client: httpx.Client, headers: dict[str, str], body: str) -> dict[str, Any]:
    r = client.post(
        "/inventory/imports",
        files={"file": ("zaiko.csv", (CSV_HEADERS + body).encode(), "text/csv")},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


def _apply(
    client: httpx.Client, headers: dict[str, str], draft_id: str, body: dict[str, Any]
) -> httpx.Response:
    return client.post(f"/inventory/imports/{draft_id}/apply", json=body, headers=headers)


def _inventory(engine: Engine, tenant: UUID) -> dict[UUID, tuple[int, datetime]]:
    with engine.connect() as c:
        return {
            p: (q, a)
            for p, q, a in c.execute(
                text("SELECT product_id, on_hand, as_of FROM inventory WHERE tenant_id = :t"),
                {"t": tenant},
            )
        }


def _allocations(engine: Engine, order_id: UUID) -> list[datetime | None]:
    with engine.connect() as c:
        return list(
            c.execute(
                text("SELECT cleared_at FROM allocations WHERE order_id = :o ORDER BY created_at"),
                {"o": order_id},
            ).scalars()
        )


def _outcome(engine: Engine, order_id: UUID) -> str | None:
    with engine.connect() as c:
        return c.execute(
            text("SELECT allocation_outcome FROM order_lines WHERE order_id = :o"), {"o": order_id}
        ).scalar_one()


def _reflected(engine: Engine, export_id: UUID) -> UUID | None:
    with engine.connect() as c:
        return c.execute(
            text("SELECT reflected_in_import_id FROM exports WHERE id = :e"), {"e": export_id}
        ).scalar_one()


def _snapshot(engine: Engine, tenant: UUID) -> tuple[list[Any], ...]:
    with engine.connect() as c:
        return tuple(
            [tuple(r) for r in c.execute(text(sql), {"t": tenant})]
            for sql in (
                "SELECT product_id, on_hand, as_of FROM inventory WHERE tenant_id = :t ORDER BY 1",
                "SELECT id, cleared_at FROM allocations WHERE tenant_id = :t ORDER BY 1",
                "SELECT id, reflected_in_import_id FROM exports WHERE tenant_id = :t ORDER BY 1",
                "SELECT id, status, version, rows FROM inventory_imports"
                " WHERE tenant_id = :t ORDER BY 1",
            )
        )


def test_apply_updates_inventory_and_marks_exports(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
    make_order: MakeOrder,
) -> None:
    t = make_tenant("A")
    h, uid = _h(verifier, make_user, t, "admin")
    ids = _seed(operator_engine, t)
    exported = _order(operator_engine, make_order, t, ids["P-1"], 4)
    export_id = _export(operator_engine, t, uid, [exported])
    draft = _upload(api_client, h, "P-1,10\nP-2,50\nP-3,7\n")

    rows = [dict(r) for r in draft["rows"]]
    by_code = {r["product_code"]: r for r in rows}
    by_code["P-1"]["new"] = 12  # 人が直した数
    by_code["P-2"]["unchanged"] = False  # クライアントの unchanged は見ない
    by_code["P-3"]["unchanged"] = True
    as_of = "2026-12-01T09:00:00+09:00"
    r = _apply(
        api_client,
        h,
        draft["id"],
        {
            "version": 1,
            "rows": rows,
            "as_of": as_of,
            "reflected_export_ids": [str(export_id)],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "applied"
    assert body["version"] == 2
    assert body["applied_at"] is not None
    assert datetime.fromisoformat(body["applied_at"]) == NOW
    assert datetime.fromisoformat(body["as_of"]) == datetime.fromisoformat(as_of)
    assert body["reflected_export_ids"] == [str(export_id)]
    assert sorted(body["rows"], key=lambda x: x["product_code"]) == [
        {
            "product_id": str(ids["P-1"]),
            "product_code": "P-1",
            "current": 50,
            "new": 12,
            "unchanged": False,
        },
        {
            "product_id": str(ids["P-2"]),
            "product_code": "P-2",
            "current": 50,
            "new": 50,
            "unchanged": True,
        },
        {
            "product_id": str(ids["P-3"]),
            "product_code": "P-3",
            "current": None,
            "new": 7,
            "unchanged": False,
        },
    ]
    assert api_client.get(f"/inventory/imports/{draft['id']}", headers=h).json() == body

    stamp = datetime.fromisoformat(as_of)
    assert _inventory(operator_engine, t) == {
        ids["P-1"]: (12, stamp),
        ids["P-2"]: (50, stamp),
        ids["P-3"]: (7, stamp),
    }
    assert _reflected(operator_engine, export_id) == UUID(draft["id"])
    assert _allocations(operator_engine, exported) == [NOW]
    with operator_engine.connect() as c:
        applied_by = c.execute(
            text("SELECT applied_by FROM inventory_imports WHERE id = :i"), {"i": draft["id"]}
        ).scalar_one()
    assert applied_by == uid

    exports = api_client.get("/exports", headers=h).json()["items"]
    assert [e["reflected_in_import_id"] for e in exports] == [draft["id"]]


def test_apply_without_as_of_uses_now(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h, _ = _h(verifier, make_user, t, "admin")
    ids = _seed(operator_engine, t)
    draft = _upload(api_client, h, "P-1,10\n")
    r = _apply(
        api_client,
        h,
        draft["id"],
        {"version": 1, "rows": draft["rows"], "reflected_export_ids": []},
    )
    assert r.status_code == 200, r.text
    assert datetime.fromisoformat(r.json()["as_of"]) == NOW
    assert _inventory(operator_engine, t)[ids["P-1"]] == (10, NOW)


def test_only_selected_exports_release_allocations(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
    make_order: MakeOrder,
) -> None:
    t = make_tenant("A")
    h, uid = _h(verifier, make_user, t, "admin")
    ids = _seed(operator_engine, t)
    p = ids["P-1"]
    selected = [_order(operator_engine, make_order, t, p, 1) for _ in range(2)]
    already_cleared = _order(operator_engine, make_order, t, p, 1, cleared=True)
    other_export = _order(operator_engine, make_order, t, p, 1)
    not_exported = _order(operator_engine, make_order, t, p, 1)
    processing = _order(operator_engine, make_order, t, p, 1, status="awaiting_approval")
    rejected = _order(operator_engine, make_order, t, p, 1, status="rejected")
    chosen = _export(operator_engine, t, uid, [*selected, already_cleared])
    not_chosen = _export(operator_engine, t, uid, [other_export])

    draft = _upload(api_client, h, "P-1,50\n")
    body = {"version": 1, "rows": draft["rows"], "reflected_export_ids": [str(chosen)]}
    r = _apply(api_client, h, draft["id"], body)
    assert r.status_code == 200, r.text

    for o in selected:
        assert _allocations(operator_engine, o) == [NOW]
        assert _outcome(operator_engine, o) is None
    assert _allocations(operator_engine, already_cleared) == [EARLIER]  # 戻した時刻はそのまま
    for o in (other_export, not_exported, processing, rejected):
        assert _allocations(operator_engine, o) == [None]
        assert _outcome(operator_engine, o) == "allocated"
    assert _reflected(operator_engine, chosen) == UUID(draft["id"])
    assert _reflected(operator_engine, not_chosen) is None


def test_apply_twice_is_409(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    h, _ = _h(verifier, make_user, t, "admin")
    _seed(operator_engine, t)
    draft = _upload(api_client, h, "P-1,10\n")
    body: dict[str, Any] = {"version": 1, "rows": draft["rows"], "reflected_export_ids": []}
    assert _apply(api_client, h, draft["id"], body).status_code == 200
    after = _snapshot(operator_engine, t)

    r = _apply(api_client, h, draft["id"], body)
    assert r.status_code == 409
    assert r.json() == {"code": "version_conflict", "current_version": 2}
    r = _apply(api_client, h, draft["id"], {**body, "version": 2})
    assert r.status_code == 409
    assert r.json() == {"code": "invalid_state", "current_version": 2}
    assert _snapshot(operator_engine, t) == after

    discarded = _upload(api_client, h, "P-1,20\n")
    path = f"/inventory/imports/{discarded['id']}/discard"
    assert api_client.post(path, json={"version": 1}, headers=h).status_code == 200
    r = _apply(api_client, h, discarded["id"], {**body, "version": 2})
    assert r.status_code == 409
    assert r.json() == {"code": "invalid_state", "current_version": 2}
    r = _apply(api_client, h, draft["id"], {"rows": [], "reflected_export_ids": []})
    assert r.status_code == 422  # 版番号は必須


def test_already_reflected_export_is_409(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
    make_order: MakeOrder,
) -> None:
    t, other = make_tenant("A"), make_tenant("B")
    h, uid = _h(verifier, make_user, t, "admin")
    _, other_uid = _h(verifier, make_user, other, "admin")
    ids = _seed(operator_engine, t)
    export_id = _export(
        operator_engine, t, uid, [_order(operator_engine, make_order, t, ids["P-1"], 1)]
    )
    first = _upload(api_client, h, "P-1,10\n")
    body = {"version": 1, "rows": first["rows"], "reflected_export_ids": [str(export_id)]}
    assert _apply(api_client, h, first["id"], body).status_code == 200

    second = _upload(api_client, h, "P-1,20\n")
    before = _snapshot(operator_engine, t)
    body = {"version": 1, "rows": second["rows"], "reflected_export_ids": [str(export_id)]}
    r = _apply(api_client, h, second["id"], body)
    assert r.status_code == 409
    assert r.json() == {"code": "invalid_state", "current_version": 1}
    assert _snapshot(operator_engine, t) == before

    # 別の会社の出力・無い出力も同じ（存在を明かさない）
    foreign = _export(operator_engine, other, other_uid, [])
    for missing in (foreign, uuid4()):
        body = {"version": 1, "rows": second["rows"], "reflected_export_ids": [str(missing)]}
        r = _apply(api_client, h, second["id"], body)
        assert r.status_code == 409
        assert r.json() == {"code": "invalid_state", "current_version": 1}
    assert _snapshot(operator_engine, t) == before
    assert _reflected(operator_engine, foreign) is None


def test_rows_validation_422(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t, other = make_tenant("A"), make_tenant("B")
    h, _ = _h(verifier, make_user, t, "admin")
    ids = _seed(operator_engine, t)
    _seed(operator_engine, other)
    with operator_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO products (tenant_id, code, name, unit, kind)"
                " VALUES (:t, 'X-9', 'X-9', '個', 'stock')"
            ),
            {"t": other},
        )
    draft = _upload(api_client, h, "P-1,10\n")
    before = _snapshot(operator_engine, t)

    def row(code: str, new: object) -> dict[str, object]:
        return {
            "product_id": str(ids["P-1"]),
            "product_code": code,
            "current": 50,
            "new": new,
            "unchanged": False,
        }

    rows = [
        row("P-1", 10),
        row("NOPE", 1),  # マスタに無い
        row("M-1", 1),  # 受注生産品
        row("X-9", 1),  # 別の会社の品番
        row("P-2", -1),
        row("P-3", 2_147_483_648),
        row("P-1", 3),  # 重なり
    ]
    r = _apply(api_client, h, draft["id"], {"version": 1, "rows": rows, "reflected_export_ids": []})
    assert r.status_code == 422, r.text
    locs = [e["loc"] for e in r.json()["detail"]]
    assert locs == [
        ["body", "rows", 1, "product_code"],
        ["body", "rows", 2, "product_code"],
        ["body", "rows", 3, "product_code"],
        ["body", "rows", 4, "new"],
        ["body", "rows", 5, "new"],
        ["body", "rows", 6, "product_code"],
    ]
    assert all(e["type"] == "value_error" for e in r.json()["detail"])
    assert _snapshot(operator_engine, t) == before

    r = _apply(
        api_client,
        h,
        draft["id"],
        {"version": 1, "rows": [row("P-1", 1.5)], "reflected_export_ids": []},
    )
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "rows", 0, "new"]
    assert _snapshot(operator_engine, t) == before


def test_viewer_cannot_apply(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    t = make_tenant("A")
    admin, _ = _h(verifier, make_user, t, "admin")
    _seed(operator_engine, t)
    draft = _upload(api_client, admin, "P-1,10\n")
    body: dict[str, Any] = {"version": 1, "rows": draft["rows"], "reflected_export_ids": []}
    for role in ("viewer", "approver"):
        h, _ = _h(verifier, make_user, t, role)  # pyright: ignore[reportArgumentType]
        assert _apply(api_client, h, draft["id"], body).status_code == 403
    assert _apply(api_client, {}, draft["id"], body).status_code == 401
    assert api_client.get(f"/inventory/imports/{draft['id']}", headers=admin).json()["status"] == (
        "draft"
    )


def test_other_tenant_import_is_404(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    ha, _ = _h(verifier, make_user, a, "admin")
    hb, _ = _h(verifier, make_user, b, "admin")
    _seed(operator_engine, a)
    _seed(operator_engine, b)
    draft = _upload(api_client, ha, "P-1,10\n")
    before = _snapshot(operator_engine, a), _snapshot(operator_engine, b)
    rows = [{**r, "product_id": None} for r in draft["rows"]]
    body = {"version": 1, "rows": rows, "reflected_export_ids": []}
    assert _apply(api_client, hb, draft["id"], body).status_code == 404
    assert _apply(api_client, ha, str(uuid4()), body).status_code == 404
    assert (_snapshot(operator_engine, a), _snapshot(operator_engine, b)) == before


# ---- 同時に動くとき ----


def _new_draft(app_engine: Engine, tenant: UUID, uid: str, body: str) -> UUID:
    draft = inventory_imports.create_draft(
        app_engine,
        InMemoryBlobStore(),
        tenant_id=tenant,
        uid=uid,
        data=(CSV_HEADERS + body).encode(),
        file_name="zaiko.csv",
        now=NOW,
    )
    return draft.id


def _apply_in_own_session(
    app_engine: Engine,
    tenant: UUID,
    uid: str,
    import_id: UUID,
    request: ApplyImportRequest,
    results: dict[str, object],
    key: str,
) -> None:
    try:
        with tenant_session(app_engine, tenant) as s:
            results[key] = inventory_imports.apply(s, tenant, import_id, request, uid=uid, now=NOW)
    except Exception as e:
        results[key] = e


def _request(
    app_engine: Engine, tenant: UUID, import_id: UUID, exports: list[UUID]
) -> ApplyImportRequest:
    with tenant_session(app_engine, tenant) as s:
        draft = inventory_imports.get_draft(s, import_id)
    return ApplyImportRequest(
        version=draft.version, rows=draft.rows, as_of=None, reflected_export_ids=exports
    )


def test_concurrent_apply_applies_once(
    app_engine: Engine,
    operator_engine: Engine,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    make_order: MakeOrder,
) -> None:
    """取り込みの行を押さえておき、2つの反映を待たせてから放す。片方だけ通る。"""
    t = make_tenant("A")
    uid = make_user(t, "admin")
    ids = _seed(operator_engine, t)
    exported = _order(operator_engine, make_order, t, ids["P-1"], 4)
    export_id = _export(operator_engine, t, uid, [exported])
    import_id = _new_draft(app_engine, t, uid, "P-1,10\nP-3,5\n")
    request = _request(app_engine, t, import_id, [export_id])
    results: dict[str, object] = {}

    with operator_engine.begin() as holder:
        holder.execute(
            text("SELECT id FROM inventory_imports WHERE id = :i FOR UPDATE"), {"i": import_id}
        )
        threads = [
            threading.Thread(
                target=_apply_in_own_session,
                args=(app_engine, t, uid, import_id, request, results, key),
            )
            for key in ("x", "y")
        ]
        for th in threads:
            th.start()
        _wait_for_lock_waiters(operator_engine, 2)
    for th in threads:
        th.join(timeout=10)
    assert not any(th.is_alive() for th in threads)

    outcomes = sorted(type(v).__name__ for v in results.values())
    assert outcomes == ["ImportConflict", "InventoryImportDraft"], results
    (conflict,) = [v for v in results.values() if isinstance(v, inventory_imports.ImportConflict)]
    assert (conflict.code, conflict.current_version) == ("version_conflict", 2)
    inv = _inventory(operator_engine, t)
    assert inv[ids["P-1"]] == (10, NOW)
    assert inv[ids["P-3"]] == (5, NOW)
    assert _allocations(operator_engine, exported) == [NOW]
    assert _reflected(operator_engine, export_id) == import_id


def test_two_imports_cannot_reflect_the_same_export(
    app_engine: Engine,
    operator_engine: Engine,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    make_order: MakeOrder,
) -> None:
    """出力の行を押さえておき、同じ出力を選んだ別々の取り込みを待たせてから放す。"""
    t = make_tenant("A")
    uid = make_user(t, "admin")
    ids = _seed(operator_engine, t)
    export_id = _export(
        operator_engine, t, uid, [_order(operator_engine, make_order, t, ids["P-1"], 4)]
    )
    first = _new_draft(app_engine, t, uid, "P-1,10\n")
    second = _new_draft(app_engine, t, uid, "P-1,20\n")
    requests = {i: _request(app_engine, t, i, [export_id]) for i in (first, second)}
    results: dict[str, object] = {}

    with operator_engine.begin() as holder:
        holder.execute(text("SELECT id FROM exports WHERE id = :e FOR UPDATE"), {"e": export_id})
        threads = [
            threading.Thread(
                target=_apply_in_own_session,
                args=(app_engine, t, uid, i, requests[i], results, str(i)),
            )
            for i in (first, second)
        ]
        for th in threads:
            th.start()
        _wait_for_lock_waiters(operator_engine, 2)
    for th in threads:
        th.join(timeout=10)
    assert not any(th.is_alive() for th in threads)

    winners = [k for k, v in results.items() if not isinstance(v, Exception)]
    losers = [v for v in results.values() if isinstance(v, inventory_imports.ImportConflict)]
    assert len(winners) == 1 and len(losers) == 1, results
    assert losers[0].code == "invalid_state"
    assert _reflected(operator_engine, export_id) == UUID(winners[0])
    expected = 10 if UUID(winners[0]) == first else 20
    assert _inventory(operator_engine, t)[ids["P-1"]] == (expected, NOW)


@pytest.mark.parametrize("first", ["apply", "allocation"])
def test_apply_and_allocation_run_concurrently(
    first: Literal["apply", "allocation"],
    world: World,
    app_engine: Engine,
    operator_engine: Engine,
    make_user: MakeUser,
) -> None:
    """反映と在庫係の書き込みを、在庫の行の上で待たせてから放す（先に待った方が先に進む）。

    - ボルト: 在庫10、出力済みの注文の仮引当4。在庫表では3。新しい注文は6個。
    - ナット: 在庫の行が無い。在庫表では20。新しい注文は5個。

    どちらが先でも行き詰まらずに終わる。反映が先なら、在庫係は新しい在庫数（3）と片付いた仮引当
    （0）で数え、足りずに止まる。在庫係が先なら、古い在庫数（10 − 4 = 6）で引き当て、その後の
    反映が在庫数を3にする（在庫表が正しい。反映は引当をやり直さない。11.5）。ナットの行は
    在庫係が行をロックした文の後に作られるので、どちらでも「在庫情報なし」で人に回る。
    """
    a = A(world, operator_engine, build_handlers(world.deps, ScriptedLlm())[Stage.allocation])
    t = world.tenant_id
    uid = make_user(t, "admin")
    bolt = a.product("六角ボルト", on_hand=10)
    nut = a.product("六角ナット")
    with operator_engine.connect() as c:
        codes = dict(
            c.execute(
                text("SELECT id, code FROM products WHERE id IN (:b, :n)"), {"b": bolt, "n": nut}
            ).all()
        )
    exported = a.order((bolt, 4))
    with operator_engine.begin() as c:
        line = c.execute(
            text("SELECT id FROM order_lines WHERE order_id = :o"), {"o": exported}
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO allocations (tenant_id, order_id, order_line_id, product_id, quantity)"
                " VALUES (:t, :o, :l, :p, 4)"
            ),
            {"t": t, "o": exported, "l": line, "p": bolt},
        )
        c.execute(
            text("UPDATE orders SET stage = 'done', status = 'confirmed' WHERE id = :o"),
            {"o": exported},
        )
    export_id = _export(operator_engine, t, uid, [exported])
    import_id = _new_draft(app_engine, t, uid, f"{codes[bolt]},3\n{codes[nut]},20\n")
    request = _request(app_engine, t, import_id, [export_id])
    order = a.order((bolt, 6), (nut, 5))
    ctx = a.claim(order)
    results: dict[str, object] = {}

    def run_allocation() -> None:
        try:
            results["allocation"] = a.commit(ctx)
        except Exception as e:
            results["allocation"] = e

    def run_apply() -> None:
        _apply_in_own_session(app_engine, t, uid, import_id, request, results, "apply")

    runners = {"apply": run_apply, "allocation": run_allocation}
    order_of_start = [first, "allocation" if first == "apply" else "apply"]
    threads: list[threading.Thread] = []
    with operator_engine.begin() as holder:
        holder.execute(
            text("SELECT product_id FROM inventory WHERE product_id = :p FOR UPDATE"), {"p": bolt}
        )
        for n, name in enumerate(order_of_start, start=1):
            th = threading.Thread(target=runners[name])
            th.start()
            threads.append(th)
            _wait_for_lock_waiters(operator_engine, n)
    for th in threads:
        th.join(timeout=10)
    assert not any(th.is_alive() for th in threads)

    assert results["allocation"] == "committed", results
    assert isinstance(results["apply"], InventoryImportDraft), results
    inv = _inventory(operator_engine, t)
    assert inv[bolt][0] == 3
    assert inv[nut][0] == 20
    assert a.allocations(exported) == []  # 出力済みの注文の仮引当は片付く

    nut_reason = "2行目は在庫情報がありません。回答納期を決めてください。"
    state = a.state(order)
    assert state.status == "needs_review"
    assert a.provisional(nut) == 0
    if first == "apply":
        # 反映の後に確定した引当は、新しい在庫数を超えない
        assert a.provisional(bolt) == 0
        assert state.review_reasons == [
            "1行目の六角ボルトは在庫が足りません（必要 6、引当できる数 3）。"
            "回答納期を決めてください。",
            nut_reason,
        ]
    else:
        # 反映の前に確定した引当は残る（在庫表が正しい。反映は引当をやり直さない）
        assert a.provisional(bolt) == 6
        assert state.review_reasons == [nut_reason]


def test_apply_and_inventory_edit_creating_the_same_row_do_not_deadlock(
    app_engine: Engine,
    operator_engine: Engine,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    """反映と在庫の画面の書き込み（PUT /inventory）が、同じ品番の在庫の行を同時に作る。

    品番IDは「新しい行の品番 < ある行の品番」になるよう選ぶ。ある行を先に押さえておき、反映 →
    画面の書き込みの順に待たせてから放す。反映が「ある行だけを先にロックしてから無い行を作る」
    実装なら、反映はある行を取った後で、画面の書き込みが先に作った新しい行を待ち、画面の書き込みは
    ある行を待って行き詰まる。品番IDの順に1つの文でロックと作成をすれば、どちらも通る。
    """
    t = make_tenant("A")
    uid = make_user(t, "admin")
    new_id, old_id = sorted([uuid4(), uuid4()])
    with operator_engine.begin() as c:
        for pid, code in ((new_id, "N-1"), (old_id, "O-1")):
            c.execute(
                text(
                    "INSERT INTO products (id, tenant_id, code, name, unit, kind)"
                    " VALUES (:id, :t, :c, :c, '個', 'stock')"
                ),
                {"id": pid, "t": t, "c": code},
            )
        c.execute(
            text(
                "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
                " VALUES (:t, :p, 1, :a)"
            ),
            {"t": t, "p": old_id, "a": EARLIER},
        )
    import_id = _new_draft(app_engine, t, uid, "N-1,10\nO-1,20\n")
    request = _request(app_engine, t, import_id, [])
    results: dict[str, object] = {}

    def run_edit() -> None:
        edits = [
            InventoryEdit(product_id=new_id, on_hand=30),
            InventoryEdit(product_id=old_id, on_hand=40),
        ]
        try:
            with tenant_session(app_engine, t) as s:
                masters_service.put_inventory(s, t, edits, NOW)
            results["edit"] = "ok"
        except Exception as e:
            results["edit"] = e

    threads: list[threading.Thread] = []
    with operator_engine.begin() as holder:
        holder.execute(
            text("SELECT 1 FROM inventory WHERE product_id = :p FOR UPDATE"), {"p": old_id}
        )
        apply_thread = threading.Thread(
            target=_apply_in_own_session,
            args=(app_engine, t, uid, import_id, request, results, "apply"),
        )
        apply_thread.start()
        threads.append(apply_thread)
        _wait_for_lock_waiters(operator_engine, 1)
        edit_thread = threading.Thread(target=run_edit)
        edit_thread.start()
        threads.append(edit_thread)
        _wait_for_lock_waiters(operator_engine, 2)
    for th in threads:
        th.join(timeout=10)
    assert not any(th.is_alive() for th in threads)

    assert results["edit"] == "ok", results
    assert isinstance(results["apply"], InventoryImportDraft), results
    # 反映が先に進み、後の画面の書き込みが上書きする
    inv = _inventory(operator_engine, t)
    assert (inv[new_id][0], inv[old_id][0]) == (30, 40)
    applied = {r.product_code: r for r in results["apply"].rows}
    assert (applied["N-1"].current, applied["O-1"].current) == (None, 1)
