# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportMissingTypeStubs=false
"""SummaryStore の Firestore 実装（設計書8.2）。単体テストでは使わない（RecordingSummaryStore）。

- `tenants/{t}/orderSummaries/{orderId}`、`tenants/{t}/activity/{eventId}`、
  `tenants/{t}/members/{uid}`、`tenants/{t}/stats/today` に `set` する。同じ id への再送は
  上書きなので冪等。
- 文書は契約（`contract/firestore.schema.json`）のとおり JSON の形で書く
  （時刻は ISO 8601 の文字列）。
- 要約は、保存済みの文書の `version` より古い版では上書きしない（送信が並んで走ると、古い要約が
  後から届くことがあるため）。読んで比べて書くのを Firestore のトランザクションで行う。
"""

from typing import Any
from uuid import UUID

from google.cloud import firestore
from google.cloud.firestore_v1.transaction import Transaction

from juhacchu.contract.firestore_docs import ActivityDoc, MemberDoc, OrderSummaryDoc, StatsDoc


class FirestoreSummaryStore:
    def __init__(self, client: firestore.Client) -> None:
        self.client = client

    def _tenant(self, tenant_id: UUID) -> Any:
        return self.client.collection("tenants").document(str(tenant_id))

    def put_order_summary(self, tenant_id: UUID, order_id: UUID, doc: OrderSummaryDoc) -> None:
        ref = self._tenant(tenant_id).collection("orderSummaries").document(str(order_id))
        data = doc.model_dump(mode="json")

        @firestore.transactional
        def write(tx: Transaction) -> None:
            snap = ref.get(transaction=tx)
            if snap.exists:
                stored = (snap.to_dict() or {}).get("version")
                if isinstance(stored, int) and stored > doc.version:
                    return  # 新しい版がすでにある
            tx.set(ref, data)

        write(self.client.transaction())

    def add_activity(self, tenant_id: UUID, event_id: UUID, doc: ActivityDoc) -> None:
        ref = self._tenant(tenant_id).collection("activity").document(str(event_id))
        ref.set(doc.model_dump(mode="json"))

    def put_member(self, tenant_id: UUID, uid: str, doc: MemberDoc) -> None:
        self._tenant(tenant_id).collection("members").document(uid).set(doc.model_dump())

    def put_stats(self, tenant_id: UUID, doc: StatsDoc) -> None:
        ref = self._tenant(tenant_id).collection("stats").document("today")
        ref.set(doc.model_dump(mode="json"))
