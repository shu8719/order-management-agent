"""Firestore の文書の型（設計書8.2）。フィールド名は camelCase。

文書ID: `orderSummaries/{orderId}` は注文ID、`activity/{eventId}` はイベントID、
`members/{uid}` は Firebase の uid。文書IDは文書の中に持たない（画面は文書IDを読む）。
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

Stage = Literal["intake", "extraction", "matching", "allocation", "reply", "done"]
Status = Literal[
    "queued",
    "processing",
    "needs_review",
    "awaiting_approval",
    "confirmed",
    "rejected",
    "failed",
]
Source = Literal["upload", "email"]
MemberRole = Literal["admin", "approver", "viewer"]


class _Doc(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OrderSummaryDoc(_Doc):
    receiptNo: int
    customerName: str | None
    receivedAt: datetime
    source: Source
    lineCount: int
    amount: int | None
    stage: Stage
    status: Status
    progressText: str | None
    reviewReason: str | None
    updatedAt: datetime
    batchApprovable: bool
    # 注文の版番号（orders.version）。古い要約が新しい要約を上書きしないために書き込み側が使う。
    version: int


class ActivityDoc(_Doc):
    at: datetime
    agentId: str
    orderId: str
    message: str


class MemberDoc(_Doc):
    active: bool
    role: MemberRole


class StatsDoc(_Doc):
    """`tenants/{t}/stats/today`。"""

    date: str  # YYYY-MM-DD
    received: int
    receivedUpload: int
    receivedEmail: int
    noEditApprovalRate: float | None
    avgSeconds: float | None
