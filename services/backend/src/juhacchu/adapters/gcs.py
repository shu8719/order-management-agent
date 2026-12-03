"""Cloud Storage の BlobStore。テストでは使わない（InMemoryBlobStore に差し替える）。

署名付き URL: Cloud Run の ADC（`compute_engine.Credentials`）は秘密鍵を持たないので、そのままでは
`generate_signed_url` が署名できない。ADC のアクセストークンとサービスアカウントのメールを渡し、
IAM の signBlob で署名させる（SA には自分自身への `roles/iam.serviceAccountTokenCreator` が要る）。
"""

import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any, Protocol

from google.cloud import storage  # pyright: ignore[reportMissingTypeStubs]


class SigningCredentials(Protocol):
    """google.auth の資格情報のうち、署名に使う部分。"""

    valid: bool
    token: str | None
    service_account_email: str

    def refresh(self, request: Any) -> None: ...


def _default_credentials() -> SigningCredentials:
    import google.auth  # pyright: ignore[reportMissingTypeStubs]

    credentials, _project = google.auth.default(  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    return credentials  # pyright: ignore[reportUnknownVariableType]


def _default_auth_request() -> Any:
    from google.auth.transport.requests import Request  # pyright: ignore[reportMissingTypeStubs]

    return Request()


class GcsBlobStore:
    def __init__(
        self,
        bucket: str,
        client: Any = None,  # storage.Client（テストでは差し替え）
        *,
        credentials: SigningCredentials | None = None,
        auth_request_factory: Callable[[], Any] = _default_auth_request,
    ) -> None:
        self._bucket = (client or storage.Client()).bucket(bucket)  # pyright: ignore
        # 資格情報は最初の署名のときに取る（組み立てだけでは GCP を呼ばない）
        self._credentials = credentials
        self._auth_request_factory = auth_request_factory
        self._lock = threading.Lock()

    def put(self, path: str, data: bytes, content_type: str) -> None:
        # パスは document_id で決まるので、再実行しても同じ場所を上書きするだけで済む
        self._bucket.blob(path).upload_from_string(data, content_type=content_type)  # pyright: ignore

    def get(self, path: str) -> bytes:
        return self._bucket.blob(path).download_as_bytes()  # pyright: ignore

    def _signer(self) -> tuple[str, str]:
        """(サービスアカウントのメール, アクセストークン)。トークンが無いか期限切れなら取り直す。"""
        with self._lock:
            if self._credentials is None:
                self._credentials = _default_credentials()
            creds = self._credentials
            # compute_engine の資格情報は、refresh するまでメールが "default" のまま
            if not creds.valid or creds.token is None:
                creds.refresh(self._auth_request_factory())
            assert creds.token is not None
            return creds.service_account_email, creds.token

    def signed_url(self, path: str, ttl_seconds: int) -> str:
        email, token = self._signer()
        return self._bucket.blob(path).generate_signed_url(  # pyright: ignore
            version="v4",
            expiration=timedelta(seconds=ttl_seconds),
            method="GET",
            service_account_email=email,
            access_token=token,
        )
