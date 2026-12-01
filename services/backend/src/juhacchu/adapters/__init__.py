from juhacchu.ports import SummaryStore
from juhacchu.settings import Settings


def build_summary_store(settings: Settings) -> SummaryStore:
    """本物の SummaryStore（Firestore）を作る。CLI がここを通す。"""
    raise NotImplementedError("Firestore adapter: Task 11")
