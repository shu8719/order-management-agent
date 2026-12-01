"""Cloud Tasks の TaskQueue（本物の Cloud Tasks は呼ばず、client を差し替えて確かめる）。"""

import json

import pytest
from google.api_core.exceptions import AlreadyExists, ServiceUnavailable
from google.cloud import tasks_v2

from juhacchu.adapters.cloud_tasks import CloudTasksQueue


class FakeClient:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, tasks_v2.Task]] = []
        self.error = error

    def create_task(self, *, parent: str, task: tasks_v2.Task) -> tasks_v2.Task:
        self.calls.append((parent, task))
        if self.error is not None:
            raise self.error
        return task


def make(client: FakeClient) -> CloudTasksQueue:
    return CloudTasksQueue(
        project="proj",
        location="asia-northeast1",
        queue="pipeline",
        worker_url="https://worker.example.run.app",
        invoker_email="tasks-invoker-sa@proj.iam.gserviceaccount.com",
        client=client,
    )


def test_enqueue_creates_named_http_task_with_oidc_token() -> None:
    client = FakeClient()
    payload: dict[str, object] = {"tenant_id": "t", "order_id": "o", "stage": "intake"}
    make(client).enqueue(task_name="o-intake-1", url_path="/internal/tasks/intake", payload=payload)

    [(parent, task)] = client.calls
    assert parent == "projects/proj/locations/asia-northeast1/queues/pipeline"
    assert task.name == f"{parent}/tasks/o-intake-1"
    req = task.http_request
    assert req.http_method == tasks_v2.HttpMethod.POST
    assert req.url == "https://worker.example.run.app/internal/tasks/intake"
    assert req.headers["Content-Type"] == "application/json"
    assert json.loads(req.body) == payload
    assert req.oidc_token.service_account_email == "tasks-invoker-sa@proj.iam.gserviceaccount.com"
    assert req.oidc_token.audience == "https://worker.example.run.app"


def test_already_exists_is_treated_as_success() -> None:
    client = FakeClient(AlreadyExists("task exists"))
    make(client).enqueue(task_name="o-intake-1", url_path="/internal/tasks/intake", payload={})
    assert len(client.calls) == 1


def test_other_errors_propagate() -> None:
    client = FakeClient(ServiceUnavailable("down"))
    with pytest.raises(ServiceUnavailable):
        make(client).enqueue(task_name="o-intake-1", url_path="/internal/tasks/intake", payload={})
