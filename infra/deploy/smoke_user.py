# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportMissingTypeStubs=false
"""smoke.sh 用の admin を、本物の会社の admin と同じ会社に用意する（何度実行してもよい）。

本物の admin（メールでパスワードを設定する人）のメールボックスは読まない。代わりに、アプリの
招待の処理（`users.service.invite_user`）で専用の admin を作り、パスワードは Secret Manager の
値（環境変数 SMOKE_PASSWORD）にする。招待メールは送らない（宛先は example.com）。

環境変数: OPERATOR_DATABASE_URL, GOOGLE_CLOUD_PROJECT, OWNER_EMAIL（本物の admin。会社IDを
そのクレームから取る）, SMOKE_EMAIL, SMOKE_PASSWORD
"""

import os
from uuid import UUID

import firebase_admin
from firebase_admin import auth

from juhacchu.adapters import build_summary_store
from juhacchu.adapters.firebase_identity import FirebaseIdentityAdmin
from juhacchu.auth.principal import Role
from juhacchu.db.engine import make_engine, tenant_session
from juhacchu.settings import Settings
from juhacchu.users.service import invite_user


class PasswordIdentity:
    """招待メールの代わりに、決まったパスワードを付ける IdentityAdmin。"""

    def __init__(self, password: str) -> None:
        self._password = password
        self._inner = FirebaseIdentityAdmin(web_api_key="")

    def create_or_get_user(self, email: str, display_name: str) -> str:
        try:
            return str(auth.get_user_by_email(email).uid)
        except auth.UserNotFoundError:
            user = auth.create_user(
                email=email, password=self._password, display_name=display_name
            )
            return str(user.uid)

    def set_claims(self, uid: str, tenant_id: UUID, role: Role) -> None:
        self._inner.set_claims(uid, tenant_id, role)

    def send_password_setup(self, email: str) -> None:
        return None

    def disable_and_revoke(self, uid: str) -> None:
        self._inner.disable_and_revoke(uid)


def main() -> int:
    project = os.environ["GOOGLE_CLOUD_PROJECT"]
    firebase_admin.initialize_app(options={"projectId": project})
    owner = auth.get_user_by_email(os.environ["OWNER_EMAIL"])
    tenant_id = UUID((owner.custom_claims or {})["tenantId"])
    email, password = os.environ["SMOKE_EMAIL"], os.environ["SMOKE_PASSWORD"]

    engine = make_engine(os.environ["OPERATOR_DATABASE_URL"])
    with tenant_session(engine, tenant_id) as session:
        out = invite_user(
            session,
            PasswordIdentity(password),
            build_summary_store(Settings(environment="prod", project_id=project)),
            tenant_id=tenant_id,
            email=email,
            role="admin",
            display_name="smoke admin",
        )
    # 2回目以降も、パスワードを Secret Manager の値にそろえる
    auth.update_user(out.uid, password=password)
    print(f"smoke admin ready: uid={out.uid} tenant_id={tenant_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
