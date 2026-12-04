import os
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """環境変数から読む設定。`JUHACCHU_ENVIRONMENT`（local か prod）は必須で、既定値はない
    （手元用の仕組みを、設定漏れのまま本番で動かさないため）。"""

    model_config = SettingsConfigDict(env_prefix="JUHACCHU_", extra="ignore")

    environment: Literal["local", "prod"]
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
    # AI: vertex（Vertex AI の Gemini）か canned（決まった応答。手元だけ）
    llm: Literal["vertex", "canned"] = "vertex"
    intake_model: str = "gemini-3.1-flash-lite"
    extraction_model: str = "gemini-3.5-flash"
    reply_model: str = "gemini-3.1-flash-lite"
    # 照合係の埋め込み（768 次元。products.embedding は vector(768)）
    embedding_model: str = "gemini-embedding-001"
    # 1回の埋め込みの呼び出しに入れる文の数
    embedding_batch_size: int = 100
    llm_location: str = "global"
    # 埋め込みを呼ぶ場所。空なら llm_location。gemini-embedding-001 は global に無い（404）ので、
    # 2026-12-04 に check_models.py で呼べた asia-northeast1（1回に2文以上も可）を既定にする
    embedding_location: str = "asia-northeast1"
    # Vertex AI を呼ぶ project。空なら project_id（手元の project_id はエミュレータ用なので、
    # 手元で vertex を使うときは必ず指定する）
    llm_project: str = ""
    # Firebase の Web API キー（パスワード設定メールの送信に使う）。環境変数 FIREBASE_WEB_API_KEY
    firebase_web_api_key: str = Field(default="", validation_alias="FIREBASE_WEB_API_KEY")

    @property
    def firebase_emulators(self) -> bool:
        """Auth と Firestore の両方のエミュレータ（`FIREBASE_AUTH_EMULATOR_HOST`・
        `FIRESTORE_EMULATOR_HOST`）が設定されているか。"""
        return auth_emulator_set() and bool(os.environ.get("FIRESTORE_EMULATOR_HOST"))

    def require(self, *names: str) -> None:
        """空の設定があれば、名前をまとめて `MissingSettings` で知らせる（起動時に早く落とす）。"""
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            raise MissingSettings(missing)


def auth_emulator_set() -> bool:
    return bool(os.environ.get("FIREBASE_AUTH_EMULATOR_HOST"))


class MissingSettings(RuntimeError):
    def __init__(self, names: list[str]) -> None:
        super().__init__("missing settings: " + ", ".join(names))
        self.names = names
