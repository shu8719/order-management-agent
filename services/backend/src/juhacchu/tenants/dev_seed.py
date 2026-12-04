"""手元の開発用の種。会社・取引先・品番・利用者を、DB・Auth エミュレータ・Firestore に作る（冪等）。

利用者のメールアドレスとパスワードは、画面の `pnpm emulators:seed` と同じ。
"""

from pathlib import Path
from typing import Protocol
from uuid import UUID

from sqlalchemy import Engine, text

from juhacchu.auth.principal import Role
from juhacchu.contract.firestore_docs import MemberDoc
from juhacchu.ports import IdentityAdmin, SummaryStore
from juhacchu.settings import auth_emulator_set
from juhacchu.tenants.masters import decode_csv, load_masters

DEV_TENANT_NAME = "大阪精機（開発用）"
DEV_PASSWORD = "password123"
FIRST_CUSTOMER_CODE = "C001"  # data/samples/customers.csv の先頭（CannedLlm が取引先として返す）

USERS: tuple[tuple[str, str, Role], ...] = (
    ("sato@example.com", "佐藤 花子", "approver"),
    ("suzuki@example.com", "鈴木 一郎", "admin"),
    ("takahashi@example.com", "高橋 健", "viewer"),
)

SAMPLES = Path(__file__).resolve().parents[5] / "data" / "samples"


class DevIdentity(IdentityAdmin, Protocol):
    def set_password(self, uid: str, password: str) -> None: ...


def _sample(name: str) -> str:
    return decode_csv((SAMPLES / name).read_bytes())


def seed_dev(operator_engine: Engine, identity_admin: DevIdentity, summaries: SummaryStore) -> None:
    if not auth_emulator_set():
        raise RuntimeError(
            "seed_dev only runs against the Auth emulator (FIREBASE_AUTH_EMULATOR_HOST)"
        )
    with operator_engine.begin() as conn:
        tenant_id: UUID | None = conn.execute(
            text("SELECT id FROM tenants WHERE name = :n ORDER BY id LIMIT 1"),
            {"n": DEV_TENANT_NAME},
        ).scalar_one_or_none()
        if tenant_id is None:
            tenant_id = conn.execute(
                text("INSERT INTO tenants (name) VALUES (:n) RETURNING id"), {"n": DEV_TENANT_NAME}
            ).scalar_one()
    assert tenant_id is not None
    # 見本のマスタと在庫は `load-masters` と同じ読み込みで入れる（何度でも同じ結果になる）
    load_masters(
        operator_engine,
        tenant_id,
        customers_csv=_sample("customers.csv"),
        products_csv=_sample("products.csv"),
        inventory_csv=_sample("inventory.csv"),
        inbound_csv=_sample("inbound.csv"),
    )

    for email, display_name, role in USERS:
        uid = identity_admin.create_or_get_user(email, display_name)
        with operator_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, tenant_id, email, role, display_name, active)"
                    " VALUES (:id, :t, :e, :r, :n, true)"
                    " ON CONFLICT (id) DO UPDATE SET role = :r, display_name = :n, active = true"
                ),
                {"id": uid, "t": tenant_id, "e": email, "r": role, "n": display_name},
            )
        identity_admin.set_password(uid, DEV_PASSWORD)
        identity_admin.set_claims(uid, tenant_id, role)
        summaries.put_member(tenant_id, uid, MemberDoc(active=True, role=role))
