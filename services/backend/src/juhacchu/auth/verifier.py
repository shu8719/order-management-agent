from typing import Protocol, TypedDict


class InvalidToken(Exception):
    """トークンが無効（期限切れ・改ざん・不明）。"""


class Claims(TypedDict):
    uid: str
    tenantId: str | None
    role: str | None


class TokenVerifier(Protocol):
    def verify(self, token: str) -> Claims: ...
