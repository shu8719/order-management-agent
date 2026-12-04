"""品番・取引先・在庫の画面向けの読み書き（PUT /products・/customers・/inventory、GET /inventory）。

誤りは `RowErrors`（FastAPI の検証エラーと同じ形
`{loc: ["body", 行の位置, 項目名], msg, type}`）で返し、1件でもあれば何も書かない。
送られなかった行は消さない（juhacchu_app に DELETE が無いため）。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from juhacchu.contract.api_schemas import (
    CustomerIn,
    IncomingOut,
    InventoryEdit,
    InventoryItemOut,
    ProductIn,
)
from juhacchu.tenants.masters import INT_MAX, KINDS

_JST = ZoneInfo("Asia/Tokyo")


@dataclass(frozen=True)
class RowError:
    index: int
    field: str
    message: str
    within: str | None = None  # 体の中の一覧の名前（例: 反映の体の "rows"）。無ければ体そのもの

    def as_detail(self) -> dict[str, Any]:
        path = ["body", self.within] if self.within is not None else ["body"]
        return {
            "loc": [*path, self.index, self.field],
            "msg": self.message,
            "type": "value_error",
        }


class RowErrors(ValueError):
    def __init__(self, errors: list[RowError]) -> None:
        super().__init__("; ".join(f"{e.index}.{e.field}: {e.message}" for e in errors))
        self.errors = errors


def _check_codes(codes: Sequence[str], errors: list[RowError]) -> None:
    seen: dict[str, int] = {}
    for i, code in enumerate(codes):
        key = code.strip()
        if not key:
            errors.append(RowError(i, "code", "code が空です"))
        elif key in seen:
            errors.append(RowError(i, "code", f"code が {seen[key] + 1} 件目と重なっています"))
        else:
            seen[key] = i


def _check_nonempty(i: int, field: str, value: str, errors: list[RowError]) -> None:
    if not value.strip():
        errors.append(RowError(i, field, f"{field} が空です"))


def _check_int(i: int, field: str, value: int | None, errors: list[RowError]) -> None:
    if value is not None and not 0 <= value <= INT_MAX:
        errors.append(RowError(i, field, f"{field} は 0 以上の整数にしてください（{value}）"))


_UPSERT_PRODUCT = text(
    "INSERT INTO products (tenant_id, code, name, unit, unit_price, kind, lead_time_days)"
    " VALUES (:t, :code, :name, :unit, :unit_price, :kind, :lead_time_days)"
    " ON CONFLICT (tenant_id, code) DO UPDATE SET"
    " name = EXCLUDED.name, unit = EXCLUDED.unit, unit_price = EXCLUDED.unit_price,"
    " kind = EXCLUDED.kind, lead_time_days = EXCLUDED.lead_time_days,"
    # 名前が変わったら埋め込みを空にする（照合係が作り直す）。code は鍵なので変わらない
    " embedding = CASE WHEN products.name IS DISTINCT FROM EXCLUDED.name"
    " THEN NULL ELSE products.embedding END,"
    " embedded_text = CASE WHEN products.name IS DISTINCT FROM EXCLUDED.name"
    " THEN NULL ELSE products.embedded_text END"
)
_UPSERT_CUSTOMER = text(
    "INSERT INTO customers (tenant_id, code, name, fax, email)"
    " VALUES (:t, :code, :name, :fax, :email)"
    " ON CONFLICT (tenant_id, code) DO UPDATE SET"
    " name = EXCLUDED.name, fax = EXCLUDED.fax, email = EXCLUDED.email"
)
_UPSERT_INVENTORY = text(
    "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
    " VALUES (:t, :product_id, :on_hand, :as_of)"
    " ON CONFLICT (tenant_id, product_id) DO UPDATE"
    " SET on_hand = EXCLUDED.on_hand, as_of = EXCLUDED.as_of"
)


def put_products(session: Session, tenant_id: UUID, rows: list[ProductIn]) -> None:
    errors: list[RowError] = []
    _check_codes([r.code for r in rows], errors)
    for i, r in enumerate(rows):
        _check_nonempty(i, "name", r.name, errors)
        _check_nonempty(i, "unit", r.unit, errors)
        if r.kind not in KINDS:  # 型で弾かれるが、ここでも守る
            errors.append(RowError(i, "kind", "kind は stock か make_to_order にしてください"))
        _check_int(i, "unit_price", r.unit_price, errors)
        _check_int(i, "lead_time_days", r.lead_time_days, errors)
    if errors:
        raise RowErrors(errors)
    for r in rows:
        session.execute(
            _UPSERT_PRODUCT,
            {
                "t": tenant_id,
                "code": r.code.strip(),
                "name": r.name.strip(),
                "unit": r.unit.strip(),
                "unit_price": r.unit_price,
                "kind": r.kind,
                "lead_time_days": r.lead_time_days,
            },
        )


def put_customers(session: Session, tenant_id: UUID, rows: list[CustomerIn]) -> None:
    errors: list[RowError] = []
    _check_codes([r.code for r in rows], errors)
    for i, r in enumerate(rows):
        _check_nonempty(i, "name", r.name, errors)
    if errors:
        raise RowErrors(errors)
    for r in rows:
        session.execute(
            _UPSERT_CUSTOMER,
            {
                "t": tenant_id,
                "code": r.code.strip(),
                "name": r.name.strip(),
                "fax": r.fax or None,
                "email": r.email or None,
            },
        )


def put_inventory(
    session: Session, tenant_id: UUID, rows: list[InventoryEdit], now: datetime
) -> None:
    errors: list[RowError] = []
    known = set(
        session.execute(
            text("SELECT id FROM products WHERE tenant_id = :t"), {"t": tenant_id}
        ).scalars()
    )
    seen: dict[UUID, int] = {}
    for i, r in enumerate(rows):
        if r.product_id not in known:
            errors.append(RowError(i, "product_id", "この品番はマスタにありません"))
        elif r.product_id in seen:
            errors.append(
                RowError(i, "product_id", f"品番が {seen[r.product_id] + 1} 件目と重なっています")
            )
        else:
            seen[r.product_id] = i
        if not 0 <= r.on_hand <= INT_MAX:
            errors.append(
                RowError(i, "on_hand", f"on_hand は 0 以上の整数にしてください（{r.on_hand}）")
            )
    if errors:
        raise RowErrors(errors)
    # 品番IDの順に書く（在庫係が在庫の行を FOR UPDATE する順と同じにし、デッドロックを避ける）
    for r in sorted(rows, key=lambda r: r.product_id):
        as_of = r.as_of or now
        if as_of.tzinfo is None:  # 時刻帯の無い日時は日本時間として読む（CSV 取り込みと同じ）
            as_of = as_of.replace(tzinfo=_JST)
        session.execute(
            _UPSERT_INVENTORY,
            {"t": tenant_id, "product_id": r.product_id, "on_hand": r.on_hand, "as_of": as_of},
        )


def provisional_sums(
    session: Session,
    product_ids: Sequence[UUID] | None = None,
    *,
    exclude_order: UUID | None = None,
) -> dict[UUID, int]:
    """品番ごとの有効な仮引当の合計（1回の問い合わせ）。`exclude_order` の引当は数えない。"""
    sql = (
        "SELECT product_id, sum(quantity)::int FROM allocations WHERE cleared_at IS NULL"
        " AND (CAST(:ex AS uuid) IS NULL OR order_id <> :ex)"
        " AND (CAST(:ids AS uuid[]) IS NULL OR product_id = ANY(CAST(:ids AS uuid[])))"
        " GROUP BY product_id"
    )
    ids = None if product_ids is None else list(product_ids)
    return {pid: q for pid, q in session.execute(text(sql), {"ex": exclude_order, "ids": ids})}


def incoming_by_product(
    session: Session, now: datetime, product_ids: Sequence[UUID] | None = None
) -> dict[UUID, list[IncomingOut]]:
    """今日（日本時間）以降の入荷予定を品番ごとに、日付の順で（1回の問い合わせ）。"""
    today: date = now.astimezone(_JST).date()
    incoming: dict[UUID, list[IncomingOut]] = {}
    for product_id, day, quantity in session.execute(
        text(
            "SELECT product_id, date, quantity FROM inbound_schedules WHERE date >= :today"
            " AND (CAST(:ids AS uuid[]) IS NULL OR product_id = ANY(CAST(:ids AS uuid[])))"
            " ORDER BY date, quantity"
        ),
        {"today": today, "ids": None if product_ids is None else list(product_ids)},
    ):
        incoming.setdefault(product_id, []).append(IncomingOut(date=day, quantity=quantity))
    return incoming


def list_inventory(session: Session, now: datetime) -> list[InventoryItemOut]:
    """在庫の行がある品番だけ、品番 code の順。入荷予定は今日（日本時間）以降。"""
    rows = session.execute(
        text(
            "SELECT i.product_id, i.on_hand, i.as_of FROM inventory i JOIN products p"
            " ON p.tenant_id = i.tenant_id AND p.id = i.product_id ORDER BY p.code"
        )
    ).all()
    provisional = provisional_sums(session)
    incoming = incoming_by_product(session, now)
    return [
        InventoryItemOut(
            product_id=product_id,
            on_hand=on_hand,
            as_of=as_of.astimezone(UTC),
            provisional=provisional.get(product_id, 0),
            incoming=incoming.get(product_id, []),
        )
        for product_id, on_hand, as_of in rows
    ]
