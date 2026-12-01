"""Cloud Tasks の TaskQueue。テストでは使わない（RecordingTaskQueue に差し替える）。

worker は認証なしの呼び出しを許可しない。タスクには、worker の呼び出し権限（run.invoker）を
持つサービスアカウントの OIDC トークンを付けさせる（設計書9章）。
"""

import json
from typing import Protocol

from google.api_core.exceptions import AlreadyExists
from google.cloud import tasks_v2


class _Client(Protocol):
    def create_task(self, *, parent: str, task: tasks_v2.Task) -> tasks_v2.Task: ...


class CloudTasksQueue:
    def __init__(
        self,
        *,
        project: str,
        location: str,
        queue: str,
        worker_url: str,
        invoker_email: str,
        client: _Client | None = None,
    ) -> None:
        self._client: _Client = client or tasks_v2.CloudTasksClient()
        self._parent = tasks_v2.CloudTasksClient.queue_path(project, location, queue)
        self._worker_url = worker_url.rstrip("/")
        self._invoker_email = invoker_email

    def enqueue(self, *, task_name: str, url_path: str, payload: dict[str, object]) -> None:
        """同じ task_name の二重登録（`AlreadyExists`）は成功扱いで無視する。"""
        task = tasks_v2.Task(
            name=f"{self._parent}/tasks/{task_name}",
            http_request=tasks_v2.HttpRequest(
                http_method=tasks_v2.HttpMethod.POST,
                url=f"{self._worker_url}{url_path}",
                headers={"Content-Type": "application/json"},
                body=json.dumps(payload).encode(),
                oidc_token=tasks_v2.OidcToken(
                    service_account_email=self._invoker_email, audience=self._worker_url
                ),
            ),
        )
        try:
            self._client.create_task(parent=self._parent, task=task)
        except AlreadyExists:
            return
