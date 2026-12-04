"""SQLAlchemy のモデル。正本のスキーマは `migrations/versions/` にある（ここはその写し）。

制約・RLS・権限はマイグレーションにだけ書く。列の一致は `tests/test_rls.py` で確かめる。
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

_NOW = text("now()")
_Date = date  # クラス内の列名 date が型 date を隠すので別名


class Base(DeclarativeBase):
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        str: Text(),
        dict[str, Any]: JSONB(),
        list[dict[str, Any]]: JSONB(),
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
    customer_id: Mapped[UUID | None] = mapped_column(ForeignKey("customers.id"))
    order_number: Mapped[str | None]
    requested_date: Mapped[date | None]
    header_confidence: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    attempt_floors: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    confirmed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    confirmed_at: Mapped[datetime | None]
    export_id: Mapped[UUID | None] = mapped_column(ForeignKey("exports.id"))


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
    input: Mapped[dict[str, Any] | None]
    model: Mapped[str | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    duration_ms: Mapped[int | None]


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


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    code: Mapped[str]
    name: Mapped[str]
    fax: Mapped[str | None]
    email: Mapped[str | None]


class Product(Base):
    __tablename__ = "products"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    code: Mapped[str]
    name: Mapped[str]
    unit: Mapped[str]
    unit_price: Mapped[int | None]
    kind: Mapped[str]  # 'stock' | 'make_to_order'（DB の CHECK）
    lead_time_days: Mapped[int | None]
    embedding: Mapped[list[float] | None] = mapped_column(Vector(768))
    embedded_text: Mapped[str | None]  # 埋め込みを作った元の文。変わったら作り直す印


class OrderLine(Base):
    __tablename__ = "order_lines"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"))
    line_no: Mapped[int]
    raw_name: Mapped[str]
    raw_code: Mapped[str | None]
    quantity: Mapped[int | None]
    unit: Mapped[str | None]
    unit_price: Mapped[int | None]
    product_id: Mapped[UUID | None] = mapped_column(ForeignKey("products.id"))
    reply_date: Mapped[date | None]
    confidence: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    match_candidates: Mapped[list[dict[str, Any]]] = mapped_column(
        server_default=text("'[]'::jsonb")
    )
    product_locked: Mapped[bool] = mapped_column(server_default=text("false"))  # 人が品番を決めた
    # 人が承認で回答納期を入れた（在庫係は上書きしない）
    reply_date_locked: Mapped[bool] = mapped_column(server_default=text("false"))
    # 在庫係の結果（0007。allocated・short など）。在庫係がまだ・仮引当を戻した明細は NULL
    allocation_outcome: Mapped[str | None]


class Review(Base):
    __tablename__ = "reviews"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str]  # 'approve' | 'reject' | 'retry'（DB の CHECK）
    changes: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    comment: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=_NOW)


class ReplyDraft(Base):
    __tablename__ = "reply_drafts"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"))
    body: Mapped[str]
    updated_at: Mapped[datetime] = mapped_column(server_default=_NOW)


class Export(Base):
    __tablename__ = "exports"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=_NOW)
    encoding: Mapped[str]  # 'shift_jis' | 'utf-8-sig'（DB の CHECK）
    columns: Mapped[list[str]]  # 出力した時点の列の並び
    order_count: Mapped[int]
    reflected_in_import_id: Mapped[UUID | None]
    # 出力した時点の CSV の行（14列すべての値。行の順）。マスタを後で直しても内容が変わらない
    rows: Mapped[list[dict[str, Any]]] = mapped_column(server_default=text("'[]'::jsonb"))


class InventoryImport(Base):
    __tablename__ = "inventory_imports"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    file_name: Mapped[str]
    content_type: Mapped[str]
    storage_path: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="draft")  # draft | applied | discarded
    version: Mapped[int] = mapped_column(server_default="1")
    as_of: Mapped[datetime | None]
    rows: Mapped[list[dict[str, Any]]] = mapped_column(server_default=text("'[]'::jsonb"))
    unreadable_rows: Mapped[list[dict[str, Any]]] = mapped_column(
        server_default=text("'[]'::jsonb")
    )
    unknown_codes: Mapped[list[str]] = mapped_column(server_default=text("'[]'::jsonb"))
    reflected_export_ids: Mapped[list[str]] = mapped_column(server_default=text("'[]'::jsonb"))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=_NOW)
    applied_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    applied_at: Mapped[datetime | None]


class Inventory(Base):
    __tablename__ = "inventory"

    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("products.id"), primary_key=True)
    on_hand: Mapped[int]
    as_of: Mapped[datetime]


class Allocation(Base):
    __tablename__ = "allocations"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"))
    order_line_id: Mapped[UUID] = mapped_column(ForeignKey("order_lines.id"))
    product_id: Mapped[UUID] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=_NOW)
    cleared_at: Mapped[datetime | None]  # 仮引当を戻した時刻（DELETE はしない）


class InboundSchedule(Base):
    __tablename__ = "inbound_schedules"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    product_id: Mapped[UUID] = mapped_column(ForeignKey("products.id"))
    date: Mapped[_Date]
    quantity: Mapped[int]
