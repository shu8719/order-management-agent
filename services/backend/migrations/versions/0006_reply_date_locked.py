"""明細の「人が入れた回答納期」の印

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04

人が承認で回答納期を入れた明細は `reply_date_locked = true`（消したら false）。在庫係は印の
付いた回答納期を上書きしない。権限は 0002 の order_lines への付与（テーブル単位）のまま。
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE order_lines ADD COLUMN reply_date_locked boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE order_lines DROP COLUMN reply_date_locked")
