"""段階の処理（handler）の型と、何もしない handler。

handler は DB のトランザクションの外で呼ばれる（設計書7.4の「処理」）。結果は runner が
条件付きで書き込む。本物の handler は `pipeline.build.build_handlers` が組む。
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from juhacchu.db.models import Order
from juhacchu.pipeline.stages import NEXT_STAGE, Stage


@dataclass(frozen=True)
class StageContext:
    tenant_id: UUID
    order_id: UUID
    stage: Stage
    attempt: int


@dataclass(frozen=True)
class StageUsage:
    """AI を使った段階の、使ったモデルとトークン数（評価と費用計算に使う）。"""

    model: str
    input_tokens: int | None  # 分からなければ None（埋め込みの応答に数が無いとき）
    output_tokens: int


# 書き込みのトランザクションの中で、この試行がまだ持ち主だと確かめた後、注文の状態を変える前に
# 呼ばれる。段階の結果を業務テーブル（orders・order_lines 等）に反映する。何度呼ばれても
# 同じ結果になるように書く（冪等）。
# 止まる理由を返すと、`StageResult.review_reasons` の後ろに足してから状態を決める（ロックの中で
# しか決まらない理由のため。在庫係の仮引当）。理由が無ければ None（か空のリスト）。
Persist = Callable[[Session, Order], list[str] | None]


@dataclass
class StageResult:
    output: dict[str, object]
    review_reasons: list[str]
    progress_text: str | None
    persist: Persist | None = None
    usage: StageUsage | None = None
    # stage_runs.input に残す、この試行の入力の要約（プロンプトの版など）
    input: dict[str, object] | None = None


class StageHandler(Protocol):
    def __call__(self, ctx: StageContext) -> StageResult: ...


def passthrough(ctx: StageContext) -> StageResult:
    return StageResult(output={}, review_reasons=[], progress_text=None)


PASSTHROUGH_HANDLERS: dict[Stage, StageHandler] = dict.fromkeys(NEXT_STAGE, passthrough)
