from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException, status

Role = Literal["admin", "approver", "viewer"]

# viewer < approver < admin。上の役割は下の役割の操作もできる。
_RANK: dict[Role, int] = {"viewer": 0, "approver": 1, "admin": 2}


@dataclass(frozen=True)
class Principal:
    uid: str
    tenant_id: UUID
    role: Role


def parse_role(value: object) -> Role | None:
    """役割の文字列なら Role を、そうでなければ None を返す。"""
    if value == "admin":
        return "admin"
    if value == "approver":
        return "approver"
    if value == "viewer":
        return "viewer"
    return None


def require_role(minimum: Role) -> Callable[..., Principal]:
    """`minimum` 以上の役割の利用者だけを通す FastAPI の依存。足りなければ 403。"""
    # 循環 import を避ける（dependencies は Principal を使う）
    from juhacchu.auth.dependencies import current_principal

    def dependency(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if _RANK[principal.role] < _RANK[minimum]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden")
        return principal

    return dependency
