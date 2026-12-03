"""表示用の文書（要約・活動）の作り方と、outbox を通した Firestore への書き込み（設計書8.2）。"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from conftest import MakeTenant, World
from sqlalchemy import Engine, text

from juhacchu.adapters import build_summary_store
from juhacchu.adapters.firestore import FirestoreSummaryStore
from juhacchu.contract.firestore_docs import ActivityDoc, OrderSummaryDoc, Status
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Customer, Document, Order, OrderLine
from juhacchu.pipeline.handlers import PASSTHROUGH_HANDLERS, StageContext, StageResult
from juhacchu.pipeline.stages import Stage
from juhacchu.settings import Settings
from juhacchu.summaries.build import build_activity, build_order_summary
from juhacchu.testing.fakes import RecordingSummaryStore

NOW = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
RECEIVED = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def make_order(**overrides: Any) -> Order:
    """DB に書かない注文（活動の文面だけを試す）。"""
    fields: dict[str, Any] = {"id": uuid4(), "tenant_id": uuid4(), "receipt_no": 1042}
    fields.update(overrides)
    return Order(**fields)


Build = Callable[..., OrderSummaryDoc]


@pytest.fixture
def build(app_engine: Engine, make_tenant: MakeTenant) -> Build:
    """本物の DB に注文（と原本・取引先・明細）を書いて、要約を作る。"""

    def run(
        *,
        source: str = "upload",
        page_count: int = 3,
        customer: str | None = None,
        lines: list[tuple[int | None, int | None]] | None = None,
        **order_fields: Any,
    ) -> OrderSummaryDoc:
        tenant_id = make_tenant("summary")
        fields: dict[str, Any] = {
            "receipt_no": 1042,
            "stage": "intake",
            "status": "queued",
            "version": 3,
            "review_reasons": [],
            "ever_flagged": False,
            "human_edited": False,
        }
        fields.update(order_fields)
        with tenant_session(app_engine, tenant_id) as session:
            document = Document(
                tenant_id=tenant_id,
                source=source,
                storage_path="x",
                content_type="application/pdf",
                page_count=page_count,
                sha256="x",
                received_at=RECEIVED,
            )
            session.add(document)
            session.flush()
            if customer is not None:
                found = Customer(tenant_id=tenant_id, code="C1", name=customer)
                session.add(found)
                session.flush()
                fields["customer_id"] = found.id
            order = Order(tenant_id=tenant_id, document_id=document.id, **fields)
            session.add(order)
            session.flush()
            for no, (quantity, unit_price) in enumerate(lines or [], start=1):
                session.add(
                    OrderLine(
                        tenant_id=tenant_id,
                        order_id=order.id,
                        line_no=no,
                        raw_name=f"item{no}",
                        quantity=quantity,
                        unit_price=unit_price,
                    )
                )
            # 行を flush していなくても、builder が autoflush で読めること
            return build_order_summary(session, order, NOW)

    return run


def test_order_summary_fields_for_stage1(build: Build) -> None:
    assert build(source="email") == OrderSummaryDoc(
        receiptNo=1042,
        customerName=None,
        receivedAt=RECEIVED,
        source="email",
        lineCount=0,
        amount=None,
        stage="intake",
        status="queued",
        progressText=None,
        reviewReason=None,
        updatedAt=NOW,
        batchApprovable=False,
        version=3,
    )


def test_summary_has_customer_lines_and_amount(build: Build) -> None:
    doc = build(customer="大阪精機", lines=[(10, 150), (3, 2000), (None, 500), (5, None)])
    assert doc.customerName == "大阪精機"
    assert doc.lineCount == 4
    assert doc.amount == 10 * 150 + 3 * 2000  # 数量と単価の両方がある明細だけ


def test_summary_amount_null_without_prices(build: Build) -> None:
    doc = build(lines=[(10, None), (None, 300)])
    assert doc.lineCount == 2
    assert doc.amount is None


def test_summary_amount_does_not_overflow_int4(build: Build) -> None:
    doc = build(lines=[(100_000, 30_000), (100_000, 30_000)])
    assert doc.amount == 6_000_000_000


@pytest.mark.parametrize(
    ("stage", "text"),
    [
        ("intake", "注文書を受付中"),
        ("extraction", "3枚を読取中"),
        ("matching", "品番を照合中"),
        ("allocation", "在庫を確認中"),
        ("reply", "回答を作成中"),
    ],
)
def test_progress_text_while_processing(build: Build, stage: str, text: str) -> None:
    assert build(stage=stage, status="processing", page_count=3).progressText == text


@pytest.mark.parametrize("status", ["queued", "needs_review", "failed"])
def test_no_progress_text_unless_processing(build: Build, status: str) -> None:
    assert build(stage="extraction", status=status).progressText is None


def test_review_reason_is_the_first_reason(build: Build) -> None:
    doc = build(
        stage="matching",
        status="needs_review",
        review_reasons=["品番の候補が2件", "数量が読めない"],
        ever_flagged=True,
    )
    assert doc.reviewReason == "品番の候補が2件"


@pytest.mark.parametrize(
    ("status", "ever_flagged", "human_edited", "expected"),
    [
        ("awaiting_approval", False, False, True),
        ("awaiting_approval", True, False, False),
        ("awaiting_approval", False, True, False),
        ("needs_review", False, False, False),
        ("confirmed", False, False, False),
    ],
)
def test_batch_approvable(
    build: Build, status: str, ever_flagged: bool, human_edited: bool, expected: bool
) -> None:
    doc = build(stage="done", status=status, ever_flagged=ever_flagged, human_edited=human_edited)
    assert doc.batchApprovable is expected


# ---- build_activity ----


@pytest.mark.parametrize(
    ("stage", "event", "message"),
    [
        (Stage.intake, "received", "#1042 を受信しました"),
        (Stage.intake, "started", "#1042 の受付を始めました"),
        (Stage.extraction, "completed", "#1042 の読取を終えました"),
        (Stage.matching, "needs_review", "#1042 の照合で確認が必要です"),
        (Stage.reply, "failed", "#1042 の回答の作成に失敗しました"),
    ],
)
def test_activity(stage: Stage, event: Any, message: str) -> None:
    order = make_order()
    assert build_activity(order, stage, event, NOW) == ActivityDoc(
        at=NOW, agentId=str(stage), orderId=str(order.id), message=message
    )


# ---- outbox を通した書き込み ----


def outbox_payloads(engine: Engine, order_id: UUID, kind: str) -> list[dict[str, Any]]:
    with engine.connect() as c:
        return [
            r.payload
            for r in c.execute(
                text(
                    "SELECT payload FROM outbox WHERE order_id = :o AND kind = :k"
                    " ORDER BY created_at, id"
                ),
                {"o": order_id, "k": kind},
            )
        ]


def activities_of(world: World) -> list[ActivityDoc]:
    return [a for (t, _), a in world.summaries.activities.items() if t == world.tenant_id]


STAGES = ["intake", "extraction", "matching", "allocation", "reply"]


def test_each_transition_publishes_summary_and_activity(
    world: World, operator_engine: Engine
) -> None:
    world.upload()
    world.redeliver_and_sweep_until_idle()

    summary = world.summaries.summaries[(world.tenant_id, world.order_id)]
    order = world.order()
    assert (summary.stage, summary.status, summary.batchApprovable) == (
        "done",
        "awaiting_approval",
        True,
    )
    assert (summary.receiptNo, summary.version) == (order.receipt_no, order.version)

    # 遷移ごとに、その時点の要約を outbox の payload に持つ
    snapshots = [
        OrderSummaryDoc.model_validate(p)
        for p in outbox_payloads(operator_engine, world.order_id, "summary")
    ]
    expected = [("intake", "queued")]
    for i, stage in enumerate(STAGES):
        expected.append((stage, "processing"))
        expected.append((STAGES[i + 1] if i + 1 < len(STAGES) else "done", "queued"))
    expected[-1] = ("done", "awaiting_approval")
    assert [(s.stage, s.status) for s in snapshots] == expected
    assert [s.version for s in snapshots] == list(range(1, len(expected) + 1))
    with operator_engine.connect() as c:
        pages = c.execute(
            text(
                "SELECT d.page_count FROM orders o JOIN documents d ON d.id = o.document_id"
                " WHERE o.id = :o"
            ),
            {"o": world.order_id},
        ).scalar_one()
    assert snapshots[3].progressText == f"{pages}枚を読取中"  # 読取の processing

    n = order.receipt_no
    labels = ["受付", "読取", "照合", "在庫の確認", "回答の作成"]
    messages = [f"#{n} を受信しました"]
    for label in labels:
        messages += [f"#{n} の{label}を始めました", f"#{n} の{label}を終えました"]
    activities = activities_of(world)
    assert [a.message for a in activities] == messages
    assert [a.agentId for a in activities] == ["intake"] + [s for s in STAGES for _ in (0, 1)]
    assert {a.orderId for a in activities} == {str(world.order_id)}


def test_needs_review_transition_publishes_reason(world: World) -> None:
    def flagged(ctx: StageContext) -> StageResult:
        return StageResult(output={}, review_reasons=["品番の候補が2件"], progress_text=None)

    world.deps.handlers = {**PASSTHROUGH_HANDLERS, Stage.matching: flagged}
    world.upload()
    world.redeliver_and_sweep_until_idle()

    summary = world.summaries.summaries[(world.tenant_id, world.order_id)]
    assert (summary.stage, summary.status, summary.reviewReason, summary.batchApprovable) == (
        "matching",
        "needs_review",
        "品番の候補が2件",
        False,
    )
    last = activities_of(world)[-1]
    assert (last.agentId, last.message) == (
        "matching",
        f"#{summary.receiptNo} の照合で確認が必要です",
    )


def test_summary_failure_does_not_block_pipeline(world: World) -> None:  # Review Focus 5
    world.summaries.fail = True
    world.upload()
    world.redeliver_and_sweep_until_idle()
    assert world.order().status == "awaiting_approval"
    assert world.summaries.summaries == {}
    world.summaries.fail = False
    world.sweep()
    assert world.summaries.summaries[(world.tenant_id, world.order_id)].status == (
        "awaiting_approval"
    )
    assert len(activities_of(world)) == 11


def test_summary_redelivery_is_idempotent(world: World, operator_engine: Engine) -> None:
    world.upload()
    world.redeliver_and_sweep_until_idle()

    # DB は他のテストと共有するので、見回りは他社の古い注文も扱う。この会社の文書だけを比べる
    def own_summaries() -> dict[tuple[UUID, UUID], OrderSummaryDoc]:
        return {k: v for k, v in world.summaries.summaries.items() if k[0] == world.tenant_id}

    def own_activities() -> dict[tuple[UUID, UUID], ActivityDoc]:
        return {k: v for k, v in world.summaries.activities.items() if k[0] == world.tenant_id}

    summaries_before = own_summaries()
    activities_before = own_activities()

    # 送った直後、送信済みを書く前に落ちた状態を作る（全部の行が未送信に戻る）
    with operator_engine.begin() as c:
        c.execute(
            text("UPDATE outbox SET sent_at = NULL WHERE order_id = :o AND kind <> 'task'"),
            {"o": world.order_id},
        )
    world.clock.advance(3600)  # 送り直しの時刻が変わっても、文書は書いた時点のまま
    world.sweep()

    assert own_summaries() == summaries_before
    assert own_activities() == activities_before


# ---- 古い要約で新しい要約を上書きしない（版番号） ----


def summary_doc(version: int, status: Status = "processing") -> OrderSummaryDoc:
    return OrderSummaryDoc(
        receiptNo=1042,
        customerName=None,
        receivedAt=RECEIVED,
        source="upload",
        lineCount=0,
        amount=None,
        stage="intake",
        status=status,
        progressText=None,
        reviewReason=None,
        updatedAt=NOW,
        batchApprovable=False,
        version=version,
    )


def test_recording_store_refuses_older_version() -> None:
    store = RecordingSummaryStore()
    tenant, order = uuid4(), uuid4()
    store.put_order_summary(tenant, order, summary_doc(5, "queued"))
    store.put_order_summary(tenant, order, summary_doc(4, "processing"))  # 遅れて届いた古い要約
    assert store.summaries[(tenant, order)] == summary_doc(5, "queued")
    store.put_order_summary(tenant, order, summary_doc(5, "processing"))  # 同じ版は上書き
    assert store.summaries[(tenant, order)].status == "processing"
    store.put_order_summary(tenant, order, summary_doc(6, "awaiting_approval"))
    assert store.summaries[(tenant, order)].version == 6


# ---- build_summary_store ----


def test_build_summary_store_returns_firestore_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    # エミュレータの宛先を設定すると、Client は認証情報もネットワークも使わずに作れる
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:1")
    store = build_summary_store(Settings(environment="prod", project_id="demo-juhacchu"))
    assert isinstance(store, FirestoreSummaryStore)
    assert store.client.project == "demo-juhacchu"
