"""本番の組み立て（Settings → 本物のアダプタ）。GCP は呼ばず、client を差し替えて確かめる。"""

import sys
from datetime import UTC
from pathlib import Path
from typing import cast

import pytest
from google.cloud import tasks_v2
from pydantic import ValidationError

from juhacchu.adapters import build_blob_store, build_task_queue
from juhacchu.adapters.local import HttpTaskQueue, LocalBlobStore
from juhacchu.llm.canned import CannedLlm
from juhacchu.llm.vertex import VertexLlm
from juhacchu.main import (
    SystemClock,
    api_app,
    build_api_deps,
    build_llm,
    build_worker_deps,
    worker_app,
)
from juhacchu.pipeline.handlers import PASSTHROUGH_HANDLERS
from juhacchu.pipeline.stages import Stage
from juhacchu.settings import MissingSettings, Settings


class FakeTasksClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tasks_v2.Task]] = []

    def create_task(self, *, parent: str, task: tasks_v2.Task) -> tasks_v2.Task:
        self.calls.append((parent, task))
        return task


class FakeBucket:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeStorageClient:
    def bucket(self, name: str) -> FakeBucket:
        return FakeBucket(name)


def deployed_settings() -> Settings:
    return Settings(
        environment="prod",
        database_url="postgresql+psycopg://juhacchu_app:pw@/juhacchu?host=/cloudsql/p:r:i",
        project_id="proj",
        region="asia-northeast1",
        bucket="proj-documents",
        task_queue="pipeline",
        worker_url="https://worker-123.asia-northeast1.run.app/",
        tasks_invoker_email="tasks-invoker-sa@proj.iam.gserviceaccount.com",
    )


def test_settings_reads_region_and_invoker_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JUHACCHU_REGION", "asia-northeast1")
    monkeypatch.setenv("JUHACCHU_TASKS_INVOKER_EMAIL", "inv@proj.iam.gserviceaccount.com")
    s = Settings(environment="prod")
    assert s.region == "asia-northeast1"
    assert s.tasks_invoker_email == "inv@proj.iam.gserviceaccount.com"


def test_task_queue_is_wired_from_settings() -> None:
    client = FakeTasksClient()
    queue = build_task_queue(deployed_settings(), client=client)
    queue.enqueue(task_name="o-intake-1", url_path="/internal/tasks/intake", payload={})

    [(parent, task)] = client.calls
    assert parent == "projects/proj/locations/asia-northeast1/queues/pipeline"
    req = task.http_request
    assert req.url == "https://worker-123.asia-northeast1.run.app/internal/tasks/intake"
    assert req.oidc_token.service_account_email == "tasks-invoker-sa@proj.iam.gserviceaccount.com"
    assert req.oidc_token.audience == "https://worker-123.asia-northeast1.run.app"


def test_task_queue_requires_region_and_invoker() -> None:
    s = deployed_settings().model_copy(update={"region": "", "tasks_invoker_email": ""})
    with pytest.raises(MissingSettings) as e:
        build_task_queue(s, client=FakeTasksClient())
    assert e.value.names == ["region", "tasks_invoker_email"]


def test_blob_store_uses_bucket_from_settings() -> None:
    store = build_blob_store(deployed_settings(), client=FakeStorageClient())
    bucket = cast(object, store._bucket)  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]
    assert isinstance(bucket, FakeBucket) and bucket.name == "proj-documents"


def test_blob_store_requires_bucket() -> None:
    with pytest.raises(MissingSettings) as e:
        build_blob_store(Settings(environment="prod"), client=FakeStorageClient())
    assert e.value.names == ["bucket"]


def test_api_deps_fail_fast_on_missing_settings() -> None:
    """GCP の client を作る前に、足りない設定をまとめて知らせる。"""
    with pytest.raises(MissingSettings) as e:
        build_api_deps(Settings(environment="prod"))
    assert set(e.value.names) >= {
        "database_url",
        "project_id",
        "region",
        "bucket",
        "task_queue",
        "worker_url",
        "tasks_invoker_email",
        "firebase_web_api_key",
    }


def test_worker_deps_fail_fast_on_missing_settings() -> None:
    with pytest.raises(MissingSettings) as e:
        build_worker_deps(Settings(environment="prod"))
    assert "firebase_web_api_key" not in e.value.names
    assert set(e.value.names) >= {"database_url", "project_id", "region", "worker_url"}


def test_system_clock_returns_utc() -> None:
    assert SystemClock().now().tzinfo is UTC


def test_settings_requires_explicit_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JUHACCHU_ENVIRONMENT", raising=False)
    with pytest.raises(ValidationError):
        Settings()  # pyright: ignore[reportCallIssue]


def test_settings_rejects_unknown_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JUHACCHU_ENVIRONMENT", "production")
    with pytest.raises(ValidationError):
        Settings()  # pyright: ignore[reportCallIssue]


def test_app_factories_fail_without_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JUHACCHU_ENVIRONMENT", raising=False)
    with pytest.raises(ValidationError):
        api_app()
    with pytest.raises(ValidationError):
        worker_app()


def _local_settings() -> Settings:
    return Settings(
        environment="local",
        database_url="postgresql+psycopg://x:y@127.0.0.1/db",
        project_id="demo-juhacchu",
        worker_url="http://127.0.0.1:8001",
        llm="canned",
    )


def test_local_mode_refuses_without_emulator_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    with pytest.raises(RuntimeError, match="EMULATOR_HOST"):
        build_api_deps(_local_settings())
    with pytest.raises(RuntimeError, match="EMULATOR_HOST"):
        build_worker_deps(_local_settings())
    # 片方だけでも起動しない
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    with pytest.raises(RuntimeError, match="EMULATOR_HOST"):
        build_worker_deps(_local_settings())


def test_local_mode_requires_its_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    empty = Settings(environment="local")
    for build in (build_api_deps, build_worker_deps):
        with pytest.raises(MissingSettings) as e:
            build(empty)
        assert e.value.names == ["database_url", "project_id", "worker_url"]


def test_local_mode_builds_local_adapters(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    settings = _local_settings().model_copy(update={"local_dir": str(tmp_path)})
    deps = build_worker_deps(settings)
    assert isinstance(deps.blobs, LocalBlobStore)
    assert isinstance(deps.tasks, HttpTaskQueue)


def test_llm_settings_defaults() -> None:
    s = Settings(environment="prod")
    assert s.llm == "vertex"
    assert (s.intake_model, s.extraction_model) == ("gemini-3.1-flash-lite", "gemini-3.5-flash")
    assert s.llm_location == "global"


def test_local_worker_wires_canned_llm_into_intake(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    deps = build_worker_deps(_local_settings().model_copy(update={"local_dir": str(tmp_path)}))
    assert isinstance(deps.llm, CannedLlm)
    assert deps.handlers[Stage.intake] is not PASSTHROUGH_HANDLERS[Stage.intake]
    assert deps.handlers[Stage.reply] is not PASSTHROUGH_HANDLERS[Stage.reply]


def test_local_vertex_needs_its_own_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """手元の project_id はエミュレータ用（demo-juhacchu）なので、Vertex には別の project。"""
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    settings = _local_settings().model_copy(update={"local_dir": str(tmp_path), "llm": "vertex"})
    with pytest.raises(MissingSettings) as e:
        build_worker_deps(settings)
    assert e.value.names == ["llm_project"]
    deps = build_worker_deps(settings.model_copy(update={"llm_project": "real-proj"}))
    assert isinstance(deps.llm, VertexLlm)
    assert (deps.llm.project, deps.llm.location) == ("real-proj", "global")


def test_prod_builds_vertex_llm_from_settings() -> None:
    llm = build_llm(deployed_settings().model_copy(update={"llm_location": "asia-northeast1"}))
    assert isinstance(llm, VertexLlm)
    assert (llm.project, llm.location) == ("proj", "asia-northeast1")


def test_embedding_defaults_are_the_values_verified_on_vertex() -> None:
    """`gemini-embedding-001` は `global` に無い（404）。2026-12-04 に check_models.py で
    asia-northeast1・2文を1回で呼べることを確かめた値が既定。"""
    s = Settings(environment="prod")
    assert (s.embedding_model, s.embedding_batch_size, s.embedding_location) == (
        "gemini-embedding-001",
        100,
        "asia-northeast1",
    )
    llm = build_llm(deployed_settings())
    assert isinstance(llm, VertexLlm)
    assert (llm.location, llm.embed_location) == ("global", "asia-northeast1")


def test_empty_embedding_location_falls_back_to_llm_location() -> None:
    llm = build_llm(
        deployed_settings().model_copy(
            update={"llm_location": "us-central1", "embedding_location": ""}
        )
    )
    assert isinstance(llm, VertexLlm)
    assert llm.embed_location == "us-central1"


def test_embedding_location_is_used_for_embed_calls() -> None:
    llm = build_llm(deployed_settings().model_copy(update={"embedding_location": "us-central1"}))
    assert isinstance(llm, VertexLlm)
    assert (llm.location, llm.embed_location) == ("global", "us-central1")


def test_prod_refuses_canned_llm() -> None:
    with pytest.raises(RuntimeError, match="canned"):
        build_worker_deps(deployed_settings().model_copy(update={"llm": "canned"}))


def test_dev_script_defaults_to_canned_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts = str(Path(__file__).resolve().parents[1] / "scripts")
    monkeypatch.setattr(sys, "path", [scripts, *sys.path])
    import dev  # scripts/dev.py

    monkeypatch.delenv("JUHACCHU_LLM", raising=False)
    assert dev.local_env()["JUHACCHU_LLM"] == "canned"
    monkeypatch.setenv("JUHACCHU_LLM", "vertex")  # 本物の Gemini を手元で使うとき
    assert dev.local_env()["JUHACCHU_LLM"] == "vertex"
