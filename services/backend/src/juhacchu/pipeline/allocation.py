"""在庫係（設計書7.1・7.3・7.4・11.5）: 在庫品を仮に引き当て、回答納期の案を出す。AI は使わない。

handler は何も読まず、すべてを書き込みのトランザクションの中（`persist`）で行う。引当できる数は
ロックの中でしか決まらないため（7.4: 在庫係だけは行ロックを使ってよい）。

1. この注文の有効な仮引当をすべて戻す（`cleared_at`。何度実行しても同じ結果にするため）。
2. 在庫品の品番の `inventory` の行を、品番IDの順にまとめて `FOR UPDATE` でロックする（同時に
   動く在庫係どうしがデッドロックしない順）。ロックを取った後の新しい文で、有効な仮引当の合計を
   数える（READ COMMITTED なので、先にロックを持っていた書き込みが確定した仮引当も見える）。
   引当できる数 = 在庫数 − 有効な仮引当の合計。仮引当の合計は別の列に持たない（8.1）。
3. 明細ごとに（行番号の順）:
   - 在庫品: 引当できる数が数量以上なら `allocations` に1行入れる。足りなければ引き当てずに
     止める（入荷予定は見ない）。在庫を管理しない会社・在庫の行が無い品番は「在庫情報なし」で
     止める。
   - 受注生産品: 受信日（日本時間）+ 製作日数（営業日）を回答納期の案にし、希望納期に
     間に合わなければ止める。
   - 品番があって数量の無い明細は、引き当てずに止める（結果は書かない）。
   明細ごとの結果を `allocation_outcome` に書く（画面は、これで回答納期の欄を出し分ける）。

回答納期: 人が承認で入れた回答納期（`reply_date_locked`）はそのまま残す。それ以外は在庫係が
毎回決め直す（引き当てた在庫品は、希望納期と受信日の翌営業日の遅いほう。希望納期が無ければ
翌営業日。受注生産品は案の日。止めた在庫品は空にして、人が決める）。人の回答納期がある明細が足りない・間に合わないときは、
その日でよいかを確かめてもらう文にする。
"""

from collections.abc import Collection, Sequence
from datetime import date, datetime
from typing import TYPE_CHECKING
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from juhacchu.db.models import Allocation, Document, Inventory, Order, OrderLine, Product
from juhacchu.pipeline.business_days import add_business_days
from juhacchu.pipeline.handlers import StageContext, StageHandler, StageResult
from juhacchu.tenants.settings import load_settings

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps

TOKYO = ZoneInfo("Asia/Tokyo")


def no_product(line_no: int) -> str:
    return f"{line_no}行目の品番が決まっていません。品番を選んでください。"


def no_quantity(line_no: int) -> str:
    return f"{line_no}行目の数量がありません。数量を入れてください。"


def no_inventory(line_no: int) -> str:
    return f"{line_no}行目は在庫情報がありません。回答納期を決めてください。"


def _ask(entered: date | None) -> str:
    """止まった理由の2文目。人の回答納期があれば、その日でよいかを確かめてもらう。"""
    if entered is None:
        return "回答納期を決めてください。"
    return f"入力済みの回答納期（{_date(entered)}）でよいか確かめてください。"


def shortage(
    line_no: int, name: str, needed: int, available: int, entered: date | None = None
) -> str:
    return (
        f"{line_no}行目の{name}は在庫が足りません（必要 {needed:,}、引当できる数 {available:,}）。"
        + _ask(entered)
    )


def too_late(line_no: int, earliest: date, entered: date | None = None) -> str:
    return (
        f"{line_no}行目は製作日数を足すと希望納期に間に合いません（最短 {_date(earliest)}）。"
        + _ask(entered)
    )


def no_lead_time(line_no: int) -> str:
    return f"{line_no}行目は製作日数が品番マスタにありません。回答納期を決めてください。"


def _date(d: date) -> str:
    return f"{d.year}年{d.month}月{d.day}日"


def release_allocations(
    session: Session, order_id: UUID, now: datetime, *, line_ids: Collection[UUID] | None = None
) -> None:
    """注文（`line_ids` があればその明細だけ）の有効な仮引当を戻す。行は消さない（DELETE なし）。

    戻した明細の在庫係の結果（`allocation_outcome`）も消す（差し戻した注文や直した明細を
    「足りない」などと見せない。在庫係がやり直すときに書き直す）。
    呼び出し元は注文の行をロックしておくこと（同じ注文の在庫係と重ならないように）。
    """
    stmt = update(Allocation).where(
        Allocation.order_id == order_id, Allocation.cleared_at.is_(None)
    )
    lines = update(OrderLine).where(OrderLine.order_id == order_id)
    if line_ids is not None:
        stmt = stmt.where(Allocation.order_line_id.in_(line_ids))
        lines = lines.where(OrderLine.id.in_(line_ids))
    session.execute(stmt.values(cleared_at=now))
    session.execute(
        lines.values(allocation_outcome=None).execution_options(synchronize_session="fetch")
    )


def _lock_available(
    session: Session, tenant_id: UUID, product_ids: Sequence[UUID]
) -> dict[UUID, int]:
    """在庫の行を品番IDの順にロックし、品番ごとの引当できる数を返す（在庫の行が無い品番は載せない）。"""
    if not product_ids:
        return {}
    on_hand: dict[UUID, int] = {
        pid: q
        for pid, q in session.execute(
            select(Inventory.product_id, Inventory.on_hand)
            .where(Inventory.tenant_id == tenant_id, Inventory.product_id.in_(product_ids))
            .order_by(Inventory.product_id)
            .with_for_update()
        )
    }
    if not on_hand:
        return {}
    # ロックを取った後の新しい文で数える（ほかの在庫係が確定した仮引当も見える）
    used: dict[UUID, int] = {
        pid: int(q)
        for pid, q in session.execute(
            select(Allocation.product_id, func.sum(Allocation.quantity))
            .where(Allocation.product_id.in_(list(on_hand)), Allocation.cleared_at.is_(None))
            .group_by(Allocation.product_id)
        )
    }
    return {pid: q - used.get(pid, 0) for pid, q in on_hand.items()}


def _allocate(
    session: Session, order: Order, now: datetime, output: dict[str, object]
) -> list[str]:
    release_allocations(session, order.id, now)
    manage_inventory = load_settings(session, order.tenant_id).manage_inventory
    received_at = session.scalar(
        select(Document.received_at).where(Document.id == order.document_id)
    )
    if received_at is None:
        raise LookupError(f"document {order.document_id} not found")
    received = received_at.astimezone(TOKYO).date()
    lines = list(
        session.scalars(
            select(OrderLine).where(OrderLine.order_id == order.id).order_by(OrderLine.line_no)
        )
    )
    product_ids = {ln.product_id for ln in lines if ln.product_id is not None}
    products = {
        p.id: p for p in session.scalars(select(Product).where(Product.id.in_(product_ids)))
    }
    stock_ids = sorted(
        pid for pid in product_ids if manage_inventory and products[pid].kind == "stock"
    )
    available = _lock_available(session, order.tenant_id, stock_ids)

    reasons: list[str] = []
    out_lines: list[dict[str, object]] = []
    for line in lines:
        line.allocation_outcome = None
        if line.product_id is None:
            reasons.append(no_product(line.line_no))
            line.allocation_outcome = "no_product"
            continue
        quantity = line.quantity
        if quantity is None:  # 黙って通さない（結果は書かない。人が数量を入れて再開する）
            reasons.append(no_quantity(line.line_no))
            continue
        product = products[line.product_id]
        entered = line.reply_date if line.reply_date_locked else None  # 人が入れた回答納期
        proposal: date | None = None
        allocated: int | None = None
        before = available.get(product.id)
        if product.kind == "stock":
            if before is None:  # 在庫を管理しない会社、または在庫の行が無い品番
                reasons.append(no_inventory(line.line_no))
                line.allocation_outcome = "no_inventory_info"
            elif before >= quantity:
                session.add(
                    Allocation(
                        tenant_id=order.tenant_id,
                        order_id=order.id,
                        order_line_id=line.id,
                        product_id=product.id,
                        quantity=quantity,
                        created_at=now,
                    )
                )
                available[product.id] = before - quantity
                allocated = quantity
                # 希望納期。ただし受信日の翌営業日より前にはしない
                earliest_date = add_business_days(received, 1)
                proposal = max(order.requested_date or earliest_date, earliest_date)
                line.allocation_outcome = "allocated"
            else:
                reasons.append(
                    shortage(line.line_no, product.name, quantity, max(before, 0), entered)
                )
                line.allocation_outcome = "short"
        elif product.lead_time_days is None:
            reasons.append(no_lead_time(line.line_no))
            line.allocation_outcome = "no_lead_time"
        else:
            proposal = add_business_days(received, product.lead_time_days)
            if order.requested_date is not None and proposal > order.requested_date:
                reasons.append(too_late(line.line_no, proposal, entered))
                line.allocation_outcome = "too_late"
            else:
                line.allocation_outcome = "make_to_order"
        if entered is None:
            line.reply_date = proposal
        out_lines.append(
            {
                "line_no": line.line_no,
                "kind": product.kind,
                "allocated": allocated,
                "available": before,
                "reply_date": line.reply_date.isoformat() if line.reply_date else None,
            }
        )
    session.flush()
    output["manage_inventory"] = manage_inventory
    output["received_date"] = received.isoformat()
    output["lines"] = out_lines
    return reasons


def allocation_handler(deps: "WorkerDeps") -> StageHandler:
    def handle(ctx: StageContext) -> StageResult:
        # runner は persist の後で output を stage_runs に写すので、persist が書いた中身も残る
        output: dict[str, object] = {}

        def persist(session: Session, order: Order) -> list[str]:
            return _allocate(session, order, deps.clock.now(), output)

        return StageResult(output=output, review_reasons=[], progress_text=None, persist=persist)

    return handle
