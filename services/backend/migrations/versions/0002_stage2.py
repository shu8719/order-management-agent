"""stage 2: 取引先・品番・明細・確認履歴・回答の下書き・CSV 出力のテーブルと、既存テーブルの列

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03

0001 と同じ約束で作る。新しい業務テーブルはすべて tenant_id を持ち、ENABLE と FORCE ROW
LEVEL SECURITY、USING と WITH CHECK の両方を持つ `tenant_isolation` ポリシーを付ける。
他のテーブルへの外部キーは、会社IDを含む複合キー（そのために参照される側に
UNIQUE (tenant_id, id) を足す）。

juhacchu_app / juhacchu_operator には SELECT / INSERT / UPDATE を与える。DELETE は
juhacchu_app の order_lines だけ（読取のやり直しで明細を置き換えるため・判断）。
`products.embedding` は段3で足す。
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

NEW_TABLES = ("customers", "products", "order_lines", "reviews", "reply_drafts", "exports")

CURRENT_TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

CREATE_TABLES = """
ALTER TABLE users ADD CONSTRAINT users_tenant_id_email_key UNIQUE (tenant_id, email);
ALTER TABLE users ADD CONSTRAINT users_tenant_id_id_key UNIQUE (tenant_id, id);

CREATE TABLE customers (
    id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants (id),
    code      text NOT NULL,
    name      text NOT NULL,
    fax       text,
    email     text,
    UNIQUE (tenant_id, code),
    UNIQUE (tenant_id, id)
);

CREATE TABLE products (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id      uuid NOT NULL REFERENCES tenants (id),
    code           text NOT NULL,
    name           text NOT NULL,
    unit           text NOT NULL,
    unit_price     integer,
    kind           text NOT NULL CHECK (kind IN ('stock', 'make_to_order')),
    lead_time_days integer,
    UNIQUE (tenant_id, code),
    UNIQUE (tenant_id, id)
);

CREATE TABLE exports (
    id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id              uuid NOT NULL REFERENCES tenants (id),
    created_by             text NOT NULL,
    created_at             timestamptz NOT NULL DEFAULT now(),
    encoding               text NOT NULL CHECK (encoding IN ('shift_jis', 'utf-8-sig')),
    columns                jsonb NOT NULL,
    order_count            integer NOT NULL,
    reflected_in_import_id uuid,
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, created_by) REFERENCES users (tenant_id, id)
);

ALTER TABLE orders
    ADD COLUMN customer_id       uuid,
    ADD COLUMN order_number      text,
    ADD COLUMN requested_date    date,
    ADD COLUMN header_confidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN attempt_floors    jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN confirmed_by      text,
    ADD COLUMN confirmed_at      timestamptz,
    ADD COLUMN export_id         uuid,
    ADD FOREIGN KEY (tenant_id, customer_id) REFERENCES customers (tenant_id, id),
    ADD FOREIGN KEY (tenant_id, confirmed_by) REFERENCES users (tenant_id, id),
    ADD FOREIGN KEY (tenant_id, export_id) REFERENCES exports (tenant_id, id);

ALTER TABLE stage_runs
    ADD COLUMN input         jsonb,
    ADD COLUMN model         text,
    ADD COLUMN input_tokens  integer,
    ADD COLUMN output_tokens integer,
    ADD COLUMN duration_ms   integer;

CREATE TABLE order_lines (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id        uuid NOT NULL REFERENCES tenants (id),
    order_id         uuid NOT NULL,
    line_no          integer NOT NULL,
    raw_name         text NOT NULL,
    raw_code         text,
    quantity         integer,
    unit             text,
    unit_price       integer,
    product_id       uuid,
    reply_date       date,
    confidence       jsonb NOT NULL DEFAULT '{}'::jsonb,
    match_candidates jsonb NOT NULL DEFAULT '[]'::jsonb,
    UNIQUE (tenant_id, order_id, line_no),
    FOREIGN KEY (tenant_id, order_id) REFERENCES orders (tenant_id, id),
    FOREIGN KEY (tenant_id, product_id) REFERENCES products (tenant_id, id)
);

CREATE TABLE reviews (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL REFERENCES tenants (id),
    order_id   uuid NOT NULL,
    user_id    text NOT NULL,
    action     text NOT NULL CHECK (action IN ('approve', 'reject', 'retry')),
    changes    jsonb NOT NULL DEFAULT '{}'::jsonb,
    comment    text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, order_id) REFERENCES orders (tenant_id, id),
    FOREIGN KEY (tenant_id, user_id) REFERENCES users (tenant_id, id)
);

CREATE TABLE reply_drafts (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL REFERENCES tenants (id),
    order_id   uuid NOT NULL,
    body       text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, order_id),
    FOREIGN KEY (tenant_id, order_id) REFERENCES orders (tenant_id, id)
);

CREATE INDEX outbox_unsent_idx ON outbox (tenant_id, created_at) WHERE sent_at IS NULL;
"""


def upgrade() -> None:
    op.execute(CREATE_TABLES)
    for table in NEW_TABLES:
        cond = f"tenant_id = {CURRENT_TENANT}"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON {table} USING ({cond}) WITH CHECK ({cond})")
    tables = ", ".join(NEW_TABLES)
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {tables} TO juhacchu_app, juhacchu_operator")
    op.execute("GRANT DELETE ON order_lines TO juhacchu_app")


def downgrade() -> None:
    op.execute("DROP INDEX outbox_unsent_idx")
    op.execute("DROP TABLE reply_drafts, reviews, order_lines")
    op.execute(
        "ALTER TABLE stage_runs DROP COLUMN input, DROP COLUMN model, DROP COLUMN input_tokens,"
        " DROP COLUMN output_tokens, DROP COLUMN duration_ms"
    )
    op.execute(
        "ALTER TABLE orders DROP COLUMN customer_id, DROP COLUMN order_number,"
        " DROP COLUMN requested_date, DROP COLUMN header_confidence,"
        " DROP COLUMN attempt_floors, DROP COLUMN confirmed_by, DROP COLUMN confirmed_at,"
        " DROP COLUMN export_id"
    )
    op.execute("DROP TABLE exports, products, customers")
    op.execute("ALTER TABLE users DROP CONSTRAINT users_tenant_id_id_key")
    op.execute("ALTER TABLE users DROP CONSTRAINT users_tenant_id_email_key")
