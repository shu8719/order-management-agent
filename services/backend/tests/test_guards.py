"""読み誤りへの守り（pipeline/guards.py）。DB に触らない純粋な関数（評価の記録にも使う）。"""

import pytest

from juhacchu.pipeline.guards import (
    duplicate_order_number_reasons,
    order_number_reasons,
    order_number_shape,
    price_column_reasons,
)


@pytest.mark.parametrize(
    ("text", "shape"),
    [
        ("PO-1001", "AA-9999"),
        ("po-1001", "aa-9999"),
        ("PO 1001", "AA 9999"),
        ("注文書No.12", "あああAa.99"),
        # 全角は半角にそろえてから見る（NFKC）
        ("ＰＯ-１００１", "AA-9999"),
        ("ＡＢ", "AA"),
        ("", ""),
        ("A1b2", "A9a9"),
    ],
)
def test_order_number_shape(text: str, shape: str) -> None:
    assert order_number_shape(text) == shape


def test_order_number_shape_ignores_width() -> None:
    assert order_number_shape("ＡＢ") == order_number_shape("AB")


def test_order_number_guard_ignores_width() -> None:
    history = ["KK-001", "KK-002", "KK-003"]
    assert order_number_reasons("ＫＫ－００４", history) == []


def test_order_number_shape_keeps_length() -> None:
    """連続をまとめない（桁の落ちた読み誤りに気づくため）。"""
    assert order_number_shape("12345") != order_number_shape("1234")


def test_order_number_guard_needs_history() -> None:
    """確定した注文が2件以下なら何も言わない。"""
    assert order_number_reasons("X", []) == []
    assert order_number_reasons("X", ["PO-1001", "PO-1002"]) == []


def test_order_number_guard_flags_new_shape() -> None:
    history = ["PO-1003", "PO-1002", "PO-1001"]
    assert order_number_reasons("PO-100", history) == [
        "注文番号「PO-100」が、この取引先のいつもの形（例: PO-1003）と違います。確かめてください。"
    ]


def test_order_number_guard_allows_known_shapes() -> None:
    history = ["PO-1003", "PO-1002", "A-20261", "PO-1001"]  # 形は2種類
    assert order_number_reasons("PO-2000", history) == []
    assert order_number_reasons("B-30000", history) == []


def test_order_number_guard_says_nothing_with_three_or_more_shapes() -> None:
    history = ["PO-1003", "A-20261", "1234"]
    assert order_number_reasons("zzz", history) == []


def test_order_number_guard_ignores_unread_number() -> None:
    history = ["PO-1003", "PO-1002", "PO-1001"]
    assert order_number_reasons(None, history) == []
    assert order_number_reasons("  ", history) == []


def test_duplicate_order_number_flagged() -> None:
    existing = [("PO-1", 3), ("PO-7", 12), ("PO-7", 5)]
    assert duplicate_order_number_reasons("PO-7", existing) == [
        "この取引先から同じ注文番号の注文（#12）がすでにあります。重複していないか確かめてください。"
    ]


def test_duplicate_order_number_ignores_width() -> None:
    assert duplicate_order_number_reasons("KK－01", [("KK-01", 4)]) != []
    assert duplicate_order_number_reasons("KK-01", [("ＫＫ-０１", 4)]) != []


def test_duplicate_order_number_not_flagged_without_a_match() -> None:
    assert duplicate_order_number_reasons("PO-9", [("PO-1", 3)]) == []
    assert duplicate_order_number_reasons(None, [("PO-1", 3)]) == []
    assert duplicate_order_number_reasons("PO-9", []) == []


def test_price_column_guard() -> None:
    history = [True, True, True]
    assert price_column_reasons([None, None], history) == [
        "この取引先の注文書にはいつも単価がありますが、今回は読み取れませんでした。確かめてください。"
    ]
    assert price_column_reasons([None, 25], history) == []  # 1つでもあれば（個別は clean が見る）


@pytest.mark.parametrize(
    "history",
    [[], [True, True], [True, True, False], [False, False, False]],
    ids=["none", "too_few", "not_always", "never"],
)
def test_price_column_guard_needs_a_priced_history(history: list[bool]) -> None:
    assert price_column_reasons([None], history) == []


def test_price_column_guard_ignores_an_empty_order() -> None:
    """明細が0行のときは「明細を読み取れませんでした」が出る。単価の指摘は足さない。"""
    assert price_column_reasons([], [True, True, True]) == []


def test_thresholds_can_be_overridden_for_simulation() -> None:
    two = ["A-1", "A-2"]
    assert order_number_reasons("ZZ", two) == []  # 既定は3件以上
    assert order_number_reasons("ZZ", two, min_history=2) != []
    shapes = ["A-1", "AA-1", "AAA-1"]
    assert order_number_reasons("9", shapes) == []  # 既定は3種類以上なら言わない
    assert order_number_reasons("9", shapes, max_shapes=3) != []
    assert price_column_reasons([None], [True, True]) == []
    assert price_column_reasons([None], [True, True], min_history=2) != []
