"""Cloud Storage の署名付き URL。Cloud Run の ADC（秘密鍵のない資格情報）でも署名できるように、
アクセストークンとサービスアカウントのメールを渡して IAM signBlob で署名させる。GCP は呼ばない。"""

from datetime import timedelta
from typing import Any

from juhacchu.adapters.gcs import GcsBlobStore


class FakeBlob:
    def __init__(self, calls: list[dict[str, Any]]) -> None:
        self._calls = calls

    def generate_signed_url(self, **kwargs: Any) -> str:
        self._calls.append(kwargs)
        return "https://storage.example/signed"


class FakeBucket:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.paths: list[str] = []

    def blob(self, path: str) -> FakeBlob:
        self.paths.append(path)
        return FakeBlob(self.calls)


class FakeClient:
    def __init__(self) -> None:
        self.bucket_obj = FakeBucket()

    def bucket(self, name: str) -> FakeBucket:
        return self.bucket_obj


class FakeCredentials:
    """compute_engine.Credentials の形。refresh するまでトークンもメールも決まらない。"""

    def __init__(self, *, valid: bool) -> None:
        self.valid = valid
        self.token: str | None = "tok-0" if valid else None
        self.service_account_email = "api-sa@proj.iam.gserviceaccount.com" if valid else "default"
        self.refreshed_with: list[object] = []

    def refresh(self, request: object) -> None:
        self.refreshed_with.append(request)
        self.valid = True
        self.token = f"tok-{len(self.refreshed_with)}"
        self.service_account_email = "api-sa@proj.iam.gserviceaccount.com"


def make_store(creds: FakeCredentials) -> tuple[GcsBlobStore, FakeBucket, object]:
    client = FakeClient()
    request = object()
    store = GcsBlobStore(
        "b", client=client, credentials=creds, auth_request_factory=lambda: request
    )
    return store, client.bucket_obj, request


def test_signed_url_passes_token_and_service_account_for_iam_signing() -> None:
    creds = FakeCredentials(valid=True)
    store, bucket, _ = make_store(creds)

    url = store.signed_url("t/d/pages/1.png", ttl_seconds=900)

    assert url == "https://storage.example/signed"
    assert bucket.paths == ["t/d/pages/1.png"]
    [kwargs] = bucket.calls
    assert kwargs == {
        "version": "v4",
        "expiration": timedelta(seconds=900),
        "method": "GET",
        "service_account_email": "api-sa@proj.iam.gserviceaccount.com",
        "access_token": "tok-0",
    }
    assert creds.refreshed_with == []  # 有効なトークンは取り直さない


def test_signed_url_refreshes_credentials_without_a_token_first() -> None:
    creds = FakeCredentials(valid=False)
    store, bucket, request = make_store(creds)

    store.signed_url("p", ttl_seconds=60)
    store.signed_url("q", ttl_seconds=60)

    assert creds.refreshed_with == [request]  # 1回目だけ取り直す
    assert [c["access_token"] for c in bucket.calls] == ["tok-1", "tok-1"]
    assert {c["service_account_email"] for c in bucket.calls} == {
        "api-sa@proj.iam.gserviceaccount.com"
    }


def test_signed_url_refreshes_expired_token() -> None:
    creds = FakeCredentials(valid=True)
    store, bucket, _ = make_store(creds)
    store.signed_url("p", ttl_seconds=60)
    creds.valid = False  # 期限切れ

    store.signed_url("p", ttl_seconds=60)

    assert [c["access_token"] for c in bucket.calls] == ["tok-0", "tok-1"]
