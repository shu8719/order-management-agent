"""在庫表の取り込みの下書き（設計書7.4: 受け取り → 処理 → 書き込み）。

原本の保存（Blob）はトランザクションの外。DB に書くのは最後の 1 回だけで、書けなかったときは
保存した原本が残る（`documents.ingest` と同じ。どこからも参照されない）。在庫・仮引当には触らない
（反映は別の操作）。
"""

import re
import unicodedata
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from juhacchu.contract.api_schemas import (
    InventoryColumnMap,
    InventoryDiffRow,
    InventoryImportDraft,
    UnreadableRow,
)
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Inventory, InventoryImport, Product
from juhacchu.inventory.parse import ColumnMap, parse_inventory_file
from juhacchu.pipeline.normalize import normalize_code
from juhacchu.ports import BlobStore
from juhacchu.tenants.settings import load_settings

MAKE_TO_ORDER_REASON = "受注生産品のため在庫を持たない"
LIST_LIMIT = 20

_XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_UNSAFE = re.compile(r"[^\w.\-]+")


class ImportNotFound(Exception):
    """下書きが見えない（ID の誤り、または別の会社のもので RLS に隠れている）。404 にする。"""


class ImportConflict(Exception):
    """版番号が違う、または下書きでない。409（`ConflictResponse`）にする。"""

    def __init__(self, code: Literal["version_conflict", "invalid_state"], current_version: int):
        super().__init__(code)
        self.code: Literal["version_conflict", "invalid_state"] = code
        self.current_version = current_version


def safe_file_name(name: str) -> str:
    """Blob のパスに使える名前にする（ディレクトリ部分・記号・先頭の点を除く）。"""
    base = re.split(r"[\\/]", unicodedata.normalize("NFKC", name))[-1]
    cleaned = _UNSAFE.sub("_", base).strip("._")
    return cleaned[:100] or "inventory"


def _column_map(m: InventoryColumnMap) -> ColumnMap:
    return ColumnMap(code=m.code, quantity=m.quantity, sheet=m.sheet, header_row=m.header_row)


def _to_draft(row: InventoryImport) -> InventoryImportDraft:
    return InventoryImportDraft(
        id=row.id,
        status=row.status,  # pyright: ignore[reportArgumentType]  # DB の CHECK が保証
        file_name=row.file_name,
        version=row.version,
        as_of=row.as_of,
        created_at=row.created_at,
        applied_at=row.applied_at,
        rows=[InventoryDiffRow.model_validate(r) for r in row.rows],
        unreadable_rows=[UnreadableRow.model_validate(r) for r in row.unreadable_rows],
        unknown_codes=list(row.unknown_codes),
        reflected_export_ids=[UUID(i) for i in row.reflected_export_ids],
    )


def create_draft(
    engine: Engine,
    blobs: BlobStore,
    *,
    tenant_id: UUID,
    uid: str,
    data: bytes,
    file_name: str,
    now: datetime,
) -> InventoryImportDraft:
    """読んで差分を作り、下書きとして保存する。断るときは `ParseRejected`（何も保存しない）。"""
    with tenant_session(engine, tenant_id) as session:
        column_map = _column_map(load_settings(session, tenant_id).inventory_column_map)
        products = {normalize_code(p.code): p for p in session.scalars(select(Product))}
        current = {i.product_id: i.on_hand for i in session.scalars(select(Inventory))}
        # セッションを閉じた後も使えるよう、必要な値だけ取り出す
        known = {code: (p.id, p.code, p.kind) for code, p in products.items()}

    sheet = parse_inventory_file(data, file_name, column_map)  # 断るなら、ここで何も保存せず終わる

    rows: list[InventoryDiffRow] = []
    unreadable = [UnreadableRow(row_no=n, raw=raw, reason=why) for n, raw, why in sheet.unreadable]
    unknown: list[str] = []
    for row_no, code, quantity in sheet.rows:
        found = known.get(code)
        if found is None:
            if code not in unknown:
                unknown.append(code)
        elif found[2] == "make_to_order":
            unreadable.append(UnreadableRow(row_no=row_no, raw=code, reason=MAKE_TO_ORDER_REASON))
        else:
            product_id, product_code, _ = found
            before = current.get(product_id)
            rows.append(
                InventoryDiffRow(
                    product_id=product_id,
                    product_code=product_code,
                    current=before,
                    new=quantity,
                    unchanged=before == quantity,
                )
            )
    unreadable.sort(key=lambda u: u.row_no)

    import_id = uuid4()
    content_type = _XLSX_CONTENT_TYPE if data.startswith(b"PK\x03\x04") else "text/csv"
    path = f"tenants/{tenant_id}/inventory-imports/{import_id}/{safe_file_name(file_name)}"
    blobs.put(path, data, content_type)

    with tenant_session(engine, tenant_id) as session:
        row = InventoryImport(
            id=import_id,
            tenant_id=tenant_id,
            file_name=file_name,
            content_type=content_type,
            storage_path=path,
            as_of=now,
            rows=[r.model_dump(mode="json") for r in rows],
            unreadable_rows=[u.model_dump(mode="json") for u in unreadable],
            unknown_codes=unknown,
            created_by=uid,
        )
        session.add(row)
        session.flush()
        session.refresh(row)  # サーバー側の既定値（status・version・created_at）を読む
        return _to_draft(row)


def get_draft(session: Session, import_id: UUID) -> InventoryImportDraft:
    row = session.get(InventoryImport, import_id)
    if row is None:
        raise ImportNotFound(str(import_id))
    return _to_draft(row)


def list_drafts(session: Session) -> list[InventoryImportDraft]:
    rows = session.scalars(
        select(InventoryImport)
        .order_by(InventoryImport.created_at.desc(), InventoryImport.id)
        .limit(LIST_LIMIT)
    )
    return [_to_draft(r) for r in rows]


def discard(session: Session, import_id: UUID, version: int) -> InventoryImportDraft:
    row = session.scalars(
        select(InventoryImport).where(InventoryImport.id == import_id).with_for_update()
    ).one_or_none()
    if row is None:
        raise ImportNotFound(str(import_id))
    if row.version != version:
        raise ImportConflict("version_conflict", row.version)
    if row.status != "draft":
        raise ImportConflict("invalid_state", row.version)
    row.status = "discarded"
    row.version += 1
    session.flush()
    return _to_draft(row)
