"""AI（LLM）を呼ぶ差し替え口。本番は Vertex AI の Gemini（`VertexLlm`）、手元は決まった応答
（`CannedLlm`）、テストは記録した応答（`testing.fakes.ScriptedLlm`）。

呼び出しは DB のトランザクションの外で行う（設計書7.4）。応答が使えない（JSON として読めない・
型に合わない・空・安全フィルタでの拒否）ときは `LlmOutputError` を投げ、段階の失敗として扱う。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel


class LlmOutputError(Exception):
    """応答が使えない（JSON として読めない・型に合わない・空・安全フィルタでの拒否）。"""


@dataclass(frozen=True)
class LlmResult[T: BaseModel]:
    value: T
    model: str  # 実際に答えたモデル（分かれば版まで）
    input_tokens: int
    output_tokens: int


# 埋め込みの次元（products.embedding は vector(768)）
EMBED_DIM = 768
# document: 品番マスタの側（RETRIEVAL_DOCUMENT）、query: 注文書の明細の側（RETRIEVAL_QUERY）
EmbedTask = Literal["document", "query"]


@dataclass(frozen=True)
class EmbedResult:
    vectors: list[list[float]]  # texts と同じ順・同じ数。どれも EMBED_DIM 次元
    model: str
    input_tokens: int | None  # 応答に数が無ければ None（0 とは数えない。費用は「不明」）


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

    def embed(
        self,
        *,
        model: str,
        texts: Sequence[str],
        task: EmbedTask,
        timeout_seconds: float | None = None,
    ) -> EmbedResult:
        """文ごとに `EMBED_DIM` 次元の埋め込みを返す。数・次元が合わなければ `LlmOutputError`。"""
        ...
