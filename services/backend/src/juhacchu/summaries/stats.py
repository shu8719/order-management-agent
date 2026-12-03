"""本日の数字（`tenants/{t}/stats/today`）を、DB から数え直して作る。

「今日」は日本時間の日付。範囲は [日本時間の0時, 翌日の0時)。毎回すべてを数え直すので、
送り直しや順序の入れ替わりで値が狂わない。
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Float, cast, func, select
from sqlalchemy.orm import Session

from juhacchu.contract.firestore_docs import StatsDoc
from juhacchu.db.models import Document, Order, StageRun

JST = ZoneInfo("Asia/Tokyo")


def today_in_jst(now: datetime) -> date:
    return now.astimezone(JST).date()


def _jst_day_range(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(), tzinfo=JST)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def build_stats(session: Session, today: date) -> StatsDoc:
    start, end = _jst_day_range(today)

    received, upload, email = session.execute(
        select(
            func.count(),
            func.count().filter(Document.source == "upload"),
            func.count().filter(Document.source == "email"),
        ).where(Document.received_at >= start, Document.received_at < end)
    ).one()

    confirmed, unedited = session.execute(
        select(
            func.count(),
            func.count().filter(Order.human_edited.is_(False)),
        ).where(Order.status == "confirmed", Order.confirmed_at >= start, Order.confirmed_at < end)
    ).one()

    # 回答の段階の最初の `committed` の終了時刻（注文ごと）
    first_reply = (
        select(StageRun.order_id, func.min(StageRun.finished_at).label("at"))
        .join(Order, Order.id == StageRun.order_id)
        .join(Document, Document.id == Order.document_id)
        .where(
            StageRun.stage == "reply",
            StageRun.outcome == "committed",
            Document.received_at >= start,  # 今日受け取った注文だけ（全履歴を見ない）
            Document.received_at < end,
        )
        .group_by(StageRun.order_id)
        .subquery()
    )
    seconds = func.extract("epoch", first_reply.c.at - Document.received_at)
    avg_seconds = session.execute(
        select(func.avg(cast(seconds, Float)))
        .select_from(Order)
        .join(Document, Document.id == Order.document_id)
        .join(first_reply, first_reply.c.order_id == Order.id)
        .where(Document.received_at >= start, Document.received_at < end)
    ).scalar()

    return StatsDoc(
        date=today.isoformat(),
        received=received,
        receivedUpload=upload,
        receivedEmail=email,
        noEditApprovalRate=unedited / confirmed if confirmed else None,
        avgSeconds=float(avg_seconds) if avg_seconds is not None else None,
    )
