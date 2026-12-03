"""本番・手元の worker の段階の処理（handler）を組む。

テストの既定は素通り（`PASSTHROUGH_HANDLERS`）。
"""

from collections.abc import Mapping
from typing import TYPE_CHECKING

from juhacchu.llm.port import Llm
from juhacchu.pipeline.allocation import allocation_handler
from juhacchu.pipeline.extraction import extraction_handler
from juhacchu.pipeline.handlers import PASSTHROUGH_HANDLERS, StageHandler
from juhacchu.pipeline.intake import intake_handler
from juhacchu.pipeline.matching import matching_handler
from juhacchu.pipeline.reply import reply_handler
from juhacchu.pipeline.stages import Stage

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps


def build_handlers(deps: "WorkerDeps", llm: Llm) -> Mapping[Stage, StageHandler]:
    """受付・読取・照合・在庫・回答は本物。"""
    return {
        **PASSTHROUGH_HANDLERS,
        Stage.intake: intake_handler(deps, llm),
        Stage.extraction: extraction_handler(deps, llm),
        Stage.matching: matching_handler(deps, llm),
        Stage.allocation: allocation_handler(deps),
        Stage.reply: reply_handler(deps, llm),
    }
