"""承認のときの修正（設計書7.2 規則2・5）。

- `restart_stage`: 修正から、やり直す段階を決める。画面の `apps/web/src/app/shared/domain/
  order-edit.ts`（`changesOf`・`calcLineChange`）の「計算に関わる修正」と同じ判定にする。
- `apply_edits`: 修正を注文と明細に書き、`reviews.changes` に残す差分を返す。品番を選んだ・
  変えた明細は `product_locked` にする（照合係が上書きしない）。

修正の項目を省略すると「直さない」（null を送れるのは回答納期だけで、消す。ほかの null は
契約の検証で 422）。今と同じ値を送っても修正ではない。
"""

from collections.abc import Sequence
from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from juhacchu.contract.api_schemas import ApproveRequest
from juhacchu.db.models import Customer, Order, OrderLine, Product
from juhacchu.pipeline.stages import Stage

_INT_MAX = 2**31 - 1
_STAGE_ORDER = list(Stage)
# 回答係が下書きを作った後の段階（ここで回答納期・注文番号を直すと、下書きが古くなる）
_DRAFTED = (Stage.reply, Stage.done)


class InvalidEdit(ValueError):
    """修正の内容が使えない（ない行番号・見えない取引先や品番・範囲外の数量）。422 にする。"""


def earliest(*stages: Stage | None) -> Stage | None:
    """いちばん前の段階（None は数えない）。"""
    found = [s for s in stages if s is not None]
    return min(found, key=_STAGE_ORDER.index) if found else None


def _lines_by_no(lines: Sequence[OrderLine], edits: ApproveRequest) -> dict[int, OrderLine]:
    by_no = {ln.line_no: ln for ln in lines}
    seen: set[int] = set()
    for e in edits.line_edits:
        if e.line_no not in by_no:
            raise InvalidEdit(f"line {e.line_no} does not exist")
        if e.line_no in seen:
            raise InvalidEdit(f"line {e.line_no} is edited twice")
        seen.add(e.line_no)
    return by_no


def _changed[T](new: T | None, old: T | None) -> bool:
    return new is not None and new != old


def restart_stage(order: Order, lines: Sequence[OrderLine], edits: ApproveRequest) -> Stage | None:
    """修正からやり直す段階。やり直しの要らない修正だけ（または修正なし）なら None。

    - 取引先 → 照合（取引先ごとの別名・過去平均が変わる）
    - 単位（人が選んだ品番 `product_locked` の明細・同じ承認で品番も選ぶ明細を除く）→ 照合
      （単位が品番の選び分けに効くため。人が選んだ品番は照合が変えない）
    - 数量・単位（上の除いたもの）・希望納期・品番（決まっていなかった行で選ぶのも。まだ引き当てて
      いないため）→ 在庫
    - 回答納期（消すのも）・注文番号 → 注文の段階が回答か完了（回答の下書きがある）なら回答。
      下書きを確定するデータに合わせるため。それより前の段階なら、やり直さない（回答係がこれから
      直した値で作る）
    - 品名 → やり直さない
    - 複数に当たれば、いちばん前の段階
    """
    by_no = _lines_by_no(lines, edits)
    drafted = order.stage in _DRAFTED
    found: list[Stage] = []
    header = edits.header_edit
    if header is not None:
        if _changed(header.customer_id, order.customer_id):
            found.append(Stage.matching)
        if _changed(header.requested_date, order.requested_date):
            found.append(Stage.allocation)
        if drafted and _changed(header.order_number, order.order_number):
            found.append(Stage.reply)
    for e in edits.line_edits:
        line = by_no[e.line_no]
        if _changed(e.unit, line.unit) and not (
            line.product_locked or _changed(e.product_id, line.product_id)
        ):
            # 単位は品番の選び分けに効くので、人が決めていない品番は照合からやり直す。同じ承認で
            # 品番を選ぶ（変える）なら、その品番は人が決めたもの（`apply_edits` が固定する）
            found.append(Stage.matching)
        elif (
            _changed(e.product_id, line.product_id)
            or _changed(e.quantity, line.quantity)
            or _changed(e.unit, line.unit)
        ):
            found.append(Stage.allocation)
        if drafted and "reply_date" in e.model_fields_set and e.reply_date != line.reply_date:
            found.append(Stage.reply)
    return earliest(*found)


def _json(value: object) -> object:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _diff(field: str, before: object, after: object) -> dict[str, object]:
    return {field: {"before": _json(before), "after": _json(after)}}


def apply_edits(
    session: Session, order: Order, lines: Sequence[OrderLine], edits: ApproveRequest
) -> dict[str, object]:
    """修正を注文と明細に書く。直した項目の差分（`reviews.changes`）を返す。修正がなければ {}。

    取引先・品番は、この会社に見えるものだけ（RLS）。数量は 1 以上・int4 の範囲。
    使えない修正があれば、何も書かずに InvalidEdit。
    """
    by_no = _lines_by_no(lines, edits)
    header = edits.header_edit
    customer_id = header.customer_id if header is not None else None
    if customer_id is not None and session.get(Customer, customer_id) is None:
        raise InvalidEdit("customer not found")
    for e in edits.line_edits:
        if e.product_id is not None and session.get(Product, e.product_id) is None:
            raise InvalidEdit("product not found")
        if e.quantity is not None and not 0 < e.quantity <= _INT_MAX:
            raise InvalidEdit("quantity out of range")

    changes: dict[str, object] = {}
    head: dict[str, object] = {}
    if header is not None:
        if _changed(header.customer_id, order.customer_id):
            head |= _diff("customer_id", order.customer_id, header.customer_id)
            order.customer_id = header.customer_id
        if _changed(header.requested_date, order.requested_date):
            head |= _diff("requested_date", order.requested_date, header.requested_date)
            order.requested_date = header.requested_date
        if _changed(header.order_number, order.order_number):
            head |= _diff("order_number", order.order_number, header.order_number)
            order.order_number = header.order_number
    if head:
        changes["header"] = head

    line_changes: list[dict[str, object]] = []
    for e in edits.line_edits:
        line = by_no[e.line_no]
        diff: dict[str, object] = {}
        if _changed(e.product_id, line.product_id):
            diff |= _diff("product_id", line.product_id, e.product_id)
            line.product_id = e.product_id
            line.product_locked = True  # 人が決めた品番は、照合のやり直しで上書きしない
        if _changed(e.quantity, line.quantity):
            diff |= _diff("quantity", line.quantity, e.quantity)
            line.quantity = e.quantity
        if _changed(e.unit, line.unit):
            diff |= _diff("unit", line.unit, e.unit)
            line.unit = e.unit
        if e.raw_name is not None and e.raw_name != line.raw_name:
            diff |= _diff("raw_name", line.raw_name, e.raw_name)
            line.raw_name = e.raw_name
        # 回答納期だけは null を送れる（消す）
        if "reply_date" in e.model_fields_set and e.reply_date != line.reply_date:
            diff |= _diff("reply_date", line.reply_date, e.reply_date)
            line.reply_date = e.reply_date
            # 人が入れた回答納期は在庫係が上書きしない。消したら在庫係の案に戻す
            line.reply_date_locked = e.reply_date is not None
        if diff:
            line_changes.append({"line_no": e.line_no, **diff})
    if line_changes:
        changes["lines"] = line_changes
    return changes
