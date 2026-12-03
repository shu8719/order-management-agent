"""取引先と品番マスタを CSV から入れる（運営者の CLI `load-masters` から使う）。

段3で画面からの登録（PUT /customers・PUT /products）が入るまで、本番の会社にマスタを入れる入口。
`juhacchu_operator`（BYPASSRLS）で、指定した会社の行として書く。

- 取引先: `code,name[,fax,email]`
- 品番: `code,name,unit,unit_price,kind[,lead_time_days]`（kind は stock か make_to_order。
  unit_price・lead_time_days は空でもよい）

1行目は見出し（列の順は問わない）。(会社, code) で上書きし、CSV に無い行はそのまま残す。
すべての行を先に確かめ、1行でも誤りがあれば何も書かない（行番号付きで誤りをまとめて返す）。
"""

import csv
import io
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Connection, Engine, TextClause, text

_INT_MAX = 2**31 - 1
_KINDS = ("stock", "make_to_order")


@dataclass(frozen=True)
class _Spec:
    label: str
    required: tuple[str, ...]
    optional: tuple[str, ...]


CUSTOMER_SPEC = _Spec("customers", ("code", "name"), ("fax", "email"))
PRODUCT_SPEC = _Spec(
    "products", ("code", "name", "unit", "unit_price", "kind"), ("lead_time_days",)
)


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
) -> LoadResult:
    """取引先・品番の CSV（文字列）を確かめてから、1つのトランザクションで書く。

    誤りがあれば MasterCsvError（何も書かない）、会社が無ければ UnknownTenant。
    """
    errors: list[str] = []
    customer_rows = (
        _parse(customers_csv, CUSTOMER_SPEC, errors) if customers_csv is not None else []
    )
    product_rows = _parse(products_csv, PRODUCT_SPEC, errors) if products_csv is not None else []
    if errors:
        raise MasterCsvError(errors)
    with engine.begin() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM tenants WHERE id = :t"), {"t": tenant_id}
        ).scalar_one_or_none()
        if exists is None:
            raise UnknownTenant(str(tenant_id))
        return LoadResult(
            customers=_upsert(conn, _UPSERT_CUSTOMER, tenant_id, customer_rows),
            products=_upsert(conn, _UPSERT_PRODUCT, tenant_id, product_rows),
        )
