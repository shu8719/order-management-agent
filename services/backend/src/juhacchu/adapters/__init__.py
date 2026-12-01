"""本物のアダプタを Settings から作る。google の client は差し替えられる（テスト用）。"""

from typing import TYPE_CHECKING, Any

from juhacchu.ports import SummaryStore
from juhacchu.settings import Settings

if TYPE_CHECKING:
    from juhacchu.adapters.cloud_tasks import CloudTasksQueue
    from juhacchu.adapters.gcs import GcsBlobStore


def build_summary_store(settings: Settings) -> SummaryStore:
    """本物の SummaryStore（Firestore）を作る。CLI がここを通す。

    `FIRESTORE_EMULATOR_HOST` があればエミュレータにつなぐ（google-cloud-firestore の仕様）。
    """
    from google.cloud import firestore  # pyright: ignore[reportMissingTypeStubs]

    from juhacchu.adapters.firestore import FirestoreSummaryStore

    return FirestoreSummaryStore(firestore.Client(project=settings.project_id or None))


def build_task_queue(settings: Settings, client: Any = None) -> "CloudTasksQueue":
    """Cloud Tasks のキュー `projects/{project_id}/locations/{region}/queues/{task_queue}`。

    タスクは `worker_url` に、`tasks_invoker_email` の OIDC トークンを付けて届く。
    """
    settings.require("project_id", "region", "task_queue", "worker_url", "tasks_invoker_email")
    from juhacchu.adapters.cloud_tasks import CloudTasksQueue

    return CloudTasksQueue(
        project=settings.project_id,
        location=settings.region,
        queue=settings.task_queue,
        worker_url=settings.worker_url,
        invoker_email=settings.tasks_invoker_email,
        client=client,
    )


def build_blob_store(settings: Settings, client: Any = None) -> "GcsBlobStore":
    settings.require("bucket")
    from juhacchu.adapters.gcs import GcsBlobStore

    if client is None:
        from google.cloud import storage  # pyright: ignore[reportMissingTypeStubs]

        client = storage.Client(project=settings.project_id or None)
    return GcsBlobStore(settings.bucket, client=client)
