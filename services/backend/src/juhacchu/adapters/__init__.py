from juhacchu.ports import SummaryStore
from juhacchu.settings import Settings


def build_summary_store(settings: Settings) -> SummaryStore:
    """本物の SummaryStore（Firestore）を作る。CLI がここを通す。

    `FIRESTORE_EMULATOR_HOST` があればエミュレータにつなぐ（google-cloud-firestore の仕様）。
    """
    from google.cloud import firestore  # pyright: ignore[reportMissingTypeStubs]

    from juhacchu.adapters.firestore import FirestoreSummaryStore

    return FirestoreSummaryStore(firestore.Client(project=settings.project_id or None))
