"""注文の段階（設計書7.2）と、段階ごとの引継ぎの期限（7.4）。"""

from enum import StrEnum


class Stage(StrEnum):
    intake = "intake"
    extraction = "extraction"
    matching = "matching"
    allocation = "allocation"
    reply = "reply"
    done = "done"


NEXT_STAGE: dict[Stage, Stage] = {
    Stage.intake: Stage.extraction,
    Stage.extraction: Stage.matching,
    Stage.matching: Stage.allocation,
    Stage.allocation: Stage.reply,
    Stage.reply: Stage.done,
}

# 引継ぎの期限（秒）。読取は10分、ほかは3分。
LEASE_SECONDS: dict[Stage, int] = {
    Stage.intake: 180,
    Stage.extraction: 600,
    Stage.matching: 180,
    Stage.allocation: 180,
    Stage.reply: 180,
}
