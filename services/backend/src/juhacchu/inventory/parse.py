"""在庫表（CSV・Excel）の読み取り。

純粋な関数だけで、DB・ネットワークには触らない。形式はファイルの中身で判定する
（拡張子は信じない）。読めない行は例外にせず、行番号と理由を付けて `unreadable` に入れる。
ファイル全体を断るときだけ `ParseRejected` を出す。
"""

import csv
import io
import re
import unicodedata
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from openpyxl import load_workbook

from juhacchu.pipeline.normalize import normalize_code

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20_000
HEADER_SEARCH_ROWS = 20
# 空行ばかりが続く Excel で止まらなくならないための、読む行数の上限
MAX_SCANNED_ROWS = 200_000
# 展開後の大きさ（zip の各ファイルの合計）と、1行で読む列数の上限
MAX_EXPANDED_BYTES = 50 * 1024 * 1024
MAX_COLUMNS = 200
MAX_QUANTITY = 2_147_483_647  # DB の integer の上限

CODE_HEADERS = ("品番", "品目コード", "コード", "code")
QUANTITY_HEADERS = ("在庫数", "在庫", "現在庫", "数量", "qty")

RejectCode = Literal["unsupported_type", "too_large", "too_many_rows", "no_header", "empty"]

_QUANTITY = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)\s*([^\d\s.,+\-−]*)")


class ParseRejected(Exception):
    def __init__(self, code: RejectCode) -> None:
        super().__init__(code)
        self.code: RejectCode = code


@dataclass(frozen=True)
class ColumnMap:
    code: str | None = None
    quantity: str | None = None
    sheet: str | None = None
    header_row: int | None = None


@dataclass(frozen=True)
class ParsedSheet:
    rows: list[tuple[int, str, int]]  # (行番号, 正規化した品番, 在庫数)
    unreadable: list[tuple[int, str, str]]  # (行番号, 元の行, 理由)
    header_row: int
    sheet: str | None


Cell = object  # CSV では str、Excel では str・数・日付・None など
Grid = list[tuple[int, list[Cell]]]  # (行番号, セル)


def parse_inventory_file(data: bytes, file_name: str, column_map: ColumnMap) -> ParsedSheet:
    del file_name  # 形式は中身で決める
    if len(data) > MAX_BYTES:
        raise ParseRejected("too_large")
    if not data.strip():
        raise ParseRejected("empty")
    if data.startswith(b"PK\x03\x04"):
        grid, sheet = _read_xlsx(data, column_map.sheet)
    elif data.startswith(b"\xd0\xcf\x11\xe0"):  # 旧形式の Excel（.xls）
        raise ParseRejected("unsupported_type")
    else:
        grid, sheet = _read_csv(data), None
    return _interpret(grid, sheet, column_map)


def _read_csv(data: bytes) -> Grid:
    if b"\x00" in data:
        raise ParseRejected("unsupported_type")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp932")
        except UnicodeDecodeError:
            raise ParseRejected("unsupported_type") from None
    head = "\n".join(text.splitlines()[: HEADER_SEARCH_ROWS * 2])
    delimiter = "\t" if head.count("\t") > head.count(",") else ","
    try:
        records = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except csv.Error:
        raise ParseRejected("unsupported_type") from None
    return [(i, list(r)) for i, r in enumerate(records, start=1)]


def _read_xlsx(data: bytes, sheet_name: str | None) -> tuple[Grid, str]:
    # 圧縮前の大きさの合計を先に見る（5MB の上限は圧縮後なので、展開爆弾を防げない）
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            expanded = sum(i.file_size for i in z.infolist())
    except Exception:
        raise ParseRejected("unsupported_type") from None
    if expanded > MAX_EXPANDED_BYTES:
        raise ParseRejected("too_large")
    # openpyxl は読み取り専用だと遅延して読むので、開く処理と行の読み出しを一緒に守る。
    # 壊れたファイルは、どの例外でも「読めない形式」にする（500 にしない）。
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            names = list(wb.sheetnames)
            if not names:
                raise ParseRejected("empty")
            if sheet_name is None:
                name = names[0]
            elif sheet_name in names:
                name = sheet_name
            else:
                raise ParseRejected("no_header")
            grid: Grid = []
            filled = 0
            rows = wb[name].iter_rows(max_col=MAX_COLUMNS, values_only=True)
            for i, row in enumerate(rows, start=1):
                if i > MAX_SCANNED_ROWS:
                    raise ParseRejected("too_many_rows")
                cells: list[Cell] = list(row)
                if _is_blank(cells):
                    continue  # 空行は読み飛ばす（行番号は i のまま）
                filled += 1
                if filled > MAX_ROWS + HEADER_SEARCH_ROWS:
                    raise ParseRejected("too_many_rows")
                grid.append((i, cells))
            return grid, name
        finally:
            wb.close()
    except ParseRejected:
        raise
    except Exception:
        raise ParseRejected("unsupported_type") from None


def _label(s: str) -> str:
    return unicodedata.normalize("NFKC", s).strip().casefold()


def _text(cell: Cell) -> str:
    if cell is None:
        return ""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    return str(cell).strip()


def _is_blank(cells: Iterable[Cell]) -> bool:
    return all(not _text(c) for c in cells)


def _find_column(cells: list[Cell], wanted: str | None, candidates: tuple[str, ...]) -> int | None:
    names = (wanted,) if wanted else candidates
    targets = {_label(n) for n in names}
    for i, cell in enumerate(cells):
        if _label(_text(cell)) in targets:
            return i
    return None


def _locate_header(grid: Grid, column_map: ColumnMap) -> tuple[int, int, int]:
    """(見出しの行番号, 品番の列, 在庫数の列)"""
    for row_no, cells in grid:
        if column_map.header_row is not None:
            if row_no != column_map.header_row:
                continue
        elif row_no > HEADER_SEARCH_ROWS:
            break
        code_col = _find_column(cells, column_map.code, CODE_HEADERS)
        qty_col = _find_column(cells, column_map.quantity, QUANTITY_HEADERS)
        if code_col is not None and qty_col is not None and code_col != qty_col:
            return row_no, code_col, qty_col
    raise ParseRejected("no_header")


def _limited(n: int) -> tuple[int | None, str]:
    return (n, "") if n <= MAX_QUANTITY else (None, "在庫数が大きすぎます")


def _parse_quantity(cell: Cell) -> tuple[int | None, str]:
    """(在庫数, 読めないときの理由)"""
    if isinstance(cell, bool):
        return None, "在庫数が数ではありません"
    if isinstance(cell, int | float):
        if isinstance(cell, float) and not cell.is_integer():
            return None, "在庫数が小数です"
        n = int(cell)
        if n < 0:
            return None, "在庫数が負の数です"
        return _limited(n)
    s = unicodedata.normalize("NFKC", _text(cell))
    if not s:
        return None, "在庫数が空です"
    if s.startswith(("-", "−")):
        return None, "在庫数が負の数です"
    m = _QUANTITY.fullmatch(s)
    if m is None:
        if re.fullmatch(r"\d*\.\d+", s):
            return None, "在庫数が小数です"
        return None, "在庫数が数として読めません"
    return _limited(int(m.group(1).replace(",", "")))


def _raw(cells: list[Cell]) -> str:
    return ",".join(_text(c) for c in cells)[:200]


def _interpret(grid: Grid, sheet: str | None, column_map: ColumnMap) -> ParsedSheet:
    header_row, code_col, qty_col = _locate_header(grid, column_map)
    rows: list[tuple[int, str, int]] = []
    unreadable: list[tuple[int, str, str]] = []
    seen: dict[str, int] = {}
    data_rows = 0
    for row_no, cells in grid:
        if row_no <= header_row or _is_blank(cells):
            continue
        data_rows += 1
        if data_rows > MAX_ROWS:
            raise ParseRejected("too_many_rows")
        code_cell = cells[code_col] if code_col < len(cells) else None
        qty_cell = cells[qty_col] if qty_col < len(cells) else None
        code = normalize_code(_text(code_cell))
        if not code:
            unreadable.append((row_no, _raw(cells), "品番が空です"))
            continue
        # 在庫数が読めない行は、その品番を「使った」ことにしない（後の行が読めれば採る）
        qty, reason = _parse_quantity(qty_cell)
        if qty is None:
            unreadable.append((row_no, _raw(cells), reason))
        elif code in seen:
            unreadable.append(
                (row_no, _raw(cells), f"品番が重複しています（{seen[code]}行目が先）")
            )
        else:
            seen[code] = row_no
            rows.append((row_no, code, qty))
    if not rows and not unreadable:
        raise ParseRejected("empty")
    return ParsedSheet(rows=rows, unreadable=unreadable, header_row=header_row, sheet=sheet)
