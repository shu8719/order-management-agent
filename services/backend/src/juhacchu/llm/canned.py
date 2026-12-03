"""手元用の決まった応答を返す Llm（`JUHACCHU_LLM=canned`）。本物の Gemini を呼ばずに通しで動かす。

受付は「注文書、取引先 = 手元の種の1社目」。読取の応答は Task 5 で足す。
"""

from collections.abc import Sequence

from pydantic import BaseModel

from juhacchu.llm.port import LlmResult
from juhacchu.pipeline.intake import IntakeOutput
from juhacchu.tenants.dev_seed import CUSTOMERS

_RESPONSES: dict[type[BaseModel], BaseModel] = {
    IntakeOutput: IntakeOutput(
        doc_type="order", customer_code=CUSTOMERS[0][0], multiple_orders=False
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
