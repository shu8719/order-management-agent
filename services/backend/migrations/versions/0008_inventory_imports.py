"""stage 5: 在庫表（CSV・Excel）の取り込み

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-06

`inventory_imports` は、取り込んだ在庫表と、現在庫との差分の下書き。0002・0005 と同じ約束
（tenant_id・ENABLE と FORCE ROW LEVEL SECURITY・USING と WITH CHECK の `tenant_isolation`）。
juhacchu_app / juhacchu_operator には SELECT / INSERT / UPDATE だけを与える（DELETE は無い。
捨てるときは status = 'discarded'）。

`exports.reflected_in_import_id`（段3から持ち越し。0002 で列だけ作った）に、
`inventory_imports (tenant_id, id)` への複合外部キーを足す。
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

CURRENT_TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

CREATE_TABLE = """
CREATE TABLE inventory_imports (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id            uuid NOT NULL REFERENCES tenants (id),
    file_name            text NOT NULL,
    content_type         text NOT NULL,
    storage_path         text NOT NULL,
    status               text NOT NULL DEFAULT 'draft'
                         CHECK (status IN ('draft', 'applied', 'discarded')),
    version              integer NOT NULL DEFAULT 1,
    as_of                timestamptz,
    rows                 jsonb NOT NULL DEFAULT '[]',
    unreadable_rows      jsonb NOT NULL DEFAULT '[]',
    unknown_codes        jsonb NOT NULL DEFAULT '[]',
    reflected_export_ids jsonb NOT NULL DEFAULT '[]',
    created_by           text NOT NULL,
    created_at           timestamptz NOT NULL DEFAULT now(),
    applied_by           text,
    applied_at           timestamptz,
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, created_by) REFERENCES users (tenant_id, id),
    FOREIGN KEY (tenant_id, applied_by) REFERENCES users (tenant_id, id)
);

ALTER TABLE exports
    ADD CONSTRAINT exports_reflected_in_import_fk
    FOREIGN KEY (tenant_id, reflected_in_import_id) REFERENCES inventory_imports (tenant_id, id);
"""


def upgrade() -> None:
    op.execute(CREATE_TABLE)
    cond = f"tenant_id = {CURRENT_TENANT}"
    op.execute("ALTER TABLE inventory_imports ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE inventory_imports FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON inventory_imports USING ({cond}) WITH CHECK ({cond})"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON inventory_imports TO juhacchu_app, juhacchu_operator"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE exports DROP CONSTRAINT exports_reflected_in_import_fk")
    op.execute("DROP TABLE inventory_imports")
