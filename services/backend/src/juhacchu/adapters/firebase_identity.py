# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
"""IdentityAdmin の Firebase 実装（firebase-admin）。テストでは使わない（fake を使う）。"""

import logging
from uuid import UUID

import firebase_admin  # pyright: ignore[reportMissingTypeStubs]
import httpx
from firebase_admin import auth  # pyright: ignore[reportMissingTypeStubs]

from juhacchu.auth.principal import Role
from juhacchu.settings import auth_emulator_set

logger = logging.getLogger(__name__)

SEND_OOB_CODE_URL = "https://identitytoolkit.googleapis.com/v1/accounts:sendOobCode"


class FirebaseIdentityAdmin:
    def __init__(self, web_api_key: str, http: httpx.Client | None = None) -> None:
        self._web_api_key = web_api_key
        self._http = http or httpx.Client(timeout=10.0)

    @staticmethod
    def _ensure_app() -> None:
        if not firebase_admin._apps:  # pyright: ignore[reportPrivateUsage]
            firebase_admin.initialize_app()

    def create_or_get_user(self, email: str, display_name: str) -> str:
        self._ensure_app()
        try:
            return str(auth.get_user_by_email(email).uid)
        except auth.UserNotFoundError:
            return str(auth.create_user(email=email, display_name=display_name).uid)

    def set_claims(self, uid: str, tenant_id: UUID, role: Role) -> None:
        self._ensure_app()
        auth.set_custom_user_claims(uid, {"tenantId": str(tenant_id), "role": role})

    def send_password_setup(self, email: str) -> None:
        """Firebase の「パスワード再設定」メールのテンプレートで実際に送る（REST）。"""
        if auth_emulator_set():
            self._ensure_app()
            uid = auth.get_user_by_email(email).uid
            logger.info("(emulator) password-setup mail skipped for %s", uid)
            return
        if not self._web_api_key:
            raise RuntimeError("FIREBASE_WEB_API_KEY is not set")
        resp = self._http.post(
            SEND_OOB_CODE_URL,
            headers={"X-Goog-Api-Key": self._web_api_key},
            json={"requestType": "PASSWORD_RESET", "email": email},
        )
        resp.raise_for_status()

    def set_password(self, uid: str, password: str) -> None:
        """手元の開発用（種まき）。Auth エミュレータにしか使えない。"""
        if not auth_emulator_set():
            raise RuntimeError("set_password is only allowed against the Auth emulator")
        self._ensure_app()
        auth.update_user(uid, password=password)

    def disable_and_revoke(self, uid: str) -> None:
        self._ensure_app()
        auth.update_user(uid, disabled=True)
        auth.revoke_refresh_tokens(uid)
