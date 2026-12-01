from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """環境変数から読む設定。テストでは既定値のまま使う。"""

    model_config = SettingsConfigDict(env_prefix="JUHACCHU_", extra="ignore")

    environment: str = "local"
    database_url: str = ""
    project_id: str = ""
    bucket: str = ""
    task_queue: str = ""
    worker_url: str = ""
    max_task_attempts: int = 5
    # Firebase の Web API キー（パスワード設定メールの送信に使う）。環境変数 FIREBASE_WEB_API_KEY
    firebase_web_api_key: str = Field(default="", validation_alias="FIREBASE_WEB_API_KEY")
