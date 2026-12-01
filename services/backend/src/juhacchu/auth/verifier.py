from typing import Any, Protocol, TypedDict, cast

from firebase_admin import App  # pyright: ignore[reportMissingTypeStubs]
from firebase_admin import auth as firebase_auth  # pyright: ignore[reportMissingTypeStubs]


class InvalidToken(Exception):
    """トークンが無効（期限切れ・改ざん・不明）。"""


class Claims(TypedDict):
    uid: str
    tenantId: str | None
    role: str | None


class TokenVerifier(Protocol):
    def verify(self, token: str) -> Claims:
        """無効なトークンは `InvalidToken` を投げる。"""
        ...


class FirebaseTokenVerifier:
    """Firebase の ID トークンを確かめ、カスタムクレーム `tenantId`・`role` を取り出す。

    失効の確かめ（check_revoked）は既定で行わない。利用停止は API が毎回 `users.active` を
    見て止める（設計書11章）ので、リクエストごとに Firebase へ問い合わせなくてよい。
    公開鍵の取得の失敗（CertificateFetchError）はトークンの問題ではないので、そのまま投げる。
    """

    def __init__(self, app: App | None = None, *, check_revoked: bool = False) -> None:
        self._app = app
        self._check_revoked = check_revoked

    def verify(self, token: str) -> Claims:
        try:
            decoded = cast(
                dict[str, Any],
                firebase_auth.verify_id_token(  # pyright: ignore[reportUnknownMemberType]
                    token, app=self._app, check_revoked=self._check_revoked
                ),
            )
        except (
            firebase_auth.InvalidIdTokenError,  # Expired / Revoked はこの派生
            firebase_auth.UserDisabledError,
            ValueError,
        ) as e:
            raise InvalidToken(str(e)) from e
        tenant_id, role = decoded.get("tenantId"), decoded.get("role")
        return {
            "uid": str(decoded["uid"]),
            "tenantId": tenant_id if isinstance(tenant_id, str) else None,
            "role": role if isinstance(role, str) else None,
        }
