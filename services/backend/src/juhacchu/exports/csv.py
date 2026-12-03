"""CSV 出力（設計書9章）。出力の作成と、ダウンロードのたびの CSV の組み立て。

CSV は保存せず、`exports` の行（列の並びと文字コード）と確定した注文から毎回作る。確定した注文は
変わらないので、何度ダウンロードしても同じ内容になる。Cloud Storage への書き込みを
トランザクションの中でしないための判断。
"""

import codecs
import csv
import io
from datetime import date, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from juhacchu.db.models import Customer, Document, Export, Order, OrderLine, Product
from juhacchu.tenants.settings import load_settings

JST = ZoneInfo("Asia/Tokyo")
_GETA = "〓"


def _replace_unencodable(e: UnicodeError) -> tuple[str, int]:
    assert isinstance(e, UnicodeEncodeError)
    return _GETA * (e.end - e.start), e.end


codecs.register_error("juhacchu_geta", _replace_unencodable)


class NothingToExport(Exception):
    """確定していて、まだ出力していない注文が無い。"""


def pending_count(session: Session) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(Order)
            .where(Order.status == "confirmed", Order.export_id.is_(None))
        )
        or 0
    )


def create_export(session: Session, tenant_id: UUID, created_by: str, now: datetime) -> Export:
    """確定済みで未出力の注文を1つの出力にまとめる。呼び出し側が commit する。

    対象の注文を `FOR UPDATE` で取る（SKIP LOCKED にはしない）。同時に2つの出力が走ると、
    後の方は先の commit まで待ち、取り直した条件（export_id が空）で0件になって
    `NothingToExport` になる。SKIP LOCKED だと、後の方が先の出力の途中の注文を飛ばして
    「一部だけの出力」を作ってしまうため。
    """
    orders = session.scalars(
        select(Order)
        .where(Order.status == "confirmed", Order.export_id.is_(None))
        .order_by(Order.receipt_no)
        .with_for_update()
    ).all()
    if not orders:
        raise NothingToExport
    settings = load_settings(session, tenant_id)
    export = Export(
        rows=_resolve_rows(session, [o.id for o in orders]),
        tenant_id=tenant_id,
        created_by=created_by,
        created_at=now,
        encoding=settings.csv_encoding,
        columns=list(settings.csv_columns),
        order_count=len(orders),
    )
    session.add(export)
    session.flush()
    for order in orders:
        # 出力の記録だけで、注文の状態・内容は変わらないので version は上げない。
        # 確定した注文が変わらないことを前提にしている。確定後の編集や確定の取り消しを
        # 足すときは、そこで version を上げること。
        order.export_id = export.id
    session.flush()
    return export


def _date(d: date | None) -> str:
    return d.isoformat() if d is not None else ""


def _cell(v: object) -> str:
    return "" if v is None else str(v)


def _row(
    order: Order,
    received_at: datetime,
    customer: Customer | None,
    line: OrderLine | None,
    product: Product | None,
) -> dict[str, str]:
    unit_price = None
    if line is not None:
        unit_price = (
            line.unit_price
            if line.unit_price is not None
            else (product.unit_price if product is not None else None)
        )
    amount = (
        line.quantity * unit_price
        if line is not None and line.quantity is not None and unit_price is not None
        else None
    )
    return {
        "受注番号": str(order.receipt_no),
        "取引先コード": customer.code if customer else "",
        "取引先名": customer.name if customer else "",
        "注文番号": _cell(order.order_number),
        "受注日": _date(received_at.astimezone(JST).date()),
        "希望納期": _date(order.requested_date),
        "回答納期": _date(line.reply_date) if line else "",
        "行番号": _cell(line.line_no) if line else "",
        "品番": (product.code if product else _cell(line.raw_code)) if line else "",
        "品名": (product.name if product else line.raw_name) if line else "",
        "数量": _cell(line.quantity) if line else "",
        "単位": _cell(line.unit) if line else "",
        "単価": _cell(unit_price),
        "金額": _cell(amount),
    }


def _resolve_rows(session: Session, order_ids: list[UUID]) -> list[dict[str, str]]:
    """出力する行を、いまのマスタの値で1度だけ決める（14列すべて・行の順）。"""
    rows: Any = session.execute(
        select(Order, Document.received_at, Customer, OrderLine, Product)
        .join(Document, Document.id == Order.document_id)
        .outerjoin(Customer, Customer.id == Order.customer_id)
        .outerjoin(OrderLine, OrderLine.order_id == Order.id)
        .outerjoin(Product, Product.id == OrderLine.product_id)
        .where(Order.id.in_(order_ids))
        .order_by(Order.receipt_no, OrderLine.line_no)
    ).all()
    return [_row(*r) for r in rows]


def render_csv(export: Export) -> bytes:
    """出力に写してある行・列の並び・文字コードだけから CSV を作る（マスタは見ない）。"""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(export.columns)
    for values in export.rows:
        writer.writerow([values.get(c, "") for c in export.columns])
    text = buf.getvalue()
    if export.encoding == "utf-8-sig":
        return text.encode("utf-8-sig")
    return text.encode("cp932", errors="juhacchu_geta")


def export_filename(export: Export) -> str:
    return f"juchu-{export.created_at.astimezone(JST):%Y%m%d-%H%M}.csv"


def content_type(export: Export) -> str:
    charset = "UTF-8" if export.encoding == "utf-8-sig" else "Shift_JIS"
    return f"text/csv; charset={charset}"
