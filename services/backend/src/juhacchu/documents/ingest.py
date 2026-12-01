"""検証 → ページの画像化 → Blob 保存 → 短いトランザクションで DB に書く（設計書7.4）。"""

import hashlib
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import Engine, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from juhacchu.contract.api_schemas import DocumentUploadResponse
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Document, Order, Tenant
from juhacchu.documents.validate import render_pages, validate_upload
from juhacchu.pipeline.outbox import add_outbox
from juhacchu.pipeline.stages import Stage
from juhacchu.ports import BlobStore
from juhacchu.summaries.build import build_activity, build_order_summary

_CONTENT_TYPE = {
    "pdf": ("application/pdf", "pdf"),
    "png": ("image/png", "png"),
    "jpeg": ("image/jpeg", "jpg"),
    "tiff": ("image/tiff", "tiff"),
}


def _existing(session: Session, tenant_id: UUID, sha256: str) -> DocumentUploadResponse | None:
    row = session.execute(
        select(Document.id, Order.id, Order.receipt_no)
        .join(Order, (Order.document_id == Document.id) & (Order.tenant_id == Document.tenant_id))
        .where(Document.tenant_id == tenant_id, Document.sha256 == sha256)
    ).first()
    if row is None:
        return None
    return DocumentUploadResponse(
        document_id=row[0], order_id=row[1], receipt_no=row[2], duplicate=True
    )


def ingest_document(
    engine: Engine,
    blobs: BlobStore,
    *,
    tenant_id: UUID,
    data: bytes,
    filename: str,
    source: Literal["upload", "email"],
    now: datetime,
) -> DocumentUploadResponse:
    detected = validate_upload(data)  # 失敗したら何も保存しない
    sha256 = hashlib.sha256(data).hexdigest()
    with tenant_session(engine, tenant_id) as session:
        found = _existing(session, tenant_id, sha256)
    if found is not None:
        return found

    pages = render_pages(data, detected.kind)
    content_type, ext = _CONTENT_TYPE[detected.kind]
    document_id = uuid4()
    base = f"tenants/{tenant_id}/documents/{document_id}"
    blobs.put(f"{base}/original.{ext}", data, content_type)
    for i, png in enumerate(pages, start=1):
        blobs.put(f"{base}/pages/{i}.png", png, "image/png")

    try:
        with tenant_session(engine, tenant_id) as session:
            document = Document(
                id=document_id,
                tenant_id=tenant_id,
                source=source,
                storage_path=f"{base}/original.{ext}",
                content_type=content_type,
                page_count=detected.page_count,
                sha256=sha256,
                received_at=now,
            )
            session.add(document)
            # 一意制約違反はここで起きる（同時に同じファイルが来たとき）。採番はその後。
            session.flush()
            receipt_no = session.execute(
                update(Tenant)
                .where(Tenant.id == tenant_id)
                .values(next_receipt_no=Tenant.next_receipt_no + 1)
                .returning(Tenant.next_receipt_no - 1)
            ).scalar_one()
            order = Order(
                tenant_id=tenant_id,
                receipt_no=receipt_no,
                document_id=document_id,
                stage="intake",
                status="queued",
                updated_at=now,
            )
            session.add(order)
            session.flush()
            rows: list[
                tuple[
                    Literal["task", "summary", "activity"], str | None, int | None, BaseModel | None
                ]
            ] = [
                ("task", "intake", 1, None),
                ("summary", None, None, build_order_summary(order, document, now)),
                ("activity", None, None, build_activity(order, Stage.intake, "received", now)),
            ]
            for kind, stage, attempt, doc in rows:
                add_outbox(
                    session,
                    tenant_id=tenant_id,
                    kind=kind,
                    order_id=order.id,
                    stage=stage,
                    attempt=attempt,
                    payload=doc.model_dump(mode="json") if doc is not None else {},
                )
            return DocumentUploadResponse(
                document_id=document_id, order_id=order.id, receipt_no=receipt_no, duplicate=False
            )
    except IntegrityError:
        with tenant_session(engine, tenant_id) as session:
            found = _existing(session, tenant_id, sha256)
        if found is None:
            raise
        return found
