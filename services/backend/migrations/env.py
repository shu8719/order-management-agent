"""Alembic の実行環境。オンライン（DB に接続して実行）だけを使う。"""

import os

from alembic import context
from sqlalchemy import create_engine, pool

config = context.config


def _url() -> str:
    url = config.get_main_option("sqlalchemy.url") or os.environ.get(
        "JUHACCHU_MIGRATOR_DATABASE_URL", ""
    )
    if not url:
        raise RuntimeError("set JUHACCHU_MIGRATOR_DATABASE_URL (juhacchu_migrator の接続文字列)")
    return url


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("offline mode is not supported")
run_migrations_online()
