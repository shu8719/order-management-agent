"""本番の api・worker を環境変数（Settings）から組み立てる。Cloud Run の起動コマンド:

    uvicorn --factory juhacchu.main:api_app    --host 0.0.0.0 --port 8080
    uvicorn --factory juhacchu.main:worker_app --host 0.0.0.0 --port 8080

Google の認証は、Cloud Run に付けたサービスアカウント（ADC）を使う。鍵のファイルは使わない。
足りない設定があれば、GCP の client を作る前に `MissingSettings` で落とす。
"""

import logging
from datetime import UTC, datetime

from fastapi import FastAPI

from juhacchu.adapters import build_blob_store, build_summary_store, build_task_queue
from juhacchu.api.app import ApiDeps, create_api
from juhacchu.db.engine import make_engine
from juhacchu.settings import Settings
from juhacchu.worker.app import WorkerDeps, create_worker

_COMMON = ("database_url", "project_id", "region", "bucket", "task_queue", "worker_url")
_TASKS = ("tasks_invoker_email",)


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


def _init_firebase(settings: Settings) -> None:
    import firebase_admin  # pyright: ignore[reportMissingTypeStubs]

    if not firebase_admin._apps:  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]
        firebase_admin.initialize_app(  # pyright: ignore[reportUnknownMemberType]
            options={"projectId": settings.project_id}
        )


def build_api_deps(settings: Settings) -> ApiDeps:
    settings.require(*_COMMON, *_TASKS, "firebase_web_api_key")
    _init_firebase(settings)
    from juhacchu.adapters.firebase_identity import FirebaseIdentityAdmin
    from juhacchu.auth.verifier import FirebaseTokenVerifier

    return ApiDeps(
        engine=make_engine(settings.database_url),
        blobs=build_blob_store(settings),
        tasks=build_task_queue(settings),
        summaries=build_summary_store(settings),
        identity=FirebaseIdentityAdmin(settings.firebase_web_api_key),
        clock=SystemClock(),
        verifier=FirebaseTokenVerifier(),
        settings=settings,
    )


def build_worker_deps(settings: Settings) -> WorkerDeps:
    settings.require(*_COMMON, *_TASKS)
    return WorkerDeps(
        engine=make_engine(settings.database_url),
        blobs=build_blob_store(settings),
        tasks=build_task_queue(settings),
        summaries=build_summary_store(settings),
        clock=SystemClock(),
        settings=settings,
    )


def api_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    return create_api(build_api_deps(Settings()))


def worker_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    return create_worker(build_worker_deps(Settings()))
