"""在庫係（allocation）: 在庫品は今ある在庫で足りれば仮に引き当て、受注生産品は製作日数から
回答納期の案を出す。足りない・間に合わない・在庫情報が無い明細は確認待ちにする（設計書7.1・7.3・
7.4・11.5）。

注文は在庫の段階（`allocation`・`queued`）まで進めた形で直接作り、受け取り → 処理 → 書き込みを
runner の関数で1回ずつ回す（同時に2つ書き込むテストのため）。
"""

import threading
import time
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from conftest import World
from sqlalchemy import Engine, Row, text

from juhacchu.auth.principal import Principal
from juhacchu.contract.api_schemas import ApproveRequest, HeaderEdit, LineEdit
from juhacchu.db.engine import tenant_session
from juhacchu.orders import actions as order_actions
from juhacchu.pipeline.build import build_handlers
from juhacchu.pipeline.handlers import StageContext, StageHandler
from juhacchu.pipeline.runner import Claimed, claim, commit_result
from juhacchu.pipeline.stages import Stage
from juhacchu.testing.fakes import ScriptedLlm

# 2026-12-03 16:00 UTC は、日本時間で 12/4（金）01:00。受信日は 12/4、翌営業日は 12/7（月）。
RECEIVED = datetime(2026, 12, 3, 16, 0, tzinfo=UTC)
NEXT_BUSINESS_DAY = date(2026, 12, 7)

Line = tuple[UUID | None, int | None] | tuple[UUID | None, int | None, date | None]


class A:
    def __init__(self, world: World, db: Engine, handler: StageHandler) -> None:
        self.world, self.db, self.handler = world, db, handler
        engine = world.deps.engine
        assert engine is not None
        self.engine = engine

    # ---- マスタ・在庫 ----

    def product(
        self,
        name: str,
        *,
        kind: str = "stock",
        lead_time_days: int | None = None,
        on_hand: int | None = None,
    ) -> UUID:
        """品番を足す。`on_hand` があれば在庫の行も入れる。"""
        with self.db.begin() as c:
            product_id = c.execute(
                text(
                    "INSERT INTO products (tenant_id, code, name, unit, kind, lead_time_days)"
                    " VALUES (:t, :c, :n, '個', :k, :l) RETURNING id"
                ),
                {
                    "t": self.world.tenant_id,
                    "c": uuid4().hex[:8],
                    "n": name,
                    "k": kind,
                    "l": lead_time_days,
                },
            ).scalar_one()
            if on_hand is not None:
                c.execute(
                    text(
                        "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
                        " VALUES (:t, :p, :q, :a)"
                    ),
                    {"t": self.world.tenant_id, "p": product_id, "q": on_hand, "a": RECEIVED},
                )
        return product_id

    def manage_inventory(self, value: bool) -> None:
        with self.db.begin() as c:
            c.execute(
                text(
                    "UPDATE tenants SET settings = settings || jsonb_build_object("
                    "'manage_inventory', CAST(:v AS boolean)) WHERE id = :t"
                ),
                {"v": value, "t": self.world.tenant_id},
            )

    # ---- 注文 ----

    def order(
        self,
        *lines: Line,
        requested_date: date | None = None,
        received_at: datetime = RECEIVED,
    ) -> UUID:
        """在庫の段階の `queued` まで進んだ注文を作る。

        明細は (品番, 数量[, 人が入れた回答納期])。回答納期があれば `reply_date_locked` も付ける。
        """
        t = self.world.tenant_id
        with self.db.begin() as c:
            no = c.execute(
                text(
                    "UPDATE tenants SET next_receipt_no = next_receipt_no + 1"
                    " WHERE id = :t RETURNING next_receipt_no - 1"
                ),
                {"t": t},
            ).scalar_one()
            doc = c.execute(
                text(
                    "INSERT INTO documents (tenant_id, source, storage_path, content_type,"
                    " page_count, sha256, received_at)"
                    " VALUES (:t, 'upload', 'x', 'application/pdf', 1, :sha, :r) RETURNING id"
                ),
                {"t": t, "sha": uuid4().hex, "r": received_at},
            ).scalar_one()
            order_id = c.execute(
                text(
                    "INSERT INTO orders (tenant_id, receipt_no, document_id, stage, status,"
                    " requested_date) VALUES (:t, :r, :d, 'allocation', 'queued', :q) RETURNING id"
                ),
                {"t": t, "r": no, "d": doc, "q": requested_date},
            ).scalar_one()
            for n, line in enumerate(lines, start=1):
                product_id, quantity = line[0], line[1]
                reply_date = line[2] if len(line) > 2 else None
                c.execute(
                    text(
                        "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name,"
                        " quantity, unit, product_id, reply_date, reply_date_locked)"
                        " VALUES (:t, :o, :n, :name, :q, '個', :p, :rd,"
                        " CAST(:rd AS date) IS NOT NULL)"
                    ),
                    {
                        "t": t,
                        "o": order_id,
                        "n": n,
                        "name": f"品名{n}",
                        "q": quantity,
                        "p": product_id,
                        "rd": reply_date,
                    },
                )
        return order_id

    def claim(self, order_id: UUID) -> StageContext:
        self.world.clock.advance(1)
        claimed = claim(
            self.engine, self.world.tenant_id, order_id, Stage.allocation, self.world.clock.now()
        )
        assert isinstance(claimed, Claimed), claimed
        return StageContext(self.world.tenant_id, order_id, Stage.allocation, claimed.attempt)

    def commit(self, ctx: StageContext) -> str:
        return commit_result(self.engine, ctx, self.handler(ctx), self.world.clock.now())

    def run(self, order_id: UUID) -> str:
        """受け取り → 処理 → 書き込みを1回。"""
        return self.commit(self.claim(order_id))

    def requeue(self, order_id: UUID) -> None:
        """もう一度在庫の段階から（同じ段階の2回目の実行）。"""
        with self.db.begin() as c:
            c.execute(
                text("UPDATE orders SET stage = 'allocation', status = 'queued' WHERE id = :o"),
                {"o": order_id},
            )

    def awaiting(self, order_id: UUID) -> None:
        """回答まで終えて最終承認待ちにする（回答係は素通りの代わり）。"""
        with self.db.begin() as c:
            c.execute(
                text(
                    "UPDATE orders SET stage = 'done', status = 'awaiting_approval' WHERE id = :o"
                ),
                {"o": order_id},
            )

    # ---- 読む ----

    def state(self, order_id: UUID) -> Row[Any]:
        with self.db.connect() as c:
            return c.execute(
                text("SELECT stage, status, review_reasons, version FROM orders WHERE id = :o"),
                {"o": order_id},
            ).one()

    def lines(self, order_id: UUID) -> list[Row[Any]]:
        with self.db.connect() as c:
            return list(
                c.execute(
                    text("SELECT * FROM order_lines WHERE order_id = :o ORDER BY line_no"),
                    {"o": order_id},
                ).all()
            )

    def allocations(self, order_id: UUID, *, active_only: bool = True) -> list[Row[Any]]:
        where = " AND cleared_at IS NULL" if active_only else ""
        with self.db.connect() as c:
            return list(
                c.execute(
                    text(
                        "SELECT a.*, l.line_no FROM allocations a"
                        " JOIN order_lines l ON l.id = a.order_line_id"
                        f" WHERE a.order_id = :o{where} ORDER BY l.line_no, a.created_at"
                    ),
                    {"o": order_id},
                ).all()
            )

    def provisional(self, product_id: UUID) -> int:
        """その品番の有効な仮引当の合計。"""
        with self.db.connect() as c:
            return c.execute(
                text(
                    "SELECT COALESCE(sum(quantity), 0) FROM allocations"
                    " WHERE product_id = :p AND cleared_at IS NULL"
                ),
                {"p": product_id},
            ).scalar_one()

    def output(self, order_id: UUID) -> dict[str, Any]:
        with self.db.connect() as c:
            return c.execute(
                text(
                    "SELECT output FROM stage_runs WHERE order_id = :o AND stage = 'allocation'"
                    " AND outcome = 'committed' ORDER BY attempt DESC LIMIT 1"
                ),
                {"o": order_id},
            ).scalar_one()

    def approve(self, order_id: UUID, request: ApproveRequest) -> str:
        principal = Principal(uid=self.world.uid, tenant_id=self.world.tenant_id, role="approver")
        with tenant_session(self.engine, self.world.tenant_id) as s:
            return order_actions.approve(s, principal, order_id, request, self.world.clock.now())


@pytest.fixture
def a(world: World, operator_engine: Engine) -> A:
    llm = ScriptedLlm()
    world.deps.llm = llm
    return A(world, operator_engine, build_handlers(world.deps, llm)[Stage.allocation])


def no_inventory(n: int) -> str:
    return f"{n}行目は在庫情報がありません。回答納期を決めてください。"


# ---- 在庫品 ----


def test_stock_item_allocates_when_enough(a: A) -> None:
    bolt = a.product("六角ボルト", on_hand=100)
    nut = a.product("六角ナット", on_hand=50)
    a.product("ワッシャー", on_hand=7)  # 別の品番は関係しない
    order = a.order((bolt, 60), (nut, 50), requested_date=date(2026, 12, 15))

    assert a.run(order) == "committed"

    state = a.state(order)
    assert (state.stage, state.status, state.review_reasons) == ("reply", "queued", [])
    assert [(r.line_no, r.product_id, r.quantity) for r in a.allocations(order)] == [
        (1, bolt, 60),
        (2, nut, 50),  # ちょうど在庫数まで引き当てられる
    ]
    assert [ln.reply_date for ln in a.lines(order)] == [date(2026, 12, 15)] * 2  # 希望納期
    assert (a.provisional(bolt), a.provisional(nut)) == (60, 50)
    assert a.output(order)["lines"][0] == {
        "line_no": 1,
        "kind": "stock",
        "allocated": 60,
        "available": 100,
        "reply_date": "2026-12-15",
    }


def test_stock_reply_date_without_requested_date_is_next_business_day(a: A) -> None:
    bolt = a.product("六角ボルト", on_hand=10)
    order = a.order((bolt, 1))

    assert a.run(order) == "committed"

    # 受信日は日本時間で数える（UTC の日付 12/3 の翌営業日 12/4 ではない）
    assert a.lines(order)[0].reply_date == NEXT_BUSINESS_DAY


def test_stock_reply_date_is_not_before_the_next_business_day(a: A) -> None:
    """希望納期が受信日より前（読み違い・過ぎた日付）でも、在庫品の回答納期は受信日の翌営業日より
    前にしない。"""
    bolt = a.product("六角ボルト", on_hand=10)
    past = a.order((bolt, 1), requested_date=date(2026, 12, 1))
    later = a.order((bolt, 1), requested_date=date(2026, 12, 15))

    assert a.run(past) == "committed"
    assert a.run(later) == "committed"

    assert a.lines(past)[0].reply_date == NEXT_BUSINESS_DAY
    assert a.lines(later)[0].reply_date == date(2026, 12, 15)


def test_available_counts_other_orders_allocations(a: A) -> None:
    bolt = a.product("六角ボルト", on_hand=10)
    first = a.order((bolt, 7))
    assert a.run(first) == "committed"
    second = a.order((bolt, 3))
    third = a.order((bolt, 1))

    assert a.run(second) == "committed"
    assert a.run(third) == "committed"

    assert len(a.allocations(second)) == 1
    assert a.allocations(third) == []
    assert a.state(third).review_reasons == [
        "1行目の六角ボルトは在庫が足りません（必要 1、引当できる数 0）。回答納期を決めてください。"
    ]
    assert a.provisional(bolt) == 10


def test_stock_shortage_needs_review_without_allocating(a: A) -> None:
    bolt = a.product("六角ボルト M8x30", on_hand=1500)
    nut = a.product("六角ナット", on_hand=10)
    order = a.order((bolt, 2000), (nut, 5), requested_date=date(2026, 12, 15))

    assert a.run(order) == "committed"

    state = a.state(order)
    assert (state.stage, state.status) == ("allocation", "needs_review")
    assert state.review_reasons == [
        "1行目の六角ボルト M8x30は在庫が足りません（必要 2,000、引当できる数 1,500）。"
        "回答納期を決めてください。"
    ]
    # 足りない行は引き当てず、回答納期も決めない。足りる行は引き当てる
    assert [(r.line_no, r.quantity) for r in a.allocations(order)] == [(2, 5)]
    assert [ln.reply_date for ln in a.lines(order)] == [None, date(2026, 12, 15)]
    assert a.provisional(bolt) == 0


def test_no_inventory_info_needs_review(a: A) -> None:
    """在庫を管理しない会社、在庫の行が無い在庫品は「在庫情報なし」で止まり、引き当てない。"""
    bolt = a.product("六角ボルト", on_hand=100)
    unknown = a.product("在庫の行が無い品番")  # inventory の行なし
    made = a.product("特注金具", kind="make_to_order", lead_time_days=3)

    order = a.order((bolt, 1), (unknown, 1), (made, 1))
    assert a.run(order) == "committed"
    state = a.state(order)
    assert (state.stage, state.status) == ("allocation", "needs_review")
    assert state.review_reasons == [no_inventory(2)]
    assert [r.line_no for r in a.allocations(order)] == [1]

    a.manage_inventory(False)
    other = a.order((bolt, 1), (unknown, 1), (made, 1))
    assert a.run(other) == "committed"
    state = a.state(other)
    assert (state.stage, state.status) == ("allocation", "needs_review")
    assert state.review_reasons == [no_inventory(1), no_inventory(2)]
    assert a.allocations(other) == []
    # 受注生産品は在庫を見ないので、在庫を管理しない会社でも納期の案を出す
    assert [ln.reply_date for ln in a.lines(other)] == [None, None, date(2026, 12, 9)]


def test_missing_product_and_quantity(a: A) -> None:
    bolt = a.product("六角ボルト", on_hand=100)
    made = a.product("特注金具", kind="make_to_order", lead_time_days=3)
    order = a.order((None, 5), (bolt, None), (bolt, 3), (made, None))

    assert a.run(order) == "committed"

    state = a.state(order)
    assert (state.stage, state.status) == ("allocation", "needs_review")
    # 品番があって数量の無い行は、黙って通さずに止める（引き当てず、結果も書かない）
    assert state.review_reasons == [
        "1行目の品番が決まっていません。品番を選んでください。",
        "2行目の数量がありません。数量を入れてください。",
        "4行目の数量がありません。数量を入れてください。",
    ]
    assert [(r.line_no, r.quantity) for r in a.allocations(order)] == [(3, 3)]
    assert outcomes(a, order) == ["no_product", None, "allocated", None]
    assert [ln.reply_date for ln in a.lines(order)] == [None, None, NEXT_BUSINESS_DAY, None]


def outcomes(a: A, order_id: UUID) -> list[str | None]:
    return [ln.allocation_outcome for ln in a.lines(order_id)]


def test_allocation_outcome_is_written_for_every_line(a: A) -> None:
    """在庫係は明細ごとの結果を `allocation_outcome` に書く（画面が回答納期の欄を出すのに使う）。"""
    enough = a.product("六角ボルト", on_hand=100)
    short = a.product("六角ナット", on_hand=1)
    unknown = a.product("在庫の行が無い品番")
    in_time = a.product("特注金具", kind="make_to_order", lead_time_days=3)  # 12/9
    late = a.product("特注シャフト", kind="make_to_order", lead_time_days=5)  # 12/11
    no_lead = a.product("リード未登録", kind="make_to_order")
    order = a.order(
        (enough, 10),
        (short, 5),
        (unknown, 1),
        (in_time, 1),
        (late, 1),
        (no_lead, 1),
        (None, 1),
        (enough, None),  # 数量の無い行は止める（結果は書かない）
        requested_date=date(2026, 12, 10),
    )

    assert a.run(order) == "committed"

    assert outcomes(a, order) == [
        "allocated",
        "short",
        "no_inventory_info",
        "make_to_order",
        "too_late",
        "no_lead_time",
        "no_product",
        None,
    ]


def test_allocation_outcome_without_inventory_management_is_no_inventory_info(a: A) -> None:
    bolt = a.product("六角ボルト", on_hand=100)  # 在庫の行はあるが、在庫を管理しない会社
    a.manage_inventory(False)
    order = a.order((bolt, 1))

    assert a.run(order) == "committed"

    assert outcomes(a, order) == ["no_inventory_info"]
    assert a.allocations(order) == []


def test_allocation_outcome_is_rewritten_on_rerun(a: A) -> None:
    bolt = a.product("六角ボルト", on_hand=10)
    order = a.order((bolt, 20))
    assert a.run(order) == "committed"
    assert outcomes(a, order) == ["short"]

    with a.db.begin() as c:
        c.execute(text("UPDATE inventory SET on_hand = 50 WHERE product_id = :p"), {"p": bolt})
    a.requeue(order)
    assert a.run(order) == "committed"

    assert outcomes(a, order) == ["allocated"]


# ---- 受注生産品 ----


def test_make_to_order_proposes_date_by_business_days(a: A) -> None:
    made = a.product("特注金具", kind="make_to_order", lead_time_days=5)
    # 受信日 12/4（金・日本時間）+ 5 営業日 = 12/11（金）
    order = a.order((made, 1000), requested_date=date(2026, 12, 11))

    assert a.run(order) == "committed"

    state = a.state(order)
    assert (state.stage, state.status, state.review_reasons) == ("reply", "queued", [])
    assert a.lines(order)[0].reply_date == date(2026, 12, 11)
    assert a.allocations(order) == []  # 受注生産品は引き当てない


def test_make_to_order_too_late_needs_review(a: A) -> None:
    made = a.product("特注金具", kind="make_to_order", lead_time_days=5)
    no_lead = a.product("リード未登録", kind="make_to_order")
    order = a.order((made, 1), (no_lead, 1), requested_date=date(2026, 12, 10))

    assert a.run(order) == "committed"

    state = a.state(order)
    assert (state.stage, state.status) == ("allocation", "needs_review")
    assert state.review_reasons == [
        "1行目は製作日数を足すと希望納期に間に合いません（最短 2026年12月11日）。"
        "回答納期を決めてください。",
        "2行目は製作日数が品番マスタにありません。回答納期を決めてください。",
    ]
    # 間に合わなくても、最短の日を案として入れておく
    assert [ln.reply_date for ln in a.lines(order)] == [date(2026, 12, 11), None]


# ---- 同時・やり直し ----


def _wait_for_lock_waiters(operator_engine: Engine, n: int) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with operator_engine.connect() as c:
            # テストは1つずつ動くので、ロック待ちの接続はこのテストの書き込みだけ
            waiting = c.execute(
                text("SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted")
            ).scalar_one()
        if waiting >= n:
            return
        time.sleep(0.01)
    raise AssertionError(f"{n} lock waiters did not appear")


def test_concurrent_allocations_never_overdraw(a: A, operator_engine: Engine) -> None:
    """同じ在庫品を2つの注文が同時に書き込んでも、合計は在庫数を超えない。後の注文は確認待ち。

    品番の行を先に FOR UPDATE で押さえておくと、仮引当の INSERT は外部キーの確かめ（品番の行の
    FOR KEY SHARE）で待つ。在庫の行をロックする実装なら、1つ目は INSERT で、2つ目は在庫の行の
    ロックで待つ。ロックしない実装なら、2つとも引当できる数を読んだ後の INSERT で待ち、放すと
    どちらも引き当てて在庫数を超える（このテストが落ちる）。
    """
    bolt = a.product("六角ボルト", on_hand=10)
    first, second = a.order((bolt, 6)), a.order((bolt, 6))
    contexts = [a.claim(first), a.claim(second)]
    results: dict[UUID, object] = {}

    def commit_in_own_session(ctx: StageContext) -> None:
        try:
            results[ctx.order_id] = a.commit(ctx)
        except Exception as e:  # pragma: no cover - 失敗はアサーションで見せる
            results[ctx.order_id] = e

    with operator_engine.begin() as holder:
        holder.execute(text("SELECT id FROM products WHERE id = :p FOR UPDATE"), {"p": bolt})
        threads = [threading.Thread(target=commit_in_own_session, args=(c,)) for c in contexts]
        for t in threads:
            t.start()
        _wait_for_lock_waiters(operator_engine, 2)
    for t in threads:
        t.join(timeout=10)

    assert results == {first: "committed", second: "committed"}
    assert a.provisional(bolt) <= 10
    allocated = {o: len(a.allocations(o)) for o in (first, second)}
    assert sorted(allocated.values()) == [0, 1]
    statuses = sorted(a.state(o).status for o in (first, second))
    assert statuses == ["needs_review", "queued"]
    loser = first if allocated[first] == 0 else second
    assert a.state(loser).review_reasons == [
        "1行目の六角ボルトは在庫が足りません（必要 6、引当できる数 4）。回答納期を決めてください。"
    ]


def test_rerun_does_not_double_allocate(a: A) -> None:
    bolt = a.product("六角ボルト", on_hand=10)
    order = a.order((bolt, 8))
    assert a.run(order) == "committed"

    a.requeue(order)
    assert a.run(order) == "committed"  # 前の仮引当を戻してから引き当て直す（8 + 8 > 10 でも通る）

    assert a.state(order).status == "queued"
    assert [r.quantity for r in a.allocations(order)] == [8]
    every = a.allocations(order, active_only=False)
    assert len(every) == 2
    assert sum(1 for r in every if r.cleared_at is not None) == 1
    assert a.provisional(bolt) == 8


def test_human_reply_date_is_kept(a: A) -> None:
    """人が入れた回答納期は在庫係が上書きしない。在庫係が入れた回答納期は、やり直しで決め直す。"""
    bolt = a.product("六角ボルト", on_hand=100)
    made = a.product("特注金具", kind="make_to_order", lead_time_days=5)
    nut = a.product("六角ナット", on_hand=100)
    order = a.order((bolt, 10), (made, 1), (nut, 1000), requested_date=date(2026, 12, 15))
    assert a.run(order) == "committed"
    assert a.state(order).status == "needs_review"  # 3行目が足りない
    assert [ln.reply_date for ln in a.lines(order)] == [
        date(2026, 12, 15),  # 希望納期
        date(2026, 12, 11),  # 製作日数からの案
        None,
    ]

    # 人が希望納期を変え、2行目に回答納期を入れ、3行目の数量を減らして回答納期を入れて承認
    # → 在庫からやり直す
    outcome = a.approve(
        order,
        ApproveRequest(
            version=a.state(order).version,
            header_edit=HeaderEdit(requested_date=date(2026, 12, 18)),
            line_edits=[
                LineEdit(line_no=2, reply_date=date(2026, 12, 25)),
                LineEdit(line_no=3, quantity=100, reply_date=date(2026, 12, 21)),
            ],
        ),
    )
    assert outcome == "resumed"
    assert a.run(order) == "committed"

    assert a.state(order).status == "queued"
    assert [ln.reply_date for ln in a.lines(order)] == [
        date(2026, 12, 18),  # 在庫係が入れた回答納期は、新しい希望納期で決め直す
        date(2026, 12, 25),  # 人が入れた回答納期（製作日数の案より優先）
        date(2026, 12, 21),  # 人が入れた回答納期（希望納期より優先）
    ]
    assert [(r.line_no, r.quantity) for r in a.allocations(order)] == [(1, 10), (3, 100)]


def test_same_product_on_two_lines_counts_the_first_line(a: A) -> None:
    bolt = a.product("六角ボルト", on_hand=10)
    order = a.order((bolt, 6), (bolt, 6))

    assert a.run(order) == "committed"

    assert [(r.line_no, r.quantity) for r in a.allocations(order)] == [(1, 6)]
    assert a.state(order).review_reasons == [
        "2行目の六角ボルトは在庫が足りません（必要 6、引当できる数 4）。回答納期を決めてください。"
    ]
    assert a.provisional(bolt) == 6


def test_product_chosen_at_allocation_stop_is_allocated(a: A) -> None:
    """在庫係が「品番が決まっていません」で止めた明細に人が品番を選ぶと、在庫係からやり直す。"""
    bolt = a.product("六角ボルト", on_hand=10)
    nut = a.product("六角ナット", on_hand=2)
    enough, short = a.order((None, 5)), a.order((None, 5))
    for order in (enough, short):
        assert a.run(order) == "committed"
        assert a.state(order).review_reasons == [
            "1行目の品番が決まっていません。品番を選んでください。"
        ]

    for order, product in ((enough, bolt), (short, nut)):
        outcome = a.approve(
            order,
            ApproveRequest(
                version=a.state(order).version,
                line_edits=[LineEdit(line_no=1, product_id=product)],
            ),
        )
        assert outcome == "resumed"
        assert (a.state(order).stage, a.state(order).status) == ("allocation", "queued")
        assert a.run(order) == "committed"

    assert a.state(enough).status == "queued"
    assert [(r.line_no, r.product_id, r.quantity) for r in a.allocations(enough)] == [(1, bolt, 5)]
    assert a.state(short).review_reasons == [
        "1行目の六角ナットは在庫が足りません（必要 5、引当できる数 2）。回答納期を決めてください。"
    ]
    assert a.allocations(short) == []


def test_locked_reply_date_changes_the_reason(a: A) -> None:
    """人が回答納期を入れてある明細が足りない・間に合わないときは、その日でよいかを確かめてもらう。"""
    bolt = a.product("六角ボルト", on_hand=1)
    made = a.product("特注金具", kind="make_to_order", lead_time_days=5)
    order = a.order(
        (bolt, 5, date(2026, 12, 21)),
        (made, 1, date(2026, 12, 24)),
        requested_date=date(2026, 12, 10),
    )

    assert a.run(order) == "committed"

    assert a.state(order).review_reasons == [
        "1行目の六角ボルトは在庫が足りません（必要 5、引当できる数 1）。"
        "入力済みの回答納期（2026年12月21日）でよいか確かめてください。",
        "2行目は製作日数を足すと希望納期に間に合いません（最短 2026年12月11日）。"
        "入力済みの回答納期（2026年12月24日）でよいか確かめてください。",
    ]
    assert [ln.reply_date for ln in a.lines(order)] == [date(2026, 12, 21), date(2026, 12, 24)]
    assert a.allocations(order) == []


def test_cleared_reply_date_returns_to_the_clerks_proposal(a: A) -> None:
    made = a.product("特注金具", kind="make_to_order", lead_time_days=5)
    order = a.order((made, 1, date(2026, 12, 24)), requested_date=date(2026, 12, 20))
    assert a.run(order) == "committed"
    assert a.lines(order)[0].reply_date == date(2026, 12, 24)  # 人の回答納期のまま

    # 最終承認待ちで、人が回答納期を消し、数量を直して承認 → 在庫からやり直す
    a.awaiting(order)
    outcome = a.approve(
        order,
        ApproveRequest(
            version=a.state(order).version,
            line_edits=[LineEdit(line_no=1, quantity=2, reply_date=None)],
        ),
    )
    assert outcome == "recomputing"
    assert a.run(order) == "committed"

    [line] = a.lines(order)
    assert (line.reply_date, line.reply_date_locked) == (date(2026, 12, 11), False)  # 案に戻る
