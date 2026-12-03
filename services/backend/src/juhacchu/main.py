"""本番の api・worker を環境変数（Settings）から組み立てる。Cloud Run の起動コマンド:

    uvicorn --factory juhacchu.main:api_app    --host 0.0.0.0 --port 8080
    uvicorn --factory juhacchu.main:worker_app --host 0.0.0.0 --port 8080

Google の認証は、Cloud Run に付けたサービスアカウント（ADC）を使う。鍵のファイルは使わない。
足りない設定があれば、GCP の client を作る前に `MissingSettings` で落とす。
"""

import logging
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI

from juhacchu.adapters import build_blob_store, build_summary_store, build_task_queue
from juhacchu.adapters.local import HttpTaskQueue, LocalBlobStore
from juhacchu.api.app import ApiDeps, create_api
from juhacchu.api.root import create_root
from juhacchu.db.engine import make_engine
from juhacchu.llm.port import Llm
from juhacchu.pipeline.build import build_handlers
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


# 手元の署名つき URL の鍵。手元の開発専用（本番では使われない）。
_LOCAL_SIGNING_KEY = b"juhacchu-local-dev-signing-key"


def _is_local(settings: Settings) -> bool:
    """手元の組み立てか。エミュレータ（Auth・Firestore）が両方なければ、起動しない。"""
    if settings.environment != "local":
        return False
    if not settings.firebase_emulators:
        raise RuntimeError(
            "JUHACCHU_ENVIRONMENT=local requires FIREBASE_AUTH_EMULATOR_HOST and "
            "FIRESTORE_EMULATOR_HOST (refusing to run local mode against real services)"
        )
    return True


def _local_blobs(settings: Settings) -> LocalBlobStore:
    return LocalBlobStore(Path(settings.local_dir) / "blobs", _LOCAL_SIGNING_KEY, "/api")


def _local_tasks(settings: Settings) -> HttpTaskQueue:
    return HttpTaskQueue(settings.worker_url, settings.max_task_attempts)


def build_api_deps(settings: Settings) -> ApiDeps:
    if _is_local(settings):
        return _build_local_api_deps(settings)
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


def _build_local_api_deps(settings: Settings) -> ApiDeps:
    """手元: GCS・Cloud Tasks の代わりにファイルと HTTP。Firestore・Auth はエミュレータ。"""
    settings.require("database_url", "project_id", "worker_url")
    _init_firebase(settings)
    from juhacchu.adapters.firebase_identity import FirebaseIdentityAdmin
    from juhacchu.auth.verifier import FirebaseTokenVerifier

    return ApiDeps(
        engine=make_engine(settings.database_url),
        blobs=_local_blobs(settings),
        tasks=_local_tasks(settings),
        summaries=build_summary_store(settings),
        identity=FirebaseIdentityAdmin(settings.firebase_web_api_key),
        clock=SystemClock(),
        verifier=FirebaseTokenVerifier(),
        settings=settings,
    )


def build_llm(settings: Settings) -> Llm:
    """`Settings.llm` に応じた Llm。canned（決まった応答）は手元だけで使える。"""
    if settings.llm == "canned":
        if settings.environment != "local":
            raise RuntimeError(
                "JUHACCHU_LLM=canned is only allowed with JUHACCHU_ENVIRONMENT=local"
            )
        from juhacchu.llm.canned import CannedLlm

        return CannedLlm()
    from juhacchu.llm.vertex import VertexLlm

    if settings.environment == "local":
        # 手元の project_id はエミュレータ用（demo-）なので、Vertex には別に指定させる
        settings.require("llm_project")
    return VertexLlm(
        settings.llm_project or settings.project_id,
        settings.llm_location,
        embed_location=settings.embedding_location or settings.llm_location,
    )


def build_worker_deps(settings: Settings) -> WorkerDeps:
    if _is_local(settings):
        settings.require("database_url", "project_id", "worker_url")
        llm = build_llm(settings)
        deps = WorkerDeps(
            engine=make_engine(settings.database_url),
            blobs=_local_blobs(settings),
            tasks=_local_tasks(settings),
            summaries=build_summary_store(settings),
            clock=SystemClock(),
            settings=settings,
            llm=llm,
        )
    else:
        settings.require(*_COMMON, *_TASKS)
        llm = build_llm(settings)
        deps = WorkerDeps(
            engine=make_engine(settings.database_url),
            blobs=build_blob_store(settings),
            tasks=build_task_queue(settings),
            summaries=build_summary_store(settings),
            clock=SystemClock(),
            settings=settings,
            llm=llm,
        )
    deps.handlers = build_handlers(deps, llm)
    return deps


def api_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    settings = Settings()  # pyright: ignore[reportCallIssue]
    return create_root(create_api(build_api_deps(settings)))


def worker_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    settings = Settings()  # pyright: ignore[reportCallIssue]
    return create_worker(build_worker_deps(settings))
