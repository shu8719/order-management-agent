# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
"""IdentityAdmin の Firebase 実装（firebase-admin）。テストでは使わない（fake を使う）。"""

from uuid import UUID

import firebase_admin  # pyright: ignore[reportMissingTypeStubs]
from firebase_admin import auth  # pyright: ignore[reportMissingTypeStubs]

from juhacchu.auth.principal import Role


class FirebaseIdentityAdmin:
    def __init__(self) -> None:
        if not firebase_admin._apps:  # pyright: ignore[reportPrivateUsage]
            firebase_admin.initialize_app()

    def create_or_get_user(self, email: str, display_name: str) -> str:
        try:
            return str(auth.get_user_by_email(email).uid)
        except auth.UserNotFoundError:
            return str(auth.create_user(email=email, display_name=display_name).uid)

    def set_claims(self, uid: str, tenant_id: UUID, role: Role) -> None:
        auth.set_custom_user_claims(uid, {"tenantId": str(tenant_id), "role": role})

    def send_password_setup(self, email: str) -> None:
        # Firebase の「パスワード再設定」メールのテンプレートで送る。
        # generate_password_reset_link はリンクを返すだけなので、メールの送信は
        # Firebase の REST API（sendOobCode）に任せる運用が必要（コンソールのテンプレート設定）。
        auth.generate_password_reset_link(email)

    def disable_and_revoke(self, uid: str) -> None:
        auth.update_user(uid, disabled=True)
        auth.revoke_refresh_tokens(uid)
