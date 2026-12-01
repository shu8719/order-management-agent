from collections.abc import Callable
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, inspect, select, text
from sqlalchemy.exc import DBAPIError

from juhacchu.db.engine import list_tenant_ids, tenant_session
from juhacchu.db.models import Base, Document, Order

MakeTenant = Callable[[str], UUID]
MakeOrder = Callable[[UUID], UUID]

TABLES = ("tenants", "users", "documents", "orders", "stage_runs", "outbox")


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


def test_app_has_select_insert_update_but_not_delete(migrator_engine: Engine) -> None:
    with migrator_engine.begin() as c:
        for table in TABLES:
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
                "DELETE": False,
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
    assert {t.name for t in Base.metadata.sorted_tables} == set(TABLES)


TENANT_COLUMN = {t: ("id" if t == "tenants" else "tenant_id") for t in TABLES}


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
    expected_keys = {(t, "tenant_isolation") for t in TABLES} | {("tenants", "list_tenant_ids")}
    assert set(policies) == expected_keys
    for table in TABLES:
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
