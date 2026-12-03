# pyright: reportMissingTypeStubs=false
"""smoke.sh の最後に、注文の段階の記録（stage_runs）の要点を出す（juhacchu_operator で読むだけ）。

環境変数: OPERATOR_DATABASE_URL, TENANT_ID, ORDER_ID
"""

import os
from uuid import UUID

from sqlalchemy import select

from juhacchu.db.engine import make_engine, tenant_session
from juhacchu.db.models import StageRun


def main() -> int:
    engine = make_engine(os.environ["OPERATOR_DATABASE_URL"])
    with tenant_session(engine, UUID(os.environ["TENANT_ID"])) as session:
        runs = session.scalars(
            select(StageRun)
            .where(StageRun.order_id == UUID(os.environ["ORDER_ID"]))
            .order_by(StageRun.started_at, StageRun.attempt)
        ).all()
        print("stage | attempt | outcome | model | input_tokens | output_tokens | duration_ms")
        for r in runs:
            print(
                f"{r.stage} | {r.attempt} | {r.outcome} | {r.model or '-'} | "
                f"{r.input_tokens if r.input_tokens is not None else '-'} | "
                f"{r.output_tokens if r.output_tokens is not None else '-'} | {r.duration_ms}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
