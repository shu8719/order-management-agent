"""在庫表の取り込み: 下書き（設計書7.4: 受け取り → 処理 → 書き込み）と反映（11.5）。

下書き: 原本の保存（Blob）はトランザクションの外。DB に書くのは最後の 1 回だけで、書けなかった
ときは保存した原本が残る（`documents.ingest` と同じ。どこからも参照されない）。在庫・仮引当には
触らない。

反映（`apply`）: 1つのトランザクションで、次の順にロックする（在庫係・在庫の画面と同じ
「注文 → 在庫の行を品番IDの順」を崩さない）。
1. 取り込みの行（`FOR UPDATE`）。状態と版番号を確かめる。
2. 選ばれた出力の行（ID の順に `FOR UPDATE`）。同じ出力を2つの取り込みが同時に反映できない。
3. その出力の注文の行（ID の順に `FOR UPDATE`）。仮引当を戻す前に注文を押さえる
   （`release_allocations` の約束。在庫係は注文 → 在庫の順なので、在庫より前に取る）。
4. 在庫の行（品番IDの順）。1つの `INSERT ... SELECT ... ORDER BY product_id ON CONFLICT DO
   UPDATE ... WHERE false` で、ある行はロックだけ（更新しない）、無い行は作る。ある行・無い行を
   混ぜて品番IDの順に1回で取るので、在庫係（ある行だけを順に `FOR UPDATE`）とも、在庫の画面の
   書き込み（`INSERT ... ON CONFLICT` を品番IDの順）とも、輪にならない。同時に同じ品番の行を
   作っても、ON CONFLICT が相手の確定を待ってからロックに回るので、一意制約の違反にならない。
"""

import re
import unicodedata
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from juhacchu.contract.api_schemas import (
    ApplyImportRequest,
    InventoryColumnMap,
    InventoryDiffRow,
    InventoryImportDraft,
    UnreadableRow,
)
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Export, Inventory, InventoryImport, Order, Product
from juhacchu.inventory.parse import ColumnMap, parse_inventory_file
from juhacchu.masters.service import RowError, RowErrors
from juhacchu.pipeline.allocation import release_allocations
from juhacchu.pipeline.normalize import normalize_code
from juhacchu.ports import BlobStore
from juhacchu.tenants.masters import INT_MAX
from juhacchu.tenants.settings import load_settings

MAKE_TO_ORDER_REASON = "受注生産品のため在庫を持たない"
LIST_LIMIT = 20

_XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_UNSAFE = re.compile(r"[^\w.\-]+")
_JST = ZoneInfo("Asia/Tokyo")

# ある行はロックだけ（WHERE false で更新しない。ロックは取る）、無い行は新しい数で作る。
# 品番IDの順に1つの文で（在庫係・在庫の画面の書き込みと同じ順）。作った行の品番IDを返す。
_LOCK_OR_CREATE_INVENTORY = text(
    "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
    " SELECT :t, u.product_id, u.on_hand, :as_of"
    " FROM unnest(CAST(:ids AS uuid[]), CAST(:qs AS integer[])) AS u(product_id, on_hand)"
    " ORDER BY u.product_id"
    " ON CONFLICT (tenant_id, product_id) DO UPDATE SET on_hand = EXCLUDED.on_hand WHERE false"
    " RETURNING product_id"
)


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


def _lock_draft(session: Session, import_id: UUID, version: int) -> InventoryImport:
    """取り込みの行を `FOR UPDATE` で取り、版番号と状態（下書き）を確かめる。"""
    row = session.scalars(
        select(InventoryImport).where(InventoryImport.id == import_id).with_for_update()
    ).one_or_none()
    if row is None:
        raise ImportNotFound(str(import_id))
    if row.version != version:
        raise ImportConflict("version_conflict", row.version)
    if row.status != "draft":
        raise ImportConflict("invalid_state", row.version)
    return row


def _resolve_rows(session: Session, rows: list[InventoryDiffRow]) -> list[tuple[UUID, str, int]]:
    """人が直した行を（品番ID, 品番 code, 新しい数）にする。品番 code と `new` だけを見る。"""
    products = {normalize_code(p.code): p for p in session.scalars(select(Product))}
    errors: list[RowError] = []
    seen: dict[UUID, int] = {}
    resolved: list[tuple[UUID, str, int]] = []
    for i, r in enumerate(rows):
        product = products.get(normalize_code(r.product_code))
        if product is None:
            errors.append(RowError(i, "product_code", "この品番はマスタにありません", "rows"))
        elif product.kind != "stock":
            errors.append(RowError(i, "product_code", MAKE_TO_ORDER_REASON, "rows"))
        elif product.id in seen:
            message = f"品番が {seen[product.id] + 1} 件目と重なっています"
            errors.append(RowError(i, "product_code", message, "rows"))
        else:
            seen[product.id] = i
            resolved.append((product.id, product.code, r.new))
        if not 0 <= r.new <= INT_MAX:
            message = f"new は 0 以上の整数にしてください（{r.new}）"
            errors.append(RowError(i, "new", message, "rows"))
    if errors:
        raise RowErrors(errors)
    return resolved


def _lock_exports(session: Session, export_ids: list[UUID], version: int) -> list[Export]:
    """選ばれた出力を ID の順にロックする。見えない（無い・別の会社）か反映済みなら 409。"""
    wanted = sorted(set(export_ids))
    if not wanted:
        return []
    exports = list(
        session.scalars(
            select(Export).where(Export.id.in_(wanted)).order_by(Export.id).with_for_update()
        )
    )
    if len(exports) != len(wanted) or any(e.reflected_in_import_id is not None for e in exports):
        raise ImportConflict("invalid_state", version)
    return exports


def _write_inventory(
    session: Session,
    tenant_id: UUID,
    resolved: list[tuple[UUID, str, int]],
    as_of: datetime,
) -> dict[UUID, int | None]:
    """在庫の行を品番IDの順にロックして（無ければ作って）新しい数を書く。前の数を返す。"""
    if not resolved:
        return {}
    ids = [pid for pid, _, _ in resolved]
    created = set(
        session.execute(
            _LOCK_OR_CREATE_INVENTORY,
            {"t": tenant_id, "ids": ids, "qs": [q for _, _, q in resolved], "as_of": as_of},
        ).scalars()
    )
    # ロックを取った後の新しい文で読む（ロックした行は、確定済みの最新の値）
    before: dict[UUID, int | None] = {
        pid: q
        for pid, q in session.execute(
            select(Inventory.product_id, Inventory.on_hand).where(
                Inventory.product_id.in_([p for p in ids if p not in created])
            )
        )
    }
    for pid in created:
        before[pid] = None
    session.execute(
        text(
            "UPDATE inventory i SET on_hand = u.on_hand, as_of = :as_of"
            " FROM unnest(CAST(:ids AS uuid[]), CAST(:qs AS integer[])) AS u(product_id, on_hand)"
            " WHERE i.tenant_id = :t AND i.product_id = u.product_id"
        ),
        {
            "t": tenant_id,
            "ids": [pid for pid, _, _ in resolved if pid not in created],
            "qs": [q for pid, _, q in resolved if pid not in created],
            "as_of": as_of,
        },
    )
    return before


def apply(
    session: Session,
    tenant_id: UUID,
    import_id: UUID,
    request: ApplyImportRequest,
    *,
    uid: str,
    now: datetime,
) -> InventoryImportDraft:
    """下書きを反映する（ロックの順はこのモジュールの説明）。呼び出し元が commit する。

    断るとき: 見えない → `ImportNotFound`、版番号・状態・出力の誤り → `ImportConflict`、
    行の誤り → `RowErrors`（行の位置付き）。どれも何も書かない（トランザクションごと捨てる）。
    """
    row = _lock_draft(session, import_id, request.version)
    resolved = _resolve_rows(session, request.rows)
    exports = _lock_exports(session, request.reflected_export_ids, row.version)
    export_ids = [e.id for e in exports]

    if export_ids:
        orders = session.scalars(
            select(Order.id)
            .where(Order.export_id.in_(export_ids))
            .order_by(Order.id)
            .with_for_update()
        ).all()
        for order_id in orders:
            release_allocations(session, order_id, now)

    as_of = request.as_of or now
    if as_of.tzinfo is None:  # 時刻帯の無い日時は日本時間として読む（在庫の画面と同じ）
        as_of = as_of.replace(tzinfo=_JST)
    as_of = as_of.astimezone(UTC)
    before = _write_inventory(session, tenant_id, resolved, as_of)

    for export in exports:
        export.reflected_in_import_id = row.id
    row.rows = [
        InventoryDiffRow(
            product_id=pid,
            product_code=code,
            current=before[pid],
            new=new,
            unchanged=before[pid] == new,
        ).model_dump(mode="json")
        for pid, code, new in resolved
    ]
    row.as_of = as_of
    row.status = "applied"
    row.applied_by = uid
    row.applied_at = now
    row.reflected_export_ids = [str(i) for i in export_ids]
    row.version += 1
    session.flush()
    return _to_draft(row)
