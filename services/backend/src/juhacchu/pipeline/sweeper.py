"""見回り（設計書7.4）。Cloud Scheduler が1分ごとに worker の `POST /internal/sweep` を呼ぶ。

会社ごとに（`list_tenant_ids` で列挙し、会社ごとに `tenant_session` を開く。RLS は迂回しない）:
1. outbox の未送信の行を送り直す。
2. 引継ぎの期限を過ぎた `processing` の注文について、その段階の task を
   「試行番号 = 最新 + 1」で outbox に足してから送る。注文そのものは変えない（引き継ぐのは
   配信を受けた worker の `claim`）。試行が上限に達した注文は、登録し直さずに `failed` にする。
3. その段階の最後の task を送ってから `STALE_QUEUED_SECONDS` を過ぎても `queued` のままの注文
   （Cloud Tasks が一度も受け取られないまま再試行を使い切ってタスクを捨てた。worker の障害・
   429・DB の保守など）について、その段階の task を、使い済みのタスク名と重ならない新しい
   試行番号で足して送る。捨てられたタスクの名前はしばらく使えず、同じ名前の登録は
   AlreadyExists（成功扱い）で何も起きないため。古さは task の `sent_at` から測る（task の行が
   なければ注文の `updated_at` から）。その段階に未送信の task があれば、送信待ち（Cloud Tasks
   の障害・キューの一時停止）なので何もしない。送れないタスクは捨てられようがなく、ここで
   番号を進めると、障害が続くだけで注文が上限に達して `failed` になってしまう。
   登録し直したら `updated_at` を今にする（版は進めない。表示は変わらない）。番号が上限に
   達した注文は `failed` にする。

上限は、`claim` と同じく、人が再開・再実行して数え直した番号（`attempt_floors`）からの回数で
数える（`runner.over_cap`）。
4. 最後に本日の数字（stats/today）を数え直して書く。失敗しても、ほかの見回りは続ける。

期限切れの登録し直しの試行番号は `runner.next_attempt` で決める。見回りが同じ注文を何度
登録し直しても、受け取られない限りタスク名は同じなので、Cloud Tasks 側で1つにまとまる。
古い `queued` の登録し直しだけは、最後のタスクが捨てられたとみなして必ず新しい番号にする。
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from juhacchu.db.engine import list_tenant_ids, tenant_session
from juhacchu.db.models import Order, Outbox
from juhacchu.pipeline.outbox import add_outbox, dispatch_outbox
from juhacchu.pipeline.runner import (
    fail_over_cap,
    max_attempt,
    max_task_attempt,
    next_attempt,
    over_cap,
)
from juhacchu.pipeline.stages import Stage
from juhacchu.summaries.stats import build_stats, today_in_jst

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps

logger = logging.getLogger(__name__)

# Cloud Tasks の再試行（最大5回、間隔 10s→…→最大300s）は約150秒で尽きる。十分に長く取る。
STALE_QUEUED_SECONDS = 600


@dataclass(frozen=True)
class SweepReport:
    dispatched: int
    requeued: int


def _queued_since(session: Session, order: Order, stage: Stage) -> datetime | None:
    """古さを測る起点。その段階の task を最後に送った時刻（task の行がなければ `updated_at`）。

    その段階に未送信の task があれば None（送信待ち。登録し直すものはない）。
    """
    unsent, last_sent = session.execute(
        select(
            func.count().filter(Outbox.sent_at.is_(None)),
            func.max(Outbox.sent_at),
        ).where(Outbox.order_id == order.id, Outbox.kind == "task", Outbox.stage == stage)
    ).one()
    if unsent:
        return None
    return last_sent or order.updated_at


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
            if over_cap(order, stage, latest + 1):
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
        # `updated_at` で先に絞る（task は注文が `queued` になった後に送るので、送った時刻は
        # `updated_at` より前にならない）。古さは下で task を送った時刻から測る。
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
            since = _queued_since(session, order, stage)
            if since is None or since >= now - timedelta(seconds=STALE_QUEUED_SECONDS):
                continue
            # 最後に登録したタスクは捨てられたとみなし、使い済みのどの番号とも違う番号にする
            used = max(
                max_attempt(session, order.id, stage), max_task_attempt(session, order.id, stage)
            )
            attempt = used + 1
            if over_cap(order, stage, attempt):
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


def _write_stats(deps: "WorkerDeps", engine: Engine, tenant_id: UUID, now: datetime) -> None:
    """本日の数字を数え直して Firestore に書く（毎回全部数え直すので outbox は使わない）。

    数えるのは短いトランザクションの中だけ。Firestore への書き込みはその外で行う。
    """
    with tenant_session(engine, tenant_id) as session:
        doc = build_stats(session, today_in_jst(now))
    deps.summaries.put_stats(tenant_id, doc)


def sweep(deps: "WorkerDeps", now: datetime) -> SweepReport:
    engine = deps.engine
    if engine is None:
        raise RuntimeError("worker has no database engine")
    dispatched = requeued = 0
    for tenant_id in list_tenant_ids(engine):
        # 送信と登録し直しは別々に守る。1社の失敗でほかの会社を止めず、送信の失敗（壊れた行・
        # 送り先の障害）で期限切れの登録し直しを止めない（登録し直した行は outbox に残る）。
        try:
            dispatched += dispatch_outbox(
                engine, deps.tasks, deps.summaries, tenant_id=tenant_id, now=now
            )
        except Exception:
            logger.exception("sweep: outbox dispatch failed for tenant %s", tenant_id)
        try:
            added, failed = _requeue_expired(engine, tenant_id, now)
        except Exception:
            logger.exception("sweep: requeue failed for tenant %s", tenant_id)
        else:
            requeued += added
            if added or failed:
                try:
                    dispatched += dispatch_outbox(
                        engine, deps.tasks, deps.summaries, tenant_id=tenant_id, now=now
                    )
                except Exception:
                    logger.exception("sweep: outbox dispatch failed for tenant %s", tenant_id)
        # 本日の数字は最後に書く（Firestore が遅くても、登録し直しを遅らせない）
        try:
            _write_stats(deps, engine, tenant_id, now)
        except Exception:
            logger.exception("sweep: stats write failed for tenant %s", tenant_id)
    return SweepReport(dispatched=dispatched, requeued=requeued)
