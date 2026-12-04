"""在庫表の見本（架空）を作る。`uv run --project services/backend python make_sheets.py`。

`data/samples/products.csv` の在庫品の一部を、`inventory.csv` の今の在庫数と少し変えた数で載せる。
同じ入力から同じファイルができる（日時は固定）。
"""

import csv
import io
from datetime import UTC, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

HERE = Path(__file__).parent
SAMPLES = HERE.parent
FIXED = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def stock_items() -> list[tuple[str, str]]:
    with (SAMPLES / "products.csv").open(encoding="utf-8", newline="") as f:
        return [(r["code"], r["name"]) for r in csv.DictReader(f) if r["kind"] == "stock"]


def current_on_hand() -> dict[str, int]:
    with (SAMPLES / "inventory.csv").open(encoding="utf-8", newline="") as f:
        return {r["code"]: int(r["on_hand"]) for r in csv.DictReader(f)}


def counted() -> list[tuple[str, str, int]]:
    """棚卸しで数えた数（今の在庫数から、品ごとに決まった差だけずらす）。"""
    now = current_on_hand()
    deltas = (0, -30, 12, 0, -5, 40, 0, -2, 0, 7)
    out: list[tuple[str, str, int]] = []
    for i, (code, name) in enumerate(stock_items()[:20]):
        out.append((code, name, max(0, now.get(code, 0) + deltas[i % len(deltas)])))
    return out


def write_csv(path: Path, encoding: str, delimiter: str = ",") -> None:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, delimiter=delimiter, lineterminator="\r\n")
    w.writerow(["品番", "品名", "在庫数"])
    for code, name, qty in counted():
        w.writerow([code, name, qty])
    path.write_bytes(buf.getvalue().encode(encoding))


def write_xlsx() -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "在庫"
    wb.create_sheet("表紙")["A1"] = "棚卸表（見本）"
    ws.append(["在庫表", None, None])
    ws.append([])
    ws.append(["品番", "品名", "在庫数"])
    for cell in ws[3]:
        cell.font = Font(bold=True)
    for row in counted():
        ws.append(list(row))
    wb.properties.creator = "sample"
    wb.properties.created = FIXED.replace(tzinfo=None)
    wb.properties.modified = FIXED.replace(tzinfo=None)
    wb.save(HERE / "zaiko.xlsx")


def write_messy() -> None:
    """空の行・結合した見出し・全角の数字・「1,200個」・負の数・マスタにない品番を含む。"""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "在庫"
    ws["A1"] = "12月 棚卸（手書き集計）"
    ws.merge_cells("A1:D1")
    ws.append([])
    ws.append(["品番", "品名", "在庫数", "備考"])
    ws.append(["P-1001", "六角ボルト M8x30", "1,200個", None])
    ws.append(["P-1002", "ステンレスワッシャー M8", "３０００", None])
    ws.append([])
    ws.append(["P-2001", "ベアリング 6204ZZ", 115, None])
    ws.append(["P-1003", "六角ナット M8", -20, "返品?"])
    ws.append(["P-1004", "皿ネジ M5x20", 450.5, None])
    ws.append(["P-9999", "（マスタにない部品）", 10, None])
    ws.append(["ｐ－１００５", "スプリングワッシャー M8", " 2,150 ", None])
    ws.append(["P-1006", "六角穴付きボルト M6x25", "なし", None])
    ws.append(["P-1001", "六角ボルト M8x30（重複）", 1, None])
    ws.append([None, "品番の無い行", 5, None])
    wb.properties.creator = "sample"
    wb.properties.created = FIXED.replace(tzinfo=None)
    wb.properties.modified = FIXED.replace(tzinfo=None)
    wb.save(HERE / "zaiko-messy.xlsx")


def main() -> None:
    write_csv(HERE / "zaiko-sjis.csv", "cp932")
    write_csv(HERE / "zaiko-utf8.csv", "utf-8")
    write_xlsx()
    write_messy()


if __name__ == "__main__":
    main()
