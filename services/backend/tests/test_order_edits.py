"""修正からやり直す段階（設計書7.2 規則5）。

画面の `order-edit.ts` の「計算に関わる修正」と同じ判定。
"""

from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from juhacchu.contract.api_schemas import ApproveRequest, HeaderEdit, LineEdit
from juhacchu.db.models import Order, OrderLine
from juhacchu.orders.edits import InvalidEdit, restart_stage
from juhacchu.pipeline.stages import Stage

CUSTOMER = uuid4()
PRODUCT = uuid4()
OTHER = uuid4()


def _order() -> Order:
    return Order(
        id=uuid4(),
        customer_id=CUSTOMER,
        order_number="PO-1",
        requested_date=date(2026, 12, 20),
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
        pytest.param(None, [{"line_no": 1, "unit": "箱"}], Stage.allocation, id="unit"),
        pytest.param({"requested_date": "2026-12-25"}, [], Stage.allocation, id="requested_date"),
        pytest.param(None, [{"line_no": 2, "product_id": PRODUCT}], None, id="product_from_null"),
        pytest.param(
            None, [{"line_no": 1, "product_id": OTHER}], Stage.allocation, id="product_to_other"
        ),
        pytest.param(None, [{"line_no": 1, "raw_name": "六角ボルト"}], None, id="raw_name_only"),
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
