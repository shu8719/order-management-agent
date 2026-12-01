"""DB への接続と、会社ごとのトランザクション。

業務テーブルは RLS で `app.tenant_id` の会社の行しか見えない。api と worker は
必ず `tenant_session` を通して DB に触る。会社をまたぐ見回りは `list_tenant_ids` で
会社を列挙し、会社ごとに `tenant_session` を開く（RLS を迂回しない）。
"""

from collections.abc import Generator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session


def make_engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


@contextmanager
def tenant_session(engine: Engine, tenant_id: UUID) -> Generator[Session]:
    """会社を固定した1つのトランザクション。正常終了で commit、例外で rollback する。

    `set_config(..., true)` は `SET LOCAL app.tenant_id` と同じ（トランザクションの終わりで
    元に戻る）。値をバインド変数で渡せるのでこちらを使う。commit 後も取り出したオブジェクトを
    読めるように `expire_on_commit=False` にする（期限切れの読み直しは会社の設定なしで
    行われ、RLS で行が見えないため）。
    """
    with Session(engine, expire_on_commit=False) as session, session.begin():
        session.execute(
            text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        yield session


def list_tenant_ids(engine: Engine) -> list[UUID]:
    """全社の ID だけを返す（DB の SECURITY DEFINER 関数 `list_tenant_ids()` を呼ぶ）。"""
    with engine.connect() as conn:
        return list(conn.execute(text("SELECT * FROM list_tenant_ids()")).scalars())
