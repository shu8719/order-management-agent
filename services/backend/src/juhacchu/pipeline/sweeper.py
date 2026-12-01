"""見回り（設計書7.4）。Cloud Scheduler が1分ごとに worker の `POST /internal/sweep` を呼ぶ。

会社ごとに（`list_tenant_ids` で列挙し、会社ごとに `tenant_session` を開く。RLS は迂回しない）:
1. outbox の未送信の行を送り直す。
2. 引継ぎの期限を過ぎた `processing` の注文について、その段階の task を
   「試行番号 = 最新 + 1」で outbox に足してから送る。注文そのものは変えない（引き継ぐのは
   配信を受けた worker の `claim`）。試行が上限に達した注文は、登録し直さずに `failed` にする。
3. `updated_at` から `STALE_QUEUED_SECONDS` を過ぎても `queued` のままの注文（Cloud Tasks が
   一度も受け取られないまま再試行を使い切ってタスクを捨てた。worker の障害・429・DB の保守
   など）について、その段階の task を、使い済みのタスク名と重ならない新しい試行番号で足して
   送る。捨てられたタスクの名前はしばらく使えず、同じ名前の登録は AlreadyExists（成功扱い）で
   何も起きないため。登録し直したら `updated_at` を今にし、次の登録し直しはさらに
   `STALE_QUEUED_SECONDS` 後にする（版は進めない。表示は変わらない）。番号が上限に達した
   注文は `failed` にする。

期限切れの登録し直しの試行番号は `runner.next_attempt` で決める。見回りが同じ注文を何度
登録し直しても、受け取られない限りタスク名は同じなので、Cloud Tasks 側で1つにまとまる。
古い `queued` の登録し直しだけは、最後のタスクが捨てられたとみなして必ず新しい番号にする。
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Engine, select

from juhacchu.db.engine import list_tenant_ids, tenant_session
from juhacchu.db.models import Order
from juhacchu.pipeline.outbox import add_outbox, dispatch_outbox
from juhacchu.pipeline.runner import (
    MAX_STAGE_ATTEMPTS,
    fail_over_cap,
    max_attempt,
    max_task_attempt,
    next_attempt,
)
from juhacchu.pipeline.stages import Stage

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps

logger = logging.getLogger(__name__)

# Cloud Tasks の再試行（最大5回、間隔 10s→…→最大300s）は約150秒で尽きる。十分に長く取る。
STALE_QUEUED_SECONDS = 600


@dataclass(frozen=True)
class SweepReport:
    dispatched: int
    requeued: int


def _requeue_expired(engine: Engine, tenant_id: UUID, now: datetime) -> tuple[int, int]:
    """期限切れの `processing` と古い `queued` を登録し直す。(登録し直した数, failed にした数)。"""
    requeued = failed = 0
    with tenant_session(engine, tenant_id) as session:
        # 今ちょうど worker が受け取り・書き込み中の注文は飛ばす（次の見回りで見る）
        orders = session.execute(
            select(Order)
            .where(Order.status == "processing", Order.lease_until < now)
            .with_for_update(skip_locked=True)
        ).scalars()
        for order in orders:
            stage = Stage(order.stage)
            latest = max_attempt(session, order.id, stage)
            if latest >= MAX_STAGE_ATTEMPTS:
                fail_over_cap(session, order, now)
                failed += 1
                continue
            add_outbox(
                session,
                tenant_id=tenant_id,
                kind="task",
                order_id=order.id,
                stage=stage,
                attempt=next_attempt(session, order.id, stage),
                payload={},
            )
            requeued += 1
        stale = session.execute(
            select(Order)
            .where(
                Order.status == "queued",
                Order.updated_at < now - timedelta(seconds=STALE_QUEUED_SECONDS),
            )
            .with_for_update(skip_locked=True)
        ).scalars()
        for order in stale:
            stage = Stage(order.stage)
            # 最後に登録したタスクは捨てられたとみなし、使い済みのどの番号とも違う番号にする
            used = max(
                max_attempt(session, order.id, stage), max_task_attempt(session, order.id, stage)
            )
            attempt = used + 1
            if attempt > MAX_STAGE_ATTEMPTS:
                fail_over_cap(session, order, now, attempt=used)
                failed += 1
                continue
            add_outbox(
                session,
                tenant_id=tenant_id,
                kind="task",
                order_id=order.id,
                stage=stage,
                attempt=attempt,
                payload={},
            )
            order.updated_at = now
            requeued += 1
    return requeued, failed


def sweep(deps: "WorkerDeps", now: datetime) -> SweepReport:
    engine = deps.engine
    if engine is None:
        raise RuntimeError("worker has no database engine")
    dispatched = requeued = 0
    for tenant_id in list_tenant_ids(engine):
        # 送信と登録し直しは別々に守る。1社の失敗でほかの会社を止めず、送信の失敗（壊れた行・
        # 送り先の障害）で期限切れの登録し直しを止めない（登録し直した行は outbox に残る）。
        try:
            dispatched += dispatch_outbox(engine, deps.tasks, deps.summaries, tenant_id=tenant_id)
        except Exception:
            logger.exception("sweep: outbox dispatch failed for tenant %s", tenant_id)
        try:
            added, failed = _requeue_expired(engine, tenant_id, now)
        except Exception:
            logger.exception("sweep: requeue failed for tenant %s", tenant_id)
            continue
        requeued += added
        if added or failed:
            try:
                dispatched += dispatch_outbox(
                    engine, deps.tasks, deps.summaries, tenant_id=tenant_id
                )
            except Exception:
                logger.exception("sweep: outbox dispatch failed for tenant %s", tenant_id)
    return SweepReport(dispatched=dispatched, requeued=requeued)
