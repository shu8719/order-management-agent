"""Firestore の文書の型（設計書8.2）。フィールド名は camelCase。

文書ID: `orderSummaries/{orderId}` は注文ID、`activity/{eventId}` はイベントID、
`members/{uid}` は Firebase の uid。文書IDは文書の中に持たない（画面は文書IDを読む）。
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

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


class OrderSummaryDoc(BaseModel):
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


class ActivityDoc(BaseModel):
    at: datetime
    agentId: str
    orderId: str
    message: str


class MemberDoc(BaseModel):
    active: bool
    role: MemberRole


class StatsDoc(BaseModel):
    """`tenants/{t}/stats/today`。"""

    date: str  # YYYY-MM-DD
    received: int
    receivedUpload: int
    receivedEmail: int
    noEditApprovalRate: float | None
    avgSeconds: float | None
