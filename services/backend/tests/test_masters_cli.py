"""運営者の CLI: 取引先と品番マスタを CSV から入れる（段3で画面の登録が入るまでの入口）。

operator（BYPASSRLS）で会社IDを指定して書く。全行を先に確かめ、1行でも誤りがあれば何も書かない。
"""

from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from conftest import MakeTenant
from sqlalchemy import Engine, text

from juhacchu.tenants import cli as tenants_cli
from juhacchu.tenants.masters import MasterCsvError, UnknownTenant, load_masters

JST = ZoneInfo("Asia/Tokyo")

CUSTOMERS = (
    "code,name,fax,email\n"
    "C001,テスト機械株式会社,06-0000-0001,order@test-kikai.example.com\n"
    "C002,サンプル工業株式会社,,\n"
)
PRODUCTS = (
    "code,name,unit,unit_price,kind,lead_time_days\n"
    "P-1,六角ボルト M8x30,本,12,stock,\n"
    "P-2,特注シャフト,本,3800,make_to_order,14\n"
    "P-3,見積り待ちの部品,個,,stock,\n"
)


def write(tmp_path: Path, name: str, content: str, encoding: str = "utf-8") -> Path:
    p = tmp_path / name
    p.write_bytes(content.encode(encoding))
    return p


def customers(engine: Engine, tenant: UUID) -> list[tuple[object, ...]]:
    with engine.connect() as c:
        return [
            tuple(r)
            for r in c.execute(
                text(
                    "SELECT code, name, fax, email FROM customers"
                    " WHERE tenant_id = :t ORDER BY code"
                ),
                {"t": tenant},
            )
        ]


def products(engine: Engine, tenant: UUID) -> list[tuple[object, ...]]:
    with engine.connect() as c:
        return [
            tuple(r)
            for r in c.execute(
                text(
                    "SELECT code, name, unit, unit_price, kind, lead_time_days FROM products"
                    " WHERE tenant_id = :t ORDER BY code"
                ),
                {"t": tenant},
            )
        ]


def test_loads_customers_and_products(operator_engine: Engine, make_tenant: MakeTenant) -> None:
    tenant = make_tenant("masters")
    result = load_masters(operator_engine, tenant, customers_csv=CUSTOMERS, products_csv=PRODUCTS)

    assert (result.customers.inserted, result.customers.updated) == (2, 0)
    assert (result.products.inserted, result.products.updated) == (3, 0)
    assert customers(operator_engine, tenant) == [
        ("C001", "テスト機械株式会社", "06-0000-0001", "order@test-kikai.example.com"),
        ("C002", "サンプル工業株式会社", None, None),
    ]
    assert products(operator_engine, tenant) == [
        ("P-1", "六角ボルト M8x30", "本", 12, "stock", None),
        ("P-2", "特注シャフト", "本", 3800, "make_to_order", 14),
        ("P-3", "見積り待ちの部品", "個", None, "stock", None),
    ]


def test_reload_upserts_by_code_within_the_tenant(
    operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    tenant, other = make_tenant("masters"), make_tenant("masters-other")
    load_masters(operator_engine, other, customers_csv=CUSTOMERS, products_csv=None)
    load_masters(operator_engine, tenant, customers_csv=CUSTOMERS, products_csv=None)

    result = load_masters(
        operator_engine,
        tenant,
        customers_csv="code,name\nC001,テスト機械（新社名）\nC003,新しい取引先\n",
        products_csv=None,
    )

    assert (result.customers.inserted, result.customers.updated) == (1, 1)
    assert result.products.inserted == result.products.updated == 0
    # fax・email の列が無い CSV で更新すると、その値は消える（CSV の内容に合わせる）
    assert customers(operator_engine, tenant) == [
        ("C001", "テスト機械（新社名）", None, None),
        ("C002", "サンプル工業株式会社", None, None),
        ("C003", "新しい取引先", None, None),
    ]
    assert customers(operator_engine, other)[0][1] == "テスト機械株式会社"  # 他社は変わらない


def test_invalid_rows_are_reported_by_row_number_and_nothing_is_written(
    operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    tenant = make_tenant("masters")
    bad_products = (
        "code,name,unit,unit_price,kind,lead_time_days\n"
        "P-1,ボルト,本,12,stock,\n"
        ",名前だけ,本,1,stock,\n"
        "P-2,ナット,,abc,parts,-1\n"
        "P-1,ボルト（重複）,本,12,stock,\n"
    )
    with pytest.raises(MasterCsvError) as e:
        load_masters(operator_engine, tenant, customers_csv=CUSTOMERS, products_csv=bad_products)

    assert e.value.errors == [
        "products 3行目: code が空です",
        "products 4行目: unit が空です",
        "products 4行目: unit_price は 0 以上の整数にしてください（abc）",
        "products 4行目: kind は stock か make_to_order にしてください（parts）",
        "products 4行目: lead_time_days は 0 以上の整数にしてください（-1）",
        "products 5行目: code P-1 が 2行目と重なっています",
    ]
    # 正しい取引先の CSV も書かない
    assert customers(operator_engine, tenant) == []
    assert products(operator_engine, tenant) == []


def test_header_must_have_required_and_only_known_columns(
    operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    tenant = make_tenant("masters")
    with pytest.raises(MasterCsvError) as e:
        load_masters(
            operator_engine,
            tenant,
            customers_csv="code,phone\nC1,x\n",
            products_csv="",
        )
    assert e.value.errors == [
        "customers 1行目: 列 name がありません",
        "customers 1行目: 知らない列です（phone）",
        "products: 見出しの行がありません",
    ]


def test_unknown_tenant_is_rejected(operator_engine: Engine) -> None:
    with pytest.raises(UnknownTenant):
        load_masters(operator_engine, uuid4(), customers_csv=CUSTOMERS, products_csv=None)


def test_cli_reads_utf8_or_shift_jis_files_and_prints_counts(
    operator_engine: Engine,
    make_tenant: MakeTenant,
    db_urls: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = make_tenant("masters-cli")
    monkeypatch.setenv("OPERATOR_DATABASE_URL", db_urls["juhacchu_operator"])
    c = write(tmp_path, "customers.csv", "﻿" + CUSTOMERS)  # Excel の UTF-8（BOM 付き）
    p = write(tmp_path, "products.csv", PRODUCTS, encoding="cp932")  # Excel の Shift_JIS

    code = tenants_cli.main(
        ["load-masters", "--tenant-id", str(tenant), "--customers", str(c), "--products", str(p)]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "customers: 2 (new 2, updated 0)" in out
    assert "products: 3 (new 3, updated 0)" in out
    assert products(operator_engine, tenant)[0][1] == "六角ボルト M8x30"


def test_cli_prints_errors_and_fails(
    make_tenant: MakeTenant,
    db_urls: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = make_tenant("masters-cli")
    monkeypatch.setenv("OPERATOR_DATABASE_URL", db_urls["juhacchu_operator"])
    c = write(tmp_path, "customers.csv", "code,name\nC1,\n")

    code = tenants_cli.main(["load-masters", "--tenant-id", str(tenant), "--customers", str(c)])

    assert code == 1
    captured = capsys.readouterr()
    assert "customers 2行目: name が空です" in captured.err
    assert "nothing was written" in captured.err


def test_cli_needs_at_least_one_file(make_tenant: MakeTenant) -> None:
    with pytest.raises(SystemExit):
        tenants_cli.main(["load-masters", "--tenant-id", str(make_tenant("x"))])


def test_sample_csvs_in_the_repository_load(
    operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    samples = Path(__file__).resolve().parents[3] / "data" / "samples"
    tenant = make_tenant("samples")
    result = load_masters(
        operator_engine,
        tenant,
        customers_csv=(samples / "customers.csv").read_text(encoding="utf-8"),
        products_csv=(samples / "products.csv").read_text(encoding="utf-8"),
        inventory_csv=(samples / "inventory.csv").read_text(encoding="utf-8"),
        inbound_csv=(samples / "inbound.csv").read_text(encoding="utf-8"),
    )
    assert (result.customers.inserted, result.products.inserted) == (10, 40)
    assert (result.inventory.inserted, result.inbound.inserted) == (28, 5)
    kinds = [r[4] for r in products(operator_engine, tenant)]
    assert (kinds.count("stock"), kinds.count("make_to_order")) == (28, 12)
    # 在庫があるのは在庫品だけ（受注生産品は持たない）
    stocked = {r[0] for r in inventory(operator_engine, tenant)}
    assert stocked == {r[0] for r in products(operator_engine, tenant) if r[4] == "stock"}
    # 見本の注文書（order-sample-01.pdf）の品番は残っている
    assert {"P-1001", "P-2001", "P-3001"} <= {r[0] for r in products(operator_engine, tenant)}
    assert "C001" in {r[0] for r in customers(operator_engine, tenant)}


# ---- 在庫・入荷予定 ----

INVENTORY = "code,on_hand,as_of\nP-1,100,2026-12-03T09:00:00+09:00\nP-2,0,2026-12-03\n"
INBOUND = "code,date,quantity\nP-1,2026-12-10,50\nP-1,2026-12-20,30\nP-3,2026-12-15,5\n"


def inventory(engine: Engine, tenant: UUID) -> list[tuple[object, ...]]:
    with engine.connect() as c:
        return [
            tuple(r)
            for r in c.execute(
                text(
                    "SELECT p.code, i.on_hand, i.as_of FROM inventory i"
                    " JOIN products p ON (p.tenant_id, p.id) = (i.tenant_id, i.product_id)"
                    " WHERE i.tenant_id = :t ORDER BY p.code"
                ),
                {"t": tenant},
            )
        ]


def inbound(engine: Engine, tenant: UUID) -> list[tuple[object, ...]]:
    with engine.connect() as c:
        return [
            tuple(r)
            for r in c.execute(
                text(
                    "SELECT p.code, s.date::text, s.quantity FROM inbound_schedules s"
                    " JOIN products p ON (p.tenant_id, p.id) = (s.tenant_id, s.product_id)"
                    " WHERE s.tenant_id = :t ORDER BY p.code, s.date"
                ),
                {"t": tenant},
            )
        ]


def test_loads_inventory_and_inbound(operator_engine: Engine, make_tenant: MakeTenant) -> None:
    tenant = make_tenant("masters-inv")
    result = load_masters(
        operator_engine,
        tenant,
        customers_csv=None,
        products_csv=PRODUCTS,
        inventory_csv=INVENTORY,
        inbound_csv=INBOUND,
    )

    assert (result.inventory.inserted, result.inventory.updated) == (2, 0)
    assert (result.inbound.inserted, result.inbound.updated) == (3, 0)
    rows = inventory(operator_engine, tenant)
    assert [(r[0], r[1]) for r in rows] == [("P-1", 100), ("P-2", 0)]
    # 日付だけの as_of は日本時間の0時
    assert rows[0][2] == datetime(2026, 12, 3, 9, 0, tzinfo=JST)
    assert rows[1][2] == datetime(2026, 12, 3, 0, 0, tzinfo=JST)
    assert inbound(operator_engine, tenant) == [
        ("P-1", "2026-12-10", 50),
        ("P-1", "2026-12-20", 30),
        ("P-3", "2026-12-15", 5),
    ]


def test_inventory_upserts_and_inbound_is_replaced_for_the_tenant(
    operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    tenant, other = make_tenant("inv"), make_tenant("inv-other")
    for t in (tenant, other):
        load_masters(
            operator_engine,
            t,
            customers_csv=None,
            products_csv=PRODUCTS,
            inventory_csv=INVENTORY,
            inbound_csv=INBOUND,
        )
    result = load_masters(
        operator_engine,
        tenant,
        customers_csv=None,
        products_csv=None,
        inventory_csv="code,on_hand,as_of\nP-1,7,2026-12-04\nP-3,9,2026-12-04\n",
        inbound_csv="code,date,quantity\nP-2,2026-12-25,4\n",
    )

    assert (result.inventory.inserted, result.inventory.updated) == (1, 1)
    inv = inventory(operator_engine, tenant)
    assert [(r[0], r[1]) for r in inv] == [("P-1", 7), ("P-2", 0), ("P-3", 9)]
    # 入荷予定はその会社の分を入れ直す
    assert inbound(operator_engine, tenant) == [("P-2", "2026-12-25", 4)]
    assert len(inbound(operator_engine, other)) == 3
    assert len(inventory(operator_engine, other)) == 2


def test_inbound_same_code_and_date_overwrites_quantity(
    operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    tenant = make_tenant("inv-dup")
    result = load_masters(
        operator_engine,
        tenant,
        customers_csv=None,
        products_csv=PRODUCTS,
        inventory_csv=None,
        inbound_csv="code,date,quantity\nP-1,2026-12-10,50\nP-1,2026-12-10,80\n",
    )
    assert result.inbound.inserted + result.inbound.updated == 1
    assert inbound(operator_engine, tenant) == [("P-1", "2026-12-10", 80)]


def test_invalid_inventory_and_inbound_rows_write_nothing(
    operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    tenant = make_tenant("inv-bad")
    load_masters(operator_engine, tenant, customers_csv=None, products_csv=PRODUCTS)
    bad_inventory = (
        "code,on_hand,as_of\n"
        "P-1,10,2026-12-03\n"
        "P-404,5,2026-12-03\n"
        "P-2,-3,2026-12-03\n"
        "P-3,1,2026-13-45\n"
        "P-1,2,2026-12-03\n"
    )
    bad_inbound = (
        "code,date,quantity\nP-1,2026-12-10,5\nP-404,2026-12-10,5\nP-2,12/10,5\nP-2,2026-12-11,0\n"
    )
    with pytest.raises(MasterCsvError) as e:
        load_masters(
            operator_engine,
            tenant,
            customers_csv=None,
            products_csv=None,
            inventory_csv=bad_inventory,
            inbound_csv=bad_inbound,
        )

    assert e.value.errors == [
        "inventory 3行目: 品番 P-404 はマスタにありません",
        "inventory 4行目: on_hand は 0 以上の整数にしてください（-3）",
        "inventory 5行目: as_of は日付か日時にしてください（2026-13-45）",
        "inventory 6行目: code P-1 が 2行目と重なっています",
        "inbound 3行目: 品番 P-404 はマスタにありません",
        "inbound 4行目: date は YYYY-MM-DD の日付にしてください（12/10）",
        "inbound 5行目: quantity は 1 以上の整数にしてください（0）",
    ]
    assert inventory(operator_engine, tenant) == []
    assert inbound(operator_engine, tenant) == []


def test_inventory_may_refer_to_products_in_the_same_load(
    operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    tenant = make_tenant("inv-same")
    load_masters(
        operator_engine,
        tenant,
        customers_csv=None,
        products_csv=PRODUCTS,
        inventory_csv=INVENTORY,
    )
    assert len(inventory(operator_engine, tenant)) == 2


def test_cli_loads_inventory_and_inbound(
    operator_engine: Engine,
    make_tenant: MakeTenant,
    db_urls: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = make_tenant("masters-cli-inv")
    monkeypatch.setenv("OPERATOR_DATABASE_URL", db_urls["juhacchu_operator"])
    p = write(tmp_path, "products.csv", PRODUCTS)
    i = write(tmp_path, "inventory.csv", INVENTORY)
    b = write(tmp_path, "inbound.csv", INBOUND, encoding="cp932")

    code = tenants_cli.main(
        [
            "load-masters",
            "--tenant-id",
            str(tenant),
            "--products",
            str(p),
            "--inventory",
            str(i),
            "--inbound",
            str(b),
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "inventory: 2 (new 2, updated 0)" in out
    assert "inbound: 3 (new 3, updated 0)" in out
    assert len(inbound(operator_engine, tenant)) == 3


def test_cli_inventory_alone_is_enough(
    operator_engine: Engine,
    make_tenant: MakeTenant,
    db_urls: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = make_tenant("masters-cli-inv-only")
    monkeypatch.setenv("OPERATOR_DATABASE_URL", db_urls["juhacchu_operator"])
    load_masters(operator_engine, tenant, customers_csv=None, products_csv=PRODUCTS)
    i = write(tmp_path, "inventory.csv", INVENTORY)

    code = tenants_cli.main(["load-masters", "--tenant-id", str(tenant), "--inventory", str(i)])

    assert code == 0
    out = capsys.readouterr().out
    assert "inventory: 2 (new 2, updated 0)" in out
    assert "customers" not in out
    assert [(r[0], r[1]) for r in inventory(operator_engine, tenant)] == [("P-1", 100), ("P-2", 0)]
