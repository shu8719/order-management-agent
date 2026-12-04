import io
from collections.abc import Callable
from pathlib import Path

import pytest
from openpyxl import Workbook

from juhacchu.inventory.parse import ColumnMap, ParsedSheet, ParseRejected, parse_inventory_file

SAMPLES = Path(__file__).resolve().parents[3] / "data" / "samples" / "inventory-sheets"
EMPTY = ColumnMap()


def _xlsx(build: Callable[[Workbook], None]) -> bytes:
    wb = Workbook()
    build(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_reads_sjis_csv_with_map() -> None:
    text = "品目,現在の数\nP-1001,100\nP-1002,200\n"
    sheet = parse_inventory_file(
        text.encode("cp932"), "z.csv", ColumnMap(code="品目", quantity="現在の数")
    )
    assert sheet.rows == [(2, "P-1001", 100), (3, "P-1002", 200)]
    assert sheet.header_row == 1
    assert sheet.sheet is None
    assert sheet.unreadable == []


def test_reads_utf8_bom_tab_separated() -> None:
    data = "﻿品番\t在庫数\nP-1\t5\nP-2\t6\n".encode()
    sheet = parse_inventory_file(data, "z.tsv", EMPTY)
    assert sheet.rows == [(2, "P-1", 5), (3, "P-2", 6)]
    plain = parse_inventory_file(b"code\tqty\nP-1\t5\n", "z.csv", EMPTY)
    assert plain.rows == [(2, "P-1", 5)]


def test_reads_xlsx_named_sheet_and_header_row() -> None:
    def build(wb: Workbook) -> None:
        first = wb.active
        assert first is not None
        first.title = "表紙"
        first.append(["関係ないシート"])
        ws = wb.create_sheet("在庫")
        ws.append(["在庫表"])
        ws.append([])
        ws.append(["コード", "数量", "備考"])
        ws.append(["P-1", 10, "x"])
        ws.append(["P-2", "1,200個", None])

    sheet = parse_inventory_file(
        _xlsx(build),
        "z.xlsx",
        ColumnMap(code="コード", quantity="数量", sheet="在庫", header_row=3),
    )
    assert sheet.rows == [(4, "P-1", 10), (5, "P-2", 1200)]
    assert (sheet.header_row, sheet.sheet) == (3, "在庫")


def test_xlsx_defaults_to_first_sheet_and_unknown_sheet_is_no_header() -> None:
    def build(wb: Workbook) -> None:
        ws = wb.active
        assert ws is not None
        ws.title = "S1"
        ws.append(["品番", "在庫"])
        ws.append(["p-1", 3])

    data = _xlsx(build)
    sheet = parse_inventory_file(data, "z.xlsx", EMPTY)
    assert (sheet.sheet, sheet.rows) == ("S1", [(2, "P-1", 3)])
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(data, "z.xlsx", ColumnMap(sheet="nope"))
    assert exc.value.code == "no_header"


def test_finds_header_without_map() -> None:
    text = "在庫表 2026\n\n品目コード,在庫,備考\nP-1,5,\n"
    sheet = parse_inventory_file(text.encode(), "z.csv", EMPTY)
    assert sheet.header_row == 3
    assert sheet.rows == [(4, "P-1", 5)]


def test_no_header_and_empty() -> None:
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(b"a,b\n1,2\n", "z.csv", EMPTY)
    assert exc.value.code == "no_header"
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(b"", "z.csv", EMPTY)
    assert exc.value.code == "empty"
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file("品番,在庫数\n".encode(), "z.csv", EMPTY)
    assert exc.value.code == "empty"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("５００", 500),
        ("1,200", 1200),
        (" 1,200個 ", 1200),
        ("30本", 30),
        ("0", 0),
        ("1.5", None),
        ("-3", None),
        ("abc", None),
        ("", None),
        ("1,2,3", None),
    ],
)
def test_quantity_formats(raw: str, expected: int | None) -> None:
    sheet = parse_inventory_file(f'品番,在庫数\nP-1,"{raw}"\n'.encode(), "z.csv", EMPTY)
    if expected is None:
        assert sheet.rows == []
        assert len(sheet.unreadable) == 1
        row_no, _, reason = sheet.unreadable[0]
        assert row_no == 2
        assert reason
    else:
        assert sheet.rows == [(2, "P-1", expected)]


def test_xlsx_numeric_cells() -> None:
    def build(wb: Workbook) -> None:
        ws = wb.active
        assert ws is not None
        ws.append(["品番", "在庫数"])
        ws.append(["P-1", 7])
        ws.append(["P-2", 7.0])
        ws.append(["P-3", 7.5])
        ws.append(["P-4", True])

    sheet = parse_inventory_file(_xlsx(build), "z.xlsx", EMPTY)
    assert sheet.rows == [(2, "P-1", 7), (3, "P-2", 7)]
    assert [u[0] for u in sheet.unreadable] == [4, 5]


def test_duplicate_code_goes_to_unreadable() -> None:
    text = "品番,在庫数\nP-1,5\np-1,9\nＰ－１,1\n"
    sheet = parse_inventory_file(text.encode(), "z.csv", EMPTY)
    assert sheet.rows == [(2, "P-1", 5)]
    assert [u[0] for u in sheet.unreadable] == [3, 4]
    assert all(u[2] for u in sheet.unreadable)


def test_blank_rows_skipped_and_missing_code_unreadable() -> None:
    text = "品番,在庫数\n,\nP-1,5\n,7\n"
    sheet = parse_inventory_file(text.encode(), "z.csv", EMPTY)
    assert sheet.rows == [(3, "P-1", 5)]
    assert [u[0] for u in sheet.unreadable] == [4]


def test_rejects_xls_and_oversize() -> None:
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 100, "z.xls", EMPTY)
    assert exc.value.code == "unsupported_type"
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(b"PK\x03\x04garbage", "z.xlsx", EMPTY)
    assert exc.value.code == "unsupported_type"
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(b"\x00\x01\x02binary", "z.csv", EMPTY)
    assert exc.value.code == "unsupported_type"
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(b"a" * (5 * 1024 * 1024 + 1), "z.csv", EMPTY)
    assert exc.value.code == "too_large"


def test_too_many_rows() -> None:
    body = "品番,在庫数\n" + "".join(f"P-{i},1\n" for i in range(20_001))
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(body.encode(), "z.csv", EMPTY)
    assert exc.value.code == "too_many_rows"
    ok = "品番,在庫数\n" + "".join(f"P-{i},1\n" for i in range(20_000))
    assert len(parse_inventory_file(ok.encode(), "z.csv", EMPTY).rows) == 20_000


def _sample(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


def test_committed_samples_parse() -> None:
    sjis = parse_inventory_file(_sample("zaiko-sjis.csv"), "zaiko-sjis.csv", EMPTY)
    utf8 = parse_inventory_file(_sample("zaiko-utf8.csv"), "zaiko-utf8.csv", EMPTY)
    xlsx = parse_inventory_file(_sample("zaiko.xlsx"), "zaiko.xlsx", EMPTY)
    assert sjis.rows and sjis.unreadable == []
    assert [r[1:] for r in sjis.rows] == [r[1:] for r in utf8.rows] == [r[1:] for r in xlsx.rows]


def test_messy_sheets_never_crash() -> None:
    sheet = parse_inventory_file(_sample("zaiko-messy.xlsx"), "zaiko-messy.xlsx", EMPTY)
    assert isinstance(sheet, ParsedSheet)
    by_code = {code: qty for _, code, qty in sheet.rows}
    assert by_code["P-1001"] == 1200  # 「1,200個」
    assert by_code["P-1002"] == 3000  # 全角
    assert "P-9999" in by_code  # マスタにない品番も読む（照合は後の段）
    unreadable_rows = {row_no for row_no, _, _ in sheet.unreadable}
    assert unreadable_rows  # 負の数・小数など
    assert all(n > sheet.header_row for n in unreadable_rows)
    assert all(reason for _, _, reason in sheet.unreadable)


def _rezip(data: bytes, replace: dict[str, bytes]) -> bytes:
    import zipfile

    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as zin,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            zout.writestr(item.filename, replace.get(item.filename, zin.read(item.filename)))
    return out.getvalue()


def _simple_xlsx() -> bytes:
    def build(wb: Workbook) -> None:
        ws = wb.active
        assert ws is not None
        ws.append(["品番", "在庫数"])
        for i in range(50):
            ws.append([f"P-{i}", i])

    return _xlsx(build)


def test_truncated_sheet_xml_is_rejected_not_raised() -> None:
    import zipfile

    data = _simple_xlsx()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        sheet = z.read("xl/worksheets/sheet1.xml")
    broken = _rezip(data, {"xl/worksheets/sheet1.xml": sheet[: len(sheet) // 2]})
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(broken, "z.xlsx", EMPTY)
    assert exc.value.code == "unsupported_type"


def test_xlsx_expanded_size_cap() -> None:
    import zipfile

    data = _simple_xlsx()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        sheet = z.read("xl/worksheets/sheet1.xml")
    bomb = _rezip(data, {"xl/worksheets/sheet1.xml": sheet + b" " * (51 * 1024 * 1024)})
    assert len(bomb) < 5 * 1024 * 1024
    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(bomb, "z.xlsx", EMPTY)
    assert exc.value.code == "too_large"


def test_xlsx_too_many_rows_and_wide_rows() -> None:
    def many(wb: Workbook) -> None:
        ws = wb.active
        assert ws is not None
        ws.append(["品番", "在庫数"])
        for i in range(20_001):
            ws.append([f"P-{i}", 1])

    with pytest.raises(ParseRejected) as exc:
        parse_inventory_file(_xlsx(many), "z.xlsx", EMPTY)
    assert exc.value.code == "too_many_rows"

    def wide(wb: Workbook) -> None:
        ws = wb.active
        assert ws is not None
        ws.append(["品番", "在庫数"])
        ws.append(["P-1", 5])
        ws["XFD3"] = "far away"

    sheet = parse_inventory_file(_xlsx(wide), "z.xlsx", EMPTY)
    assert sheet.rows == [(2, "P-1", 5)]


def test_bad_quantity_does_not_reserve_code() -> None:
    sheet = parse_inventory_file("品番,在庫数\nP-1,abc\nP-1,5\n".encode(), "z.csv", EMPTY)
    assert [u[0] for u in sheet.unreadable] == [2]
    assert sheet.rows == [(3, "P-1", 5)]


def test_quantity_above_int4_is_unreadable() -> None:
    text = "品番,在庫数\nP-1,2147483647\nP-2,2147483648\nP-3,99999999999999\n"
    sheet = parse_inventory_file(text.encode(), "z.csv", EMPTY)
    assert sheet.rows == [(2, "P-1", 2147483647)]
    assert [u[0] for u in sheet.unreadable] == [3, 4]
    assert all("大きすぎ" in u[2] for u in sheet.unreadable)
