"""運営者の CLI: 取引先と品番マスタを CSV から入れる（段3で画面の登録が入るまでの入口）。

operator（BYPASSRLS）で会社IDを指定して書く。全行を先に確かめ、1行でも誤りがあれば何も書かない。
"""

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from conftest import MakeTenant
from sqlalchemy import Engine, text

from juhacchu.tenants import cli as tenants_cli
from juhacchu.tenants.masters import MasterCsvError, UnknownTenant, load_masters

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
    result = load_masters(
        operator_engine,
        make_tenant("samples"),
        customers_csv=(samples / "customers.csv").read_text(encoding="utf-8"),
        products_csv=(samples / "products.csv").read_text(encoding="utf-8"),
    )
    assert (result.customers.inserted, result.products.inserted) == (3, 5)
