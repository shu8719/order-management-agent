from datetime import datetime
from typing import Protocol
from uuid import UUID

from juhacchu.auth.principal import Role
from juhacchu.contract.firestore_docs import ActivityDoc, MemberDoc, OrderSummaryDoc, StatsDoc


class BlobStore(Protocol):
    def put(self, path: str, data: bytes, content_type: str) -> None: ...

    def get(self, path: str) -> bytes:
        """中身を返す。無ければ例外（段階の失敗になる）。"""
        ...

    def signed_url(self, path: str, ttl_seconds: int) -> str: ...


class TaskQueue(Protocol):
    def enqueue(self, *, task_name: str, url_path: str, payload: dict[str, object]) -> None:
        """同じ task_name の二重登録は成功扱いで無視する。"""
        ...


class SummaryStore(Protocol):
    def put_order_summary(self, tenant_id: UUID, order_id: UUID, doc: OrderSummaryDoc) -> None: ...

    def add_activity(self, tenant_id: UUID, event_id: UUID, doc: ActivityDoc) -> None: ...

    def put_member(self, tenant_id: UUID, uid: str, doc: MemberDoc) -> None: ...

    def put_stats(self, tenant_id: UUID, doc: StatsDoc) -> None: ...


class IdentityAdmin(Protocol):
    def create_or_get_user(self, email: str, display_name: str) -> str:
        """Firebase の uid を返す。"""
        ...

    def set_claims(self, uid: str, tenant_id: UUID, role: Role) -> None: ...

    def send_password_setup(self, email: str) -> None: ...

    def disable_and_revoke(self, uid: str) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime:
        """UTC、tz付き。"""
        ...
