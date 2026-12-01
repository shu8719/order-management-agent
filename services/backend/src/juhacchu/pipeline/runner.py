"""段階の実行: 受け取り → 処理 → 書き込み（設計書7.4）。

- 受け取り（`claim`）: 短いトランザクションで注文の行をロックし、`processing`・新しい試行番号・
  引継ぎの期限を書く。
- 処理: handler をトランザクションの外で呼ぶ（ロックもトランザクションも握らない）。
- 書き込み（`commit_result`）: 短いトランザクションで注文の行をロックし、「まだ同じ段階の
  `processing` で、最新の試行がこの試行である」ときだけ結果と outbox を書く。合わなければ捨てる。

Cloud Tasks は同じタスクを2回以上届けることがある。2回目は、すでに先に進んでいれば
`already_done`、別の試行が期限内に動いていれば `busy`（503 で後から再配信させる）になる。
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Order, StageRun
from juhacchu.pipeline.handlers import StageContext, StageResult
from juhacchu.pipeline.outbox import add_outbox
from juhacchu.pipeline.stages import LEASE_SECONDS, NEXT_STAGE, Stage

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps

logger = logging.getLogger(__name__)

CrashPoint = Literal["after_claim", "after_commit"]
# テストで `SimulatedCrash` を投げ、worker が落ちた状態を作るための差し込み口。本番は何もしない。
CrashHook = Callable[[CrashPoint], None]


def no_crash(point: CrashPoint) -> None:
    return None


@dataclass(frozen=True)
class Claimed:
    attempt: int


@dataclass(frozen=True)
class AlreadyDone:
    pass


@dataclass(frozen=True)
class Busy:
    pass


@dataclass(frozen=True)
class NotFound:
    """注文が見えない（ID の誤り、またはタスクの会社IDが注文と違い RLS で隠れている）。"""


RunOutcome = Literal[
    "committed", "discarded", "already_done", "busy", "retry", "failed", "not_found"
]
Event = Literal["started", "completed", "needs_review", "failed"]


def _lock_order(session: Session, order_id: UUID) -> Order | None:
    return session.execute(
        select(Order).where(Order.id == order_id).with_for_update()
    ).scalar_one_or_none()


def _max_attempt(session: Session, order_id: UUID, stage: Stage) -> int:
    found = session.execute(
        select(func.max(StageRun.attempt)).where(
            StageRun.order_id == order_id, StageRun.stage == stage
        )
    ).scalar_one()
    return found or 0


def _add_transition(session: Session, ctx: StageContext, event: Event) -> None:
    # 中身（要約・活動の文面）は後の区切りで作る。ここでは種類と段階・試行だけを残す。
    rows: list[tuple[Literal["summary", "activity"], dict[str, object]]] = [
        ("summary", {}),
        ("activity", {"event": event}),
    ]
    for kind, payload in rows:
        add_outbox(
            session,
            tenant_id=ctx.tenant_id,
            kind=kind,
            order_id=ctx.order_id,
            stage=ctx.stage,
            attempt=ctx.attempt,
            payload=payload,
        )


def claim(
    engine: Engine, tenant_id: UUID, order_id: UUID, stage: Stage, now: datetime
) -> Claimed | AlreadyDone | Busy | NotFound:
    """受け取り。`queued`、または期限切れの `processing` なら新しい試行として受け取る。

    期限内の `processing` は `Busy`。注文が見えなければ `NotFound`。それ以外（段階が違う・
    `needs_review`・`failed` 等）はこのタスクでやることがないので `AlreadyDone`。
    """
    with tenant_session(engine, tenant_id) as session:
        order = _lock_order(session, order_id)
        if order is None:
            return NotFound()
        if order.stage != stage:
            return AlreadyDone()
        if order.status == "processing":
            if order.lease_until is not None and order.lease_until >= now:
                return Busy()
        elif order.status == "queued":
            order.version += 1  # 状態が変わるときだけ版を進める（引継ぎでは進めない）
        else:
            return AlreadyDone()
        attempt = _max_attempt(session, order_id, stage) + 1
        order.status = "processing"
        order.lease_until = now + timedelta(seconds=LEASE_SECONDS[stage])
        order.updated_at = now
        session.add(
            StageRun(
                tenant_id=tenant_id,
                order_id=order_id,
                stage=stage,
                attempt=attempt,
                started_at=now,
            )
        )
        _add_transition(session, StageContext(tenant_id, order_id, stage, attempt), "started")
        return Claimed(attempt)


def _owned(session: Session, ctx: StageContext) -> tuple[Order | None, StageRun | None]:
    """注文をロックし、この試行の行を読む。

    この試行がまだ持ち主なら (注文, 行)、そうでなければ (None, 行) を返す。
    """
    order = _lock_order(session, ctx.order_id)
    run = session.execute(
        select(StageRun).where(
            StageRun.order_id == ctx.order_id,
            StageRun.stage == ctx.stage,
            StageRun.attempt == ctx.attempt,
        )
    ).scalar_one_or_none()
    if (
        order is None
        or order.stage != ctx.stage
        or order.status != "processing"
        or _max_attempt(session, ctx.order_id, ctx.stage) != ctx.attempt
    ):
        return None, run
    return order, run


def _discard(run: StageRun | None, now: datetime, error: str | None = None) -> None:
    # すでに結果が決まった行（committed 等）は上書きしない
    if run is not None and run.outcome is None:
        run.outcome = "discarded"
        run.finished_at = now
        run.error = error


def commit_result(
    engine: Engine, ctx: StageContext, result: StageResult, now: datetime
) -> Literal["committed", "discarded"]:
    """書き込み。この試行がまだ持ち主のときだけ結果を保存し、次の段階を outbox に書く。"""
    with tenant_session(engine, ctx.tenant_id) as session:
        order, run = _owned(session, ctx)
        if order is None or run is None:
            _discard(run, now)
            return "discarded"
        run.outcome = "committed"
        run.output = dict(result.output)
        run.finished_at = now
        order.version += 1
        order.lease_until = None
        order.updated_at = now
        if result.review_reasons:
            order.status = "needs_review"
            order.review_reasons = list(result.review_reasons)
            order.ever_flagged = True
            _add_transition(session, ctx, "needs_review")
            return "committed"
        next_stage = NEXT_STAGE[ctx.stage]
        order.stage = next_stage
        if next_stage is Stage.done:
            order.status = "awaiting_approval"
        else:
            order.status = "queued"
            # 初回は 1。同じ段階をやり直すとき（後の区切り）も過去のタスク名と重ならないようにする
            next_attempt = _max_attempt(session, ctx.order_id, next_stage) + 1
            add_outbox(
                session,
                tenant_id=ctx.tenant_id,
                kind="task",
                order_id=ctx.order_id,
                stage=next_stage,
                attempt=next_attempt,
                payload={},
            )
        _add_transition(session, ctx, "completed")
        return "committed"


def _record_failure(
    engine: Engine, ctx: StageContext, error: str, now: datetime, *, final: bool
) -> Literal["retry", "failed", "discarded"]:
    """handler の失敗を書く。

    最後の試行なら `failed`。それ以外は、再配信ですぐ引き継げるよう期限を今に戻す。
    """
    with tenant_session(engine, ctx.tenant_id) as session:
        order, run = _owned(session, ctx)
        if order is None or run is None:
            _discard(run, now, error)
            return "discarded"
        run.error = error
        run.finished_at = now
        order.updated_at = now
        if not final:
            order.lease_until = now
            return "retry"
        run.outcome = "failed"
        order.status = "failed"
        order.lease_until = None
        order.version += 1
        _add_transition(session, ctx, "failed")
        return "failed"


def run_stage(
    deps: "WorkerDeps",
    *,
    tenant_id: UUID,
    order_id: UUID,
    stage: Stage,
    retry_count: int,
    max_attempts: int,
    crash: CrashHook = no_crash,
) -> RunOutcome:
    """1つの配信を処理する。`retry_count` は Cloud Tasks の再試行回数（初回は 0）。"""
    engine = deps.engine
    if engine is None:
        raise RuntimeError("worker has no database engine")
    claimed = claim(engine, tenant_id, order_id, stage, deps.clock.now())
    if isinstance(claimed, AlreadyDone):
        return "already_done"
    if isinstance(claimed, Busy):
        return "busy"
    if isinstance(claimed, NotFound):
        return "not_found"
    crash("after_claim")

    ctx = StageContext(tenant_id, order_id, stage, claimed.attempt)
    try:
        result = deps.handlers[stage](ctx)  # トランザクションの外
    except Exception as e:
        logger.exception("stage %s failed (order %s, attempt %s)", stage, order_id, ctx.attempt)
        final = retry_count + 1 >= max_attempts
        return _record_failure(
            engine, ctx, f"{type(e).__name__}: {e}", deps.clock.now(), final=final
        )

    outcome = commit_result(engine, ctx, result, deps.clock.now())
    crash("after_commit")  # 書き込みの確定の直後、outbox を送る前
    return outcome
