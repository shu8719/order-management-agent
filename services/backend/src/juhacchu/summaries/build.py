"""表示用の文書（設計書8.2）を、注文の行から作る。

状態を変えるのと同じトランザクションで呼び、結果を outbox の payload に入れる（送るのは後）。
取引先・明細は渡された session で読む（呼び出し元は注文・明細の変更を書いた後に呼ぶ。
autoflush で同じトランザクションの書き込みが見える）。
"""

from datetime import datetime
from typing import Literal

from sqlalchemy import BigInteger, cast, func, select
from sqlalchemy.orm import Session

from juhacchu.contract.firestore_docs import ActivityDoc, OrderSummaryDoc
from juhacchu.db.models import Customer, Document, Order, OrderLine
from juhacchu.pipeline.stages import Stage

ActivityEvent = Literal["received", "started", "completed", "needs_review", "failed"]

# 活動ログの文面に使う、各段階の作業の名前
WORK_NAMES: dict[Stage, str] = {
    Stage.intake: "受付",
    Stage.extraction: "読取",
    Stage.matching: "照合",
    Stage.allocation: "在庫の確認",
    Stage.reply: "回答の作成",
    Stage.done: "最終承認",
}


def _progress_text(order: Order, document: Document) -> str | None:
    """`processing` のときの、係の作業の一言。"""
    if order.status != "processing":
        return None
    match Stage(order.stage):
        case Stage.intake:
            return "注文書を受付中"
        case Stage.extraction:
            return f"{document.page_count}枚を読取中"
        case Stage.matching:
            return "品番を照合中"
        case Stage.allocation:
            return "在庫を確認中"
        case Stage.reply:
            return "回答を作成中"
        case Stage.done:
            return None


def build_order_summary(session: Session, order: Order, now: datetime) -> OrderSummaryDoc:
    document = session.get(Document, order.document_id)
    if document is None:
        raise LookupError(f"document {order.document_id} of order {order.id} not found")
    customer_name = (
        session.execute(select(Customer.name).where(Customer.id == order.customer_id)).scalar()
        if order.customer_id is not None
        else None
    )
    row = session.execute(
        select(
            func.count(),
            # 数量と単価の両方がある明細だけ足す。1行も無ければ NULL
            func.sum(cast(OrderLine.quantity, BigInteger) * OrderLine.unit_price),
        ).where(OrderLine.order_id == order.id)
    ).one()
    line_count: int = row[0]
    amount: int | None = row[1]
    return OrderSummaryDoc.model_validate(
        {
            "receiptNo": order.receipt_no,
            "customerName": customer_name,
            "receivedAt": document.received_at,
            "source": document.source,
            "lineCount": line_count,
            "amount": amount,
            "stage": order.stage,
            "status": order.status,
            "progressText": _progress_text(order, document),
            "reviewReason": order.review_reasons[0] if order.review_reasons else None,
            "updatedAt": now,
            # 7.2 規則4「問題なし」: 最終承認待ちで、一度も止まっておらず、人の修正もない
            "batchApprovable": order.status == "awaiting_approval"
            and not order.ever_flagged
            and not order.human_edited,
            "version": order.version,
        }
    )


def build_activity(order: Order, stage: Stage, event: ActivityEvent, now: datetime) -> ActivityDoc:
    no, work = f"#{order.receipt_no}", WORK_NAMES[stage]
    match event:
        case "received":
            message = f"{no} を受信しました"
        case "started":
            message = f"{no} の{work}を始めました"
        case "completed":
            message = f"{no} の{work}を終えました"
        case "needs_review":
            message = f"{no} の{work}で確認が必要です"
        case "failed":
            message = f"{no} の{work}に失敗しました"
    return ActivityDoc(at=now, agentId=str(stage), orderId=str(order.id), message=message)


HumanAction = Literal["approve", "reject", "retry"]
_HUMAN_VERBS: dict[HumanAction, str] = {
    "approve": "承認しました",
    "reject": "差し戻しました",
    "retry": "再実行しました",
}
# 人の操作（承認・差し戻し・再実行）は、AIオフィスの課長の机に出す
MANAGER_AGENT_ID = "manager"


def build_human_activity(
    order: Order, actor_name: str, action: HumanAction, now: datetime
) -> ActivityDoc:
    message = f"#{order.receipt_no} を{actor_name}さんが{_HUMAN_VERBS[action]}"
    return ActivityDoc(at=now, agentId=MANAGER_AGENT_ID, orderId=str(order.id), message=message)
