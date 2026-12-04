"""明細ごとの在庫係の結果

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04

`order_lines.allocation_outcome` に、在庫係がその明細をどうしたかを入れる。画面は、これで
「在庫が足りない」と回答納期の欄を出し分ける（引当の有無から推し量らない）。

- allocated: 在庫品を引き当てた / short: 在庫が足りず引き当てなかった
- no_inventory_info: 在庫を管理しない会社、または在庫の行が無い在庫品
- make_to_order: 受注生産品で、希望納期に間に合う / too_late: 間に合わない
- no_lead_time: 受注生産品で、製作日数が無い / no_product: 品番が決まっていない

NULL は、在庫係がまだ動いていない明細と、仮引当を戻した明細（差し戻し・直した明細の再計算）。
権限は 0002 の order_lines への付与（テーブル単位）のまま。
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

OUTCOMES = (
    "allocated",
    "short",
    "no_inventory_info",
    "make_to_order",
    "too_late",
    "no_lead_time",
    "no_product",
)


def upgrade() -> None:
    values = ", ".join(f"'{v}'" for v in OUTCOMES)
    op.execute(
        "ALTER TABLE order_lines ADD COLUMN allocation_outcome text"
        f" CONSTRAINT order_lines_allocation_outcome_check CHECK (allocation_outcome IN ({values}))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE order_lines DROP COLUMN allocation_outcome")
