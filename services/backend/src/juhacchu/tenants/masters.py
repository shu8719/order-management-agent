"""取引先と品番マスタを CSV から入れる（運営者の CLI `load-masters` から使う）。

段3で画面からの登録（PUT /customers・PUT /products）が入るまで、本番の会社にマスタを入れる入口。
`juhacchu_operator`（BYPASSRLS）で、指定した会社の行として書く。

- 取引先: `code,name[,fax,email]`
- 品番: `code,name,unit,unit_price,kind[,lead_time_days]`（kind は stock か make_to_order。
  unit_price・lead_time_days は空でもよい）
- 在庫: `code,on_hand,as_of`（品番は code で引く。as_of は日付か日時。日付だけなら日本時間の0時、
  時刻帯の無い日時も日本時間として読む。(会社, 品番) で上書き）
- 入荷予定: `code,date,quantity`（その会社の分を入れ直す。同じ (code, date) は後の行の数量）

1行目は見出し（列の順は問わない）。(会社, code) で上書きし、CSV に無い行はそのまま残す。
すべての行を先に確かめ、1行でも誤りがあれば何も書かない（行番号付きで誤りをまとめて返す）。
"""

import csv
import io
import re
from collections.abc import Iterator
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


Row = dict[str, str | int | date | datetime | None]


def _optional_int(value: str, name: str, where: str, errors: list[str]) -> int | None:
    if value == "":
        return None
    if value.isascii() and value.isdigit() and int(value) <= _INT_MAX:
        return int(value)
    errors.append(f"{where}: {name} は 0 以上の整数にしてください（{value}）")
    return None


def _read_rows(
    content: str, spec: _Spec, errors: list[str]
) -> Iterator[tuple[int, str, dict[str, str]]]:
    """見出しを確かめ、データの行を (行番号, 「<名前> N行目」, 列名→値) で返す。

    見出しに誤りがあれば、その誤りを errors に足して何も返さない。空行は飛ばし、
    見出しより列が多い行は誤りにして飛ばす。
    """
    reader = csv.reader(io.StringIO(content))
    header = next(reader, None)
    if header is None or not any(h.strip() for h in header):
        errors.append(f"{spec.label}: 見出しの行がありません")
        return
    columns = [h.strip() for h in header]
    known = spec.required + spec.optional
    before = len(errors)
    for name in spec.required:
        if name not in columns:
            errors.append(f"{spec.label} 1行目: 列 {name} がありません")
    for name in columns:
        if name not in known:
            errors.append(f"{spec.label} 1行目: 知らない列です（{name}）")
    if len(errors) > before:
        return
    for line_no, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue  # 空行は飛ばす
        where = f"{spec.label} {line_no}行目"
        if len(values) > len(columns):
            errors.append(f"{where}: 列が見出しより多いです")
            continue
        yield (
            line_no,
            where,
            {c: (values[i].strip() if i < len(values) else "") for i, c in enumerate(columns)},
        )


def _note_code(
    code: str, line_no: int, where: str, seen: dict[str, int], errors: list[str]
) -> None:
    """同じ CSV の中で code が重なっていたら誤りにする。"""
    if not code:
        return
    if code in seen:
        errors.append(f"{where}: code {code} が {seen[code]}行目と重なっています")
    else:
        seen[code] = line_no


def _parse_customers(content: str, errors: list[str]) -> list[Row]:
    rows: list[Row] = []
    seen: dict[str, int] = {}
    for line_no, where, raw in _read_rows(content, CUSTOMER_SPEC, errors):
        for name in ("code", "name"):
            if raw[name] == "":
                errors.append(f"{where}: {name} が空です")
        _note_code(raw["code"], line_no, where, seen, errors)
        rows.append(
            {
                "code": raw["code"],
                "name": raw["name"],
                "fax": raw.get("fax") or None,
                "email": raw.get("email") or None,
            }
        )
    return rows


def _parse_products(content: str, errors: list[str]) -> list[Row]:
    rows: list[Row] = []
    seen: dict[str, int] = {}
    for line_no, where, raw in _read_rows(content, PRODUCT_SPEC, errors):
        for name in ("code", "name", "unit"):
            if raw[name] == "":
                errors.append(f"{where}: {name} が空です")
        unit_price = _optional_int(raw["unit_price"], "unit_price", where, errors)
        if raw["kind"] not in _KINDS:
            errors.append(
                f"{where}: kind は stock か make_to_order にしてください（{raw['kind']}）"
            )
        lead = _optional_int(raw.get("lead_time_days", ""), "lead_time_days", where, errors)
        _note_code(raw["code"], line_no, where, seen, errors)
        rows.append(
            {
                "code": raw["code"],
                "name": raw["name"],
                "unit": raw["unit"],
                "unit_price": unit_price,
                "kind": raw["kind"],
                "lead_time_days": lead,
            }
        )
    return rows


def _int_at_least(value: str, minimum: int, name: str, where: str, errors: list[str]) -> int | None:
    if value.isascii() and value.isdigit() and minimum <= int(value) <= _INT_MAX:
        return int(value)
    errors.append(f"{where}: {name} は {minimum} 以上の整数にしてください（{value}）")
    return None


def _parse_as_of(value: str) -> datetime | None:
    """日付だけなら日本時間の0時、時刻帯の無い日時も日本時間として読む。"""
    try:
        if _DATE.fullmatch(value):
            return datetime.combine(date.fromisoformat(value), datetime.min.time(), tzinfo=_JST)
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=_JST)


def _parse_date(value: str) -> date | None:
    if not _DATE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _check_known(code: str, where: str, known_codes: set[str], errors: list[str]) -> None:
    if code == "":
        errors.append(f"{where}: code が空です")
    elif code not in known_codes:
        errors.append(f"{where}: 品番 {code} はマスタにありません")


def _parse_inventory(content: str, known_codes: set[str], errors: list[str]) -> list[Row]:
    rows: list[Row] = []
    seen: dict[str, int] = {}
    for line_no, where, raw in _read_rows(content, INVENTORY_SPEC, errors):
        code = raw["code"]
        _check_known(code, where, known_codes, errors)
        on_hand = _int_at_least(raw["on_hand"], 0, "on_hand", where, errors)
        as_of = _parse_as_of(raw["as_of"])
        if as_of is None:
            errors.append(f"{where}: as_of は日付か日時にしてください（{raw['as_of']}）")
        _note_code(code, line_no, where, seen, errors)
        rows.append({"code": code, "on_hand": on_hand, "as_of": as_of})
    return rows


def _parse_inbound(content: str, known_codes: set[str], errors: list[str]) -> list[Row]:
    """同じ (code, date) は後の行が勝つ。"""
    rows: dict[tuple[str, date | None], Row] = {}
    for _, where, raw in _read_rows(content, INBOUND_SPEC, errors):
        code = raw["code"]
        _check_known(code, where, known_codes, errors)
        day = _parse_date(raw["date"])
        if day is None:
            errors.append(f"{where}: date は YYYY-MM-DD の日付にしてください（{raw['date']}）")
        quantity = _int_at_least(raw["quantity"], 1, "quantity", where, errors)
        rows[(code, day)] = {"code": code, "date": day, "quantity": quantity}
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
    customer_rows = _parse_customers(customers_csv, errors) if customers_csv is not None else []
    product_rows = _parse_products(products_csv, errors) if products_csv is not None else []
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
            inventory_rows = _parse_inventory(inventory_csv, known, errors)
        if inbound_csv is not None:
            inbound_rows = _parse_inbound(inbound_csv, known, errors)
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
            inserted = 0
            for row in inbound_rows:
                inserted += conn.execute(_INSERT_INBOUND, {"t": tenant_id, **row}).rowcount
            inbound = Counts(inserted=inserted)
        return LoadResult(customers, products, inventory, inbound)
