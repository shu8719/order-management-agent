"""手元の開発用の種。会社・取引先・品番・利用者を、DB・Auth エミュレータ・Firestore に作る（冪等）。

利用者のメールアドレスとパスワードは、画面の `pnpm emulators:seed` と同じ。
"""

from typing import Protocol
from uuid import UUID

from sqlalchemy import Engine, text

from juhacchu.auth.principal import Role
from juhacchu.contract.firestore_docs import MemberDoc
from juhacchu.ports import IdentityAdmin, SummaryStore
from juhacchu.settings import auth_emulator_set

DEV_TENANT_NAME = "大阪精機（開発用）"
DEV_PASSWORD = "password123"

USERS: tuple[tuple[str, str, Role], ...] = (
    ("sato@example.com", "佐藤 花子", "approver"),
    ("suzuki@example.com", "鈴木 一郎", "admin"),
    ("takahashi@example.com", "高橋 健", "viewer"),
)

CUSTOMERS = (
    ("C001", "東和機械株式会社", "06-5550-0101", "order@towa-kikai.example.com"),
    ("C002", "北斗プレス工業株式会社", "06-5550-0202", "order@hokuto-press.example.com"),
    ("C003", "みどり電装株式会社", "072-555-0303", "order@midori-denso.example.com"),
)

# (code, name, unit, unit_price, kind, lead_time_days)
PRODUCTS = (
    ("P-1001", "六角ボルト M8x30", "本", 12, "stock", None),
    ("P-1002", "ステンレスワッシャー M8", "枚", 5, "stock", None),
    ("P-2001", "ベアリング 6204ZZ", "個", 480, "stock", None),
    ("P-3001", "アルミ固定ブラケット A型", "個", 1250, "make_to_order", 7),
    ("P-3002", "特注シャフト φ20 L150", "本", 3800, "make_to_order", 14),
)


class DevIdentity(IdentityAdmin, Protocol):
    def set_password(self, uid: str, password: str) -> None: ...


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
        for code, name, fax, email in CUSTOMERS:
            conn.execute(
                text(
                    "INSERT INTO customers (tenant_id, code, name, fax, email)"
                    " VALUES (:t, :c, :n, :f, :e) ON CONFLICT (tenant_id, code) DO NOTHING"
                ),
                {"t": tenant_id, "c": code, "n": name, "f": fax, "e": email},
            )
        for code, name, unit, price, kind, lead in PRODUCTS:
            conn.execute(
                text(
                    "INSERT INTO products (tenant_id, code, name, unit, unit_price, kind,"
                    " lead_time_days) VALUES (:t, :c, :n, :u, :p, :k, :l)"
                    " ON CONFLICT (tenant_id, code) DO NOTHING"
                ),
                {"t": tenant_id, "c": code, "n": name, "u": unit, "p": price, "k": kind, "l": lead},
            )
    assert tenant_id is not None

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
