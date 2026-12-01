"""リクエストの利用者（Principal）を決める FastAPI の依存。

会社と役割はリクエストのパラメータから受け取らない。トークンのクレームと `users` の行から
決め、役割は `users.role` を正とする（設計書9章・11章）。
"""

from typing import TYPE_CHECKING, Annotated, NoReturn, cast
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from juhacchu.auth.principal import Principal, parse_role
from juhacchu.auth.verifier import InvalidToken
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import User

if TYPE_CHECKING:
    from juhacchu.api.app import ApiDeps

_bearer = HTTPBearer(auto_error=False, description="Firebase の ID トークン")


def _unauthorized() -> NoReturn:
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="unauthorized",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _forbidden() -> NoReturn:
    # 理由（クレームの欠け・行なし・停止中・食い違い）は返さない
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden")


def current_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    """トークンが無い・無効なら 401。クレームの欠け、`users` の行が無い、`active=false`、
    クレームと行の会社・役割の食い違いは、すべて 403。"""
    deps = cast("ApiDeps", request.app.state.deps)
    if credentials is None:
        _unauthorized()
    try:
        claims = deps.verifier.verify(credentials.credentials)
    except InvalidToken:
        _unauthorized()

    claim_role = parse_role(claims.get("role"))
    raw_tenant = claims.get("tenantId")
    if claim_role is None or not raw_tenant:
        _forbidden()
    try:
        tenant_id = UUID(raw_tenant)
    except ValueError:
        _forbidden()

    if deps.engine is None:
        raise RuntimeError("ApiDeps.engine is not configured")
    # RLS により、クレームの会社の行しか見えない（他社の行は「行なし」になる）
    with tenant_session(deps.engine, tenant_id) as session:
        user = session.get(User, claims["uid"])
    if user is None or not user.active or user.tenant_id != tenant_id:
        _forbidden()
    row_role = parse_role(user.role)
    if row_role is None or row_role != claim_role:
        _forbidden()
    return Principal(uid=user.id, tenant_id=user.tenant_id, role=row_role)
