import os

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """環境変数から読む設定。テストでは既定値のまま使う。"""

    model_config = SettingsConfigDict(env_prefix="JUHACCHU_", extra="ignore")

    environment: str = "local"
    database_url: str = ""
    project_id: str = ""
    # Cloud Tasks のキューのリージョン（例: asia-northeast1）
    region: str = ""
    bucket: str = ""
    task_queue: str = ""
    worker_url: str = ""
    # タスクに付ける OIDC トークンのサービスアカウント（worker の run.invoker を持つ）
    tasks_invoker_email: str = ""
    max_task_attempts: int = 5
    # 手元で動かすときの、blob などの置き場（`environment == "local"` のとき）
    local_dir: str = ".local"
    # Firebase の Web API キー（パスワード設定メールの送信に使う）。環境変数 FIREBASE_WEB_API_KEY
    firebase_web_api_key: str = Field(default="", validation_alias="FIREBASE_WEB_API_KEY")

    @property
    def firebase_emulators(self) -> bool:
        """Auth エミュレータにつなぐか（`FIREBASE_AUTH_EMULATOR_HOST` があれば true）。"""
        return bool(os.environ.get("FIREBASE_AUTH_EMULATOR_HOST"))

    def require(self, *names: str) -> None:
        """空の設定があれば、名前をまとめて `MissingSettings` で知らせる（起動時に早く落とす）。"""
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            raise MissingSettings(missing)


class MissingSettings(RuntimeError):
    def __init__(self, names: list[str]) -> None:
        super().__init__("missing settings: " + ", ".join(names))
        self.names = names
