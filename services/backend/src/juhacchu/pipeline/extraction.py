"""読取係（設計書7.1）: 全ページを前処理して `extraction_model` に渡し、
注文番号・希望納期・明細を読む。

項目ごとに確信度を持ち、会社の基準（`review_criteria.extraction_confidence_min`）に届かない項目、
数量が読めない行、明細が0行のときは確認待ちで止める（7.3）。
"""

import posixpath
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, field_validator
from sqlalchemy import delete
from sqlalchemy.orm import Session

from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Document, Order, OrderLine
from juhacchu.llm.port import Llm
from juhacchu.pipeline.handlers import StageContext, StageHandler, StageResult, StageUsage
from juhacchu.pipeline.preprocess import preprocess_page
from juhacchu.pipeline.stages import Stage, llm_timeout_seconds
from juhacchu.tenants.settings import load_settings

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps

TOKYO = ZoneInfo("Asia/Tokyo")


class ReadValue[T](BaseModel):
    """読み取った値と確信度。読めなければ value は null。"""

    value: T | None
    confidence: float

    @field_validator("confidence")
    @classmethod
    def _clamp(cls, v: float) -> float:
        return min(1.0, max(0.0, v))


class ExtractedLine(BaseModel):
    line_no: int
    raw_name: ReadValue[str]
    raw_code: ReadValue[str]
    quantity: ReadValue[int]
    unit: ReadValue[str]
    unit_price: ReadValue[int]


class ExtractionOutput(BaseModel):
    order_number: ReadValue[str]
    requested_date: ReadValue[str]  # YYYY-MM-DD。日付として読めるかは handler で確かめる
    lines: list[ExtractedLine]


# プロンプトを変えたら版を上げる（stage_runs.input に残し、評価で版ごとに比べる）
PROMPT_VERSION = "extraction-2026-12-05"
PROMPT = """\
あなたは受発注の読取係です。添付の画像は、取引先から届いた注文書の全ページです（ページ順）。
注文番号・希望納期・明細（行ごとの品名・品番・数量・単位・単価）を読み取り、
指定の JSON の形で答えてください。

- 項目ごとに、value（読み取った値）と confidence（0〜1の確信度）を付けてください。
  読めない・書かれていない項目は value を null にしてください。推測で埋めないこと。
- 確信が持てない項目は、confidence を低くしてください。
- 希望納期は YYYY-MM-DD の形にしてください。この書類を受け取った日は {received} です。
  年の書かれていない日付は、この日を基準に補ってください（受け取った日以降の、最も近い日）。
- 数量と単価は整数にしてください（カンマや「円」は除く）。
- 明細の line_no は、書類に書かれた行の順に 1 から振ってください。
"""

LOW_CONFIDENCE = "{subject}が読み取りにくいため、確かめてください。"
NO_LINES = "明細を読み取れませんでした。原本を確かめてください。"
_FIELD_LABEL = {
    "raw_name": "品名",
    "raw_code": "品番",
    "quantity": "数量",
    "unit": "単位",
    "unit_price": "単価",
}
_HEADER_LABEL = {"order_number": "注文番号", "requested_date": "希望納期"}


def missing_quantity(line_no: int) -> str:
    return f"{line_no}行目の数量が読み取れませんでした。数量を入れてください。"


INT_MAX = 2_147_483_647


@dataclass(frozen=True)
class CleanLine:
    """DB に入れられる形にした明細（行番号は付け直す）。"""

    line_no: int
    raw_name: str
    raw_code: str | None
    quantity: int | None
    unit: str | None
    unit_price: int | None
    confidence: dict[str, float]


@dataclass(frozen=True)
class Clean:
    order_number: str | None
    requested_date: date | None
    header_confidence: dict[str, float]
    lines: list[CleanLine]
    reasons: list[str]


def _positive_int(value: int | None) -> int | None:
    return value if value is not None and 0 < value <= INT_MAX else None


def clean(out: ExtractionOutput, threshold: float) -> Clean:
    """AI の答えを、DB の制約に合う値と確認の理由にする。

    行番号は AI の `line_no` を信じず、並び順で 1 から振る。数量・単価が範囲外（0 以下・大きすぎる）
    なら空にして確認に回す。日付は文字列を自分で読み、読めなければ空にして確認に回す。
    """
    reasons: list[str] = []
    try:
        requested = date.fromisoformat((out.requested_date.value or "").strip())
    except ValueError:
        requested = None
    header_flag = {
        "order_number": out.order_number.confidence < threshold,
        "requested_date": out.requested_date.confidence < threshold
        or (out.requested_date.value is not None and requested is None),
    }
    for name, label in _HEADER_LABEL.items():
        if header_flag[name]:
            reasons.append(LOW_CONFIDENCE.format(subject=label))
    if not out.lines:
        reasons.append(NO_LINES)
    lines: list[CleanLine] = []
    for n, line in enumerate(out.lines, start=1):
        quantity = _positive_int(line.quantity.value)
        unit_price_raw = line.unit_price.value
        unit_price = _positive_int(unit_price_raw)
        bad_price = unit_price_raw is not None and unit_price is None
        for name, label in _FIELD_LABEL.items():
            field: ReadValue[Any] = getattr(line, name)
            if name == "quantity" and quantity is None:
                reasons.append(missing_quantity(n))
            elif (
                field.confidence < threshold
                or (name == "raw_name" and field.value is None)
                or (name == "unit_price" and bad_price)
            ):
                reasons.append(LOW_CONFIDENCE.format(subject=f"{n}行目の{label}"))
        lines.append(
            CleanLine(
                n,
                line.raw_name.value or "",
                line.raw_code.value,
                quantity,
                line.unit.value,
                unit_price,
                {f: getattr(line, f).confidence for f in _FIELD_LABEL},
            )
        )
    return Clean(
        out.order_number.value,
        requested,
        {
            "order_number": out.order_number.confidence,
            "requested_date": out.requested_date.confidence,
        },
        lines,
        reasons,
    )


def page_paths(storage_path: str, page_count: int) -> list[str]:
    base = posixpath.dirname(storage_path)
    return [f"{base}/pages/{i}.png" for i in range(1, page_count + 1)]


def extraction_handler(deps: "WorkerDeps", llm: Llm) -> StageHandler:
    def handle(ctx: StageContext) -> StageResult:
        engine = deps.engine
        if engine is None:
            raise RuntimeError("worker has no database engine")
        with tenant_session(engine, ctx.tenant_id) as session:
            order = session.get(Order, ctx.order_id)
            if order is None:
                raise LookupError(f"order {ctx.order_id} not found")
            document = session.get(Document, order.document_id)
            if document is None:
                raise LookupError(f"document {order.document_id} not found")
            threshold = load_settings(
                session, ctx.tenant_id
            ).review_criteria.extraction_confidence_min
            received = document.received_at.astimezone(TOKYO).date()
            paths = page_paths(document.storage_path, document.page_count)
        images = [preprocess_page(deps.blobs.get(p)) for p in paths]
        model = deps.settings.extraction_model
        result = llm.generate(
            model=model,
            prompt=PROMPT.format(received=received.isoformat()),
            images=images,
            schema=ExtractionOutput,
            timeout_seconds=llm_timeout_seconds(Stage.extraction),
        )
        out = result.value
        cleaned = clean(out, threshold)

        def persist(session: Session, order: Order) -> None:
            order.order_number = cleaned.order_number
            order.requested_date = cleaned.requested_date
            order.header_confidence = cleaned.header_confidence
            session.execute(delete(OrderLine).where(OrderLine.order_id == order.id))
            for line in cleaned.lines:
                session.add(
                    OrderLine(
                        tenant_id=order.tenant_id,
                        order_id=order.id,
                        line_no=line.line_no,
                        raw_name=line.raw_name,
                        raw_code=line.raw_code,
                        quantity=line.quantity,
                        unit=line.unit,
                        unit_price=line.unit_price,
                        confidence=line.confidence,
                    )
                )
            session.flush()

        return StageResult(
            # `llm` は AI の答えそのもの（clean の前。評価の誤りの分析用。画像は含まない）
            output={
                "line_count": len(cleaned.lines),
                "threshold": threshold,
                "llm": out.model_dump(mode="json"),
            },
            review_reasons=cleaned.reasons,
            progress_text=None,
            persist=persist,
            usage=StageUsage(result.model, result.input_tokens, result.output_tokens),
            input={
                "prompt_version": PROMPT_VERSION,
                "model": model,
                "pages": paths,
                "received_date": received.isoformat(),
            },
        )

    return handle
