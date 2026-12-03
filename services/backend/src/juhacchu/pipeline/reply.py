"""回答係（設計書7.1）: 受注確認・納期回答の文面を下書きする。

会社名・取引先名・注文番号・明細（品番・品名・数量・単位・回答納期。在庫が足りない・回答納期が
未定の行はその旨）を `reply_model` に渡し、日本語のビジネス文書（宛名・本文・結び）を作らせる。
結果は `reply_drafts` に入れるか更新する（注文ごとに1行。`body` は「件名: …」の1行目と本文）。
回答納期（`order_lines.reply_date`）は読むだけで、この係は書かない。止まる理由は出さない
（確認は人の最終承認で行う。7.2 規則3）。
"""

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, cast

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Allocation, Customer, Order, OrderLine, Product, ReplyDraft, Tenant
from juhacchu.llm.port import Llm
from juhacchu.pipeline.handlers import StageContext, StageHandler, StageResult, StageUsage
from juhacchu.pipeline.stages import Stage, llm_timeout_seconds

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps


class ReplyOutput(BaseModel):
    subject: str
    body: str


# プロンプトを変えたら版を上げる（stage_runs.input に残し、評価で版ごとに比べる）
PROMPT_VERSION = "reply-2026-12-04"
UNDECIDED_PHRASE = "追ってご連絡します"
PROMPT = """\
あなたは受発注の回答係です。取引先から届いた注文について、
受注確認と納期回答の文面を下書きしてください。
指定の JSON の形で、subject（件名）と body（本文）を答えてください。

書き方:
- 日本語のビジネス文書にする。body は、宛名（取引先名 御中）、本文、結び
  （差出人は自社名）の順に書く。
- 注文を受けたことへのお礼と、下の明細の確認（品番・品名・数量・単位・回答納期）を書く。
- 下の「注文の情報」にない値を作らない。
  金額や合計、納期、数量を、情報にないまま書かない。
- 回答納期が「未定」の明細は、納期を書かず「{undecided}」と書く。
- 「在庫が足りない」と書かれた明細は、在庫が足りないことを一言添える。
  納期は情報にある日付だけを使う。
- 注文番号が「記載なし」のときは、注文番号に触れない。
- 送信手段（ファクスやメールなど）には触れない。

注文の情報:
自社名: {company}
取引先名: {customer}
注文番号: {order_number}
希望納期: {requested_date}
明細:
{lines}
"""


@dataclass(frozen=True)
class _Row:
    line_no: int
    name: str
    code: str | None
    quantity: int | None
    unit: str | None
    reply_date: date | None
    short: bool


def _date(value: date) -> str:
    return f"{value.year}年{value.month}月{value.day}日"


def _line_text(row: _Row) -> str:
    quantity = "数量不明" if row.quantity is None else f"{row.quantity:,}{row.unit or ''}"
    head = f"{row.line_no}. {row.code + ' ' if row.code else ''}{row.name} / {quantity}"
    notes = [
        f"回答納期: {_date(row.reply_date)}"
        if row.reply_date is not None
        else f"回答納期: 未定（{UNDECIDED_PHRASE}と書く）"
    ]
    if row.short:
        notes.append("在庫が足りない")
    return f"{head} / " + " / ".join(notes)


def build_prompt(
    *,
    company: str,
    customer: str,
    order_number: str | None,
    requested_date: date | None,
    rows: list[_Row],
) -> str:
    return PROMPT.format(
        undecided=UNDECIDED_PHRASE,
        company=company,
        customer=customer,
        order_number=order_number or "記載なし",
        requested_date=_date(requested_date) if requested_date else "記載なし",
        lines="\n".join(_line_text(r) for r in rows) or "（明細なし）",
    )


def draft_body(out: ReplyOutput) -> str:
    return f"件名: {out.subject.strip()}\n\n{out.body.strip()}"


def reply_handler(deps: "WorkerDeps", llm: Llm) -> StageHandler:
    def handle(ctx: StageContext) -> StageResult:
        engine = deps.engine
        if engine is None:
            raise RuntimeError("worker has no database engine")
        # 入力を読む短いトランザクション（AI を呼ぶ間は握らない）
        with tenant_session(engine, ctx.tenant_id) as session:
            order = session.get(Order, ctx.order_id)
            if order is None:
                raise LookupError(f"order {ctx.order_id} not found")
            tenant = session.get(Tenant, ctx.tenant_id)
            customer = session.get(Customer, order.customer_id) if order.customer_id else None
            allocated = set(
                session.scalars(
                    select(Allocation.order_line_id).where(
                        Allocation.order_id == ctx.order_id, Allocation.cleared_at.is_(None)
                    )
                )
            )
            rows: list[_Row] = []
            pairs = session.execute(
                select(OrderLine, Product)
                .outerjoin(Product, Product.id == OrderLine.product_id)
                .where(OrderLine.order_id == ctx.order_id)
                .order_by(OrderLine.line_no)
            )
            for line, found in pairs:
                product = cast("Product | None", found)  # 外部結合: 未定は None
                rows.append(
                    _Row(
                        line_no=line.line_no,
                        name=product.name if product else line.raw_name,
                        code=product.code if product else line.raw_code,
                        quantity=line.quantity,
                        unit=line.unit,
                        reply_date=line.reply_date,
                        short=product is not None
                        and product.kind == "stock"
                        and line.id not in allocated,
                    )
                )
            prompt = build_prompt(
                company=tenant.name if tenant else "",
                customer=customer.name if customer else "",
                order_number=order.order_number,
                requested_date=order.requested_date,
                rows=rows,
            )
            tenant_id, order_id = ctx.tenant_id, ctx.order_id
        model = deps.settings.reply_model
        result = llm.generate(
            model=model,
            prompt=prompt,
            images=[],
            schema=ReplyOutput,
            timeout_seconds=llm_timeout_seconds(Stage.reply),
        )
        body = draft_body(result.value)

        def persist(session: Session, order: Order) -> None:
            stmt = insert(ReplyDraft).values(
                tenant_id=tenant_id, order_id=order_id, body=body, updated_at=deps.clock.now()
            )
            session.execute(
                stmt.on_conflict_do_update(
                    index_elements=[ReplyDraft.tenant_id, ReplyDraft.order_id],
                    set_={"body": stmt.excluded.body, "updated_at": stmt.excluded.updated_at},
                )
            )

        return StageResult(
            output={"subject": result.value.subject, "body": result.value.body},
            review_reasons=[],
            progress_text=None,
            persist=persist,
            usage=StageUsage(result.model, result.input_tokens, result.output_tokens),
            input={"prompt_version": PROMPT_VERSION, "model": model, "line_count": len(rows)},
        )

    return handle
