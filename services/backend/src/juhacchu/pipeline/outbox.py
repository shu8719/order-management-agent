"""送信待ちの行（outbox）の書き込みと送信（設計書7.4）。

Cloud Tasks・Firestore への送信は DB のトランザクションに入らない。そこで送るものは、状態を
変えるのと同じトランザクションで outbox に書き、`dispatch_outbox` が後から送って送信済みにする。

送信は「未送信の行を読む（短いトランザクション）→ 送る（トランザクションの外）→ 送信済み・
失敗を書く（短いトランザクション）」の3つに分ける。行はロックしないので、同じ行を2つの送信
（段階の直後の送信と見回り）が同時に送ることがある。どの送り先も同じ行の再送は冪等にしてある
（task はタスク名で1つにまとまる、要約は注文IDの文書を上書き、活動は outbox の行IDの文書を上書き）。
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from juhacchu.contract.firestore_docs import ActivityDoc, OrderSummaryDoc
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Document, Order, Outbox
from juhacchu.ports import SummaryStore, TaskQueue

logger = logging.getLogger(__name__)

Kind = Literal["task", "summary", "activity"]
KINDS: tuple[Kind, ...] = ("task", "summary", "activity")


def add_outbox(
    session: Session,
    *,
    tenant_id: UUID,
    kind: Kind,
    order_id: UUID,
    stage: str | None,
    attempt: int | None,
    payload: dict[str, object],
) -> None:
    """送信待ちの行を、呼び出し元と同じトランザクションで書く。"""
    task_name = f"{order_id}-{stage}-{attempt}" if kind == "task" else None
    session.add(
        Outbox(
            tenant_id=tenant_id,
            kind=kind,
            order_id=order_id,
            stage=stage,
            attempt=attempt,
            task_name=task_name,
            payload=payload,
        )
    )


@dataclass(frozen=True)
class _Message:
    row_id: UUID
    kind: str
    order_id: UUID
    send: Callable[[], None]


# ---- 表示用の文書（段1の仮の作り方） ----
# 次の区切り（Task 11）で、outbox の payload に書き込み時点の文書を入れるようにする。そのときは
# 下の2つを `OrderSummaryDoc.model_validate(row.payload)` / `ActivityDoc.model_validate(...)` に
# 置き換えるだけでよい（送る順番・失敗の扱いは変わらない）。それまでは、要約は今の注文の行から、
# 活動は行の event から最小限の文書を作る。


def _summary_doc(order: Order, document: Document) -> OrderSummaryDoc:
    return OrderSummaryDoc.model_validate(
        {
            "receiptNo": order.receipt_no,
            "customerName": None,
            "receivedAt": document.received_at,
            "source": document.source,
            "lineCount": 0,
            "amount": None,
            "stage": order.stage,
            "status": order.status,
            "progressText": None,
            "reviewReason": order.review_reasons[0] if order.review_reasons else None,
            "updatedAt": order.updated_at,
            "batchApprovable": False,
        }
    )


def _activity_doc(row: Outbox, order: Order) -> ActivityDoc:
    event = str(row.payload.get("event", ""))
    return ActivityDoc(
        at=row.created_at,
        agentId=row.stage or "intake",
        orderId=str(row.order_id),
        message=f"#{order.receipt_no} {event}",
    )


def _message(
    row: Outbox,
    found: tuple[Order, Document] | None,
    queue: TaskQueue,
    summaries: SummaryStore,
) -> _Message:
    """1行分の送信を用意する。文書は `send()` の中で作る。

    文書が作れない行（payload が壊れている等）も、送信の失敗と同じくその行だけの失敗にし、
    ほかの行（特に task）を止めないため。
    """
    tenant_id, order_id = row.tenant_id, row.order_id

    def context() -> tuple[Order, Document]:
        if found is None:
            raise LookupError(f"order {order_id} not found for outbox row {row.id}")
        return found

    if row.kind == "task":
        task_name, stage = row.task_name, row.stage
        url_path = f"/internal/tasks/{stage}"
        body: dict[str, object] = {
            **row.payload,
            "tenant_id": str(tenant_id),
            "order_id": str(order_id),
            "stage": stage,
        }

        def send() -> None:
            if task_name is None or stage is None:
                raise ValueError(f"task row {row.id} has no task_name or stage")
            queue.enqueue(task_name=task_name, url_path=url_path, payload=body)

    elif row.kind == "summary":

        def send() -> None:
            summaries.put_order_summary(tenant_id, order_id, _summary_doc(*context()))

    else:

        def send() -> None:
            activity = _activity_doc(row, context()[0])
            summaries.add_activity(tenant_id, row.id, activity)

    return _Message(row.id, row.kind, order_id, send)


def _load(
    engine: Engine,
    queue: TaskQueue,
    summaries: SummaryStore,
    tenant_id: UUID,
    order_id: UUID | None,
    limit: int,
) -> list[_Message]:
    """未送信の行を、種類ごとに古い順に `limit` 件まで読む（種類ごとに独立して進めるため）。"""
    with tenant_session(engine, tenant_id) as session:
        rows: list[Outbox] = []
        for kind in KINDS:
            q = select(Outbox).where(Outbox.sent_at.is_(None), Outbox.kind == kind)
            if order_id is not None:
                q = q.where(Outbox.order_id == order_id)
            q = q.order_by(Outbox.created_at, Outbox.id).limit(limit)
            rows.extend(session.execute(q).scalars())
        order_ids = {r.order_id for r in rows}
        found = session.execute(
            select(Order, Document)
            .join(Document, Document.id == Order.document_id)
            .where(Order.id.in_(order_ids))
        ).all()
        context = {order.id: (order, document) for order, document in found}
        return [_message(r, context.get(r.order_id), queue, summaries) for r in rows]


def dispatch_outbox(
    engine: Engine,
    queue: TaskQueue,
    summaries: SummaryStore,
    *,
    tenant_id: UUID,
    order_id: UUID | None = None,
    limit: int = 100,
) -> int:
    """未送信の行を古い順に送り、送れた行を送信済みにする。送れた行の数を返す。

    送れなかった行（送り先の失敗のほか、文書が作れない行も）は `last_error` を書いて残し
    （次の見回りで送り直す）、次の行へ進む。
    同じ注文・同じ種類の後の行は、古い行が送れるまで送らない（古い要約が新しい要約を
    上書きしないため）。ほかの注文・ほかの種類は止めない。
    """
    messages = _load(engine, queue, summaries, tenant_id, order_id, limit)
    sent: list[UUID] = []
    errors: dict[UUID, str] = {}
    blocked: set[tuple[str, UUID]] = set()
    for m in messages:  # トランザクションの外
        key = (m.kind, m.order_id)
        if key in blocked:
            continue
        try:
            m.send()
        except Exception as e:
            logger.warning("outbox %s row %s not sent: %s", m.kind, m.row_id, e)
            errors[m.row_id] = f"{type(e).__name__}: {e}"
            blocked.add(key)
        else:
            sent.append(m.row_id)
    if sent or errors:
        with tenant_session(engine, tenant_id) as session:
            if sent:
                session.execute(
                    update(Outbox)
                    .where(Outbox.id.in_(sent), Outbox.sent_at.is_(None))
                    .values(sent_at=func.now())
                )
            for row_id, error in errors.items():
                session.execute(
                    update(Outbox)
                    .where(Outbox.id == row_id, Outbox.sent_at.is_(None))
                    .values(last_error=error)
                )
    return len(sent)
