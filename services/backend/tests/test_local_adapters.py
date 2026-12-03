import time
from pathlib import Path

import httpx
import pytest

from juhacchu.adapters.local import HttpTaskQueue, LocalBlobStore


def _split(url: str) -> tuple[str, dict[str, str]]:
    parsed = httpx.URL("http://x" + url)
    return parsed.path, dict(parsed.params)


def test_local_blob_roundtrip_and_signature(tmp_path: Path) -> None:
    store = LocalBlobStore(tmp_path, b"key", "/api")
    store.put("t/doc.pdf", b"%PDF", "application/pdf")
    assert (tmp_path / "t" / "doc.pdf").read_bytes() == b"%PDF"

    url = store.signed_url("t/doc.pdf", 60)
    assert url.startswith("/api/local-blobs/t/doc.pdf?exp=")
    _, q = _split(url)
    exp, sig = int(q["exp"]), q["sig"]

    assert store.read_signed("t/doc.pdf", exp, sig) == (b"%PDF", "application/pdf")
    assert store.read_signed("t/doc.pdf", exp, "0" * 64) is None
    assert store.read_signed("t/other.pdf", exp, sig) is None
    assert store.read_signed("t/doc.pdf", exp + 1, sig) is None
    store.put("t/x.pdf", b"x", "application/pdf")
    expired = store.signed_url("t/x.pdf", -10)
    _, q2 = _split(expired)
    assert store.read_signed("t/x.pdf", int(q2["exp"]), q2["sig"]) is None


def test_local_blob_rejects_parent_paths(tmp_path: Path) -> None:
    (tmp_path / "root").mkdir()
    (tmp_path / "secret.txt").write_bytes(b"s")
    store = LocalBlobStore(tmp_path / "root", b"key", "/api")
    url = store.signed_url("../secret.txt", 60)
    _, q = _split(url)
    assert store.read_signed("../secret.txt", int(q["exp"]), q["sig"]) is None


def test_local_blob_get(tmp_path: Path) -> None:
    store = LocalBlobStore(tmp_path / "root", b"key", "/api")
    store.put("t/pages/1.png", b"png", "image/png")
    assert store.get("t/pages/1.png") == b"png"
    (tmp_path / "secret.txt").write_bytes(b"s")
    with pytest.raises(ValueError):
        store.get("../secret.txt")
    with pytest.raises(FileNotFoundError):
        store.get("t/pages/2.png")


class FakeWorker:
    def __init__(self, statuses: list[int]) -> None:
        self.statuses = list(statuses)
        self.retry_counts: list[str | None] = []
        self.paths: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        self.retry_counts.append(request.headers.get("X-CloudTasks-TaskRetryCount"))
        return httpx.Response(self.statuses.pop(0) if self.statuses else 200)


def _queue(worker: FakeWorker, sleeps: list[float] | None = None) -> HttpTaskQueue:
    return HttpTaskQueue(
        "http://worker",
        5,
        client=httpx.Client(transport=httpx.MockTransport(worker)),
        sleep=(sleeps if sleeps is not None else []).append,
    )


def test_http_task_queue_dedupes_by_name() -> None:
    worker = FakeWorker([])
    q = _queue(worker)
    q.enqueue(task_name="a", url_path="/internal/tasks/intake", payload={"order_id": "1"})
    q.enqueue(task_name="a", url_path="/internal/tasks/intake", payload={"order_id": "1"})
    q.enqueue(task_name="b", url_path="/internal/tasks/extraction", payload={})
    q.join()
    assert sorted(worker.paths) == ["/internal/tasks/extraction", "/internal/tasks/intake"]


def test_http_task_queue_retries_503_with_increasing_retry_count() -> None:
    worker = FakeWorker([503, 503, 200])
    sleeps: list[float] = []
    q = _queue(worker, sleeps)
    q.enqueue(task_name="a", url_path="/internal/tasks/intake", payload={})
    q.join()
    assert worker.retry_counts == ["0", "1", "2"]
    assert sleeps == [2, 4]


def test_http_task_queue_stops_at_max_attempts() -> None:
    worker = FakeWorker([503] * 10)
    q = HttpTaskQueue(
        "http://worker",
        3,
        client=httpx.Client(transport=httpx.MockTransport(worker)),
        sleep=lambda _s: None,
    )
    q.enqueue(task_name="a", url_path="/x", payload={})
    q.join()
    assert len(worker.retry_counts) == 3


def test_http_task_queue_retries_connection_errors() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 2:
            raise httpx.ConnectError("down")
        return httpx.Response(200)

    q = HttpTaskQueue(
        "http://worker",
        5,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _s: None,
    )
    q.enqueue(task_name="a", url_path="/x", payload={})
    q.join()
    assert len(calls) == 2


def test_http_task_queue_enqueue_does_not_block() -> None:
    release: list[float] = []

    def slow(sleep_for: float) -> None:
        time.sleep(0.2)
        release.append(sleep_for)

    worker = FakeWorker([503, 200])
    q = HttpTaskQueue(
        "http://worker",
        5,
        client=httpx.Client(transport=httpx.MockTransport(worker)),
        sleep=slow,
    )
    started = time.monotonic()
    q.enqueue(task_name="a", url_path="/x", payload={})
    assert time.monotonic() - started < 0.15
    q.join()
    assert len(worker.retry_counts) == 2


@pytest.mark.parametrize("name", ["a"])
def test_http_task_queue_posts_payload_as_json(name: str) -> None:
    seen: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200)

    q = HttpTaskQueue(
        "http://worker/", 5, client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    q.enqueue(task_name=name, url_path="/internal/tasks/intake", payload={"stage": "intake"})
    q.join()
    assert seen == [b'{"stage":"intake"}'] or seen == [b'{"stage": "intake"}']


def test_http_task_queue_logs_unexpected_errors(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise ValueError("boom")

    q = HttpTaskQueue(
        "http://worker", 5, client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with caplog.at_level("ERROR"):
        q.enqueue(task_name="a", url_path="/x", payload={})
        q.join()
    assert "gave up" in caplog.text
