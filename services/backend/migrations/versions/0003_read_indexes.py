"""注文の一覧・詳細の読み取りに使う索引

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-03
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

INDEXES = (
    "CREATE INDEX documents_tenant_received_idx ON documents (tenant_id, received_at DESC)",
    "CREATE INDEX orders_tenant_customer_idx ON orders (tenant_id, customer_id)",
    "CREATE INDEX orders_tenant_export_idx ON orders (tenant_id, export_id)",
    "CREATE INDEX reviews_tenant_order_idx ON reviews (tenant_id, order_id)",
)


def upgrade() -> None:
    for stmt in INDEXES:
        op.execute(stmt)


def downgrade() -> None:
    for name in (
        "reviews_tenant_order_idx",
        "orders_tenant_export_idx",
        "orders_tenant_customer_idx",
        "documents_tenant_received_idx",
    ):
        op.execute(f"DROP INDEX {name}")
