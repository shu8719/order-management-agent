# pyright: reportUnknownMemberType=false
"""FirestoreSummaryStore を Firestore エミュレータで確かめる。

エミュレータは本物の Firebase ではない（手元で動く）。`FIRESTORE_EMULATOR_HOST` がないときは
飛ばす。ルートの `make adapter-check`（`make check` から呼ぶ）がエミュレータを起動して流す。
"""

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from google.cloud import firestore  # pyright: ignore[reportMissingTypeStubs]

from juhacchu.adapters.firestore import FirestoreSummaryStore
from juhacchu.contract.firestore_docs import ActivityDoc, MemberDoc, OrderSummaryDoc, StatsDoc

pytestmark = pytest.mark.skipif(
    not os.environ.get("FIRESTORE_EMULATOR_HOST"), reason="needs the Firestore emulator"
)

NOW = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


@pytest.fixture
def store() -> Iterator[FirestoreSummaryStore]:
    client = firestore.Client(project="demo-juhacchu")
    yield FirestoreSummaryStore(client)
    client.close()


def summary(version: int, status: str = "processing") -> OrderSummaryDoc:
    return OrderSummaryDoc.model_validate(
        {
            "receiptNo": 1042,
            "customerName": None,
            "receivedAt": NOW,
            "source": "upload",
            "lineCount": 0,
            "amount": None,
            "stage": "extraction",
            "status": status,
            "progressText": "3枚を読取中" if status == "processing" else None,
            "reviewReason": None,
            "updatedAt": NOW,
            "batchApprovable": False,
            "version": version,
        }
    )


def read(store: FirestoreSummaryStore, path: str) -> dict[str, object] | None:
    snap = store.client.document(path).get()
    return snap.to_dict() if snap.exists else None


def test_order_summary_is_written_in_contract_shape(store: FirestoreSummaryStore) -> None:
    tenant, order = uuid4(), uuid4()
    store.put_order_summary(tenant, order, summary(3))
    stored = read(store, f"tenants/{tenant}/orderSummaries/{order}")
    assert stored is not None
    # 契約（firestore.schema.json）のとおり、時刻は ISO 8601 の文字列で持つ
    assert OrderSummaryDoc.model_validate(stored) == summary(3)
    assert stored["receivedAt"] == "2026-12-01T09:30:00Z"


def test_older_summary_does_not_overwrite_newer(store: FirestoreSummaryStore) -> None:
    tenant, order = uuid4(), uuid4()
    path = f"tenants/{tenant}/orderSummaries/{order}"
    store.put_order_summary(tenant, order, summary(5, "queued"))

    store.put_order_summary(tenant, order, summary(4, "processing"))  # 遅れて届いた古い要約
    assert read(store, path) == summary(5, "queued").model_dump(mode="json")

    store.put_order_summary(tenant, order, summary(5, "processing"))  # 同じ版は上書き（冪等）
    assert (read(store, path) or {})["status"] == "processing"
    store.put_order_summary(tenant, order, summary(6, "awaiting_approval"))
    assert (read(store, path) or {})["version"] == 6


def test_activity_member_and_stats_are_set_by_id(store: FirestoreSummaryStore) -> None:
    tenant: UUID = uuid4()
    event = uuid4()
    activity = ActivityDoc(at=NOW, agentId="intake", orderId="o1", message="#1 を受信しました")
    store.add_activity(tenant, event, activity)
    store.add_activity(tenant, event, activity)  # 同じイベントIDの再送は上書き
    assert read(store, f"tenants/{tenant}/activity/{event}") == activity.model_dump(mode="json")
    assert len(list(store.client.collection(f"tenants/{tenant}/activity").stream())) == 1

    store.put_member(tenant, "uid-1", MemberDoc(active=True, role="admin"))
    store.put_member(tenant, "uid-1", MemberDoc(active=False, role="admin"))
    assert read(store, f"tenants/{tenant}/members/uid-1") == {"active": False, "role": "admin"}

    stats = StatsDoc(
        date="2026-12-01",
        received=2,
        receivedUpload=2,
        receivedEmail=0,
        noEditApprovalRate=None,
        avgSeconds=None,
    )
    store.put_stats(tenant, stats)
    assert read(store, f"tenants/{tenant}/stats/today") == stats.model_dump(mode="json")
