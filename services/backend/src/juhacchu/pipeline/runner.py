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
from juhacchu.db.models import Order, Outbox, StageRun
from juhacchu.pipeline.handlers import StageContext, StageResult
from juhacchu.pipeline.outbox import add_outbox, dispatch_outbox
from juhacchu.pipeline.stages import LEASE_SECONDS, NEXT_STAGE, Stage
from juhacchu.summaries.build import build_activity, build_order_summary

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps

logger = logging.getLogger(__name__)

# 1つの段階の試行の上限。落ち続ける段階（受け取った直後に毎回落ちる等）は、見回りや
# 再配信のたびに新しい試行になり、Cloud Tasks の再試行回数では止まらない。そこで試行の数で止める。
MAX_STAGE_ATTEMPTS = 5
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


@dataclass(frozen=True)
class AttemptCapExceeded:
    """試行が上限に達していたので、受け取らずに注文を `failed` にした。"""


RunOutcome = Literal[
    "committed", "discarded", "already_done", "busy", "retry", "failed", "not_found"
]
Event = Literal["started", "completed", "needs_review", "failed"]


def _lock_order(session: Session, order_id: UUID) -> Order | None:
    return session.execute(
        select(Order).where(Order.id == order_id).with_for_update()
    ).scalar_one_or_none()


def max_attempt(session: Session, order_id: UUID, stage: Stage) -> int:
    found = session.execute(
        select(func.max(StageRun.attempt)).where(
            StageRun.order_id == order_id, StageRun.stage == stage
        )
    ).scalar_one()
    return found or 0


def max_task_attempt(session: Session, order_id: UUID, stage: Stage) -> int:
    """その段階で、これまでに outbox に書いたタスクの最大の試行番号（タスク名に使った番号）。"""
    found = session.execute(
        select(func.max(Outbox.attempt)).where(
            Outbox.order_id == order_id, Outbox.kind == "task", Outbox.stage == stage
        )
    ).scalar_one()
    return found or 0


def next_attempt(session: Session, order_id: UUID, stage: Stage) -> int:
    """次に使う試行番号。試行（stage_runs）とタスク名のどちらとも重ならない番号にする。

    受け取り（`claim`）と期限切れの登録し直しがこの番号を使う。まだ受け取られて
    いないタスク（番号 = 最新の試行 + 1 以上）があれば、その番号をもう一度返す（同じタスク名に
    なり、Cloud Tasks 側で1つにまとまる）。受け取りもこの番号を試行番号にするので、見回りが
    古い `queued` のために進めた番号（`sweeper`）より後の登録し直しが、使い済みの名前と重ならない。
    """
    return max(
        max_attempt(session, order_id, stage) + 1, max_task_attempt(session, order_id, stage)
    )


def restart_attempt(session: Session, order_id: UUID, stage: Stage) -> int:
    """人が段階を動かし直す（再開・やり直し・再実行）ときの試行番号。使い済みのどの番号とも違う。

    `next_attempt` は、まだ受け取られていない task の番号を返すことがある（同じ名前で登録し直して
    1つにまとめるため）。しかしその task は、Cloud Tasks が受け取られないまま捨てた後かもしれず、
    捨てられた名前はしばらく登録できない（AlreadyExists で何も起きない）。人の操作はすぐ動いて
    ほしいので、試行・タスク名のどちらとも重ならない新しい番号にする。数え直しの起点
    （`attempt_floors`）は、この番号 − 1 にする（受け取りの `next_attempt` もこの番号になる）。
    """
    return (
        max(max_attempt(session, order_id, stage), max_task_attempt(session, order_id, stage)) + 1
    )


def attempt_floor(order: Order, stage: Stage) -> int:
    """その段階の試行を数え直した起点（人が再開・やり直し・再実行した時点の最新の試行番号）。"""
    return int(order.attempt_floors.get(str(stage), 0))


def over_cap(order: Order, stage: Stage, attempt: int) -> bool:
    """試行番号 `attempt` が上限を超えるか。上限は、最後に数え直してからの回数で数える。"""
    return attempt - attempt_floor(order, stage) > MAX_STAGE_ATTEMPTS


def _add_transition(
    session: Session, order: Order, stage: Stage, event: Event, now: datetime, attempt: int
) -> None:
    """遷移の表示（要約・活動）を outbox に書く。注文の行は遷移後の状態にしておくこと。

    文書はここで作って payload に入れる。送るのが遅れても、この時点の内容が送られる。
    """
    rows: list[tuple[Literal["summary", "activity"], dict[str, object]]] = [
        ("summary", build_order_summary(session, order, now).model_dump(mode="json")),
        ("activity", build_activity(order, stage, event, now).model_dump(mode="json")),
    ]
    for kind, payload in rows:
        add_outbox(
            session,
            tenant_id=order.tenant_id,
            kind=kind,
            order_id=order.id,
            stage=stage,
            attempt=attempt,
            payload=payload,
        )


def _stage_runs(session: Session, order_id: UUID, stage: Stage) -> list[StageRun]:
    """その段階の試行を、新しい順に。"""
    return list(
        session.execute(
            select(StageRun)
            .where(StageRun.order_id == order_id, StageRun.stage == stage)
            .order_by(StageRun.attempt.desc())
        ).scalars()
    )


def _close_open_runs(runs: list[StageRun], now: datetime) -> None:
    """結果が決まっていない試行（落ちた・失敗して引き継がれた）を discarded にする。"""
    for run in runs:
        if run.outcome is None:
            run.outcome = "discarded"
            run.finished_at = run.finished_at or now


def fail_over_cap(
    session: Session, order: Order, now: datetime, *, attempt: int | None = None
) -> None:
    """試行が上限に達した注文を `failed` にする。

    呼び出し元は注文をロックしておくこと。その段階の試行（stage_runs）が1つもない場合
    （タスクが一度も届かなかった `queued`）は、表示に使う試行番号を `attempt` で渡す。

    最新の結果が決まっていない試行を `failed`（error 'attempt cap exceeded'）にし、
    それより前の決まっていない試行は discarded にする。
    """
    stage = Stage(order.stage)
    runs = _stage_runs(session, order.id, stage)
    open_runs = [r for r in runs if r.outcome is None]
    if open_runs:
        latest = open_runs[0]
        latest.outcome = "failed"
        latest.error = "attempt cap exceeded"
        latest.finished_at = now
    _close_open_runs(open_runs[1:], now)
    order.status = "failed"
    order.lease_until = None
    order.version += 1
    order.updated_at = now
    shown = runs[0].attempt if runs else attempt
    if shown is None:
        raise ValueError("fail_over_cap needs attempt when the stage has no runs")
    _add_transition(session, order, stage, "failed", now, shown)


def claim(
    engine: Engine, tenant_id: UUID, order_id: UUID, stage: Stage, now: datetime
) -> Claimed | AlreadyDone | Busy | NotFound | AttemptCapExceeded:
    """受け取り。`queued`、または期限切れの `processing` なら新しい試行として受け取る。

    期限内の `processing` は `Busy`。注文が見えなければ `NotFound`。それ以外（段階が違う・
    `needs_review`・`failed` 等）はこのタスクでやることがないので `AlreadyDone`。
    その段階の試行が（最後に数え直してから）すでに `MAX_STAGE_ATTEMPTS` 回あれば、受け取らずに
    `failed` にする。
    引き継ぐときは、前の試行のうち結果が決まっていないものを discarded にする。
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
        elif order.status != "queued":
            return AlreadyDone()
        runs = _stage_runs(session, order_id, stage)
        # 見回りが進めたタスク名の番号を試行番号にも使う（後の登録し直しが使い済みの名前と
        # 重ならないように）
        attempt = next_attempt(session, order_id, stage)
        if over_cap(order, stage, attempt):
            fail_over_cap(session, order, now, attempt=attempt - 1)
            return AttemptCapExceeded()
        if order.status == "queued":
            order.version += 1  # 状態が変わるときだけ版を進める（引継ぎでは進めない）
        _close_open_runs(runs, now)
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
        _add_transition(session, order, stage, "started", now, attempt)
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
        or max_attempt(session, ctx.order_id, ctx.stage) != ctx.attempt
    ):
        return None, run
    return order, run


def _discard(run: StageRun | None, now: datetime, error: str | None = None) -> None:
    # すでに結果が決まった行（committed 等）は上書きしない
    if run is not None and run.outcome is None:
        run.outcome = "discarded"
        run.finished_at = now
        run.error = error


def _duration_ms(run: StageRun, now: datetime) -> int:
    """受け取り（`started_at`）からの経過。どちらの時刻も `Clock` から取ったもの。"""
    return int((now - run.started_at) / timedelta(milliseconds=1))


def commit_result(
    engine: Engine, ctx: StageContext, result: StageResult, now: datetime
) -> Literal["committed", "discarded"]:
    """書き込み。この試行がまだ持ち主のときだけ結果を保存し、次の段階を outbox に書く。

    持ち主でなければ `persist` を呼ばず、何も書かない（試行の行を discarded にするだけ）。
    持ち主なら、注文の状態を変える前に `persist` で段階の結果を業務テーブルに反映し、
    stage_runs に入力・出力・使ったモデル・トークン数・所要時間を残す。`persist` が返した
    止まる理由は、handler の理由の後ろに足してから状態を決める。
    """
    with tenant_session(engine, ctx.tenant_id) as session:
        order, run = _owned(session, ctx)
        if order is None or run is None:
            _discard(run, now)
            return "discarded"
        reasons = list(result.review_reasons)
        if result.persist is not None:
            reasons += result.persist(session, order) or []
        run.outcome = "committed"
        run.output = dict(result.output)
        run.input = dict(result.input) if result.input is not None else None
        if result.usage is not None:
            run.model = result.usage.model
            run.input_tokens = result.usage.input_tokens
            run.output_tokens = result.usage.output_tokens
        run.duration_ms = _duration_ms(run, now)
        run.finished_at = now
        order.version += 1
        order.lease_until = None
        order.updated_at = now
        if reasons:
            order.status = "needs_review"
            order.review_reasons = reasons
            order.ever_flagged = True
            _add_transition(session, order, ctx.stage, "needs_review", now, ctx.attempt)
            return "committed"
        next_stage = NEXT_STAGE[ctx.stage]
        order.stage = next_stage
        if next_stage is Stage.done:
            order.status = "awaiting_approval"
        else:
            order.status = "queued"
            # 初回は 1。やり直しで同じ段階にまた来たときは、使い済みのどのタスク名とも違う番号に
            # する。期限切れの登録し直しが残した、受け取られなかった task（AlreadyDone で終わった）
            # の名前を使い直すと、Cloud Tasks がその登録を黙って捨てるため。人が動かし直すとき
            # （`orders.actions._queue`）はこの段階の起点を同じ番号 − 1 に置くので、受け取り
            # （`next_attempt`）もこの番号になり、起点からの1回目と数えられる。
            add_outbox(
                session,
                tenant_id=ctx.tenant_id,
                kind="task",
                order_id=ctx.order_id,
                stage=next_stage,
                attempt=restart_attempt(session, ctx.order_id, next_stage),
                payload={},
            )
        _add_transition(session, order, ctx.stage, "completed", now, ctx.attempt)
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
        run.duration_ms = _duration_ms(run, now)
        order.updated_at = now
        if not final:
            order.lease_until = now
            return "retry"
        run.outcome = "failed"
        order.status = "failed"
        order.lease_until = None
        order.version += 1
        _add_transition(session, order, ctx.stage, "failed", now, ctx.attempt)
        return "failed"


def _dispatch(deps: "WorkerDeps", engine: Engine, tenant_id: UUID, order_id: UUID) -> None:
    """その注文の outbox をすぐ送る。失敗しても見回りが送り直すので、記録だけして続ける。"""
    try:
        dispatch_outbox(
            engine,
            deps.tasks,
            deps.summaries,
            tenant_id=tenant_id,
            order_id=order_id,
            now=deps.clock.now(),
        )
    except Exception:
        logger.exception("outbox dispatch failed (order %s); the sweeper will retry", order_id)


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
    """1つの配信を処理する。`retry_count` は Cloud Tasks の再試行回数（初回は 0）。

    受け取り・書き込みのトランザクションが outbox に行を書いたら、その直後に（トランザクションの
    外で）その注文の outbox を送る。
    """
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
    if isinstance(claimed, AttemptCapExceeded):
        logger.error(
            "stage %s exceeded %s attempts (order %s)", stage, MAX_STAGE_ATTEMPTS, order_id
        )
        _dispatch(deps, engine, tenant_id, order_id)
        return "failed"
    crash("after_claim")  # 受け取りの確定の直後
    _dispatch(deps, engine, tenant_id, order_id)

    ctx = StageContext(tenant_id, order_id, stage, claimed.attempt)
    final = retry_count + 1 >= max_attempts

    def fail(e: Exception, where: str) -> RunOutcome:
        logger.exception(
            "stage %s failed in %s (order %s, attempt %s)", stage, where, order_id, ctx.attempt
        )
        return _record_failure(
            engine, ctx, f"{type(e).__name__}: {e}", deps.clock.now(), final=final
        )

    try:
        result = deps.handlers[stage](ctx)  # トランザクションの外
    except Exception as e:
        outcome = fail(e, "handler")
    else:
        try:
            outcome = commit_result(engine, ctx, result, deps.clock.now())
        except Exception as e:
            # persist の例外や、persist が書いた値の制約違反。書き込みは巻き戻っているので、
            # handler の失敗と同じく再試行・最後は failed にする（_record_failure が持ち主かを
            # 確かめ直すので、実は確定していた書き込みなら discarded になるだけ）
            outcome = fail(e, "commit")
        else:
            crash("after_commit")  # 書き込みの確定の直後、outbox を送る前
    _dispatch(deps, engine, tenant_id, order_id)
    return outcome
