"""手元用の決まった応答を返す Llm（`JUHACCHU_LLM=canned`）。本物の Gemini を呼ばずに通しで動かす。

受付は「注文書、取引先 = 手元の種の1社目」。読取は「2行の注文、確信度 0.95」。
"""

from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel

from juhacchu.llm.port import LlmResult
from juhacchu.pipeline.extraction import ExtractedLine, ExtractionOutput, ReadValue
from juhacchu.pipeline.intake import IntakeOutput
from juhacchu.tenants.dev_seed import CUSTOMERS


def _v[T](value: T) -> ReadValue[T]:
    return ReadValue(value=value, confidence=0.95)


_RESPONSES: dict[type[BaseModel], BaseModel] = {
    IntakeOutput: IntakeOutput(
        doc_type="order", customer_code=CUSTOMERS[0][0], multiple_orders=False
    ),
    ExtractionOutput: ExtractionOutput(
        order_number=_v("PO-0001"),
        requested_date=_v(date(2026, 12, 20)),
        lines=[
            ExtractedLine(
                line_no=n,
                raw_name=_v(name),
                raw_code=_v(code),
                quantity=_v(qty),
                unit=_v("個"),
                unit_price=_v(price),
            )
            for n, name, code, qty, price in (
                (1, "六角ボルト M8x30", "BLT-M8-30", 100, 25),
                (2, "平ワッシャ M8", "WSH-M8", 200, 8),
            )
        ],
    ),
}


class CannedLlm:
    def generate[T: BaseModel](
        self,
        *,
        model: str,
        prompt: str,
        images: Sequence[bytes],
        schema: type[T],
        timeout_seconds: float | None = None,
    ) -> LlmResult[T]:
        canned = _RESPONSES.get(schema)
        if canned is None:
            raise LookupError(f"no canned response for {schema.__name__}")
        return LlmResult(schema.model_validate(canned.model_dump()), "canned", 0, 0)
