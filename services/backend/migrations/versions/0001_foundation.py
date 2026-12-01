"""foundation: 段0〜1で使う6つのテーブル、強制した RLS、権限、list_tenant_ids()

Revision ID: 0001
Revises:
Create Date: 2026-12-01

`juhacchu_migrator` で実行する（作ったテーブルと関数の持ち主になる）。DB ユーザー
（juhacchu_migrator / juhacchu_app / juhacchu_operator）はここでは作らない。
`infra/deploy/setup.sh` とテストの fixture が先に作っておく。

会社の分離（設計書8.1）:
- すべてのテーブルに ENABLE と FORCE ROW LEVEL SECURITY を付け、持ち主にもポリシーを効かせる。
- ポリシーは USING と WITH CHECK の両方で `tenant_id = app.tenant_id`。会社が設定されて
  いないときは NULL と比べることになり、1行も見えず、1行も書けない。
  `NULLIF(..., '')` は、同じ接続で一度 SET LOCAL した後のトランザクションで
  current_setting が NULL ではなく '' を返すため（'' を uuid にするとエラーになる）。
- 外部キーの確かめは RLS を通らないので、他社の行を指せないよう、会社IDを含む複合の
  外部キーにする。
- juhacchu_app には SELECT / INSERT / UPDATE だけを与える（DELETE は与えない・判断）。
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = ("tenants", "users", "documents", "orders", "stage_runs", "outbox")

CURRENT_TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

CREATE_TABLES = """
CREATE TABLE tenants (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name            text NOT NULL,
    settings        jsonb NOT NULL DEFAULT '{}'::jsonb,
    next_receipt_no integer NOT NULL DEFAULT 1
);

CREATE TABLE users (
    id           text PRIMARY KEY,
    tenant_id    uuid NOT NULL REFERENCES tenants (id),
    email        text NOT NULL,
    role         text NOT NULL CHECK (role IN ('admin', 'approver', 'viewer')),
    display_name text NOT NULL,
    active       boolean NOT NULL DEFAULT true
);

CREATE TABLE documents (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id    uuid NOT NULL REFERENCES tenants (id),
    source       text NOT NULL CHECK (source IN ('upload', 'email')),
    storage_path text NOT NULL,
    content_type text NOT NULL,
    page_count   integer NOT NULL,
    sha256       text NOT NULL,
    received_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, sha256),
    UNIQUE (tenant_id, id)
);

CREATE TABLE orders (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id      uuid NOT NULL REFERENCES tenants (id),
    receipt_no     integer NOT NULL,
    document_id    uuid NOT NULL,
    stage          text NOT NULL,
    status         text NOT NULL,
    version        integer NOT NULL DEFAULT 1,
    lease_until    timestamptz,
    review_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    ever_flagged   boolean NOT NULL DEFAULT false,
    human_edited   boolean NOT NULL DEFAULT false,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, receipt_no),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id)
);

CREATE TABLE stage_runs (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id   uuid NOT NULL REFERENCES tenants (id),
    order_id    uuid NOT NULL,
    stage       text NOT NULL,
    attempt     integer NOT NULL,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    outcome     text CHECK (outcome IN ('committed', 'discarded', 'failed')),
    output      jsonb,
    error       text,
    UNIQUE (tenant_id, order_id, stage, attempt),
    FOREIGN KEY (tenant_id, order_id) REFERENCES orders (tenant_id, id)
);

CREATE TABLE outbox (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL REFERENCES tenants (id),
    kind       text NOT NULL CHECK (kind IN ('task', 'summary', 'activity')),
    order_id   uuid NOT NULL,
    stage      text,
    attempt    integer,
    task_name  text,
    payload    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    sent_at    timestamptz,
    last_error text,
    FOREIGN KEY (tenant_id, order_id) REFERENCES orders (tenant_id, id)
);
"""

# テナントをまたぐ見回り用。会社の ID だけを返す。持ち主（juhacchu_migrator）の権限で動くが、
# 持ち主にも RLS が効く（FORCE）。そこで「juhacchu_migrator として、ただし別のユーザーの
# 接続から」（= SECURITY DEFINER の関数の中から。session_user が呼び出し元のまま）のときだけ
# tenants を読める、SELECT だけのポリシーを足す。juhacchu_migrator が直接つないだときは
# session_user = current_user なので、これまでどおり1行も見えない。
# search_path は固定し、表は schema 付きで書く。EXECUTE は juhacchu_app にだけ与える。
CREATE_LIST_TENANT_IDS = """
CREATE POLICY list_tenant_ids ON tenants
    FOR SELECT TO juhacchu_migrator
    USING (session_user <> current_user);

CREATE FUNCTION list_tenant_ids() RETURNS SETOF uuid
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
AS $$ SELECT id FROM public.tenants ORDER BY id $$;

REVOKE ALL ON FUNCTION list_tenant_ids() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION list_tenant_ids() TO juhacchu_app;
"""


def _tenant_column(table: str) -> str:
    return "id" if table == "tenants" else "tenant_id"


def upgrade() -> None:
    op.execute(CREATE_TABLES)
    for table in TABLES:
        cond = f"{_tenant_column(table)} = {CURRENT_TENANT}"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON {table} USING ({cond}) WITH CHECK ({cond})")
    op.execute("GRANT USAGE ON SCHEMA public TO juhacchu_app, juhacchu_operator")
    tables = ", ".join(TABLES)
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {tables} TO juhacchu_app, juhacchu_operator")
    op.execute(CREATE_LIST_TENANT_IDS)


def downgrade() -> None:
    op.execute("DROP FUNCTION list_tenant_ids()")
    op.execute("DROP TABLE outbox, stage_runs, orders, documents, users, tenants")
