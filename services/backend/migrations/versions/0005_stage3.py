"""stage 3: 在庫・仮引当・入荷予定のテーブル、品番の埋め込み、明細の「人が決めた品番」

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-04

0002 と同じ約束で作る。新しい業務テーブルはすべて tenant_id を持ち、ENABLE と FORCE ROW
LEVEL SECURITY、USING と WITH CHECK の両方を持つ `tenant_isolation` ポリシーを付ける。
他のテーブルへの外部キーは会社IDを含む複合キー（参照先の UNIQUE (tenant_id, id) は
0001・0002 にある。order_lines だけここで足す）。

juhacchu_app / juhacchu_operator には SELECT / INSERT / UPDATE だけを与える。DELETE は無い
（仮引当は cleared_at で戻す）。例外は juhacchu_operator の inbound_schedules だけで、運営者の
CLI `load-masters --inbound` が会社の入荷予定を入れ直すために DELETE を持つ（判断）。

`vector` 拡張はこのマイグレーションでは作らない（juhacchu_migrator には作る権限が無い）。
特権ユーザーが先に作る（infra/deploy/bootstrap_db.py・scripts/dev.py・tests/conftest.py）。
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

NEW_TABLES = ("inventory", "allocations", "inbound_schedules")

CURRENT_TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

CHECK_EXTENSION = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        RAISE EXCEPTION 'the vector extension is not installed: a privileged user must run'
            ' CREATE EXTENSION vector in this database before the migration'
            ' (infra/deploy/bootstrap_db.py or scripts/dev.py setup)';
    END IF;
END
$$;
"""

CREATE_TABLES = """
ALTER TABLE products
    ADD COLUMN embedding     vector(768),
    ADD COLUMN embedded_text text;

ALTER TABLE order_lines
    ADD COLUMN product_locked boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT order_lines_tenant_id_id_key UNIQUE (tenant_id, id);

CREATE TABLE inventory (
    tenant_id  uuid NOT NULL REFERENCES tenants (id),
    product_id uuid NOT NULL,
    on_hand    integer NOT NULL CHECK (on_hand >= 0),
    as_of      timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, product_id),
    FOREIGN KEY (tenant_id, product_id) REFERENCES products (tenant_id, id)
);

CREATE TABLE allocations (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id     uuid NOT NULL REFERENCES tenants (id),
    order_id      uuid NOT NULL,
    order_line_id uuid NOT NULL,
    product_id    uuid NOT NULL,
    quantity      integer NOT NULL CHECK (quantity > 0),
    created_at    timestamptz NOT NULL DEFAULT now(),
    cleared_at    timestamptz,
    FOREIGN KEY (tenant_id, order_id) REFERENCES orders (tenant_id, id),
    FOREIGN KEY (tenant_id, order_line_id) REFERENCES order_lines (tenant_id, id),
    FOREIGN KEY (tenant_id, product_id) REFERENCES products (tenant_id, id)
);

CREATE INDEX allocations_active_idx ON allocations (tenant_id, product_id)
    WHERE cleared_at IS NULL;

CREATE TABLE inbound_schedules (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL REFERENCES tenants (id),
    product_id uuid NOT NULL,
    date       date NOT NULL,
    quantity   integer NOT NULL CHECK (quantity > 0),
    FOREIGN KEY (tenant_id, product_id) REFERENCES products (tenant_id, id)
);

CREATE INDEX inbound_schedules_product_date_idx ON inbound_schedules (tenant_id, product_id, date);
"""


def upgrade() -> None:
    op.execute(CHECK_EXTENSION)
    op.execute(CREATE_TABLES)
    for table in NEW_TABLES:
        cond = f"tenant_id = {CURRENT_TENANT}"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON {table} USING ({cond}) WITH CHECK ({cond})")
    tables = ", ".join(NEW_TABLES)
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {tables} TO juhacchu_app, juhacchu_operator")
    op.execute("GRANT DELETE ON inbound_schedules TO juhacchu_operator")


def downgrade() -> None:
    op.execute("DROP TABLE inbound_schedules, allocations, inventory")
    op.execute("ALTER TABLE order_lines DROP CONSTRAINT order_lines_tenant_id_id_key")
    op.execute("ALTER TABLE order_lines DROP COLUMN product_locked")
    op.execute("ALTER TABLE products DROP COLUMN embedded_text, DROP COLUMN embedding")
