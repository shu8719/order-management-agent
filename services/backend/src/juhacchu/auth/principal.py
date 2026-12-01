from dataclasses import dataclass
from typing import Literal
from uuid import UUID

Role = Literal["admin", "approver", "viewer"]


@dataclass(frozen=True)
class Principal:
    uid: str
    tenant_id: UUID
    role: Role
