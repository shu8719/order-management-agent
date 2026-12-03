"""取引先と品番マスタを CSV から入れる（運営者の CLI `load-masters` から使う）。

段3で画面からの登録（PUT /customers・PUT /products）が入るまで、本番の会社にマスタを入れる入口。
`juhacchu_operator`（BYPASSRLS）で、指定した会社の行として書く。

- 取引先: `code,name[,fax,email]`
- 品番: `code,name,unit,unit_price,kind[,lead_time_days]`（kind は stock か make_to_order。
  unit_price・lead_time_days は空でもよい）
- 在庫: `code,on_hand,as_of`（品番は code で引く。as_of は日付か日時。日付だけなら日本時間の0時。
  (会社, 品番) で上書き）
- 入荷予定: `code,date,quantity`（その会社の分を入れ直す。同じ (code, date) は後の行の数量）

1行目は見出し（列の順は問わない）。(会社, code) で上書きし、CSV に無い行はそのまま残す。
すべての行を先に確かめ、1行でも誤りがあれば何も書かない（行番号付きで誤りをまとめて返す）。
"""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, Engine, TextClause, text

_INT_MAX = 2**31 - 1
_KINDS = ("stock", "make_to_order")
_JST = ZoneInfo("Asia/Tokyo")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class _Spec:
    label: str
    required: tuple[str, ...]
    optional: tuple[str, ...]


CUSTOMER_SPEC = _Spec("customers", ("code", "name"), ("fax", "email"))
PRODUCT_SPEC = _Spec(
    "products", ("code", "name", "unit", "unit_price", "kind"), ("lead_time_days",)
)
INVENTORY_SPEC = _Spec("inventory", ("code", "on_hand", "as_of"), ())
INBOUND_SPEC = _Spec("inbound", ("code", "date", "quantity"), ())


class MasterCsvError(ValueError):
    """CSV に誤りがある。`errors` は行番号付きの文（1行目は見出し）。"""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors


class UnknownTenant(LookupError):
    pass


@dataclass(frozen=True)
class Counts:
    inserted: int = 0
    updated: int = 0


@dataclass(frozen=True)
class LoadResult:
    customers: Counts
    products: Counts
    inventory: Counts = Counts()
    inbound: Counts = Counts()


def decode_csv(data: bytes) -> str:
    """UTF-8（BOM 付きも）を先に試し、だめなら Shift_JIS（cp932。Excel の既定）で読む。"""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp932")


Row = dict[str, str | int | None]


def _optional_int(value: str, name: str, where: str, errors: list[str]) -> int | None:
    if value == "":
        return None
    if value.isascii() and value.isdigit() and int(value) <= _INT_MAX:
        return int(value)
    errors.append(f"{where}: {name} は 0 以上の整数にしてください（{value}）")
    return None


def _parse(content: str, spec: _Spec, errors: list[str]) -> list[Row]:
    reader = csv.reader(io.StringIO(content))
    header = next(reader, None)
    if header is None or not any(h.strip() for h in header):
        errors.append(f"{spec.label}: 見出しの行がありません")
        return []
    columns = [h.strip() for h in header]
    known = spec.required + spec.optional
    for name in spec.required:
        if name not in columns:
            errors.append(f"{spec.label} 1行目: 列 {name} がありません")
    for name in columns:
        if name not in known:
            errors.append(f"{spec.label} 1行目: 知らない列です（{name}）")
    if any(e.startswith(f"{spec.label} 1行目") for e in errors):
        return []

    rows: list[Row] = []
    first_seen: dict[str, int] = {}
    for line_no, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue  # 空行は飛ばす
        where = f"{spec.label} {line_no}行目"
        if len(values) > len(columns):
            errors.append(f"{where}: 列が見出しより多いです")
            continue
        raw = {c: (values[i].strip() if i < len(values) else "") for i, c in enumerate(columns)}
        row: Row = {}
        for name in ("code", "name") + (("unit",) if spec is PRODUCT_SPEC else ()):
            if raw[name] == "":
                errors.append(f"{where}: {name} が空です")
            row[name] = raw[name]
        if spec is CUSTOMER_SPEC:
            row["fax"] = raw.get("fax") or None
            row["email"] = raw.get("email") or None
        else:
            row["unit_price"] = _optional_int(raw["unit_price"], "unit_price", where, errors)
            if raw["kind"] not in _KINDS:
                errors.append(
                    f"{where}: kind は stock か make_to_order にしてください（{raw['kind']}）"
                )
            row["kind"] = raw["kind"]
            row["lead_time_days"] = _optional_int(
                raw.get("lead_time_days", ""), "lead_time_days", where, errors
            )
        code = raw["code"]
        if code:
            if code in first_seen:
                errors.append(f"{where}: code {code} が {first_seen[code]}行目と重なっています")
            else:
                first_seen[code] = line_no
        rows.append(row)
    return rows


def _int_at_least(value: str, minimum: int, name: str, where: str, errors: list[str]) -> int | None:
    if value.isascii() and value.isdigit() and minimum <= int(value) <= _INT_MAX:
        return int(value)
    errors.append(f"{where}: {name} は {minimum} 以上の整数にしてください（{value}）")
    return None


def _parse_as_of(value: str) -> datetime | None:
    try:
        if _DATE.fullmatch(value):
            return datetime.combine(date.fromisoformat(value), datetime.min.time(), tzinfo=_JST)
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=_JST)


def _parse_stock_csv(
    content: str, spec: _Spec, known_codes: set[str], errors: list[str]
) -> list[Row]:
    """在庫（inventory）・入荷予定（inbound）。品番は known_codes にあるものだけ。"""
    reader = csv.reader(io.StringIO(content))
    header = next(reader, None)
    if header is None or not any(h.strip() for h in header):
        errors.append(f"{spec.label}: 見出しの行がありません")
        return []
    columns = [h.strip() for h in header]
    before = len(errors)
    for name in spec.required:
        if name not in columns:
            errors.append(f"{spec.label} 1行目: 列 {name} がありません")
    for name in columns:
        if name not in spec.required:
            errors.append(f"{spec.label} 1行目: 知らない列です（{name}）")
    if len(errors) > before:
        return []

    inventory = spec is INVENTORY_SPEC
    rows: dict[str | tuple[str, date], Row] = {}
    first_seen: dict[str, int] = {}
    for line_no, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue
        where = f"{spec.label} {line_no}行目"
        if len(values) > len(columns):
            errors.append(f"{where}: 列が見出しより多いです")
            continue
        raw = {c: (values[i].strip() if i < len(values) else "") for i, c in enumerate(columns)}
        code = raw["code"]
        ok = True
        if code == "":
            errors.append(f"{where}: code が空です")
            ok = False
        elif code not in known_codes:
            errors.append(f"{where}: 品番 {code} はマスタにありません")
            ok = False
        row: Row = {"code": code}
        if inventory:
            on_hand = _int_at_least(raw["on_hand"], 0, "on_hand", where, errors)
            as_of = _parse_as_of(raw["as_of"])
            if as_of is None:
                errors.append(f"{where}: as_of は日付か日時にしてください（{raw['as_of']}）")
            if code and code in first_seen:
                errors.append(f"{where}: code {code} が {first_seen[code]}行目と重なっています")
                ok = False
            elif code:
                first_seen[code] = line_no
            row["on_hand"], row["as_of"] = on_hand, as_of  # type: ignore[assignment]
            ok = ok and on_hand is not None and as_of is not None
            key: str | tuple[str, date] = code
        else:
            day: date | None = None
            if _DATE.fullmatch(raw["date"]):
                try:
                    day = date.fromisoformat(raw["date"])
                except ValueError:
                    day = None
            if day is None:
                errors.append(f"{where}: date は YYYY-MM-DD の日付にしてください（{raw['date']}）")
            quantity = _int_at_least(raw["quantity"], 1, "quantity", where, errors)
            row["date"], row["quantity"] = day, quantity  # type: ignore[assignment]
            ok = ok and day is not None and quantity is not None
            key = (code, day) if day is not None else code
        if ok:
            rows[key] = row  # 同じ (code, date) は後の行が勝つ
    return list(rows.values())


_UPSERT_CUSTOMER = text(
    "INSERT INTO customers (tenant_id, code, name, fax, email)"
    " VALUES (:t, :code, :name, :fax, :email)"
    " ON CONFLICT (tenant_id, code) DO UPDATE"
    " SET name = EXCLUDED.name, fax = EXCLUDED.fax, email = EXCLUDED.email"
    " RETURNING (xmax = 0) AS inserted"
)
_UPSERT_PRODUCT = text(
    "INSERT INTO products (tenant_id, code, name, unit, unit_price, kind, lead_time_days)"
    " VALUES (:t, :code, :name, :unit, :unit_price, :kind, :lead_time_days)"
    " ON CONFLICT (tenant_id, code) DO UPDATE"
    " SET name = EXCLUDED.name, unit = EXCLUDED.unit, unit_price = EXCLUDED.unit_price,"
    " kind = EXCLUDED.kind, lead_time_days = EXCLUDED.lead_time_days"
    " RETURNING (xmax = 0) AS inserted"
)


_UPSERT_INVENTORY = text(
    "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
    " SELECT :t, id, :on_hand, :as_of FROM products WHERE tenant_id = :t AND code = :code"
    " ON CONFLICT (tenant_id, product_id) DO UPDATE"
    " SET on_hand = EXCLUDED.on_hand, as_of = EXCLUDED.as_of"
    " RETURNING (xmax = 0) AS inserted"
)
_INSERT_INBOUND = text(
    "INSERT INTO inbound_schedules (tenant_id, product_id, date, quantity)"
    " SELECT :t, id, :date, :quantity FROM products WHERE tenant_id = :t AND code = :code"
)


def _upsert(conn: Connection, stmt: TextClause, tenant_id: UUID, rows: list[Row]) -> Counts:
    inserted = updated = 0
    for row in rows:
        if conn.execute(stmt, {"t": tenant_id, **row}).scalar_one():
            inserted += 1
        else:
            updated += 1
    return Counts(inserted=inserted, updated=updated)


def load_masters(
    engine: Engine,
    tenant_id: UUID,
    *,
    customers_csv: str | None,
    products_csv: str | None,
    inventory_csv: str | None = None,
    inbound_csv: str | None = None,
) -> LoadResult:
    """取引先・品番・在庫・入荷予定の CSV（文字列）を確かめてから、1つのトランザクションで書く。

    在庫・入荷予定の品番は、その会社のマスタか、同じ呼び出しの品番 CSV にあるもの。
    誤りがあれば MasterCsvError（何も書かない）、会社が無ければ UnknownTenant。
    """
    errors: list[str] = []
    customer_rows = (
        _parse(customers_csv, CUSTOMER_SPEC, errors) if customers_csv is not None else []
    )
    product_rows = _parse(products_csv, PRODUCT_SPEC, errors) if products_csv is not None else []
    inventory_rows: list[Row] = []
    inbound_rows: list[Row] = []
    if inventory_csv is not None or inbound_csv is not None:
        with engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM tenants WHERE id = :t"), {"t": tenant_id}
            ).scalar_one_or_none()
            if exists is None:
                raise UnknownTenant(str(tenant_id))
            known = set(
                conn.execute(
                    text("SELECT code FROM products WHERE tenant_id = :t"), {"t": tenant_id}
                ).scalars()
            )
        known |= {str(r["code"]) for r in product_rows}
        if inventory_csv is not None:
            inventory_rows = _parse_stock_csv(inventory_csv, INVENTORY_SPEC, known, errors)
        if inbound_csv is not None:
            inbound_rows = _parse_stock_csv(inbound_csv, INBOUND_SPEC, known, errors)
    if errors:
        raise MasterCsvError(errors)
    with engine.begin() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM tenants WHERE id = :t"), {"t": tenant_id}
        ).scalar_one_or_none()
        if exists is None:
            raise UnknownTenant(str(tenant_id))
        customers = _upsert(conn, _UPSERT_CUSTOMER, tenant_id, customer_rows)
        products = _upsert(conn, _UPSERT_PRODUCT, tenant_id, product_rows)
        inventory = _upsert(conn, _UPSERT_INVENTORY, tenant_id, inventory_rows)
        inbound = Counts()
        if inbound_csv is not None:
            conn.execute(
                text("DELETE FROM inbound_schedules WHERE tenant_id = :t"), {"t": tenant_id}
            )
            for row in inbound_rows:
                conn.execute(_INSERT_INBOUND, {"t": tenant_id, **row})
            inbound = Counts(inserted=len(inbound_rows))
        return LoadResult(customers, products, inventory, inbound)
