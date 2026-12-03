"""CSV 出力（設計書9章）。列と文字コードは出力の行に写し、CSV はダウンロードのたびに作る。"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from conftest import bearer
from sqlalchemy import Engine, text

from juhacchu.auth.principal import Role
from juhacchu.contract.api_schemas import TenantSettings
from juhacchu.db.engine import tenant_session
from juhacchu.tenants.settings import DEFAULT_CSV_COLUMNS, save_settings
from juhacchu.testing.fakes import FakeTokenVerifier

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]


@dataclass
class Shop:
    tenant_id: UUID
    headers: dict[str, str]
    engine: Engine
    app_engine: Engine

    def customer(self, code: str = "C001", name: str = "株式会社テスト") -> UUID:
        with self.engine.begin() as c:
            return c.execute(
                text(
                    "INSERT INTO customers (tenant_id, code, name) VALUES (:t, :c, :n) RETURNING id"
                ),
                {"t": self.tenant_id, "c": code, "n": name},
            ).scalar_one()

    def product(self, code: str = "P-1", name: str = "ボルト", price: int | None = 100) -> UUID:
        with self.engine.begin() as c:
            return c.execute(
                text(
                    "INSERT INTO products (tenant_id, code, name, unit, unit_price, kind)"
                    " VALUES (:t, :c, :n, '個', :p, 'stock') RETURNING id"
                ),
                {"t": self.tenant_id, "c": code, "n": name, "p": price},
            ).scalar_one()

    def order(
        self,
        *,
        status: str = "confirmed",
        customer_id: UUID | None = None,
        order_number: str | None = "PO-1",
        requested: date | None = date(2026, 12, 20),
        received_at: datetime = datetime(2026, 12, 1, 15, 30, tzinfo=UTC),  # 日本時間 12/2 00:30
        lines: list[dict[str, object]] | None = None,
    ) -> UUID:
        with self.engine.begin() as c:
            receipt_no = c.execute(
                text(
                    "UPDATE tenants SET next_receipt_no = next_receipt_no + 1"
                    " WHERE id = :t RETURNING next_receipt_no - 1"
                ),
                {"t": self.tenant_id},
            ).scalar_one()
            doc = c.execute(
                text(
                    "INSERT INTO documents (tenant_id, source, storage_path, content_type,"
                    " page_count, sha256, received_at)"
                    " VALUES (:t, 'upload', 'x', 'application/pdf', 1, :sha, :r) RETURNING id"
                ),
                {"t": self.tenant_id, "sha": uuid4().hex, "r": received_at},
            ).scalar_one()
            order_id = c.execute(
                text(
                    "INSERT INTO orders (tenant_id, receipt_no, document_id, stage, status,"
                    " customer_id, order_number, requested_date, confirmed_at)"
                    " VALUES (:t, :r, :d, 'done', :s, :cu, :on, :rd, now()) RETURNING id"
                ),
                {
                    "t": self.tenant_id,
                    "r": receipt_no,
                    "d": doc,
                    "s": status,
                    "cu": customer_id,
                    "on": order_number,
                    "rd": requested,
                },
            ).scalar_one()
            for i, line in enumerate(lines or [], start=1):
                c.execute(
                    text(
                        "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, raw_code,"
                        " quantity, unit, unit_price, product_id, reply_date)"
                        " VALUES (:t, :o, :n, :name, :code, :q, :u, :p, :prod, :rd)"
                    ),
                    {
                        "t": self.tenant_id,
                        "o": order_id,
                        "n": i,
                        "name": line.get("raw_name", "読取名"),
                        "code": line.get("raw_code"),
                        "q": line.get("quantity"),
                        "u": line.get("unit"),
                        "p": line.get("unit_price"),
                        "prod": line.get("product_id"),
                        "rd": line.get("reply_date"),
                    },
                )
            return order_id

    def set_settings(self, **fields: object) -> None:
        with tenant_session(self.app_engine, self.tenant_id) as s:
            current = TenantSettings.model_validate({"csv_columns": DEFAULT_CSV_COLUMNS, **fields})
            save_settings(s, self.tenant_id, current)


@pytest.fixture
def shop(
    make_tenant: MakeTenant,
    make_user: MakeUser,
    verifier: FakeTokenVerifier,
    operator_engine: Engine,
    app_engine: Engine,
) -> Shop:
    tenant = make_tenant("export-shop")
    uid = make_user(tenant, "approver")
    return Shop(
        tenant, bearer(verifier.issue(uid, tenant, "approver")), operator_engine, app_engine
    )


def _export(client: httpx.Client, shop: Shop) -> httpx.Response:
    return client.post("/exports", headers=shop.headers)


def _download(client: httpx.Client, shop: Shop, export_id: str) -> httpx.Response:
    return client.get(f"/exports/{export_id}.csv", headers=shop.headers)


def test_export_takes_confirmed_unexported_once(api_client: httpx.Client, shop: Shop) -> None:
    a = shop.order()
    b = shop.order()
    shop.order(status="awaiting_approval")
    r = _export(api_client, shop)
    assert r.status_code == 200
    body = r.json()
    assert body["order_count"] == 2
    assert body["encoding"] == "shift_jis"
    assert body["reflected_in_import_id"] is None
    with shop.engine.connect() as c:
        tagged = (
            c.execute(text("SELECT id FROM orders WHERE export_id = :e"), {"e": body["id"]})
            .scalars()
            .all()
        )
    assert set(tagged) == {a, b}

    again = _export(api_client, shop)
    assert again.status_code == 409
    assert again.json() == {"code": "nothing_to_export", "current_version": None}


def test_concurrent_exports_do_not_share_orders(api_client: httpx.Client, shop: Shop) -> None:
    ids = {shop.order() for _ in range(5)}
    results: list[httpx.Response] = []
    barrier = threading.Barrier(2)

    def go() -> None:
        barrier.wait()
        results.append(_export(api_client, shop))

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(r.status_code for r in results) == [200, 409]
    won = next(r for r in results if r.status_code == 200).json()
    assert won["order_count"] == 5
    with shop.engine.connect() as c:
        rows = c.execute(
            text("SELECT id, export_id FROM orders WHERE tenant_id = :t AND status = 'confirmed'"),
            {"t": shop.tenant_id},
        ).all()
    assert {r.id for r in rows} == ids
    assert {str(r.export_id) for r in rows} == {won["id"]}


def test_csv_columns_follow_settings_snapshot(api_client: httpx.Client, shop: Shop) -> None:
    shop.set_settings(csv_columns=["品番", "受注番号"], csv_encoding="utf-8-sig")
    shop.order(lines=[{"raw_code": "X-9", "quantity": 3}])
    export = _export(api_client, shop).json()
    assert export["encoding"] == "utf-8-sig"
    first = _download(api_client, shop, export["id"]).content
    assert first.decode("utf-8-sig").splitlines()[0] == "品番,受注番号"

    shop.set_settings(csv_columns=["数量"], csv_encoding="shift_jis")
    second = _download(api_client, shop, export["id"])
    assert second.content == first
    assert second.headers["content-type"] == "text/csv; charset=UTF-8"


def test_csv_content_and_download_headers(api_client: httpx.Client, shop: Shop) -> None:
    customer = shop.customer("C001", "株式会社テスト")
    product = shop.product("P-1", "ボルト", price=100)
    shop.order(
        customer_id=customer,
        lines=[
            {
                "product_id": product,
                "raw_code": "p1",
                "raw_name": "ぼると",
                "quantity": 2_000_000_000,
                "unit": "個",
                "unit_price": 5,
                "reply_date": date(2026, 12, 25),
            },
            {"raw_code": "Z-1", "raw_name": "謎の部品", "quantity": 4, "unit_price": 10},
        ],
    )
    export = _export(api_client, shop).json()
    r = _download(api_client, shop, export["id"])
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/csv; charset=Shift_JIS"
    created = datetime.fromisoformat(export["created_at"]).astimezone(ZoneInfo("Asia/Tokyo"))
    assert (
        r.headers["content-disposition"]
        == f'attachment; filename="juchu-{created:%Y%m%d-%H%M}.csv"'
    )
    lines = r.content.decode("cp932").split("\r\n")
    assert lines[0] == ",".join(DEFAULT_CSV_COLUMNS)
    receipt = lines[1].split(",")[0]
    assert lines[1] == (
        f"{receipt},C001,株式会社テスト,PO-1,2026-12-02,2026-12-20,2026-12-25,"
        "1,P-1,ボルト,2000000000,個,5,10000000000"
    )
    # 品番マスタ無し: 読み取った品番・品名。単位が無ければ空。金額は数量×単価
    assert (
        lines[2]
        == f"{receipt},C001,株式会社テスト,PO-1,2026-12-02,2026-12-20,,2,Z-1,謎の部品,4,,10,40"
    )
    assert lines[3] == ""


def test_csv_empty_cells_for_missing_values(api_client: httpx.Client, shop: Shop) -> None:
    product = shop.product("P-2", "ナット", price=None)
    shop.order(
        order_number=None,
        requested=None,
        lines=[{"product_id": product, "raw_name": "ナット", "quantity": 7}],
    )
    shop.order(order_number=None, requested=None, lines=[])  # 明細の無い注文
    export = _export(api_client, shop).json()
    text_ = _download(api_client, shop, export["id"]).content.decode("cp932")
    rows = [r.split(",") for r in text_.split("\r\n")[1:] if r]
    assert len(rows) == 2
    with_line = next(r for r in rows if r[8] == "P-2")
    # 単価はマスタも無い → 空、金額も空
    assert with_line[1:] == [
        "",
        "",
        "",
        "2026-12-02",
        "",
        "",
        "1",
        "P-2",
        "ナット",
        "7",
        "",
        "",
        "",
    ]
    empty = next(r for r in rows if r[8] == "")
    assert empty[1:] == ["", "", "", "2026-12-02", "", "", "", "", "", "", "", "", ""]


def test_unit_price_falls_back_to_product_master(api_client: httpx.Client, shop: Shop) -> None:
    product = shop.product("P-3", "ワッシャ", price=30)
    shop.order(lines=[{"product_id": product, "quantity": 3}])
    export = _export(api_client, shop).json()
    row = _download(api_client, shop, export["id"]).content.decode("cp932").split("\r\n")[1]
    assert row.split(",")[-2:] == ["30", "90"]


def test_cp932_unencodable_chars_are_replaced(api_client: httpx.Client, shop: Shop) -> None:
    shop.set_settings(csv_columns=["注文番号", "品名"])
    shop.order(order_number="A😀B", lines=[{"raw_name": "𠮷野"}])
    export = _export(api_client, shop).json()
    body = _download(api_client, shop, export["id"]).content.decode("cp932")
    assert body.split("\r\n")[1] == "A〓B,〓野"


def test_csv_quotes_commas_and_newlines(api_client: httpx.Client, shop: Shop) -> None:
    shop.set_settings(csv_columns=["注文番号", "品名"])
    shop.order(order_number='A,"B"', lines=[{"raw_name": "x\ny"}])
    export = _export(api_client, shop).json()
    body = _download(api_client, shop, export["id"]).content.decode("cp932")
    assert body == '注文番号,品名\r\n"A,""B""","x\ny"\r\n'


def test_utf8_sig_has_bom(api_client: httpx.Client, shop: Shop) -> None:
    shop.set_settings(csv_columns=["受注番号"], csv_encoding="utf-8-sig")
    shop.order()
    export = _export(api_client, shop).json()
    r = _download(api_client, shop, export["id"])
    assert r.content.startswith(b"\xef\xbb\xbf")
    assert r.content[3:].decode("utf-8").startswith("受注番号\r\n")
    assert r.headers["content-type"] == "text/csv; charset=UTF-8"


def test_pending_count_in_export_status(api_client: httpx.Client, shop: Shop) -> None:
    empty = api_client.get("/exports", headers=shop.headers)
    assert empty.status_code == 200
    assert empty.json() == {"pending_count": 0, "items": []}
    shop.order()
    shop.order()
    shop.order(status="needs_review")
    assert api_client.get("/exports", headers=shop.headers).json()["pending_count"] == 2
    first = _export(api_client, shop).json()
    shop.order()
    status = api_client.get("/exports", headers=shop.headers).json()
    assert status["pending_count"] == 1
    assert [i["id"] for i in status["items"]] == [first["id"]]
    api_client.app.state.deps.clock.advance(60)  # type: ignore[attr-defined]
    second = _export(api_client, shop).json()
    ids = [i["id"] for i in api_client.get("/exports", headers=shop.headers).json()["items"]]
    assert ids == [second["id"], first["id"]]


def test_other_tenant_export_is_404(
    api_client: httpx.Client,
    shop: Shop,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    verifier: FakeTokenVerifier,
) -> None:
    shop.order()
    export = _export(api_client, shop).json()
    other = make_tenant("other")
    headers = bearer(verifier.issue(make_user(other, "approver"), other, "approver"))
    assert api_client.get(f"/exports/{export['id']}.csv", headers=headers).status_code == 404
    assert api_client.get(f"/exports/{uuid4()}.csv", headers=shop.headers).status_code == 404
    assert api_client.get("/exports", headers=headers).json() == {"pending_count": 0, "items": []}


@pytest.mark.parametrize("role", ["viewer"])
def test_viewer_cannot_export(
    api_client: httpx.Client,
    shop: Shop,
    make_user: MakeUser,
    verifier: FakeTokenVerifier,
    role: Role,
) -> None:
    headers = bearer(verifier.issue(make_user(shop.tenant_id, role), shop.tenant_id, role))
    shop.order()
    assert api_client.post("/exports", headers=headers).status_code == 403
    assert api_client.get("/exports", headers=headers).status_code == 403
    export = _export(api_client, shop).json()
    assert api_client.get(f"/exports/{export['id']}.csv", headers=headers).status_code == 403


def test_download_is_stable_after_master_edits(api_client: httpx.Client, shop: Shop) -> None:
    customer = shop.customer("C001", "株式会社テスト")
    product = shop.product("P-1", "ボルト", price=100)
    shop.order(customer_id=customer, lines=[{"product_id": product, "quantity": 3}])
    export = _export(api_client, shop).json()
    first = _download(api_client, shop, export["id"]).content
    with shop.engine.begin() as c:
        c.execute(
            text("UPDATE products SET name = '改名', code = 'P-X', unit_price = 999 WHERE id = :i"),
            {"i": product},
        )
        c.execute(
            text("UPDATE customers SET name = '別会社', code = 'C999' WHERE id = :i"),
            {"i": customer},
        )
    assert _download(api_client, shop, export["id"]).content == first
