"""架空の注文書（画像の PDF）と、評価用の正解 JSON を作る。

    uv run --project services/backend python data/dummy/generate.py \\
        --font "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc" \\
        --count 50 --seed 1 --out data/dummy/out [--issue-from 2026-12-04]

発行日は `--issue-from`（既定は日本時間の今日）から40日の幅に散らす。
取引先・品目は `data/samples/customers.csv`・`products.csv`（架空）から実行時に読む。
同じ seed なら同じ正解 JSON ができる（i 枚目は枚数に依らず同じ）。使い方は README.md。
"""

import argparse
import csv
import json
import random
import re
import sys
import time
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import templates  # noqa: E402  (同じ場所の templates.py。スクリプトとしても import でも動くように)

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PDF_DATE = time.gmtime(
    datetime(2026, 12, 1, tzinfo=UTC).timestamp()
)  # 固定（同じ seed でバイト単位まで同じ PDF にする）
ISSUE_WINDOW_DAYS = 40  # 発行日は起点（--issue-from）からこの日数の幅に散らす
DPIS = (150, 200, 250, 300)
QUANTITIES = (1, 2, 3, 5, 10, 20, 24, 30, 50, 100, 120, 200, 500, 1000)
ABBREVIATIONS = {
    "ステンレス": "SUS",
    "ベアリング": "BRG",
    "スプリングワッシャー": "スプリングW",
    "ワッシャー": "W",
    "六角穴付きボルト": "六角穴付BT",
    "六角ボルト": "六角BT",
    "ボルト": "BT",
    "アルミ": "Al",
    "固定ブラケット": "ブラケット",
    "リニアブッシュ": "リニアBush",
}


@dataclass(frozen=True)
class Masters:
    customers: list[dict[str, str]]
    products: list[dict[str, str]]


def load_masters(samples: Path = SAMPLES) -> Masters:
    def read(name: str) -> list[dict[str, str]]:
        with (samples / name).open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    return Masters(read("customers.csv"), read("products.csv"))


@dataclass(frozen=True)
class Plan:
    """1枚ぶんの決定事項。描画の前に、乱数からすべてここで決める。"""

    order: templates.Order
    truth: dict[str, Any]  # "file" 以外
    template: str
    dpi: int
    skew: float
    blur: float
    noise: float
    fade: float


# ---- 品名の表記ゆれ ------------------------------------------------------


def to_fullwidth(s: str) -> str:
    return "".join("　" if c == " " else chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in s)


def abbreviate(s: str) -> str:
    for long, short in ABBREVIATIONS.items():
        if long in s:
            return s.replace(long, short, 1)
    return s


def change_separator(s: str, style: int) -> str:
    if style == 0:
        return re.sub(r"(?<=\d)x(?=\d)", "×", s)
    if style == 1:
        return re.sub(r"(?<=\d)x(?=\d)", "*", s)
    if style == 2:
        return re.sub(r"(?<=[A-Za-z])-(?=\d)", "", s)
    return re.sub(r"(?<=[A-Za-z0-9]) (?=\d)", "-", s)


def format_date(d: date, style: str) -> str:
    """紙に印字する日付。真の値は常に ISO の完全な日付で、ここは見た目だけ。"""
    if style == "wareki":
        year = d.year - 2018  # 令和（2019年が元年。生成器の日付は2020年以降）
        return f"令和{year}年{d.month}月{d.day}日"
    if style == "slash":
        return f"{d.year}/{d.month:02d}/{d.day:02d}"
    if style == "noyear":
        return f"{d.month}月{d.day}日"
    if style == "noyear_slash":
        return f"{d.month}/{d.day}"
    return f"{d.year}年{d.month}月{d.day}日"


# ---- 1枚ぶんの計画 -------------------------------------------------------


def plan_item(
    seed: int,
    index: int,
    masters: Masters,
    *,
    issue_from: date,
    hand_available: bool = False,
    template: str | None = None,
    customer_code: str | None = None,
) -> Plan:
    rng = random.Random(f"{seed}/{index}")
    cust = rng.choice(masters.customers)  # 指定があっても引く（後の乱数の並びを変えない）
    if customer_code is not None:
        cust = next(c for c in masters.customers if c["code"] == customer_code)
    style = templates.CUSTOMER_STYLES.get(cust["code"], templates.DEFAULT_STYLE)
    has_code = "code" in style.columns
    has_price = "price" in style.columns
    issue = issue_from + timedelta(days=rng.randrange(0, ISSUE_WINDOW_DAYS))
    wanted = issue + timedelta(days=rng.randrange(7, 31))
    n = rng.randint(1, 12)
    prods = rng.sample(masters.products, n)
    variations: list[str] = []

    name_flags = {
        "name_fullwidth": rng.random() < style.p_fullwidth,
        "name_abbrev": rng.random() < style.p_abbrev,
        "name_separator": rng.random() < style.p_separator,
    }
    hand_flag = hand_available and rng.random() < 0.5

    printed: list[templates.PrintedLine] = []
    lines: list[dict[str, Any]] = []
    applied: set[str] = set()
    empties = 0
    for i, p in enumerate(prods, start=1):
        name = p["name"]
        if name_flags["name_abbrev"] and rng.random() < 0.7 and abbreviate(name) != name:
            name = abbreviate(name)
            applied.add("name_abbrev")
        if name_flags["name_separator"] and rng.random() < 0.7:
            changed = change_separator(name, style.sep_style)
            if changed != name:
                name = changed
                applied.add("name_separator")
        if name_flags["name_fullwidth"] and rng.random() < 0.7 and to_fullwidth(name) != name:
            name = to_fullwidth(name)
            applied.add("name_fullwidth")
        empty = has_code and rng.random() >= style.code_rate
        empties += empty
        qty = rng.choice(QUANTITIES)
        price = int(p["unit_price"])
        printed.append(
            templates.PrintedLine(
                line_no=i,
                code="" if empty or not has_code else p["code"],
                name=name,
                quantity=qty,
                unit=p["unit"],
                unit_price=price,
                hand=hand_flag,
            )
        )
        lines.append(
            {
                "line_no": i,
                "product_code": p["code"],
                "raw_name": name,
                "quantity": qty,
                "unit": p["unit"],
                "unit_price": price if has_price else None,  # 単価の欄が無い書式では紙に無い
                "code_printed": has_code and not empty,
            }
        )
    variations += sorted(applied)
    if empties:
        variations.append("empty_code")
    if not has_code:
        variations.append("no_code_column")
    if not has_price:
        variations.append("no_price_column")
    if hand_flag:
        variations.append("hand_quantity")

    printed_wanted = format_date(wanted, style.date_style)
    if style.date_style.startswith("noyear"):
        variations.append("date_no_year")
    elif style.date_style == "wareki":
        variations.append("date_wareki")
    printed_issue = format_date(
        issue, "kanji" if style.date_style.startswith("noyear") else style.date_style
    )

    tmpl = template or style.layout
    if tmpl not in templates.TEMPLATES:
        raise KeyError(f"unknown template: {tmpl}")
    dpi = rng.choice(DPIS)
    skew = round(rng.uniform(-4.0, 4.0), 1)
    blur = round(rng.uniform(0.6, 1.6), 1) if rng.random() < 0.4 else 0.0
    noise = round(rng.uniform(6, 18), 1) if rng.random() < 0.5 else 0.0
    fade = round(rng.uniform(0.05, 0.25), 2) if rng.random() < 0.3 else 0.0
    variations += [f"template:{tmpl}", f"dpi:{dpi}", f"skew:{skew:+.1f}"]
    if blur:
        variations.append("blur")
    if noise:
        variations.append("noise")
    if fade:
        variations.append("fade")

    phone = cust["fax"] or f"0{rng.choice((6, 72, 3))}-0000-{rng.randrange(10000):04d}"
    token = f"{zlib.crc32(str(seed).encode()):08X}"[:6]  # 別の seed の注文番号とぶつからないように
    order_number = style.order_number.format(
        cust=cust["code"], ymd=f"{issue:%Y%m%d}", token=token, n=index + 1
    )
    order = templates.Order(
        customer_code=cust["code"],
        customer_name=cust["name"],
        phone=phone,
        email=cust["email"],
        order_number=order_number,
        issue_date=printed_issue,
        requested_date=printed_wanted,
        lines=tuple(printed),
        style=style,
    )
    truth = {
        "customer_code": cust["code"],
        "order_number": order_number,
        "issue_date": issue.isoformat(),
        "requested_date": wanted.isoformat(),
        "lines": lines,
        "variations": variations,
        "template": tmpl,
        "skew_deg": skew,
    }
    return Plan(order, truth, tmpl, dpi, skew, blur, noise, fade)


def build_order(seed: int, index: int, issue_from: date) -> templates.Order:
    """マスタから注文1件を組み立てる（描かない）。テストと確認用。"""
    return plan_item(seed, index, load_masters(), issue_from=issue_from).order


# ---- 画像のゆらぎ --------------------------------------------------------


def degrade(img: Image.Image, plan: Plan, rng: np.random.Generator) -> Image.Image:
    scale = plan.dpi / 200
    if plan.skew:
        img = img.rotate(plan.skew, resample=Image.Resampling.BICUBIC, fillcolor=255)
    if plan.blur:
        img = img.filter(ImageFilter.GaussianBlur(plan.blur * scale))
    arr = np.asarray(img, dtype=np.float32)
    if plan.fade:  # かすれ: 黒い画素の一部が薄くなる
        mask = (arr < 128) & (rng.random(arr.shape) < plan.fade)
        arr = np.where(mask, 215.0, arr)
    if plan.noise:
        arr = arr + rng.normal(0, plan.noise, arr.shape)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "L")


def render(
    plan: Plan, font: str | None, hand_font: str | None, seed: int, index: int
) -> list[Image.Image]:
    ctx = templates.Ctx(dpi=plan.dpi, font_path=font, hand_font_path=hand_font)
    pages = templates.TEMPLATES[plan.template](ctx, plan.order)
    rng = np.random.default_rng([seed, index])
    return [degrade(p, plan, rng) for p in pages]


def generate(
    *,
    count: int,
    seed: int,
    out: Path,
    font: str | None,
    hand_font: str | None,
    issue_from: date,
    template: str | None = None,
    masters: Masters | None = None,
    customers: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """`customers` を渡すと、i 枚目の取引先を `customers[i % len(customers)]` にする
    （評価の組で取引先ごとの枚数をそろえるため）。省くと乱数で選ぶ。"""
    if template is not None and template not in templates.TEMPLATES:
        raise KeyError(f"unknown template: {template}")
    masters = masters or load_masters()
    out.mkdir(parents=True, exist_ok=True)
    result: list[dict[str, Any]] = []
    for i in range(count):
        plan = plan_item(
            seed,
            i,
            masters,
            issue_from=issue_from,
            hand_available=hand_font is not None,
            template=template,
            customer_code=customers[i % len(customers)] if customers else None,
        )
        name = f"order-{i + 1:04d}"
        pages = render(plan, font, hand_font, seed, i)
        pages[0].save(
            out / f"{name}.pdf",
            "PDF",
            save_all=True,
            append_images=pages[1:],
            resolution=plan.dpi,
            creationDate=PDF_DATE,
            modDate=PDF_DATE,
        )
        truth = {"file": f"{name}.pdf", **plan.truth}
        (out / f"{name}.json").write_text(
            json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        result.append(truth)
    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--font", required=True, help="日本語の出る .ttf/.ttc のパス")
    p.add_argument(
        "--hand-font", help="手書き風の書体（あれば数量に使う。無ければこのゆらぎは省く）"
    )
    p.add_argument("--count", type=int, default=10)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out", type=Path, default=Path("data/dummy/out"))
    p.add_argument("--template", choices=sorted(templates.TEMPLATES), help="書式を1つに固定する")
    p.add_argument(
        "--issue-from",
        type=date.fromisoformat,
        default=datetime.now(ZoneInfo("Asia/Tokyo")).date(),
        help=f"発行日の幅の起点 YYYY-MM-DD（既定は日本時間の今日。{ISSUE_WINDOW_DAYS}日の幅）",
    )
    return p.parse_args(argv)


def main() -> None:
    a = parse_args()
    truths = generate(
        count=a.count,
        seed=a.seed,
        out=a.out,
        font=a.font,
        hand_font=a.hand_font,
        issue_from=a.issue_from,
        template=a.template,
    )
    print(f"wrote {len(truths)} orders (PDF + JSON) to {a.out} (issue dates from {a.issue_from})")


if __name__ == "__main__":
    main()
