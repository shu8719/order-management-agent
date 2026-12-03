"""人の操作: 承認・差し戻し・再実行・まとめて承認（設計書7.2 規則2〜7、9章）。

どの操作も、注文の行をロックした1つの短いトランザクションの中で、版番号と状態を確かめ、
注文・明細・reviews を書き、版番号を1つ進め、outbox（task・要約・活動）を書く。AI の呼び出しや
外部への送信はしない（outbox を送るのは、呼び出し元がトランザクションを確定した後）。

人が段階を再開・やり直し・再実行させるときは、その段階から回答までの試行の上限を数え直す
（`attempt_floors`。`runner.over_cap`）。人の判断で動かし直した段階を、それまでの試行の数で
`failed` にしないため。
"""

import logging
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from juhacchu.auth.principal import Principal
from juhacchu.contract.api_schemas import (
    ApproveRequest,
    BatchApproveRequest,
    BatchApproveResponse,
    BatchSkipped,
    RejectRequest,
)
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Order, OrderLine, Review, User
from juhacchu.orders.edits import apply_edits, earliest, restart_stage
from juhacchu.pipeline.allocation import release_allocations
from juhacchu.pipeline.outbox import add_outbox
from juhacchu.pipeline.runner import restart_attempt
from juhacchu.pipeline.stages import NEXT_STAGE, Stage
from juhacchu.summaries.build import HumanAction, build_human_activity, build_order_summary

logger = logging.getLogger(__name__)

ApproveOutcome = Literal["confirmed", "resumed", "recomputing"]
ConflictCode = Literal["version_conflict", "invalid_state"]
SkipReason = Literal["not_found", "version_conflict", "not_batch_approvable", "error"]
_WORK_STAGES = list(NEXT_STAGE)  # intake .. reply


class OrderNotFound(LookupError):
    """注文が見えない（ID の誤り、または別の会社の注文で RLS に隠れている）。404 にする。"""


class Conflict(Exception):
    """版番号が違う、または今の状態ではできない操作。409（`ConflictResponse`）にする。"""

    def __init__(self, code: ConflictCode, current_version: int) -> None:
        super().__init__(code)
        self.code: ConflictCode = code
        self.current_version = current_version


class EmptyReason(ValueError):
    """差し戻しの理由が空（空白だけ）。422 にする。"""


def _locked(
    session: Session, order_id: UUID, *, version: int | None, allowed: tuple[str, ...]
) -> Order:
    """注文の行をロックして読み、版番号（渡されたとき）と状態を確かめる。"""
    order = session.execute(
        select(Order).where(Order.id == order_id).with_for_update()
    ).scalar_one_or_none()
    if order is None:
        raise OrderNotFound(order_id)
    if version is not None and order.version != version:
        raise Conflict("version_conflict", order.version)
    if order.status not in allowed:
        raise Conflict("invalid_state", order.version)
    return order


def _lines(session: Session, order_id: UUID) -> list[OrderLine]:
    return list(
        session.scalars(
            select(OrderLine).where(OrderLine.order_id == order_id).order_by(OrderLine.line_no)
        )
    )


def _calculated(line: OrderLine) -> tuple[object, ...]:
    """在庫の計算に使う明細の項目（直すと仮引当が変わる）。"""
    return (line.product_id, line.quantity, line.unit)


def _queue(session: Session, order: Order, stage: Stage) -> None:
    """`stage` から動かし直す。その段階から回答までの試行を数え直し、task を outbox に書く。

    task は使い済みでない新しい番号（`restart_attempt`）で登録し、数え直しの起点はその番号 − 1。
    後の段階も同じ決め方で起点を置く（その段階の task は、前の段階の書き込みが `restart_attempt`
    で書く。その段階を書き込みが次に受け取らせるときも、起点からの1回目になる）。
    """
    attempts = {
        s: restart_attempt(session, order.id, s) for s in _WORK_STAGES[_WORK_STAGES.index(stage) :]
    }
    floors = dict(order.attempt_floors)
    for s, attempt in attempts.items():
        floors[str(s)] = attempt - 1
    order.attempt_floors = floors  # JSONB は入れ替えないと変更として記録されない
    order.stage = stage
    order.status = "queued"
    order.lease_until = None
    add_outbox(
        session,
        tenant_id=order.tenant_id,
        kind="task",
        order_id=order.id,
        stage=stage,
        attempt=attempts[stage],
        payload={},
    )


def _requeue(session: Session, order: Order, stage: Stage, now: datetime) -> None:
    """`stage` から動かし直す。在庫より前の段階からなら、注文の仮引当と在庫係の結果をすべて
    その場で消す（照合などで止まった注文に、前の在庫係の結果や仮引当を残さない）。"""
    if _WORK_STAGES.index(stage) < _WORK_STAGES.index(Stage.allocation):
        release_allocations(session, order.id, now)
    _queue(session, order, stage)


def _confirm(order: Order, principal: Principal, now: datetime) -> None:
    order.status = "confirmed"
    order.confirmed_by = principal.uid
    order.confirmed_at = now


def _finish(
    session: Session,
    order: Order,
    principal: Principal,
    action: HumanAction,
    now: datetime,
    *,
    changes: dict[str, object] | None = None,
    comment: str | None = None,
) -> None:
    """版番号を進め、reviews と、要約・活動の outbox を書く（注文は操作の後の状態にしておく）。"""
    order.version += 1
    order.updated_at = now
    session.add(
        Review(
            tenant_id=order.tenant_id,
            order_id=order.id,
            user_id=principal.uid,
            action=action,
            changes=changes or {},
            comment=comment,
            created_at=now,
        )
    )
    name = session.scalar(select(User.display_name).where(User.id == principal.uid))
    docs: list[tuple[Literal["summary", "activity"], dict[str, object]]] = [
        ("summary", build_order_summary(session, order, now).model_dump(mode="json")),
        (
            "activity",
            build_human_activity(order, name or principal.uid, action, now).model_dump(mode="json"),
        ),
    ]
    for kind, payload in docs:
        add_outbox(
            session,
            tenant_id=order.tenant_id,
            kind=kind,
            order_id=order.id,
            stage=order.stage,
            attempt=None,
            payload=payload,
        )


def approve(
    session: Session,
    principal: Principal,
    order_id: UUID,
    request: ApproveRequest,
    now: datetime,
) -> ApproveOutcome:
    """承認する（修正があれば注文・明細に書く）。

    - `needs_review`: 「止まった段階の次」と「修正からやり直す段階」のうち前のほうから再開する
      （`resumed`）。止まった理由は消し、`ever_flagged` は残す。
    - `awaiting_approval`: やり直しの要らない修正だけなら確定（`confirmed`）。やり直しが要る修正
      なら、その段階から動かし直す（`recomputing`。やり直しの後、また `awaiting_approval` に戻る）。
    """
    order = _locked(
        session, order_id, version=request.version, allowed=("needs_review", "awaiting_approval")
    )
    lines = _lines(session, order.id)
    restart = restart_stage(order, lines, request)  # 修正を書く前の値と比べる
    before = {ln.id: _calculated(ln) for ln in lines}
    changes = apply_edits(session, order, lines, request)
    if changes:
        order.human_edited = True
    if restart is not None:
        # 直した明細（品番・数量・単位）の古い仮引当を、やり直しの前に戻す（7.2 規則5）。直して
        # いない明細の仮引当は、在庫係が引き当て直すとき（同じトランザクションの中）に戻す
        edited = [ln.id for ln in lines if _calculated(ln) != before[ln.id]]
        release_allocations(session, order.id, now, line_ids=edited)
    outcome: ApproveOutcome
    if order.status == "needs_review":
        order.review_reasons = []
        resume = earliest(NEXT_STAGE[Stage(order.stage)], restart) or Stage.done
        if resume is Stage.done:  # 回答で止まった注文は、最終承認待ちへ
            order.stage = Stage.done
            order.status = "awaiting_approval"
            order.lease_until = None
        else:
            _requeue(session, order, resume, now)
        outcome = "resumed"
    elif restart is None:
        _confirm(order, principal, now)
        outcome = "confirmed"
    else:
        _requeue(session, order, restart, now)
        outcome = "recomputing"
    _finish(session, order, principal, "approve", now, changes=changes)
    return outcome


def reject(
    session: Session, principal: Principal, order_id: UUID, request: RejectRequest, now: datetime
) -> None:
    """差し戻す（注文の処理を終える）。理由を reviews に残す。"""
    reason = request.reason.strip()
    if not reason:
        raise EmptyReason
    order = _locked(
        session,
        order_id,
        version=request.version,
        allowed=("needs_review", "awaiting_approval", "failed"),
    )
    order.status = "rejected"
    order.lease_until = None
    release_allocations(session, order.id, now)  # 差し戻した注文の仮引当は、その場で戻す（11.5）
    _finish(session, order, principal, "reject", now, comment=reason)


def retry(session: Session, principal: Principal, order_id: UUID, now: datetime) -> None:
    """失敗した段階を、試行を数え直して再実行する。"""
    order = _locked(session, order_id, version=None, allowed=("failed",))
    _queue(session, order, Stage(order.stage))
    _finish(session, order, principal, "retry", now)


class _NotBatchApprovable(Exception):
    pass


def _approve_one(
    engine: Engine, principal: Principal, order_id: UUID, version: int, now: datetime
) -> None:
    with tenant_session(engine, principal.tenant_id) as session:
        order = _locked(session, order_id, version=version, allowed=("awaiting_approval",))
        # 7.2 規則4「問題なし」: 一度も止まっておらず、人の修正もない
        if order.ever_flagged or order.human_edited:
            raise _NotBatchApprovable
        _confirm(order, principal, now)
        _finish(session, order, principal, "approve", now)


def approve_batch(
    engine: Engine, principal: Principal, request: BatchApproveRequest, now: datetime
) -> BatchApproveResponse:
    """「問題なし」の注文をまとめて確定する。

    1件ずつ別の短いトランザクションで確定する（1件の失敗で、ほかの確定を巻き戻さない）。
    確定しなかった注文は理由付きで返す: `not_found`・`version_conflict`・`not_batch_approvable`、
    思わぬ失敗は `error`（記録する）。
    """
    confirmed: list[UUID] = []
    skipped: list[BatchSkipped] = []
    for item in request.items:
        reason: SkipReason
        try:
            _approve_one(engine, principal, item.order_id, item.version, now)
        except OrderNotFound:
            reason = "not_found"
        except Conflict as e:
            reason = "version_conflict" if e.code == "version_conflict" else "not_batch_approvable"
        except _NotBatchApprovable:
            reason = "not_batch_approvable"
        except Exception:
            logger.exception("batch approve failed (order %s)", item.order_id)
            reason = "error"
        else:
            confirmed.append(item.order_id)
            continue
        skipped.append(BatchSkipped(order_id=item.order_id, reason=reason))
    return BatchApproveResponse(confirmed=confirmed, skipped=skipped)
