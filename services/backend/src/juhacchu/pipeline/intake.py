"""受付係（設計書7.1）: 書類の種類（注文・見積依頼・変更・取消・その他）を判定し、取引先を特定する。

1ページ目の画像と、その会社の取引先の一覧（code と name）を `intake_model` に渡す。注文以外・
取引先が分からない・1つの書類に複数の注文、のときは確認待ちで止める（7.3）。
"""

import io
import posixpath
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from PIL import Image
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Customer, Document, Order
from juhacchu.llm.port import Llm
from juhacchu.pipeline.handlers import StageContext, StageHandler, StageResult, StageUsage
from juhacchu.pipeline.stages import Stage, llm_timeout_seconds

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps

DocType = Literal["order", "quote_request", "change", "cancel", "other"]


class IntakeOutput(BaseModel):
    doc_type: DocType
    customer_code: str | None
    multiple_orders: bool


# プロンプトを変えたら版を上げる（stage_runs.input に残し、評価で版ごとに比べる）
PROMPT_VERSION = "intake-2026-12-03"
PROMPT = """\
あなたは受発注の受付係です。添付の画像は、取引先から届いた書類の1ページ目です。
次の3つを判定し、指定の JSON の形で答えてください。

1. doc_type: 書類の種類
   - "order": 注文書（品物を注文する書類）
   - "quote_request": 見積依頼
   - "change": すでに出した注文の変更の連絡
   - "cancel": すでに出した注文の取消の連絡
   - "other": 上のどれでもない
2. customer_code: 書類を送ってきた会社（注文する側）が、下の取引先一覧のどれかなら、その code。
   一覧に無い・判断できないときは null。宛先（注文を受ける側）の会社と取り違えないこと。
3. multiple_orders: 1つの書類に、別々の注文（注文番号や納品先が違うもの）が2つ以上あれば true。

取引先一覧（code: name）:
{customers}
"""
MAX_IMAGE_SIDE = 2000

_DOC_TYPE_LABEL: dict[DocType, str] = {
    "order": "注文書",
    "quote_request": "見積依頼",
    "change": "変更の連絡",
    "cancel": "取消の連絡",
    "other": "注文書以外",
}
UNKNOWN_CUSTOMER = "取引先を特定できませんでした。取引先を選んでください。"
MULTIPLE_ORDERS = (
    "1つの書類に複数の注文が入っているようです。分けずに進めてよいか確かめてください。"
)


def not_an_order(doc_type: DocType) -> str:
    return (
        f"この書類は{_DOC_TYPE_LABEL[doc_type]}のようです。注文として進めてよいか確かめてください。"
    )


def fit_long_side(png: bytes, max_side: int) -> bytes:
    """長い辺が `max_side` を超える画像を、縦横比を保って縮めた PNG にする。

    超えなければそのまま返す。
    """
    with Image.open(io.BytesIO(png)) as im:
        if max(im.size) <= max_side:
            return png
        im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()


def first_page_path(storage_path: str) -> str:
    """原本と同じ場所の `pages/1.png`（documents/ingest.py が書く）。"""
    return f"{posixpath.dirname(storage_path)}/pages/1.png"


def _prompt(customers: list[tuple[UUID, str, str]]) -> str:
    listed = "\n".join(f"- {code}: {name}" for _, code, name in customers) or "（登録なし）"
    return PROMPT.format(customers=listed)


def intake_handler(deps: "WorkerDeps", llm: Llm) -> StageHandler:
    def handle(ctx: StageContext) -> StageResult:
        engine = deps.engine
        if engine is None:
            raise RuntimeError("worker has no database engine")
        # 入力を読む短いトランザクション（AI を呼ぶ間は握らない）
        with tenant_session(engine, ctx.tenant_id) as session:
            order = session.get(Order, ctx.order_id)
            if order is None:
                raise LookupError(f"order {ctx.order_id} not found")
            document = session.get(Document, order.document_id)
            if document is None:
                raise LookupError(f"document {order.document_id} not found")
            customers = [
                (row.id, row.code, row.name)
                for row in session.execute(
                    select(Customer.id, Customer.code, Customer.name).order_by(Customer.code)
                )
            ]
        page = first_page_path(document.storage_path)
        image = fit_long_side(deps.blobs.get(page), MAX_IMAGE_SIDE)
        model = deps.settings.intake_model
        result = llm.generate(
            model=model,
            prompt=_prompt(customers),
            images=[image],
            schema=IntakeOutput,
            timeout_seconds=llm_timeout_seconds(Stage.intake),
        )
        out = result.value

        by_code = {code: customer_id for customer_id, code, _ in customers}
        raw_code = out.customer_code.strip() if out.customer_code else None
        customer_id = by_code.get(raw_code) if raw_code else None  # 一覧に無ければ分からない扱い
        reasons: list[str] = []
        if out.doc_type != "order":
            reasons.append(not_an_order(out.doc_type))
        if customer_id is None:
            reasons.append(UNKNOWN_CUSTOMER)
        if out.multiple_orders:
            reasons.append(MULTIPLE_ORDERS)

        def persist(session: Session, order: Order) -> None:
            order.customer_id = customer_id

        return StageResult(
            output={
                "doc_type": out.doc_type,
                "customer_code": raw_code if customer_id is not None else None,
                "raw_customer_code": out.customer_code,
                "multiple_orders": out.multiple_orders,
            },
            review_reasons=reasons,
            progress_text=None,
            persist=persist,
            usage=StageUsage(result.model, result.input_tokens, result.output_tokens),
            input={
                "prompt_version": PROMPT_VERSION,
                "model": model,
                "pages": [page],
                "customer_count": len(customers),
            },
        )

    return handle
