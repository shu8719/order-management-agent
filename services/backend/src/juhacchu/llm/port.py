"""AI（LLM）を呼ぶ差し替え口。本番は Vertex AI の Gemini（`VertexLlm`）、手元は決まった応答
（`CannedLlm`）、テストは記録した応答（`testing.fakes.ScriptedLlm`）。

呼び出しは DB のトランザクションの外で行う（設計書7.4）。応答が使えない（JSON として読めない・
型に合わない・空・安全フィルタでの拒否）ときは `LlmOutputError` を投げ、段階の失敗として扱う。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


class LlmOutputError(Exception):
    """応答が使えない（JSON として読めない・型に合わない・空・安全フィルタでの拒否）。"""


@dataclass(frozen=True)
class LlmResult[T: BaseModel]:
    value: T
    model: str  # 実際に答えたモデル（分かれば版まで）
    input_tokens: int
    output_tokens: int


class Llm(Protocol):
    def generate[T: BaseModel](
        self,
        *,
        model: str,
        prompt: str,
        images: Sequence[bytes],
        schema: type[T],
        timeout_seconds: float | None = None,
    ) -> LlmResult[T]:
        """画像（PNG）とプロンプトを渡し、`schema` の型の JSON で答えさせる。

        `timeout_seconds` を過ぎたら例外にする（段階の失敗として再試行される）。呼び出し側は
        引継ぎの期限より短くする（`stages.llm_timeout_seconds`）。
        """
        ...
