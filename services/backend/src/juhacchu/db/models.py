"""SQLAlchemy のモデル。正本のスキーマは `migrations/versions/` にある（ここはその写し）。

制約・RLS・権限はマイグレーションにだけ書く。列の一致は `tests/test_rls.py` で確かめる。
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

_NOW = text("now()")


class Base(DeclarativeBase):
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        str: Text(),
        dict[str, Any]: JSONB(),
        list[str]: JSONB(),
    }


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str]
    settings: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    next_receipt_no: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(primary_key=True)  # Firebase の uid
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    email: Mapped[str]
    role: Mapped[str] = mapped_column(String)  # 'admin' | 'approver' | 'viewer'（DB の CHECK）
    display_name: Mapped[str]
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    source: Mapped[str]  # 'upload' | 'email'
    storage_path: Mapped[str]
    content_type: Mapped[str]
    page_count: Mapped[int]
    sha256: Mapped[str]
    received_at: Mapped[datetime] = mapped_column(server_default=_NOW)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    receipt_no: Mapped[int]
    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id"))
    stage: Mapped[str]
    status: Mapped[str]
    version: Mapped[int] = mapped_column(server_default=text("1"))
    lease_until: Mapped[datetime | None]
    review_reasons: Mapped[list[str]] = mapped_column(server_default=text("'[]'::jsonb"))
    ever_flagged: Mapped[bool] = mapped_column(server_default=text("false"))
    human_edited: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(server_default=_NOW)
    updated_at: Mapped[datetime] = mapped_column(server_default=_NOW)


class StageRun(Base):
    __tablename__ = "stage_runs"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"))
    stage: Mapped[str]
    attempt: Mapped[int]
    started_at: Mapped[datetime] = mapped_column(server_default=_NOW)
    finished_at: Mapped[datetime | None]
    outcome: Mapped[str | None]  # 'committed' | 'discarded' | 'failed'
    output: Mapped[dict[str, Any] | None]
    error: Mapped[str | None]


class Outbox(Base):
    __tablename__ = "outbox"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    kind: Mapped[str]  # 'task' | 'summary' | 'activity'
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"))
    stage: Mapped[str | None]
    attempt: Mapped[int | None]
    task_name: Mapped[str | None]
    payload: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(server_default=_NOW)
    sent_at: Mapped[datetime | None]
    last_error: Mapped[str | None]
