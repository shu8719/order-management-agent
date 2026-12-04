"""注文書の書式（レイアウト）。1つの書式 = 関数1つ。

書式を足すには、このファイルの末尾に次の形の関数を足す（ほかのファイルは触らない）。

    @register("my_layout")
    def my_layout(ctx: Ctx, order: Order) -> list[Image.Image]:
        ...  # 1ページ1枚の画像（モード "L"、ctx.width x ctx.height）のリストを返す

- `order.lines` は印字する内容（`PrintedLine`）。正解は生成側が持つので、ここでは描くだけ。
- 明細が多いときは `paginate(order.lines, 行数)` で1〜3ページに分ける（12行まで）。
- 傾き・ノイズ・解像度は生成側が後から掛けるので、書式の関数は気にしなくてよい。
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

Font = ImageFont.FreeTypeFont | ImageFont.ImageFont
BUYER = "見本受注株式会社"  # 受け取る側（架空）


@dataclass(frozen=True)
class PrintedLine:
    """紙に印字される1行。`code` が空なら品番の欄は空白。"""

    line_no: int
    code: str
    name: str
    quantity: int
    unit: str
    unit_price: int
    hand: bool = False  # 数量を手書き風の書体で描く


@dataclass(frozen=True)
class Order:
    customer_code: str
    customer_name: str
    phone: str
    email: str
    order_number: str
    issue_date: str  # 例 "2026年12月3日"
    requested_date: str  # 紙に印字される形（年が無いこともある）
    lines: Sequence[PrintedLine] = field(default_factory=tuple)


@dataclass(frozen=True)
class Ctx:
    dpi: int
    font_path: str | None
    hand_font_path: str | None = None

    @property
    def width(self) -> int:
        return self.mm(210)

    @property
    def height(self) -> int:
        return self.mm(297)

    def mm(self, v: float) -> int:
        return round(v / 25.4 * self.dpi)

    def font(self, pt: float, hand: bool = False) -> Font:
        size = max(8, round(pt / 72 * self.dpi))
        path = self.hand_font_path if hand and self.hand_font_path else self.font_path
        if path is None:  # 日本語の出ない既定の書体（テスト用）
            return ImageFont.load_default(size)
        return ImageFont.truetype(path, size)


TemplateFn = Callable[[Ctx, Order], list[Image.Image]]
TEMPLATES: dict[str, TemplateFn] = {}


def register(name: str) -> Callable[[TemplateFn], TemplateFn]:
    def deco(fn: TemplateFn) -> TemplateFn:
        TEMPLATES[name] = fn
        return fn

    return deco


def paginate(lines: Sequence[PrintedLine], per_page: int) -> list[Sequence[PrintedLine]]:
    return [lines[i : i + per_page] for i in range(0, max(len(lines), 1), per_page)]


def _new_page(ctx: Ctx) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("L", (ctx.width, ctx.height), 255)
    return img, ImageDraw.Draw(img)


def _header(
    ctx: Ctx, d: ImageDraw.ImageDraw, order: Order, page: int, pages: int, left: int = 18
) -> None:
    m, w = ctx.mm, ctx.width
    d.text((w // 2, m(22)), "注 文 書", font=ctx.font(22), fill=0, anchor="mt")
    body = ctx.font(11)
    d.text((w - m(18), m(36)), f"発行日 {order.issue_date}", font=body, fill=0, anchor="ra")
    d.text((w - m(18), m(43)), f"注文番号 {order.order_number}", font=body, fill=0, anchor="ra")
    if pages > 1:
        d.text((w - m(18), m(29)), f"{page} / {pages}", font=ctx.font(9), fill=0, anchor="ra")
    d.text((m(left), m(40)), f"{BUYER} 御中", font=ctx.font(14), fill=0)
    d.line((m(left), m(48), m(left + 82), m(48)), fill=0, width=3)
    y = m(56)
    for text in (
        f"取引先コード {order.customer_code}",
        order.customer_name,
        f"電話 {order.phone}",
        order.email,
    ):
        d.text((w - m(18), y), text, font=body, fill=0, anchor="ra")
        y += m(6.5)
    d.text((m(left), m(66)), "下記のとおり注文いたします。", font=body, fill=0)
    d.text((m(left), m(76)), f"希望納期 {order.requested_date}", font=ctx.font(12), fill=0)


def _footer(ctx: Ctx, d: ImageDraw.ImageDraw) -> None:
    d.text(
        (ctx.mm(18), ctx.height - ctx.mm(18)),
        "この注文書は受発注AIの動作確認用のダミーです。記載の会社・品目はすべて架空です。",
        font=ctx.font(8),
        fill=0,
    )


def _qty_font(ctx: Ctx, ln: PrintedLine) -> Font:
    return ctx.font(13 if ln.hand else 11, hand=ln.hand)


@register("grid")
def grid(ctx: Ctx, order: Order) -> list[Image.Image]:
    """表の罫線あり（見本と同じ。1ページ8行まで）。"""
    m = ctx.mm
    chunks = paginate(order.lines, 8)
    cols = [m(18), m(30), m(58), m(114), m(134), m(148), m(166), m(192)]
    heads = ["No.", "品番", "品名", "数量", "単位", "単価", "金額"]
    pages: list[Image.Image] = []
    for p, chunk in enumerate(chunks, start=1):
        img, d = _new_page(ctx)
        _header(ctx, d, order, p, len(chunks))
        top, row_h = m(92), m(10)
        rows = len(chunk) + 1
        for i in range(rows + 1):
            d.line((cols[0], top + i * row_h, cols[-1], top + i * row_h), fill=0, width=2)
        for x in cols:
            d.line((x, top, x, top + rows * row_h), fill=0, width=2)
        body = ctx.font(11)

        def cell(
            col: int,
            row: int,
            text: str,
            align: str = "l",
            font: Font = body,
            d: ImageDraw.ImageDraw = d,
            top: int = top,
            row_h: int = row_h,
        ) -> None:
            f = font
            cy = top + row * row_h + row_h // 2
            if align == "r":
                d.text((cols[col + 1] - m(2), cy), text, font=f, fill=0, anchor="rm")
            elif align == "c":
                d.text(((cols[col] + cols[col + 1]) // 2, cy), text, font=f, fill=0, anchor="mm")
            else:
                d.text((cols[col] + m(2), cy), text, font=f, fill=0, anchor="lm")

        for c, h in enumerate(heads):
            cell(c, 0, h, "c")
        for r, ln in enumerate(chunk, start=1):
            cell(0, r, str(ln.line_no), "c")
            cell(1, r, ln.code)
            cell(2, r, ln.name)
            cell(3, r, f"{ln.quantity:,}", "r", _qty_font(ctx, ln))
            cell(4, r, ln.unit, "c")
            cell(5, r, f"{ln.unit_price:,}", "r")
            cell(6, r, f"{ln.quantity * ln.unit_price:,}", "r")
        _footer(ctx, d)
        pages.append(img)
    return pages


@register("plain")
def plain(ctx: Ctx, order: Order) -> list[Image.Image]:
    """罫線なし。見出しの下に1本だけ線を引き、列は空白で揃える（1ページ10行まで）。"""
    m = ctx.mm
    chunks = paginate(order.lines, 10)
    xs = {"no": m(20), "code": m(30), "name": m(62), "qty": m(140), "unit": m(144), "price": m(186)}
    pages: list[Image.Image] = []
    for p, chunk in enumerate(chunks, start=1):
        img, d = _new_page(ctx)
        _header(ctx, d, order, p, len(chunks))
        body = ctx.font(11)
        y = m(94)
        d.text((xs["no"], y), "No.", font=body, fill=0)
        d.text((xs["code"], y), "品番", font=body, fill=0)
        d.text((xs["name"], y), "品名", font=body, fill=0)
        d.text((xs["qty"], y), "数量", font=body, fill=0, anchor="ra")
        d.text((xs["unit"], y), "単位", font=body, fill=0)
        d.text((xs["price"], y), "単価", font=body, fill=0, anchor="ra")
        d.line((m(18), y + m(7), m(192), y + m(7)), fill=0, width=2)
        y += m(13)
        for ln in chunk:
            d.text((xs["no"], y), str(ln.line_no), font=body, fill=0)
            d.text((xs["code"], y), ln.code, font=body, fill=0)
            d.text((xs["name"], y), ln.name, font=body, fill=0)
            d.text((xs["qty"], y), f"{ln.quantity:,}", font=_qty_font(ctx, ln), fill=0, anchor="ra")
            d.text((xs["unit"], y), ln.unit, font=body, fill=0)
            d.text((xs["price"], y), f"{ln.unit_price:,}", font=body, fill=0, anchor="ra")
            y += m(11)
        _footer(ctx, d)
        pages.append(img)
    return pages


@register("right")
def right(ctx: Ctx, order: Order) -> list[Image.Image]:
    """明細が右寄せの縦長。1件が2段（品名と品番が上、数量・単価が右下）で、1ページ4件まで。"""
    m = ctx.mm
    chunks = paginate(order.lines, 4)
    pages: list[Image.Image] = []
    for p, chunk in enumerate(chunks, start=1):
        img, d = _new_page(ctx)
        _header(ctx, d, order, p, len(chunks))
        body, small = ctx.font(11), ctx.font(9)
        y = m(96)
        for ln in chunk:
            d.text((m(18), y), f"{ln.line_no})", font=body, fill=0)
            d.text((m(28), y), ln.name, font=ctx.font(12), fill=0)
            d.text((ctx.width - m(18), y), f"品番 {ln.code}", font=small, fill=0, anchor="ra")
            d.text(
                (ctx.width - m(60), y + m(9)),
                f"{ln.quantity:,}",
                font=_qty_font(ctx, ln),
                fill=0,
                anchor="ra",
            )
            d.text((ctx.width - m(58), y + m(9)), ln.unit, font=body, fill=0)
            d.text(
                (ctx.width - m(18), y + m(9)),
                f"@{ln.unit_price:,}",
                font=body,
                fill=0,
                anchor="ra",
            )
            d.line((m(28), y + m(17), ctx.width - m(18), y + m(17)), fill=0, width=1)
            y += m(36)
        _footer(ctx, d)
        pages.append(img)
    return pages
