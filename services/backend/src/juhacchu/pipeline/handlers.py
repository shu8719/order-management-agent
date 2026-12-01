"""段階の処理（handler）の型と、何もしない handler。

handler は DB のトランザクションの外で呼ばれる（設計書7.4の「処理」）。結果は runner が
条件付きで書き込む。本物の handler は段2以降で差し替える。
"""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from juhacchu.pipeline.stages import NEXT_STAGE, Stage


@dataclass(frozen=True)
class StageContext:
    tenant_id: UUID
    order_id: UUID
    stage: Stage
    attempt: int


@dataclass
class StageResult:
    output: dict[str, object]
    review_reasons: list[str]
    progress_text: str | None


class StageHandler(Protocol):
    def __call__(self, ctx: StageContext) -> StageResult: ...


def passthrough(ctx: StageContext) -> StageResult:
    return StageResult(output={}, review_reasons=[], progress_text=None)


PASSTHROUGH_HANDLERS: dict[Stage, StageHandler] = dict.fromkeys(NEXT_STAGE, passthrough)
