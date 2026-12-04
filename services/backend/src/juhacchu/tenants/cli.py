"""運営者向けの会社作成とマスタの読み込み。`juhacchu_operator`（BYPASSRLS）で直接つなぐ、
RLS を迂回できる唯一の場所。

    OPERATOR_DATABASE_URL=... uv run python -m juhacchu.tenants.cli create \
        --name <会社名> --admin-email <email>
    OPERATOR_DATABASE_URL=... uv run python -m juhacchu.tenants.cli load-masters \
        --tenant-id <会社ID> [--customers customers.csv] [--products products.csv] \
        [--inventory inventory.csv] [--inbound inbound.csv]
"""

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import Engine, text

from juhacchu.adapters import build_summary_store
from juhacchu.contract.firestore_docs import MemberDoc
from juhacchu.db.engine import make_engine
from juhacchu.ports import IdentityAdmin, SummaryStore
from juhacchu.settings import Settings
from juhacchu.tenants.masters import MasterCsvError, UnknownTenant, decode_csv, load_masters


@dataclass(frozen=True)
class CreatedTenant:
    tenant_id: UUID
    admin_uid: str


def create_tenant(
    engine: Engine,
    identity: IdentityAdmin,
    summaries: SummaryStore,
    *,
    name: str,
    admin_email: str,
    admin_display_name: str,
) -> CreatedTenant:
    """会社と最初の admin を作る。

    DB（会社と行）を先に commit し、そのあと Firebase のクレーム、パスワード設定メール、
    members の文書を書く。
    """
    email = admin_email.strip().lower()
    uid = identity.create_or_get_user(email, admin_display_name)
    with engine.begin() as conn:
        tenant_id: UUID = conn.execute(
            text("INSERT INTO tenants (name) VALUES (:name) RETURNING id"), {"name": name}
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO users (id, tenant_id, email, role, display_name, active)"
                " VALUES (:id, :t, :email, 'admin', :dn, true)"
            ),
            {"id": uid, "t": tenant_id, "email": email, "dn": admin_display_name},
        )
    identity.set_claims(uid, tenant_id, "admin")
    identity.send_password_setup(email)
    summaries.put_member(tenant_id, uid, MemberDoc(active=True, role="admin"))
    return CreatedTenant(tenant_id=tenant_id, admin_uid=uid)


def _read(path: str | None) -> str | None:
    return decode_csv(Path(path).read_bytes()) if path is not None else None


def _load_masters(engine: Engine, args: argparse.Namespace) -> int:
    try:
        result = load_masters(
            engine,
            args.tenant_id,
            customers_csv=_read(args.customers),
            products_csv=_read(args.products),
            inventory_csv=_read(args.inventory),
            inbound_csv=_read(args.inbound),
        )
    except MasterCsvError as e:
        for line in e.errors:
            print(line, file=sys.stderr)
        print(f"{len(e.errors)} error(s); nothing was written", file=sys.stderr)
        return 1
    except UnknownTenant:
        print(f"tenant {args.tenant_id} not found; nothing was written", file=sys.stderr)
        return 1
    loaded = (
        ("customers", args.customers, result.customers),
        ("products", args.products, result.products),
        ("inventory", args.inventory, result.inventory),
        ("inbound", args.inbound, result.inbound),
    )
    for label, path, counts in loaded:
        if path is None:
            continue
        total = counts.inserted + counts.updated
        print(f"{label}: {total} (new {counts.inserted}, updated {counts.updated})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="juhacchu.tenants.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="会社と最初の admin を作る")
    create.add_argument("--name", required=True)
    create.add_argument("--admin-email", required=True)
    create.add_argument("--admin-display-name", default=None)
    masters = sub.add_parser(
        "load-masters",
        help="取引先・品番・在庫・入荷予定を CSV から入れる（入荷予定はその会社の分を入れ直す）",
    )
    masters.add_argument("--tenant-id", required=True, type=UUID)
    masters.add_argument("--customers", help="code,name[,fax,email] の CSV")
    masters.add_argument(
        "--products", help="code,name,unit,unit_price,kind[,lead_time_days] の CSV"
    )
    masters.add_argument("--inventory", help="code,on_hand,as_of の CSV（品番ごとに上書き）")
    masters.add_argument("--inbound", help="code,date,quantity の CSV（その会社の分を入れ直す）")
    args = parser.parse_args(argv)
    if args.command == "load-masters" and not any(
        (args.customers, args.products, args.inventory, args.inbound)
    ):
        masters.error("--customers・--products・--inventory・--inbound のどれかが要ります")

    url = os.environ.get("OPERATOR_DATABASE_URL")
    if not url:
        print("OPERATOR_DATABASE_URL is required", file=sys.stderr)
        return 2
    engine = make_engine(url)
    if args.command == "load-masters":
        try:
            return _load_masters(engine, args)
        finally:
            engine.dispose()

    from juhacchu.adapters.firebase_identity import FirebaseIdentityAdmin

    settings = Settings(environment="prod")
    created = create_tenant(
        engine,
        FirebaseIdentityAdmin(settings.firebase_web_api_key),
        build_summary_store(settings),
        name=args.name,
        admin_email=args.admin_email,
        admin_display_name=args.admin_display_name or args.admin_email,
    )
    print(f"tenant_id={created.tenant_id} admin_uid={created.admin_uid}")
    # create_tenant は送信に失敗すると例外にするので、ここまで来れば送れている
    print(f"password-setup mail sent to {args.admin_email.strip().lower()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
