# pyright: reportMissingTypeStubs=false
"""smoke.sh の最後に、注文の段階の記録（stage_runs）の要点を出す（juhacchu_operator で読むだけ）。

- 段階ごとのモデル・トークン数・時間（照合は埋め込みのモデルとトークン数）
- 照合係が品番を決めた方法ごとの行数（最後に書き込んだ照合の記録の `method`。code・name・vector・
  locked・undecided）
- 仮引当の数（いま有効なもの・戻したもの）と、明細ごとの在庫係の結果
- 回答の下書きがあるか、あれば1行目（件名）だけ

環境変数: OPERATOR_DATABASE_URL, TENANT_ID, ORDER_ID
"""

import os
from collections import Counter
from uuid import UUID

from sqlalchemy import select

from juhacchu.db.engine import make_engine, tenant_session
from juhacchu.db.models import Allocation, OrderLine, ReplyDraft, StageRun


def main() -> int:
    engine = make_engine(os.environ["OPERATOR_DATABASE_URL"])
    order_id = UUID(os.environ["ORDER_ID"])
    with tenant_session(engine, UUID(os.environ["TENANT_ID"])) as session:
        runs = session.scalars(
            select(StageRun)
            .where(StageRun.order_id == order_id)
            .order_by(StageRun.started_at, StageRun.attempt)
        ).all()
        print("stage | attempt | outcome | model | input_tokens | output_tokens | duration_ms")
        for r in runs:
            print(
                f"{r.stage} | {r.attempt} | {r.outcome} | {r.model or '-'} | "
                f"{r.input_tokens if r.input_tokens is not None else '-'} | "
                f"{r.output_tokens if r.output_tokens is not None else '-'} | {r.duration_ms}"
            )

        matching = [r for r in runs if r.stage == "matching" and r.outcome == "committed"]
        if matching:
            output = matching[-1].output or {}
            lines = output.get("lines", [])
            methods = Counter(str(ln.get("method")) for ln in lines)
            print(
                f"matching (last committed, attempt {matching[-1].attempt}): "
                f"{dict(sorted(methods.items()))} of {len(lines)} lines, "
                f"embed_calls={output.get('embed_calls')}"
            )
        else:
            print("matching: no committed run")

        allocations = session.scalars(
            select(Allocation).where(Allocation.order_id == order_id)
        ).all()
        active = [a for a in allocations if a.cleared_at is None]
        print(
            f"allocations: active={len(active)} (quantity {sum(a.quantity for a in active)}), "
            f"cleared={len(allocations) - len(active)}"
        )
        order_lines = session.scalars(
            select(OrderLine).where(OrderLine.order_id == order_id).order_by(OrderLine.line_no)
        ).all()
        print(
            "allocation outcomes: "
            + ", ".join(
                f"{ln.line_no}:{ln.allocation_outcome or '-'}"
                f"{' (reply_date locked)' if ln.reply_date_locked else ''}"
                for ln in order_lines
            )
        )

        draft = session.scalar(select(ReplyDraft).where(ReplyDraft.order_id == order_id))
        if draft is None:
            print("reply draft: none")
        else:
            first = draft.body.splitlines()[0] if draft.body else ""
            print(f"reply draft: yes ({len(draft.body)} chars), first line: {first}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
