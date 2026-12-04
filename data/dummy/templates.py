"""注文書の書式（レイアウト）。1つの書式 = 関数1つ。

書式を足すには、このファイルの末尾に次の形の関数を足す（ほかのファイルは触らない）。

    @register("my_layout")
    def my_layout(ctx: Ctx, order: Order) -> list[Image.Image]:
        ...  # 1ページ1枚の画像（モード "L"、ctx.width x ctx.height）のリストを返す

- `order.lines` は印字する内容（`PrintedLine`）。正解は生成側が持つので、ここでは描くだけ。
- 明細が多いときは `paginate(order.lines, 行数)` で1〜3ページに分ける（12行まで）。
- 傾き・ノイズ・解像度は生成側が後から掛けるので、書式の関数は気にしなくてよい。
- 取引先ごとの書き癖は `CUSTOMER_STYLES`（`Style`）。列の順・単価や品番の欄の有無・ラベル・
  タイトルの位置は `order.style` から読む（1社足すときは `CUSTOMER_STYLES` に1行）。
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

Font = ImageFont.FreeTypeFont | ImageFont.ImageFont
BUYER = "見本受注株式会社"  # 受け取る側（架空）


COLUMN_LABELS = {
    "no": "No.",
    "code": "品番",
    "name": "品名",
    "qty": "数量",
    "unit": "単位",
    "price": "単価",
    "amount": "金額",
}
COLUMN_WEIGHTS = {"no": 8, "code": 28, "name": 56, "qty": 18, "unit": 12, "price": 18, "amount": 22}
COLUMN_ALIGN = {
    "no": "c",
    "code": "l",
    "name": "l",
    "qty": "r",
    "unit": "c",
    "price": "r",
    "amount": "r",
}


@dataclass(frozen=True)
class Style:
    """取引先ごとに決まった書式と書き癖。同じ取引先の注文書は、いつもこの Style で出る。"""

    layout: str  # TEMPLATES の名前
    columns: tuple[str, ...] = ("no", "code", "name", "qty", "unit", "price", "amount")
    labels: tuple[tuple[str, str], ...] = ()  # 列見出しの言い換え（例 ("qty", "発注数")）
    date_style: str = "kanji"  # kanji 2026年12月18日 / slash 2026/12/18 / wareki 令和8年12月18日
    # / noyear 12月18日 / noyear_slash 12/18
    order_number: str = "{cust}-{ymd}-{token}-{n:03d}"  # cust, ymd, token, n が使える
    order_label: str = "注文番号"
    issue_label: str = "発行日"
    wanted_label: str = "希望納期"
    title: str = "注 文 書"
    title_align: str = "center"  # center / left
    p_fullwidth: float = 0.2  # 品名の書き癖: その注文で全角にする確率
    p_abbrev: float = 0.2
    p_separator: float = 0.2
    sep_style: int = 0  # 型番の区切りの癖（change_separator の style）
    code_rate: float = 1.0  # 品番の欄に品番を書く行の割合（品番の欄が無い書式では無関係）

    def label(self, key: str) -> str:
        return dict(self.labels).get(key, COLUMN_LABELS[key])


DEFAULT_STYLE = Style(layout="grid")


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
    style: Style = DEFAULT_STYLE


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
    m, w, st = ctx.mm, ctx.width, order.style
    if st.title_align == "left":
        d.text((m(left), m(22)), st.title, font=ctx.font(22), fill=0, anchor="lt")
    else:
        d.text((w // 2, m(22)), st.title, font=ctx.font(22), fill=0, anchor="mt")
    body = ctx.font(11)
    d.text(
        (w - m(18), m(36)), f"{st.issue_label} {order.issue_date}", font=body, fill=0, anchor="ra"
    )
    d.text(
        (w - m(18), m(43)), f"{st.order_label} {order.order_number}", font=body, fill=0, anchor="ra"
    )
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
    d.text((m(left), m(76)), f"{st.wanted_label} {order.requested_date}", font=ctx.font(12), fill=0)


def _footer(ctx: Ctx, d: ImageDraw.ImageDraw) -> None:
    d.text(
        (ctx.mm(18), ctx.height - ctx.mm(18)),
        "この注文書は受発注AIの動作確認用のダミーです。記載の会社・品目はすべて架空です。",
        font=ctx.font(8),
        fill=0,
    )


def _qty_font(ctx: Ctx, ln: PrintedLine) -> Font:
    return ctx.font(13 if ln.hand else 11, hand=ln.hand)


def _cell_text(key: str, ln: PrintedLine) -> str:
    return {
        "no": str(ln.line_no),
        "code": ln.code,
        "name": ln.name,
        "qty": f"{ln.quantity:,}",
        "unit": ln.unit,
        "price": f"{ln.unit_price:,}",
        "amount": f"{ln.quantity * ln.unit_price:,}",
    }[key]


def _table(
    ctx: Ctx,
    d: ImageDraw.ImageDraw,
    order: Order,
    chunk: Sequence[PrintedLine],
    top: int,
    mode: str,
) -> None:
    """列の順・有無は `order.style.columns` どおり。mode: grid（全罫線）/ plain（見出し下の線だけ）
    / zebra（見出しと1行おきに網掛け、縦線なし）。"""
    m, st = ctx.mm, order.style
    keys = st.columns
    total = sum(COLUMN_WEIGHTS[k] for k in keys)
    xs = [m(18)]
    for k in keys:
        xs.append(xs[-1] + round(m(174) * COLUMN_WEIGHTS[k] / total))
    xs[-1] = m(192)
    row_h = m(10 if mode != "plain" else 11)
    rows = len(chunk) + 1
    body = ctx.font(11)
    if mode == "grid":
        for i in range(rows + 1):
            d.line((xs[0], top + i * row_h, xs[-1], top + i * row_h), fill=0, width=2)
        for x in xs:
            d.line((x, top, x, top + rows * row_h), fill=0, width=2)
    elif mode == "plain":
        d.line((xs[0], top + row_h, xs[-1], top + row_h), fill=0, width=2)
    else:
        d.rectangle((xs[0], top, xs[-1], top + row_h), fill=205)
        for r in range(2, rows, 2):
            d.rectangle((xs[0], top + r * row_h, xs[-1], top + (r + 1) * row_h), fill=238)
        d.line((xs[0], top + rows * row_h, xs[-1], top + rows * row_h), fill=0, width=2)

    def put(c: int, row: int, text: str, align: str, font: Font) -> None:
        cy = top + row * row_h + row_h // 2
        if align == "r":
            d.text((xs[c + 1] - m(2), cy), text, font=font, fill=0, anchor="rm")
        elif align == "c":
            d.text(((xs[c] + xs[c + 1]) // 2, cy), text, font=font, fill=0, anchor="mm")
        else:
            d.text((xs[c] + m(2), cy), text, font=font, fill=0, anchor="lm")

    for c, k in enumerate(keys):
        put(c, 0, st.label(k), "c" if mode != "plain" else COLUMN_ALIGN[k], body)
    for r, ln in enumerate(chunk, start=1):
        for c, k in enumerate(keys):
            put(
                c, r, _cell_text(k, ln), COLUMN_ALIGN[k], _qty_font(ctx, ln) if k == "qty" else body
            )


def _table_layout(per_page: int, mode: str) -> TemplateFn:
    def layout(ctx: Ctx, order: Order) -> list[Image.Image]:
        chunks = paginate(order.lines, per_page)
        pages: list[Image.Image] = []
        for p, chunk in enumerate(chunks, start=1):
            img, d = _new_page(ctx)
            _header(ctx, d, order, p, len(chunks))
            _table(ctx, d, order, chunk, ctx.mm(92), mode)
            _footer(ctx, d)
            pages.append(img)
        return pages

    return layout


register("grid")(_table_layout(8, "grid"))  # 表の罫線あり（1ページ8行まで）
register("plain")(_table_layout(10, "plain"))  # 罫線なし。見出しの下に1本だけ線（10行まで）
register("ledger")(_table_layout(9, "zebra"))  # 見出しと1行おきの網掛け、縦線なし（9行まで）


@register("slip")
def slip(ctx: Ctx, order: Order) -> list[Image.Image]:
    """伝票風。上に枠の表（番号・日付・取引先）、下に全罫線の明細（1ページ7行まで）。"""
    m, w, st = ctx.mm, ctx.width, order.style
    chunks = paginate(order.lines, 7)
    pages: list[Image.Image] = []
    for p, chunk in enumerate(chunks, start=1):
        img, d = _new_page(ctx)
        d.text((m(18), m(18)), st.title, font=ctx.font(20), fill=0, anchor="lt")
        if len(chunks) > 1:
            d.text(
                (w - m(18), m(20)), f"{p} / {len(chunks)}", font=ctx.font(9), fill=0, anchor="ra"
            )
        body = ctx.font(10.5)
        cells = [
            (st.order_label, order.order_number),
            (st.issue_label, order.issue_date),
            (st.wanted_label, order.requested_date),
            ("発注元", f"{order.customer_name}（{order.customer_code}）"),
            ("連絡先", f"{order.phone} / {order.email}"),
            ("宛先", f"{BUYER} 御中"),
        ]
        top, rh = m(32), m(9)
        d.rectangle((m(18), top, m(192), top + 6 * rh), outline=0, width=2)
        for i, (label, value) in enumerate(cells):
            y = top + i * rh
            if i:
                d.line((m(18), y, m(192), y), fill=0, width=1)
            d.text((m(21), y + rh // 2), label, font=body, fill=0, anchor="lm")
            d.text((m(58), y + rh // 2), value, font=body, fill=0, anchor="lm")
        d.line((m(54), top, m(54), top + 6 * rh), fill=0, width=1)
        d.text((m(18), m(92)), "下記のとおり発注します。", font=body, fill=0)
        _table(ctx, d, order, chunk, m(100), "grid")
        _footer(ctx, d)
        pages.append(img)
    return pages


@register("memo")
def memo(ctx: Ctx, order: Order) -> list[Image.Image]:
    """表を使わない箇条書き。「品名 [品番]」の左に番号、右に数量・単位（と単価）。

    1ページ10行まで。
    """
    m, w, st = ctx.mm, ctx.width, order.style
    chunks = paginate(order.lines, 10)
    pages: list[Image.Image] = []
    for p, chunk in enumerate(chunks, start=1):
        img, d = _new_page(ctx)
        _header(ctx, d, order, p, len(chunks))
        body = ctx.font(11.5)
        y = m(94)
        for ln in chunk:
            tail = f"  [{ln.code}]" if "code" in st.columns and ln.code else ""
            d.text((m(18), y), f"{ln.line_no}. {ln.name}{tail}", font=body, fill=0)
            d.text((w - m(40), y), f"{ln.quantity:,}", font=_qty_font(ctx, ln), fill=0, anchor="ra")
            d.text((w - m(38), y), ln.unit, font=body, fill=0)
            if "price" in st.columns:
                d.text((w - m(18), y), f"@{ln.unit_price:,}", font=body, fill=0, anchor="ra")
            y += m(12)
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
            if "code" in order.style.columns:
                d.text((ctx.width - m(18), y), f"品番 {ln.code}", font=small, fill=0, anchor="ra")
            d.text(
                (ctx.width - m(60), y + m(9)),
                f"{ln.quantity:,}",
                font=_qty_font(ctx, ln),
                fill=0,
                anchor="ra",
            )
            d.text((ctx.width - m(58), y + m(9)), ln.unit, font=body, fill=0)
            if "price" in order.style.columns:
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


# ---- 取引先ごとの書式（実際の取引先と同じく、同じ会社はいつも同じ書式）----
# 書式を足す: ここに1行（`customers.csv` に足した取引先コードで）。必要なら上に書式の関数を1つ。
CUSTOMER_STYLES: dict[str, Style] = {
    "C001": Style(layout="grid"),
    "C002": Style(
        layout="plain",
        columns=("no", "code", "name", "qty", "unit", "price"),
        date_style="slash",
        order_number="PO{ymd}-{token}-{n:03d}",
        order_label="発注No.",
        issue_label="発注日",
        wanted_label="納期",
        title="発 注 書",
        p_abbrev=0.5,
        p_separator=0.3,
        sep_style=0,
        code_rate=0.8,
    ),
    "C003": Style(
        layout="right",
        columns=("name", "code", "qty", "unit", "price"),
        date_style="wareki",
        order_number="{cust}/{token}/{n:03d}",
        p_fullwidth=0.5,
        code_rate=0.6,
    ),
    "C004": Style(
        layout="slip",
        columns=("no", "name", "qty", "unit", "price", "amount"),
        date_style="noyear",
        order_number="{token}-{n:04d}",
        order_label="注文No.",
        title="発 注 伝 票",
        p_abbrev=0.6,
        sep_style=3,
    ),
    "C005": Style(
        layout="memo",
        columns=("name", "code", "qty", "unit"),
        date_style="slash",
        order_number="M{ymd}{token}{n:02d}",
        order_label="受付番号",
        title="ご 注 文",
        title_align="left",
        p_fullwidth=0.3,
        code_rate=0.5,
    ),
    "C006": Style(
        layout="ledger",
        columns=("code", "name", "qty", "unit", "price", "amount"),
        labels=(("name", "品名・規格"), ("qty", "発注数")),
        date_style="noyear_slash",
        order_number="{cust}-{token}-{n:03d}",
        order_label="発注番号",
        wanted_label="納品希望日",
        p_separator=0.4,
        sep_style=1,
        code_rate=0.9,
    ),
    "C007": Style(
        layout="grid",
        columns=("name", "code", "qty", "unit"),
        labels=(("name", "品目"), ("qty", "数")),
        date_style="wareki",
        order_number="{ymd}-{cust}-{token}-{n:02d}",
        title="注文書",
        title_align="left",
        p_fullwidth=0.1,
        p_abbrev=0.1,
        p_separator=0.1,
        sep_style=2,
        code_rate=0.7,
    ),
    "C008": Style(
        layout="plain",
        columns=("no", "name", "code", "qty", "unit", "price"),
        date_style="noyear",
        order_number="No.{token}{n:03d}",
        order_label="注文No.",
        issue_label="日付",
        p_fullwidth=0.6,
        sep_style=0,
        code_rate=0.4,
    ),
    "C009": Style(
        layout="slip",
        columns=("code", "name", "qty", "unit", "price", "amount"),
        labels=(("code", "型番"),),
        date_style="kanji",
        order_number="{cust}{ymd}{token}{n:02d}",
        order_label="発注番号",
        title="発 注 書",
        p_abbrev=0.4,
        sep_style=2,
        code_rate=0.75,
    ),
    "C010": Style(
        layout="ledger",
        columns=("no", "name", "qty", "unit", "price"),
        labels=(("qty", "注文数"),),
        date_style="slash",
        order_number="{cust}.{token}.{n:03d}",
        order_label="注文ID",
        title="注文書",
        title_align="left",
        p_fullwidth=0.3,
        sep_style=1,
    ),
}
