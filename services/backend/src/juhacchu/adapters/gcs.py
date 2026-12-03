"""Cloud Storage の BlobStore。テストでは使わない（InMemoryBlobStore に差し替える）。"""

from datetime import timedelta

from google.cloud import storage  # pyright: ignore[reportMissingTypeStubs]


class GcsBlobStore:
    def __init__(self, bucket: str, client: storage.Client | None = None) -> None:  # pyright: ignore
        self._bucket = (client or storage.Client()).bucket(bucket)  # pyright: ignore

    def put(self, path: str, data: bytes, content_type: str) -> None:
        # パスは document_id で決まるので、再実行しても同じ場所を上書きするだけで済む
        self._bucket.blob(path).upload_from_string(data, content_type=content_type)  # pyright: ignore

    def get(self, path: str) -> bytes:
        return self._bucket.blob(path).download_as_bytes()  # pyright: ignore

    def signed_url(self, path: str, ttl_seconds: int) -> str:
        return self._bucket.blob(path).generate_signed_url(  # pyright: ignore
            version="v4", expiration=timedelta(seconds=ttl_seconds), method="GET"
        )
