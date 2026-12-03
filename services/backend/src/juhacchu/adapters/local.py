"""手元で動かすためのアダプタ（Cloud Storage・Cloud Tasks の代わり）。本番では使わない。"""

import hashlib
import hmac
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)


class LocalBlobStore:
    """ファイルに書く BlobStore。署名つき URL は `{base_url}/local-blobs/{path}?exp=..&sig=..`。"""

    def __init__(self, root: Path, signing_key: bytes, base_url: str) -> None:
        self._root = root
        self._key = signing_key
        self._base_url = base_url.rstrip("/")

    def _sign(self, path: str, exp: int) -> str:
        return hmac.new(self._key, f"{path}\n{exp}".encode(), hashlib.sha256).hexdigest()

    def _file(self, path: str) -> Path | None:
        if ".." in Path(path).parts or path.startswith("/"):
            return None
        target = (self._root / path).resolve()
        if not target.is_relative_to(self._root.resolve()):
            return None
        return target

    def put(self, path: str, data: bytes, content_type: str) -> None:
        target = self._file(path)
        if target is None:
            raise ValueError("invalid blob path")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.with_name(target.name + ".content-type").write_text(content_type)

    def get(self, path: str) -> bytes:
        target = self._file(path)
        if target is None:
            raise ValueError("invalid blob path")
        return target.read_bytes()

    def signed_url(self, path: str, ttl_seconds: int) -> str:
        exp = int(time.time()) + ttl_seconds
        return f"{self._base_url}/local-blobs/{quote(path)}?exp={exp}&sig={self._sign(path, exp)}"

    def read_signed(self, path: str, exp: int, sig: str) -> tuple[bytes, str] | None:
        """署名・期限・パスを確かめて中身を返す。だめなら None（呼び出し側が 404 にする）。"""
        expected = self._sign(path, exp).encode()
        if not hmac.compare_digest(sig.encode(), expected) or exp < time.time():
            return None
        target = self._file(path)
        if target is None or not target.is_file():
            return None
        ct_file = target.with_name(target.name + ".content-type")
        content_type = ct_file.read_text() if ct_file.is_file() else "application/octet-stream"
        return target.read_bytes(), content_type


class HttpTaskQueue:
    """Cloud Tasks の真似。worker に直接 POST する（別スレッド）。

    同じ task_name は二度目以降は無視する。503 か接続の失敗は 2・4・8・16 秒あけて、
    `X-CloudTasks-TaskRetryCount` を増やしながら `max_attempts` 回まで送る。
    """

    def __init__(
        self,
        worker_url: str,
        max_attempts: int,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._worker_url = worker_url.rstrip("/")
        self._max_attempts = max_attempts
        self._client = client or httpx.Client(timeout=30.0)
        self._sleep = sleep
        self._seen: set[str] = set()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()

    def enqueue(self, *, task_name: str, url_path: str, payload: dict[str, object]) -> None:
        with self._lock:
            if task_name in self._seen:
                return
            self._seen.add(task_name)
            thread = threading.Thread(
                target=self._deliver, args=(task_name, url_path, payload), daemon=True
            )
            self._threads.append(thread)
        thread.start()

    def join(self) -> None:
        """配信中のスレッドが終わるのを待つ（テスト用）。"""
        with self._lock:
            threads = list(self._threads)
        for t in threads:
            t.join()

    def _deliver(self, task_name: str, url_path: str, payload: dict[str, object]) -> None:
        url = self._worker_url + url_path
        try:
            for attempt in range(self._max_attempts):
                try:
                    resp = self._client.post(
                        url, json=payload, headers={"X-CloudTasks-TaskRetryCount": str(attempt)}
                    )
                    if resp.status_code != 503:
                        if resp.status_code >= 400:
                            logger.warning(
                                "task %s: worker returned %s", task_name, resp.status_code
                            )
                        return
                except httpx.TransportError:
                    logger.info("task %s: worker unreachable (attempt %d)", task_name, attempt)
                if attempt + 1 < self._max_attempts:
                    self._sleep(2 ** (attempt + 1) if attempt < 4 else 16)
            logger.error("task %s: gave up after %d attempts", task_name, self._max_attempts)
        except Exception:
            logger.exception("task %s: gave up (unexpected error)", task_name)
