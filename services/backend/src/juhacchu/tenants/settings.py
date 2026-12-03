"""会社ごとの設定（`tenants.settings`、JSONB）の読み書き。"""

from uuid import UUID

from sqlalchemy.orm import Session

from juhacchu.contract.api_schemas import TenantSettings
from juhacchu.db.models import Tenant

# 設計書9章のCSVの列（初期値）。設定で選べる列もこの14列だけ。
DEFAULT_CSV_COLUMNS: list[str] = [
    "受注番号",
    "取引先コード",
    "取引先名",
    "注文番号",
    "受注日",
    "希望納期",
    "回答納期",
    "行番号",
    "品番",
    "品名",
    "数量",
    "単位",
    "単価",
    "金額",
]


class InvalidSettings(Exception):
    """設定の値が不正（CSV の列が空・不明・重複）。"""


def load_settings(session: Session, tenant_id: UUID) -> TenantSettings:
    """会社の設定を返す。保存されていない項目は既定値になる。"""
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise LookupError(f"tenant not found: {tenant_id}")
    return TenantSettings.model_validate({"csv_columns": DEFAULT_CSV_COLUMNS, **tenant.settings})


def save_settings(session: Session, tenant_id: UUID, settings: TenantSettings) -> TenantSettings:
    """設定を保存して返す。`session` は `tenant_session`（呼び出し側が commit する）。"""
    columns = settings.csv_columns
    if (
        not columns
        or len(set(columns)) != len(columns)
        or not set(columns) <= set(DEFAULT_CSV_COLUMNS)
    ):
        raise InvalidSettings("csv_columns")
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise LookupError(f"tenant not found: {tenant_id}")
    tenant.settings = settings.model_dump(mode="json")
    session.flush()
    return settings
