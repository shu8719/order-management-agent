"""読み誤りへの守り（設計書17章）: 確信度が高いのに読み誤った値を、その取引先の過去の注文と
比べて拾う。

どれも DB に触らない純粋な関数で、手がかり（過去の注文）は呼ぶ側が普通の値で渡す。読取の係
（`pipeline/extraction.py`）は書き込みのトランザクションの中で過去の注文を引いて渡し、評価
（`data/eval/guards.py`）は記録した答えに同じ関数を当てる。取引先が決まっているときだけ呼ぶこと。
手がかりが足りなければ何も言わない（重複だけは手がかりの数に関わらず見る）。
"""

import unicodedata
from collections.abc import Sequence

# 注文番号の形・単価の有無を見るのに要る、確定した注文の数の下限
MIN_HISTORY = 3
# 注文番号の「いつもの形」が、これより多くの種類にばらついていれば、形では判断しない
MAX_SHAPES = 2
# 手がかりにする、確定した注文の数の上限（新しい順）
HISTORY_LIMIT = 20


def _shape_char(c: str) -> str:
    if c.isdecimal():
        return "9"
    if c.isascii() and c.isalpha():
        return "A" if c.isupper() else "a"
    if c.isalpha():
        return "あ"  # かな・漢字（全角の英字も）
    return c


def order_number_shape(s: str) -> str:
    """注文番号の形: 数字は 9、英大文字は A、英小文字は a、かな・漢字は あ、記号と空白はそのまま。
    連続はまとめない（桁数の違いも形の違いとして見るため）。先に NFKC で全角・半角をそろえる。"""
    return "".join(_shape_char(c) for c in unicodedata.normalize("NFKC", s))


def order_number_reasons(
    current: str | None,
    confirmed: Sequence[str],
    *,
    min_history: int = MIN_HISTORY,
    max_shapes: int = MAX_SHAPES,
) -> list[str]:
    """今回の注文番号の形が、確定した注文（新しい順に最大 `HISTORY_LIMIT` 件）のどの形とも違うとき。

    確定した注文が `MIN_HISTORY` 件未満、または形が `MAX_SHAPES` 種類を超えるときは何も言わない。
    `min_history`・`max_shapes` は評価の試算（決まりを変えた表）用で、本番は既定のまま呼ぶ。
    """
    number = (current or "").strip()
    history = [n for n in confirmed[:HISTORY_LIMIT] if n.strip()]
    if not number or len(history) < min_history:
        return []
    shapes = {order_number_shape(n.strip()) for n in history}
    if len(shapes) > max_shapes or order_number_shape(number) in shapes:
        return []
    return [
        f"注文番号「{number}」が、この取引先のいつもの形（例: {history[0].strip()}）と違います。"
        "確かめてください。"
    ]


def duplicate_order_number_reasons(
    current: str | None, existing: Sequence[tuple[str, int]]
) -> list[str]:
    """同じ取引先の、差し戻し以外の注文（注文番号, 受注番号。新しい順）に、同じ注文番号があるとき。

    今回の注文自体と差し戻した注文は、呼ぶ側が除いて渡す。
    """
    number = unicodedata.normalize("NFKC", (current or "").strip())
    if not number:
        return []
    for other, receipt_no in existing:
        if unicodedata.normalize("NFKC", other.strip()) == number:
            return [
                f"この取引先から同じ注文番号の注文（#{receipt_no}）がすでにあります。"
                "重複していないか確かめてください。"
            ]
    return []


def price_column_reasons(
    unit_prices: Sequence[int | None],
    confirmed_had_price: Sequence[bool],
    *,
    min_history: int = MIN_HISTORY,
) -> list[str]:
    """確定した注文（新しい順に最大 `HISTORY_LIMIT` 件）が `MIN_HISTORY` 件以上あり、そのすべてで
    単価のある明細があったのに、今回は全明細の単価が空のとき（単価の列の読み落とし）。"""
    history = confirmed_had_price[:HISTORY_LIMIT]
    if (
        not unit_prices
        or len(history) < min_history
        or not all(history)
        or any(p is not None for p in unit_prices)
    ):
        return []
    return [
        "この取引先の注文書にはいつも単価がありますが、今回は読み取れませんでした。"
        "確かめてください。"
    ]
