from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from juhacchu.db.models import Outbox


def add_outbox(
    session: Session,
    *,
    tenant_id: UUID,
    kind: Literal["task", "summary", "activity"],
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
