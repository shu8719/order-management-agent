"""本番の組み立て（Settings → 本物のアダプタ）。GCP は呼ばず、client を差し替えて確かめる。"""

from datetime import UTC
from typing import cast

import pytest
from google.cloud import tasks_v2

from juhacchu.adapters import build_blob_store, build_task_queue
from juhacchu.main import SystemClock, build_api_deps, build_worker_deps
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
    s = Settings()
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
        build_blob_store(Settings(), client=FakeStorageClient())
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
