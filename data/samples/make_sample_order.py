"""見本の注文書（A4・1ページ・明細3行）を、スキャンした書類と同じ「画像の PDF」として作る。

取引先・品目は `data/samples/customers.csv`・`products.csv` の架空のものだけを使う
（取引先 C001 架空機械株式会社、品番 P-1001・P-2001・P-3001）。実在の会社名・人名は使わない。

    uv run --project services/backend python data/samples/make_sample_order.py \\
        --font "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc" \\
        --out data/samples/order-sample-01.pdf

フォントは日本語の出る TrueType（.ttf/.ttc）なら何でもよい。フォントは commit しない。
"""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DPI = 200
WIDTH, HEIGHT = round(210 / 25.4 * DPI), round(297 / 25.4 * DPI)  # A4

CUSTOMER_CODE = "C001"
CUSTOMER_NAME = "架空機械株式会社"
ORDER_NUMBER = "KK-2026-1203-01"
REQUESTED = "2026年12月18日"
# (品番, 品名, 数量, 単位, 単価)
LINES = [
    ("P-1001", "六角ボルト M8x30", 200, "本", 12),
    ("P-2001", "ベアリング 6204ZZ", 50, "個", 480),
    ("P-3001", "アルミ固定ブラケット A型", 20, "個", 1250),
]


def mm(v: float) -> int:
    return round(v / 25.4 * DPI)


def make(font_path: str, out: Path) -> None:
    img = Image.new("L", (WIDTH, HEIGHT), 255)
    d = ImageDraw.Draw(img)

    def font(size_pt: float) -> ImageFont.FreeTypeFont:
        return ImageFont.truetype(font_path, round(size_pt / 72 * DPI))

    title, body, small = font(22), font(11), font(9)

    d.text((WIDTH // 2, mm(22)), "注 文 書", font=title, fill=0, anchor="mt")
    d.text((WIDTH - mm(18), mm(40)), "発行日 2026年12月3日", font=body, fill=0, anchor="ra")
    d.text((WIDTH - mm(18), mm(47)), f"注文番号 {ORDER_NUMBER}", font=body, fill=0, anchor="ra")

    d.text((mm(18), mm(40)), "見本受注株式会社 御中", font=font(14), fill=0)
    d.line((mm(18), mm(48), mm(100), mm(48)), fill=0, width=3)

    y = mm(60)
    for text in (
        f"取引先コード {CUSTOMER_CODE}",
        CUSTOMER_NAME,
        "購買課",
        "電話 06-0000-0101",
        "order@kaku-kikai.example.com",
    ):
        d.text((WIDTH - mm(18), y), text, font=body, fill=0, anchor="ra")
        y += mm(6.5)

    d.text((mm(18), mm(68)), "下記のとおり注文いたします。", font=body, fill=0)
    d.text((mm(18), mm(80)), f"希望納期 {REQUESTED}", font=font(12), fill=0)

    # 明細の表
    cols = [mm(18), mm(30), mm(60), mm(122), mm(142), mm(156), mm(174), mm(192)]
    heads = ["No.", "品番", "品名", "数量", "単位", "単価", "金額"]
    top, row_h = mm(95), mm(10)
    rows = len(LINES) + 3  # 見出し・明細・空き1行・合計
    for i in range(rows + 1):
        d.line((cols[0], top + i * row_h, cols[-1], top + i * row_h), fill=0, width=2)
    for x in cols:
        d.line((x, top, x, top + rows * row_h), fill=0, width=2)

    def cell(col: int, row: int, text: str, align: str = "l") -> None:
        cy = top + row * row_h + row_h // 2
        if align == "r":
            d.text((cols[col + 1] - mm(2), cy), text, font=body, fill=0, anchor="rm")
        elif align == "c":
            d.text(((cols[col] + cols[col + 1]) // 2, cy), text, font=body, fill=0, anchor="mm")
        else:
            d.text((cols[col] + mm(2), cy), text, font=body, fill=0, anchor="lm")

    for c, h in enumerate(heads):
        cell(c, 0, h, "c")
    total = 0
    for n, (code, name, qty, unit, price) in enumerate(LINES, start=1):
        amount = qty * price
        total += amount
        cell(0, n, str(n), "c")
        cell(1, n, code)
        cell(2, n, name)
        cell(3, n, f"{qty:,}", "r")
        cell(4, n, unit, "c")
        cell(5, n, f"{price:,}", "r")
        cell(6, n, f"{amount:,}", "r")
    cell(5, rows - 1, "合計", "c")
    cell(6, rows - 1, f"{total:,}", "r")

    note_y = top + rows * row_h + mm(10)
    d.text((mm(18), note_y), "納品先: 弊社 第二工場 資材受入口", font=body, fill=0)
    d.text(
        (mm(18), HEIGHT - mm(20)),
        "この注文書は受発注AIの動作確認用の見本です。記載の会社・品目はすべて架空です。",
        font=small,
        fill=0,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "PDF", resolution=DPI)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--font", required=True, help="日本語の出る .ttf/.ttc のパス")
    p.add_argument("--out", required=True, type=Path, help="出力する PDF のパス")
    a = p.parse_args()
    make(a.font, a.out)
    print(f"wrote {a.out} ({a.out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
