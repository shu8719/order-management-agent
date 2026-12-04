from collections.abc import Callable
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, inspect, select, text
from sqlalchemy.exc import DBAPIError

from juhacchu.db.engine import list_tenant_ids, tenant_session
from juhacchu.db.models import Base, Document, Order, OrderLine

MakeTenant = Callable[[str], UUID]
MakeOrder = Callable[[UUID], UUID]

TABLES = ("tenants", "users", "documents", "orders", "stage_runs", "outbox")
NEW_TABLES = ("customers", "products", "order_lines", "reviews", "reply_drafts", "exports")
STAGE3_TABLES = ("inventory", "allocations", "inbound_schedules")
STAGE5_TABLES = ("inventory_imports",)
ALL_TABLES = TABLES + NEW_TABLES + STAGE3_TABLES + STAGE5_TABLES


def test_tenant_sees_only_own_rows(
    app_engine: Engine, make_tenant: MakeTenant, make_order: MakeOrder
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    make_order(a)
    make_order(b)
    with tenant_session(app_engine, a) as s:
        assert {o.tenant_id for o in s.scalars(select(Order))} == {a}


def test_no_tenant_set_returns_no_rows(
    app_engine: Engine, make_tenant: MakeTenant, make_order: MakeOrder
) -> None:
    make_order(make_tenant("A"))
    with app_engine.begin() as c:
        assert c.execute(text("select count(*) from orders")).scalar() == 0


def test_tenant_setting_does_not_leak_to_next_transaction_on_same_connection(
    app_engine: Engine, make_tenant: MakeTenant, make_order: MakeOrder
) -> None:
    # SET LOCAL の後、同じ接続（プールで再利用される）の次のトランザクションでは
    # 設定が '' に戻る。そのときもエラーにならず、1行も返らない。
    a = make_tenant("A")
    make_order(a)
    with app_engine.connect() as c:
        with c.begin():
            c.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(a)})
            assert c.execute(text("select count(*) from orders")).scalar() == 1
        with c.begin():
            assert c.execute(text("select count(*) from orders")).scalar() == 0


def test_cannot_insert_row_for_other_tenant(app_engine: Engine, make_tenant: MakeTenant) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    with pytest.raises(DBAPIError), tenant_session(app_engine, a) as s:
        s.execute(
            insert(Document).values(
                tenant_id=b,
                source="upload",
                storage_path="x",
                content_type="application/pdf",
                page_count=1,
                sha256=uuid4().hex,
            )
        )


def test_cannot_move_own_row_to_other_tenant(
    app_engine: Engine, make_tenant: MakeTenant, make_order: MakeOrder
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    make_order(a)
    with pytest.raises(DBAPIError), tenant_session(app_engine, a) as s:
        s.execute(text("update orders set tenant_id = :b"), {"b": b})


def test_cannot_reference_other_tenants_document(
    app_engine: Engine, make_tenant: MakeTenant, make_order: MakeOrder, operator_engine: Engine
) -> None:
    # 外部キーの確かめは RLS を通らないので、会社IDを含む複合キーで他社の行を指せなくする
    a, b = make_tenant("A"), make_tenant("B")
    order_b = make_order(b)
    with operator_engine.begin() as c:
        doc_b = c.execute(
            text("select document_id from orders where id = :o"), {"o": order_b}
        ).scalar_one()
    with pytest.raises(DBAPIError), tenant_session(app_engine, a) as s:
        s.execute(
            insert(Order).values(
                tenant_id=a, receipt_no=999, document_id=doc_b, stage="intake", status="queued"
            )
        )


def test_tenant_session_rolls_back_on_error(app_engine: Engine, make_tenant: MakeTenant) -> None:
    a = make_tenant("A")
    sha = uuid4().hex
    with pytest.raises(RuntimeError), tenant_session(app_engine, a) as s:
        s.add(
            Document(
                tenant_id=a,
                source="upload",
                storage_path="x",
                content_type="application/pdf",
                page_count=1,
                sha256=sha,
            )
        )
        s.flush()
        raise RuntimeError("boom")
    with tenant_session(app_engine, a) as s:
        assert s.scalars(select(Document).where(Document.sha256 == sha)).first() is None


def test_tenant_session_commits_on_success(app_engine: Engine, make_tenant: MakeTenant) -> None:
    a = make_tenant("A")
    sha = uuid4().hex
    with tenant_session(app_engine, a) as s:
        s.add(
            Document(
                tenant_id=a,
                source="upload",
                storage_path="x",
                content_type="application/pdf",
                page_count=1,
                sha256=sha,
            )
        )
    with tenant_session(app_engine, a) as s:
        assert s.scalars(select(Document).where(Document.sha256 == sha)).one().tenant_id == a


def test_force_rls_applies_to_table_owner(
    migrator_engine: Engine, make_tenant: MakeTenant, make_order: MakeOrder
) -> None:
    make_order(make_tenant("A"))
    with migrator_engine.begin() as c:
        assert c.execute(text("select count(*) from orders")).scalar() == 0
        assert c.execute(text("select count(*) from tenants")).scalar() == 0


def test_every_table_has_forced_rls_and_is_owned_by_migrator(migrator_engine: Engine) -> None:
    with migrator_engine.begin() as c:
        rows = c.execute(
            text(
                "select relname, relrowsecurity, relforcerowsecurity, pg_get_userbyid(relowner)"
                " from pg_class where relname = any(:names) and relkind = 'r'"
            ),
            {"names": list(TABLES)},
        ).all()
    assert {r[0] for r in rows} == set(TABLES)
    for name, enabled, forced, owner in rows:
        assert (enabled, forced, owner) == (True, True, "juhacchu_migrator"), name


def test_app_has_select_insert_update_and_delete_only_on_order_lines(
    migrator_engine: Engine,
) -> None:
    with migrator_engine.begin() as c:
        for table in ALL_TABLES:
            privs = {
                p: c.execute(
                    text("select has_table_privilege('juhacchu_app', :t, :p)"),
                    {"t": table, "p": p},
                ).scalar()
                for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
            }
            assert privs == {
                "SELECT": True,
                "INSERT": True,
                "UPDATE": True,
                "DELETE": table == "order_lines",
                "TRUNCATE": False,
            }, table


def test_list_tenant_ids_returns_ids_only(app_engine: Engine, make_tenant: MakeTenant) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    assert set(list_tenant_ids(app_engine)) >= {a, b}


def test_list_tenant_ids_is_security_definer_owned_by_migrator_and_not_public(
    migrator_engine: Engine,
) -> None:
    with migrator_engine.begin() as c:
        definer, owner, config = c.execute(
            text(
                "select prosecdef, pg_get_userbyid(proowner), proconfig"
                " from pg_proc where proname = 'list_tenant_ids'"
            )
        ).one()
        assert (definer, owner) == (True, "juhacchu_migrator")
        assert any(str(x).startswith("search_path=") for x in config)
        can = {
            role: c.execute(
                text("select has_function_privilege(:r, 'list_tenant_ids()', 'EXECUTE')"),
                {"r": role},
            ).scalar()
            for role in ("juhacchu_app", "juhacchu_operator")
        }
        assert can == {"juhacchu_app": True, "juhacchu_operator": False}


def test_models_match_migration(migrator_engine: Engine) -> None:
    insp = inspect(migrator_engine)
    for table in Base.metadata.sorted_tables:
        db_columns = {c["name"] for c in insp.get_columns(table.name)}
        assert db_columns == {c.name for c in table.columns}, table.name
    assert {t.name for t in Base.metadata.sorted_tables} == set(ALL_TABLES)


TENANT_COLUMN = {t: ("id" if t == "tenants" else "tenant_id") for t in ALL_TABLES}


@pytest.fixture
def two_populated_tenants(
    operator_engine: Engine,
    make_tenant: MakeTenant,
    make_order: MakeOrder,
    make_user: Callable[..., str],
) -> tuple[UUID, UUID]:
    """会社 A・B の両方に、6つのテーブルすべての行を作る（運営者のユーザーで）。"""
    ids: list[UUID] = []
    for name in ("A", "B"):
        tenant = make_tenant(name)
        make_user(tenant, "viewer")
        order = make_order(tenant)  # documents と orders
        with operator_engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO stage_runs (tenant_id, order_id, stage, attempt)"
                    " VALUES (:t, :o, 'intake', 1)"
                ),
                {"t": tenant, "o": order},
            )
            c.execute(
                text("INSERT INTO outbox (tenant_id, kind, order_id) VALUES (:t, 'summary', :o)"),
                {"t": tenant, "o": order},
            )
        ids.append(tenant)
    return ids[0], ids[1]


@pytest.mark.parametrize("table", TABLES)
def test_app_in_tenant_sees_only_own_rows_in_every_table(
    app_engine: Engine, two_populated_tenants: tuple[UUID, UUID], table: str
) -> None:
    a, _ = two_populated_tenants
    with tenant_session(app_engine, a) as s:
        owners = set(s.execute(text(f"select {TENANT_COLUMN[table]} from {table}")).scalars())
    assert owners == {a}


@pytest.mark.parametrize("table", TABLES)
def test_app_without_tenant_sees_no_rows_in_every_table(
    app_engine: Engine, two_populated_tenants: tuple[UUID, UUID], table: str
) -> None:
    with app_engine.begin() as c:
        assert c.execute(text(f"select count(*) from {table}")).scalar() == 0


def test_policy_set_is_exactly_tenant_isolation_plus_gated_list_tenant_ids(
    migrator_engine: Engine,
) -> None:
    # ポリシーは OR で効くので、足したり役割を広げたりすると分離が崩れる。全体を固定する。
    with migrator_engine.begin() as c:
        rows = c.execute(
            text(
                "select tablename, policyname, permissive, roles::text[], cmd, qual, with_check"
                " from pg_policies where schemaname = 'public'"
            )
        ).all()
    policies = {(r[0], r[1]): r[2:] for r in rows}
    expected_keys = {(t, "tenant_isolation") for t in ALL_TABLES} | {("tenants", "list_tenant_ids")}
    assert set(policies) == expected_keys
    for table in ALL_TABLES:
        permissive, roles, cmd, qual, with_check = policies[(table, "tenant_isolation")]
        current = "(NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid"
        cond = f"({TENANT_COLUMN[table]} = {current})"
        assert (permissive, roles, cmd, qual, with_check) == (
            "PERMISSIVE",
            ["public"],
            "ALL",
            cond,
            cond,
        ), table
    permissive, roles, cmd, qual, with_check = policies[("tenants", "list_tenant_ids")]
    assert (permissive, roles, cmd, qual, with_check) == (
        "PERMISSIVE",
        ["juhacchu_migrator"],
        "SELECT",
        "(SESSION_USER <> CURRENT_USER)",
        None,
    )


# ---- 段2で足した6つのテーブル ----


def _populate_new_tables(operator_engine: Engine, tenant: UUID, order: UUID, user_id: str) -> None:
    with operator_engine.begin() as c:
        customer = c.execute(
            text(
                "INSERT INTO customers (tenant_id, code, name) VALUES (:t, 'C1', 'n') RETURNING id"
            ),
            {"t": tenant},
        ).scalar_one()
        product = c.execute(
            text(
                "INSERT INTO products (tenant_id, code, name, unit, kind)"
                " VALUES (:t, 'P1', 'n', '個', 'stock') RETURNING id"
            ),
            {"t": tenant},
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, product_id)"
                " VALUES (:t, :o, 1, 'x', :p)"
            ),
            {"t": tenant, "o": order, "p": product},
        )
        c.execute(
            text(
                "INSERT INTO reviews (tenant_id, order_id, user_id, action, changes)"
                " VALUES (:t, :o, :u, 'approve', '{}'::jsonb)"
            ),
            {"t": tenant, "o": order, "u": user_id},
        )
        c.execute(
            text("INSERT INTO reply_drafts (tenant_id, order_id, body) VALUES (:t, :o, 'b')"),
            {"t": tenant, "o": order},
        )
        export = c.execute(
            text(
                "INSERT INTO exports (tenant_id, created_by, encoding, columns, order_count)"
                " VALUES (:t, :u, 'shift_jis', '[]'::jsonb, 1) RETURNING id"
            ),
            {"t": tenant, "u": user_id},
        ).scalar_one()
        c.execute(
            text(
                "UPDATE orders SET customer_id = :c, export_id = :e, confirmed_by = :u"
                " WHERE id = :o"
            ),
            {"c": customer, "e": export, "u": user_id, "o": order},
        )


@pytest.fixture
def two_tenants_with_new_rows(
    operator_engine: Engine,
    make_tenant: MakeTenant,
    make_order: MakeOrder,
    make_user: Callable[..., str],
) -> tuple[UUID, UUID, UUID, UUID]:
    """(会社A, 会社B, Aの注文, Bの注文)。両方に新しい6つのテーブルの行を作る。"""
    out: list[UUID] = []
    orders: list[UUID] = []
    for name in ("A", "B"):
        tenant = make_tenant(name)
        order = make_order(tenant)
        _populate_new_tables(operator_engine, tenant, order, make_user(tenant, "approver"))
        out.append(tenant)
        orders.append(order)
    return out[0], out[1], orders[0], orders[1]


def test_new_tables_force_rls(migrator_engine: Engine) -> None:
    cond = "(tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)"
    with migrator_engine.begin() as c:
        rows = c.execute(
            text(
                "select c.relname, c.relrowsecurity, c.relforcerowsecurity,"
                " pg_get_userbyid(c.relowner), p.qual, p.with_check"
                " from pg_class c join pg_policies p"
                "   on p.tablename = c.relname and p.policyname = 'tenant_isolation'"
                " where c.relname = any(:names) and c.relkind = 'r'"
            ),
            {"names": list(NEW_TABLES + STAGE3_TABLES)},
        ).all()
    assert {r[0] for r in rows} == set(NEW_TABLES + STAGE3_TABLES)
    for name, enabled, forced, owner, qual, with_check in rows:
        assert (enabled, forced, owner, qual, with_check) == (
            True,
            True,
            "juhacchu_migrator",
            cond,
            cond,
        ), name


@pytest.mark.parametrize("table", NEW_TABLES)
def test_other_tenant_rows_invisible_on_new_tables(
    app_engine: Engine, two_tenants_with_new_rows: tuple[UUID, UUID, UUID, UUID], table: str
) -> None:
    a, b, _, _ = two_tenants_with_new_rows
    with tenant_session(app_engine, a) as s:
        assert set(s.execute(text(f"select tenant_id from {table}")).scalars()) == {a}
    with tenant_session(app_engine, b) as s:
        assert set(s.execute(text(f"select tenant_id from {table}")).scalars()) == {b}
    with app_engine.begin() as c:
        assert c.execute(text(f"select count(*) from {table}")).scalar() == 0


def _populate_stage3_tables(operator_engine: Engine, tenant: UUID, order: UUID) -> None:
    with operator_engine.begin() as c:
        product = c.execute(
            text("SELECT product_id, id FROM order_lines WHERE tenant_id = :t"), {"t": tenant}
        ).one()
        c.execute(
            text(
                "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
                " VALUES (:t, :p, 5, now())"
            ),
            {"t": tenant, "p": product[0]},
        )
        c.execute(
            text(
                "INSERT INTO allocations (tenant_id, order_id, order_line_id, product_id, quantity)"
                " VALUES (:t, :o, :l, :p, 2)"
            ),
            {"t": tenant, "o": order, "l": product[1], "p": product[0]},
        )
        c.execute(
            text(
                "INSERT INTO inbound_schedules (tenant_id, product_id, date, quantity)"
                " VALUES (:t, :p, '2026-12-20', 10)"
            ),
            {"t": tenant, "p": product[0]},
        )


@pytest.fixture
def two_tenants_with_stage3_rows(
    operator_engine: Engine, two_tenants_with_new_rows: tuple[UUID, UUID, UUID, UUID]
) -> tuple[UUID, UUID, UUID, UUID]:
    a, b, order_a, order_b = two_tenants_with_new_rows
    _populate_stage3_tables(operator_engine, a, order_a)
    _populate_stage3_tables(operator_engine, b, order_b)
    return a, b, order_a, order_b


@pytest.mark.parametrize("table", STAGE3_TABLES)
def test_other_tenant_rows_invisible_on_stage3_tables(
    app_engine: Engine, two_tenants_with_stage3_rows: tuple[UUID, UUID, UUID, UUID], table: str
) -> None:
    a, b, _, _ = two_tenants_with_stage3_rows
    with tenant_session(app_engine, a) as s:
        assert set(s.execute(text(f"select tenant_id from {table}")).scalars()) == {a}
    with tenant_session(app_engine, b) as s:
        assert set(s.execute(text(f"select tenant_id from {table}")).scalars()) == {b}
    with app_engine.begin() as c:
        assert c.execute(text(f"select count(*) from {table}")).scalar() == 0


def test_stage3_cross_tenant_fk_rejected(
    app_engine: Engine, two_tenants_with_stage3_rows: tuple[UUID, UUID, UUID, UUID]
) -> None:
    a, b, _, _ = two_tenants_with_stage3_rows
    with tenant_session(app_engine, a) as s:
        product_a = s.execute(text("select product_id from order_lines")).scalar_one()
    for name, stmt in (
        (
            "inventory",
            "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
            " VALUES (:t, :p, 1, now())",
        ),
        (
            "inbound",
            "INSERT INTO inbound_schedules (tenant_id, product_id, date, quantity)"
            " VALUES (:t, :p, '2026-12-21', 1)",
        ),
    ):
        with pytest.raises(DBAPIError) as exc, tenant_session(app_engine, b) as s:
            s.execute(text(stmt), {"t": b, "p": product_a})
        assert getattr(exc.value.orig, "sqlstate", None) == "23503", name


def test_allocation_composite_fks_are_checked_one_column_at_a_time(
    app_engine: Engine, two_tenants_with_stage3_rows: tuple[UUID, UUID, UUID, UUID]
) -> None:
    a, b, order_a, order_b = two_tenants_with_stage3_rows
    with tenant_session(app_engine, a) as s:
        product_a, line_a = s.execute(text("select product_id, id from order_lines")).one()
    with tenant_session(app_engine, b) as s:
        product_b, line_b = s.execute(text("select product_id, id from order_lines")).one()
    own = {"order_id": order_b, "order_line_id": line_b, "product_id": product_b}
    foreign = {"order_id": order_a, "order_line_id": line_a, "product_id": product_a}
    for column in own:
        values = {**own, column: foreign[column]}
        with pytest.raises(DBAPIError) as exc, tenant_session(app_engine, b) as s:
            s.execute(
                text(
                    "INSERT INTO allocations"
                    " (tenant_id, order_id, order_line_id, product_id, quantity)"
                    " VALUES (:t, :order_id, :order_line_id, :product_id, 1)"
                ),
                {"t": b, **values},
            )
        assert getattr(exc.value.orig, "sqlstate", None) == "23503", column
    # 全部が自社なら入る（上の拒否が他の理由でないことの確認）
    with tenant_session(app_engine, b) as s:
        s.execute(
            text(
                "INSERT INTO allocations (tenant_id, order_id, order_line_id, product_id, quantity)"
                " VALUES (:t, :order_id, :order_line_id, :product_id, 1)"
            ),
            {"t": b, **own},
        )


def test_stage3_check_constraints(
    app_engine: Engine, two_tenants_with_stage3_rows: tuple[UUID, UUID, UUID, UUID]
) -> None:
    a, _, _, _ = two_tenants_with_stage3_rows
    bad = (
        "UPDATE inventory SET on_hand = -1",
        "UPDATE inbound_schedules SET quantity = 0",
        "UPDATE allocations SET quantity = 0",
    )
    for stmt in bad:
        with pytest.raises(DBAPIError) as exc, tenant_session(app_engine, a) as s:
            s.execute(text(stmt))
        assert getattr(exc.value.orig, "sqlstate", None) == "23514", stmt


def test_app_cannot_delete_stage3_rows(
    app_engine: Engine, two_tenants_with_stage3_rows: tuple[UUID, UUID, UUID, UUID]
) -> None:
    a, _, _, _ = two_tenants_with_stage3_rows
    for table in STAGE3_TABLES:
        with pytest.raises(DBAPIError) as exc, tenant_session(app_engine, a) as s:
            s.execute(text(f"delete from {table}"))
        assert getattr(exc.value.orig, "sqlstate", None) == "42501", table


def test_stage3_columns_and_indexes(migrator_engine: Engine) -> None:
    with migrator_engine.begin() as c:
        embedding = c.execute(
            text(
                "select format_type(atttypid, atttypmod) from pg_attribute"
                " where attrelid = 'products'::regclass and attname = 'embedding'"
            )
        ).scalar()
        embedded_text = c.execute(
            text(
                "select format_type(atttypid, atttypmod) from pg_attribute"
                " where attrelid = 'products'::regclass and attname = 'embedded_text'"
            )
        ).scalar()
        locked = c.execute(
            text(
                "select data_type, is_nullable, column_default from information_schema.columns"
                " where table_name = 'order_lines' and column_name = 'product_locked'"
            )
        ).one()
        alloc_idx = (
            c.execute(text("select indexdef from pg_indexes where tablename = 'allocations'"))
            .scalars()
            .all()
        )
        inbound_idx = (
            c.execute(text("select indexdef from pg_indexes where tablename = 'inbound_schedules'"))
            .scalars()
            .all()
        )
    assert embedding == "vector(768)"
    assert embedded_text == "text"
    assert tuple(locked) == ("boolean", "NO", "false")
    assert any("(tenant_id, product_id)" in d and "cleared_at IS NULL" in d for d in alloc_idx)
    assert any("(tenant_id, product_id, date)" in d for d in inbound_idx)


def test_reply_date_locked_column(migrator_engine: Engine) -> None:
    """人が入れた回答納期の印（0006）。在庫係は印の付いた回答納期を上書きしない。"""
    with migrator_engine.begin() as c:
        locked = c.execute(
            text(
                "select data_type, is_nullable, column_default from information_schema.columns"
                " where table_name = 'order_lines' and column_name = 'reply_date_locked'"
            )
        ).one_or_none()
    assert locked is not None
    assert tuple(locked) == ("boolean", "NO", "false")
    assert "reply_date_locked" in OrderLine.__table__.columns


def test_allocation_outcome_column(migrator_engine: Engine) -> None:
    """明細ごとの在庫係の結果（0007）。NULL は在庫係がまだ・戻した明細。"""
    with migrator_engine.begin() as c:
        column = c.execute(
            text(
                "select data_type, is_nullable from information_schema.columns"
                " where table_name = 'order_lines' and column_name = 'allocation_outcome'"
            )
        ).one_or_none()
        checks = (
            c.execute(
                text(
                    "select pg_get_constraintdef(oid) from pg_constraint"
                    " where conrelid = 'order_lines'::regclass and contype = 'c'"
                )
            )
            .scalars()
            .all()
        )
    assert column is not None
    assert tuple(column) == ("text", "YES")
    assert any("allocation_outcome" in d and "no_lead_time" in d for d in checks)
    assert "allocation_outcome" in OrderLine.__table__.columns


def test_cross_tenant_fk_rejected(
    app_engine: Engine, two_tenants_with_new_rows: tuple[UUID, UUID, UUID, UUID]
) -> None:
    _, b, order_a, _ = two_tenants_with_new_rows
    with pytest.raises(DBAPIError) as exc, tenant_session(app_engine, b) as s:
        s.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name)"
                " VALUES (:t, :o, 2, 'x')"
            ),
            {"t": b, "o": order_a},
        )
    assert getattr(exc.value.orig, "sqlstate", None) == "23503"


def test_app_can_delete_order_lines_only(
    app_engine: Engine, two_tenants_with_new_rows: tuple[UUID, UUID, UUID, UUID]
) -> None:
    a, _, _, _ = two_tenants_with_new_rows
    with tenant_session(app_engine, a) as s:
        deleted = s.execute(text("delete from order_lines returning id")).all()
        assert len(deleted) == 1
    with pytest.raises(DBAPIError) as exc, tenant_session(app_engine, a) as s:
        s.execute(text("delete from orders"))
    assert getattr(exc.value.orig, "sqlstate", None) == "42501"


def test_users_email_unique_per_tenant(operator_engine: Engine, make_tenant: MakeTenant) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    insert_user = text(
        "INSERT INTO users (id, tenant_id, email, role, display_name)"
        " VALUES (:id, :t, 'same@example.com', 'viewer', 'n')"
    )
    with operator_engine.begin() as c:
        c.execute(insert_user, {"id": f"u-{uuid4().hex}", "t": a})
        c.execute(insert_user, {"id": f"u-{uuid4().hex}", "t": b})
    with pytest.raises(DBAPIError) as exc, operator_engine.begin() as c:
        c.execute(insert_user, {"id": f"u-{uuid4().hex}", "t": a})
    assert getattr(exc.value.orig, "sqlstate", None) == "23505"


def test_outbox_unsent_partial_index_exists(migrator_engine: Engine) -> None:
    with migrator_engine.begin() as c:
        defs = (
            c.execute(text("select indexdef from pg_indexes where tablename = 'outbox'"))
            .scalars()
            .all()
        )
    assert any("(tenant_id, created_at)" in d and "sent_at IS NULL" in d for d in defs)


# ---- 段5: 在庫表の取り込み ----


def _make_import(operator_engine: Engine, tenant: UUID, user_id: str) -> UUID:
    with operator_engine.begin() as c:
        return c.execute(
            text(
                "INSERT INTO inventory_imports"
                " (tenant_id, file_name, content_type, storage_path, created_by)"
                " VALUES (:t, 'zaiko.csv', 'text/csv', 'p', :u) RETURNING id"
            ),
            {"t": tenant, "u": user_id},
        ).scalar_one()


def test_inventory_imports_force_rls_and_other_tenant_invisible(
    app_engine: Engine,
    migrator_engine: Engine,
    operator_engine: Engine,
    make_tenant: MakeTenant,
    make_user: Callable[..., str],
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    _make_import(operator_engine, a, make_user(a, "admin"))
    _make_import(operator_engine, b, make_user(b, "admin"))
    with migrator_engine.begin() as c:
        row = c.execute(
            text(
                "select relrowsecurity, relforcerowsecurity, pg_get_userbyid(relowner)"
                " from pg_class where relname = 'inventory_imports'"
            )
        ).one()
    assert tuple(row) == (True, True, "juhacchu_migrator")
    with tenant_session(app_engine, a) as s:
        assert set(s.execute(text("select tenant_id from inventory_imports")).scalars()) == {a}
    with app_engine.begin() as c:
        assert c.execute(text("select count(*) from inventory_imports")).scalar() == 0


def test_inventory_imports_defaults_status_check_and_no_delete(
    app_engine: Engine,
    operator_engine: Engine,
    make_tenant: MakeTenant,
    make_user: Callable[..., str],
) -> None:
    a = make_tenant("A")
    _make_import(operator_engine, a, make_user(a, "admin"))
    with tenant_session(app_engine, a) as s:
        status, version, rows = s.execute(
            text("select status, version, rows from inventory_imports")
        ).one()
        assert (status, version, rows) == ("draft", 1, [])
    with pytest.raises(DBAPIError) as exc, tenant_session(app_engine, a) as s:
        s.execute(text("update inventory_imports set status = 'bogus'"))
    assert getattr(exc.value.orig, "sqlstate", None) == "23514"
    with pytest.raises(DBAPIError) as exc, tenant_session(app_engine, a) as s:
        s.execute(text("delete from inventory_imports"))
    assert getattr(exc.value.orig, "sqlstate", None) == "42501"


def test_exports_reflected_in_import_composite_fk(
    app_engine: Engine,
    operator_engine: Engine,
    make_tenant: MakeTenant,
    make_user: Callable[..., str],
) -> None:
    a, b = make_tenant("A"), make_tenant("B")
    user_a, user_b = make_user(a, "admin"), make_user(b, "admin")
    import_a = _make_import(operator_engine, a, user_a)
    insert_export = text(
        "INSERT INTO exports (tenant_id, created_by, encoding, columns, order_count,"
        " reflected_in_import_id) VALUES (:t, :u, 'shift_jis', '[]'::jsonb, 1, :i)"
    )
    with tenant_session(app_engine, a) as s:
        s.execute(insert_export, {"t": a, "u": user_a, "i": import_a})
    # 他社の取り込みは参照できない（複合外部キー）
    with pytest.raises(DBAPIError) as exc, tenant_session(app_engine, b) as s:
        s.execute(insert_export, {"t": b, "u": user_b, "i": import_a})
    assert getattr(exc.value.orig, "sqlstate", None) == "23503"
