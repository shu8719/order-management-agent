"""送信待ちの行（outbox）の書き込みと送信（設計書7.4）。

Cloud Tasks・Firestore への送信は DB のトランザクションに入らない。そこで送るものは、状態を
変えるのと同じトランザクションで outbox に書き、`dispatch_outbox` が後から送って送信済みにする。

送信は「未送信の行を読む（短いトランザクション）→ 送る（トランザクションの外）→ 送信済み・
失敗を書く（短いトランザクション）」の3つに分ける。行はロックしないので、同じ行を2つの送信
（段階の直後の送信と見回り）が同時に送ることがある。どの送り先も同じ行の再送は冪等にしてある
（task はタスク名で1つにまとまる、要約は注文IDの文書を上書き、活動は outbox の行IDの文書を上書き）。
2つの送信が同じ注文の要約を前後して送っても、送り先は保存済みより古い版（`version`）では
上書きしないので、最後に残るのは新しい方になる。
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from juhacchu.contract.firestore_docs import ActivityDoc, OrderSummaryDoc
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Outbox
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


def _message(row: Outbox, queue: TaskQueue, summaries: SummaryStore) -> _Message:
    """1行分の送信を用意する。

    要約・活動の文書は、書き込み時点で payload に入れてある（`juhacchu.summaries.build`）。
    文書の検証は `send()` の中で行い、壊れた payload もその行だけの失敗にして、ほかの行
    （特に task）を止めない。
    """
    tenant_id, order_id = row.tenant_id, row.order_id
    payload = dict(row.payload)

    if row.kind == "task":
        task_name, stage = row.task_name, row.stage
        url_path = f"/internal/tasks/{stage}"
        body: dict[str, object] = {
            **payload,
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
            doc = OrderSummaryDoc.model_validate(payload)
            summaries.put_order_summary(tenant_id, order_id, doc)

    else:
        event_id = row.id  # イベントID = outbox の行ID（再送は同じ文書の上書き）

        def send() -> None:
            summaries.add_activity(tenant_id, event_id, ActivityDoc.model_validate(payload))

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
        return [_message(r, queue, summaries) for r in rows]


def dispatch_outbox(
    engine: Engine,
    queue: TaskQueue,
    summaries: SummaryStore,
    *,
    tenant_id: UUID,
    order_id: UUID | None = None,
    limit: int = 100,
    now: datetime | None = None,
) -> int:
    """未送信の行を古い順に送り、送れた行を送信済みにする。送れた行の数を返す。

    `now` を渡すと `sent_at` にその時刻を書く（`Clock` の時刻。見回りが送った時刻から古さを
    測るため）。渡さなければ DB の時刻。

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
                    .values(sent_at=func.now() if now is None else now)
                )
            for row_id, error in errors.items():
                session.execute(
                    update(Outbox)
                    .where(Outbox.id == row_id, Outbox.sent_at.is_(None))
                    .values(last_error=error)
                )
    return len(sent)
