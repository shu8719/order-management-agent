"""API の入出力（設計書9章）。`contract/openapi.json` の元になる。"""

from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from juhacchu.auth.principal import Role
from juhacchu.contract.firestore_docs import Source, Stage, Status

ProductKind = Literal["stock", "make_to_order"]
CsvEncoding = Literal["shift_jis", "utf-8-sig"]


class ErrorOut(BaseModel):
    code: str
    message: str


class ConflictResponse(BaseModel):
    code: Literal["version_conflict", "invalid_state", "nothing_to_export"]
    current_version: int | None


class DocumentUploadResponse(BaseModel):
    document_id: UUID
    order_id: UUID
    receipt_no: int
    duplicate: bool


class UploadErrorResponse(BaseModel):
    code: Literal[
        "too_large",
        "too_many_pages",
        "unsupported_type",
        "unreadable_pdf",
        "empty",
        "image_too_large",
    ]


class OrderSummaryOut(BaseModel):
    """注文一覧の1行。`id` は注文ID（Firestore の `OrderSummaryDoc` では文書ID）。"""

    id: UUID
    receipt_no: int
    customer_name: str | None
    received_at: datetime
    source: Source
    line_count: int
    amount: int | None
    stage: Stage
    status: Status
    progress_text: str | None
    review_reason: str | None
    updated_at: datetime
    batch_approvable: bool
    version: int


class OrderCounts(BaseModel):
    """タブごとの件数（期間・検索語は当て、status の絞り込みは当てない）。"""

    all: int
    processing: int
    review: int
    confirmed: int
    rejected: int
    failed: int


class OrderListResponse(BaseModel):
    items: list[OrderSummaryOut]
    total: int
    page: int
    page_size: int
    counts: OrderCounts


_Date = date


class IncomingOut(BaseModel):
    date: _Date
    quantity: int


class MatchCandidate(BaseModel):
    product_id: UUID
    code: str
    name: str
    score: float
    on_hand: int | None  # 在庫の行が無ければ null
    recommended: bool  # 候補の1位。品番がまだ決まっていない明細だけ true になりうる


class LineStockOut(BaseModel):
    on_hand: int
    as_of: datetime
    provisional_others: int  # この注文以外の有効な仮引当の合計
    incoming: list[IncomingOut]  # 今日（日本時間）以降。日付の順


AllocationOutcome = Literal[
    "allocated",
    "short",
    "no_inventory_info",
    "make_to_order",
    "too_late",
    "no_lead_time",
    "no_product",
]
"""在庫係がその明細をどうしたか。allocated: 引き当てた、short: 在庫が足りない、
no_inventory_info: 在庫情報なし、make_to_order: 受注生産品で間に合う、too_late: 間に合わない、
no_lead_time: 製作日数なし、no_product: 品番が決まっていない。"""


class OrderLineOut(BaseModel):
    line_no: int
    raw_name: str
    raw_code: str | None
    quantity: int | None
    unit: str | None
    product_id: UUID | None
    product_code: str | None
    product_name: str | None
    # 人が選んだ品番か（承認で単位を直したとき、照合からやり直すかの判定に使う。7.2 規則5）
    product_locked: bool
    candidates: list[MatchCandidate]
    confidence: dict[str, float]
    allocated_quantity: int | None
    stock: LineStockOut | None  # 在庫品で、在庫の行があるとき
    reply_date: date | None
    # 在庫係の結果。在庫係がまだ・仮引当を戻した明細（差し戻し・再計算）は null
    allocation_outcome: AllocationOutcome | None


class PageImage(BaseModel):
    page_no: int
    url: str


class CustomerRef(BaseModel):
    id: UUID
    name: str


class StageHistoryItem(BaseModel):
    stage: Stage
    attempt: int
    status: Literal["processing", "succeeded", "failed"]
    started_at: datetime
    duration_ms: int | None


class OrderDetail(BaseModel):
    id: UUID
    receipt_no: int
    version: int
    received_at: datetime
    source: Source
    stage: Stage
    status: Status
    customer: CustomerRef | None
    order_number: str | None
    requested_date: date | None
    review_reasons: list[str]
    lines: list[OrderLineOut]
    pages: list[PageImage]
    header_confidence: dict[str, float]
    reply_draft: str | None
    failure_reason: str | None
    stage_history: list[StageHistoryItem]


# 修正の項目: 省略すると直さない（今の値のまま）。null を送れるのは回答納期（消す）だけで、
# ほかの項目の null は 422（null を「直さない」と「消す」のどちらにも読めるため）。
_KEEP = "省略すると直さない。null は送れない（422）。"


def _reject_nulls(model: BaseModel, clearable: frozenset[str] = frozenset()) -> None:
    nulls = sorted(
        f for f in model.model_fields_set if f not in clearable and getattr(model, f) is None
    )
    if nulls:
        raise ValueError(f"null is not allowed for {', '.join(nulls)} (omit to keep)")


class LineEdit(BaseModel):
    """明細の修正。"""

    line_no: int
    product_id: UUID | None = Field(default=None, description=_KEEP)
    quantity: int | None = Field(default=None, description=_KEEP)
    unit: str | None = Field(default=None, description=_KEEP)
    raw_name: str | None = Field(default=None, description=_KEEP)
    reply_date: date | None = Field(
        default=None, description="省略すると直さない。null を送ると回答納期を消す。"
    )

    @model_validator(mode="after")
    def _no_nulls(self) -> Self:
        _reject_nulls(self, frozenset({"reply_date"}))
        return self


class HeaderEdit(BaseModel):
    """注文の修正。"""

    customer_id: UUID | None = Field(default=None, description=_KEEP)
    requested_date: date | None = Field(default=None, description=_KEEP)
    order_number: str | None = Field(default=None, description=_KEEP)

    @model_validator(mode="after")
    def _no_nulls(self) -> Self:
        _reject_nulls(self)
        return self


class ApproveRequest(BaseModel):
    version: int
    line_edits: list[LineEdit]
    header_edit: HeaderEdit | None = None


class ApproveResponse(BaseModel):
    outcome: Literal["confirmed", "resumed", "recomputing"]
    order: OrderDetail


class BatchApproveItem(BaseModel):
    order_id: UUID
    version: int


class BatchApproveRequest(BaseModel):
    items: list[BatchApproveItem]


class BatchSkipped(BaseModel):
    order_id: UUID
    # error: 思わぬ失敗（記録してある）。ほかの3つは確定できなかった理由
    reason: Literal["not_found", "version_conflict", "not_batch_approvable", "error"]


class BatchApproveResponse(BaseModel):
    confirmed: list[UUID]
    skipped: list[BatchSkipped]


class RejectRequest(BaseModel):
    version: int
    reason: str


class ExportOut(BaseModel):
    id: UUID
    created_at: datetime
    encoding: CsvEncoding
    order_count: int
    reflected_in_import_id: UUID | None


class ExportStatusOut(BaseModel):
    pending_count: int
    items: list[ExportOut]


class ProductOut(BaseModel):
    id: UUID
    code: str
    name: str
    unit: str
    unit_price: int | None
    kind: ProductKind
    lead_time_days: int | None


class ProductIn(BaseModel):
    """PUT /products の1行。code で入れるか更新する（id は持たない）。"""

    code: str
    name: str
    unit: str
    unit_price: int | None
    kind: ProductKind
    lead_time_days: int | None


class CustomerIn(BaseModel):
    """PUT /customers の1行。code で入れるか更新する（id は持たない）。"""

    code: str
    name: str
    fax: str | None
    email: str | None


class CustomerOut(BaseModel):
    id: UUID
    code: str
    name: str
    fax: str | None
    email: str | None


class InventoryItemOut(BaseModel):
    product_id: UUID
    on_hand: int
    as_of: datetime
    provisional: int  # その品番の有効な仮引当の合計
    incoming: list[IncomingOut]  # 今日（日本時間）以降の入荷予定。日付の順


class InventoryEdit(BaseModel):
    product_id: UUID
    on_hand: int
    as_of: datetime | None = None  # 無ければ今


class RowError(BaseModel):
    """PUT /products・/customers・/inventory の 422 の1件。

    `loc` は ["body", 行の位置(0始まり), 項目名]。`msg` は画面に出すためのものではない
    （開発者向けで、文言は変わりうる）。画面は `loc` と `type` から自分の文言を作る。
    """

    loc: list[str | int]
    msg: str
    type: str


class RowErrorsOut(BaseModel):
    detail: list[RowError]


class InventoryDiffRow(BaseModel):
    product_id: UUID | None
    product_code: str
    current: int | None
    new: int
    unchanged: bool  # 今の在庫数と同じ（反映しても変わらない）


class UnreadableRow(BaseModel):
    row_no: int
    raw: str
    reason: str  # 画面に出す日本語の短い理由


class ImportRejectedResponse(BaseModel):
    """POST /inventory/imports の 400。ファイル全体を断る理由。"""

    code: Literal["unsupported_type", "too_large", "too_many_rows", "no_header", "empty"]


class InventoryImportDraft(BaseModel):
    id: UUID
    status: Literal["draft", "applied", "discarded"]
    file_name: str
    version: int
    as_of: datetime | None
    created_at: datetime
    applied_at: datetime | None
    rows: list[InventoryDiffRow]
    unreadable_rows: list[UnreadableRow]
    unknown_codes: list[str]
    reflected_export_ids: list[UUID]


class DiscardImportRequest(BaseModel):
    version: int


class ApplyImportRequest(BaseModel):
    """反映の体。`rows` は品番 code と `new` だけを見る（`product_id`・`current`・`unchanged` は
    サーバーが決め直す）。`as_of` が無ければ今。時刻帯の無い日時は日本時間として読む。"""

    version: int
    rows: list[InventoryDiffRow]
    as_of: datetime | None = None
    reflected_export_ids: list[UUID]


class ReviewCriteria(BaseModel):
    extraction_confidence_min: float = Field(default=0.85, ge=0, le=1, allow_inf_nan=False)
    quantity_ratio_max: float = Field(default=5.0, ge=1, allow_inf_nan=False)
    match_similarity_min: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    # 照合の1位と2位の類似度の差がこれ未満なら決めない。段4の測り直しで 0.05 のままと決めた。
    # 0.03 は、評価の組を増やしたときに数え直す候補（17章）
    match_margin_min: float = Field(default=0.05, ge=0, le=1, allow_inf_nan=False)


class InventoryColumnMap(BaseModel):
    """在庫表の列の対応。すべて任意で、空なら見出しの候補から探す。"""

    code: str | None = None
    quantity: str | None = None
    sheet: str | None = None
    header_row: int | None = Field(default=None, ge=1)

    @field_validator("code", "quantity", "sheet")
    @classmethod
    def _not_blank(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if not v.strip():
            raise ValueError("must not be blank")
        return v.strip()


class TenantSettings(BaseModel):
    review_criteria: ReviewCriteria = ReviewCriteria()
    csv_columns: list[str]
    csv_encoding: CsvEncoding = "shift_jis"
    manage_inventory: bool = True
    inventory_column_map: InventoryColumnMap = InventoryColumnMap()


class InviteRequest(BaseModel):
    email: str
    role: Role
    display_name: str


class UserOut(BaseModel):
    uid: str
    email: str
    role: Role
    display_name: str
    active: bool
