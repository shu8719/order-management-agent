"""修正からやり直す段階（設計書7.2 規則5）。

画面の `order-edit.ts` の「計算に関わる修正」と同じ判定。
"""

from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from juhacchu.contract.api_schemas import ApproveRequest, HeaderEdit, LineEdit
from juhacchu.db.models import Order, OrderLine
from juhacchu.orders.edits import InvalidEdit, apply_edits, restart_stage
from juhacchu.pipeline.stages import Stage

CUSTOMER = uuid4()
PRODUCT = uuid4()
OTHER = uuid4()


def _order(stage: Stage = Stage.allocation) -> Order:
    return Order(
        id=uuid4(),
        customer_id=CUSTOMER,
        order_number="PO-1",
        requested_date=date(2026, 12, 20),
        stage=stage,
    )


def _lines() -> list[OrderLine]:
    return [
        OrderLine(line_no=1, raw_name="ボルト", quantity=10, unit="個", product_id=PRODUCT),
        OrderLine(line_no=2, raw_name="ナット", quantity=5, unit="個", product_id=None),
    ]


def _req(
    *, header: dict[str, Any] | None = None, lines: list[dict[str, Any]] | None = None
) -> ApproveRequest:
    return ApproveRequest(
        version=1,
        line_edits=[LineEdit.model_validate(e) for e in lines or []],
        header_edit=HeaderEdit.model_validate(header) if header is not None else None,
    )


@pytest.mark.parametrize(
    ("header", "lines", "expected"),
    [
        pytest.param({"customer_id": OTHER}, [], Stage.matching, id="customer"),
        pytest.param(None, [{"line_no": 1, "quantity": 12}], Stage.allocation, id="quantity"),
        # 単位を直したら、品番も照合からやり直す（単位が品番の選び分けに効くため。人が選んだ
        # 品番は変えない: test_unit_edit_restarts_matching_unless_locked）
        pytest.param(None, [{"line_no": 1, "unit": "箱"}], Stage.matching, id="unit"),
        pytest.param(
            None,
            [{"line_no": 1, "unit": "箱", "quantity": 12}],
            Stage.matching,
            id="unit_and_quantity",
        ),
        pytest.param({"requested_date": "2026-12-25"}, [], Stage.allocation, id="requested_date"),
        # 品番が決まっていなかった行で品番を選ぶ: まだ引き当てていないので在庫から（照合で止まって
        # いた注文は、止まった段階の次（在庫）からの再開で変わらない）
        pytest.param(
            None, [{"line_no": 2, "product_id": PRODUCT}], Stage.allocation, id="product_from_null"
        ),
        pytest.param(
            None, [{"line_no": 1, "product_id": OTHER}], Stage.allocation, id="product_to_other"
        ),
        pytest.param(None, [{"line_no": 1, "raw_name": "六角ボルト"}], None, id="raw_name_only"),
        # 回答の下書きがまだ無い（在庫で止まった）注文: 回答係はこれから動くので、やり直さない
        pytest.param(None, [{"line_no": 1, "reply_date": "2026-12-24"}], None, id="reply_date"),
        pytest.param({"order_number": "PO-2"}, [], None, id="order_number_only"),
        pytest.param(
            {"customer_id": OTHER},
            [{"line_no": 1, "quantity": 12}],
            Stage.matching,
            id="customer_and_quantity",
        ),
        pytest.param(None, [], None, id="no_edits"),
        # 今と同じ値を送っても修正ではない
        pytest.param(
            {"customer_id": CUSTOMER, "requested_date": "2026-12-20"},
            [{"line_no": 1, "quantity": 10, "unit": "個", "product_id": PRODUCT}],
            None,
            id="same_values",
        ),
    ],
)
def test_restart_stage(
    header: dict[str, Any] | None, lines: list[dict[str, Any]], expected: Stage | None
) -> None:
    assert restart_stage(_order(), _lines(), _req(header=header, lines=lines)) == expected


def test_unit_edit_restarts_matching_unless_locked() -> None:
    """人が選んだ品番（product_locked）の明細は、単位を直しても在庫から。同じ承認で品番も選ぶ
    なら、その品番は人が決めたものなので、これも在庫から。品番が未決定の明細は照合から。"""
    unit = {"line_no": 1, "unit": "箱"}
    rows = _lines()
    assert restart_stage(_order(), rows, _req(lines=[unit])) == Stage.matching

    rows[0].product_locked = True
    assert restart_stage(_order(), rows, _req(lines=[unit])) == Stage.allocation

    rows[0].product_locked = False
    chosen = {**unit, "product_id": OTHER}
    assert restart_stage(_order(), rows, _req(lines=[chosen])) == Stage.allocation

    undecided = {"line_no": 2, "unit": "箱"}  # 品番が決まっていない行
    assert restart_stage(_order(), _lines(), _req(lines=[undecided])) == Stage.matching

    same = {"line_no": 1, "unit": "個"}  # 今と同じ単位は修正ではない
    assert restart_stage(_order(), _lines(), _req(lines=[same])) is None


@pytest.mark.parametrize("stage", [Stage.reply, Stage.done])
@pytest.mark.parametrize(
    ("header", "lines", "expected"),
    [
        pytest.param(
            None, [{"line_no": 1, "reply_date": "2026-12-24"}], Stage.reply, id="reply_date"
        ),
        pytest.param(
            None, [{"line_no": 1, "reply_date": None}], Stage.reply, id="reply_date_clear"
        ),
        pytest.param({"order_number": "PO-2"}, [], Stage.reply, id="order_number"),
        pytest.param(None, [{"line_no": 1, "raw_name": "六角ボルト"}], None, id="raw_name_only"),
        pytest.param(
            {"order_number": "PO-2"},
            [{"line_no": 1, "quantity": 12}],
            Stage.allocation,
            id="order_number_and_quantity",
        ),
        pytest.param({"order_number": "PO-1"}, [], None, id="same_order_number"),
    ],
)
def test_reply_fields_restart_reply_once_a_draft_exists(
    stage: Stage, header: dict[str, Any] | None, lines: list[dict[str, Any]], expected: Stage | None
) -> None:
    """回答の下書きがある（回答か完了の段階の）注文で、文面に出る回答納期・注文番号を直したら、
    回答係からやり直す（下書きを確定したデータに合わせる。設計書17章）。"""
    order, rows = _order(stage), _lines()
    rows[0].reply_date = date(2026, 12, 22)
    assert restart_stage(order, rows, _req(header=header, lines=lines)) == expected


def test_restart_stage_rejects_unknown_line() -> None:
    with pytest.raises(InvalidEdit):
        restart_stage(_order(), _lines(), _req(lines=[{"line_no": 9, "quantity": 1}]))


def test_line_edit_accepts_reply_date() -> None:
    edit = LineEdit.model_validate({"line_no": 1, "reply_date": "2026-12-24"})
    assert edit.reply_date == date(2026, 12, 24)


@pytest.mark.parametrize(
    ("model", "field"),
    [
        (LineEdit, "product_id"),
        (LineEdit, "quantity"),
        (LineEdit, "unit"),
        (LineEdit, "raw_name"),
        (HeaderEdit, "customer_id"),
        (HeaderEdit, "requested_date"),
        (HeaderEdit, "order_number"),
    ],
)
def test_explicit_null_is_rejected_except_reply_date(
    model: type[LineEdit] | type[HeaderEdit], field: str
) -> None:
    """省略は「直さない」。null を送れるのは回答納期（消す）だけ。"""
    with pytest.raises(ValidationError):
        model.model_validate({"line_no": 1, field: None})


def test_null_reply_date_is_a_clear_not_a_restart() -> None:
    edit = LineEdit.model_validate({"line_no": 1, "reply_date": None})
    assert "reply_date" in edit.model_fields_set
    lines = _lines()
    lines[0].reply_date = date(2026, 12, 24)
    req = ApproveRequest(version=1, line_edits=[edit])
    assert restart_stage(_order(), lines, req) is None


def test_edit_fields_document_null_handling() -> None:
    line = LineEdit.model_json_schema()["properties"]
    header = HeaderEdit.model_json_schema()["properties"]
    assert "null" in line["reply_date"]["description"]
    for props, field in [(line, "quantity"), (header, "customer_id")]:
        assert "422" in props[field]["description"], field


def test_human_reply_date_locks_and_clearing_unlocks() -> None:
    """人が回答納期を入れた明細には印を付け（在庫係が上書きしない）、消したら印も外す。"""
    order, lines = _order(), _lines()
    lines[1].reply_date_locked = False
    session = Session()  # 回答納期だけの修正では DB を読まない

    apply_edits(session, order, lines, _req(lines=[{"line_no": 2, "reply_date": "2026-12-24"}]))
    assert (lines[1].reply_date, lines[1].reply_date_locked) == (date(2026, 12, 24), True)

    apply_edits(session, order, lines, _req(lines=[{"line_no": 2, "reply_date": None}]))
    assert (lines[1].reply_date, lines[1].reply_date_locked) == (None, False)
