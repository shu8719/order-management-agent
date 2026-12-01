"""運営者向けの会社作成。`juhacchu_operator`（BYPASSRLS）で直接つなぐ、RLS を迂回できる唯一の場所。

    OPERATOR_DATABASE_URL=... uv run python -m juhacchu.tenants.cli create \
        --name <会社名> --admin-email <email>
"""

import argparse
import os
import sys
from uuid import UUID

from sqlalchemy import Engine, text

from juhacchu.db.engine import make_engine
from juhacchu.ports import IdentityAdmin


def create_tenant(
    engine: Engine, identity: IdentityAdmin, *, name: str, admin_email: str
) -> tuple[UUID, str]:
    """会社と最初の admin を作り、(会社ID, uid) を返す。

    DB（会社と行）を先に commit し、そのあと Firebase のクレームとパスワード設定メールを送る。
    """
    email = admin_email.strip().lower()
    uid = identity.create_or_get_user(email, email)
    with engine.begin() as conn:
        tenant_id: UUID = conn.execute(
            text("INSERT INTO tenants (name) VALUES (:name) RETURNING id"), {"name": name}
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, role, display_name, active)"
                " VALUES (:id, :t, :email, 'admin', :dn, true)"
            ),
            {"id": uid, "t": tenant_id, "email": email, "dn": email},
        )
    identity.set_claims(uid, tenant_id, "admin")
    identity.send_password_setup(email)
    return tenant_id, uid


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="juhacchu.tenants.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="会社と最初の admin を作る")
    create.add_argument("--name", required=True)
    create.add_argument("--admin-email", required=True)
    args = parser.parse_args(argv)

    url = os.environ.get("OPERATOR_DATABASE_URL")
    if not url:
        print("OPERATOR_DATABASE_URL is required", file=sys.stderr)
        return 2
    from juhacchu.adapters.firebase_identity import FirebaseIdentityAdmin

    engine = make_engine(url)
    tenant_id, uid = create_tenant(
        engine, FirebaseIdentityAdmin(), name=args.name, admin_email=args.admin_email
    )
    print(f"tenant_id={tenant_id} admin_uid={uid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
