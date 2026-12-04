"""注文一覧と注文の詳細の読み取り（設計書9章）。

DB だけを読む。ページ画像の署名付き URL は、呼び出し側がトランザクションを閉じた後で付ける
（`OrderDetailData.page_paths`）。
"""

import posixpath
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal, get_args
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from juhacchu.contract.api_schemas import (
    CustomerRef,
    LineStockOut,
    MatchCandidate,
    OrderCounts,
    OrderDetail,
    OrderLineOut,
    OrderSummaryOut,
    StageHistoryItem,
)
from juhacchu.contract.firestore_docs import Status
from juhacchu.db.models import (
    Allocation,
    Customer,
    Document,
    Inventory,
    Order,
    OrderLine,
    Product,
    ReplyDraft,
    StageRun,
)
from juhacchu.masters.service import incoming_by_product, provisional_sums
from juhacchu.pipeline.runner import attempt_floor
from juhacchu.pipeline.stages import Stage
from juhacchu.summaries.build import WORK_NAMES, build_order_summary

PAGE_SIZE = 20
JST = ZoneInfo("Asia/Tokyo")
ALL_STATUSES: tuple[str, ...] = get_args(Status)

# タブと status の対応（apps/web/src/app/shared/domain/order-tabs.ts と同じ）
TAB_STATUSES: dict[str, tuple[str, ...]] = {
    "processing": ("queued", "processing"),
    "review": ("needs_review", "awaiting_approval"),
    "confirmed": ("confirmed",),
    "rejected": ("rejected",),
    "failed": ("failed",),
}

_INT_MAX = 2**31 - 1
_RUN_STATUS: dict[str, Literal["processing", "succeeded", "failed"]] = {
    "committed": "succeeded",
    "failed": "failed",
}


class UnknownStatus(ValueError):
    pass


def parse_statuses(raw: str | None) -> list[str] | None:
    """カンマ区切りの status。知らない値は UnknownStatus。空なら絞り込まない。"""
    if raw is None or raw.strip() == "":
        return None
    values = [v.strip() for v in raw.split(",")]
    if any(v not in ALL_STATUSES for v in values):
        raise UnknownStatus(raw)
    return values


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# 期間の絞り込みで受け付ける日付（date_to + 1日 のあふれなど、ありえない日付は 422 にする）
MIN_DATE = date(2000, 1, 1)
MAX_DATE = date(2100, 12, 31)


class DateOutOfRange(ValueError):
    pass


def _text_match(term: str) -> ColumnElement[bool]:
    """検索語（注文番号・取引先・品名）。数字だけなら受付番号の完全一致も当てる。

    品名は、明細の読み取った品名と、照合で決まった品番の品名の両方を見る。どれも RLS で
    今の会社の行だけが見える。
    """
    pat = f"%{_like_escape(term)}%"
    by_customer = Order.customer_id.in_(
        select(Customer.id).where(Customer.name.ilike(pat, escape="\\"))
    )
    by_line = (
        select(OrderLine.id)
        .outerjoin(Product, OrderLine.product_id == Product.id)
        .where(
            OrderLine.order_id == Order.id,
            or_(OrderLine.raw_name.ilike(pat, escape="\\"), Product.name.ilike(pat, escape="\\")),
        )
        .exists()
    )
    conds: list[ColumnElement[bool]] = [
        by_customer,
        Order.order_number.ilike(pat, escape="\\"),
        by_line,
    ]
    if term.isascii() and term.isdigit() and int(term) <= _INT_MAX:
        conds.append(Order.receipt_no == int(term))
    return or_(*conds)


def _filters(
    date_from: date | None, date_to: date | None, q: str | None
) -> list[ColumnElement[bool]]:
    """status 以外の絞り込み。Order と Document を結合した問い合わせに当てる。"""
    for d in (date_from, date_to):
        if d is not None and not MIN_DATE <= d <= MAX_DATE:
            raise DateOutOfRange(d.isoformat())
    conds: list[ColumnElement[bool]] = []
    if date_from is not None:
        conds.append(Document.received_at >= datetime.combine(date_from, time.min, tzinfo=JST))
    if date_to is not None:
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=JST)
        conds.append(Document.received_at < end)
    term = (q or "").strip()
    if term:
        conds.append(_text_match(term))
    return conds


@dataclass(frozen=True)
class OrderPage:
    items: list[OrderSummaryOut]
    total: int
    counts: OrderCounts


def list_orders(
    session: Session,
    *,
    statuses: list[str] | None,
    date_from: date | None,
    date_to: date | None,
    q: str | None,
    page: int,
) -> OrderPage:
    base = _filters(date_from, date_to, q)
    join = Order.document_id == Document.id

    by_status = dict(
        session.execute(
            select(Order.status, func.count())
            .join(Document, join)
            .where(*base)
            .group_by(Order.status)
        ).all()
    )
    counts = OrderCounts(
        all=sum(by_status.values()),
        **{tab: sum(by_status.get(s, 0) for s in sts) for tab, sts in TAB_STATUSES.items()},
    )
    total = counts.all if statuses is None else sum(by_status.get(s, 0) for s in statuses)

    stmt = select(Order, Document).join(Document, join).where(*base)
    if statuses is not None:
        stmt = stmt.where(Order.status.in_(statuses))
    rows = session.execute(
        stmt.order_by(Document.received_at.desc(), Order.receipt_no.desc())
        .limit(PAGE_SIZE)
        .offset((page - 1) * PAGE_SIZE)
    ).all()
    items: list[OrderSummaryOut] = []
    for order, _document in rows:
        # Firestore に書く要約と同じ作り方（顧客名・件数・金額・進み具合・止まった理由）
        doc = build_order_summary(session, order, order.updated_at)
        items.append(
            OrderSummaryOut(
                id=order.id,
                receipt_no=doc.receiptNo,
                customer_name=doc.customerName,
                received_at=doc.receivedAt,
                source=doc.source,
                line_count=doc.lineCount,
                amount=doc.amount,
                stage=doc.stage,
                status=doc.status,
                progress_text=doc.progressText,
                review_reason=doc.reviewReason,
                updated_at=doc.updatedAt,
                batch_approvable=doc.batchApprovable,
                version=doc.version,
            )
        )
    return OrderPage(items=items, total=total, counts=counts)


@dataclass(frozen=True)
class OrderDetailData:
    detail: OrderDetail
    """`pages` の url は空。`page_paths[n-1]` を署名して埋める。"""
    page_paths: list[str]


def _failure_reason(session: Session, order: Order) -> str:
    stage = Stage(order.stage)
    floor = attempt_floor(order, stage)
    attempts = session.scalar(
        select(func.count()).where(
            StageRun.order_id == order.id,
            StageRun.stage == order.stage,
            StageRun.attempt > floor,
        )
    )
    return f"{WORK_NAMES[stage]}の処理に{max(attempts or 0, 1)}回失敗しました。再実行できます。"


def get_order_detail(session: Session, order_id: UUID, now: datetime) -> OrderDetailData | None:
    order = session.get(Order, order_id)
    if order is None:
        return None
    document = session.get(Document, order.document_id)
    if document is None:
        raise LookupError(f"document {order.document_id} of order {order.id} not found")
    customer = session.get(Customer, order.customer_id) if order.customer_id is not None else None
    line_rows = session.execute(
        select(OrderLine, Product)
        .outerjoin(Product, OrderLine.product_id == Product.id)
        .where(OrderLine.order_id == order.id)
        .order_by(OrderLine.line_no)
    ).all()
    # 明細ごとの有効な仮引当の数量（在庫係は1行に1件だけ入れる）
    allocated: dict[UUID, int] = {
        line_id: int(q)
        for line_id, q in session.execute(
            select(Allocation.order_line_id, func.sum(Allocation.quantity))
            .where(Allocation.order_id == order.id, Allocation.cleared_at.is_(None))
            .group_by(Allocation.order_line_id)
        )
    }
    # 在庫・仮引当・入荷予定は、明細の数によらず1回ずつまとめて読む
    wanted: set[UUID] = set()
    for ln, _p in line_rows:
        if ln.product_id is not None:
            wanted.add(ln.product_id)
        wanted.update(UUID(str(c["product_id"])) for c in ln.match_candidates)
    inventory = {
        i.product_id: i
        for i in session.scalars(select(Inventory).where(Inventory.product_id.in_(wanted)))
    }
    others = provisional_sums(session, list(wanted), exclude_order=order.id)
    incoming = incoming_by_product(session, now, list(wanted))

    def stock_of(p: Product | None) -> LineStockOut | None:
        inv = inventory.get(p.id) if p is not None and p.kind == "stock" else None
        if inv is None:
            return None
        return LineStockOut(
            on_hand=inv.on_hand,
            as_of=inv.as_of.astimezone(UTC),
            provisional_others=others.get(inv.product_id, 0),
            incoming=incoming.get(inv.product_id, []),
        )

    def candidates_of(ln: OrderLine) -> list[MatchCandidate]:
        out: list[MatchCandidate] = []
        for n, c in enumerate(ln.match_candidates):
            inv = inventory.get(UUID(str(c["product_id"])))
            out.append(
                MatchCandidate(
                    product_id=c["product_id"],
                    code=c["code"],
                    name=c["name"],
                    score=c["score"],
                    on_hand=inv.on_hand if inv is not None else None,
                    recommended=n == 0 and ln.product_id is None,
                )
            )
        return out

    lines = [
        OrderLineOut(
            line_no=ln.line_no,
            raw_name=ln.raw_name,
            raw_code=ln.raw_code,
            quantity=ln.quantity,
            unit=ln.unit,
            product_id=ln.product_id,
            product_code=p.code if p else None,
            product_name=p.name if p else None,
            product_locked=ln.product_locked,
            candidates=candidates_of(ln),
            confidence={k: float(v) for k, v in ln.confidence.items()},
            allocated_quantity=allocated.get(ln.id),
            stock=stock_of(p),
            reply_date=ln.reply_date,
            allocation_outcome=ln.allocation_outcome,  # pyright: ignore[reportArgumentType]  # DB の CHECK が保証
        )
        for ln, p in line_rows
    ]
    runs = session.scalars(
        select(StageRun)
        .where(StageRun.order_id == order.id, StageRun.outcome.is_distinct_from("discarded"))
        .order_by(StageRun.started_at, StageRun.attempt)
    ).all()
    history = [
        StageHistoryItem(
            stage=r.stage,  # pyright: ignore[reportArgumentType]  # DB の CHECK が保証
            attempt=r.attempt,
            status=_RUN_STATUS.get(r.outcome or "", "processing"),
            started_at=r.started_at,
            duration_ms=r.duration_ms,
        )
        for r in runs
    ]
    draft = session.scalar(select(ReplyDraft.body).where(ReplyDraft.order_id == order.id))
    detail = OrderDetail(
        id=order.id,
        receipt_no=order.receipt_no,
        version=order.version,
        received_at=document.received_at.astimezone(UTC),
        source=document.source,  # pyright: ignore[reportArgumentType]
        stage=order.stage,  # pyright: ignore[reportArgumentType]
        status=order.status,  # pyright: ignore[reportArgumentType]
        customer=CustomerRef(id=customer.id, name=customer.name) if customer else None,
        order_number=order.order_number,
        requested_date=order.requested_date,
        review_reasons=list(order.review_reasons),
        lines=lines,
        pages=[],
        header_confidence={k: float(v) for k, v in order.header_confidence.items()},
        reply_draft=draft,
        failure_reason=_failure_reason(session, order) if order.status == "failed" else None,
        stage_history=history,
    )
    base = posixpath.dirname(document.storage_path)
    return OrderDetailData(
        detail=detail,
        page_paths=[
            posixpath.join(base, "pages", f"{n}.png") for n in range(1, document.page_count + 1)
        ],
    )
